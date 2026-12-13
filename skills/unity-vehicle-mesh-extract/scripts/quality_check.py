# -*- coding: utf-8 -*-
r"""组装版质检（第二轮）：一致性 / UV / PBR 材质。

在 _quality_check.py 基础上增加：
  - uvparts / texparts 覆盖率统计
  - 抽样 GLB 回读，验证 UV 与 baseColorTexture 是否真的写进文件
  - 完全无 UV / 完全无贴图的型号清单
"""
import os, io, random, collections
import numpy as np

R = r"D:\xdjz\model_assembled"
MAN = os.path.join(R, "_ASSEMBLY_MANIFEST.tsv")

rows = []
with io.open(MAN, encoding='utf-8') as f:
    hdr = f.readline().rstrip("\n").split("\t")
    for ln in f:
        p = ln.rstrip("\n").split("\t")
        if len(p) == len(hdr):
            rows.append(dict(zip(hdr, p)))
print("manifest 行数 = %d" % len(rows))
print("列 = %s" % hdr)


def gi(r, k):
    try:
        return int(r.get(k) or 0)
    except Exception:
        return 0


# ---- 1. manifest 与磁盘目录一致性 ----
dirs = set()
for k in ('Warships', 'Fighters', 'Helicopters', 'Drones', 'Bombers'):
    d = os.path.join(R, k)
    if not os.path.isdir(d):
        continue
    for c in os.listdir(d):
        for m in os.listdir(os.path.join(d, c)):
            dirs.add((k, c, m))
mkeys = {(r['kind'], r['country'], r['model']) for r in rows}
print("\n磁盘型号目录 = %d / manifest 唯一键 = %d" % (len(dirs), len(mkeys)))
print("  manifest 有磁盘无 =", len(mkeys - dirs))
print("  磁盘有 manifest 无 =", len(dirs - mkeys), sorted(dirs - mkeys)[:6])

# ---- 2. 覆盖率 ----
pt = sum(gi(r, 'parts') for r in rows)
up = sum(gi(r, 'uvparts') for r in rows)
tp = sum(gi(r, 'texparts') for r in rows)
vv = sum(gi(r, 'verts') for r in rows)
tt = sum(gi(r, 'tris') for r in rows)
print("\n部件总数 = %d" % pt)
print("  带 UV   = %d (%.1f%%)" % (up, 100.0 * up / max(1, pt)))
print("  带贴图  = %d (%.1f%%)" % (tp, 100.0 * tp / max(1, pt)))
print("顶点 = %d   三角面 = %d" % (vv, tt))

kind_cnt = collections.Counter(r['kind'] for r in rows)
print("分类:", dict(kind_cnt))
ctry = collections.Counter(r['country'] for r in rows)
print("国家数 = %d  Unknown = %d" % (len(ctry), ctry.get('Unknown', 0)))

nouv = [r['model'] for r in rows if gi(r, 'uvparts') == 0]
notex = [r['model'] for r in rows if gi(r, 'texparts') == 0]
print("\n★ 完全无 UV 的型号 = %d %s" % (len(nouv), nouv[:10]))
print("★ 完全无贴图的型号 = %d %s" % (len(notex), notex[:20]))

low = [(r['model'], gi(r, 'uvparts'), gi(r, 'parts'), gi(r, 'texparts'))
       for r in rows if gi(r, 'parts') and gi(r, 'uvparts') / gi(r, 'parts') < 0.5]
print("UV 覆盖率 < 50%% 的型号 = %d %s" % (len(low), low[:10]))

# ---- 3. 抽样回读 GLB ----
import trimesh
random.seed(3)
sample = random.sample(rows, min(40, len(rows)))
bad = []
n_geo = n_uv = n_mat = 0
n_blend = n_hull_blend = 0
for r in sample:
    p = os.path.join(R, r['kind'], r['country'], r['model'], r['model'] + '.glb')
    if not os.path.exists(p):
        bad.append((r['model'], 'glb 缺失'))
        continue
    try:
        sc = trimesh.load(p, force='scene')
    except Exception as e:
        bad.append((r['model'], '读取失败: %s' % str(e)[:50]))
        continue
    gs = list(sc.geometry.items())
    if len(gs) != gi(r, 'parts'):
        bad.append((r['model'], '节点数 %d != parts %d' % (len(gs), gi(r, 'parts'))))
    for nm, g in gs:
        n_geo += 1
        uv = getattr(g.visual, 'uv', None)
        if uv is not None and len(uv):
            n_uv += 1
        m = getattr(g.visual, 'material', None)
        if m is not None and getattr(m, 'baseColorTexture', None) is not None:
            n_mat += 1
        am = str(getattr(m, 'alphaMode', None) or 'OPAQUE').upper() if m is not None else 'OPAQUE'
        if am == 'BLEND':
            n_blend += 1
            # 大块几何被判 BLEND = 危险（船体会变半透明）
            if len(g.vertices) > 200:
                n_hull_blend += 1
                bad.append((r['model'], '大几何块 %s 被判定 BLEND（%d 顶点）' % (nm, len(g.vertices))))
print("\n抽样 GLB 回读: %d 型号 / %d 几何块" % (len(sample), n_geo))
print("  带 UV            = %d (%.1f%%)" % (n_uv, 100.0 * n_uv / max(1, n_geo)))
print("  带 baseColorTex  = %d (%.1f%%)" % (n_mat, 100.0 * n_mat / max(1, n_geo)))
print("  alphaMode=BLEND  = %d   （其中大几何块 %d，应为 0）" % (n_blend, n_hull_blend))
print("  异常 = %d" % len(bad))
for b in bad[:8]:
    print("     %s -> %s" % b)

# ---- 3b. 全量扫描：卡片型特效平面的 alphaMode 必须是 BLEND ----
import struct, json
n_card = n_card_ok = 0
card_bad = []
for r in rows:
    p = os.path.join(R, r['kind'], r['country'], r['model'], r['model'] + '.glb')
    if not os.path.exists(p):
        continue
    try:
        raw = open(p, 'rb').read()
        ln = struct.unpack('<I', raw[12:16])[0]
        d = json.loads(raw[20:20 + ln].decode('utf-8'))
    except Exception:
        continue
    mats = d.get('materials', [])
    for n in d.get('nodes', []):
        nm = n.get('name') or ''
        if not (nm.endswith('_Blur') or nm.endswith('_alpha')):
            continue
        mi = n.get('mesh')
        if mi is None:
            continue
        prim = d['meshes'][mi]['primitives'][0]
        verts = d['accessors'][prim['attributes']['POSITION']]['count']
        if verts > 8:
            continue
        n_card += 1
        mi_mat = prim.get('material')
        mm = mats[mi_mat] if (mi_mat is not None and mi_mat < len(mats)) else {}
        if str(mm.get('alphaMode', 'OPAQUE')).upper() == 'BLEND':
            n_card_ok += 1
        else:
            card_bad.append((r['model'], nm, verts))
print("\n卡片型特效平面（*_Blur / *_alpha，<=8 顶点）= %d" % n_card)
print("  已标 BLEND = %d (%.1f%%)" % (n_card_ok, 100.0 * n_card_ok / max(1, n_card)))
print("  漏标 = %d %s" % (len(card_bad), card_bad[:8]))


# ---- 4. 体积 ----
tot = nf = 0
big = []
for root, d, fs in os.walk(R):
    for f in fs:
        p = os.path.join(root, f)
        s = os.path.getsize(p)
        tot += s
        nf += 1
        if s > 60 * 1024 * 1024:
            big.append((os.path.relpath(p, R), s / 1024 / 1024))
print("\n总体积 = %.2f GB   文件数 = %d" % (tot / 1024 ** 3, nf))
print("超过 60MB 的单个文件 = %d %s" % (len(big), [(a, round(b, 1)) for a, b in big[:5]]))
