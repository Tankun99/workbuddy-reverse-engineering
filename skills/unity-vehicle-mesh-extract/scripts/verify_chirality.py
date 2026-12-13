# -*- coding: utf-8 -*-
r"""手性硬验证：按部件名 L/R 语义检查 x 符号。

判据（船头/机头朝 +z，up = +y）：
  观察者站在 +z 面向机头时，世界 +x 落在观察者左侧 = 载具左舷/左侧
  → 部件名含 _L 的，质心 x 必须 > 0
  → 部件名含 _R 的，质心 x 必须 < 0

任何一处反号 = 该部件被镜像错位（M = S·W·S 未生效）。
"""
import os, re, io, sys, glob, collections
import numpy as np

R = r"D:\xdjz\model_assembled"

# 只取「明确表示左右」的命名：_L / _R 出现在分隔符边界上
L_RX = re.compile(r'(?:^|[_\-])L(?:\d+|0\d|eft)?(?:$|[_\-])', re.I)
R_RX = re.compile(r'(?:^|[_\-])R(?:\d+|0\d|ight)?(?:$|[_\-])', re.I)


def side_of(name):
    """返回 'L' / 'R' / None"""
    base = name
    # 排除 _LOD / _Livery 之类误命中
    if re.search(r'LOD', base, re.I):
        base = re.sub(r'LOD\d*', '', base, flags=re.I)
    l = bool(L_RX.search(base))
    r = bool(R_RX.search(base))
    if l and not r:
        return 'L'
    if r and not l:
        return 'R'
    return None


def main():
    import trimesh
    files = sorted(glob.glob(os.path.join(R, '**', '*.glb'), recursive=True))
    if len(sys.argv) > 1:
        k = int(sys.argv[1])
        step = max(1, len(files) // k)
        files = files[::step]
    print("待检 GLB = %d" % len(files))

    n_pair = 0        # 参与判定的部件实例（有信号）
    n_ok = 0
    n_zero = 0        # |x| < ZERO_EPS：中轴线上的件，L/R 命名无判别力
    bad_rows = []
    n_model_ok = 0
    n_model_bad = 0
    ZERO_EPS = 0.05

    for p in files:
        model = os.path.splitext(os.path.basename(p))[0]
        try:
            sc = trimesh.load(p, force='scene')
        except Exception as e:
            print("  读取失败 %s: %s" % (model, str(e)[:50]))
            continue
        loc = []
        for node in sc.graph.nodes:
            if node == sc.graph.base_frame:
                continue
            try:
                T, gname = sc.graph[node]
            except Exception:
                continue
            g = sc.geometry.get(gname) if gname else None
            if g is None:
                continue
            s = side_of(node)
            if s is None:
                continue
            b = np.asarray(g.bounds, np.float64)          # 2x3 局部包围盒
            c4 = np.array([[(b[0][0] + b[1][0]) / 2, (b[0][1] + b[1][1]) / 2,
                            (b[0][2] + b[1][2]) / 2, 1.0]], np.float64)
            w = (np.asarray(T, np.float64) @ c4.T).T[0]
            loc.append((node, s, w[0]))
        if not loc:
            continue
        mbad = []
        for nm, s, x in loc:
            if abs(x) < ZERO_EPS:
                n_zero += 1       # 中轴线，无信号，不参与判定
                continue
            n_pair += 1
            if (s == 'L' and x > 0) or (s == 'R' and x < 0):
                n_ok += 1
            else:
                mbad.append((nm, s, round(x, 4)))
        if mbad:
            n_model_bad += 1
            bad_rows.append((model, mbad[:4], len(mbad)))
        else:
            n_model_ok += 1

    print("\n=== 结果 ===")
    print("有判别力的左右部件实例 = %d" % n_pair)
    print("  符号正确 = %d (%.2f%%)" % (n_ok, 100.0 * n_ok / max(1, n_pair)))
    print("  符号错误 = %d (%.2f%%)" % (n_pair - n_ok, 100.0 * (n_pair - n_ok) / max(1, n_pair)))
    print("|x| < %.2f 的中轴线件（无判别力，已排除）= %d" % (ZERO_EPS, n_zero))
    print("型号级：全对 = %d   有错 = %d" % (n_model_ok, n_model_bad))
    for model, rows, cnt in bad_rows[:30]:
        print("  %-22s 错 %d 个  例: %s" % (model, cnt, rows))


if __name__ == '__main__':
    main()
