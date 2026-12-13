#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""strings_extract.py — 字符串提取与分类（ASCII + UTF-16LE / UTF-16BE）

比 `strings` 更适合逆向：同时抽 UTF-16（.NET / Windows / IL2CPP 元数据高频），
并按 URL / 路径 / 类名 / 版本号 / 密钥特征等自动归类。

纯标准库实现，跨平台，只读不改动目标文件。

用法:
    python3 strings_extract.py <target> --classify
    python3 strings_extract.py a.dll --min-len 6 --enc both --max 300
    python3 strings_extract.py lib.so --enc utf16 --only class,path
    python3 strings_extract.py x.bin --output strings.txt --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ASCII_OK = set(range(0x20, 0x7F))
PRINTABLE = ASCII_OK

CLASSIFIERS = [
    ("url", re.compile(r"^(?:https?|ftp|ws|wss)://", re.I)),
    ("email", re.compile(r"^[\w.+-]+@[\w-]+\.[\w.-]+$")),
    ("ip", re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?$")),
    ("path", re.compile(r"^(?:[A-Za-z]:[\\/]|/[\w.-]+/|\\\\[\w.$-]+\\)")),
    ("file", re.compile(r"^[\w .-]+\.(?:dll|exe|so|dylib|dat|json|xml|txt|png|jpg|zip|dex|class|jar|py|pyc|lua|ttf|assetbundle|unity3d)$", re.I)),
    ("class", re.compile(r"^(?:[A-Z][A-Za-z0-9_]*\.){1,}[A-Za-z0-9_]+(?:::|\$)[A-Za-z0-9_<>]+$")),
    ("symbol", re.compile(r"^(?:[A-Za-z_]\w*\.){2,}[A-Za-z_]\w*$")),
    ("version", re.compile(r"^[vV]?\d+\.\d+(?:\.\d+){0,2}(?:[-+][\w.]+)?$")),
    ("hex", re.compile(r"^(?:0x)?[0-9a-fA-F]{16,}$")),
    ("b64", re.compile(r"^[A-Za-z0-9+/]{24,}={0,2}$")),
    ("sql", re.compile(r"\b(?:SELECT|INSERT|UPDATE|DELETE|CREATE TABLE|DROP TABLE)\b", re.I)),
    ("crypto", re.compile(r"\b(?:AES|RSA|MD5|SHA-?1|SHA-?256|HMAC|Base64|XOR|PBKDF2|cipher|encrypt|decrypt|key|iv|salt)\b", re.I)),
    ("debug", re.compile(r"\b(?:assert|panic|error|exception|traceback|stack ?trace|failed|Error:)\b", re.I)),
]


def classify(s):
    for name, rx in CLASSIFIERS:
        if rx.search(s):
            return name
    return "other"


def extract_from_buffer(buf, ascii_min, utf16_min, utf16be_min=0):
    """从字节缓冲提取字符串；返回 list[(encoding, text, offset_in_buffer)]"""
    out = []
    n = len(buf)
    # ASCII / UTF-8 可打印序列
    if ascii_min:
        i = 0
        while i < n:
            if buf[i] in PRINTABLE:
                j = i
                while j < n and buf[j] in PRINTABLE:
                    j += 1
                if j - i >= ascii_min:
                    out.append(("ascii", buf[i:j].decode("ascii", "replace"), i))
                i = j
            else:
                i += 1
    # UTF-16LE（.NET / Windows / IL2CPP 元数据高频）
    if utf16_min:
        i = 0
        while i + 1 < n:
            if buf[i + 1] == 0 and buf[i] in PRINTABLE:
                j = i
                while j + 1 < n and buf[j + 1] == 0 and buf[j] in PRINTABLE:
                    j += 2
                if (j - i) // 2 >= utf16_min:
                    out.append(("utf16le", buf[i:j:2].decode("ascii", "replace"), i))
                i = j
            else:
                i += 1
    # UTF-16BE（少见，默认关闭以免在 LE 数据上产生错位假阳性）
    if utf16be_min:
        i = 0
        while i + 1 < n:
            if buf[i] == 0 and buf[i + 1] in PRINTABLE:
                j = i
                while j + 1 < n and buf[j] == 0 and buf[j + 1] in PRINTABLE:
                    j += 2
                if (j - i) // 2 >= utf16be_min:
                    out.append(("utf16be", buf[i + 1:j:2].decode("ascii", "replace"), i))
                i = j
            else:
                i += 1
    return out


def main():
    ap = argparse.ArgumentParser(description="字符串提取与分类")
    ap.add_argument("target")
    ap.add_argument("--min-len", type=int, default=5, help="最短长度，默认 5")
    ap.add_argument("--enc", choices=["ascii", "utf16", "utf16be", "both"], default="both",
                    help="both = ascii + UTF-16LE（默认）；utf16be 需显式指定")
    ap.add_argument("--classify", action="store_true", help="按类别分组显示")
    ap.add_argument("--only", default="", help="仅显示这些类别，逗号分隔，如 url,path")
    ap.add_argument("--max", type=int, default=400, help="每类最多显示条数，默认 400")
    ap.add_argument("--max-mb", type=int, default=64, help="最大读取量 (MB)")
    ap.add_argument("--output", default="", help="同时写入文件")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    path = Path(args.target)
    if not path.is_file():
        print("错误: 不是文件: %s" % path, file=sys.stderr)
        return 2

    ascii_min = args.min_len if args.enc in ("ascii", "both") else 0
    utf16_min = args.min_len if args.enc in ("utf16", "both") else 0
    utf16be_min = args.min_len if args.enc == "utf16be" else 0

    size = path.stat().st_size
    limit = args.max_mb * 1024 * 1024
    results = []
    seen = set()
    seen_text = set()

    with open(path, "rb") as f:
        read = 0
        overlap = 4
        while read < min(size, limit):
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            for enc, text, _ in extract_from_buffer(chunk, ascii_min, utf16_min, utf16be_min):
                key = (enc, text)
                if key in seen:
                    continue
                seen.add(key)
                # 同一条文本已以 ASCII 形式出现时，跳过其 UTF-16 形态（去重降噪）
                if enc != "ascii" and text in seen_text:
                    continue
                if enc == "ascii":
                    seen_text.add(text)
                results.append({"enc": enc, "text": text, "off": read})
            read += len(chunk)
            if len(chunk) < 1024 * 1024:
                break
            f.seek(max(0, read - overlap))

    for item in results:
        item["category"] = classify(item["text"])

    only = {c.strip() for c in args.only.split(",") if c.strip()}
    if only:
        results = [r for r in results if r["category"] in only]

    counts = {}
    for r in results:
        counts[r["category"]] = counts.get(r["category"], 0) + 1

    if args.json:
        payload = {
            "path": str(path), "size": size, "count": len(results),
            "by_category": counts,
            "strings": results[: args.max * 8],
        }
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        print(text)
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8")
        return 0

    lines = []
    lines.append("=" * 66)
    lines.append("字符串提取: %s" % path.name)
    lines.append("=" * 66)
    lines.append("文件大小: %s bytes | 命中字符串: %d 条 | 最短长度: %d" % (size, len(results), args.min_len))
    lines.append("类别统计: " + (", ".join("%s=%d" % (k, v) for k, v in sorted(counts.items(), key=lambda x: -x[1])) or "(无)"))
    lines.append("")

    if args.classify:
        order = ["url", "ip", "email", "path", "file", "class", "symbol", "crypto", "sql", "debug", "version", "hex", "b64", "other"]
        for cat in order:
            bucket = [r for r in results if r["category"] == cat]
            if not bucket:
                continue
            lines.append("--- [%s] %d 条 ---" % (cat, len(bucket)))
            for r in bucket[: args.max]:
                lines.append("  %-7s %s" % (r["enc"], r["text"][:180]))
            if len(bucket) > args.max:
                lines.append("  ... 另有 %d 条" % (len(bucket) - args.max))
            lines.append("")
    else:
        for r in results[: args.max]:
            lines.append("%-7s [%-7s] %s" % (r["enc"], r["category"], r["text"][:180]))
        if len(results) > args.max:
            lines.append("... 另有 %d 条" % (len(results) - args.max))

    out = "\n".join(lines)
    print(out)
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
        print("\n[已写入 %s]" % args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
