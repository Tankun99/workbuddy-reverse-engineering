# 还原与复刻方法论（源自 REA / Reverse Engineer Anything）

> REA（github.com/morluto/rea，2026-10 破 12 万星）的核心贡献不是工具本身，而是把
> "Agent 逐函数还原 + 双通道验证 + 证据账本"固化成可复现的工作流。
> 本文件是该方法的本地化模板，主 SKILL.md 硬规则 18–21 的展开。按需加载。

## 1. 逐函数还原循环

每个函数走完 ①→⑦ 再开下一个：

| 步 | 动作 | 关键点 |
|---|---|---|
| ① 三件套 | 伪代码 + 指令视图 + callers | 三个视图缺一不可，只看伪代码必翻车 |
| ② 交叉找差异 | 伪代码 vs 指令视图逐行对 | 差异即线索：缺输入→查栈参数；多转换→查调用约定/浮点约定 |
| ③ 落证据 | read_bytes 解码常量；追 caller | little-endian 解码 double/float/u32；参数语义看 caller 压参前算术 |
| ④ 写还原代码 | C / 伪代码 / 项目语言 | 命名还原语义（caller 上下文 + 字符串提示），不写 a/b/c |
| ⑤ 行为 oracle | 枚举输入域对比原函数 | 见 §3 |
| ⑥ 字节比对 | compiler replay | 见 §4，无 pinned 工具链可跳过但需注明 |
| ⑦ 记账 | PROGRESS.md + OWNER 笔记 | 见 §5 |

**实战示例（REA 官方 DX-Ball 案例压缩版）：**

- 伪代码第一版给出 `FUN_00406400(void)`——看似无参纯转换。
- 指令视图暴露 `MOV EAX, [EBP+8]` → 实际有一个整数参数。差异 = 继续查。
- 追 caller `0x411f40`：压参前做 `x*30+20` → 参数是砖块屏幕坐标。
- 读常量：`0x420068 → 1.5625`、`0x420070 → 500.0`、`0x4210a0 → 1.0`。
- 还原：`pan = (x*1.5625 − 500.0) * pan_scale`。
- 验证：3205 行为 case 全对 + VC4.0 replay 63 字节全匹配。

## 2. 证据引用格式（Evidence）

每条事实性结论挂一行可溯源引用：

```
[EVD-012] 常量 1.5625 @ 0x420068 · DXBALL.EXE sha256:xxxx · read_bytes(0x420068,8) LE double · REA 4.1.0 / Ghidra 11.x
[EVD-013] 行为对比 3205/3205 通过 · oracle 脚本 scripts/test_pan.py · 输入 0–640 × scale{0,0.5,1,20,-1}
```

规则：结论里写 `[EVD-012]` 即可；证据本体集中在调查笔记底部清单，不散落正文。

## 3. 行为 oracle 设计矩阵

- **输入域枚举**：边界值（0 / max / 负数）+ 全整数扫描 + 特征值（如调用点实际传入的值）。
- **参数矩阵**：函数读的全局/状态变量各取典型档位（DX-Ball：5 档 pan scale）。
- **对照执行**：优先在受控环境**直接执行原函数**（x86 emulator / Unicorn / 进程注入），
  与还原函数逐一对比返回值；无法执行原函数时用观察行为（日志/录像帧数据）做弱 oracle，并降级标注。
- **产出**：`docs/ORACLES.md` 列每个还原函数的 oracle 覆盖（case 数、通过率、脚本路径）。
- 通过标准：**100% 一致**才算还原完成；99% 也要列出失败 case 归因。

## 4. 字节级 compiler replay

适用：目标是已知编译器产物，且能找到同版本工具链（VC4.0 / clang 7 / Unity 2022.3 等）。

1. pin 工具链版本 + 编译参数（优化等级、调用约定、结构对齐）。
2. 编译还原函数，应用 relocation 修正后逐字节对比原二进制。
3. 字节不一致 ≠ 逻辑错：先区分**语义等价但指令序不同**（如 LEA vs MUL）与**真实逻辑差异**。
4. 全部匹配 → 该函数标记 `byte-matching`，之后任何改动用 replay 做回归。

## 5. 进度账本与 Owner 笔记模板

`docs/PROGRESS.md`：

```markdown
# 还原进度账本
目标: <文件> sha256:<...> | 工具链: <名称+版本> | 更新: <日期>

## 总览
- 已还原函数: 55 / 估计 400
- 行为对比通过: 45,380 case（0 失败）
- 字节级匹配: 33 函数

## 子系统状态
| 子系统 | 状态 | Owner 笔记 | 卡点 |
|---|---|---|---|
| gameplay | 还原中 | GAMEPLAY_OWNER.md | — |
| audio | 还原中 | AUDIO_OWNER.md | pan_scale 写回时机 |
| render | 未开始 | — | — |
```

`docs/<SUBSYSTEM>_OWNER.md`：该子系统的调查笔记——函数地址表、状态结构、调用图、
每条结论的 EVD 引用、未解之谜清单（"未排查范围"显式标出，呼应硬规则 6）。

## 6. 与公开源码交叉验证

目标若有已知开源实现（如 Windows Calculator → microsoft/calculator），
还原出的分支**必须**与公开源码对照：语义一致 → 高置信；不一致 → 查版本差异或自己的错误。
这是零成本的高质量验证通道，优先于一切推断。

## 7. 来源与局限

- 方法论来源：REA 官网 rea.tools（Calculator / 恐龙游戏 / DX-Ball 三案例），
  DX-Ball 项目 github.com/N0zoM1z0/dx-ball（PROGRESS.md / ORACLES.md / BUILD_MATCHING.md）。
- REA 是 MCP 服务器形态（Ghidra/Hopper/IDA 桥接），本技能是知识+脚本形态——吸收其方法论，
  不照搬其形态。**2026-10-13 起 REA 已作为 MCP 服务器接入本机**（`mcp__rea__*`，锁版
  `rea-agents@6.4.0`）：通用原生/JS/.NET/抓包/ADB 目标优先调 REA 工具，游戏垂直工具链
  与硬规则不变；详见主 SKILL.md「REA MCP 工具桥」一节。
- 局限：行为 oracle 依赖"能执行原函数"；compiler replay 依赖"找得到同版本工具链"。
  两者都不满足时（如 IL2CPP 加固手游），降级为"伪代码 + 动态 hook 对照"（frida），
  并在账本标注验证等级：byte-matching > oracle > 观察行为 > 未验证。
