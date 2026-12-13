# -*- coding: utf-8 -*-
r"""软件渲染器 —— 给 GLB 生成正交三视图预览，用于验证贴图绑定与 UV 方向。

不依赖 OpenGL/pyglet（本机无头环境不可用），纯 numpy 光栅化 + z-buffer + 纹理采样。

关键用途：验证 UV 的 V 轴约定。Unity 的 UV 原点在左下，glTF 在左上。
渲染时用 uv_origin='top' 表示按 glTF 约定采样（py = v*H），
'bottom' 表示按 OpenGL 约定采样（py = (1-v)*H）。两者对比即可判定。
"""
import sys
import numpy as np
from PIL import Image

VIEWS = {
    # 名字: (视线方向, 上方向)
    'front': ((0, 0, -1), (0, 1, 0)),
    'side':  ((-1, 0, 0), (0, 1, 0)),
    'top':   ((0, -1, 0), (0, 0, 1)),
    'iso':   ((-0.7, -0.6, -0.6), (0, 1, 0)),
}


def look_basis(view, up):
    """返回 (屏幕右方向 r, 屏幕上方向 u2, 视线方向 fwd)。

    相机位于 -fwd 一侧，屏幕深度 z = fwd·p（越大越远，取最小者胜出）。
    注意：必须有 r = cross(fwd, up)（观察者的「右手边」），
    写成 cross(up, fwd) 会得到「左手边」→ 整幅图左右镜像。
    """
    f = np.array(view, float)
    f /= (np.linalg.norm(f) + 1e-12)
    u = np.array(up, float)
    r = np.cross(f, u)
    if np.linalg.norm(r) < 1e-9:
        r = np.array([1.0, 0, 0])
    r /= np.linalg.norm(r)
    u2 = np.cross(r, f)
    u2 /= (np.linalg.norm(u2) + 1e-12)
    return r, u2, f


def gather(path):
    import trimesh
    sc = trimesh.load(path, force='scene')
    V, F, UV, TEX, NRM, TAL, ABL = [], [], [], [], [], [], []
    GS = []          # 每个三角形所属的几何块索引
    GSTART = []      # 每个几何块的顶点起始偏移
    off = 0
    for gi, (nm, g) in enumerate(sc.geometry.items()):
        v = np.asarray(g.vertices, np.float64)
        f = np.asarray(g.faces, np.int64)
        if len(v) == 0 or len(f) == 0:
            continue
        nrm = np.asarray(g.vertex_normals, np.float64)
        uv = getattr(g.visual, 'uv', None)
        if uv is not None and len(uv) != len(v):
            uv = None
        mat = getattr(g.visual, 'material', None)
        img = getattr(mat, 'baseColorTexture', None) if mat is not None else None
        amode = getattr(mat, 'alphaMode', None) if mat is not None else None
        # alphaMode 缺省即 OPAQUE；只有 BLEND 需要参与透明判定
        blend = (str(amode or 'OPAQUE').upper() == 'BLEND')
        if img is None:
            blend = False
        GSTART.append(off)
        V.append(v)
        F.append(f + off)
        GS.append(np.full(len(f), len(UV), np.int32))
        off += len(v)
        UV.append(np.asarray(uv, np.float64) if uv is not None else None)
        if img is not None:
            TEX.append(np.asarray(img.convert('RGB')))
            TAL.append(np.asarray(img.convert('RGBA'))[:, :, 3] if blend else None)
        else:
            TEX.append(None)
            TAL.append(None)
        NRM.append(nrm)
        ABL.append(blend)
    if not V:
        return None
    return (np.vstack(V), np.vstack(F), np.vstack(NRM),
            UV, TEX, np.concatenate(GS), np.asarray(GSTART, np.int64), TAL, ABL)


def render(path, out, views=('iso', 'side', 'top'), size=(560, 420),
           uv_origin='top', bg=(24, 26, 30)):
    data = gather(path)
    if data is None:
        print("  空场景", path)
        return
    V, F, N, UV, TEX, GS, GSTART, TAL, ABL = data
    L = np.array([0.45, 0.75, 0.48], float)
    L /= np.linalg.norm(L)
    tiles = []
    for vname in views:
        view, up = VIEWS[vname]
        r, u2, fwd = look_basis(view, up)
        P = np.stack([V @ r, V @ u2, V @ fwd], 1)
        mn, mx = P.min(0), P.max(0)
        span = max(mx[0] - mn[0], mx[1] - mn[1], 1e-6)
        W, H = size
        s = (min(W, H) * 0.90) / span
        cx, cy = (mn[0] + mx[0]) / 2, (mn[1] + mx[1]) / 2
        sx = (P[:, 0] - cx) * s + W / 2.0
        sy = H / 2.0 - (P[:, 1] - cy) * s
        sz = P[:, 2]
        M = np.stack([r, u2, fwd], 0)
        Nc = N @ M.T
        # 深度：fwd 是相机视线方向，相机位于 -fwd 侧。
        # 屏幕深度 z = fwd·p，越大越远 → 取最小者（近处）胜出。
        zbuf = np.full((H, W), 1e18)
        color = np.zeros((H, W, 3), np.float64)
        color[:] = bg
        order = np.argsort(sz[F].mean(axis=1))      # 由远及近绘制
        for i in order:
            a, b, c = F[i]
            xa, ya, za = sx[a], sy[a], sz[a]
            xb, yb, zb = sx[b], sy[b], sz[b]
            xc, yc, zc = sx[c], sy[c], sz[c]
            x0 = int(max(0, np.floor(min(xa, xb, xc))))
            x1 = int(min(W - 1, np.ceil(max(xa, xb, xc))))
            y0 = int(max(0, np.floor(min(ya, yb, yc))))
            y1 = int(min(H - 1, np.ceil(max(ya, yb, yc))))
            if x1 < x0 or y1 < y0:
                continue
            d = (yb - yc) * (xa - xc) + (xc - xb) * (ya - yc)
            if abs(d) < 1e-9:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5,
                                 np.arange(y0, y1 + 1) + 0.5)
            w0 = ((yb - yc) * (gx - xc) + (xc - xb) * (gy - yc)) / d
            w1 = ((yc - ya) * (gx - xc) + (xa - xc) * (gy - yc)) / d
            w2 = 1.0 - w0 - w1
            m = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
            if not m.any():
                continue
            z = w0 * za + w1 * zb + w2 * zc
            sub = zbuf[y0:y1 + 1, x0:x1 + 1]
            upd = m & (z < sub)
            if not upd.any():
                continue
            gi = GS[i]
            uv = UV[gi]
            tex = TEX[gi]
            if uv is not None and tex is not None:
                o = GSTART[gi]
                ai, bi, ci = a - o, b - o, c - o
                uu = w0 * uv[ai, 0] + w1 * uv[bi, 0] + w2 * uv[ci, 0]
                vv = w0 * uv[ai, 1] + w1 * uv[bi, 1] + w2 * uv[ci, 1]
                th, tw = tex.shape[:2]
                py = vv if uv_origin == 'top' else (1.0 - vv)
                px = np.clip((uu % 1.0) * tw, 0, tw - 1).astype(np.int32)
                py = np.clip((py % 1.0) * th, 0, th - 1).astype(np.int32)
                # BLEND 材质退化为 alpha 裁剪：alpha < 128 的像素不写颜色也不写深度，
                # 这样旋翼模糊盘/光晕叠加不会遮挡模型本体（等价于"看穿"）。
                al = TAL[gi]
                if al is not None:
                    keep = m & (al[py, px] >= 128)
                    if not keep.any():
                        continue
                    upd = upd & keep
                    if not upd.any():
                        continue
                col = tex[py, px].astype(np.float64)
            else:
                col = np.full(gx.shape + (3,), 165.0)
            nx = w0 * Nc[a, 0] + w1 * Nc[b, 0] + w2 * Nc[c, 0]
            ny = w0 * Nc[a, 1] + w1 * Nc[b, 1] + w2 * Nc[c, 1]
            nz = w0 * Nc[a, 2] + w1 * Nc[b, 2] + w2 * Nc[c, 2]
            lit = 0.52 + 0.48 * np.abs(nx * L[0] + ny * L[1] + nz * L[2])
            sub[upd] = z[upd]
            region = color[y0:y1 + 1, x0:x1 + 1]
            region[upd] = (col * lit[..., None])[upd]
            color[y0:y1 + 1, x0:x1 + 1] = region
        tiles.append(np.clip(color, 0, 255).astype(np.uint8))
    sheet = np.concatenate(tiles, axis=1) if len(tiles) > 1 else tiles[0]
    Image.fromarray(sheet).save(out)


if __name__ == '__main__':
    p = sys.argv[1]
    o = sys.argv[2]
    views = tuple(sys.argv[3].split(',')) if len(sys.argv) > 3 else ('iso', 'side', 'top')
    orig = sys.argv[4] if len(sys.argv) > 4 else 'top'
    render(p, o, views, uv_origin=orig)
    print("渲染完成:", o)
