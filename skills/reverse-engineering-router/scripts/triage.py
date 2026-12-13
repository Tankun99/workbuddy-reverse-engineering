#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""triage.py — 逆向任务总控路由判定

一条命令给出：这是什么 → 该走哪条线 → 该加载哪个技能 → 下一步敲什么。

优先复用已安装的 identify_artifact.py 做完整侦察；该脚本缺失时退回内置迷你识别。
纯标准库，只读，跨平台。

用法:
    python3 triage.py "<目标>" [--json] [--quiet]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HOME = Path.home()
CONFIG = Path(os.environ.get("WORKBUDDY_CONFIG_DIR", str(HOME / ".workbuddy")))
SKILLS_ROOT = CONFIG / "skills"
MY_EXPERTS = CONFIG / "plugins" / "marketplaces" / "my-experts" / "plugins"

SKILL_PATHS = {
    # 墨石包（代码层）
    "reverse-engineering-toolkit": [
        MY_EXPERTS / "reverse-engineering-expert" / "skills" / "reverse-engineering-toolkit",
    ],
    # 破壁人包（资源层）—— 技能已按功能归入专家包，不再是用户级全局技能
    "pkg-unpack": [
        MY_EXPERTS / "package-decoder" / "skills" / "pkg-unpack",
    ],
    "neox-asset-toolchain": [
        MY_EXPERTS / "package-decoder" / "skills" / "neox-asset-toolchain",
        SKILLS_ROOT / "neox-asset-toolchain",            # 兼容未迁移的旧布局
    ],
    "mpaas-h5-offline-unpack": [
        MY_EXPERTS / "package-decoder" / "skills" / "mpaas-h5-offline-unpack",
        SKILLS_ROOT / "mpaas-h5-offline-unpack",         # 兼容未迁移的旧布局
    ],
    "pkg-forensics": [
        MY_EXPERTS / "package-decoder" / "skills" / "pkg-forensics",
        SKILLS_ROOT / "pkg-forensics",                   # 兼容未迁移的旧布局
    ],
}

ROUTES = {
    "A": {
        "name": "Unity IL2CPP",
        "skills": ["reverse-engineering-toolkit"],
        "why": "存在 libil2cpp.so / global-metadata.dat / Unity 指纹",
    },
    "A2": {
        "name": "Android / JVM",
        "skills": ["reverse-engineering-toolkit"],
        "why": "APK 或 JVM 字节码体系",
    },
    "A3": {
        "name": "mPaaS H5 离线层",
        "skills": ["mpaas-h5-offline-unpack"],
        "why": "APK 内含 assets/*.amr 离线包；先吃这层（零加固），再考虑啃 DEX",
    },
    "B": {
        "name": "NeoX 游戏资源包",
        "skills": ["pkg-unpack", "neox-asset-toolchain"],
        "why": "命中 .npk / NXPK / NeoX 资源体系",
    },
    "C": {
        "name": "通用编译产物",
        "skills": ["reverse-engineering-toolkit"],
        "why": "常规二进制/字节码，按语言选反编译器",
    },
    "D": {
        "name": "安装包分发层 / 私有加密容器",
        "skills": ["pkg-forensics"],
        "why": "安装器或分片容器；先判加密，别急着解",
    },
}

INSTALLER_HINTS = [b"TSetupHeader", b"cmLZMA2", b"Nullsoft", b"InstallShield",
                   b"Inno Setup", b"nsExec", b"Embarcadero"]
NEOX_HINTS = [b"NXPK", b"NeoX", b".mesh\x00", b"res/", b"neox"]
MAGIC = [
    (b"\x7fELF", "ELF"), (b"MZ", "PE"), (b"dex\n", "Dalvik DEX"),
    (b"\x00asm", "WebAssembly"), (b"\x1bLua", "Lua 字节码"),
    (b"PK\x03\x04", "ZIP 家族"), (b"7z\xbc\xaf\x27\x1c", "7-Zip"),
    (b"\x89PNG", "PNG"), (b"\x1f\x8b", "GZIP"),
]


def skill_path(name):
    for cand in SKILL_PATHS.get(name, []):
        if cand.exists():
            return str(cand)
    return ""


def find_toolkit_script(script_name):
    env = os.environ.get("RE_TOOLKIT_SCRIPT")
    cands = []
    if env:
        cands.append(Path(env).parent / script_name)
    for root in SKILL_PATHS["reverse-engineering-toolkit"]:
        cands.append(root / "scripts" / script_name)
    if MY_EXPERTS.exists():
        for pat in ("*/skills/*/scripts/" + script_name,):
            cands.extend(sorted(MY_EXPERTS.glob(pat)))
    for c in cands:
        if c.is_file():
            return c
    return None


def entropy(data):
    if not data:
        return 0.0
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    n = len(data)
    h = 0.0
    for c in counts:
        if c:
            p = c / n
            h -= p * math.log2(p)
    return h


def mini_probe(path: Path):
    """内置迷你识别：identify_artifact.py 不可用时的兜底。"""
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(4096)
        f.seek(0)
        sample = f.read(min(size, 2 * 1024 * 1024))
    fmt = "未知格式"
    for magic, name in MAGIC:
        if head.startswith(magic):
            fmt = name
            break
    if fmt == "ZIP 家族":
        try:
            with zipfile.ZipFile(path) as zf:
                names = [n.lower() for n in zf.namelist()]
                if any(n.endswith("classes.dex") for n in names):
                    fmt = "Android APK"
                if any("libil2cpp.so" in n for n in names) or any("global-metadata.dat" in n for n in names):
                    fmt = "Unity IL2CPP 构建包"
        except Exception:
            pass
    ok = False
    if struct.unpack_from("<I", head + b"\x00" * 4, 0)[0] == 0xFAB11BAF:
        fmt, ok = "Unity global-metadata.dat", True
    return {
        "source": "builtin",
        "size": size,
        "format": fmt,
        "arch": "",
        "fingerprints": [],
        "entropy_overall": round(entropy(sample), 3),
        "high_ratio": None,
        "head_hex": head[:16].hex(" "),
        "head_ascii": "".join(chr(c) if 32 <= c < 127 else "." for c in head[:16]),
        "extra": [],
    }


def full_probe(path: Path):
    script = find_toolkit_script("identify_artifact.py")
    if not script:
        return mini_probe(path)
    try:
        out = subprocess.run([sys.executable, str(script), str(path), "--json"],
                             capture_output=True, text=True, timeout=300)
        data = json.loads(out.stdout)
    except Exception as exc:  # noqa: BLE001
        fb = mini_probe(path)
        fb["extra"].append("identify_artifact.py 调用失败(%s)，已退回内置识别" % exc)
        return fb
    with open(path, "rb") as f:
        head = f.read(4096)
    return {
        "source": "identify_artifact.py",
        "script": str(script),
        "size": data.get("size"),
        "format": data.get("format"),
        "arch": ("%s %s %s" % (data.get("arch") or "", data.get("bits") or "", data.get("endian") or "")).strip(),
        "fingerprints": [f["verdict"] for f in data.get("fingerprints", [])],
        "entropy_overall": (data.get("entropy") or {}).get("overall"),
        "high_ratio": (data.get("entropy") or {}).get("high_ratio"),
        "head_hex": head[:16].hex(" "),
        "head_ascii": "".join(chr(c) if 32 <= c < 127 else "." for c in head[:16]),
        "warnings": data.get("warnings", []),
        "details": data.get("details", []),
        "tools": [r["tool"] for r in data.get("suggested_routes", [])],
    }


def neo_installer_signals(path: Path, head: bytes, probe):
    """返回 (is_installer, is_npk, notes)"""
    notes = []
    low = path.name.lower()
    is_installer = False
    is_npk = False

    if any(h in head for h in INSTALLER_HINTS):
        is_installer = True
        notes.append("头部命中安装器指纹")
    if any(k in low for k in ("setup", "install", "_setup", "installer")):
        is_installer = True
        notes.append("文件名含 setup/install")
    if low.endswith(".npk"):
        is_npk = True
        notes.append("扩展名 .npk")
    if any(k in (probe.get("format") or "") for k in ("NeoX",)):
        is_npk = True
    if any("NeoX" in f or "npk" in f.lower() for f in probe.get("fingerprints", [])):
        is_npk = True
    if any(h in head for h in NEOX_HINTS):
        is_npk = True
        notes.append("头部命中 NeoX 特征")

    sibs = list(path.parent.glob("*.bin")) if path.parent.exists() else []
    if len(sibs) >= 2 and is_installer:
        total = sum(s.stat().st_size for s in sibs if s.is_file())
        notes.append("同目录存在 %d 个 .bin 分片（合计 %.1f GB）→ 分片式安装包"
                     % (len(sibs), total / 1024 ** 3))
    return is_installer, is_npk, notes


def scan_dir(path: Path):
    hits = {"npk": 0, "mesh": 0, "gim": 0, "managed": 0, "metadata": 0, "il2cpp": 0, "dex": 0, "res_dir": 0}
    try:
        for f in path.rglob("*"):
            if not f.is_file():
                continue
            low = f.name.lower()
            if low.endswith(".npk"):
                hits["npk"] += 1
            elif low.endswith(".mesh"):
                hits["mesh"] += 1
            elif low.endswith((".gim", ".mtg")):
                hits["gim"] += 1
            elif low.endswith(".dll") and "managed" in str(f).lower():
                hits["managed"] += 1
            elif low == "global-metadata.dat":
                hits["metadata"] += 1
            elif low == "libil2cpp.so":
                hits["il2cpp"] += 1
            elif low.endswith(".dex"):
                hits["dex"] += 1
            elif f.is_dir() and low == "res":
                hits["res_dir"] += 1
    except Exception:
        pass
    return hits


def mpaas_amr_count(path: Path):
    """APK 内是否含 mPaaS/Alipay 系 H5 离线包（assets/**/*.amr）。

    命中意味着可以先吃资源层：离线包通常几 MB~几十 MB 明文前端逻辑，
    且壳不保护 assets/**，性价比远高于直接啃加固 DEX。
    """
    try:
        if not zipfile.is_zipfile(path):
            return 0
        with zipfile.ZipFile(path) as zf:
            return sum(1 for n in zf.namelist() if n.lower().endswith(".amr"))
    except Exception:
        return 0


def decide(path: Path):
    if path.is_dir():
        hits = scan_dir(path)
        if hits["npk"] or hits["mesh"] or hits["gim"] or hits["res_dir"]:
            return "B", "目录内含 NPK/NeoX 资源（npk=%d mesh=%d gim=%d res=%d）" % (
                hits["npk"], hits["mesh"], hits["gim"], hits["res_dir"]), hits
        if hits["metadata"] or hits["il2cpp"]:
            return "A", "目录内含 IL2CPP 构件（metadata=%d il2cpp=%d）" % (
                hits["metadata"], hits["il2cpp"]), hits
        if hits["managed"]:
            return "A", "目录内含托管 DLL（Mono 构建）", hits
        if hits["dex"]:
            return "A2", "目录内含 DEX", hits
        return "?", "目录内未发现已知逆向构件", hits

    with open(path, "rb") as f:
        head = f.read(4096)
    probe = full_probe(path)
    fmt = probe.get("format") or ""
    fps = probe.get("fingerprints", [])
    ent = probe.get("entropy_overall")
    is_installer, is_npk, notes = neo_installer_signals(path, head, probe)
    probe["notes"] = notes

    if is_npk:
        return "B", "；".join(notes) or "NeoX 资源体系", probe
    if is_installer:
        why = "；".join(notes)
        if ent is not None and ent >= 7.2:
            why += "；整体熵 %.3f（分发层已加密/压缩）" % ent
        return "D", why, probe
    if fmt.startswith("Unity IL2CPP"):
        return "A", "识别为 Unity IL2CPP 构建包", probe
    if any("IL2CPP" in f or "Unity" in f for f in fps):
        return "A", "指纹：%s" % ", ".join(fps), probe
    # mPaaS 判定要排在通用 APK 之前：同是 APK，但走法完全不同
    n_amr = mpaas_amr_count(path)
    if n_amr:
        probe["amr_count"] = n_amr
        return "A3", "APK 内含 %d 个 .amr 离线包（mPaaS H5 层，零加固，优先解）" % n_amr, probe
    if fmt.startswith(("Android APK", "iOS IPA")) or "JVM" in fmt or any("JVM" in f for f in fps):
        return "A2", "识别为 %s" % fmt, probe
    if fmt == "Dalvik DEX 字节码":
        return "A2", "识别为 DEX", probe
    if fmt.startswith("Unity global-metadata") or fmt.startswith("Unity IL2CPP"):
        return "A", "识别为 Unity IL2CPP 元数据", probe
    if fmt in ("PE", "PE (Windows)") or fmt.startswith("ELF") or fmt.startswith("Mach-O"):
        return "C", "原生二进制（%s），走通用反编译线" % fmt, probe
    if fmt in ("Python .pyc 字节码", "WebAssembly 模块", "Lua 字节码", "Java class (JVM 字节码)"):
        return "C", "识别为 %s" % fmt, probe
    if fmt == "未知格式" and ent is not None and ent >= 7.98:
        return "D", "未知魔数 + 熵 %.3f（满值）→ 私有加密容器" % ent, probe
    if fmt in ("ZIP 归档", "7-Zip 归档", "GZIP 压缩"):
        return "D", "归档/压缩容器，先解出内部构件再判定", probe
    return "?", "未能确定路线，请补充上下文或提供产物片段", probe


def main():
    ap = argparse.ArgumentParser(description="逆向任务总控路由判定")
    ap.add_argument("target")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="只输出路线结论")
    args = ap.parse_args()

    path = Path(args.target)
    if not path.exists():
        print("错误: 目标不存在: %s" % path, file=sys.stderr)
        return 2

    route, why, probe = decide(path)
    info = ROUTES.get(route, {"name": "待定", "skills": [], "why": ""})

    if args.quiet:
        print("%s %s" % (route, info["name"]))
        return 0

    if args.json:
        print(json.dumps({
            "target": str(path),
            "route": route,
            "route_name": info["name"],
            "reason": why,
            "load_skills": [{"name": s, "path": skill_path(s)} for s in info["skills"]],
            "probe": probe,
        }, ensure_ascii=False, indent=2))
        return 0

    print("=" * 66)
    print("逆向任务路由判定")
    print("=" * 66)
    print("目标    : %s" % path)
    print("侦察来源: %s" % probe.get("source"))
    print("格式    : %s" % probe.get("format"))
    if probe.get("arch"):
        print("架构    : %s" % probe["arch"])
    if probe.get("fingerprints"):
        print("指纹    : %s" % ", ".join(probe["fingerprints"]))
    if probe.get("entropy_overall") is not None:
        extra = ""
        if probe.get("high_ratio") is not None:
            extra = " | 高熵占比 %.1f%%" % (probe["high_ratio"] * 100)
        print("整体熵  : %s%s" % (probe["entropy_overall"], extra))
    if probe.get("head_hex"):
        print("头部    : %s  (%s)" % (probe["head_hex"], probe["head_ascii"]))
    for n in probe.get("notes", []):
        print("  · %s" % n)
    for d in probe.get("details", [])[:6]:
        print("  - %s" % d)

    print("\n路线    : 【%s】%s" % (route, info["name"]))
    print("判定依据: %s" % why)

    print("\n自动加载:")
    for s in info["skills"]:
        p = skill_path(s)
        print("  → %s" % s)
        print("      %s" % (p if p else "(未找到目录；技能应在 %s\\<专家包>\\skills\\ 下)" % MY_EXPERTS))

    print("\n下一步命令:")
    tk = skill_path("reverse-engineering-toolkit")
    if route == "A":
        if tk:
            print("  python \"%s\\scripts\\unity_il2cpp_probe.py\" \"%s\"" % (tk, path))
        print("  → 若 metadata 未加密：Il2CppDumper libil2cpp.so global-metadata.dat outdir")
    elif route == "A2":
        if tk:
            print("  python \"%s\\scripts\\strings_extract.py\" \"%s\" --classify" % (tk, path))
        print("  → jadx -d out <apk>  ／ 加固则先用 frida-dexdump 脱壳")
    elif route == "A3":
        mu = skill_path("mpaas-h5-offline-unpack")
        n = probe.get("amr_count", "?")
        print("  # 检测到 %s 个 .amr 离线包。先吃这层（零加固），别一上来就啃 DEX。" % n)
        print("  python \"%s\\scripts\\amr_unpack.py\" \"%s\" --out <输出目录>" % (mu or "<mpaas-h5-offline-unpack>", path))
        print("  python \"%s\\scripts\\h5_contract.py\" <输出目录>   # 页面清单 + RPC 契约 + JSAPI" % (mu or "<mpaas-h5-offline-unpack>"))
        print("  python \"%s\\scripts\\fetch_remote_pages.py\" <url清单.txt> --dest <目录>  # 抓运行时页面" % (mu or "<mpaas-h5-offline-unpack>"))
        print("  → 离线包只是业务交互层；要还原代码逻辑再走 A2（墨石 reverse-engineering-toolkit）")
    elif route == "B":
        pu = skill_path("pkg-unpack")
        print("  python \"%s\\scripts\\_npk_dump.py\" ...   # 先做字段级横向 diff 分类" % (pu or "<pkg-unpack>"))
        print("  python \"%s\\scripts\\_npk_unpack.py\" <关键词> [输出目录]   # 无密钥 res 包" % (pu or "<pkg-unpack>"))
    elif route == "C":
        if tk:
            print("  python \"%s\\scripts\\identify_artifact.py\" \"%s\"" % (tk, path))
        print("  → 按 references/toolchain-matrix.md 查表选反编译器（Ghidra/jadx/ILSpy/dnSpy…）")
    elif route == "D":
        pf = skill_path("pkg-forensics")
        print("  python \"%s\\scripts\\forensics.py\" \"%s\"" % (pf or "<pkg-forensics>", path))
        print("  ⚠ 若判定为加密容器：不要逆安装器，改为「安装游戏 → 从安装目录取资源包」")

    if route == "D" and probe.get("entropy_overall") and probe["entropy_overall"] >= 7.98:
        print("\n硬规则命中: 熵满值 + 无明文结构 → 判定加密（非压缩），静态解开代价极高。")
        print("            建议直接转入「装后取资源」路线，跳过分发层。")
    if route == "?":
        print("\n建议: 提供产物片段/上下文，或先跑 identify_artifact.py 看更详细的报告。")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
