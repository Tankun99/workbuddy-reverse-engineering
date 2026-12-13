# -*- coding: utf-8 -*-
"""拆分后内容保全检查：旧技能的关键知识点是否都有落点"""
import io, os, glob

SK = r"C:\Users\tankunsh\.workbuddy\skills"
bak = sorted(glob.glob(os.path.join(SK, "pkg-forensics", "_backup", "*.bak-*")))[-1]
old = io.open(bak, encoding="utf-8").read()
new_pf = io.open(os.path.join(SK, "pkg-forensics", "SKILL.md"), encoding="utf-8").read()
new_nx = io.open(os.path.join(SK, "neox-asset-toolchain", "SKILL.md"), encoding="utf-8").read()

J = r"E:\t-game\jinyan"
jinyan = ""
for dp, dns, fns in os.walk(J):
    dns[:] = [d for d in dns if d not in ("__pycache__", "05_工具链", "06_参考数据", "07_第三方参考")]
    for f in fns:
        if f.endswith(".md"):
            try:
                jinyan += io.open(os.path.join(dp, f), encoding="utf-8").read()
            except Exception:
                pass

checks = [
    ("NPK 文件头 NXPK", "NXPK"),
    ("XOR 128 字节密钥", "0x97"),
    ("NXFN 名字表", "NXFN"),
    ("script.npk NXZ 块", "NXZ"),
    ("RSA-4096 公钥 c_common.dll", "c_common.dll"),
    ("流密码 rol 13", "rol32(state, 13)"),
    ("marshal 字节码", "marshal"),
    ("mesh magic", "0xBBC88034"),
    ("snorm16 位置", "snorm16"),
    ("三布局 v7.5", "v7.5"),
    ("关节索引 v3.x u8", "u8"),
    ("gim/mtg 共享 magic", "C1 59 41 0D"),
    ("TLV 通用容器", "TLV"),
    ("lod 是 XML", "LODPolicy"),
    ("屏幕占比", "屏幕占比"),
    ("挂点 sub_weapon", "sub_weapon"),
    ("受击判定 hit_", "hit_"),
    ("ORM 通道", "ORMColor"),
    ("shader/starship", "starship.hlsl"),
    ("坐标系只翻 Z", "(x, y, −z)"),
    ("索引反绕", "::-1"),
    ("trk 是粒子轨迹", "NTRK"),
    ("绑定姿态世界矩阵", "世界矩阵"),
    ("列主序 flatten C", "order='C'"),
    ("glTF 列主序 reshape F", "order='F'"),
    ("_rig 容器", "_rig"),
    ("蒙皮校验 IBM", "IBM"),
    ("GLB JSON chunk 空格", "0x20"),
    ("BC7 texture2ddecoder", "texture2ddecoder"),
    ("BGRA 输出", "BGRA"),
    ("文件名保留名 CON", "CON"),
    ("tkinter 子进程", "tkinter"),
    ("min-height:0 布局", "min-height:0"),
    ("长驻进程被回收", "run_in_background"),
    ("pip 清华镜像", "tuna.tsinghua"),
    ("jinyan 知识库路径", "jinyan"),
    ("1615 模型 100%", "1615"),
    ("headless 替代", "chrome-headless-shell"),
    ("Cocos UI csb", ".csb"),
    ("按钮四态 nml/sel/prs/dis", "_nml"),
    ("UI 素材 28033", "28,033"),
]
print("=" * 78)
print("内容保全检查：旧 pkg-forensics（589 行）→ 新两技能 + jinyan")
print("=" * 78)
miss = []
for name, tok in checks:
    where = []
    if tok in new_pf:
        where.append("pkg-forensics")
    if tok in new_nx:
        where.append("neox-asset-toolchain")
    if tok in jinyan:
        where.append("jinyan")
    if not where:
        miss.append(name)
    print("  %-4s %-32s %s" % ("OK" if where else "MISS", name,
                               " + ".join(where) if where else "!! 三处都没有"))
print()
print("=" * 78)
if miss:
    print("缺失 %d 项：%s" % (len(miss), "、".join(miss)))
else:
    print("全部 %d 个关键知识点都有落点" % len(checks))
print()
print("旧技能行数 %d → 新 pkg-forensics %d 行 + neox-asset-toolchain %d 行"
      % (len(old.splitlines()), len(new_pf.splitlines()), len(new_nx.splitlines())))
print("=" * 78)
