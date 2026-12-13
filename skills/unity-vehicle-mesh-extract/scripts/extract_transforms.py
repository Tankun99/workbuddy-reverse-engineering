# -*- coding: utf-8 -*-
r"""提取 Transform 层级 + mesh 宿主关系（供组装使用）

输出 D:\xdjz\_transforms.pkl:
  go_name    : {go_id: name}
  go_tfm     : {go_id: tfm_id}
  tfm        : {tfm_id: (father_tfm_id, (px,py,pz), (qx,qy,qz,qw), (sx,sy,sz))}
  go_meshes  : {go_id: [(mesh_id, kind)]}   kind in {'mf','skin'}
  mesh_name  : {mesh_id: name}
  mesh_bones : {mesh_id: [bone_tfm_id...]}   仅 skinned
"""
import os, time, pickle, collections
import UnityPy

UNITY3D = r"D:\xdjz\_work\data.unity3d"
OUTPKL = r"D:\xdjz\_transforms.pkl"

t0 = time.time()
print("loading...")
env = UnityPy.load(UNITY3D)
print("loaded %.0fs" % (time.time() - t0))

go_name = {}
go_tfm = {}
tfm = {}
go_meshes = collections.defaultdict(list)
mesh_name = {}
mesh_bones = {}
n = 0
err = 0


def v3(v):
    return (float(v.x), float(v.y), float(v.z))


def q4(q):
    return (float(q.x), float(q.y), float(q.z), float(q.w))


for obj in env.objects:
    t = obj.type.name
    if t not in ('GameObject', 'Transform', 'RectTransform', 'MeshFilter',
                 'SkinnedMeshRenderer', 'Mesh'):
        continue
    n += 1
    if n % 200000 == 0:
        print("  scanned %d  %.0fs" % (n, time.time() - t0))
    try:
        d = obj.read()
        if t == 'GameObject':
            go_name[obj.path_id] = d.m_Name or ''
            for c in (d.m_Components or []):
                try:
                    ct = c.type.name
                    if ct in ('Transform', 'RectTransform'):
                        go_tfm[obj.path_id] = c.path_id
                except Exception:
                    pass
        elif t in ('Transform', 'RectTransform'):
            f = d.m_Father
            tfm[obj.path_id] = (
                (f.path_id if f else 0),
                v3(d.m_LocalPosition),
                q4(d.m_LocalRotation),
                v3(d.m_LocalScale),
            )
        elif t == 'MeshFilter':
            m = d.m_Mesh
            if m:
                gid = d.m_GameObject.path_id
                go_meshes[gid].append((m.path_id, 'mf'))
        elif t == 'SkinnedMeshRenderer':
            m = d.m_Mesh
            if m:
                gid = d.m_GameObject.path_id
                go_meshes[gid].append((m.path_id, 'skin'))
                try:
                    bl = [b.path_id for b in (d.m_Bones or [])]
                    if bl:
                        mesh_bones[m.path_id] = bl
                except Exception:
                    pass
        elif t == 'Mesh':
            mesh_name[obj.path_id] = getattr(d, 'm_Name', '') or ''
    except Exception:
        err += 1

print("go_name=%d go_tfm=%d tfm=%d go_meshes=%d mesh=%d bones=%d err=%d  %.0fs" % (
    len(go_name), len(go_tfm), len(tfm), len(go_meshes), len(mesh_name),
    len(mesh_bones), err, time.time() - t0))

with open(OUTPKL, 'wb') as f:
    pickle.dump({
        'go_name': go_name, 'go_tfm': go_tfm, 'tfm': tfm,
        'go_meshes': dict(go_meshes), 'mesh_name': mesh_name,
        'mesh_bones': mesh_bones,
    }, f, protocol=4)
print("WROTE", OUTPKL)
