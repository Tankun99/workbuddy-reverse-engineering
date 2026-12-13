# -*- coding: utf-8 -*-
r"""阶段 1~3：APK 侦察 + 大文件抽取 + 容器校验

用法:
    python apk_recon.py <apk路径> [工作目录]

产出:
    <工作目录>/data.unity3d
    <工作目录>/global-metadata.dat
    <工作目录>/catalog.json
"""
import os, io, sys, json, zipfile, shutil, collections

TARGETS = [
    ("assets/bin/Data/data.unity3d", "data.unity3d"),
    ("assets/bin/Data/Managed/Metadata/global-metadata.dat", "global-metadata.dat"),
    ("assets/aa/catalog.json", "catalog.json"),
]


def recon(apk):
    z = zipfile.ZipFile(apk)
    names = z.namelist()
    print("=== APK 侦察 ===")
    print("entries = %d" % len(names))
    print("\n--- 顶层目录 ---")
    for k, v in collections.Counter(n.split('/')[0] for n in names).most_common(12):
        print("  %-24s %d" % (k, v))

    print("\n--- 关键文件 ---")
    KEY = ('libil2cpp', 'libmonobdwgc', 'global-metadata', 'data.unity3d',
           'catalog.json', 'resources.assets', 'level0')
    found = []
    for n in names:
        if any(k in n.lower() for k in KEY):
            sz = z.getinfo(n).file_size
            found.append((n, sz))
            print("  %12d  %s" % (sz, n))
    if not found:
        print("  (未找到已知关键文件，可能非 Unity 包)")

    print("\n--- 模型/贴图扩展名统计 ---")
    ext = collections.Counter()
    for n in names:
        e = os.path.splitext(n)[1].lower()
        if e:
            ext[e] += 1
    for k, v in ext.most_common(20):
        print("  %-12s %d" % (k, v))

    # IL2CPP 判定
    has_meta = any('global-metadata' in n for n in names)
    has_so = any('libil2cpp.so' in n for n in names)
    print("\n=== 引擎判定 ===")
    print("  IL2CPP: %s" % ("是" if (has_meta or has_so) else "否（可能 Mono）"))
    return z, names


def extract(z, names, workdir):
    os.makedirs(workdir, exist_ok=True)
    print("\n=== 抽取大文件 ===")
    for src, dst in TARGETS:
        if src not in names:
            print("  跳过（不存在）: %s" % src)
            continue
        out = os.path.join(workdir, dst)
        with z.open(src) as fsrc, io.open(out, 'wb') as fdst:
            shutil.copyfileobj(fsrc, fdst, 8 << 20)
        print("  %-24s %12d bytes" % (dst, os.path.getsize(out)))


def verify(workdir):
    u3d = os.path.join(workdir, 'data.unity3d')
    if not os.path.exists(u3d):
        return
    print("\n=== 容器校验 ===")
    with io.open(u3d, 'rb') as f:
        head = f.read(16)
    print("  魔数: %r" % head[:8])
    if head.startswith(b'UnityFS'):
        print("  → 标准 UnityFS，未加密，UnityPy 可直接加载")
    elif head.startswith(b'UnityWeb'):
        print("  → UnityWeb 格式")
    else:
        print("  → 魔数异常，可能已加密，需另找解密密钥")

    meta = os.path.join(workdir, 'global-metadata.dat')
    if os.path.exists(meta):
        with io.open(meta, 'rb') as f:
            m = f.read(4)
        magic = int.from_bytes(m, 'little')
        print("\n  global-metadata 魔数: 0x%08X" % magic)
        if magic == 0xFAB11BAF:
            print("  → 明文，可直接解析")
        else:
            print("  → 非标准魔数（期望 0xFAB11BAF），疑似加密，代码还原需 frida 动态 dump")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    apk = sys.argv[1]
    workdir = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(apk), '_work')
    z, names = recon(apk)
    extract(z, names, workdir)
    verify(workdir)
    print("\n完成。工作目录: %s" % workdir)


if __name__ == '__main__':
    main()
