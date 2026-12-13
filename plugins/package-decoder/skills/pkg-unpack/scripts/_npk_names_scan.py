# -*- coding: utf-8 -*-
"""扫描 6 个 npk 的名字表（明文路径），定位 南十字 / carrier / 航母 相关资源"""
import struct, os, sys, re

ROOT = r"E:\t-game\apk\星际猎人"
NPKS = ["res_%d.npk" % i for i in range(1, 7)]

KEY_CN = ["南十字", "十字", "航母", "母舰", "元帅", "安东尼"]
KEY_EN = ["carrier", "crux", "southern", "cross", "marshal", "anthony", "antonios"]


def parse(f):
    with open(f, 'rb') as fh:
        head = fh.read(0x18)
        if head[:4] != b'NXPK':
            return None, None
        idx_off = struct.unpack('<I', head[0x14:0x18])[0]
        count = struct.unpack('<I', head[0x04:0x08])[0]
        fh.seek(idx_off)
        region = fh.read()
    nxfn = region.find(b'NXFN')
    if nxfn < 0:
        return count, []
    raw = region[nxfn + 16:]
    names = [n for n in raw.split(b'\x00') if n]
    return count, names


allnames = {}
for npk in NPKS:
    p = os.path.join(ROOT, npk)
    if not os.path.exists(p):
        continue
    count, names = parse(p)
    allnames[npk] = names
    print("[%s] count=%d names=%d" % (npk, count or -1, len(names)))

print("\n=== 中文关键词命中 ===")
for npk, names in allnames.items():
    for n in names:
        try:
            s = n.decode('utf-8')
        except Exception:
            continue
        for k in KEY_CN:
            if k in s:
                print("%s | %s" % (npk, s))
                break

print("\n=== 英文关键词命中 ===")
for npk, names in allnames.items():
    for n in names:
        try:
            s = n.decode('utf-8').lower()
        except Exception:
            continue
        if any(k in s for k in KEY_EN):
            print("%s | %s" % (npk, n.decode('utf-8', 'replace')))

# 导出全部名字供后续检索
with open(os.path.join(ROOT, "_all_names.txt"), 'w', encoding='utf-8') as out:
    for npk, names in allnames.items():
        for n in names:
            out.write("%s\t%s\n" % (npk, n.decode('utf-8', 'replace')))
print("\n[写出] _all_names.txt")
