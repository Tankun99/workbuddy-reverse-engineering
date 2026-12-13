# -*- coding: utf-8 -*-
"""NeoX 模型组装器：把一个文件夹里的 .gim/.mesh/.mtg/贴图 组装成 glb

装配层级（实测结构）：
  主模型 <name>.gim   ← 模型定义（子模型引用 / 材质路径 / 挂点 / 包围盒）
  主模型 <name>.mesh  ← 几何
  主模型 <name>.mtg   ← 材质
  子部件 <name>_bridge / _jet / _lantu ...（同目录，按 gim 挂点矩阵摆位）
  外部引用（gim 里的 model/... 路径，若在文件夹内则一并装配）
"""
import os, re, glob
import numpy as np

import neox_asset as NX
import gltf_export as GX


# ---------------------------------------------------------------- 贴图解析
_PNG_CACHE = {}


def _find_texture(model_dir, base):
    """按后缀找贴图，PNG 优先；只有 DDS 时尝试转 PNG"""
    for sub in ("textures_png", "textures", "", "textures_preview"):
        d = os.path.join(model_dir, sub) if sub else model_dir
        if not os.path.isdir(d):
            continue
        for ext in (".png", ".jpg", ".tga", ".dds"):
            p = os.path.join(d, base + ext)
            if os.path.exists(p):
                if ext in (".png", ".jpg"):
                    return p
                # 需要转换
                out = _convert_texture(p)
                if out:
                    return out
    return None


def _convert_texture(path):
    """DDS/TGA → 临时 PNG"""
    key = ("conv", path)
    if key in _PNG_CACHE:
        return _PNG_CACHE[key]
    out = None
    try:
        import io as _io
        from PIL import Image
        if path.lower().endswith(".dds"):
            import _dds2png as D
            img = D.decode_dds(path) if hasattr(D, "decode_dds") else None
            if img is None:
                img = D.dds_to_image(path) if hasattr(D, "dds_to_image") else None
            if img is not None:
                tmp = os.path.join(os.path.dirname(path),
                                   "_conv_" + os.path.basename(path)[:-4] + ".png")
                img.save(tmp)
                out = tmp
        else:
            im = Image.open(path)
            tmp = os.path.join(os.path.dirname(path),
                               "_conv_" + os.path.splitext(os.path.basename(path))[0] + ".png")
            im.convert("RGBA").save(tmp)
            out = tmp
    except Exception:
        out = None
    _PNG_CACHE[key] = out
    return out


def _rebuild_normal_b(path):
    """重建法线贴图的 B(Z) 通道 —— 不做的话 glTF 侧光照全错

    为什么必须做
    ------------
    NeoX 引擎的法线解包函数（`shader/built_in/common/function.hlsl`）是：

        float3 UnpackNormal(float2 RawNormal)      // ← 只吃 RG 两个分量
        {
            RawNormal = RawNormal * 2.0 - 1.0;
            Normal.z = sqrt(1.0 - saturate(dot(RawNormal.xy, RawNormal.xy)));
        }

    即 **Z 是算出来的，贴图里的 B 通道没有有效数据**。
    实测一张 2048×2048 法线贴图：B 通道只有 9 个唯一值、范围 246~255，
    而正确的 Z 应该在 127~254 之间变化（R/G 通道各有 250+ 个唯一值）。

    但 glTF / three.js / Blender 都是**直接读 B 当 Z** 的 →
    法线方向全错 → 表面光照错乱，表现为「纹理粗糙、反光不对」。

    做法
    ----
    把引擎那段逻辑搬到导出端：`B = sqrt(1 - x² - y²)`。

    **这不是有损转换**：引擎本来就用算出来的 Z，重建后结果与引擎一致，
    只是把「本该有但没存」的数据补回来。且单位向量约束下 Z 由 XY 唯一确定，
    所以重建比原图更正确。

    返回重建后的 PNG bytes；任何失败都返回 None（调用方退回原图）。
    """
    try:
        import io as _io
        import numpy as np
        from PIL import Image
        im = Image.open(path).convert('RGB')
        a = np.asarray(im).astype(np.float32)
        x = a[:, :, 0] / 255.0 * 2.0 - 1.0
        y = a[:, :, 1] / 255.0 * 2.0 - 1.0
        s = np.minimum(1.0, x * x + y * y)          # saturate，与引擎写法一致
        z = np.sqrt(np.maximum(0.0, 1.0 - s))
        a[:, :, 2] = z * 127.5 + 127.5              # [-1,1] → [0,255]
        out = Image.fromarray(a.round().clip(0, 255).astype(np.uint8), 'RGB')
        buf = _io.BytesIO()
        out.save(buf, 'PNG', optimize=True)
        return buf.getvalue()
    except Exception:
        return None


def _normal_b_health(path):
    """诊断用：判断法线贴图的 B 通道是否可信

    返回 (唯一值数, 与 sqrt(1-x²-y²) 的平均偏差)。唯一值很少 = B 通道没存数据。
    """
    try:
        import numpy as np
        from PIL import Image
        a = np.asarray(Image.open(path).convert('RGB')).astype(np.float64)
        R, G, B = a[:, :, 0], a[:, :, 1], a[:, :, 2]
        x = R / 255 * 2 - 1
        y = G / 255 * 2 - 1
        z = np.sqrt(1.0 - np.minimum(1.0, x * x + y * y))
        expect = z * 127.5 + 127.5
        return len(np.unique(B)), float(np.abs(B - expect).mean())
    except Exception:
        return -1, -1.0


# ---------------------------------------------------------------- 扫描
def scan_folder(root):
    """扫描文件夹，找出可装配的模型（有 .mesh 的）"""
    root = os.path.abspath(root)
    models = []
    for dirpath, dirnames, filenames in os.walk(root):
        meshes = [f for f in filenames if f.lower().endswith(".mesh")]
        for m in meshes:
            base = m[:-5]
            mp = os.path.join(dirpath, base + ".mesh")
            try:
                hdr = open(mp, "rb").read(0x18)
                vmaj, vmin = int.from_bytes(hdr[4:6], "little"), int.from_bytes(hdr[6:8], "little")
            except Exception:
                continue
            models.append({
                "name": base,
                "dir": dirpath,
                "rel": os.path.relpath(mp, root),
                "ver": "v%d.%d" % (vmaj, vmin),
                "size": os.path.getsize(mp),
                "has_gim": os.path.exists(os.path.join(dirpath, base + ".gim")),
                "has_mtg": os.path.exists(os.path.join(dirpath, base + ".mtg")),
                "bone": _bone_exist_flag(mp),
                "groups": _group_hint(base),
            })
    models.sort(key=lambda x: (not x["has_gim"], -x["size"]))
    return models


def _group_hint(base):
    """根据命名给个分类提示"""
    n = base.lower()
    if n.endswith("_bridge"):
        return "舰桥"
    if n.endswith("_jet"):
        return "引擎"
    if n.endswith("_lantu") or "lantu" in n:
        return "蓝图件"
    if n.endswith("_ad"):
        return "广告件"
    if "_gun_" in n or "_missile_" in n or "_cannon_" in n or "_pulse_" in n:
        return "武器"
    if n.startswith(("a_", "b_", "c_", "e_", "s_", "f_", "g_", "h_", "d_")):
        return "舰船"
    return "其他"


# ---------------------------------------------------------------- 组装
def build_model(root, name, include_subs=True, include_external=False, log=None,
                rename=None, fix_normal=True):
    """把模型组装成 glb bytes

    root:   解包根目录（模型可在其子目录）
    name:   模型名（不含扩展）—— 决定从磁盘上读哪些文件
    rename: 导出后的模型名（可选）。只改 glTF 内部的场景名/节点名/网格名/材质名，
            不影响从哪里读文件。留空则沿用原模型名。
    fix_normal: 是否重建法线贴图的 B(Z) 通道。**默认开**——
            NeoX 的 B 通道没存有效数据（引擎靠 sqrt(1-x²-y²) 算 Z），
            而 glTF 侧直接读 B，不修的话表面光照全错。
            留开关是为了 A/B 对比与排错。

    名字只是标识，glTF 的 skin 靠**索引**引用骨骼节点，所以改名不会破坏蒙皮绑定。
    """
    def L(msg):
        if log:
            log(msg)

    root = os.path.abspath(root)
    # 定位模型目录
    model_dir = None
    for dirpath, _, filenames in os.walk(root):
        if name + ".mesh" in filenames:
            model_dir = dirpath
            break
    if model_dir is None:
        raise FileNotFoundError("未找到模型 %s.mesh" % name)

    W = GX.GlbWriter()
    scene_nodes = []
    stats = {"meshes": 0, "tris": 0, "verts": 0, "materials": 0,
             "textures": 0, "missing_tex": [], "skipped": [],
             "skinned_meshes": 0, "bones": 0,
             "streams": {"position": False, "normal": False, "tangent": False,
                         "uv1": False, "uv2": False, "flag": False}}

    # ---- 贴图与材质缓存 ----
    mat_cache = {}

    def get_material(mtg_base, mat_label):
        if mtg_base in mat_cache:
            return mat_cache[mtg_base]
        mtg_path = os.path.join(model_dir, mtg_base + ".mtg")
        shader = None
        tex_slots = {}
        params = {}
        if os.path.exists(mtg_path):
            try:
                mt = NX.NeoXMtg(mtg_path)
                shader = mt.shader
                tex_slots = mt.texture_map()
                params = mt.params
            except Exception as e:
                L("  材质解析失败 %s: %s" % (mtg_base, e))

        def tex_index(slot, role):
            """找贴图：优先用 mtg 记录的路径，否则回退到命名约定 <base>_<role>"""
            p = None
            lst = tex_slots.get(slot) or []
            if lst:
                base = os.path.splitext(os.path.basename(lst[0]))[0]
                p = _find_texture(model_dir, base)
            if p is None:
                # 命名约定回退（NeoX 实际就是这个约定，已由 starship.hlsl 印证）
                p = _find_texture(model_dir, mtg_base + "_" + role)
            if p is None:
                p = _find_texture(model_dir, name + "_" + role)
            if p is None:
                stats["missing_tex"].append("%s_%s" % (mtg_base, role))
                return None
            # 法线贴图必须重建 B(Z) 通道，否则 glTF 侧光照全错
            if role == "n" and fix_normal:
                fixed = _rebuild_normal_b(p)
                if fixed is not None:
                    img = W.add_image(fixed, os.path.basename(p))
                    stats["textures"] += 1
                    stats["normal_fixed"] = stats.get("normal_fixed", 0) + 1
                    return W.add_texture(img)
            img = W.add_image(p, os.path.basename(p))
            stats["textures"] += 1
            return W.add_texture(img)

        t_diff = tex_index("diffuse", "d")
        t_orm = tex_index("orm", "m")
        t_nrm = tex_index("normal", "n")
        t_emi = tex_index("emissive", "e")

        mat = W.add_material(
            mat_label,
            base_color_tex=t_diff, orm_tex=t_orm, normal_tex=t_nrm, emissive_tex=t_emi,
            metallic=1.0 if t_orm else 0.35,
            roughness=1.0 if t_orm else 0.55,
            double_sided=False,
        )
        stats["materials"] += 1
        # 记录「实际绑定成功」的槽位（而非 mtg 声明的），前端据此显示
        bound = {}
        for role, idx in (("diffuse", t_diff), ("normal", t_nrm),
                          ("orm", t_orm), ("emissive", t_emi)):
            if idx is not None:
                bound[role] = True
        info = {"index": mat, "shader": shader, "bound": bound,
                "declared": {k: v[0].rsplit('/', 1)[-1]
                             for k, v in tex_slots.items() if v},
                "params": params}
        mat_cache[mtg_base] = info
        L("  材质 %s → 贴图 d=%s m=%s n=%s e=%s" % (
            mat_label, "✓" if t_diff is not None else "✗", "✓" if t_orm is not None else "✗",
            "✓" if t_nrm is not None else "✗", "✓" if t_emi is not None else "✗"))
        return info

    # ---- 单块网格 → glTF 节点 ----
    def add_part(part_name, part_mesh, transform=None, mtg_base=None):
        try:
            nm = NX.NeoXMesh(part_mesh)
        except Exception as e:
            stats["skipped"].append("%s: %s" % (part_name, e))
            L("  跳过 %s: %s" % (part_name, e))
            return None

        pos = nm.positions()
        idx = nm.indices()
        nrm = nm.normals()
        uv = nm.uvs()
        uv2 = nm.uv2()
        tan = nm.tangents()

        if pos is None or idx is None:
            stats["skipped"].append("%s: 缺少位置或索引" % part_name)
            return None

        # 索引越界保护
        keep = idx.max(axis=1) < len(pos)
        if not keep.all():
            L("  %s 剔除 %d 个越界面" % (part_name, int((~keep).sum())))
            idx = idx[keep]
        if len(idx) == 0:
            stats["skipped"].append("%s: 索引全越界" % part_name)
            return None

        # 坐标变换（NeoX 左手 Z前 → glTF 右手 -Z前）
        P = GX.nx_to_gltf_pos(pos)
        idx = GX.reverse_winding(idx)          # 绕向同步反转
        N = GX.nx_to_gltf_dir(nrm) if nrm is not None else None
        if N is None:
            N = np.zeros_like(P)
            N[:, 1] = 1.0

        # 索引去重压缩：NeoX 可能用 u16 存但顶点数 >65535
        use32 = len(P) > 65535
        idx_c = idx.astype(np.uint32 if use32 else np.uint16)

        # glTF 规范：primitive = { attributes:{...}, indices, material, mode }
        attrs = {"POSITION": W.add_accessor(P, 5126, "VEC3", 34962, minmax=True),
                 "NORMAL": W.add_accessor(N, 5126, "VEC3", 34962)}
        if uv is not None:
            attrs["TEXCOORD_0"] = W.add_accessor(uv.astype(np.float32), 5126, "VEC2", 34962)
        elif uv2 is not None:
            attrs["TEXCOORD_0"] = W.add_accessor(uv2.astype(np.float32), 5126, "VEC2", 34962)
        if uv2 is not None and uv is not None:
            attrs["TEXCOORD_1"] = W.add_accessor(uv2.astype(np.float32), 5126, "VEC2", 34962)
        if tan is not None and len(tan) == len(P):
            T4 = np.zeros((len(tan), 4), np.float32)
            T4[:, :3] = GX.nx_to_gltf_dir(tan[:, :3])
            T4[:, 3] = 1.0
            attrs["TANGENT"] = W.add_accessor(T4, 5126, "VEC4", 34962)

        prim = {
            "attributes": attrs,
            "indices": W.add_accessor(idx_c.ravel(), 5125 if use32 else 5123, "SCALAR", 34963),
            "mode": 4,
        }

        # 蒙皮：JOINTS_0 / WEIGHTS_0 + 骨骼节点树 + skin（v4.x/v3.x 顺序流才有）
        skin_idx = None
        bone_roots = []
        if nm.has_skin():
            try:
                skin_idx, bone_roots, nbone = _add_skin(W, nm, part_name)
                J, Wt, dead = GX.neo_skin_attributes(nm, nbone)
                attrs["JOINTS_0"] = W.add_accessor(J, 5121, "VEC4", 34962)
                attrs["WEIGHTS_0"] = W.add_accessor(Wt, 5126, "VEC4", 34962)
                stats["skinned_meshes"] += 1
                stats["bones"] += nbone
                L("  %-34s v%-6d f%-6d ★蒙皮 %d 骨骼%s" % (
                    part_name, len(P), len(idx), nbone,
                    "（%d 个无有效权重顶点已挂根骨骼）" % dead if dead else ""))
            except Exception as e:
                L("  %s 蒙皮导出失败，按刚体处理: %s" % (part_name, e))
                skin_idx = None

        # 材质
        mb = mtg_base or name
        info = get_material(mb, mb + "_mat")
        prim["material"] = info["index"]

        mesh_idx = W.add_mesh(part_name, [prim])
        mesh_node = W.add_node(name=part_name, mesh=mesh_idx, skin=skin_idx)

        if skin_idx is not None and bone_roots:
            # glTF 硬约束：蒙皮网格节点不能是骨骼节点的后代 → 用容器包一层
            node = W.add_node(name=part_name + "_rig",
                              children=[mesh_node] + bone_roots, matrix=transform)
        else:
            if transform is not None:
                W.nodes[mesh_node]["matrix"] = [float(x) for x in transform]
            node = mesh_node

        stats["meshes"] += 1
        stats["verts"] += len(P)
        stats["tris"] += len(idx)
        # 累积顶点流信息（供前端准确显示，不依赖 3D 场景）
        sv = stats["streams"]
        if pos is not None:      sv["position"] = True
        if nrm is not None:      sv["normal"] = True
        if tan is not None:      sv["tangent"] = True
        if uv is not None:       sv["uv1"] = True
        if uv2 is not None:      sv["uv2"] = True
        if nm.raw_streams.get(nm.S_FLAG) is not None: sv["flag"] = True
        if skin_idx is None:
            L("  %-34s v%-6d f%-6d 切线%s UV2%s" % (
                part_name, len(P), len(idx),
                "✓" if tan is not None else "✗", "✓" if uv2 is not None else "✗"))
        return node

    # ---- 主模型 ----
    L("装配 %s  (%s)" % (name, os.path.relpath(model_dir, root)))
    main_mesh = os.path.join(model_dir, name + ".mesh")
    gim = None
    gim_path = os.path.join(model_dir, name + ".gim")
    if os.path.exists(gim_path):
        try:
            gim = NX.NeoXGim(gim_path, name)
        except Exception as e:
            L("  gim 解析失败: %s" % e)

    root_node = add_part(name, main_mesh, None, name)
    if root_node is None:
        raise RuntimeError("主网格解析失败")
    scene_nodes.append(root_node)

    # 子部件（同目录）
    sub_nodes = []
    if include_subs:
        for suf, mount in (("_bridge", "bridge_100"), ("_jet", "jet"),
                           ("_lantu", None), ("_ad", None)):
            sp = os.path.join(model_dir, name + suf + ".mesh")
            if not os.path.exists(sp):
                continue
            tf = None
            if gim is not None and mount:
                mp = gim.mount_position(mount)
                if mp:
                    tf = _mount_to_matrix(mp)
            smtg = name + suf if os.path.exists(os.path.join(model_dir, name + suf + ".mtg")) else name
            n = add_part(name + suf, sp, tf, smtg)
            if n is not None:
                sub_nodes.append(n)

    # 外部引用（gim 里的 model/... 路径）
    ext_refs = []
    if include_external and gim is not None:
        for ref in gim.children:
            base = os.path.basename(ref)[:-4] if ref.endswith(".gim") else os.path.basename(ref)
            if base == name or base.startswith(name + "_"):
                continue
            ext_refs.append(base)
        # 在 root 内查找同名 mesh
        found = {}
        for dirpath, _, filenames in os.walk(root):
            for f in filenames:
                if f.endswith(".mesh"):
                    found.setdefault(f[:-5], os.path.join(dirpath, f))
        for b in dict.fromkeys(ext_refs):
            if b in found:
                n = add_part(b, found[b], None, b if os.path.exists(
                    os.path.join(os.path.dirname(found[b]), b + ".mtg")) else name)
                if n is not None:
                    sub_nodes.append(n)

    if sub_nodes:
        # 追加而非覆盖！蒙皮模型的 root_node 是 _rig 容器，
        # 它的 children 已经装着 [网格节点] + [骨骼根节点]，覆盖会让主网格变成孤儿节点，
        # 结果是场景里只渲染子部件、主网格完全不出现。
        W.nodes[root_node].setdefault("children", [])
        W.nodes[root_node]["children"].extend(sub_nodes)

    # 内部重命名（纯外观改动，不影响几何与蒙皮绑定）
    new_name = (rename or "").strip() or name
    if new_name != name:
        _rename_all(W, name, new_name)
        L("  内部名称 %s → %s" % (name, new_name))

    glb = W.to_glb(scene_nodes, scene_name=new_name,
                   extras={"source": "NeoX", "generator": "neox-studio",
                           "original_name": name,
                           "shader": mat_cache.get(name, {}).get("shader")})
    return glb, stats, {
        "mounts": len(gim.mounts) if gim else 0,
        "children_refs": len(gim.children) if gim else 0,
        "ext_refs": list(dict.fromkeys(ext_refs))[:40],
        "shader": mat_cache.get(name, {}).get("shader"),
        "texture_bound": mat_cache.get(name, {}).get("bound", {}),
        "texture_declared": mat_cache.get(name, {}).get("declared", {}),
        "skin_flag": _skin_flag(gim_path) if os.path.exists(gim_path) else None,
        "bone_exist": _bone_exist_flag(main_mesh),
        "name": name,
        "renamed_to": new_name if new_name != name else None,
    }


def _rename_all(W, old, new):
    """把 glTF 里所有以 old 开头的名称换成以 new 开头

    覆盖节点名 / 网格名 / 材质名 / skin 名。骨骼节点名形如 `<old>_bone01`，
    会一并变成 `<new>_bone01`，前缀替换即可保持可读性。
    """
    def rep(s):
        if not isinstance(s, str) or not s:
            return s
        if s == old:
            return new
        if s.startswith(old):
            return new + s[len(old):]
        return s

    for coll in (W.nodes, W.meshes, W.materials, W.skins, W.images, W.textures):
        for item in coll:
            if isinstance(item, dict) and "name" in item:
                item["name"] = rep(item["name"])


def _skin_flag(gim_path):
    """从 .gim 读 IsSkin4S（蒙皮标记）"""
    try:
        d = open(gim_path, 'rb').read()
        m = re.search(rb'IsSkin4S\x00', d)
        if not m:
            return None
        seg = d[m.end():m.end() + 12]
        for i in range(min(8, len(seg) - 1)):
            if seg[i] in (0, 1, 2, 3):
                return seg[i]
    except Exception:
        pass
    return None


def _bone_exist_flag(mesh_path):
    """读 .mesh 头 0x08 的 bone_exist 标记

    这是「本文件是否带骨骼」的开关：
      =0  → 无骨骼，分段表紧跟在 u32 偏移之后（比带骨骼少 1 字节）
      =1  → 骨骼区从 0x0C 起（v4.x 父级/关节索引为 u16，v3.x 为 u8）
      >1  → 骨骼区前多一段前缀表

    v4.x / v3.x 顺序流布局带真实蒙皮数据（关节索引 + 权重），已随 glTF 导出；
    v7.5 流表布局的舰船是纯刚体，无蒙皮。
    """
    try:
        d = open(mesh_path, 'rb').read(0x10)
        v = int.from_bytes(d[8:12], 'little')
        return v if 0 < v < 10000 else 0
    except Exception:
        return 0


def _mount_to_matrix(neo_pos):
    """NeoX 挂点位置 → glTF 4x4 矩阵（列主序）

    顶点已做过 (x,y,-z) 变换，子部件与主模型共用同一局部空间，故挂点只需平移。
    """
    x, y, z = float(neo_pos[0]), float(neo_pos[1]), float(neo_pos[2])
    tx, ty, tz = x, y, -z
    return [1, 0, 0, 0,
            0, 1, 0, 0,
            0, 0, 1, 0,
            tx, ty, tz, 1]


def _add_skin(W, nm, part_name):
    """把 NeoX 骨骼树写成 glTF 节点树 + skin

    NeoX 的骨骼矩阵是**绑定姿态世界矩阵**（行向量约定，平移在最后一行），
    所以局部矩阵靠 world·inv(parentWorld) 反推，逆绑定矩阵直接取 world 的逆。

    返回 (skin 索引, 根骨骼节点索引列表, 骨骼数)
    """
    names = nm.bone_names() or []
    parents = nm.bone_parents() or []
    mats = nm.bone_matrices()
    if not names or mats is None:
        raise ValueError('缺少骨骼数据')

    world = GX.neo_bone_world_to_gltf(mats)          # 已换手到 glTF 坐标系
    local, children, roots = GX.neo_bone_hierarchy(parents, world)
    n = len(world)

    node_of = []
    for i in range(n):
        nmn = '%s_%s' % (part_name, names[i] or ('bone%03d' % i))
        node_of.append(W.add_node(name=nmn, children=children[i] or None,
                                  matrix=GX.mat_row_to_gltf_flat(local[i])))

    ibm = np.stack([np.linalg.inv(world[i]) for i in range(n)]).astype(np.float32)
    ibm_acc = W.add_accessor(ibm, 5126, "MAT4")
    skeleton = node_of[roots[0]] if roots else None
    skin = W.add_skin(node_of, ibm_acc, skeleton=skeleton, name=part_name + '_skin')
    return skin, [node_of[r] for r in roots], n
