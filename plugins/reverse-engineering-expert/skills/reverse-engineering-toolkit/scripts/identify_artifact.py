#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""identify_artifact.py — 编译产物定性侦察（格式 / 架构 / 语言指纹 / 熵 / 保护迹象 / 工具路由）

纯标准库实现，跨平台，只读不改动目标文件。

用法:
    python3 identify_artifact.py <target> [--json] [--scan-mb 32] [--strings 20]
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
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

PE_MACHINE = {
    0x014C: "x86 (32-bit)", 0x8664: "x64", 0x01C0: "ARM",
    0x01C4: "ARMv7 (Thumb-2)", 0xAA64: "ARM64", 0x0200: "IA64",
    0x5032: "RISC-V 32", 0x5064: "RISC-V 64", 0x0EBC: "EFI Byte Code",
}
ELF_MACHINE = {
    0x03: "x86", 0x3E: "x64", 0x28: "ARM", 0xB7: "ARM64", 0x08: "MIPS",
    0x14: "PowerPC", 0x15: "PowerPC64", 0xF3: "RISC-V", 0x16: "IBM S/390",
    0x32: "IA-64", 0x2A: "SuperH",
}
MACHO_CPU = {
    7: "x86", 0x01000007: "x64", 12: "ARM", 0x0100000C: "ARM64",
    18: "PowerPC", 0x01000012: "PowerPC64",
}
UNITY_METADATA_MAGIC = 0xFAB11BAF

# (指纹字节, 结论, 置信度)
FINGERPRINTS = [
    (b"libil2cpp", "Unity IL2CPP 运行时", "high"),
    (b"Il2Cpp", "Unity IL2CPP 运行时", "high"),
    (b"mscorlib", ".NET Framework / Mono 程序集", "high"),
    (b"System.Private.CoreLib", ".NET (Core) 程序集", "high"),
    (b"mono_", "Mono 运行时", "medium"),
    (b"UnityEngine", "Unity 引擎", "high"),
    (b"Resources/unity_builtin_extra", "Unity 引擎资源", "high"),
    (b"go:buildid", "Go 编译产物", "high"),
    (b"runtime.gopanic", "Go 运行时", "high"),
    (b"rustc", "Rust 编译产物", "medium"),
    (b"panicked at", "Rust panic 处理", "medium"),
    (b"CPython", "CPython", "high"),
    (b"libpython3", "内嵌/打包 Python", "high"),
    (b"_MEIPASS", "PyInstaller 打包", "high"),
    (b"pyi-", "PyInstaller 打包", "medium"),
    (b"Emscripten", "Emscripten 工具链 (WASM)", "high"),
    (b"__wasm_call_ctors", "WASM 模块", "medium"),
    (b"libflutter", "Flutter (Dart AOT)", "high"),
    (b"Microsoft Visual C++", "MSVC 工具链", "high"),
    (b"GCC: (", "GCC 工具链", "medium"),
    (b"clang version", "Clang/LLVM 工具链", "high"),
    (b"UPX!", "UPX 加壳", "high"),
    (b"Themida", "Themida 保护", "medium"),
    (b"VMProtect", "VMProtect 保护", "medium"),
    (b"JNI_OnLoad", "JNI 原生层 (Android)", "high"),
    (b"Java_com_", "JNI 导出函数 (Android)", "high"),
    (b"xamarin", "Xamarin", "medium"),
    (b"node::", "Node.js / V8 嵌入", "medium"),
]

PYC_MAGIC = {
    3394: "3.7", 3413: "3.8", 3425: "3.9", 3439: "3.10",
    3495: "3.11", 3531: "3.12", 3571: "3.13",
}

ARCHIVE_MAGIC = [
    (b"\x1f\x8b", "GZIP 压缩"),
    (b"BZh", "BZIP2 压缩"),
    (b"\xfd7zXZ\x00", "XZ 压缩"),
    (b"\x28\xb5\x2f\xfd", "Zstandard 压缩"),
    (b"7z\xbc\xaf\x27\x1c", "7-Zip 归档"),
    (b"Rar!\x1a\x07", "RAR 归档"),
    (b"\x89PNG", "PNG 图片"),
    (b"\xff\xd8\xff", "JPEG 图片"),
    (b"OggS", "Ogg 媒体"),
    (b"\x00\x00\x01\x00", "ICO 图标"),
]

# 天然高熵的容器/媒体格式：不对其整体熵报警（高熵是其正常形态）
COMPRESSED_FORMATS = (
    "PNG", "JPEG", "GZIP", "BZIP2", "XZ", "Zstandard", "7-Zip", "RAR",
    "Ogg", "ICO", "ZIP 归档", "Android APK", "iOS IPA", "Java JAR / AAR",
    "Unity IL2CPP 构建包", "Unity Mono 构建包",
)


def u16(b, off, le=True):
    if off + 2 > len(b):
        return None
    return struct.unpack_from("<H" if le else ">H", b, off)[0]


def u32(b, off, le=True):
    if off + 4 > len(b):
        return None
    return struct.unpack_from("<I" if le else ">I", b, off)[0]


def shannon_entropy(data):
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


def scan_entropy(path, block=4096, max_scan_mb=32):
    """分块熵扫描：大文件均匀采样，返回 (整体熵, 高熵块比例, 最高熵区段列表)。"""
    size = path.stat().st_size
    if size == 0:
        return 0.0, 0.0, []
    limit = max_scan_mb * 1024 * 1024
    blocks = []
    with open(path, "rb") as f:
        if size <= limit:
            while True:
                chunk = f.read(block)
                if not chunk:
                    break
                blocks.append((f.tell() - len(chunk), chunk))
        else:
            n_samples = max(64, limit // block)
            step = max(1, size // n_samples)
            for i in range(n_samples):
                off = i * step
                f.seek(off)
                chunk = f.read(block)
                if len(chunk) < block:
                    if not chunk:
                        break
                    blocks.append((off, chunk))
                    break
                blocks.append((off, chunk))
    total_bytes = sum(len(c) for _, c in blocks)
    agg = [0] * 256
    for _, chunk in blocks:
        for byte in chunk:
            agg[byte] += 1
    overall = 0.0
    if total_bytes:
        for c in agg:
            if c:
                p = c / total_bytes
                overall -= p * math.log2(p)
    high = [(off, shannon_entropy(chunk)) for off, chunk in blocks]
    high_count = sum(1 for _, h in high if h > 7.2)
    hot = sorted(high, key=lambda x: -x[1])[:5]
    return overall, (high_count / len(blocks) if blocks else 0.0), hot


def classify_zip(path, head):
    info = {"format": "ZIP 归档", "extra": []}
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
    except Exception as exc:  # noqa: BLE001
        info["extra"].append("ZIP 解析失败: %s" % exc)
        return info, []
    info["extra"].append("条目数: %d" % len(names))
    lowered = [n.lower() for n in names]
    has = lambda needle: any(needle in n for n in lowered)  # noqa: E731

    if has("androidmanifest.xml") and has("classes.dex"):
        info["format"] = "Android APK"
    elif has("payload/") and ".app/" in "".join(lowered):
        info["format"] = "iOS IPA"
    elif has("meta-inf/manifest.mf"):
        info["format"] = "Java JAR / AAR"
    if has("libil2cpp.so") or has("global-metadata.dat"):
        info["format"] = "Unity IL2CPP 构建包"
    elif has("assets/bin/data/managed/"):
        info["format"] = "Unity Mono 构建包"

    abis = sorted({n.split("/")[1] for n in lowered if n.startswith("lib/") and n.count("/") > 1})
    if abis:
        info["extra"].append("ABI: " + ", ".join(abis))
    dexs = [n for n in lowered if n.endswith(".dex")]
    if dexs:
        info["extra"].append("DEX: " + ", ".join(sorted(dexs)[:8]))
    dlls = [n for n in lowered if n.endswith(".dll")]
    if dlls:
        info["extra"].append("托管 DLL: %d 个 (例: %s)" % (len(dlls), ", ".join(sorted(dlls)[:4])))
    sos = [n for n in lowered if n.endswith(".so")]
    if sos:
        info["extra"].append("原生库: %d 个 (例: %s)" % (len(sos), ", ".join(sorted(sos)[:5])))
    for note in ("res/", "assets/", "libil2cpp.so", "global-metadata.dat", "libflutter.so"):
        if has(note):
            info["extra"].append("命中条目: %s" % note)
    return info, names


def classify(head, path):
    """返回 (info_dict, routes_list)"""
    info = {"format": "未知", "arch": "", "bits": "", "endian": "", "extra": []}
    routes = []

    # --- 归档/图片类 ---
    for magic, name in ARCHIVE_MAGIC:
        if head.startswith(magic):
            info["format"] = name
            return info, routes

    # --- ZIP 家族 ---
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        info, _ = classify_zip(path, head)
        return info, routes

    # --- ELF ---
    if head[:4] == b"\x7fELF":
        cls = head[4]
        data = head[5]
        info["format"] = "ELF"
        info["bits"] = "64-bit" if cls == 2 else "32-bit"
        info["endian"] = "小端" if data == 1 else "大端"
        machine = u16(head, 0x12, data == 1)
        info["arch"] = ELF_MACHINE.get(machine, "machine=0x%X" % (machine or 0))
        etype = u16(head, 0x10, data == 1)
        info["extra"].append("类型: " + {1: "可重定位", 2: "可执行", 3: "共享库 (.so/.dylib)"}.get(etype, str(etype)))
        routes.append(("readelf -hSWs", "查看节区/符号表，确认是否被 strip"))
        routes.append(("objdump -d -M intel", "反汇编"))
        routes.append(("Ghidra / IDA", "反编译为伪 C"))
        routes.append(("Il2CppDumper", "若为 libil2cpp.so 且存在 global-metadata.dat"))
        return info, routes

    # --- PE ---
    if head[:2] == b"MZ":
        info["format"] = "PE (Windows)"
        lfanew = u32(head, 0x3C)
        if lfanew and lfanew + 24 <= len(head) and head[lfanew:lfanew + 4] == b"PE\x00\x00":
            machine = u16(head, lfanew + 4)
            info["arch"] = PE_MACHINE.get(machine, "machine=0x%X" % (machine or 0))
            info["bits"] = "64-bit" if machine in (0x8664, 0xAA64, 0x0200) else "32-bit"
            nsec = u16(head, lfanew + 6)
            info["extra"].append("节区数: %s" % nsec)
            chars = u16(head, lfanew + 22)
            if chars is not None:
                info["extra"].append("特征: %s" % ("DLL" if chars & 0x2000 else "可执行"))
                if chars & 0x0002:
                    info["extra"].append("可执行镜像")
            routes.append((".NET 指纹命中则用 ILSpy/dnSpy", "若含 mscorlib/CoreLib 则为托管程序集"))
            routes.append(("Ghidra / IDA / x64dbg", "原生 PE 的反编译与动态调试"))
            routes.append(("PDB 同名文件", "若存在可恢复符号与行号"))
        else:
            info["extra"].append("PE 头异常（可能为 DOS 程序或加壳后损坏）")
        return info, routes

    # --- Mach-O ---
    m = u32(head, 0)
    if m is not None:
        le = True
        macho = None
        if head[:4] in (b"\xce\xfa\xed\xfe",):
            macho, le = "Mach-O 32-bit", True
        elif head[:4] in (b"\xcf\xfa\xed\xfe",):
            macho, le = "Mach-O 64-bit", True
        elif head[:4] in (b"\xfe\xed\xfa\xce",):
            macho, le = "Mach-O 32-bit", False
        elif head[:4] in (b"\xfe\xed\xfa\xcf",):
            macho, le = "Mach-O 64-bit", False
        if macho:
            cpu = u32(head, 4, le)
            info["format"] = macho
            info["arch"] = MACHO_CPU.get(cpu or -1, "cputype=%s" % cpu)
            info["bits"] = "64-bit" if "64" in macho else "32-bit"
            info["endian"] = "小端" if le else "大端"
            routes.append(("otool -l / nm -m", "查看加载命令与符号"))
            routes.append(("Hopper / IDA / Ghidra", "反编译"))
            routes.append(("swift demangle", "Swift 符号名修饰还原"))
            return info, routes

    # --- CA FE BA BE: Java class 或 Mach-O fat ---
    if head[:4] == b"\xca\xfe\xba\xbe":
        major = u16(head, 6, False)
        if major and 40 <= major <= 100:
            info["format"] = "Java class (JVM 字节码)"
            info["extra"].append("类文件主版本: %d" % major)
            routes.append(("javap -p -c -s", "JDK 自带，最准确的签名与字节码视图"))
            routes.append(("jadx / CFR / Procyon", "反编译为 Java"))
            return info, routes
        nfat = u32(head, 4, False)
        info["format"] = "Mach-O fat binary (通用二进制)"
        info["extra"].append("包含架构数: %s" % nfat)
        routes.append(("lipo -info", "列出内含架构"))
        return info, routes

    # --- DEX ---
    if head[:4] == b"dex\n":
        ver = head[4:8].decode("ascii", "replace").strip("\x00")
        info["format"] = "Dalvik DEX 字节码"
        info["extra"].append("版本: %s" % ver)
        file_size = u32(head, 0x20)
        if file_size:
            info["extra"].append("声明大小: %s bytes" % file_size)
        routes.append(("jadx -d out <dex|apk>", "首选 DEX 反编译"))
        routes.append(("apktool d <apk>", "若来自 APK，先解资源"))
        return info, routes

    # --- WASM ---
    if head[:4] == b"\x00asm":
        info["format"] = "WebAssembly 模块"
        info["extra"].append("版本: %s" % (u32(head, 4, True) or 0))
        routes.append(("wasm-decompile m.wasm", "直接输出类 C 代码"))
        routes.append(("wasm2wat m.wasm", "输出 WAT 文本，便于精读"))
        return info, routes

    # --- Unity metadata ---
    if u32(head, 0, True) == UNITY_METADATA_MAGIC:
        ver = u32(head, 4, True)
        info["format"] = "Unity IL2CPP global-metadata.dat"
        info["extra"].append("metadata 版本: %s" % ver)
        info["extra"].append("未加密（魔数匹配 0xFAB11BAF）")
        routes.append(("Il2CppDumper libil2cpp.so global-metadata.dat outdir", "生成 dummy DLL 与结构头"))
        routes.append(("Il2CppInspector -i <apk>", "自动完成解包+转储"))
        return info, routes

    # --- Python pyc / Lua ---
    if head[2:4] == b"\r\n":
        magic = u16(head, 0)
        info["format"] = "Python .pyc 字节码"
        guess = PYC_MAGIC.get(magic or 0)
        info["extra"].append("magic: 0x%04X%s" % (magic or 0, (" → 推定 Python %s" % guess) if guess else "（版本未知）"))
        routes.append(("decompyle3 / uncompyle6", "稳定支持 ≤3.8"))
        routes.append(("pycdc", "对 3.9+ 支持更好"))
        return info, routes

    if head[:4] == b"\x1bLua":
        info["format"] = "Lua 字节码"
        info["extra"].append("版本字节: %s" % head[4])
        routes.append(("unluac / luadec", "注意字节码版本需与工具匹配"))
        return info, routes

    # --- 文本 ---
    try:
        text = head.decode("utf-8")
        printable = sum(1 for ch in text if ch.isprintable() or ch in "\r\n\t")
        if printable / max(1, len(text)) > 0.9:
            info["format"] = "文本文件（脚本/配置/JSON/源码）"
            info["extra"].append("可直接阅读，无需反编译")
            return info, routes
    except Exception:
        pass

    info["format"] = "未知格式"
    info["extra"].append("头部字节: %s" % head[:16].hex(" "))
    routes.append(("binwalk -eM", "尝试识别嵌套/嵌入结构"))
    return info, routes


def collect_fingerprints(path, size, sample_mb=4):
    """扫描文件头部与尾部，匹配语言/工具链指纹。"""
    hits = {}
    limit = sample_mb * 1024 * 1024
    chunks = []
    with open(path, "rb") as f:
        chunks.append(f.read(min(size, limit)))
        if size > limit:
            f.seek(max(0, size - limit))
            chunks.append(f.read(limit))
    blob = b"".join(chunks)
    for needle, verdict, conf in FINGERPRINTS:
        if needle in blob and verdict not in hits:
            hits[verdict] = conf
    return hits


def main():
    ap = argparse.ArgumentParser(description="编译产物定性侦察")
    ap.add_argument("target")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--scan-mb", type=int, default=32, help="熵扫描最大读取量 (MB)")
    ap.add_argument("--strings", type=int, default=12, help="展示的可疑字符串条数")
    args = ap.parse_args()

    path = Path(args.target)
    if not path.is_file():
        print("错误: 不是文件: %s" % path, file=sys.stderr)
        return 2

    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(4096)

    info, routes = classify(head, path)
    fps = collect_fingerprints(path, size)
    overall, high_ratio, hot = scan_entropy(path, max_scan_mb=args.scan_mb)

    warnings = []
    fmt = str(info.get("format", ""))
    is_container = any(fmt.startswith(p) for p in COMPRESSED_FORMATS)
    if is_container:
        routes.append(("解包 / 解码后重跑本工具", "容器类文件的内部构件才是分析对象（如 APK 内的 DEX 与 .so）"))
        if high_ratio > 0.5:
            warnings.append("容器类格式：高熵属其正常形态（压缩/编码所致），不构成保护迹象")
    else:
        if overall > 7.2:
            warnings.append("整体熵 %.2f > 7.2：疑似加密或强压缩，静态分析可能受阻" % overall)
        elif high_ratio > 0.2:
            warnings.append("%.0f%% 的区块熵 > 7.2：存在局部加密/压缩区段，建议用 section_entropy.py 定位" % (high_ratio * 100))
    if any("UPX" in k for k in fps):
        warnings.append("命中 UPX 指纹：可尝试 `upx -d` 直接脱壳")
    if size > 0 and size < 1024 and "未知" in fmt:
        warnings.append("文件过小，可能仅为片段或壳的前置数据")

    if args.json:
        print(json.dumps({
            "path": str(path), "size": size,
            "format": info.get("format"), "arch": info.get("arch"),
            "bits": info.get("bits"), "endian": info.get("endian"),
            "details": info.get("extra", []),
            "fingerprints": [{"verdict": k, "confidence": v} for k, v in fps.items()],
            "entropy": {"overall": round(overall, 3), "high_ratio": round(high_ratio, 3),
                        "hotspots": [{"offset": o, "entropy": round(h, 3)} for o, h in hot]},
            "warnings": warnings,
            "suggested_routes": [{"tool": t, "reason": r} for t, r in routes],
        }, ensure_ascii=False, indent=2))
        return 0

    print("=" * 62)
    print("产物定性侦察: %s" % path.name)
    print("=" * 62)
    print("文件大小 : %s bytes (%.2f MB)" % (size, size / 1048576))
    print("格式     : %s" % info.get("format"))
    if info.get("arch"):
        print("架构     : %s %s %s" % (info.get("arch"), info.get("bits", ""), info.get("endian", "")))
    for line in info.get("extra", []):
        print("           - %s" % line)

    print("\n--- 语言 / 工具链指纹 (事实) ---")
    if fps:
        for verdict, conf in fps.items():
            print("  [命中] %s (%s)" % (verdict, conf))
    else:
        print("  (未命中已知指纹)")

    print("\n--- 熵值分析 (事实) ---")
    print("  整体熵 : %.3f / 8.0" % overall)
    print("  高熵占比: %.1f%%  (>7.2)" % (high_ratio * 100))
    if hot:
        print("  最高熵区块:")
        for off, h in hot:
            print("    0x%08X  熵=%.3f" % (off, h))

    print("\n--- 保护 / 风险迹象 (推断) ---")
    if warnings:
        for w in warnings:
            print("  [!] %s" % w)
    else:
        print("  (未发现明显保护迹象)")

    print("\n--- 建议下一步 ---")
    if routes:
        for tool, reason in routes:
            print("  → %s" % tool)
            print("      %s" % reason)
    else:
        print("  (暂无路由建议，请补充文件上下文)")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
