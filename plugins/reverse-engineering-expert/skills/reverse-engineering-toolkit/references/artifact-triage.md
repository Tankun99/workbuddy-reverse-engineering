# 产物定性判定手册

逆向的第一步不是反编译，而是**认脸**。本手册给出魔术字节表、节区语义、熵阈值和保护手段迹象，用于支撑 `scripts/` 的输出解读。

---

## 一、魔术字节速查

| 头部字节（hex） | 格式 | 附加判定 |
|---|---|---|
| `4D 5A` (`MZ`) | PE（Windows 可执行/DLL） | 偏移 `0x3C` 存 PE 头偏移；`PE\0\0` 后 2 字节为机器码 |
| `7F 45 4C 46` (`\x7fELF`) | ELF（Linux/Android/嵌入式） | `e_ident[4]`=1→32 位 / 2→64 位；`e_ident[5]`=1→小端 |
| `FE ED FA CE` | Mach-O 32 位（小端） | 字节序反之为大端 `CE FA ED FE` |
| `FE ED FA CF` | Mach-O 64 位 | 同上，`CF FA ED FE` 为大端 |
| `CA FE BA BE` | **歧义**：Java class 或 Mach-O fat | 读偏移 6 的 2 字节：40–100 → Java class（主版本号）；否则 Mach-O fat binary |
| `64 65 78 0A` (`dex\n`) | Dalvik 字节码 | 偏移 4–6 为版本，如 `035` |
| `50 4B 03 04` (`PK\x03\x04`) | ZIP 家族 | 需看内部条目：APK / JAR / AAR / IPA / XPI / Unity 数据 |
| `00 61 73 6D` (`\0asm`) | WebAssembly | 偏移 4 为版本（当前 1） |
| `AF 1B B1 FA`（小端 `0xFAB11BAF`） | Unity IL2CPP `global-metadata.dat` | 偏移 4 为 metadata 版本（常见 24/27/29/31） |
| `?? ?? 0D 0A` | Python `.pyc` | 前 2 字节为 magic，需映射 Python 版本 |
| `1B 4C 75 61` | Lua 字节码 | 偏移 4 为版本（`51`/`53`/`54`） |
| `D8 0D 0D 0A` / `0A 0D 0D 0A` | PyInstaller 解包后的 `.pyc` 变体 | 需先 pyinstxtractor |
| `89 50 4E 47` | PNG | — |
| 无魔术字节、全文本 | 脚本/配置/JSON | 直接阅读 |

### ZIP 家族内部条目判定

| 命中条目 | 结论 |
|---|---|
| `AndroidManifest.xml` + `classes*.dex` | Android APK |
| `META-INF/MANIFEST.MF`（无 dex） | Java JAR |
| `lib/<abi>/libil2cpp.so` + `assets/bin/Data/Managed/Metadata/global-metadata.dat` | Unity IL2CPP 构建（Android） |
| `assets/bin/Data/Managed/*.dll`（无 libil2cpp） | Unity Mono 构建 |
| `Payload/*.app/` | iOS IPA |
| `*.xpi` / `install.rdf` | Firefox 扩展 |

---

## 二、节区语义（定位关键信息的锚点）

### PE

| 节名 | 内容 | 用途 |
|---|---|---|
| `.text` | 代码 | 主分析对象 |
| `.rdata` | 只读数据、导入表、RTTI | 字符串与虚表线索 |
| `.data` / `.bss` | 全局变量 | 常量、配置 |
| `.pdata` / `.xdata`（x64） | 异常展开信息 | **函数边界恢复的黄金数据** |
| `.rsrc` | 资源 | 图标、嵌入文件、清单 |
| `.reloc` | 重定位 | 判断是否可 ASLR |
| `.vmp0`/`.vmp1` | VMProtect | 加壳 |
| `.themida` | Themida | 加壳 |
| `.enigma*` | Enigma Protector | 加壳 |

### ELF

| 节名 | 内容 | 用途 |
|---|---|---|
| `.text` | 代码 | 主分析对象 |
| `.rodata` | 只读常量、字符串 | 字符串线索 |
| `.data.rel.ro` | 虚表（C++） | **还原类与虚函数的关键** |
| `.dynsym` / `.dynstr` | 动态符号 | 导出/导入函数名 |
| `.symtab`（若未 strip） | 全量符号 | 最佳情况，直接有函数名 |
| `.init_array` / `.fini_array` | 构造/析构数组 | JNI_OnLoad、静态初始化入口 |

> **Android `.so` 特别提示**：`.dynsym` 通常保留 `JNI_OnLoad`、`Java_*` 导出；未导出函数需靠调用关系推断。

---

## 三、熵阈值判定

熵 = 香农熵，取值 0–8（byte 分布）。使用 `scripts/section_entropy.py` 分块测量。

| 熵值 | 含义 | 处置 |
|---|---|---|
| < 5.0 | 明文、稀疏数据、代码 | 正常，可直接分析 |
| 5.0 – 6.5 | 结构化数据、部分压缩、代码+数据混合 | 正常范围 |
| 6.5 – 7.2 | 压缩数据（zlib/lzma）、打包资源、图片 | 需解压后分析 |
| > 7.2 | **加密或强压缩** | 需脱壳/解密；静态分析在此止步 |
| 全文件均匀高熵 | 整体加密 | 转向动态 dump |

**关键手法**：不要只看整体熵。**分区段扫描**才能发现"头部正常、主体加密"的典型加壳布局。

---

## 四、加壳 / 保护迹象

| 迹象 | 说明 | 判定 |
|---|---|---|
| `UPX!` 字符串 + 高熵节区 | UPX 壳 | `upx -d` 直接解 |
| 节区可写可执行（W+X） | 运行时自解密 | 需脱壳 |
| 入口点位于最后节区 | 壳的典型布局 | 需脱壳 |
| 导入表极少（仅 LoadLibrary/GetProcAddress 等） | 运行时动态解析 API | 需脱壳 |
| 节区名异常（`.vmp`、随机字符） | 商业壳 | 需专业脱壳能力 |
| 文件体积与功能严重不符 | 附加数据或壳 | 检查 overlay |
| 大量 `IsDebuggerPresent` / `ptrace` / `/proc/self/status` | 反调试 | 动态分析需绕过 |
| 时间差检测、`rdtsc` 密集 | 反调试/反模拟 | 同上 |
| 字符串大面积缺失但功能正常 | 字符串加密 | 运行时解密后 dump |
| 大量 `switch` 分发器 + 状态变量 | 控制流平坦化（OLLVM 等） | 需复原逻辑块后重排 |
| 类/方法名无意义（`a`、`b`、`a$1`） | 名称混淆 | 名称不可恢复，只还原语义 |
| 方法体含大量无效指令 | 花指令 | 需清理后反编译 |

---

## 五、语言 / 运行时指纹

| 指纹字符串 | 结论 |
|---|---|
| `mscorlib` / `System.Private.CoreLib` | .NET Framework / .NET |
| `mono_` / `libmonobdwgc` | Mono 运行时 |
| `il2cpp` / `libil2cpp.so` / `Il2Cpp` | Unity IL2CPP |
| `UnityEngine` / `Resources/unity_builtin_extra` | Unity 引擎 |
| `go:buildid` / `runtime.gopanic` / `runtime.morestack` | Go 编译产物 |
| `rustc` / `panicked at` / `core::panicking` | Rust |
| `CPython` / `libpython3` / `Py_` | CPython（或内嵌解释器） |
| `_MEIPASS` / `pyi-` | PyInstaller 打包 |
| `Emscripten` / `__wasm_call_ctors` | WASM（Emscripten 工具链） |
| `MSVC` / `Microsoft Visual C++` | MSVC 工具链 |
| `GCC: (` / `.comment` 中 `GCC:` | GCC |
| `clang version` / `LLVM` | Clang/LLVM |
| `libflutter.so` / `Dart` | Flutter（Dart AOT） |
| `xamarin` / `Mono.Android` | Xamarin |
| `jni` / `Java_com_` / `JNI_OnLoad` | JNI 层（Android Native） |
| `Node.js` / `node::` / `v8::` | Node/V8 嵌入 |

---

## 六、还原度预期（给出承诺前必读）

| 产物类型 | 可恢复 | 不可恢复 |
|---|---|---|
| 未混淆 .NET 程序集 | 近乎完整源码（含名称） | 注释、部分局部变量名 |
| Unity IL2CPP（metadata 未加密） | 类/方法签名、字段、偏移、部分方法体 | 局部变量名、内联后的函数边界 |
| IL2CPP（metadata 加密） | 需动态 dump 后同上 | 未 dump 前几乎无 |
| Java/Kotlin（未混淆） | 结构完整、语义准确 | 泛型具体化、部分 lambda 边界 |
| JVM（R8/ProGuard 无 mapping） | 语义与结构 | 原始名称 |
| 原生 C/C++（有符号+调试信息） | 接近源码结构 | 宏、模板展开前的形态 |
| 原生 C/C++（strip+O2） | 语义与控制流（耗时高） | 类型细节、变量名、内联边界 |
| 加壳/虚拟化保护 | 通常不可静态还原 | 需脱壳或放弃静态路线 |

**汇报口径**：先说清"能到哪一步"，再给结果。不要先给结果再补免责。
