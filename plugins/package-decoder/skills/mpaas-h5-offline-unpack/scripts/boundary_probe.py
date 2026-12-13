#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""加固保护边界探针：三组对照字面量在原始载荷上直扫 + 可打印率分区

用法:
    python boundary_probe.py <载荷文件> [--own 自有业务名.txt] [--frame 框架名.txt]

设计原理
--------
不要问"这 App 加固了吗"，要问"加固保护了哪一层"。
在原始字节流上直扫三组对照字面量，命中的**分布**就是加固策略的指纹：

  组 A  自研业务操作名    → 低命中 ≠ 一定被加密（可能原生只做透明转发，策略性不存在）
  组 B  自研类描述符      → 类名通常留存（异常表/调试信息里出现）
  组 C  第三方框架标识    → 一般不加固，高命中，是语料有效性的阳性对照

判读 A 组的关键：看命中项的**偏移分布**。
  - 命中项集中在高可打印区（字符串池岛）→ 该存的原生引用都在，缺失项属"策略性不存在"
  - 连"必须原生实现"的操作名也 0 命中 → 属"被加密/剥离"

配套的可打印率分区扫描用来定位明文岛：
  >75% 的块 = 字符串池密集区；0.0% 的块 = 完全加密区。
"""
import os
import sys
import argparse
import collections

DEFAULT_OWN = [
    "initUser", "getUserStatus", "checkLoginStatus", "login", "logout",
    "queryLeftTicket", "submitOrderRequest", "checkOrderInfo",
    "confirmSingleForQueue", "getQueueCount",
]
DEFAULT_FRAME = [
    "AlipayJSBridge", "H5Page", "com.alipay.mobile", "Nebula", "ariver",
    "h5app", "Tiny", "AppX", "mriver", "mdsweb", "mcube",
]


def scan(data, names, label, out):
    out.append("=" * 100)
    out.append(label)
    out.append("=" * 100)
    out.append("%-48s %10s  %s" % ("名称", "命中次数", "首次偏移"))
    out.append("-" * 100)
    hit = 0
    positions = []
    for n in names:
        b = n.encode("utf-8")
        c = data.count(b)
        if c:
            hit += 1
            pos = data.find(b)
            positions.append(pos)
            first = [pos]
            p = pos
            for _ in range(min(c, 3) - 1):
                p = data.find(b, p + 1)
                if p < 0:
                    break
                first.append(p)
            out.append("%-48s %10d  0x%08X%s" % (
                n, c, pos, "  (全部: %s)" % ",".join("0x%08X" % x for x in first) if c > 1 else ""))
        else:
            out.append("%-48s %10d  -" % (n, 0))
    out.append("-" * 100)
    out.append("命中 %d / 未命中 %d" % (hit, len(names) - hit))
    out.append("")
    return hit, len(names), positions


def density(data, bs, out, label):
    out.append("=" * 100)
    out.append(label)
    out.append("=" * 100)
    out.append("%-24s %9s %9s  %s" % ("区间", "可打印%", "长串数", "判定"))
    out.append("-" * 100)
    islands = []
    for i in range(0, len(data), bs):
        blk = data[i:i + bs]
        if not blk:
            break
        pr = sum(1 for ch in blk if 32 <= ch < 127 or ch in (9, 10, 13))
        runs = 0
        cur = 0
        for ch in blk:
            if 32 <= ch < 127:
                cur += 1
            else:
                if cur >= 6:
                    runs += 1
                cur = 0
        if cur >= 6:
            runs += 1
        pct = pr * 100.0 / len(blk)
        if pct >= 75:
            verdict = "★ 字符串池明文岛"
            islands.append((i, i + len(blk), pct))
        elif pct <= 1.0:
            verdict = "※ 完全加密"
        else:
            verdict = ""
        out.append("  0x%08X-0x%08X %8.1f%% %9d  %s" % (i, i + len(blk), pct, runs, verdict))
    out.append("")
    if islands:
        out.append("识别到 %d 个明文岛：" % len(islands))
        for a, b, p in islands:
            out.append("  0x%08X-0x%08X  (%.1f%%)  大小 %.2f MB" % (
                a, b, p, (b - a) / 1048576.0))
    out.append("")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("payload")
    ap.add_argument("--own", help="自有业务操作名清单，每行一个")
    ap.add_argument("--classes", help="自有类描述符清单，每行一个")
    ap.add_argument("--frame", help="第三方框架标识清单，每行一个")
    ap.add_argument("--block", type=int, default=1 << 20, help="分区块大小，默认 1 MB")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    data = open(args.payload, "rb").read()
    out = []
    out.append("载荷: %s" % args.payload)
    out.append("大小: %d 字节 (%.2f MB)" % (len(data), len(data) / 1048576.0))
    out.append("")

    def load(p, default):
        if not p:
            return default
        return [x.strip() for x in open(p, encoding="utf-8") if x.strip()]

    own = load(args.own, DEFAULT_OWN)
    frame = load(args.frame, DEFAULT_FRAME)
    classes = load(args.classes, [])

    scan(data, own, "A. 自研业务操作名（低命中需结合偏移判读）", out)
    if classes:
        scan(data, classes, "B. 自研类描述符（阳性对照：通常留存）", out)
    scan(data, frame, "C. 第三方框架标识（阳性对照：一般不加固）", out)

    density(data, args.block, out,
            "D. 可打印率分区（定位字符串池明文岛 / 完全加密区）")

    tot_pr = sum(1 for ch in data if 32 <= ch < 127)
    out.append("全载荷可打印字符占比: %.1f%%（DEX/ELF 类结构的正常范围约 25%%~45%%）" % (
        tot_pr * 100.0 / len(data)))

    txt = "\n".join(out)
    dst = args.out or (os.path.splitext(args.payload)[0] + "_boundary.txt")
    with open(dst, "w", encoding="utf-8") as f:
        f.write(txt)
    print(txt)
    print("\n-> %s" % dst)


if __name__ == "__main__":
    main()
