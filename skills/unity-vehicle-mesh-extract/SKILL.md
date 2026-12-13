---
name: unity-vehicle-mesh-extract
description: "从 Unity IL2CPP 手游/端游 APK 中批量提取载具（战机、战舰、坦克、直升机、无人机）与**场景/地图/环境** 3D 资产及其贴图，并还原游戏工程结构与源码清单。当需要从 Unity 游戏包里挖模型资产、解码 data.unity3d / AssetBundle、解压 Unity 压缩网格（m_CompressedMesh）、按结构件聚类识别载具型号、提取地图与场景环境（岛屿/建筑/道具/地形）、关联 Albedo/Normal/MGC 贴图、还原 global-metadata.dat 里的源文件路径与命名空间、判定 IL2CPP metadata 加密方式、或遇到导出的 OBJ 是空文件 / 0 顶点 / 贴图张冠李戴这类问题时使用。覆盖 UnityPy 的 MeshExporter 正确用法、**跨文件引用与 PPtr.read()（(文件, path_id) 二元组索引）**、载具识别判据、**GLB vs OBJ+PNG 的体积权衡**、**筛选正则的子串误命中陷阱（Rock⊂Rocket）**、贴图命名归一化陷阱、metadata 分段加密判定与明文抢救。"
agent_created: true
---

# Unity 载具网格提取与工程结构还原

## 用途

从 Unity IL2CPP 游戏包（`data.unity3d` / AssetBundle / APK）中做两件事：

**A. 导出全部载具 3D 模型** → OBJ + PNG（可直接导入 Blender/Maya/Unity）
**B. 还原游戏工程结构** → 源文件路径树 + 类清单 + 命名空间 + 字符串字面量

**关键价值 1（模型）**：避免"手工列型号名"的低效做法 —— 这种方法通常只能找到实际载具数的 15%，
本技能用**结构件聚类**自动发现全部型号。

**关键价值 2（结构）**：`global-metadata.dat` 常被加固，容易被误判为"整体加密"而放弃。
本技能用**分段熵图**识别出「只有头部加密、数据区明文」的情况，
静态就能拿到**完整工程目录树**（实战：6063 个 .cs 路径 / 1150 目录 / 2539 命名空间）。

**实战基准**：《现代战舰》0.108.0 APK → 手工表 38 型 vs 结构件聚类 **291 型**（漏 87%）；
metadata 判定为「头部 5.90 MB 加密 + 尾部 17.17 MB 明文」，抢救出 6063 条源文件路径。

## 何时使用

- 用户丢来 Unity 游戏的 APK / `data.unity3d` / `*.bundle`，要提取载具模型
- 已用某脚本导出模型，但发现"只找到几十个，感觉应该更多"
- 导出的 OBJ 是空文件、0 顶点、只有 `mtllib` 没有 `v`
- 需要把游戏模型资产用于自家项目复用
- 要还原游戏的源码结构 / 工程目录 / 类清单
- **`global-metadata.dat` 魔数不符被判定"加密"，想知道到底能不能静态解**
- 需要从 APK 提取服务器端点、UI 键、错误码等字符串

## 两条路线怎么选

| 想要什么 | 看哪节 | 前置文档 |
|---|---|---|
| 载具 3D 模型 | 「核心方法论」（下文） | `references/vehicle-patterns.md` |
| **地图 / 场景 / 环境资产** | ★ 见专题 | **`references/scene-map-assets.md`** |
| **工程结构 / 源码清单** | 「metadata 分析」章节 | **`references/il2cpp-metadata-crypto.md`** |
| **数值配置表 / 运行时预制体 / UI 资源** | —— | **`references/addressables-and-data-tables.md`** |
| 环境报错 / 命令失败 | —— | `references/windows-env.md` |

### ★ 地图/场景资产与载具的**关键差异**（做之前必读）

| | 载具 | 地图/场景 |
|---|---|---|
| 引用方式 | 常在同一 bundle 内 | **跨文件**（资源在 `sharedassets*.assets`，场景在 `level*.assets`） |
| 索引键 | 裸 `path_id` 常够用 | **必须 `(文件, path_id)` 二元组**，且引用要用 **`PPtr.read()`** 解析 |
| 组织 | 按型号，一个型号一套件 | **共享素材库 + 主题专属**，按场景摆放组合 |
| 输出格式 | OBJ (+GLB) | **优先 GLB**（OBJ+分离 PNG 会爆体积，实测 520 个就 2.3 GB） |
| 识别 | 结构件聚类 / 顶层 GO 名 | **数值表 `Maps.MapData` 拿权威地图清单** + 网格名主题词 |

> **最容易踩的两个坑**（详见专题）：
> 1. `PPtr` 的文件属性叫 **`assetsfile`**（无下划线），`Object` 叫 **`assets_file`**（有）——
>    写错不报错，静默返回 None，表现为"0 命中"
> 2. 筛选正则用子串匹配时 **`Rock` 会命中 `Rocket`**、`Wall` 命中 `Walleye` ——
>    必须加 `\b` 词边界，并叠一层「载具/武器排除」闸（但要保留地图道具如 `Missile_Container`）

### ★ 提取完成后：磁盘清理（大工程必做）

海量资产提取极易把盘写满（实战：单项目 23.4 GB / 8.5 万文件）。
清理前**必须做副本鉴定**，不能凭印象删 —— 详见 `references/windows-env.md` §8.1~8.3。

三条铁律：

1. **先分类**：不可再生的原始输入（APK/`data.unity3d`）≠ 可秒级重建的中间产物（贴图缓存/索引 pkl）≠ 已交付成品
2. **删前核对**：按相对路径建键 + 比大小 + **抽样 40 个 MD5**；命中率低的目录是**独有内容，不要删，先问用户**
   （实战：一个 532 MB 的武器目录因与新目录型号名交集仅 0.7%，差点被误当冗余删掉）
3. **两段式执行**：先 `os.rename` 入回收站（O(1)、可撤销），确认无误再用
   `[System.IO.Directory]::Delete(p, $true)` 物理删除


## metadata 分析速览（详见 references）

**最常见的误判**：只看头部魔数 → 不符 → 结论"整体加密" → 放弃。

**正确做法**：做**分段熵图**。

```python
# 16KB 粒度扫全文件，找低熵区（明文）
for off in range(0, len(md), 16*1024):
    e = entropy(md[off:off+16*1024])
    # e < 7.5 的区段 = 明文
```

只要明文区能搜到 **`Assets\...*.cs` 路径**，就说明工程结构可以完整还原。

```python
cs = re.findall(rb'Assets[\\/][\x20-\x7e]{3,220}?\.cs', md)   # 实测 6063 条
```

**决定性证据**（区分"真明文"与"加密流巧合"）：
- `md.count(b'Assets\\')` > 0 且数量巨大
- 有 `length-prefixed UTF8` 结构（4 字节长度 + 字符串）
- 能搜到真实命名空间（`Assembly-CSharp` / `UnityEngine` / 项目名）

**注意**：某个具体串搜不到（如 `UnityEngine.MonoBehaviour`）
**不能**作为否定证据 —— 类型名在加密区、路径在明文区是正常的分表布局。

## MonoScript 是另一条稳定路径

`data.unity3d` 里的 **MonoScript 资产自带 `m_ClassName` / `m_Namespace` / `m_AssemblyName`**，
**不依赖 metadata**，无论加密与否都能读：

```python
import UnityPy
env = UnityPy.load('data.unity3d')
for obj in env.objects:
    if obj.type.name == 'MonoScript':
        d = obj.read()
        print(d.m_AssemblyName, d.m_Namespace, d.m_ClassName)
```

**警告**：不要试图 `MonoBehaviour.read_typetree()` —— 字段布局需要 metadata，
metadata 头部加密时会大面积失败（实测 435889 个中 434640 个报错）。
**MonoBehaviour 只能拿到 `m_Script` 指向的脚本引用，拿不到字段值。**

---

## 核心方法论

### 1. 载具识别：结构件聚类（**最重要**）

**不要用手工维护的型号名 token 表。** 实测手工表只找到 38 型，实际有 291 型 —— 漏了 87%。

正确做法：载具网格有明显**结构词**，按 `<前缀>_<结构件>` 聚合，**前缀就是型号名**。

```
结构词 = Hull | Chassis | Wings | Flaps | Eleron | Hatch | Rotor | Blades
        | Glass | Gear | Driver | Tail | Visor | Cockpit | Fuselage
        | Undercarriage | Pylon | Engine | Spar | Rudder
```

识别判据：
```
判据A（飞机/直升机）：有 Chassis 族 且 结构件种类 ≥ 2
判据B（通用 Hull 型）：有 Hull 且 该前缀下 mesh 数 ≥ 2 且 结构件种类 ≥ 2
```

其中 `{chassis, wing, flap, eleron, hatch, rotor, glass, gear}` 是判别载具的核心结构件集合 ——
`driver` / `engine` / `hatch` / `glass` 单独出现不算数，必须配合核心件。

聚合时按 `^([A-Za-z][A-Za-z0-9\-\.\']{1,48})_(.+)$` 切分；
**无下划线的 mesh 名**（如 `B2Spirit`）单列 `__self__` 处理。

### 2. 战舰是特例 —— 只能按顶层 GO 名识别

战舰的 mesh 名往往是**通用名**（`Hull`、`Hull_details`、`Hatch_01`、`Radar_01`、
`Rotor_01`、`Lift_01`），前缀聚类法在这里**完全失效**。

**⛔ 不要用手工舰名 token 表。** 实测手工表只能找到 64 艘，还混进 3 个误判
（`Ares` 实为挂架武器、`Black-Shark` 实为鱼雷、`Archer` 实为 155mm 自行火炮）。
正解是**自动识别**：

```
判据 A（覆盖 247 艘）：
  根名不含 噪声 / 弹体 / 挂架 / 副本 / 场景 后缀
  且根的网格集合含名为 Hull / Hull_details / Hull_details_simplified 的通用船体网格
  且 3 <= 网格数 <= 60          <- 上限防场景复合体（UIBattle 有 388 个网格）
  且网格名命中场景词 < 3         <- Nordic_ / Island_ / CLS_ / City_ / Beach_ ...
  且至少 2 个网格名命中海军结构词 <- 必须含 hull 词根，否则四件套小船被误滤
判据 B：人工补充判据 A 漏掉的真舰（船体网格带前缀：Archer_hull_01 / Ohio_LOD0 / Bermuda_LOD0）
```

实测《现代战舰》0.108.0 可玩战舰 **257 艘**（判据 A 247 + 人工 10），243 艘能定国家。

### 2b. ★ 组装：把散件按 Transform 还原成整机

初版 OBJ 只是 `Mesh` 本身，**未应用 Transform**，所有零件堆在原点。
组装需要 Transform 链 + 世界矩阵 + 4 类过滤，踩坑很多，
**完整方法论见 `references/assembly-transform.md`**，脚本见 `scripts/`：

| 脚本 | 作用 |
|------|------|
| `scripts/extract_transforms.py` | 抓 GO 名 / Transform 链 / 网格宿主 / 骨骼 |
| `scripts/assemble_core.py` | 四元数→矩阵、记忆化世界矩阵求解、`M = S·W·S` 手性、法线逆转置 |
| `scripts/assemble_vehicles.py` | 识别 → 算世界矩阵 → 导出 GLB（PBR + alphaMode）+ 合并 OBJ |
| `scripts/extract_materials.py` | 渲染器→材质→贴图引用链 + 材质混合状态（`_Mode`/`_SrcBlend`/`_ZWrite`/RenderQueue） |
| `scripts/render_preview.py` | 无头软件光栅化三视图（验证 UV / V 轴 / 手性 / 透明） |

六个必踩的坑（速记）：

1. **LOD 子树必须剔除** —— 根下挂着 `_LOD0/_LOD1/_LOD2` 三套完整子树，
   不滤会导致顶点数 3 倍 + 重叠几何。判据：路径任一段 `LOD<n>`（n>0）即剔除。
2. **`Skin_` 前缀的蒙皮网格必须剔除** —— 它是皮肤变体覆盖层，与 `MeshFilter`
   主体几何重叠（z-fighting）。但**非 `Skin_` 前缀的蒙皮网格要保留**
   （螺旋桨 / 发动机 / 护罩 / 炮管都是 `SkinnedMeshRenderer`）。
3. **场景复合体会冒充载具** —— `UIBattle` 曾写出 2.81 GB 单个 OBJ。
   加「网格数 > 60」+「场景词 ≥ 3」双防线。
4. **`WEAPON_RX` 别用 `$` 锚定** —— `^AGM$` 匹配不上 `AGM-086`，
   31 个导弹会漏进载具队列。但也**不要**加「载体名前缀」规则兜底：
   `Hovercraft_DX125_WZ11W_Helicopter` 里的 WZ11W 是真直升机，会被误删。
5. **★ 手性：世界矩阵必须 `M = S·W·S`（S = diag(-1,1,1)）** —— 导出器写顶点时
   做了 x 取反（左手系 → 右手系），直接用 `W` 会让 **61.4% 的部件错位**
   （9610 个实例中 5900 个）。差异只来自**旋转**：绕 X 转不变，绕 Y/Z 转**角度反号**，
   沿 X 平移**符号反转**。⛔ 对称自检 `sum(cx)≈0` 抓不到（整体镜像后仍对称）。
   **唯一硬判据 = 部件名 L/R 语义**，推导链：
   ```
   Unity 左手系：船头 +z、up +y  →  右舷(Starboard) = +x
   导出做 x 取反 p_obj = S·p_unity  →  输出文件里 右舷 = -x
   ⇒ 名字带 _R_ 的部件必须 x < 0，_L_ 必须 x > 0
   ```
   ⚠️ 不要写成"观察者面向机头时 +x 在左侧" —— 这句话**方向是反的**
   （面向机头时载具左舷落在观察者右侧）。结论 `_R_ → x<0` 对，但理由必须用上面这条。
   全库实测一致率 **98.31%**（2538 个有判别力的实例中 2495 个），
   取反后掉到 1.69% —— 这就是判别力。
6. **★ UV / 法线是自己弄丢的，不是数据里没有** —— `export_mesh_obj()` 的输出是完整的
   （`vt`/`vn` 数与顶点数相等），坏在自写 `parse_obj` 只取了 `v` 和 `f`。
   法线必须用**逆转置** `inv(M3).T` 再归一化；`det(M3)<0` 要翻面绕序。

另有两个数据侧重复必须处理：`go_meshes` 内部重复登记（1042 个 GO），
以及同名同世界变换的平行层级（`D2500` 等 9 个 USV 资产），
按 `(mesh_id, 世界矩阵)` 去重。

校验：
- 左右对称件 `cx` 之和 ≈ 0（**注：这条抓不到手性错误**）
- **每个部件 `vt` 数 == `v` 数**（UV 不能错位）
- **L/R 部件名的 x 符号符合右手系语义**（手性唯一硬判据）
- **GLB 回读抽样**：每个几何块都能拿到 `visual.uv` 与 `material.baseColorTexture`
- **`*_Blur` / `*_alpha` 卡的 `alphaMode` 必须是 `BLEND`**（否则糊成实心盘）
- `_parts.tsv` 内无完全重复的 `(part, cx, cy, cz)`
- manifest 行数 == 磁盘型号目录数

### 2c. ★ 渲染后处理：从白模到带贴图

组装完只是几何，挂上材质才是成品。四件事：**UV**（2b 坑 6）、**手性**（2b 坑 5）、
**贴图引用链**（见第 4 节）、**透明混合**（见下）。另有两个容易漏的细节：

- **MGC 是 Unity 打包** → glTF 的 `metallicRoughness` 需重打包：
  `G' = 255 − MGC.G`（Roughness = 1 − Smoothness）、`B' = MGC.R`（Metallic）
- **UV 的 V 轴**：Unity 原点在左下、glTF 在左上 → `uv[:, 1] = 1 − uv[:, 1]`
  （漏了会看到贴图上下颠倒，一眼假）

**★ 坑 11：特效平面不设 `alphaMode` 会糊成实心盘**

直升机 / 螺旋桨飞机的 `*_Blur`（旋翼模糊盘，4 顶点 2 三角形）、
`*_alpha`（升力扇光晕 / 雷达图案叠加）都是**半透明卡片**。
贴图 alpha 均值只有 ~23/255，但 glTF 默认 `OPAQUE` → 在 Blender 里变成
**一整块不透明白盘盖住整个机身**（实测 Ka-52M / Mi-28NM 中招）。

⛔ **不要反过来一刀切**：本作 **1293/1849 张 albedo 带 alpha 通道**，其中大量是
`DXT5/ETC2_RGBA` 打包遗留的 `alpha=0` 垃圾值。**只按贴图 alpha 判透明会把船体渲成半透明。**

**正确判据（按优先级）**：

| 判据 | alphaMode |
|---|---|
| 材质 `_Mode` = 1（Cutout）且贴图有 0.5%~99.5% 的像素低于阈值 | `MASK` + `alphaCutoff 0.5` |
| 材质声明透明（`_Mode`≥2 / `_ZWrite`=0 / `(_SrcBlend,_DstBlend)`≠(1,0) / `RenderQueue`≥3000）**且**贴图确实有透明像素 | `BLEND` |
| 部件顶点数 ≤ 8 且贴图 >50% 像素透明（卡片型特效平面） | `BLEND` |
| 其余 | `OPAQUE` |

材质混合状态从 `Material.m_SavedProperties.m_Floats` 取
（`_Mode` / `_SrcBlend` / `_DstBlend` / `_ZWrite`）+ `Material.m_CustomRenderQueue`。
⚠️ `m_ShaderKeywords` **本作为空串**，不能当判据。

实测分布：`_Mode {0:2120, 2:10, 3:14, 4:8}`、`RenderQueue {−1:1990, ≥3000:71, 500~2999:91}`，
真正声明透明的材质 35 个（`_SrcBlend=1/_DstBlend=0/_ZWrite=1` 就是不透明态的精确判据）。

无贴图的型号给**中性灰** `[150,155,160]` + 常数粗糙度，**不要给纯白**（白模感）。

**验证只能靠自己写渲染器**（本机无 OpenGL，pyglet 不可用）：
`scripts/render_preview.py` —— 纯 numpy 光栅化（z-buffer + 重心插值 + 纹理采样），
出正交三视图，用来验证 UV 绑定 / V 轴 / 手性 / 透明。
渲染器自己也踩过两个坑，**盲信它会把结论带反**：

1. **深度测试方向** —— 相机位于 `−fwd` 侧、屏幕深度 `z = fwd·p` 越大越远，
   必须取**最小**者胜出。写成 `z > zsub` 会渲染**背面**：
   俯视一艘战列舰会看到**船底红漆**而不是甲板（船体是对称闭合体，剪影看不出，极易蒙混过关）。
2. **屏幕右方向** —— 必须是 `r = cross(fwd, up)`（观察者的右手边）。
   写成 `cross(up, fwd)` 得到左手边 → **整幅图左右镜像**。
   渲染器一旦镜像，就没法再用它验证 `_L/_R` 语义。

另：BLEND 材质在验证渲染器里退化为 **alpha 裁剪**（`alpha<128` 不写颜色也不写深度），
即可看穿旋翼模糊盘直接检查模型本体。

### 3. 压缩网格：必须用官方导出器

**症状**：OBJ 是空的，或 mesh 读取后 `m_Vertices is None`、`m_IndexBuffer` 长度为 0。

**原因**：Unity 对移动端网格做了压缩，真实数据在 `m_CompressedMesh` 里
（顶点/UV/法线是量化整数序列 + 索引按 16bit 拆分）。

**正解**：用 UnityPy 官方导出器，自动解压。

```python
from UnityPy.export.MeshExporter import export_mesh_obj

mesh = obj.read()
txt = export_mesh_obj(mesh)     # 返回完整 OBJ 文本，含 v / vt / vn / f
if txt:
    with io.open(path, 'w', encoding='utf-8') as f:
        f.write(txt)
```

统计顶点/面数：
```python
nv = txt.count("\nv ") + (1 if txt.startswith("v ") else 0)
ntri = txt.count("\nf ") + (1 if txt.startswith("f ") else 0)
```

**坑**：`MeshHelper` / `MeshHandler` 在 `UnityPy.helpers`，
不在 `UnityPy.export` —— 会先 `ImportError` 再改路径。

### 4. 贴图关联：优先走渲染引用链，其次归一化命名

**★ 首选：从渲染器反查真实材质引用**（权威答案，实测部件级覆盖 95%+）

```
MeshRenderer / SkinnedMeshRenderer
    m_GameObject                -> gameobject_id
    m_Materials[]               -> material_id
Material
    m_SavedProperties.m_TexEnvs -> [(slot_name, UnityTexEnv)]
    UnityTexEnv.m_Texture       -> texture2d_id
```

槽位映射（**注意本作是自定义变体**，实测数据）：

| Unity 槽位 | 用途 | 出现次数 |
|-----------|------|---------|
| `_MainTex` | A (Albedo) | 2061 |
| `_BumpMap` | N (Normal) | 1738 |
| `_MetallicGlossMap` | MGC | 1723 |
| `_EmissiveTex` | EM | 233 |
| `_AmbientOcclusion` | AO | 63 |
| `_DamageTex` | 损伤贴图（静态渲染不用） | 1602 |

> ⚠️ 自发光槽叫 **`_EmissiveTex`**，不是 Unity 默认的 `_EmissionMap`。
> 实测规模：MeshRenderer 66753 / SkinnedMeshRenderer 580 / Material 2152 /
> 有材质的 GameObject 35697。

脚本：`scripts/extract_materials.py` → `_materials.pkl`。

**次选：按文件名归一化匹配**（仅当拿不到引用链时，覆盖率 70~80%）

贴图命名规律：
```
<Model>_A        → Albedo / 基础色
<Model>_N        → Normal / 法线
<Model>_MGC      → Metallic-Gloss-Color 打包（R=金属 G=光泽 B=AO）
<Model>_EM       → Emissive / 自发光
<Model>_WPN_MGC  → 武器专用 MGC
<Model>_Alpha    → 透明
```

**陷阱**：型号名与贴图前缀常有**连字符/下划线差异**，不做归一化会**静默丢图**（不报错）：

| 型号名 | 实际贴图前缀 |
|---|---|
| `H-18` | `H18_*` |
| `H-8` | `H8_*` |
| `TU95MS` | `Tu-95MS_*` |
| `GJ11` | `GJ-11_*` |
| `F-28` | `F28_*` |
| `SR72` | `SR-72_*` |
| `A14-B` | `A14_B_*` |
| `Jueying-8` | `Jueying_8_*` |
| `KA-52M` | `KA52M_*` |
| `Lynx` | `SuperLynx_*` |
| `BlueShark` | `DCNS_Blue_Shark_*` |

→ 匹配时统一去除 `-` 和 `_` 再比较；另建别名表兜底补齐。
→ 导出后**必须校验**每个型号目录是否真有 `textures\*.png`，别信日志。

提取 PNG：
```python
img = tex_obj.read().image     # PIL Image
if img is not None:
    img.save(path)
```

### 5. 必须排除的噪声

**UI 嵌套的场景道具**（模型预览卡片里塞的迷你地图，路径深度伪装成载具零件）：
```
Icon | Blackout | /Text | Text$ | ButtonClose | DescriptionText | RewardSource
| TitleLayout | TipText | ValueText | StatisticName | ActiveLayout | /Count
| Progress | Label | Badge | Emblem | Lollipop
```

**场景/环境名**：
```
Nordic_ | Mediterrian | Island | island | pier_ | rocky_ | coast_ | zone_
| Village | City | Abandoned | Lighthouse | OceanBuoy | Oil_ | water
| Path | CLS_ | Coral_ | Sandstone_ | Viking | Foam | BigSplash
| CapturePoint | DetectionPoint | FirePoint
```

**特效壳 / 辅助网格**（**注意 `_Blur` 不属于这一类** —— 它是半透明卡片，
要保留并用 `alphaMode=BLEND` 渲染，见 2c 坑 11）：
```
OutlineEffectMesh | _Glass_ | _Flare | _Glow | JetFlame | SmokeTrail
| ReflectionLamps | Collision | _Baked | _physics
```

**武器/导弹**（也是 hull+wing 结构，会混进载具识别结果）：
```
AGM | AIM | R-\d | Kh | X-\d | GBU | FAB | KAB | UPCMFab | Mark-\d
| Marte | MANSUP | Rim-\d | SAAW | SM-\d | Shtil | Paveway | Pike
| Hyunmoo | Torpedo | Mine | DepthCharge
```

> 边界情况：`Lancet`（巡飞弹）、`Switchblade`（游荡弹药）在部分游戏里归入无人机 ——
> 按游戏的分类体系决定去留，别一刀切。

---

## 执行流程

### 阶段 1：侦察 APK 结构

```python
import zipfile, collections
z = zipfile.ZipFile(APK)
names = z.namelist()
print('entries', len(names))
print(collections.Counter(n.split('/')[0] for n in names).most_common(10))
for n in names:
    if any(k in n for k in ('libil2cpp', 'global-metadata', 'data.unity3d', 'catalog.json')):
        print(z.getinfo(n).file_size, n)
```

**判定要点**：
- 有 `assets/bin/Data/data.unity3d` → 主体资源合并包（绝大多数 Unity 手游）
- 有 `global-metadata.dat` → IL2CPP（代码还原另需 frida 动态 dump）
- 有 `assets/aa/catalog.json` → Addressables，但**通常只列"内容分离"增量包**，
  主体模型不在里面 —— **别指望从 catalog 拿全清单**，它只对皮肤/变体有效

### 阶段 2：流式抽取大文件

用 `zf.open()` 流式读，不要 `read()` 到内存（`data.unity3d` 常 1~3GB）：

```python
for name, out in TARGETS:
    with z.open(name) as src, io.open(out, 'wb') as dst:
        shutil.copyfileobj(src, dst, 8 << 20)
```

### 阶段 3：确认容器未加密

```python
import UnityPy
env = UnityPy.load(UNITY3D)
print(len(env.objects))
```

**标准 UnityFS** 前 8 字节是 `UnityFS\0`；魔数异常才是加密，需另找密钥。

> **不要**对标准包调 `UnityPy.set_assetbundle_decrypt_key(...)`，
> 传 `None` 会抛 `TypeError: object of type 'NoneType' has no len()` —— 标准包直接删掉这行。

### 阶段 4：建 mesh → GameObject 路径索引

**最耗时但只需跑一次**，结果存 pkl 复用（1.78GB 包约需 1~2 分钟）。

```python
go_name, go_parent = {}, {}
meshfilter, skinned = {}, {}

for obj in env.objects:
    t = obj.type.name
    if t == 'GameObject':
        d = obj.read()
        go_name[obj.path_id] = getattr(d, 'm_Name', '') or ''
    elif t == 'Transform':
        d = obj.read()
        go_parent[getattr(d.m_GameObject, 'path_id', 0)] = getattr(d.m_Father, 'path_id', 0)
    elif t == 'MeshFilter':
        d = obj.read()
        meshfilter[obj.path_id] = (getattr(d.m_GameObject, 'path_id', 0),
                                   getattr(d.m_Mesh, 'path_id', 0))
    elif t == 'SkinnedMeshRenderer':
        d = obj.read()
        skinned[obj.path_id] = (getattr(d.m_GameObject, 'path_id', 0),
                                getattr(d.m_Mesh, 'path_id', 0))

def full_path(gid, maxdepth=20):
    parts, seen, cur = [], set(), gid
    for _ in range(maxdepth):
        if cur in seen or cur == 0:
            break
        seen.add(cur)
        nm = go_name.get(cur, '')
        if nm:
            parts.append(nm)
        cur = go_parent.get(cur, 0)
    return "/".join(reversed(parts))
```

同时收集名称表：
```python
mesh_name, tex_name = {}, {}
for obj in env.objects:
    if obj.type.name == 'Mesh':
        mesh_name[obj.path_id] = (obj.read().m_Name or '').strip()
    elif obj.type.name == 'Texture2D':
        tex_name[obj.path_id] = (obj.read().m_Name or '').strip()
```

> **坑**：`tex_name` / `mesh_name` 是 **dict（path_id → name）**，
> 遍历要 `.values()` 或 `.items()`，直接 `.strip()` 会抛
> `AttributeError: 'int' object has no attribute 'strip'`。

### 阶段 5：结构件聚类识别载具

按前述判据实现，输出：
```json
{
  "F117ANighthawk": {"mesh_total": 34, "mesh_ids": [123, 456], "struct": ["chassis","flap","glass"]},
  "Type055":        {"mesh_total": 4,  "mesh_ids": [789],       "struct": ["hull"]}
}
```

### 阶段 6：分类导出

```
<输出根>\<Kind>\<Country>\<Model>\*.obj
                              └─ textures\*.png
```

`Kind ∈ {Warships, Fighters, Bombers, Helicopters, Drones}`（按游戏实际体系增减）

要点：
- 命名防重：`used_names = collections.Counter()`，重名加 `_%02d` 后缀
- 文件名净化：`re.sub(r'[^A-Za-z0-9_.\-]', '_', name)`
- 写 `_MANIFEST.tsv`：`kind / country / model / mesh / verts / tris / file`
- 加载后建 `obj_by_id` 索引，避免反复遍历

### 阶段 7：补齐缺图 + 校验

```powershell
# 校验：找出有 obj 但 textures 为空的型号目录
Get-ChildItem -Recurse -Directory $root | Where-Object { $_.Name -ne 'textures' } | ForEach-Object {
  $objs = @(Get-ChildItem $_.FullName -File -Filter *.obj)
  if ($objs.Count -gt 0) {
    $t = Join-Path $_.FullName 'textures'
    $tc = if (Test-Path $t) { @(Get-ChildItem $t -File).Count } else { 0 }
    if ($tc -eq 0) { "$($_.FullName)  obj=$($objs.Count)" }
  }
}
```

对缺图型号用别名表补。

---

## 性能预期

| 阶段 | 数据规模 | 耗时 |
|---|---|---|
| APK 抽取 | 2.75GB → 1.78GB | 约 5 秒 |
| `data.unity3d` 加载 | 178 万对象 | 约 12 秒 |
| 全量导出 | 4700+ OBJ + 900+ PNG | 约 6 分钟 |

→ **建议后台跑**（`run_in_background`），日志重定向到文件后再读。

---

## 交付目录约定

```
<输出根>\
├─ _MANIFEST.tsv         # 全量清单
├─ README.md             # 交付说明（来源/结构/复用建议/复现命令/已知限制）
├─ _TOOLS_*.py           # 固化可复现脚本
├─ Warships\<Country>\<Model>\*.obj + textures\*.png
├─ Fighters\...
├─ Bombers\...
├─ Helicopters\...
└─ Drones\...
```

README 必含：**复现命令表** + **已知限制**（哪些没导出、为什么）。

---

## 常见错误速查

| 症状 | 原因 | 解决 |
|---|---|---|
| OBJ 空 / 0 顶点 | 手写索引逻辑读压缩网格 | 改用 `export_mesh_obj` |
| `ImportError: MeshHelper` | 路径记错 | 在 `UnityPy.helpers`，不在 `UnityPy.export` |
| `TypeError: NoneType has no len()` | 对未加密包设了 None 密钥 | 删掉 `set_assetbundle_decrypt_key` |
| 只找到几十个型号 | 用了手工 token 表 | 改结构件聚类 |
| 某型号无贴图 | 连字符/下划线命名差异 | 归一化匹配 + 别名表 |
| 机身被一整块白盘/黑盘盖住 | `*_Blur` 卡的材质没设 `alphaMode` | 按 2c 坑 11 的判据写 `BLEND` |
| 船体变半透明 | 只按贴图 alpha 判透明（albedo 带 alpha=0 垃圾值） | 必须以材质混合状态为准 |
| 俯视图看到的是船底 / 整体左右镜像 | 自制渲染器深度方向或 `cross` 参数写反 | 见 2c 渲染器两个坑 |
| `'int' object has no attribute 'strip'` | name 表是 dict 不是 list | 遍历 `.values()` |
| `sorted() TypeError: '<' not supported` | 对 ObjectReader 排序 | 先取 `.path_id` 或名称字符串 |
| `%` 格式化 TypeError | 对 tuple 用 `% 单参数` | 展开成 `% (a, b, c)` |
| `SyntaxError: unicodeescape` | docstring 含 Windows 路径 `\x` | docstring 用 `r"""..."""` |

---

## 环境差异（Windows）

见 `references/windows-env.md`。核心几条：
- Bash shim 的 `ls`/`mkdir`/`cd`/`wc`/`head` 可能全坏 → 用 PowerShell 或 Read/Write/Glob
- PowerShell stdout 常不回显 → 输出重定向到文件再 Read
- PowerShell 读 UTF-8 无 BOM 会当 ANSI（中文乱码）→ 检索改用 Python
- 从 Bash 调 `powershell -Command` 可能被安全策略拦截 → 用独立 PowerShell 工具

## 代码还原的边界

若还需还原**代码逻辑**（不只是资源）：
- IL2CPP 的 `global-metadata.dat` **可能整体加密**。判定：魔数非 `0xFAB11BAF`、
  熵接近 8.0、单字节 XOR 穷举零命中 → 静态不可解
- 此时静态只能做**结构级还原**：MonoScript 提供类名/命名空间/程序集边界（不含字段与函数体）
- 要拿函数体/控制流 → 需 **frida 动态 dump**（hook 解密函数拿密钥）
- 先跑一轮 MonoScript 普查，往往已能满足"了解项目架构"的需求：

```python
import collections
scripts = collections.Counter()
for obj in env.objects:
    if obj.type.name == 'MonoScript':
        d = obj.read()
        scripts[getattr(d, 'm_AssemblyName', '?')] += 1
for k, v in scripts.most_common(50):
    print(v, k)
```
