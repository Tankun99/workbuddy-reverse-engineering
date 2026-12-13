# -*- coding: utf-8 -*-
r"""清点所有 alphaMode=BLEND 的部件（型号 / 节点名 / 顶点数 / 材质名）。"""
import os, glob, json, struct, collections

R = r"D:\xdjz\model_assembled"
rows = []
for p in sorted(glob.glob(os.path.join(R, '**', '*.glb'), recursive=True)):
    model = os.path.splitext(os.path.basename(p))[0]
    try:
        raw = open(p, 'rb').read()
        ln = struct.unpack('<I', raw[12:16])[0]
        d = json.loads(raw[20:20 + ln].decode('utf-8'))
    except Exception as e:
        print('  读取失败', model, str(e)[:50])
        continue
    mats = d.get('materials', [])
    for n in d.get('nodes', []):
        mi = n.get('mesh')
        if mi is None:
            continue
        prim = d['meshes'][mi]['primitives'][0]
        mm_i = prim.get('material')
        mm = mats[mm_i] if (mm_i is not None and mm_i < len(mats)) else {}
        if str(mm.get('alphaMode', 'OPAQUE')).upper() != 'BLEND':
            continue
        verts = d['accessors'][prim['attributes']['POSITION']]['count']
        rows.append((model, n.get('name') or '', verts, mm.get('name') or ''))

print("alphaMode=BLEND 的部件总数 =", len(rows))
print("涉及型号 =", len({r[0] for r in rows}))
print()
print("%-22s %-38s %6s  %s" % ('型号', '节点名', '顶点', '材质名'))
for r in sorted(rows):
    print("%-22s %-38s %6d  %s" % r)
print()
card = [r for r in rows if r[2] <= 8]
print("其中卡片型（<=8 顶点）= %d" % len(card))
print("非卡片型 = %d" % (len(rows) - len(card)))
