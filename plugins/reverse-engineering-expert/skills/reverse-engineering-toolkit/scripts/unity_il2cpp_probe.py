#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unity_il2cpp_probe.py — Unity IL2CPP 专项探针

适用任意 Unity 游戏客户端（Android APK / iOS IPA / 解包目录 / 散装文件），
不绑定具体项目。回答三个问题：
  1. 是不是 IL2CPP 构建？还是 Mono 构建 / 混合？
  2. global-metadata.dat 是否被加密？metadata 版本是多少？
  3. 该走哪条 dump 路线，命令怎么写？

纯标准库实现，跨平台，只读不改动目标文件。

用法:
    python3 unity_il2cpp_probe.py game.apk
    python3 unity_il2cpp_probe.py <解包目录>
    python3 unity_il2cpp_probe.py libil2cpp.so global-metadata.dat
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import zipfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

UNITY_METADATA_MAGIC = 0xFAB11BAF
ELF_MACHINE = {
    0x03: "x86", 0x3E: "x64", 0x28: "ARM", 0xB7: "ARM64",
    0x08: "MIPS", 0xF3: "RISC-V",
}
HEAD_BYTES = 8192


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


def u32(b, off, le=True):
    if off + 4 > len(b):
        return None
    return struct.unpack_from("<I" if le else ">I", b, off)[0]


class Source:
    """磁盘文件或 ZIP 条目；只保留头部字节 + 声明大小，避免句柄悬挂。"""

    def __init__(self, label, size, head):
        self.label = label
        self.size = size
        self.head = head


def _classify_name(name):
    base = name.rsplit("/", 1)[-1].lower()
    low = name.lower()
    if base == "global-metadata.dat":
        return "metadata"
    if base == "libil2cpp.so":
        return "il2cpp_so"
    if base.startswith("libunity.so"):
        return "unity_so"
    if base.startswith("libmono"):
        return "mono_so"
    if base.endswith("data.unity3d"):
        return "unity_data"
    if base.endswith(".dll") and ("managed/" in low or "assets/" in low):
        return "managed_dll"
    if base.endswith(".dll"):
        return "managed_dll"
    return None


def gather_sources(targets):
    kinds = {"metadata": [], "il2cpp_so": [], "unity_so": [], "mono_so": [],
             "managed_dll": [], "unity_data": []}
    notes = []

    for target in targets:
        p = Path(target)
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if not f.is_file():
                    continue
                kind = _classify_name(f.name)
                if not kind:
                    continue
                try:
                    with open(f, "rb") as fh:
                        head = fh.read(HEAD_BYTES)
                except OSError as exc:
                    notes.append("读取失败 %s: %s" % (f, exc))
                    continue
                kinds[kind].append(Source(str(f), f.stat().st_size, head))
        elif p.is_file() and zipfile.is_zipfile(p):
            with zipfile.ZipFile(p) as zf:
                infos = zf.infolist()
                notes.append("%s: ZIP 条目 %d 个" % (p.name, len(infos)))
                for info in infos:
                    kind = _classify_name(info.filename)
                    if not kind:
                        continue
                    try:
                        with zf.open(info.filename) as fh:
                            head = fh.read(HEAD_BYTES)
                    except Exception as exc:  # noqa: BLE001
                        notes.append("解压失败 %s: %s" % (info.filename, exc))
                        continue
                    kinds[kind].append(Source("%s::%s" % (p.name, info.filename), info.file_size, head))
        elif p.is_file():
            low = p.name.lower()
            kind = _classify_name(p.name)
            if not kind and low.endswith((".dat",)):
                kind = "metadata"
            if not kind and low.endswith(".so"):
                kind = "il2cpp_so"
            if not kind:
                notes.append("无法归类（既非目录/压缩包，也非已知构件）: %s" % p)
                continue
            with open(p, "rb") as fh:
                head = fh.read(HEAD_BYTES)
            kinds[kind].append(Source(str(p), p.stat().st_size, head))
        else:
            notes.append("目标不存在: %s" % p)

    return {k: v for k, v in kinds.items() if v}, notes


def probe_metadata(src):
    head = src.head
    result = {"label": src.label, "size": src.size}
    if len(head) < 8:
        result["verdict"] = "文件过小，无法判定"
        result["encrypted"] = None
        return result
    magic = u32(head, 0, True)
    result["magic"] = "0x%08X" % (magic or 0)
    result["entropy_head"] = round(entropy(head), 3)
    if magic == UNITY_METADATA_MAGIC:
        result["encrypted"] = False
        result["version"] = u32(head, 4, True)
        result["sanity"] = u32(head, 8, True)
        result["verdict"] = "未加密（魔数匹配 0xFAB11BAF）"
        if result["sanity"] != UNITY_METADATA_MAGIC:
            result["header_note"] = "sanity 字段异常，可能是改版 metadata"
    else:
        result["encrypted"] = True
        result["verdict"] = "魔数不匹配 → metadata 已被加密或使用自定义格式"
        result["entropy_note"] = "头部熵 %.3f %s" % (
            result["entropy_head"],
            "（高熵，支持加密判断）" if result["entropy_head"] > 6.5 else "（低熵，可能是自定义头部而非加密）",
        )
    return result


def probe_elf(src):
    head = src.head
    info = {"label": src.label, "size": src.size}
    if head[:4] != b"\x7fELF":
        info["verdict"] = "非 ELF 文件（头部: %s）" % head[:8].hex(" ")
        return info
    data = 1 if head[5] == 1 else 2
    fmt = "<H" if data == 1 else ">H"
    machine = struct.unpack_from(fmt, head, 0x12)[0]
    etype = struct.unpack_from(fmt, head, 0x10)[0]
    info["arch"] = ELF_MACHINE.get(machine, "machine=0x%X" % machine)
    info["bits"] = "64-bit" if head[4] == 2 else "32-bit"
    info["verdict"] = "ELF %s %s（%s）" % (info["arch"], info["bits"], {1: "可重定位", 2: "可执行", 3: "共享库"}.get(etype, etype))
    if info["arch"] in ("ARM", "ARM64"):
        info["abi_note"] = "Android 常见架构，注意 32/64 位要与 dumper 及 libil2cpp 匹配"
    return info


def main():
    ap = argparse.ArgumentParser(description="Unity IL2CPP 专项探针")
    ap.add_argument("targets", nargs="+", help="APK / IPA / 目录 / 单个 so 或 dat")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    found, notes = gather_sources(args.targets)
    if not found:
        print("未发现 Unity IL2CPP 相关构件。")
        print("提示：APK 内 metadata 位于 assets/bin/Data/Managed/Metadata/global-metadata.dat")
        for n in notes:
            print("  [i] %s" % n)
        return 1

    report = {
        "targets": args.targets,
        "notes": notes,
        "found": {k: [s.label for s in v] for k, v in found.items()},
    }
    metadata_results = [probe_metadata(s) for s in found.get("metadata", [])]
    elf_results = [probe_elf(s) for s in found.get("il2cpp_so", [])]
    report["metadata"] = metadata_results
    report["il2cpp_binaries"] = elf_results

    verdicts = []
    if found.get("metadata") and found.get("il2cpp_so"):
        verdicts.append("确认 IL2CPP 构建（同时存在 global-metadata.dat 与 libil2cpp.so）")
    elif found.get("il2cpp_so"):
        verdicts.append("存在 libil2cpp.so 但未找到 global-metadata.dat → metadata 可能在包内其他路径，或需内存 dump")
    elif found.get("metadata"):
        verdicts.append("存在 metadata 但未找到 libil2cpp.so → 请一并提供原生库以便地址匹配")
    if found.get("mono_so") and not found.get("il2cpp_so"):
        verdicts.append("发现 Mono 运行时库 → 该构建可能是 Mono 而非 IL2CPP")
    if found.get("managed_dll"):
        verdicts.append("发现托管 DLL %d 个 → 若为 Mono 构建可直接 ILSpy/dnSpy 反编译（还原度更高）" % len(found["managed_dll"]))
    report["verdicts"] = verdicts

    encrypted = any(m.get("encrypted") for m in metadata_results)
    route = []
    if found.get("metadata") and not encrypted:
        route.append(("Il2CppDumper", "Il2CppDumper libil2cpp.so global-metadata.dat outdir"))
        route.append(("Il2CppInspector", "Il2CppInspector -i <apk|ipa> -o out   （自动解包 + 转储）"))
        route.append(("阅读结构", "ILSpy / dnSpy 打开 outdir 下的 dummy DLL（方法体为空，只有签名）"))
        route.append(("还原方法体", "IDA + ida_with_struct_py3.py  |  Ghidra + ghidra_with_struct.py"))
        route.append(("符号与地址", "script.json 提供方法地址；il2cpp.h 提供类型定义"))
    elif encrypted:
        route.append(("动态 dump（必需）", "frida / Zygisk 在运行时 dump 已解密的 global-metadata.dat"))
        route.append(("说明", "静态无法从加密 metadata 解出结构，Il2CppDumper 必须拿到解密后的文件"))
        route.append(("辅助手法", "hook dlopen / 读 /proc/self/maps 定位加载后的 metadata 并 dump"))
    if found.get("mono_so"):
        route.append(("Mono 路线", "提取 assets/bin/Data/Managed/*.dll → ILSpy/dnSpy"))
    report["recommended_route"] = [{"tool": t, "how": h} for t, h in route]

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print("=" * 66)
    print("Unity IL2CPP 探针")
    print("=" * 66)
    for n in notes:
        print("[i] %s" % n)

    print("\n--- 发现的构件 ---")
    for kind, items in found.items():
        print("  %-13s %d 个" % (kind, len(items)))
        for s in items[:5]:
            print("      - %s (%s bytes)" % (s.label, s.size))
        if len(items) > 5:
            print("      ... 另有 %d 个" % (len(items) - 5))

    print("\n--- global-metadata.dat 判定 ---")
    if metadata_results:
        for m in metadata_results:
            print("  %s" % m["label"])
            print("    %s" % m.get("verdict", ""))
            if m.get("version") is not None:
                print("    metadata 版本: %s" % m["version"])
            if m.get("sanity") is not None:
                print("    sanity: 0x%X" % m["sanity"])
            if m.get("magic"):
                print("    魔数: %s | 头部熵: %s" % (m["magic"], m.get("entropy_head")))
            if m.get("header_note"):
                print("    [i] %s" % m["header_note"])
            if m.get("entropy_note"):
                print("    [i] %s" % m["entropy_note"])
    else:
        print("  (未找到)")

    print("\n--- libil2cpp.so 判定 ---")
    if elf_results:
        for e in elf_results:
            print("  %s" % e["label"])
            print("    %s" % e.get("verdict", ""))
            if e.get("abi_note"):
                print("    [i] %s" % e["abi_note"])
    else:
        print("  (未找到)")

    print("\n--- 结论（推断） ---")
    for v in verdicts:
        print("  • %s" % v)
    if encrypted:
        print("  [!] metadata 疑似加密 → 静态路线不可行，必须动态 dump")

    print("\n--- 建议路线 ---")
    for t, h in route:
        print("  → %-16s %s" % (t, h))
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
