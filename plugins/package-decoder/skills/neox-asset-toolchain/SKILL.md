---
name: neox-asset-toolchain
description: 处理网易 NeoX 引擎（《星际猎人》《无尽的拉格朗日》《率土之滨》）客户端资源——.npk 解包、script.npk 解密、.mesh/.gim/.mtg/.lod 格式解析、模型无损导出 glTF/GLB、骨骼蒙皮、DDS 贴图、以及 Cocos UI 素材（cocosui/.csb/.plist）的提取与预览。当任务涉及拆包游戏客户端、导出游戏模型或 UI 素材、修 NeoX Studio / UI Studio 这两个本地工具、或提到 npk/mesh/gim/mtg/蒙皮/挂点/蓝图素材时使用。详细规格与工具都在 E:\t-game\jinyan 知识库里，本技能是它的可执行入口。
agent_created: true
---

# NeoX 资源工具链

**这个技能是索引，不是手册。** 详细规格全部在 `E:\t-game\jinyan` —— 需要细节时读对应文档，
不要凭记忆答。

## 何时用

- 拆包/解密游戏客户端（`*.npk`，含 `script.npk`）
- 解析/导出 NeoX 自有格式：`.mesh` `.gim` `.mtg` `.lod` `.hlb` `.dds`
- 导出舰船/建筑模型为 glTF/GLB，或处理骨骼蒙皮
- 提取/预览 UI 素材（`cocosui/`，Cocos UI 体系）
- 修 `neox_studio`（模型工具）或 `ui_studio`（UI 素材工具）
- 提到：挂点、蓝图（舰船ID ↔ 中文名）、ORM 通道、LOD

## ★ 先读这里：知识库导航

```
E:\t-game\jinyan\
├── 00_READ_ME.md              总入口（30秒导航 + 关键结论速查 + 五条方法论）
├── 01_拆包与解密/             NPK 容器规格 / script.npk 三层解密 / ★破解思路复盘
├── 02_资源格式逆向/           .mesh 三种布局 / 骨骼与蒙皮 / 其他格式与命名
├── 03_建模与导出经验/         坐标系 / 材质与ORM / 模型装配 / 导出与文件规范
├── 04_工程踩坑集.md           ★ 五类 40 个坑（A二进制 B图形 C前端 D环境 E方法论）
├── 05_工具链/{tool,neox_studio}/   完整可运行工具（可以直接跑）
├── 06_参考数据/               表格 / 配置 / 清单 / ★引擎着色器源码(1554个) / 关键证据
└── 07_第三方参考/             别人的 NeoX 工具（对照用）
```

- **自检**：`python _check_tools.py`（43 项）+ `python _check_links_and_web.py`
- **⚠️ 目录结构不能改**：`neox_studio/server.py` 靠相对路径 `../tool` 找核心库
- **⚠️ 别在 jinyan 里跑 `install_shortcut.py`** —— 会在桌面建同名启动器，覆盖指向原项目的那个

**原项目**在 `E:\t-game\apk\星际猎人\_out\`（模型库 4.1G、已导出 GLB 680M 这些大数据留在这边）。
改工具**改原位置**，再同步到 jinyan，否则两边分叉。

## 格式速查（够用的程度，细节读 jinyan）

| 格式 | magic / 识别 | 要点 | 详细文档 |
|---|---|---|---|
| `.npk` | `NXPK` | 索引与名字表**全明文**；数据块 = `XOR(前128字节, (0x97+i)&0xFF)` ‖ 明文 zstd | `01_拆包与解密/NPK容器格式.md` |
| `script.npk` | `NXZ\0`+`G86\0` | **三层**：NPK 不加密 → NXZ 块 → RSA-4096 解种子 + 自研流密码 + zstd | `01_拆包与解密/` |
| `.mesh` | `0xBBC88034` | **三种布局**：v7.5 流表 / v4.x+v3.x 顺序流(带蒙皮) / v2.5 兜底 | `02_资源格式逆向/mesh网格格式.md` |
| `.gim` `.mtg` | `C1 59 41 0D` | **共享 magic = 同一套 TLV 通用容器**（类似 Unity SerializedFile） | `02_资源格式逆向/其他格式与命名.md` |
| `.lod` | `<NeoX>` | **纯文本 XML**；每级是独立 `_lodN.gim`；`Start`/`End` 是**屏幕占比**不是距离 | 同上 |
| `.hlb` | `#HLB` | 骨骼 | 同上 |
| `.dds` | DDS 头 | BC1/BC3/BC7；**BC7 要 texture2ddecoder，输出 BGRA** | `06_参考数据/关键证据/` |
| `.trk` `.mont` `.scnex` | `NTRK` / JSON | **粒子轨迹**（不是动画！）/ 时间轴 / 场景 | 同上 |

**UI 走另一套体系（容易漏）**：`cocosui/` 是 **Cocos UI**（`.csb` 布局 + `.plist` 图集 +
`.ttf`），跟上面 NeoX 自有格式**完全无关**。见下文「UI 素材」。

### 四条最容易搞错的结论

1. **ORM 通道与 glTF 完全一致** —— 读引擎自家 `shader/starship/starship.hlsl` 确认：
   `R=遮蔽 G=粗糙 B=金属`。同一张 `_m` 图直接挂 `metallicRoughnessTexture` + `occlusionTexture`，
   **零重排零重编码**。⚠️ 别用「粗糙度=1−R」那种猜法。
2. **坐标系只翻 Z 轴** —— NeoX 是 `X=宽 Y=高 Z=长(Z向前,左手系)`；转 glTF 用 `(x, y, −z)`，
   顺带转右手系，**索引必须同步反绕**（`idx[:, ::-1]`）。用 `(−x, z, y)` 会让舰船"站起来"。
3. **客户端没有骨骼动画** —— `.trk` 是粒子轨迹。舰船是刚体，炮塔靠代码转节点。
4. **蒙皮是有的，别误判** —— `.mesh` 头的 `bone_exist` 是"本文件带不带骨骼"的开关，
   不是"格式支不支持蒙皮"。v4.x/v3.x 顺序流都有真实关节+权重。
   （早期写"舰船无蒙皮"是误判 —— 当时遇到 v4.x 直接组装失败，压根没走到解析那步。）

## 工具链

### 核心解析库（`_out/tool/` 或 jinyan 对应位置）

| 脚本 | 作用 |
|---|---|
| `_npk_unpack.py` | `res_*.npk` 解包（XOR-128 + zstd），`iter_all()` 按谓词取文件 |
| `_script_npk_decode.py` | **script.npk 解码**（RSA-4096 + 流密码 + zstd），含 `decode_block()` |
| `neox_asset.py` | **三格式解析库**：`NeoXMesh`（三布局+蒙皮）/ `NeoXMtg` / `NeoXGim` |
| `gltf_export.py` | glTF 2.0 写出器 `GlbWriter` + 坐标变换/切线 + 蒙皮 |
| `neox_builder.py` | 模型组装器（扫文件夹 → 装配 → 导出 glb，含蒙皮 + 内部重命名） |
| `_ui_extract.py` | **UI 素材提取**（按功能分类 + 索引 + DDS 旁路转 PNG） |
| `_ui_overview.py` | UI 总览拼图生成 |
| `_dds2png.py` | DDS → PNG（BC1/BC3/BC7） |

### 两个 Web 工具

| 工具 | 端口 | 入口 | 干什么 |
|---|---|---|---|
| `_out/neox_studio/` | 8777 | 桌面 `NeoX Studio.bat` / `启动 NeoX Studio.bat` | 浏览模型库 → 3D 预览 → 导出 GLB（可自定义文件名/路径/内部重命名） |
| `_out/ui_studio/` | 8790 | 桌面 `UI 素材库.bat` / `start.bat` | 浏览 28,033 个 UI 素材 → 搜索/筛选 → 导出 |

### 验证工具（改完必须跑）

| 脚本 | 作用 |
|---|---|
| `selftest.py` | 端到端自检：起服务→测接口→glTF 规范 / 节点树无孤儿 / 蒙皮零漂移 / 导出 / 布局 |
| `diagnose.py` | 批量体检全库（`python diagnose.py [数量]`），输出成功率 + 失败归类 |
| `_check_deps.py` | 递归查 ES module import 链（漏一个 → 整页 JS 静默失效） |
| `_vr.py` | Blender 多角度渲染验证（iso/side/top） |
| `ui_studio/_verify.py` + `_shot_ui.py` | UI 素材库验证 + 7 场景界面截图 |

**当前状态**：1615/1615 模型组装成功（100%）；蒙皮权重和精确 1.0、绑定姿态零漂移。

## UI 素材（Cocos UI 体系）

`E:\t-game\UI` —— 从 6 个 `res_*.npk` 提取的 **28,033 个 UI 资源 / 3.4 GB**，15 个功能分类。
提取器 `_ui_extract.py`（**189 MB/s，全量 236 秒，0 失败**）。

- `cocosui/` 25,571 个（仅 res_1/2/3/4 有）：`.png` 21,487 / `.csb` 2,950 / `.dds` 603 / `.plist` 84
- UI 还散落在 `effect/texture/ui`、`effect/mode/ui`、`3dui/`、`shader/3d_ui`、`builtin/nxgui`

**★ 文件数要对账**：索引 28,033 条 ≠ 磁盘 28,898 个 —— 差的 **865** 是 DDS 旁路解码出的
同名 `.png`（索引里 DDS 只记一条，实际落 `.dds` + `.png` 两个文件）。**不是 bug**。

**命名规律（可直接沿用到新游戏）**

```
按钮四态： btn_<功能>_nml / _sel / _prs / _dis
前缀：     btn_ 按钮 / icon_ 图标 / img_ 图片 / bg_ 背景 / vx_ 动效
后缀：     _lq _mq _hq 画质变体 / _p 变体 / _s 小尺寸 / _ad 广告件 / _lantu 蓝图件
常用尺寸： 按钮 90×90 64×64 80×80；图标 40×40 50×50 64×64 110×110
```

**★ 拼图总览的标签要两行**：`btn_auction_2_nml/_sel/_prs/_dis` 这类变体，
单行截断到 17 字符完全分不出来 —— 用两行 × 21 字符。

详细版见 `E:\t-game\jinyan\08_UI素材与CocosUI\`。

## 工程铁律（都是踩过的，细节在 `04_工程踩坑集.md`）

### 二进制解析

- **块头长度算错 4 字节 → 后面全盘失败**（NXZ 块头是 16 字节不是 20）
- **关节索引宽度随版本**：v4.x 是 u16、v3.x 是 u8。按 u8 读 v4.x → 权重全 NaN
- **分段表偏移靠约束定位**：`bone_exist` 为 0/1 时前面差 1 字节。用「各段 vc/fc 之和 == 随后的
  vcount/fcount」依次试，别硬编码
- **"我没找到" ≠ "它不存在"** —— 曾经因为这条误判了「舰船无蒙皮」

### 图形 / 数学

- **GLB 的 JSON chunk 必须用空格 `0x20` 填充到 4 字节边界**（BIN chunk 才用 `\x00`）。
  用 `\x00` 填 JSON → `json.loads` 报 `Extra data`
- **校验脚本自己也可能错**：glTF 的 matrix / accessor(MAT4) 都是**列主序**，
  必须 `reshape(4,4,order='F')`。按行主序读会得出「偏差 2.0」的假失败
- **别用自己的 Viewer 验证自己的导出器** —— 系统性错误会让两者一起错，看起来"自洽"。
  用 Blender 独立渲染（`_vr.py`）。「拓扑连通分量数」是发现几何碎裂的好指标
- **唯一可靠的蒙皮校验**：绑姿下对全部顶点验证 `Σ wᵢ·(jointWorldᵢ·IBMᵢ) ≈ I`，
  残差应在 1e-13~1e-8。到 1e0 说明矩阵约定或换手错了
- **children 用 `extend` 不用赋值** —— 覆盖会挤掉网格节点 → 成孤儿节点（不在 `scene.nodes`）
  → 渲染器不画它 → 表现是「只显示零星小块」

### 前端 / 工具

- **Edit 插入代码时首尾换行必须严格对应** —— `old_string` 末尾带 `\n` 而 `new_string` 不带，
  会吃掉换行符，把下一个函数定义并进注释行（曾让 `scan_folder` 整个失效）。
  改完必须跑**覆盖全接口**的自检，别只测常用的那几个
- **起服务前必须确认端口空闲** —— 残留进程占着端口时新进程绑定失败静默退出，
  测试会连到**旧代码**，产生"改了没生效"的假象。
  `netstat -ano | grep <port>` 查 PID → `taskkill /F /PID <pid>`
- **侧栏布局：操作区与信息区必须分离** —— 信息区 `flex:1 1 auto; min-height:0; overflow-y:auto`，
  操作区 `flex:0 0 auto`。**漏掉 `min-height:0` 滚动不生效**（flex 子项默认 `min-height:auto`）
- **布局问题要用浏览器量真实坐标** —— 看代码发现不了"元素被挤出视口"。
  页面 `?diag=1` 时把 `getBoundingClientRect()` 写进 `document.title`，headless `--dump-dom` 读出来
- **文件名净化**（用户输入不能直接拼路径）：非法字符 → `_`；**必须去掉结尾的点和空格**
  （Windows 静默截断）；规避 `CON`/`NUL`/`COM1` 等保留名；剥掉误填的 `.glb` 后缀
- **改名不要动 glTF 内部引用**：`skin.joints` 存的是**索引**不是名字，
  批量改节点/网格/材质名是安全的（已验证改名后蒙皮仍零漂移）

### 环境

- **★ `msedge.exe` 的 headless 已被静默拦截**（2026-09-12 实测）—— 退出码 0、stdout/stderr 全空、
  不产出文件。`--headless=new`/`--headless=old`/不加 headless 都一样，**极易误判成"页面没渲染"**。
  改用 Playwright 自带的 `chrome-headless-shell`：
  ```python
  exe = next(iter(glob.glob(os.path.expanduser(
      r"~\AppData\Local\ms-playwright\chromium_headless_shell-*\*\chrome-headless-shell.exe"))), None)
  subprocess.run([exe, "--no-sandbox", "--user-data-dir=" + tmp,
                  "--virtual-time-budget=40000", "--window-size=1680,940",
                  "--screenshot=" + png, url], capture_output=True, timeout=200)
  ```
  - **不要加** `--headless=new` / `--disable-gpu`（shell 版不接受）
  - 同目录 `chromium-1234/chrome-win64/chrome.exe` **同样被拦**
  - **用 glob 兜底搜版本号**，别硬编码 `-1234`
  - 判定成功要**看文件大小 + 数 DOM 元素个数**，只判"有没有生成文件"不够
- **agent 起的子进程会被回收**（`run_in_background`/`nohup`/`Start-Process`/WMI/COM 都撑不住）
  → 把「起服务→测试→关闭」写成自包含脚本一次跑完。**但不影响交付**：用户双击 `.bat` 时
  进程由 explorer 创建，正常
- **`.bat` 编码**：内容尽量纯 ASCII（路径用 `%~dp0` 相对定位）；必须含中文路径时用 **GBK(936)**
- **pip 走官方源常超 12 分钟** → 用清华镜像 `-i https://pypi.tuna.tsinghua.edu.cn/simple`
- Python 3.13（managed）不带 tkinter；`C:\Python314\python.exe` 有。
  Blender 在 `D:\blender\blender`（非默认路径）

## scripts/

| 脚本 | 作用 |
|---|---|
| `neox_npk.py` | NPK 解包（精简版，独立可用） |
| `neox_dds2png.py` | DDS → PNG（BC1/BC3/BC7，BC7 走 texture2ddecoder） |

完整工具链在 `E:\t-game\jinyan\05_工具链\tool\`（互相 import，直接可跑）。
