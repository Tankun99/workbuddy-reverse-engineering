# -*- coding: utf-8 -*-
"""从解码后的 script.npk 块中提取内嵌源码路径，重建文件名映射"""
import os, re, collections, io

D = r"E:\t-game\apk\星际猎人\_out\script_dump"
pat = re.compile(rb'[A-Za-z0-9_\\/\.\-]{6,240}\.(?:py|lua|json|txt)')
out = {}
miss = 0
for fn in sorted(os.listdir(D)):
    if not fn.endswith('.bin'):
        continue
    b = open(os.path.join(D, fn), 'rb').read()
    ms = pat.findall(b)
    if not ms:
        miss += 1
        continue
    cands = [m.decode('latin1') for m in ms]
    cands = [c for c in cands if ('\\' in c or '/' in c)]
    if cands:
        out[fn] = cands[-1]
    else:
        miss += 1

print("识别出路径 %d / 未识别 %d" % (len(out), miss))
with io.open(os.path.join(D, "_paths.tsv"), "w", encoding="utf-8") as f:
    for fn, p in sorted(out.items()):
        f.write("%s\t%s\n" % (fn, p))

c = collections.Counter(p.replace('\\', '/').split('/')[0] for p in out.values())
print("\n=== 顶层目录分布 ===")
for k, v in c.most_common(25):
    print("  %-34s %d" % (k, v))

print("\n=== ship / rate / config 相关路径 ===")
n = 0
for fn, p in sorted(out.items()):
    if re.search(r'(ship|rate|gacha|lottery|draw|blueprint)', p, re.I):
        print("  %s  %s" % (fn, p)); n += 1
print("  （共 %d 条）" % n)
