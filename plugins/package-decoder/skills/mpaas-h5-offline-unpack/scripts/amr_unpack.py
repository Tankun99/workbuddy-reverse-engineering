#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mPaaS / Alipay 系 App 的 .amr H5 离线包批量解包器（纯标准库，只读输入）

用法:
    python amr_unpack.py <apk 文件 或 已解压目录> [--out 输出目录] [--list-only]

结构:
    .amr (ZIP/deflate)
      ├─ Manifest.xml
      ├─ CERT.json / SIGN.json
      └─ <appId>.tar   ← 标准 TAR，不是 ZIP！必须用 tarfile
           ├─ hpmfile.json
           └─ www/**

输出:
    <out>/<appId>/{Manifest.xml,CERT.json,...,src/**}
    <out>/_summary.txt
"""
import os
import re
import sys
import io
import json
import zipfile
import tarfile
import argparse


def appid_of(path):
    """appId = basename 的首个数字段。

    必须用这个规则：'60000001_5.9.0.75.amr' -> '60000001'。
    用 r'\\d+\\.amr$' 会错截成 '75'。
    """
    m = re.search(r"(\d+)", os.path.basename(path))
    return m.group(1) if m else "unknown"


def iter_amr(sources):
    """yield (显示名, 读取函数)。sources 可为 apk 路径或目录。"""
    for src in sources:
        if os.path.isdir(src):
            for dp, _, fs in os.walk(src):
                for fn in fs:
                    if fn.lower().endswith(".amr"):
                        p = os.path.join(dp, fn)
                        yield os.path.relpath(p, src), (lambda q=p: open(q, "rb").read())
        else:
            zf = zipfile.ZipFile(src)
            for n in sorted(zf.namelist()):
                if n.lower().endswith(".amr"):
                    yield n, (lambda q=n, z=zf: z.read(q))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+", help="APK 文件或已解压目录")
    ap.add_argument("--out", default="./amr_out")
    ap.add_argument("--list-only", action="store_true", help="只列结构不落盘")
    args = ap.parse_args()

    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)

    log = []
    summary = []
    total_files = 0
    total_bytes = 0

    for name, reader in iter_amr(args.sources):
        appid = appid_of(name)
        try:
            data = reader()
        except Exception as e:
            log.append("!! 读取失败 %s: %s" % (name, e))
            continue

        log.append("=" * 96)
        log.append("PACKAGE %-50s appId=%s  (%d bytes)" % (name, appid, len(data)))

        if data[:4] != b"PK\x03\x04":
            log.append("  非 ZIP，跳过")
            continue
        try:
            iz = zipfile.ZipFile(io.BytesIO(data))
        except Exception as e:
            log.append("  ZIP 打开失败: %s" % e)
            continue

        base = os.path.join(out, appid)
        os.makedirs(base, exist_ok=True)

        for nm in iz.namelist():
            body = iz.read(nm)
            # 顶层的 Manifest/CERT/SIGN 落盘；其余（tar）单独处理
            if "/" not in nm.strip("/"):
                with open(os.path.join(base, os.path.basename(nm)), "wb") as f:
                    f.write(body)
            if nm.lower().endswith((".xml", ".json")) and len(body) < 8192:
                log.append("--- %s ---" % nm)
                log.append(body.decode("utf-8", "replace").strip()[:1200])

        tars = [x for x in iz.namelist() if x.lower().endswith(".tar")]
        if not tars:
            log.append("  （无 .tar 正文）")
        for tname in tars:
            tdata = iz.read(tname)
            log.append("--- 正文 %s (%d bytes) ---" % (tname, len(tdata)))
            if args.list_only:
                try:
                    tf = tarfile.open(fileobj=io.BytesIO(tdata), mode="r:")
                    ms = [m for m in tf.getmembers() if m.isfile()]
                    log.append("  含 %d 文件" % len(ms))
                    for m in ms[:30]:
                        log.append("    %-76s %9d" % (m.name, m.size))
                except Exception as e:
                    log.append("  TAR 解析失败: %s" % e)
                continue
            sub = os.path.join(base, "src")
            os.makedirs(sub, exist_ok=True)
            try:
                # tarfile 的解压过滤器参数在 3.12+ 才有；兼容起见用 try
                try:
                    tf = tarfile.open(fileobj=io.BytesIO(tdata), mode="r:")
                    tf.extractall(sub, filter="data")
                except TypeError:
                    tf = tarfile.open(fileobj=io.BytesIO(tdata), mode="r:")
                    tf.extractall(sub)
                ms = [m for m in tf.getmembers() if m.isfile()]
                total_files += len(ms)
                sz = sum(m.size for m in ms)
                total_bytes += sz
                log.append("  解出 %d 文件 / %.2f MB" % (len(ms), sz / 1048576.0))
                ext = {}
                for m in ms:
                    e = os.path.splitext(m.name)[1].lower() or "(noext)"
                    ext[e] = ext.get(e, 0) + 1
                log.append("  扩展名: %s" % ", ".join(
                    "%s:%d" % (k, v) for k, v in sorted(ext.items(), key=lambda x: -x[1])[:15]))
            except Exception as e:
                log.append("  TAR 解压失败: %s" % e)

        summary.append((appid, name, len(data)))

    log.append("")
    log.append("=" * 96)
    log.append("汇总：%d 个离线包；解出 %d 文件 / %.2f MB（展开）" % (
        len(summary), total_files, total_bytes / 1048576.0))
    for a, n, sz in summary:
        log.append("  appId=%-12s %-52s %10d" % (a, n[-52:], sz))

    txt = "\n".join(log)
    with open(os.path.join(out, "_summary.txt"), "w", encoding="utf-8") as f:
        f.write(txt)
    print(txt if len(txt) < 20000 else txt[:20000] + "\n...(完整内容见 _summary.txt)")


if __name__ == "__main__":
    main()
