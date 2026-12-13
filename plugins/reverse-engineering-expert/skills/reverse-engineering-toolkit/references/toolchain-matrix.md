# 工具链矩阵（语言/平台 × 工具 × 命令 × 解读）

> 使用原则：**先由 `identify_artifact.py` 定性，再查本表选工具**。命令均给可直接执行的形式；标 † 表示需先安装且非默认在 PATH。

---

## 1. 原生二进制（C / C++ / Rust / Go / Swift / 汇编）

| 环节 | 工具 | 命令 | 输出物 | 解读要点 |
|---|---|---|---|---|
| 基础信息 | `file` / 本工具包 | `identify_artifact.py bin` | 格式、架构、熵 | 先确认 32/64 位与大小端 |
| 节区/符号 | `readelf`（ELF） | `readelf -hSWs bin` | 节区表、符号表、动态符号 | 符号表存在 → 还原难度大幅下降 |
| 节区/导入 | `objdump` | `objdump -d -M intel --no-show-raw-insn bin` | 反汇编清单 | 导入表极少 → 疑似加壳或静态链接 |
| 反编译 | Ghidra（headless） | `analyzeHeadless <proj> tmp -import bin -postScript <script.py> -deleteProject` | 伪 C 代码 | 先跑自动分析，再按函数逐个看 |
| 反编译 | IDA Pro † | `idat64 -A -S"decompiler_script.py" bin` | 伪 C、.idb | 批量导出用 IDAPython |
| 反编译 | radare2 | `r2 -A -qc "afl; pdf @ main; q" bin` | 函数列表、反汇编 | 轻量、可脚本化 |
| 字符串 | `strings` | `strings -a -n 6 -e l bin`（`-e l` = UTF-16LE） | 字符串 | Windows 程序务必加 UTF-16 |
| Go 专项 | GoReSym † | `GoReSym -t bin` | 函数名、类型、buildinfo | 恢复被 strip 的 Go 符号 |
| Go 专项 | redress † | `redress -src bin` | 重构源码树 | Go 保留大量类型元数据，还原度较高 |
| Rust 专项 | `rustfilt` † | `nm -C bin \| rustfilt` | 可读符号 | Rust 名字修饰需 demangle |
| Swift 专项 | `swift demangle` | `nm bin \| swift demangle` | 可读符号 | Mach-O 上注意 `$s` 前缀 |
| 脱壳 | `upx -d` | `upx -d -o out bin` | 解包后的原始文件 | 仅对 UPX 有效；先确认 `UPX!` 标记 |
| 通用解包 | binwalk † | `binwalk -eM bin` | 提取出的嵌入文件 | 用于固件/固件包/自解压体 |

**判定优先级**：符号表 → RTTI → 调试信息（DWARF/PDB）→ 导入表字符串 → 交叉引用推断。

---

## 2. .NET / C# / Mono

| 环节 | 工具 | 命令 | 解读要点 |
|---|---|---|---|
| 反编译 IL | ILSpy（CLI） | `ilspycmd -o outdir MyAsm.dll` | CLI 批量导出最快 |
| 反编译 IL | dnSpy / dnSpyEx † | GUI 打开 `.dll`/`.exe` | 可直接改 IL 并回写 |
| 反编译 IL | dotPeek † | GUI | 导出为工程文件好用 |
| 反混淆 | de4dot † | `de4dot -f MyAsm.dll` | 处理常见混淆器（ConfuserEx 等） |
| 混淆识别 | — | 观察：类名 `A/B/C`、方法体花指令、`switch` 状态机 | 混淆后变量名不可恢复，语义可还原 |
| NativeAOT / R2R | 回到原生工具 | Ghidra / IDA | 已无 IL 元数据，按原生码处理 |
| Unity Mono | — | `assets/bin/Data/Managed/*.dll` 直接用 ILSpy | 未走 IL2CPP 的 Unity 游戏 |

---

## 3. Unity IL2CPP

| 环节 | 工具 | 命令 | 解读要点 |
|---|---|---|---|
| 探针 | 本工具包 | `unity_il2cpp_probe.py game.apk` | 先确认 metadata 是否加密 |
| 转储 | Il2CppDumper † | `Il2CppDumper libil2cpp.so global-metadata.dat outdir` | 产出 dummy DLL + `script.json` + `il2cpp.h` |
| 转储 | Il2CppInspector † | `Il2CppInspector -i game.apk -o out`（自动解包） | 支持 APK/IPA 直读 |
| 阅读结构 | ILSpy / dnSpy | 打开 outdir 下 dummy `*.dll` | 方法体为空，只有签名与偏移 |
| 还原方法体 | IDA | 加载 so + `ida_with_struct_py3.py`（Il2CppDumper 附带） | 应用 `il2cpp.h` 后命名与类型才有意义 |
| 还原方法体 | Ghidra | 使用 `ghidra_with_struct.py` | 同上，跨引用还原度取决于脚本应用质量 |
| metadata 加密 | 动态 dump | 内存中 dump `global-metadata.dat`（frida/Zygisk） | 文件加密时唯一可行路线 |

**关键判断**：`global-metadata.dat` 头部魔数应为 `0xFAB11BAF`（小端）。不是 → 加密或自定义格式，必须转向内存 dump。

---

## 4. JVM / Android（Java / Kotlin / Scala）

| 环节 | 工具 | 命令 | 解读要点 |
|---|---|---|---|
| 解包 APK | `unzip` / apktool † | `apktool d app.apk -o out` | apktool 额外解资源为可读形式 |
| DEX → Java | jadx † | `jadx -d out app.apk` | 首选；`--show-bad-code` 保留不完整代码 |
| DEX → Java | CFR / Procyon † | `java -jar cfr.jar classes.dex` | 某些结构 jadx 失败时换用 |
| class 文件 | `javap` | `javap -p -c -s MyClass.class` | JDK 自带，看签名与字节码最准 |
| 加固识别 | — | 查 `libjiagu.so` / `libshell*.so` / `libDexHelper.so` / `libmobisec.so` | 命中 → 先脱壳 |
| 脱壳 | frida-dexdump † / BlackDex † | `frida -U -f pkg -l dump.js` | 需 root/可调试环境 |
| 反混淆 | — | 有 `mapping.txt` 则用 R8 retrace 还原名称 | 无 mapping 时名称不可恢复，只还原语义 |
| Kotlin 特征 | — | `$continuation` 状态机、`Intrinsics.checkNotNullParameter` | suspend 函数被编译为状态机，需按状态还原 |

---

## 5. Python

| 环节 | 工具 | 命令 | 解读要点 |
|---|---|---|---|
| 版本判定 | 本工具包 | `identify_artifact.py x.pyc` | 由 magic 推 Python 版本 |
| 反编译 | decompyle3 / uncompyle6 † | `decompyle3 x.pyc` | 仅稳定支持 ≤ 3.8 |
| 反编译 | pycdc / pycdas † | `pycdc x.pyc` | 对 3.9+ 支持更好但不完整 |
| 打包体 | pyinstxtractor † | `python pyinstxtractor.py app.exe` | 提取 `PYZ-00.pyz` 与 pyc |
| 打包体 | PyInstaller 特征 | 字符串含 `_MEIPASS`、`pyi-` | 常伴随 `libpython` 动态库 |

---

## 6. 其他语言 / 格式

| 语言/格式 | 工具 | 命令 | 备注 |
|---|---|---|---|
| Java `.class` | `javap` | `javap -p -c Foo.class` | 无需第三方 |
| Lua | unluac † / luadec † | `java -jar unluac.jar x.luac` | 注意 5.1/5.3/5.4 字节码不兼容 |
| WASM | wabt † | `wasm2wat m.wasm` / `wasm-decompile m.wasm` | `wasm-decompile` 直接出类 C 代码 |
| WASM | wasm2c † | `wasm2c m.wasm -o m.c` | 适合算法还原 |
| Flash/AS3 | JPEXS † | GUI | 老项目 |
| 脚本引擎 | — | 查 `luaL_` / `duk_` / `quickjs` / `v8` 符号 | 判断宿主嵌入的解释器 |

---

## 7. 动态分析（高风险，需前置说明）

| 场景 | 工具 | 备注 |
|---|---|---|
| Windows 调试 | x64dbg / WinDbg | 断点、内存 dump、反反调试插件 |
| Linux 调试 | gdb + pwndbg / lldb | `catch syscall` 抓关键调用 |
| Android 注入 | frida / objection | 需 root 或可调试包；用于 dump 解密后数据 |
| iOS | frida / class-dump / Hopper | 越狱环境 |
| 数据包/文件解密 | frida hook 加解密函数 + dump | 加密算法还原的常见终点 |

> 动态分析会执行目标代码。仅对有权分析的目标使用，并在动手前向用户说明风险与前置条件（root/越狱/隔离环境）。
