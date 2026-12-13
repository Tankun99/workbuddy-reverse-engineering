#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""section_entropy.py — 分块熵扫描：定位压缩/加密区段，辅助判断加壳与保护范围

纯标准库实现，跨平台，只读不改动目标文件。

用法:
    python3 section_entropy.py <target> [--block 4096] [--top 20] [--json]
    python3 section_entropy.py lib.so --block 65536   # 用大块看整体分布
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

THRESHOLDS = [
    (7.2, "加密/强压缩", "静态分析受阻，考虑脱壳或动态 dump"),
    (6.5, "压缩数据", "需先解压（zlib/lzma/资源包）"),
    (5.0, "结构化数据", "代码或结构化数据混合"),
    (0.0, "明文/稀疏", "可直接分析"),
]


def entropy(data):
    if not data:
        return 0.0
    counts = [0] * 256
    for byte in data:
        counts[byte] += 1
    n = len(data)
    h = 0.0
    for c in counts:
        if c:
            p = c / n
            h -= p * math.log2(p)
    return h


def bar(value, width=28):
    filled = int(round(value / 8.0 * width))
    return "#" * filled + "." * (width - filled)


def verdict(h):
    for threshold, label, advice in THRESHOLDS:
        if h >= threshold:
            return label, advice
    return "未知", ""


def main():
    ap = argparse.ArgumentParser(description="分块熵扫描")
    ap.add_argument("target")
    ap.add_argument("--block", type=int, default=4096, help="块大小，默认 4096")
    ap.add_argument("--max-scan-mb", type=int, default=128, help="最大读取量 (MB)，超出则均匀采样")
    ap.add_argument("--top", type=int, default=20, help="显示最高熵块数量")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    path = Path(args.target)
    if not path.is_file():
        print("错误: 不是文件: %s" % path, file=sys.stderr)
        return 2

    size = path.stat().st_size
    block = max(64, args.block)
    limit = args.max_scan_mb * 1024 * 1024

    blocks = []
    with open(path, "rb") as f:
        if size <= limit:
            while True:
                off = f.tell()
                chunk = f.read(block)
                if not chunk:
                    break
                blocks.append((off, chunk))
        else:
            n_samples = max(64, limit // block)
            step = max(block, size // n_samples)
            for i in range(n_samples):
                off = i * step
                if off >= size:
                    break
                f.seek(off)
                chunk = f.read(block)
                if not chunk:
                    break
                blocks.append((off, chunk))

    if not blocks:
        print("文件为空")
        return 0

    entropies = [(off, entropy(chunk), len(chunk)) for off, chunk in blocks]

    total_bytes = sum(n for _, _, n in entropies)
    agg = [0] * 256
    with open(path, "rb") as f:
        scanned = 0
        for off, chunk in blocks:
            if scanned + len(chunk) > total_bytes:
                break
            for byte in chunk:
                agg[byte] += 1
            scanned += len(chunk)
    overall = 0.0
    for c in agg:
        if c:
            p = c / total_bytes
            overall -= p * math.log2(p)

    buckets = {"加密/强压缩": 0, "压缩数据": 0, "结构化数据": 0, "明文/稀疏": 0}
    for _, h, _ in entropies:
        buckets[verdict(h)[0]] += 1
    nblk = len(entropies)

    hot = sorted(entropies, key=lambda x: -x[1])[: args.top]
    contiguous = []
    for off, h, _ in sorted(entropies, key=lambda x: x[0]):
        if h > 7.2:
            if contiguous and off - (contiguous[-1][0] + contiguous[-1][1]) <= block:
                start, length = contiguous[-1][0], contiguous[-1][1]
                contiguous[-1] = (start, off + block - start)
            else:
                contiguous.append((off, block))

    if args.json:
        print(json.dumps({
            "path": str(path), "size": size, "block": block,
            "scanned_blocks": nblk, "scanned_bytes": total_bytes,
            "overall_entropy": round(overall, 3),
            "distribution": buckets,
            "hotspots": [{"offset": o, "entropy": round(h, 3)} for o, h, _ in hot],
            "high_entropy_regions": [{"start": s, "length": l, "end": s + l} for s, l in contiguous],
        }, ensure_ascii=False, indent=2))
        return 0

    print("=" * 66)
    print("熵值分布扫描: %s" % path.name)
    print("=" * 66)
    print("文件大小  : %s bytes (%.2f MB)" % (size, size / 1048576))
    print("块大小    : %s bytes | 扫描 %d 块 / %s bytes" % (block, nblk, total_bytes))
    print("整体熵    : %.3f / 8.0  %s" % (overall, bar(overall)))
    print("整体判定  : %s — %s" % verdict(overall))

    print("\n--- 区块分布 ---")
    for label, count in buckets.items():
        pct = count / nblk * 100 if nblk else 0.0
        print("  %-10s %6d 块  %5.1f%%" % (label, count, pct))

    print("\n--- 最高熵区块 (Top %d) ---" % len(hot))
    for off, h, n in hot:
        print("  0x%08X  熵=%.3f  %s" % (off, h, bar(h)))

    print("\n--- 连续高熵区段 (>7.2，可能是加密/压缩载荷) ---")
    if contiguous:
        for s, l in contiguous:
            print("  0x%08X - 0x%08X  (%s bytes)" % (s, s + l, l))
    else:
        print("  (无)")

    print("\n--- 判断建议 (推断) ---")
    enc = buckets["加密/强压缩"]
    if nblk and enc / nblk > 0.6:
        print("  [!] 多数区块高熵 → 整体加密或强压缩，静态路线受限")
        print("      建议：确认加壳器 → 脱壳（upx -d / 商业壳工具）或动态 dump")
    elif contiguous and overall > 6.5:
        print("  [!] 局部高熵区段 → 典型的『正常头 + 加密体』布局")
        print("      建议：核对节区边界（readelf -S / PE 节表）确认保护范围")
    elif contiguous:
        print("  [i] 存在局部高熵区段，但整体熵偏低（%.3f）→ 更可能是压缩资源（图标/资源段）" % overall)
        print("      建议：对照节区名确认；若为 .rsrc/.rodata 压缩资源，可忽略此类高熵")
    else:
        print("  [ok] 无明显加密特征，可直接进入反汇编")

    if overall > 6.5 and nblk and buckets["压缩数据"] / nblk > 0.4:
        print("  [i] 存在压缩数据 → 先解压（binwalk -e / 对应解压库）再分析")

    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
