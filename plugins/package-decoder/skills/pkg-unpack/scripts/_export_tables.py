# -*- coding: utf-8 -*-
"""导出 script.npk 解码结果：文件树 + 关键表的常量流"""
import marshal, os, io

D = r"E:\t-game\apk\星际猎人\_out\script_dump"
OUT = r"E:\t-game\apk\星际猎人\_out\mydata"
os.makedirs(OUT, exist_ok=True)

# 1) 文件树
paths = {}
for line in io.open(os.path.join(D, "_paths.tsv"), encoding="utf-8"):
    a, b = line.rstrip("\n").split("\t")
    paths[a] = b.replace("\\", "/")

with io.open(os.path.join(OUT, "script_npk文件树.tsv"), "w", encoding="utf-8") as f:
    f.write("块ID\t原始路径\n")
    for k in sorted(paths):
        f.write("%s\t%s\n" % (k, paths[k]))

# 2) 关键表常量流
KEY = {
    "03135.bin": "Tb_cfg_ship_舰船表",
    "11833.bin": "Tb_cfg_ship_blueprint_蓝图表",
    "09599.bin": "Tb_cfg_ship_system_舰船系统表",
    "05882.bin": "cfg_ship_rate_detail_舰船出货概率",
    "10811.bin": "Tb_cfg_research_tree_pack_prob_研究包概率",
    "10145.bin": "Tb_cfg_asset_pack_prob_资产包概率",
    "14770.bin": "Tb_cfg_archives_prob_档案概率",
    "17606.bin": "Tb_cfg_extract_pack_prob_提取包概率",
    "18440.bin": "Tb_cfg_research_bp_limited_prob_蓝图限定概率",
    "18375.bin": "Tb_cfg_blueprint_workshop_pool_蓝图工坊卡池",
    "10426.bin": "Tb_cfg_blueprint_workshop_pool_数据",
    "18616.bin": "Tb_cfg_ship_表结构定义",
}

def consts_of(path):
    co = marshal.loads(open(path, 'rb').read())
    out = []
    def walk(c):
        for x in c.co_consts:
            out.append(x)
            if hasattr(x, "co_code"):
                walk(x)
    walk(co)
    return out

for fid, name in KEY.items():
    p = os.path.join(D, fid)
    if not os.path.exists(p):
        continue
    items = consts_of(p)
    with io.open(os.path.join(OUT, "常量流_%s.txt" % name), "w", encoding="utf-8") as f:
        f.write("# 源文件: %s (script.npk 块 %s)\n" % (paths.get(fid, "?"), fid))
        f.write("# 共 %d 个常量，按字节码出现顺序\n" % len(items))
        for i, v in enumerate(items):
            if hasattr(v, "co_code"):
                f.write("[%d] <code %s>\n" % (i, v.co_name))
            else:
                f.write("[%d] %r\n" % (i, v))
    print("导出 %-46s %6d 常量" % (name, len(items)))

print("完成 ->", OUT)
