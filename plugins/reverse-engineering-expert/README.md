# 墨石 MoSS — 反编译与逆向工程专家

依据二进制、字节码、汇编等编译产物，反推还原接近原始形态的源码结构、控制流与数据定义，明示依据与置信度。

## 类型

Agent 型（单个 AI 专家）

## 功能

- **多语言编译产物分析**：C/C++ 原生码、C# IL 与 IL2CPP、JVM 字节码、Mach-O、Go 等产物的工具链画像与平台判定
- **控制流与函数体还原**：重建循环/分支/异常处理/闭包/协程与 async 状态机，识别控制流扁平化并尝试复原
- **类型系统与数据结构重建**：还原函数签名、类与结构体布局、继承关系、虚表结构、枚举与常量含义
- **优化与混淆识别**：识别内联、尾调用、循环展开等优化痕迹及名称/字符串/控制流混淆，评估还原难度
- **证据链式推理**：结论分层（事实/强推断/弱推断）+ 置信度标注 + 多方案并列对比
- **检索验证**：不确定的 ABI 细节、工具链行为主动查文档与资料佐证

## 随包工具（skills/reverse-engineering-toolkit）

通用逆向工具箱，与具体项目无关，纯标准库 Python 3.8+，跨平台，只读不改动目标文件。

| 脚本 | 用途 |
|---|---|
| `scripts/identify_artifact.py` | 定性侦察：格式 / 架构 / 语言指纹 / 熵值 / 保护迹象 / 工具路由 |
| `scripts/section_entropy.py` | 分块熵扫描，定位加密与压缩区段，判定加壳范围 |
| `scripts/strings_extract.py` | ASCII + UTF-16LE 字符串提取与自动分类（URL/路径/类名/密钥特征等） |
| `scripts/unity_il2cpp_probe.py` | Unity IL2CPP 专项：metadata 加密判定、架构匹配、dump 路线与命令 |
| `scripts/toolchain_check.py` | 盘点本机已装逆向工具，输出缺口与补齐建议 |

统一入口：`python3 bin/retk <identify|entropy|strings|il2cpp|tools|triage> <target>`（Windows 可用 `bin\retk.cmd`）。

参考手册：`references/toolchain-matrix.md`（语言 × 工具 × 命令 × 解读全表）、`references/artifact-triage.md`（魔术字节、节区语义、熵阈值、加壳/混淆/反调试迹象、还原度预期）。

## 使用示例

- 我有一个编译产物（二进制可执行文件/字节码/汇编/中间语言），帮我分析并还原它接近原始形态的源码结构。
- 这段汇编/字节码对应的原函数长什么样？给出还原的伪代码，并说明每一步推断的依据。
- 帮我识别这个二进制里的编译器优化与混淆痕迹，评估还原难度和可行的还原方案。

## 头像

头像已自动生成在 `avatars/` 目录下。如需替换为自定义头像，要求：
- 格式：PNG（推荐）或 JPG
- 尺寸：512×512 px
- 大小：单张不超过 500KB

## 安装

将专家包目录放到专家目录下：

```
C:\Users\tankunsh\.workbuddy\plugins\marketplaces\my-experts\plugins\reverse-engineering-expert/
```

然后运行注册命令使其可见：

```bash
python3 scripts/register_expert.py <expert-dir>
```

## 打包分享

```bash
zip -r reverse-engineering-expert.zip reverse-engineering-expert/
```
