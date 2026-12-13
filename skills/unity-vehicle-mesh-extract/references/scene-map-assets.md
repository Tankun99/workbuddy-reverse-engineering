# 场景/地图资产提取（跨文件引用专题）

提取「地图、关卡、环境、场景装饰」这类**非载具**资产时的完整方法。
与载具提取最大的不同：**地图资产天然是跨文件引用的**，用裸 path_id 索引会全面失败。

---

## 一、先搞清"地图"在原作里长什么样

### 1.1 地图清单（权威来源：数值表）
不要凭网格名猜地图。原作把地图定义放在数值表里：

```
apk_assets/01_数值属性参数表/raw/Maps.MapData/*.bin     ← 每个地图一个条目
```

以《现代战舰》为例，**60 个条目**，每条含：
- 缩略图 `addr://MapThumbnails/map_XXX`
- 小地图 `addr://Minimaps/XXX_Minimap_SDF`（55 个）
- 背景音乐、人数等

命名规律：`map_<地图名>` + 变体后缀
```
_DM          死斗 (Death Match)
_DN / _EC / _TW / _NG / _RC    不同玩法或活动变体
_Tutorial    教学
_Classic     经典版
_preview / _testdrive          预览/试驾
```

**用法**：先读这个表拿到地图名全集，再用名字去匹配网格/资产。

### 1.2 地图素材的目录组织
catalog 里环境资产通常按类型分目录（不是按地图分）：

```
Assets/Content/Mesh/Enviroment/
├─ 01_Architecture/   Modern_city, Abandoned_city      ← 建筑
├─ 03_Props/          Civilian, Industrial, Military,
│                     Other, Static_vehicles           ← 道具/载具静物
├─ 04_Nature/         Ice&snow, Landscape              ← 自然
└─ 05_Unique_Map/     MainMenu, Old_factory            ← 地图专属
```

**关键认知**：地图 = **共享素材库 + 主题专属资产**，**按场景摆放**组合而成。
所以导出的是「素材及其网格」，不是「成品地图」——
完整布局在 `level*.assets`（场景）里。

### 1.3 网格名的主题特征
网格名往往直接带地图主题词，可直接用于归类：

| 主题词 | 例 |
|---|---|
| `Nordic_*` / `Greenland*` | Nordic_house_A, Nordic_church_LOD1 |
| `Mediterrian_*` | Mediterrian_cliff_C_LOD1 |
| `Italian_*` / `*_itly_*` | italian_village_LOD0, zone_2_itly_tonnel_LOD0 |
| `Sandstone_*` | Sandstone_cave_B_LOD0 |
| `Viking Bay_*` | Viking_Bay_bottom_remaster |
| `Rising_fortress_*` | Rising_Fortress_City_B_LOD2 |

通用结构词：`Island` / `rocky_island` / `coast_rocks` / `cliff` / `mountain` /
`water_LOD*` / `Land_piece` / `zone_*` / `pier_*` / `dock` / `house` / `church` /
`bridge` / `road` / `wall` / `tonnel` / `cave` / `Oil_rig` / `Lighthouse` / `Buoy` /
`Tree` / `Bush` / `Grass` / `Rock` / `Sand` / `Snow` / `coral` / `vingette`

---

## 二、★★★ 核心：跨文件引用与 PPtr.read()

### 2.1 为什么裸 path_id 索引一定会失败

Unity 序列化包里，**引用是文件内解析**的（`m_FileID` 指向依赖表，`m_PathID` 是目标内 id）。
但不只是"同一个文件"这么简单：

```
sharedassets*.assets   ← 资源（Mesh / Texture2D / Material）在这里
level*.assets          ← 场景（GameObject / MeshFilter / MeshRenderer）在这里
```

**场景对象引用资源对象是跨文件的**。实测《现代战舰》的 data.unity3d：

| 指标 | 数值 |
|---|---|
| 总对象 | 1,780,108 |
| **唯一 path_id** | **约 340,000** ← 大面积重复！ |
| 序列化文件数 | 108 |

⇒ 用裸 `path_id` 做键，`dict[path_id] = obj` 会让**不同文件里的同 id 对象互相覆盖**，
反查"网格 → 宿主 → 材质"时会命中"恰好同 id"的无关物体。

**症状**（真实踩坑）：`NordicIsland_E_remastered` 导出的贴图是
`fish_jar_01` / `CandyCane` / `AirFlagGood` —— 完全驴唇不对马嘴。

### 2.2 PPtr 的正确用法（关键）

```python
# ✗ 错：属性名看起来对，实际不存在 → 静默返回 None → 所有键塌缩
af = getattr(pptr, 'assets_file', None)        # None！

# ✓ 对：PPtr 的只是这两个字段 + read()
pptr.m_FileID      # 依赖表索引
pptr.m_PathID      # 目标文件内的 path_id
pptr.assetsfile    # ★ 注意：小写、无下划线 —— 名字写错会静默失败
pptr.read()        # ★★ 能正确跨文件解析！返回目标数据对象
```

**实测**：MeshFilter 66886 个，`m_Mesh.read()` 成功 **66759** 个（99.8%）。

### 2.3 正确的关联链

```python
def gokey(o, pptr):
    """GameObject 的键：宿主文件 + PPtr 的 (FileID, PathID)。
       MeshFilter 与 MeshRenderer 在同一文件里，此键能对上。"""
    if pptr is None or not getattr(pptr, 'm_PathID', 0):
        return None
    af = getattr(o, 'assets_file', None)              # Object 用 assets_file（有下划线！）
    nm = getattr(af, 'name', '?') if af is not None else '?'
    return (nm, pptr.m_FileID, pptr.m_PathID)

# 遍历一次 env.objects
for o in env.objects:
    t = o.type.name
    if t == 'MeshFilter':
        d = o.read()
        gk = gokey(o, d.m_GameObject)
        mk = d.m_Mesh.read()                    # ★ 跨文件解析，拿到 Mesh 数据
        n2go[mk.m_Name.strip()].append(gk)      # 按名字建「网格名 → 宿主 GO」索引
    elif t == 'MeshRenderer':
        d = o.read()
        gk = gokey(o, d.m_GameObject)
        renderers[gk] = d.m_Materials           # ★ 直接存 PPtr 列表，别自造键
    elif t == 'Material':
        m = o.read()
        for it in (m.m_SavedProperties.m_TexEnvs or []):
            k, v = it
            texp = v.m_Texture                  # PPtr
            name = texp.read().m_Name           # ★ 跨文件解析贴图名
```

**导出时**：
```
候选贴图名 = ∪ over renderers[name2gos[网格名]]:
                over mat_pptr.read().m_SavedProperties.m_TexEnvs:
                    (槽位 → tex_pptr.read().m_Name)
```
再按「贴图名与网格名的词元重合度」排序取最相关的（防止跨文件噪声），
或直接取 Albedo（`_MainTex`）。

**★ 对象 vs PPtr 的属性名差异（极易踩）**：
| | 属性名 |
|---|---|
| `ObjectReader` / `Object` | `assets_file`（**有**下划线） |
| `PPtr` | `assetsfile`（**无**下划线） |

写错不报错，只静默返回 None —— 表现是"所有键都一样"或"全部 0 命中"。

### 2.4 索引规模与耗时（可接受，别做磁盘缓存）
| 类型 | 数量 |
|---|---|
| MeshFilter / MeshRenderer | 66,886 / 66,753 |
| Mesh / Texture2D / Material | 17,705 / 6,670 / 2,152 |
| 重建耗时 | **约 20 秒**（读 13.6 万对象） |

> 不要 pickle 缓存索引：对象里含 `memoryview`，`pickle.dump` 会报
> `TypeError: cannot pickle memoryview objects`；而重建只要 20 秒，不值当。

---

## 三、★ 输出格式：优先 GLB，别用 OBJ + 分离 PNG

**实测对比**（同一网格）：
| 格式 | 体积 |
|---|---|
| OBJ 文本 | 2.1 MB |
| 分离 PNG（单张） | **7.2 MB** ← 灾难 |
| **GLB（贴图内嵌）** | **0.61 MB** |

**推算**：520 个网格用 OBJ+PNG 就吃掉 **2.3 GB** → 全量 2047 个约 **9 GB**。
改 GLB 后 1922 个仅 **3.43 GB**。

**另外**：商业游戏中载具/地图资产常以 `obj + glb + tsv` 三件套交付
（贴图内嵌 GLB，**不**输出分离 PNG）—— 保持一致更好用。

### 生成 GLB
```python
import trimesh
from PIL import Image

m = trimesh.load(io.StringIO(obj_text), file_type='obj')   # 或直接构造 Trimesh
if isinstance(m, trimesh.Scene):
    geos = list(m.geometry.values())
    m = trimesh.util.concatenate(geos) if len(geos) > 1 else geos[0]

# 贴图：控制最长边（体积第一杠杆）
TEX_MAX = 1024
img = ...                                   # PIL Image
if max(img.size) > TEX_MAX:
    img = img.copy(); img.thumbnail((TEX_MAX, TEX_MAX), Image.LANCZOS)

mat = trimesh.visual.material.PBRMaterial(
    name=name, baseColorTexture=img, normalTexture=normal_img,
    metallicFactor=0.0, roughnessFactor=0.85, doubleSided=False)
m.visual = trimesh.visual.TextureVisuals(uv=m.visual.uv, material=mat)

scene = trimesh.Scene(); scene.add_geometry(m, node_name=name)
glb = scene.export(file_type='glb')         # bytes
```

> 前提：OBJ 必须含 `vt`（`export_mesh_obj` 会输出 v/vt/vn），否则没有 UV，
> 贴图无处可贴。抽查确认：`f v/vt/vn` 三段式。

---

## 四、★★ 筛选正则的陷阱（子串匹配会吃掉你）

用关键词筛资产时，**短词会误命中最长词**：

| 正则 | 误命中 | 后果（真实） |
|---|---|---|
| `Rock` | **Rock**et | 89 个火箭武器归入 `_Shared/Nature` |
| `Wall` | **Wall**eye | 4 个 Walleye 武器归入 `_Shared/Road` |
| `Dragon` | 载具系列 | `DragonWing_Hull/Blade/Glass` 混入 `HiddenDragon` 主题 |
| `Gun` | — | 地图炮台 vs 舰炮难分 |

**修法（两层闸）**：
```python
# ① 主题词一律加词边界
('Nature',  r'Tree|Bush|Grass|Fern|\bRocks?\b|\brock\b|Sand|Snow|...')
('Road',    r'Road|^Path$|Path_|tonnel|Tunnel|\bWalls?\b|...')

# ② 再加一层「载具/武器排除」（即便命中主题词也排除）
VEHICLE = re.compile(
    r'(Rocket|Missile(_Hull|_\d|$)|_Hull|Turret|Barrel|Launcher|Warhead|Torpedo|'
    r'Pylon|_Wings?\b|Wing_|Blade|Cockpit|Canopy|Chassis|Wheel|Rotor|Thruster|'
    r'Nozzle|Walleye|Sidewinder|Hellfire)', re.I)

# ③ 但要保留"看着像武器其实是地图道具"的
KEEP_PROP = re.compile(r'Missile_?Container|Container|Barrier|Buoy|Fence', re.I)

if VEHICLE.search(nm) and not KEEP_PROP.search(nm):
    continue
```

**★ 原则：拿不准就保留并标注，不要直接删。**
`Missile_Container` 看着像武器，其实是**地图上的导弹集装箱道具**，必须留。

**清理已有误分类**：用 `os.rename` 移到隔离目录（`_maps_quarantine`），
**不要直接删** —— 便于复核后再决定。

---

## 五、环境坑（Windows 沙箱）

| 坑 | 现象 | 解法 |
|---|---|---|
| **safe-delete 拦截删除** | `rm -rf` / `shutil.rmtree` 报 `SAFE_DELETE_FAIL_CLOSED`；走回收站也失败 | **改用 `os.rename` 改名**（O(1)、不触发拦截），空间立即释放；复核后由用户删 |
| 逐文件 `os.remove` 极慢 | 2739 个文件跑了 15 分钟+（每个都走 safe-delete） | 同上，别逐文件删 |
| `robocopy /MIR` 清空 | 在 Bash 里反斜杠被吃掉，参数错乱 | **必须用 PowerShell 调用** |
| **`nohup ... &` 会被杀** | 长任务跑到一半静默死亡（实测 160/2047） | 用工具原生的 `run_in_background: true`（跨 turn 存活） |
| `wmic` 被拦 | 查内存失败 | 换其它方式 |

---

## 六、完整流程清单

```
① 读 Maps.MapData（数值表）       → 权威地图名全集
② 扫 catalog 的 Enviroment 目录   → 素材分类（Architecture/Props/Nature/Unique_Map）
③ 扫 APK 的 .bundle 清单          → 增量包里的环境资产路径
④ 加载 data.unity3d（UnityPy）    → 178 万对象 / 108 文件
⑤ 重建关联索引（一次遍历）
     MeshFilter.m_Mesh.read() → 网格名
     gokey = (文件, GO.m_FileID, GO.m_PathID)
     MeshRenderer[gokey] → 材质 PPtr
     Material.read().m_TexEnvs → 贴图 PPtr → read().m_Name
   ★ 耗时约 20s，不做磁盘缓存
⑥ 筛网格：主题词（加 \b 词边界） + 通用结构词
           再叠一层 VEHICLE 排除 + KEEP_PROP 保留
⑦ 导出 GLB（trimesh + PBRMaterial 内嵌贴图，TEX_MAX=1024）
   同时留 OBJ（纯几何）
⑧ 复查误分类 → os.rename 隔离（不删）
⑨ 生成 README + 清单（以实际存在的文件为准，跳过已隔离的）
```

**目录约定**：
```
<库>/1_models/Maps/
├─ README.md
├─ _MAPS_MANIFEST.tsv
├─ <地图主题>/<网格名>/<网格名>.glb + .obj
└─ _Shared/<素材分类>/<网格名>/...
```

**命名目录时的注意**：`_Shared` 与具名主题分开，
因为地图素材大部分是**跨地图共享**的（Island 425 个、Props 151 个…）。
`_Shared` 前缀使其在目录列表里聚在一起，不会与地图名混淆。

---

## 七、交付时的说明要点

用户在 README 里应该看到：

1. **规模**：模型数 / GLB+OBJ 体积 / 三角面 / 内嵌贴图数
2. **主题与分类表**：每个主题/分类的模型数与体积
3. **地图清单来源**：`Maps.MapData`（多少条目、核心图有哪些、变体后缀含义）
4. **使用建议**：GLB 直接拖进引擎；LOD 规则；如何按前缀做主题化摆放
5. **已知限制**（诚实写清）：
   - **未导出场景摆放**（Transform 层级）—— 地图是关卡，资产散在 sharedassets，
     摆放数据在 level；要还原完整布局需进一步解析场景层级
   - 已跳过 `_physics`/`_projectile`/`_collider`/`_reflection` 辅助副本
   - 贴图已缩到 1024（可调）
   - 已剔除的误分类及隔离位置
6. **复现脚本**与参数
