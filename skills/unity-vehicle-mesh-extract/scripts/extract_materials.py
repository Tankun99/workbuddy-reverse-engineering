# -*- coding: utf-8 -*-
r"""提取渲染器 -> 材质 -> 贴图 的真实引用链。

为什么不靠文件名猜：载具贴图命名存在大量变体（Osprey -> Osprey_Remaster_A、
Lynx -> SuperLynx_A、BlueShark -> DCNS_Blue_Shark_A），纯字符串匹配会静默丢图。
材质引用是权威答案。

Unity Standard shader 槽位与我们的后缀一一对应：
    _MainTex          -> A     (Albedo)
    _BumpMap          -> N     (Normal)
    _MetallicGlossMap -> MGC   (Metallic / Gloss)
    _EmissionMap      -> EM    (Emission)
    _OcclusionMap     -> AO

输出 _materials.pkl:
    renderer_mats : {gameobject_id: [material_id, ...]}
    mat_slots     : {material_id: {slot_name: texture2d_id}}
    mat_name      : {material_id: material_name}
    tex_name      : {texture2d_id: texture_name}
    mat_blend     : {material_id: (mode, src, dst, zwrite, render_queue)}
                    mode: 0=Opaque 1=Cutout 2=Fade 3=Transparent（Unity Standard 约定）
                    render_queue >= 3000 也是透明的强信号
"""
import os, sys, pickle, collections

import UnityPy

UNITY3D = r"D:\xdjz\_work\data.unity3d"
TEXPKL = r"D:\xdjz\_mesh_paths.pkl"
OUT = r"D:\xdjz\_materials.pkl"

env = UnityPy.load(UNITY3D)
print("env loaded", flush=True)

renderer_mats = {}
mat_slots = {}
mat_name = {}
mat_blend = {}
slot_names = collections.Counter()
mode_dist = collections.Counter()
rq_dist = collections.Counter()
blend_dist = collections.Counter()
n_mat = n_rend = n_ski = 0


def _kv(item):
    try:
        k, v = item
    except Exception:
        return None, None
    if hasattr(k, 'name'):
        k = k.name
    return str(k), v


for obj in env.objects:
    t = obj.type.name
    if t == 'Material':
        n_mat += 1
        try:
            m = obj.read()
        except Exception:
            continue
        mat_name[obj.path_id] = getattr(m, 'm_Name', '') or ''
        d = {}
        fv = {}
        sp = getattr(m, 'm_SavedProperties', None)
        if sp is not None:
            for item in (sp.m_TexEnvs or []):
                if not item:
                    continue
                key, envobj = _kv(item)
                if key is None:
                    continue
                tex = getattr(envobj, 'm_Texture', None)
                tid = getattr(tex, 'path_id', 0) if tex is not None else 0
                if not tid:
                    continue
                d[key] = tid
                slot_names[key] += 1
            for item in (getattr(sp, 'm_Floats', None) or []):
                key, v = _kv(item)
                if key is not None:
                    fv[key] = v
        if d:
            mat_slots[obj.path_id] = d
        rq = getattr(m, 'm_CustomRenderQueue', None)
        try:
            rq = int(rq)
        except Exception:
            rq = -1
        mode = int(fv.get('_Mode', 0) or 0)
        src = int(fv.get('_SrcBlend', 1) or 1)
        dst = int(fv.get('_DstBlend', 0) or 0)
        zw = int(fv.get('_ZWrite', 1) or 1)
        mat_blend[obj.path_id] = (mode, src, dst, zw, rq)
        mode_dist[mode] += 1
        rq_dist['>=3000' if rq >= 3000 else ('500-2999' if rq >= 500 else str(rq))] += 1
        if mode in (2, 3) or (src, dst) != (1, 0) or zw == 0:
            blend_dist['透明类'] += 1
        elif mode == 1:
            blend_dist['AlphaTest'] += 1
        else:
            blend_dist['不透明'] += 1
        if n_mat % 1000 == 0:
            print("  Material", n_mat, flush=True)
    elif t in ('MeshRenderer', 'SkinnedMeshRenderer'):
        if t == 'MeshRenderer':
            n_rend += 1
        else:
            n_ski += 1
        try:
            r = obj.read()
        except Exception:
            continue
        go = getattr(r, 'm_GameObject', None)
        gid = getattr(go, 'path_id', 0) if go is not None else 0
        if not gid:
            continue
        ms = []
        for p in (r.m_Materials or []):
            mid = getattr(p, 'path_id', 0) if p is not None else 0
            if mid:
                ms.append(mid)
        if ms:
            renderer_mats.setdefault(gid, []).extend(ms)
        if (n_rend + n_ski) % 20000 == 0:
            print("  Renderer", n_rend + n_ski, flush=True)

# 贴图名索引（已有，无需重扫 Texture2D）
with open(TEXPKL, 'rb') as f:
    P = pickle.load(f)
tex_name = P['tex_name']

# 只保留真的指向贴图的 id
valid = set(tex_name.keys())
for mid, d in list(mat_slots.items()):
    d2 = {k: v for k, v in d.items() if v in valid}
    if d2:
        mat_slots[mid] = d2
    else:
        del mat_slots[mid]

print()
print("Material = %d（有贴图槽 %d）" % (n_mat, len(mat_slots)))
print("MeshRenderer = %d / SkinnedMeshRenderer = %d" % (n_rend, n_ski))
print("有材质的 GameObject = %d" % len(renderer_mats))
print()
print("槽位名分布 top20:")
for k, c in slot_names.most_common(20):
    print("   %-28s %d" % (k, c))
print()
print("_Mode 分布 = %s" % dict(mode_dist))
print("RenderQueue 分布 = %s" % dict(rq_dist))
print("混合类别 = %s" % dict(blend_dist))

with open(OUT, 'wb') as f:
    pickle.dump({'renderer_mats': renderer_mats, 'mat_slots': mat_slots,
                 'mat_name': mat_name, 'tex_name': tex_name,
                 'mat_blend': mat_blend}, f, protocol=4)
print("\n已写出", OUT, "%.1f MB" % (os.path.getsize(OUT) / 1024 / 1024))
