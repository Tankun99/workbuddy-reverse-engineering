# 金雁 · NeoX 资源逆向工程知识库

> 网易 NeoX 引擎手游（《星际猎人》/《无尽的拉格朗日》同引擎族）的
> **完整逆向工程成果**：解包工具链 + 格式规格 + 破解思路 + 建模经验。
>
> 核心成果：**直接读引擎原始资源，无损导出 glTF 2.0**（不经有损中间格式）。

---

## 30 秒找到你要的

| 我想…… | 去哪 |
|---|---|
| **跑起来看看** | `05_工具链/` → 双击 `neox_studio/启动 NeoX Studio.bat` |
| **了解格式长什么样** | `02_资源格式逆向/` |
| **学怎么破的（方法论）** | `01_拆包与解密/破解思路复盘.md` |
| **看踩过的坑** | `04_工程踩坑集.md` |
| **拿数据表** | `06_参考数据/表格/` |
| **查渲染行为 / 材质通道** | `06_参考数据/引擎着色器源码/`（1554 个着色器，先 grep） |

---

## 目录导航

```
jinyan/
├── 00_READ_ME.md               ← 你在这里
├── 01_拆包与解密/                 NPK 容器 / script.npk 三层解密 / 破解思路复盘
├── 02_资源格式逆向/               .mesh 三种布局 / 骨骼蒙皮 / .gim .mtg .dds
├── 03_建模与导出经验/             坐标系 / ORM 通道 / 模型装配 / 导出规范
├── 04_工程踩坑集.md               ★ 按类别汇总的坑（含通用教训）
├── 05_工具链/                    tool/（54 脚本）+ neox_studio/（Web 界面）
├── 06_参考数据/                  表格 / 配置原始数据 / 清单 / 报告 / 着色器源码
├── 07_第三方参考/                 别人的 NeoX 工具（对照用）
├── 08_UI素材与CocosUI/            ★ UI 走的是 Cocos 体系（不是 NeoX）· 命名规范 · 提取与浏览工具
└── _check_tools.py              一键验证本知识库的工具链是否可用
```

> **UI 与 3D 是两套体系**：`model/` 下的模型走 NeoX 自有格式（`.mesh/.gim/.mtg`），
> 而 `cocosui/` 下的界面走 **Cocos UI**（`.csb` 布局 + `.plist` 图集）。
> 做 UI 相关的事先看 `08_UI素材与CocosUI/`。

---

## 快速上手

### 方式一：Web 工具（推荐，有界面）

```bash
cd E:\t-game\jinyan\05_工具链\neox_studio
python launcher.py            # 或双击「启动 NeoX Studio.bat」
```

浏览器自动打开 `http://127.0.0.1:8777` → 输入模型文件夹 → 扫描 → 点模型预览 → 导出 GLB。

**前提**：模型库在 `E:\t-game\apk\星际猎人\_out\ships`（4.1 G，未随本库复制）。

### 方式二：命令行直接转模型

```python
import sys
sys.path.insert(0, r"E:\t-game\jinyan\05_工具链\tool")
import neox_builder as NB

glb, stats, info = NB.build_model(r"E:\t-game\apk\星际猎人\_out\ships",
                                  "s_pioneership_001",     # 模型名
                                  include_subs=True,
                                  rename="先锋舰")          # 可选：内部改名
open("先锋舰.glb", "wb").write(glb)
print("%.2fMB 网格%d 蒙皮%d 骨骼%d" % (len(glb)/1048576,
      stats["meshes"], stats["skinned_meshes"], stats["bones"]))
```

### 方式三：解包资源

```bash
cd E:\t-game\jinyan\05_工具链\tool
python _npk_unpack.py 舰船            # res 包（XOR + zstd，简单）
```

### 验证环境

```bash
python E:\t-game\jinyan\_check_tools.py
```

---

## 成果概览

| 项 | 结果 |
|---|---|
| `.mesh` 三种布局解析 | **1615 / 1615 成功（100%）** |
| 蒙皮模型 | 权重和精确 1.0、**绑定姿态零漂移**（154093 顶点） |
| script.npk 解密 | 20141 个条目 → 解出 20140（唯一失败为边界残缺块） |
| 重建源码树 | 19961 个模块路径 |
| 数据库表 | 1312 张（`_Tb_cfg_ship` 全量战斗数值 311 KB） |
| 舰船资源 | 129 型 / 10716 文件 / 1168 张贴图 |
| 特效素材库 | 17934 文件 / 1.33 GB（含 1554 个着色器源码） |

---

## 关键结论速查

### 格式

```
.mesh     magic 0xBBC88034，三种布局（看 0x04 版本号）
          v7.5 流表 ｜ v4.x/v3.x 顺序流（带蒙皮）｜ v2.5 兜底
.gim .mtg magic C1 59 41 0D（通用属性容器）
.dds      BC1/BC3/BC7（BC7 必须用 texture2ddecoder，输出是 BGRA）
.trk      NTRK —— 粒子轨迹，不是骨骼动画
```

### 坐标系

```
NeoX: 左手系，X=宽 Y=高 Z=长（+Z 是舰首）
glTF: 右手系，Y 上、−Z 前
变换: (x, y, −z) —— 只翻 Z 轴，索引必须同步反绕
```

**怎么确定 +Z 是舰首**：`.gim` 挂点里 `jet`(引擎) 在 −Z、`sub_weapon`(主炮) 在 +Z。

### 材质（★ 最省时间的一条）

```
NeoX _m 贴图:  R=遮蔽  G=粗糙  B=金属
glTF 标准:     与之一致 → 同图复用，零重排零重编码
```

证据：`starship.hlsl` 第 430-432 行（原文见 `06_参考数据/关键证据/`）。

**千万别用 `roughness = 1 − R`** —— 那是别的引擎的做法。

### 蒙皮

```
骨骼矩阵 = 绑定姿态【世界矩阵】，行向量约定（平移在最后一行）
局部 = world @ inv(parentWorld)
IBM  = inv(world)
换手 = C·M·C，C = diag(1,1,-1,1)
glTF 是列主序：行约定 M 的列序存储 == M.flatten(order='C')
硬约束：蒙皮网格节点不能是骨骼的后代 → 套 _rig 容器
```

### 校验（唯一能证明"不会炸"的检查）

```
绑定姿态下 Σwᵢ·(jointWorldᵢ · IBMᵢ) ≈ I
残差 1e-13~1e-8 → 正确；1e-2~1e0 → 有问题
```

---

## ★ 五条最有价值的方法论

1. **读引擎源码，别靠渲染反推**
   客户端带着 1554 个着色器文件。`grep` 一下 vs 几小时试错。

2. **每解一层都找「独立的自洽约束」**
   `条目数×28+偏移 == 文件大小`、`载荷首u32 == 解压后大小`、
   `Σw·(JW·IBM) ≈ I`。没有约束的"看起来对了"不可信。

3. **验证工具必须正交**
   用自己的 Viewer 验证自己的导出器 = 只能验证自洽。
   必须换独立实现（Blender）。

4. **"没找到" ≠ "不存在"**
   下"不存在"结论前，必须穷尽所有位置 + 能解释为什么都没有。

5. **先分类，再攻坚**
   对一组"看起来一样"的二进制文件先做字段级横向 diff。
   差异点直接指出难点在哪。

详见 `01_拆包与解密/破解思路复盘.md` 与 `04_工程踩坑集.md` 第五节。

---

## 环境要求

| 项 | 说明 |
|---|---|
| Python | 3.13（本机托管版 `C:\Users\tankunsh\.workbuddy\binaries\python\versions\3.13.12\python.exe`） |
| 依赖 | `numpy` `zstandard` `Pillow` `texture2ddecoder` |
| Blender | `D:\blender\blender`（**非**默认路径） |
| 装包 | 慢时用清华源 `-i https://pypi.tuna.tsinghua.edu.cn/simple` |
| tkinter | 托管版**不带**；`C:\Python314\python.exe` 有（原生文件夹对话框会用） |

```bash
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple numpy zstandard Pillow texture2ddecoder
```

---

## ⚠️ 重要说明

### 关于本库的性质

这是**从原项目复制出来的知识库副本**（`E:\t-game\apk\星际猎人\_out\`）。
**原项目保持不动，工具链照常可用**（桌面快捷方式指向原位置）。

两处的工具内容一致。要修改工具，**改原位置**，然后同步过来——否则会分叉。

| | 原项目 | 本库 |
|---|---|---|
| 路径 | `E:\t-game\apk\星际猎人\_out\` | `E:\t-game\jinyan\` |
| 工具 | `tool/` + `neox_studio/` | `05_工具链/tool/` + `05_工具链/neox_studio/` |
| 桌面快捷方式 | 指向这里 ✅ | **不要运行 `install_shortcut.py`**（会覆盖） |
| 数据 | 模型库 / GLB / 贴图（8.7 G） | 只带文档与索引 |

**两个位置的服务端口都是 8777** —— 同时只能跑一个。
`launcher.py` 有端口检测：已在跑就复用，不会冲突。

### 什么没放进来

体积庞大的数据留着原位置（需要时从原路径取）：

| 数据 | 原位置 | 体积 |
|---|---|---|
| 模型库 | `_out\ships\` | 4.1 G |
| 已导出 GLB | `_out\glb\` | 680 M |
| 特效素材库（含贴图） | `_out\asset_library\` | 1.33 G |
| 特效网格 GLTF | `_out\asset_library_gltf\` | 208 M |

放进来的是：**工具（可运行）+ 文档（规格与思路）+ 证据（着色器源码）+ 数据表 + 索引**。
总计约 **20 MB**。

### 自检

```bash
python _check_tools.py            # 结构 / 文档 / 数据 / 工具链 / 体积（43 项）
python _check_links_and_web.py    # 文档链接可达性 + Web 工具端到端
```

### 明确未完成的部分

| 事项 | 状态 |
|---|---|
| 自定义 VM 的 opcode 表 | 只逆出 `0x00 = LOAD_CONST`，约 100 个待补（导致字段映射覆盖 94/780） |
| 抽奖真实百分比 | **确认不在客户端**，需抓服务器配置包 |
| 伤害结算公式 | **确认不在客户端**，需抓包回归拟合 |
| `.mtg` 数值参数 | 只做启发式提取，未按属性名完整映射 |
| `_id` 涂装 / `skinmask` 重着色 | **未接入**（着色器里有逻辑，见 `Change_Color_Mask`） |
| `.gim` 的 38 个子模型引用 | 只装了主要部件（主舰体 + 舰桥 + 引擎） |
| LOD 分级 / 动态自发光 / 受损系统 | 未实现 |
