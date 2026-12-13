# -*- coding: utf-8 -*-
r"""阶段 4~5：建 mesh→GameObject 路径索引 + 结构件聚类识别载具

用法:
    python vehicle_detect.py <data.unity3d> [输出目录]

产出:
    <输出目录>/_mesh_paths.pkl      # recs / mesh_name / tex_name / meshfilter / skinned
    <输出目录>/_vehicles.json       # {型号名: {mesh_total, mesh_ids, struct, nparts}}
"""
import os, io, re, sys, json, pickle, collections

SCENE_RX = re.compile(
    r'(?:Nordic|Mediterrian|Italian_island|Caspian|Sandstone|Viking|Coral|Island|island|'
    r'pier|rocky|coast|zone_|Village|City|Abandoned|Lighthouse|OceanBuoy|Oil_|/water|/Path|'
    r'CLS_|projectile|Projec|Foam|BigSplash|Rising_|CapturePoint|DetectionPoint|FirePoint|'
    r'Icon|Blackout|/Text|Text$|ButtonClose|DescriptionText|RewardSource|TitleLayout|'
    r'TipText|ValueText|StatisticName|ActiveLayout|/Count|Progress|Label|Badge|Emblem|'
    r'Lollipop|Miniature|/Land|Beach|Cliff|Mountain|Tree|bush|grass|road|wall|bldg'
    r'|Background|Bone|Holder|Antenna |Antena|/Mesh|Body$|Skybox|Cloud|Fog|Effect|Vfx'
    r'|OutlineEffect|Reflection|Lamp|Light$)', re.I)

# 结构件 -> 归类标签
STRUCT_TAGS = [
    ('chassis', ('chassis',)),
    ('wing',    ('wing', 'backwing', 'back_wing', 'frontwing')),
    ('flap',    ('flap',)),
    ('eleron',  ('eleron', 'aileron')),
    ('hatch',   ('hatch',)),
    ('rotor',   ('rotor', 'blade')),
    ('glass',   ('glass',)),
    ('gear',    ('gear',)),
    ('hull',    ('hull', 'fuselage')),
    ('driver',  ('driver',)),
    ('engine',  ('engine',)),
]
CORE = {'chassis', 'wing', 'flap', 'eleron', 'hatch', 'rotor', 'glass', 'gear', 'hull'}


def build_index(unity3d):
    import UnityPy
    env = UnityPy.load(unity3d)

    go_name, go_parent = {}, {}
    meshfilter, skinned = {}, {}
    mesh_name, tex_name = {}, {}

    for obj in env.objects:
        t = obj.type.name
        try:
            if t == 'GameObject':
                d = obj.read()
                go_name[obj.path_id] = getattr(d, 'm_Name', '') or ''
            elif t == 'Transform':
                d = obj.read()
                go_parent[getattr(d.m_GameObject, 'path_id', 0)] = getattr(d.m_Father, 'path_id', 0)
            elif t == 'MeshFilter':
                d = obj.read()
                meshfilter[obj.path_id] = (getattr(d.m_GameObject, 'path_id', 0),
                                           getattr(d.m_Mesh, 'path_id', 0))
            elif t == 'SkinnedMeshRenderer':
                d = obj.read()
                skinned[obj.path_id] = (getattr(d.m_GameObject, 'path_id', 0),
                                        getattr(d.m_Mesh, 'path_id', 0))
            elif t == 'Mesh':
                mesh_name[obj.path_id] = (getattr(obj.read(), 'm_Name', '') or '').strip()
            elif t == 'Texture2D':
                tex_name[obj.path_id] = (getattr(obj.read(), 'm_Name', '') or '').strip()
        except Exception:
            continue

    def full_path(gid, maxdepth=20):
        parts, seen, cur = [], set(), gid
        for _ in range(maxdepth):
            if cur in seen or cur == 0:
                break
            seen.add(cur)
            nm = go_name.get(cur, '')
            if nm:
                parts.append(nm)
            cur = go_parent.get(cur, 0)
        return "/".join(reversed(parts))

    recs = []
    for gid, mid in meshfilter.values():
        recs.append((full_path(gid), mesh_name.get(mid, ''), mid))
    for gid, mid in skinned.values():
        recs.append((full_path(gid), mesh_name.get(mid, ''), mid))

    return {
        'recs': recs,
        'mesh_name': mesh_name,
        'tex_name': tex_name,
        'meshfilter': meshfilter,
        'skinned': skinned,
    }


def classify_struct(parts):
    low = set(x.lower() for x in parts)
    st = set()
    for tag, keys in STRUCT_TAGS:
        for k in low:
            if k.startswith(keys):
                st.add(tag)
                break
    return st


def detect_vehicles(recs):
    groups = collections.defaultdict(set)
    partmap = collections.defaultdict(set)
    for p, mn, mid in recs:
        m = (mn or '').strip()
        if not m:
            continue
        if SCENE_RX.search(p or ''):
            continue
        mm = re.match(r'^([A-Za-z][A-Za-z0-9\-\.\']{1,48}?)_(.+)$', m)
        if mm:
            pre, part = mm.group(1), mm.group(2)
        else:
            pre, part = m, '__self__'
        groups[pre].add(mid)
        partmap[pre].add(part)

    veh = {}
    for pre, mids in groups.items():
        st = classify_struct(partmap[pre])
        has_c = 'chassis' in st
        has_h = 'hull' in st
        ncore = len(st & CORE)
        ok = (has_c and ncore >= 2) or (has_h and len(mids) >= 2 and ncore >= 2)
        if ok:
            veh[pre] = {
                'mesh_total': len(mids),
                'mesh_ids': sorted(mids),
                'struct': sorted(st),
                'nparts': len(partmap[pre]),
            }
    return veh


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    u3d = sys.argv[1]
    outdir = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(u3d)
    os.makedirs(outdir, exist_ok=True)

    print("加载 %s ..." % u3d)
    d = build_index(u3d)
    print("recs=%d  mesh=%d  tex=%d" % (len(d['recs']), len(d['mesh_name']), len(d['tex_name'])))

    pk = os.path.join(outdir, '_mesh_paths.pkl')
    with io.open(pk, 'wb') as f:
        pickle.dump(d, f, protocol=4)
    print("写出 %s" % pk)

    veh = detect_vehicles(d['recs'])
    print("识别载具 %d 型" % len(veh))
    vj = os.path.join(outdir, '_vehicles.json')
    with io.open(vj, 'w', encoding='utf-8') as f:
        f.write(json.dumps(veh, ensure_ascii=False, indent=1))
    print("写出 %s" % vj)

    print("\n--- 各型号 mesh 数 Top 40 ---")
    for k in sorted(veh, key=lambda x: -veh[x]['mesh_total'])[:40]:
        print("  %-34s mesh=%-4d struct=%s" % (k, veh[k]['mesh_total'], ",".join(veh[k]['struct'])))


if __name__ == '__main__':
    main()
