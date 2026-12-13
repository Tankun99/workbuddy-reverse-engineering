# UI 素材与 Cocos UI 体系

**一句话结论**：同一个客户端里，**3D 走 NeoX 自有格式，UI 走 Cocos UI** —— 两套完全无关的体系。
做 UI 素材相关工作前必须先分清，否则会拿 NeoX 的思路去解 Cocos 的文件。

| | 3D 资源 | UI 资源 |
|---|---|---|
| 体系 | NeoX 自有格式 | **Cocos UI** |
| 位置 | `model/` | **`cocosui/`** |
| 布局 | `.gim` 挂点 + `.mesh` | **`.csb`**（Cocos Studio 二进制布局）/ `.csd` / `.xmeta` / `.csi` |
| 图集 | — | **`.plist`** + 同名 png |
| 材质 | `.mtg` + 着色器 | UI 着色器 `cocosui/shader` |
| 字体 | — | `.ttf` / `.ttc` |

> Cocos 的 `.csb` 用 **Cocos Studio / Cocos Creator** 能直接打开，
> 记录每个界面的控件层级、坐标、锚点、引用的图片名 —— **是复刻整套 UI 最直接的资料**。

---

## 一、资源分布

`cocosui/` 共 **25,571 个**，只分布在 `res_1`(17,658) / `res_2`(3,041) / `res_3`(4,712) / `res_4`(160)：

| 子目录 | 数量 | 内容 |
|---|---:|---|
| `_resource/texture/` | 9,445 | 界面背景、活动插图、引导图、邮件/排行榜底板 |
| `_resource/icon/` | 5,295 | 系统/资源/涂装/徽章/表情/NPC 图标 |
| `_resource/animation/` | 2,437 | UI 动效逐帧序列（`vx_*`） |
| `_resource/button/` | 2,350 | 按钮（四态齐全） |
| `_resource/common/` | 1,649 | 面板底板、边框、滑条、弹窗背景 |
| `_resource/ship_blueprint/` | 577 | 舰船蓝图卡面 |
| `_resource/asset/` | 273 | 资产图标 |
| `blueprint_weaponinfo/` | 372 | 武器信息面板 + elements/adv |
| `_resource/weapon_icon/` | 158 | 武器图标 |
| `_resource/buleprint_company_icon/` | 80 | 厂商标志 |
| `_resource/building_icon/` | 49 | 建筑图标 |
| `_resource/font/` | 5 | simhei / msyh / agencyb / agencyr / hkw7 |
| `_resource/plist/` | 2 | 图集描述 |
| `Default/` | 16 | Cocos 默认控件底图 |
| 根目录 | ~2,950 | **`.csb` 界面布局**（界面名 = 文件名） |

**UI 不只在 `cocosui/`**，还有：

| 位置 | 数量 | 内容 |
|---|---:|---|
| `effect/mode/ui/` | 1,968 | UI 特效编排 |
| `effect/texture/ui/` | 261 | UI 特效贴图 |
| `3dui/` | 180 | 3D UI 元素配置（JSON） |
| `shader/3d_ui/` | 28 | 3D UI 着色器 |
| `builtin/nxgui/` | 25 | 引擎内置 GUI 资源 |
| `cocosui/shader/` | 49 | Cocos 2D UI 着色器 |

扩展名总表（全 UI 范围）：`.png` 21,487 / `.csb` 2,950 / `.dds` 603 / `.jpg` 376 /
`.plist` 84 / `.smp` 29 / `.spm` 9 / `.spx` 9 / `.xmeta` 7 / `.xstategroup` 6 /
`.ttf` 4 / `.csi` 3 / `.csd` 2 / `.ttc` 1 / `.hlsl` 1

---

## 二、命名规律（★ 可直接沿用到新游戏）

### 按钮四态 —— 最值得沿用的约定

```
btn_<功能>_nml.png   普通   normal
btn_<功能>_sel.png   选中   selected
btn_<功能>_prs.png   按下   pressed
btn_<功能>_dis.png   禁用   disabled
```

实例：`btn_auction_2_nml / _sel / _prs / _dis`

这套命名直接对应任意引擎的 Normal / Selected / Pressed / Disabled 四态，照抄能省掉自己定规则。

### 前缀

| 前缀 | 含义 |
|---|---|
| `btn_` | 按钮 |
| `icon_` | 图标 |
| `img_` | 图片（多为插图/底图，不是控件图） |
| `bg_` | 背景 |
| `vx_` | 动效（visual effect），配 `_resource/animation/` 的序列帧 |

### 后缀

| 后缀 | 含义 |
|---|---|
| `_nml` `_sel` `_prs` `_dis` | 控件四态 |
| `_lq` `_mq` `_hq` | 低 / 中 / 高画质变体 |
| `_p` | 变体（多为竖版或另一套配色） |
| `_s` | 小尺寸变体 |
| `_ad` | 广告件（展示用变体） |
| `_lantu` | 蓝图件（展示用变体） |

### 尺寸规范（实测高频值）

| 类型 | 常见尺寸 |
|---|---|
| 按钮 | 90×90（310 个）、64×64（173）、80×80（143）、68×68、70×70、56×56 |
| 图标 | 40×40（574）、50×50（298）、64×64（213）、110×110（201）、88×88、60×60 |
| 通用控件底板 | 935×316、456×224、420×230、296×155、140×84 |

**用的建议**：按钮/面板底板做 **九宫格（9-slice）** 再拉伸，别直接缩放。

---

## 三、风格

深色底 + **橙色主色**（`#FF9A00` 系）+ 六边形几何风，整体是"科幻军事 HUD"调性。
与星战/太空 SLG 题材契合，可直接作为美术方向的参考基准。

---

## 四、本目录文档

| 文件 | 内容 |
|---|---|
| `README.md` | 你在这里 —— 体系说明 + 分布 + 命名规范 |
| `提取与浏览工具.md` | 提取器 / 总览图 / Web 浏览器 / 验证，以及踩过的坑 |

**素材实体在** `E:\t-game\UI`（28,033 个 / 3.4 GB，15 个功能分类）。
**工具在** `E:\t-game\apk\星际猎人\_out\ui_studio\`（端口 8790）与 `_out\tool\_ui_extract.py`。
