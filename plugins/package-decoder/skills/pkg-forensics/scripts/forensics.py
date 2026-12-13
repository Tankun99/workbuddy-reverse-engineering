#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
forensics.py —— 未知二进制包/安装器快速取证。

用途：拿到一个来路不明的 .exe/.bin/.npk/.pak 时，一轮跑出：
  1. 文件类型与容器魔数
  2. PE 结构、编译时间、逐节区熵值（判断是否加壳）
  3. 安装器/打包框架指纹（Delphi-Inno Setup / NSIS / InstallShield / Unity / NeoX ...）
  4. 载荷熵采样（区分 压缩 / 加密 / 明文）
  5. 已知资产魔数扫描（glTF / UnityFS / PACK / zip / 7z / rar / NPK ...）
  6. 多分片同族判定（兄弟文件共享魔数 → 同一套容器）

只读，不执行、不修改被勘察的样本。

用法：
    python forensics.py <文件或目录> [--sample-mb 8]
"""

import argparse
import collections
import datetime
import math
import os
import re
import struct
import sys

# 已知资产/容器魔数 —— 命中即说明载荷是可识别的公开格式
# 硬性要求：魔数长度 >= 4 字节。
# 原因：在 8 MB 的加密载荷里，3 字节魔数的期望命中数约 0.5 次（1/2^24 空间），
# 假阳性率接近 50%，会把随机数据误判成 NetEase NPK / Unreal 资产。宁可漏报不可误报。
MAGICS = {
    b"glTF":      "glTF 2.0 (GLB/GLTF) 3D 资产",
    b"UnityFS":   "Unity AssetBundle",
    b"UnityWeb":  "Unity Web AssetBundle",
    b"PACK":      "id Tech PAK",
    b"PK\x03\x04": "ZIP 容器",
    b"7z\xbc\xaf\x27\x1c": "7-Zip 容器",
    b"Rar!\x1a\x07": "RAR 容器",
    b"\x28\xb5\x2f\xfd": "Zstandard 压缩流",
    b"\x04\x22\x4d\x18": "LZ4 压缩流",
    b"\xfd7zXZ\x00": "XZ 容器",
    b"\x89PNG\r\n\x1a\n": "PNG 图像",
    b"OggS":      "Ogg 音频",
    b"RIFF":      "RIFF 容器（WAV/AVI/WebP）",
    b"\x1f\x8b\x08": "GZIP 流",
}
# 兜底断言：任何短于 4 字节的条目都是误报源，直接拒绝加载
MAGICS = {k: v for k, v in MAGICS.items() if len(k) >= 4}

# 打包/安装框架指纹 —— 出现在 PE 字符串里即命中
FRAMEWORKS = {
    "Inno Setup": ["TSetupHeader", "TSetupVersionData", "SetupCompressMethod",
                   "cmLZMA", "cmLZMA2", "TLZMA1SmallDecompressor",
                   "CreateUninstallRegKey", "UninstallDisplayIcon", "SetupMutex"],
    "NSIS": ["Nullsoft", "NSIS", "nsExec", "NSIS Error"],
    "InstallShield": ["InstallShield", "inst32i", "InstallShield Script"],
    "WiX/MSI": ["Windows Installer", "MSI Exec"],
    "Unity": ["UnityPlayer", "UnityEngine", "il2cpp", "mainData"],
    "Delphi 编译": ["Embarcadero", "CodeGear", "Borland", "System.SysUtils", "VAnsiString"],
    "Microsoft Visual C++": ["msvcp", "MSVCR", "api-ms-win-crt"],
    "Go 编译": ["Go build ID", "runtime.main", "golang"],
    "Electron": ["electron.exe", "chromium", "node_modules"],
}


def entropy(b: bytes) -> float:
    if not b:
        return 0.0
    c = collections.Counter(b)
    n = len(b)
    return -sum((v / n) * math.log2(v / n) for v in c.values())


def head_magic(path, n=16):
    with open(path, "rb") as f:
        return f.read(n)


def parse_pe(path):
    d = open(path, "rb").read()
    if d[:2] != b"MZ":
        return None
    e = struct.unpack_from("<I", d, 0x3C)[0]
    if d[e:e + 4] != b"PE\x00\x00":
        return None
    machine, nsec, tds, _, _, _, chars = struct.unpack_from("<HHIIIHH", d, e + 4)
    opt = e + 24
    magic = struct.unpack_from("<H", d, opt)[0]
    subsystem = struct.unpack_from("<H", d, opt + 68)[0]
    sec = opt + (224 if magic == 0x10B else 240)

    out = {
        "machine": machine,
        "bits": "PE32" if magic == 0x10B else "PE32+" if magic == 0x20B else "?",
        "subsystem": {2: "GUI", 3: "CUI"}.get(subsystem, str(subsystem)),
        "compiled": datetime.datetime.fromtimestamp(tds, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "sections": [],
    }
    for i in range(nsec):
        o = sec + i * 40
        name = d[o:o + 8].rstrip(b"\x00").decode("latin1")
        _vs, _va, rsize, rawptr = struct.unpack_from("<IIII", d, o + 8)
        blob = d[rawptr:rawptr + rsize] if rsize and rawptr + rsize <= len(d) else b""
        out["sections"].append((name, rsize, entropy(blob)))
    return out, d


def scan_frameworks(d: bytes):
    hits = {}
    for fw, keys in FRAMEWORKS.items():
        found = [k for k in keys if k.encode() in d]
        if found:
            hits[fw] = found[:4]
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--sample-mb", type=int, default=8)
    args = ap.parse_args()

    target = args.target
    if os.path.isdir(target):
        files = [os.path.join(target, f) for f in sorted(os.listdir(target))
                 if os.path.isfile(os.path.join(target, f))]
    else:
        files = [target]

    if not files:
        print("目录为空")
        return 1

    print("=" * 68)
    print(" 二进制包取证报告")
    print("=" * 68)

    magics = {}
    for p in files:
        try:
            h = head_magic(p)
        except OSError as e:
            print(f"[skip] {p}: {e}")
            continue
        size = os.path.getsize(p)
        m = h[:8]
        magics.setdefault(m, []).append(os.path.basename(p))
        print(f"\n--- {os.path.basename(p)}  ({size:,} 字节) ---")
        print(f"  魔数  : {m!r}")
        print(f"  前16B : {h.hex()}")

        pe = parse_pe(p)
        d = None
        if pe:
            info, d = pe
            print(f"  PE    : {info['bits']} machine=0x{info['machine']:04x} "
                  f"子系统={info['subsystem']} 编译={info['compiled']}")
            for name, rsize, ent in info["sections"]:
                flag = "  <- 高熵，疑似加壳" if ent > 7.2 else ""
                print(f"    {name:10s} RawSize=0x{rsize:08x} 熵={ent:6.3f}{flag}")
            fw = scan_frameworks(d)
            if fw:
                print("  框架指纹:")
                for k, v in fw.items():
                    print(f"    {k:22s} 证据={v}")

        # 载荷熵采样
        fh = open(p, "rb")
        S = args.sample_mb * 1024 * 1024
        for label, pos in (("head", 4096), ("mid", size // 2), ("tail", max(0, size - S))):
            fh.seek(pos)
            b = fh.read(min(S, 2 * 1024 * 1024))
            if not b:
                continue
            ent = entropy(b)
            verdict = ("明文/低压缩" if ent < 6.5 else
                       "压缩" if ent < 7.9 else "压缩或加密（高熵）")
            print(f"  {label:5s} 熵={ent:.4f} 字节值={len(set(b)):3d}/256  → {verdict}")
            for mg, desc in MAGICS.items():
                if mg in b:
                    print(f"        命中魔数 {mg!r} → {desc}")
        fh.close()

    # 同族判定
    print("\n" + "=" * 68)
    print(" 分片同族判定")
    print("=" * 68)
    for m, names in magics.items():
        tag = "同一套容器" if len(names) > 1 else "单一文件"
        print(f"  魔数 {m!r:14s} → {len(names)} 个文件（{tag}）: {', '.join(names[:6])}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
