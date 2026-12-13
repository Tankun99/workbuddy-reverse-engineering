# -*- coding: utf-8 -*-
r"""阶段 6~7：分类表驱动导出 OBJ + 贴图，含缺图校验与别名补齐

用法:
    python export_vehicles.py <data.unity3d> <_mesh_paths.pkl> <_vehicles.json> <输出根> [--category 分类表.json]

分类表 JSON 格式（不传则用内置示例）:
{
  "Fighters": {
     "USA": ["A10", "F22", "F117ANighthawk"],
     "Russia": ["SU57"]
  },
  "Warships": {
     "China": ["Type055", "Type052D"]
  }
}

贴图别名 JSON（可选，用于修正连字符/下划线差异）:
{ "H-18": ["H18"], "TU95MS": ["Tu-95MS"] }
"""
import os, io, re, sys, json, time, pickle, argparse, collections

FX_MESH_RX = re.compile(
    r'(?:OutlineEffectMesh|_Glass_\d?_LOD|_Flare|_Glow|JetFlame|SmokeTrail|CapturePoint'
    r'|ReflectionLamps|Collision|_Baked|_physics|_Blur)', re.I)

# 导弹/武器排除
MISSILE_RX = re.compile(
    r'^(?:AGM|AIM|R-?\d|Kh|X-?\d|GBU|FAB|KAB|UPCMFab|Mark-?\d|Marte|MANSUP'
    r'|Hyunmoo|HOSBO|Hellspike|IRISTFCAAM|Ikara|KEPD|KGGB|LARK|MAST|Mace|Paveway|Pike|Pralay'
    r'|Rim-?\d|SAAW|SAM\d|SM-?\d|Shtil|Splinter|TS\d|Type12|Type17|Type90|Waverider|X38|X41'
    r'|Zuni|D21|C5NAR|CM-506|FEANIX|EMP|FT-9|BA-?\d|AR-\d|Torpedo|Mine)$', re.I)


def norm(s):
    """连字符/下划线归一化，用于贴图匹配"""
    return re.sub(r'[-_\s]', '', (s or '')).lower()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('unity3d')
    ap.add_argument('pkl')
    ap.add_argument('vehjson')
    ap.add_argument('outroot')
    ap.add_argument('--category', default=None, help='分类表 JSON')
    ap.add_argument('--alias', default=None, help='贴图别名 JSON')
    ap.add_argument('--no-tex', action='store_true')
    ap.add_argument('--only', default=None, help='只导出某类别')
    args = ap.parse_args()

    import UnityPy
    from UnityPy.export.MeshExporter import export_mesh_obj

    t0 = time.time()
    d = pickle.load(open(args.pkl, 'rb'))
    recs = d['recs']
    tex_name = d['tex_name']
    veh = json.load(io.open(args.vehjson, 'r', encoding='utf-8'))
    cat = json.load(io.open(args.category, 'r', encoding='utf-8')) if args.category else {}
    alias = json.load(io.open(args.alias, 'r', encoding='utf-8')) if args.alias else {}

    # 型号 -> (kind, country)
    mapping = {}
    for kind, bycountry in cat.items():
        for country, names in bycountry.items():
            for n in names:
                mapping[n.lower()] = (kind, country)

    groups = collections.defaultdict(set)
    unclassified = []
    for name, info in veh.items():
        k = name.lower()
        if MISSILE_RX.match(name):
            continue
        if k not in mapping:
            unclassified.append(name)
            continue
        groups[mapping[k]].update(info['mesh_ids'])

    # 战舰补充：从顶层 GO 名反查
    shipmap = {n.lower(): (k, c) for k, bc in cat.items() for c, ns in bc.items() for n in ns}
    for p, mn, mid in recs:
        if not p:
            continue
        top = p.split('/')[0].strip()
        t = re.sub(r'_LOD\d$', '', top)
        t = re.sub(r'^Skin_', '', t)
        if t.lower() in shipmap:
            groups[shipmap[t.lower()]].add(mid)

    print("=== 归类 ===")
    tot = 0
    for c in sorted(groups):
        n = len(groups[c])
        tot += n
        print("  %-12s %-13s %-24s mesh=%d" % (c[0], c[1], c[2], n))
    print("  类别数=%d  Mesh 合计=%d" % (len(groups), tot))
    if unclassified:
        print("  未归类=%d %s" % (len(unclassified), sorted(unclassified)[:30]))

    print("\n加载 %s ..." % args.unity3d)
    env = UnityPy.load(args.unity3d)
    obj_by_id = {}
    for obj in env.objects:
        if obj.type.name in ('Mesh', 'Texture2D'):
            obj_by_id[obj.path_id] = obj
    print("对象 %d (%.1fs)" % (len(obj_by_id), time.time() - t0))

    # 贴图索引：归一化前缀 -> [(id, 原名)]
    texidx = collections.defaultdict(list)
    for tid, tn in tex_name.items():
        s = str(tn).strip()
        if not s:
            continue
        base = re.sub(r'_(?:A|N|MGC|EM|WPN_MGC|WPN|Mask|ALPHA|Alpha|E|D)$', '', s)
        texidx[norm(base)].append((tid, s))

    def find_tex(model):
        keys = [norm(model)]
        for a in alias.get(model, []):
            keys.append(norm(a))
        out = []
        for k in keys:
            if k in texidx:
                out.extend(texidx[k])
                continue
            # 前缀/包含 兜底
            for base, lst in texidx.items():
                if base.startswith(k) or k.startswith(base):
                    out.extend(lst)
        return out

    manifest = []
    KINDS = list(cat.keys())
    for c in sorted(groups, key=lambda x: (KINDS.index(x[0]) if x[0] in KINDS else 99, x[1], x[2])):
        kind, country, model = c
        if args.only and kind != args.only:
            continue
        outdir = os.path.join(args.outroot, kind, country, model)
        os.makedirs(outdir, exist_ok=True)
        used = collections.Counter()
        n_ok = 0
        for mid in sorted(groups[c]):
            obj = obj_by_id.get(mid)
            if not obj:
                continue
            try:
                mesh = obj.read()
                mname = (getattr(mesh, 'm_Name', '') or '').strip()
                if FX_MESH_RX.search(mname):
                    continue
                raw = re.sub(r'[^A-Za-z0-9_.\-]', '_', mname or ('mesh_%d' % mid))
                if used[raw] > 0:
                    raw = '%s_%02d' % (raw, used[raw] + 1)
                used[raw] += 1
                txt = export_mesh_obj(mesh)
                if not txt:
                    continue
                nv = txt.count("\nv ") + (1 if txt.startswith("v ") else 0)
                ntri = txt.count("\nf ") + (1 if txt.startswith("f ") else 0)
                if not nv:
                    continue
                fp = os.path.join(outdir, raw + '.obj')
                with io.open(fp, 'w', encoding='utf-8') as f:
                    f.write(txt)
                n_ok += 1
                manifest.append((kind, country, model, raw, nv, ntri, fp))
            except Exception:
                pass

        ntex = 0
        if not args.no_tex:
            cands = find_tex(model)
            if cands:
                tdir = os.path.join(outdir, 'textures')
                os.makedirs(tdir, exist_ok=True)
                for tid, tname in cands:
                    tobj = obj_by_id.get(tid)
                    if not tobj:
                        continue
                    try:
                        img = tobj.read().image
                        if img is None:
                            continue
                        safe = re.sub(r'[^A-Za-z0-9_.\-]', '_', str(tname).strip())
                        img.save(os.path.join(tdir, safe + '.png'))
                        ntex += 1
                    except Exception:
                        pass
        print("  %-12s %-13s %-24s obj=%-4d tex=%d" % (kind, country, model, n_ok, ntex))

    mf = os.path.join(args.outroot, '_MANIFEST.tsv')
    with io.open(mf, 'w', encoding='utf-8') as f:
        f.write("kind\tcountry\tmodel\tmesh\tverts\ttris\tfile\n")
        for r in sorted(manifest):
            f.write("\t".join(str(x) for x in r) + "\n")
    print("\n完成: %d OBJ → %s  (%.1fs)" % (len(manifest), mf, time.time() - t0))


if __name__ == '__main__':
    main()
