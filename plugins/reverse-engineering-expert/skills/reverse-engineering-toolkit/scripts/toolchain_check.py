#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""toolchain_check.py — 盘点本机已安装的逆向工具，输出可用清单与缺口建议

当不确定"这台机器能做什么"时先跑它，再决定还原路线。

纯标准库实现，跨平台，不安装任何东西、不改动系统。

用法:
    python3 toolchain_check.py
    python3 toolchain_check.py --json
    python3 toolchain_check.py --category Android
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# 优先补齐建议（缺失时按此顺序提示）
PRIORITY = [
    ("Ghidra", "免费全能反编译器，覆盖原生码与 IL2CPP 方法体还原"),
    ("jadx", "Android DEX/APK 反编译首选"),
    ("ILSpy CLI", "未混淆 .NET 程序集近乎完整还原"),
    ("Il2CppDumper", "Unity IL2CPP 转储（dummy DLL + 结构头）"),
    ("radare2", "轻量命令行反汇编，适合脚本化批量分析"),
]

# (分类, 名称, 用途, [可执行名], [常见安装路径 glob])
TOOLS = [
    ("通用", "file", "判定文件类型", ["file"], []),
    ("通用", "strings", "提取字符串", ["strings"], []),
    ("通用", "binwalk", "识别/提取嵌入结构", ["binwalk"], []),
    ("通用", "7z", "解压各类归档", ["7z", "7za"], ["C:/Program Files/7-Zip/7z.exe"]),
    ("通用", "upx", "UPX 壳解包", ["upx"], []),
    ("通用", "python3", "运行本工具包脚本", ["python3", "python"], []),

    ("原生", "objdump", "反汇编", ["objdump"], []),
    ("原生", "readelf", "ELF 节区/符号", ["readelf"], []),
    ("原生", "nm", "符号表", ["nm"], []),
    ("原生", "radare2", "反汇编/分析框架", ["r2", "radare2"], []),
    ("原生", "rabin2", "二进制元信息", ["rabin2"], []),
    ("原生", "gdb", "调试", ["gdb"], []),
    ("原生", "Ghidra", "反编译为伪 C（headless 可批处理）", ["analyzeHeadless", "ghidraRun"],
     ["C:/Program Files/ghidra*", "C:/ghidra*", os.path.expanduser("~/ghidra*"), "/opt/ghidra*"]),
    ("原生", "IDA Pro", "反编译（商业）", ["idat64", "idat"], [
        "C:/Program Files/IDA*", "C:/Program Files (x86)/IDA*", os.path.expanduser("~/ida*")]),
    ("原生", "x64dbg", "Windows 动态调试", [], ["C:/Program Files/x64dbg*", "C:/x64dbg*", os.path.expanduser("~/x64dbg*")]),
    ("原生", "GoReSym", "Go 符号恢复", ["GoReSym"], [os.path.expanduser("~/go/bin/GoReSym*")]),
    ("原生", "redress", "Go 二进制重构", ["redress"], [os.path.expanduser("~/go/bin/redress*")]),

    (".NET", "ILSpy CLI", "反编译 .NET 程序集", ["ilspycmd"], [os.path.expanduser("~/.dotnet/tools/ilspycmd*")]),
    (".NET", "dnSpy", "反编译 .NET（GUI）", ["dnSpy", "dnSpy.Console"], [
        "C:/Program Files/dnSpy*", os.path.expanduser("~/dnSpy*"), os.path.expanduser("~/Desktop/dnSpy*")]),
    (".NET", "de4dot", "反混淆", ["de4dot"], ["C:/de4dot*", os.path.expanduser("~/de4dot*")]),
    (".NET", "dotnet", ".NET 运行时（跑 ilspycmd 等）", ["dotnet"], []),

    ("Unity", "Il2CppDumper", "IL2CPP 转储（dummy DLL + 结构头）", ["Il2CppDumper"],
     ["C:/Il2CppDumper*", os.path.expanduser("~/Il2CppDumper*"), os.path.expanduser("~/tools/Il2CppDumper*")]),
    ("Unity", "Il2CppInspector", "IL2CPP 一站式转储", ["Il2CppInspector"],
     [os.path.expanduser("~/Il2CppInspector*"), os.path.expanduser("~/tools/Il2CppInspector*")]),
    ("Unity", "AssetStudio", "Unity 资源提取", ["AssetStudio"],
     [os.path.expanduser("~/AssetStudio*"), os.path.expanduser("~/tools/AssetStudio*")]),
    ("Unity", "AssetRipper", "Unity 工程级提取", ["AssetRipper"],
     [os.path.expanduser("~/AssetRipper*"), os.path.expanduser("~/tools/AssetRipper*")]),

    ("Android", "jadx", "DEX/APK 反编译首选", ["jadx", "jadx.bat"],
     [os.path.expanduser("~/jadx*"), "C:/jadx*", "/opt/jadx*"]),
    ("Android", "apktool", "APK 解资源", ["apktool", "apktool.bat"], ["C:/apktool*", os.path.expanduser("~/apktool*")]),
    ("Android", "baksmali", "DEX → smali", ["baksmali"], []),
    ("Android", "frida", "运行时注入 / dump", ["frida"],
     [os.path.expanduser("~/AppData/Local/Programs/frida*"), os.path.expanduser("~/AppData/Local/frida*")]),
    ("Android", "objection", "frida 封装（需 python）", ["objection"], []),
    ("Android", "adb", "设备调试", ["adb"], []),

    ("JVM", "javap", "class 字节码查看（JDK 自带）", ["javap"], []),
    ("JVM", "java", "运行 CFR/Procyon 等 jar", ["java"], []),

    ("Python", "uncompyle6", "pyc 反编译（≤3.8）", ["uncompyle6"], []),
    ("Python", "decompyle3", "pyc 反编译（3.7/3.8）", ["decompyle3"], []),
    ("Python", "pycdc", "pyc 反编译（新版更友好）", ["pycdc"], ["C:/pycdc*", os.path.expanduser("~/pycdc*")]),
    ("Python", "pyinstxtractor", "PyInstaller 解包", ["pyinstxtractor", "pyinstxtractor.py"], []),

    ("WASM", "wasm2wat", "WASM → WAT 文本", ["wasm2wat"], []),
    ("WASM", "wasm-decompile", "WASM → 类 C 代码", ["wasm-decompile"], []),

    ("iOS", "class-dump", "Objective-C 头文件还原", ["class-dump"], []),
    ("iOS", "otool", "Mach-O 查看", ["otool"], []),
]


def find_tool(names, paths):
    hits = []
    for name in names:
        found = shutil.which(name)
        if found:
            hits.append(found)
    for pattern in paths:
        try:
            for p in _glob(pattern):
                hits.append(str(p))
        except Exception:
            continue
    uniq = []
    for h in hits:
        if h not in uniq:
            uniq.append(h)
    return uniq


def _glob(pattern):
    # Windows 下 Path.glob 不支持绝对路径中的通配，这里手动按目录展开
    p = Path(pattern)
    anchor = Path(p.anchor)
    rest = str(p)[len(p.anchor):]
    if not rest:
        return []
    return anchor.glob(rest)


def main():
    ap = argparse.ArgumentParser(description="盘点本机逆向工具链")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--category", default="", help="只显示某个分类，如 Android")
    args = ap.parse_args()

    rows = []
    for category, name, purpose, cmds, paths in TOOLS:
        if args.category and args.category.lower() not in category.lower():
            continue
        hits = find_tool(cmds, paths)
        rows.append({
            "category": category, "name": name, "purpose": purpose,
            "found": bool(hits), "path": hits[0] if hits else "",
            "alternatives": hits[1:],
        })

    total = len(rows)
    avail = sum(1 for r in rows if r["found"])

    if args.json:
        print(json.dumps({
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "summary": {"available": avail, "total": total},
            "tools": rows,
        }, ensure_ascii=False, indent=2))
        return 0

    print("=" * 74)
    print("本机逆向工具链盘点")
    print("=" * 74)
    print("平台  : %s" % platform.platform())
    print("Python: %s (%s)" % (sys.version.split()[0], sys.executable))
    print("可用  : %d / %d" % (avail, total))

    current = None
    for r in rows:
        if r["category"] != current:
            current = r["category"]
            print("\n--- %s ---" % current)
        mark = "OK  " if r["found"] else "--  "
        print("  [%s] %-16s %s" % (mark, r["name"], r["purpose"]))
        if r["found"]:
            print("         → %s" % r["path"])

    missing = [r for r in rows if not r["found"]]
    print("\n--- 缺失项概览 ---")
    if not missing:
        print("  (全部命中)")
    else:
        by_cat = {}
        for r in missing:
            by_cat.setdefault(r["category"], []).append(r["name"])
        for cat, names in by_cat.items():
            print("  %-8s 缺 %2d 项: %s" % (cat, len(names), ", ".join(names)))
        print("\n--- 优先补齐（按通用价值排序）---")
        for name, why in PRIORITY:
            hit = next((r for r in rows if r["name"] == name), None)
            if hit and not hit["found"]:
                print("  • %-15s %s" % (name, why))

    print("\n提示：缺失不等于做不了——先跑 identify_artifact.py / section_entropy.py，")
    print("      确认目标类型后再决定是否补齐对应工具。")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
