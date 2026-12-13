# 载具识别参考手册

`vehicle_detect.py` 用到的判据、噪声表、以及实战验证结果。

## 一、结构件标签体系

按 mesh 名 `^([A-Za-z][A-Za-z0-9\-\.\']{1,48})_(.+)$` 切分，`(.+)` 部分即"结构件"。

| 标签 | 匹配前缀（小写） | 是否核心件 |
|---|---|---|
| `chassis` | `chassis` | ✅ 核心 |
| `wing` | `wing` `backwing` `back_wing` `frontwing` | ✅ 核心 |
| `flap` | `flap` | ✅ 核心 |
| `eleron` | `eleron` `aileron` | ✅ 核心 |
| `hatch` | `hatch` | ✅ 核心 |
| `rotor` | `rotor` `blade` | ✅ 核心 |
| `glass` | `glass` | ✅ 核心 |
| `gear` | `gear` | ✅ 核心 |
| `hull` | `hull` `fuselage` | ✅ 核心 |
| `driver` | `driver` | ❌ 辅助 |
| `engine` | `engine` | ❌ 辅助 |

有时会见到拼写变体（`Chassisl_`、`Сhassis` 带西里尔 `С`、`Baldes`、`Chassi_`），
做前缀匹配而非等值匹配可以兼容大部分。西里尔字母那种需单独处理。

## 二、识别判据

```
判据 A（飞机 / 直升机 / 无人机）：
    有 chassis 且 核心件数 ≥ 2
    —— 典型：A10 (41 mesh)、F117ANighthawk (34)、AH-64E (11)

判据 B（通用 Hull 型机体 / 战舰）：
    有 hull 且 该前缀 mesh 数 ≥ 2 且 核心件数 ≥ 2
    —— 典型：F35B (12 mesh, glass+hull)、F18FSuperHornet (10)、B52H (6)
```

**为什么判据 B 要 `mesh ≥ 2`**：只写 `hull` 判据会捞进大量单 mesh 的杂项
（如 `155mm-MK-8_Hull` 是炮塔底座）。

**已知会漏的**：战舰 —— 其 mesh 名为 `Hull` / `Hull_part_01` / `Turret`，
前缀是空或通用词，两个判据都不成立。必须走 GameObject 顶层名反查（见 SKILL.md 阶段 6）。

## 三、噪声正则（完整版）

### 3.1 场景 / 环境

```
Nordic | Mediterrian | Italian_island | Caspian | Sandstone | Viking | Coral
| Island | island | pier | rocky | coast | zone_ | Village | City | Abandoned
| Lighthouse | OceanBuoy | Oil_ | /water | /Path | CLS_ | Foam | BigSplash
| Rising_ | CapturePoint | DetectionPoint | FirePoint | Land | Beach | Cliff
| Mountain | Tree | bush | grass | road | wall | bldg | Background | Skybox
| Cloud | Fog
```

### 3.2 UI 嵌套道具（**最隐蔽的噪声源**）

模型预览卡片会把整个迷你地图塞进 UI 层级，路径形如：

```
F35B_Chassis_Front_L_01_LOD0/Image/Icon        → mesh = Nordic_Island_A_remastered_projectile
F18FSuperHornet_Eleron_L02_LOD0/DescriptionText/Image → mesh = Coral_reef_huge_B_LOD2
Rafale_Hull_LOD1/DescriptionText/Horizontal    → mesh = Path
```

→ **路径里出现这些词就整条丢弃**：

```
Icon | Blackout | /Text | Text$ | ButtonClose | DescriptionText | RewardSource
| TitleLayout | TipText | ValueText | StatisticName | ActiveLayout | /Count
| Progress | Label | Badge | Emblem | Lollipop | Miniature | Bone | Holder
| Antenna | Antena | /Mesh | Body$
```

### 3.3 特效壳 / 辅助网格

按 **mesh 名**过滤（不是路径）：

```
OutlineEffectMesh | _Glass_ | _Flare | _Glow | JetFlame | SmokeTrail
| ReflectionLamps | Collision | _Baked | _physics | _Blur
| Lightning | Reflection | Border | Water
```

> 注意：`_Glass_` 是特效玻璃壳，而 `Glass_LOD0` 是驾驶舱玻璃（真零件）。
> 用 `_Glass_\d?_LOD` 而不是裸 `_Glass`，避免误杀。

### 3.4 武器 / 导弹（会通过判据 B）

弹体也是 `Hull + Wings/Flaps` 结构，**必须单独排除**：

```
AGM | AIM | R-?\d | Kh | X-?\d | GBU | FAB | KAB | UPCMFab | Mark-?\d
| Marte | MANSUP | MarteER | Hyunmoo | HOSBO | Hellspike | IRISTFCAAM
| Ikara | KEPD | KGGB | LARK | MAST | Mace | Paveway | Pike | Pralay
| Rim-?\d | SAAW | SAM\d | SM-?\d | Shtil | Splinter | TS\d
| Type12 | Type17 | Type90 | Waverider | X38 | X41 | Zuni
| D21 | C5NAR | CM-506 | FEANIX | EMP | FT-9 | BA-?\d | AR-\d
| Torpedo | Mine | DepthCharge | Missile | Rocket | Bomb
```

**边界情况**（按游戏分类体系定）：
- `Lancet`（俄罗斯巡飞弹）— 部分游戏归 Drones
- `Switchblade-600`（美国游荡弹药）— 同上
- `Moskalyev`（俄罗斯隐身轰炸机）— 归 Bombers，**不要被 "Missile" 误伤**
- `SwordfishMPA6000` — 反潜机，归 Bombers

## 四、实战统计基准

《现代战舰》0.108.0（Unity 2022.3.69f1 / IL2CPP）

| 项 | 数值 |
|---|---|
| APK 大小 | 2.75 GB |
| `data.unity3d` | 1.78 GB / 178 万对象 |
| 总 mesh | 17705 |
| 总 Texture2D | 6670 |
| 总 GameObject | 430376 |
| 总 MonoScript | 10139 |
| mesh→路径记录 | 67407 |

### 识别结果对比

| 方法 | 型号数 | 网格数 |
|---|---|---|
| 手工 token 表（错误做法） | 38 | 318 |
| **结构件聚类** | **291** | **4734** |

### 分类明细

| Kind | 型号数 | OBJ | PNG |
|---|---|---|---|
| Fighters | 103 | 2287 | 357 |
| Helicopters | 76 | 1217 | 255 |
| Warships | 64 | 269 | 169 |
| Drones | 30 | 545 | 85 |
| Bombers | 18 | 416 | 56 |
| **合计** | **291** | **4734** | **922** |

总体积 1.56 GB / 约 460 万顶点 / 约 401 万三角面。

## 五、贴图命名规范

```
<Model>_A          Albedo 基础色
<Model>_N          Normal 法线
<Model>_MGC        Metallic-Gloss-Color 打包（常见约定 R=Metallic G=Gloss/Rough B=AO）
<Model>_EM         Emissive 自发光
<Model>_WPN_MGC    武器专用 MGC
<Model>_Alpha      透明通道
<Model>_EMRG       电磁/能量（科幻题材）
```

`_MGC` 是打包贴图，**导入引擎时需用通道拆分节点**，不能当普通贴图直连。

导出 PNG 后缀统一为 `.png`（原 assets 里可能是 `.tif` / `.tga` / `.png`），
因为 `Texture2D.read().image` 返回 PIL Image，格式由 save 扩展名决定。

## 六、APK 内资源分布规律（Unity Addressables 项目）

一个常见的认知陷阱：

```
assets/aa/catalog.json  →  25184 条 m_InternalIds
```

看起来是完整资源清单，**其实只列"内容分离"（contentseparated）的增量下载包** ——
即皮肤、活动贴图、后期追加内容。

**主体模型不在 catalog 里**，它们被打包进 `assets/bin/Data/data.unity3d`。

验证方法：catalog 里搜 `Assets/Content/Mesh/Warships/` 只会看到少数几个带 `Skin_` 的，
而主体舰船（Type055 等）的 mesh 明明能在 `data.unity3d` 里找到。

**结论**：型号清单必须从 `data.unity3d` 反推，catalog 只能用来对照命名规范
（`Assets/Content/Mesh/<Kind>/<Country>/<Ship>/...`）—— 这个规范对分类很有参考价值。

## 七、LOD 规律

同名 mesh 带 `_LOD0` / `_LOD1` / `_LOD2` 后缀：

- `_LOD0` 最高精度（做美术参考用这个）
- `_LOD1` / `_LOD2` 依次降级（实时渲染按需用）

有时出现双后缀如 `F18FSuperHornet_Hull_LOD1LOD0` —— 这是皮肤变体网格（`Skin_` 前缀下），
精度标识叠加了，正常现象。

部分型号在 `data.unity3d` 内**只有 1 个 LOD**（非导出遗漏，包里就这样）。
