# 网格组装：把散件按 Unity Transform 还原成整机

初版导出的 OBJ 只是 `Mesh` 本身，**没有应用 Transform**，结果所有零件堆在原点。
本文记录把它还原成完整载具的完整方法论，以及实测踩到的 6 个坑。

配套脚本（同目录 `../scripts/`）：

| 脚本 | 作用 | 产物 |
|------|------|------|
| `extract_transforms.py` | 扫 `data.unity3d`，抓 GO 名 / Transform 链 / 网格宿主 / 骨骼 | `_transforms.pkl` |
| `assemble_core.py` | 四元数→矩阵、记忆化世界矩阵求解、顶点变换 | 被引用 |
| `assemble_vehicles.py` | 识别载具/战舰 → 计算世界矩阵 → 导出 GLB + 合并 OBJ | `model_assembled/` |

---

## 1. Transform 数据提取

需要从 AssetBundle 里读出 4 类对象的交叉引用：

```
GameObject  m_Name              -> go_name[go_id]
            m_Components 里的 Transform/RectTransform -> go_tfm[go_id] = tfm_id
Transform   m_Father            -> tfm[tfm_id] = (father_tfm_id, localPos, localRot, localScale)
MeshFilter  m_Mesh              -> go_meshes[go_id].append((mesh_id, 'mf'))
SkinnedMeshRenderer m_Mesh      -> go_meshes[go_id].append((mesh_id, 'skin'))
```

**关键点：`go_id -> tfm_id` 必须从 `GameObject.m_Components` 拿，不能用 asset path 猜。**
一个 GameObject 一个 Transform，但同名 GO 极多，靠名字反查会串。

实测（《现代战舰》0.108.0，`data.unity3d` 1.78 GB）：

```
go_name=115470  go_tfm=115470  tfm=146648  go_meshes=35673  mesh_name=13303  err=0   约 90s
```

## 2. 世界矩阵

```python
L = T(localPos) @ R(localRot) @ S(localScale)
W = W(father) @ L          # 根节点 W = L
V' = W @ V                 # 齐次坐标，Nx3 顶点 -> Nx4 -> 取前 3 列
```

> ⚠️ **上面算出的 W 是 Unity 坐标系下的矩阵，不能直接用在导出顶点上。**
> 导出器已把顶点做了 x 取反（左手系 → 右手系），必须做手性换算
> `M = S @ W @ S`。详见 **第 10 节**。直接照搬 W 会让 61% 的部件位置出错。

四元数 `(x, y, z, w)` → 3x3（与 `Matrix4x4.Rotate` 一致）：

```python
R = [[1-2(yy+zz), 2(xy-wz),   2(xz+wy)],
     [2(xy+wz),   1-2(xx+zz), 2(yz-wx)],
     [2(xz-wy),   2(yz+wx),   1-2(xx+yy)]]
```

### 求解器必须迭代 + 记忆化

递归会爆栈（深链可达 30+ 层），且资产里存在 `father` 环。
迭代版：先向上收集链，命中缓存处停，再自顶向下累乘并回填缓存。

```python
chain = []; cur = tfm_id; guard = set()
while cur and cur not in cache and cur in tfm and cur not in guard:
    guard.add(cur); chain.append(cur); cur = tfm[cur][0]
W = cache.get(cur, np.eye(4))
for tid in reversed(chain):
    W = W @ local_matrix(*tfm[tid][1:]); cache[tid] = W
```

**自检**：左右对称件（`*_L01` / `*_R01`）变换后的 `x` 中心应互为相反数，和 ≈ 0。
实测 `A14-B`: `Eleron_L01 cx=-1.0935` ↔ `Eleron_R01 cx=+1.0935`，和 `0.0000`；
`A10`: `Rotor_L -0.2956` ↔ `Rotor_R +0.2954`，和 `-0.0002`。

---

## 3. ★ 六个坑（按发现顺序）

### 坑 1 — 网格路径索引被截断，不能用它分组

`_mesh_paths.pkl` 这类早期索引只记了 GO 自己的名字，祖先链缺失
（第一版为图快用了不完整的 `go_parent` 映射）。
**正解：分组时用 Transform 链实时算完整路径**，不要依赖历史索引。

```python
def go_path(gid):        # 带缓存的祖先链，reverse 后 [0] 就是顶层根名
    ...
def go_root(gid): return go_path(gid)[0]
```

### 坑 2 — 每个载具存在多条根路径副本

```
<X>_Visual          视觉资源本体，Hull 在原点       <- 优先选它
<X>_Fighter         游戏逻辑预制体，带挂载偏移       <- 次选
<X>_Helicopter / _Bomber / _Projectile / _Pylon
```

同一网格被两个 GO 引用，world Y 差固定值。**选组规则**：按根名分组 `{root: set(mesh_id)}`，
优先取 `*_Visual`（若其覆盖 ≥ 最大组 × 0.9），否则取覆盖最大组。

### 坑 3 — ★ LOD 子树被一并收进来（顶点数 3 倍 + 重叠几何）

每个载具根下挂着完整的多套 LOD 子树：

```
A14_Visual / A14_B / A14-B_Hull_LOD0 / A14-B_Eleron_L01_LOD0     <- 保留
A14_Visual / A14_B / A14-B_Hull_LOD1 / A14-B_Glass_LOD1          <- 剔除
A14_Visual / A14_B / A14-B_Hull_LOD2                             <- 剔除

Type055A   / Type055_LOD0                                        <- 保留
Type055A   / Type055_LOD1                                        <- 剔除
Type055A   / Type055_LOD2                                        <- 剔除
```

**判据：路径中任何一段出现 `LOD<n>`（n > 0）就整条剔除。**
用 `re.compile(r'LOD\s*(\d+)')` 对链上每一段取最大值，`max <= 0` 才保留。
注意 `LOD0LOD0` 这种双写形式仍算 LOD0。

**双遍法**：先严格过滤；若整个型号被滤空（说明该资产只有非 LOD0），
再放宽为「只去效果壳」重来。**回退必须放在型号级，不能放在单网格级**
——否则 LOD1 网格的实例被滤光后会触发回退，把 LOD1 又加回来，前功尽弃。

### 坑 4 — 皮肤变体蒙皮网格与主体几何重叠

GO 名以 `Skin_` 开头的是**皮肤系统覆盖层**（`SkinnedMeshRenderer`），
与同名 `MeshFilter` 主体几何重叠。包围盒实测（Type055A）：

| 网格 | 顶点 | 包围盒 |
|------|------|--------|
| `Hull`（mf, LOD0） | 5317 | 3.07 × 6.62 × 26.97（整船） |
| `Type055_LOD0LOD0`（skin, `Skin_Type055_LOD0`） | 6798 | 2.90 × 2.55 × 19.77（仅下半船体） |

同类证据：`Kursk` skin 9462 顶点 bbox 与 mf 22038 顶点 bbox 几乎相同；
`Nimitz` skin 只覆盖 29.3/49.9 船长。→ **两者是替代关系，同时保留会 z-fighting。**

**规则：GO 名以 `Skin_` 开头 → 剔除。**
但**不要一刀切删所有 `skin`** —— 螺旋桨 / 发动机 / 护罩 / 炮管也是
`SkinnedMeshRenderer`，名字不以 `Skin_` 开头（如 `Moskalyev_Engine_R_01_LOD0`、
`T55AMD1/.../Gun_skin_LOD0`），必须保留。

### 坑 5 — 效果壳 / 水面平面

剔除 GO 名或网格名命中：
`OutlineEffectMesh`（描边壳，复用 LOD2 网格）、`water_LOD*_T/C`（尾迹水面）、
`CapturePoint` `ReflectionLamps` `SmokeTrail` `JetFlame` `Collision*` `*_Baked` `*_physics`。

### 坑 6 — ★ 场景复合体冒充载具（写出 2.8 GB 单文件）

`UIBattle`（游戏 UI 大场景根）的网格集合里含 `Hull_details` 等通用名 +
388 个网格，被判据当成战舰，最终写出 **2.81 GB 的 OBJ**。

两道防线，缺一不可：

```python
if len(ms) > 60: continue                              # 真舰最多 53 个网格
if sum(1 for m in ms if SCENE_MESH_RX.match(m)) >= 3: continue   # Nordic_/Island_/CLS_/City_...
```

顺带：`NimitzTutorial` 这类试驾副本**没有下划线**，`r'_Tutorial$'` 抓不住，
黑名单要写成不锚定的 `Tutorial`。

---

## 4. 战舰识别（前缀聚类法在此失效）

战舰的网格名全是通用词 —— `Hull` / `Hull_details` / `Hatch_01` / `Radar_01` /
`Rotor_01` / `Lift_01` —— 「`<型号>_<结构件>` 前缀聚类」完全找不到。
必须按**顶层 GO 名**识别：

```
判据 A（覆盖 247 艘）：
  根名不含 噪声 / 弹体 / 挂架 / 副本 / 场景 后缀
  且根的网格集合含名为 Hull / Hull_details / Hull_details_simplified 的通用船体网格
  且 3 <= 网格数 <= 60
  且网格名命中场景词 < 3
  且至少 2 个网格名命中海军结构词
判据 B：人工补充判据 A 漏掉的真舰（船体网格带前缀：Archer_hull_01 / Ohio_LOD0 / Bermuda_LOD0）
```

**`NAVAL_RX` 必须包含 `hull` 词根**，否则只有
`Hull, Hull_alpha, Hull_details, Hull_details_simplified` 四件套的船
（`Amagi` / `Type058` / `Type092`）会被当成只有 0 个结构词而过滤掉。

### 反例警示：别信历史清单

初版靠手工 token 表导出 64 艘战舰，其中 `ares` / `archer` / `black-shark` 是**误判**：

| 名字 | 实际是什么 | 证据 |
|------|-----------|------|
| `Ares` | 挂架上的武器 | 根是 `StrikeFighter_AL301_Ares_Pylon/Brimstone_Pylon/Ares` |
| `Black-Shark` | 鱼雷 | 根是 `BlackShark_Projectile` / `Submarine_Type039C_YU10_Projectile` |
| `Archer` | 155mm 自行火炮（陆战单位） | 网格 `archer_barrel` + `archer_turret` + `Archer_hull_01/02` |
| `Bermuda` | **真舰**（含 `Catapult_LOD0`） | 根 `Bermuda` 下有 LOD0/1/2 + Skin |

按上述判据重新识别，实际可玩战舰 **257 艘**（判据 A 247 + 人工补充 10），
其中 243 艘能定国家。差异来源：初版只看了少量 token，漏了
`Groznyy` / `Anchar` / `FD8000` / `Katori` / `SovetskySoyuz` / `IFCX260` /
`Zeus` / `Columbia` / `Montana` / `Iowa` / `Missouri` / `Ohio` / `Typhoon` 等一大批。

---

## 5. 载具侧同理的坑：武器漏网

`WEAPON_RX` **不要用 `$` 锚定末尾**。实测 `r'^(?:AGM|...)$'` 匹配不上
`AGM-086`，导致 31 个导弹漏进载具队列：

```
AGM-086 / AGM154 / AGM88E / CM-506KG / EMPThunderpulse / FAB3000UMPK / FAB500UMPK
GBU12 / Hyunmoo3C / IkaraMissile / KEPD350K2 / Kh35U / LARK2 / MANSUPER / Mark-54
MarteER / Paveway3 / R-73 / R38 / Rim-156A / Rim-162 / SAM175Skysaber / Shtil1
TS20 / Type12-SSM / Type17C / Type90SSM1B / Type90x7Rocket / UPCMFab250 / WaveriderUAM / ZuniMk32Mod0
```

去掉 `$` 即可全覆盖。

**反例警示（我踩过）**：不要试图用「载具名前缀」规则补救，因为载体-载荷的命名是
`<载体>_<载荷>_<角色>`，载荷未必是武器：

```
Hovercraft_DX125_WZ11W_Helicopter    <- WZ11W 是 DX125 搭载的真直升机，不能用前缀 Hovercraft_ 过滤
Hovercraft_DX125_TW200_Visual        <- TW200 是该艇搭载的另一件载荷
Drone_S70B_FAB500UMPK_Visual         <- 这个才是挂载炸弹
StrikeFighter_A10_GBU12Paveway2_Visual
```

→ **只靠名称侧 `WEAPON_RX` 判定，不要加根名前缀规则。** 实测名称规则足以覆盖全部 31 个漏网导弹。

---

## 6. 数据侧的两个重复陷阱

### 陷阱 A：`go_meshes` 内部重复登记

实测 **1042 个 GameObject** 在 `go_meshes` 里被登记了两次相同的 `(mesh_id, kind)`。
不去重会导致 `D2500` 出现 12 个完全重合的重复部件。

```python
for mid, kind in set(lst):      # 反转 owner 时必须去重
```

### 陷阱 B：同名同变换的平行层级

`D2500` / `JariUSV` / `JariUSVAOrca` / `IcarusUSV` / `RD09USV` / `RAMSTORM1` /
`RAMSTORM4` / `SeaArcher` / `OH1Ninja` 这些 USV / 气垫船资产，根下挂着**两套**同名
（`D2500/D2500_Visual/D2500_LOD0/Hull_details`）、同世界变换、**不同 GameObject（gid 不同）**
的完整层级。去重前整船几何 100% 重合。

→ 按 **「同 mesh_id + 同世界矩阵」** 去重：

```python
ik = (mid, W.round(4).tobytes())
if ik in seen_inst: continue
seen_inst.add(ik)
```

实测重复部件型号数：9 → 1。

---

## 7. 输出格式

```
<Kind>\<Country>\<Model>\
├─ <Model>.glb      部件各自成节点（可单独动炮塔 / 气动面 / 舱门）
├─ <Model>.obj      合并单文件，按 `o <part>` 分组，世界坐标
└─ _parts.tsv       part / verts / tris / cx / cy / cz / renderer
```

GLB 用 `trimesh.Scene` + `scene.add_geometry(tm, node_name=part)`
（**不要**一次 `concatenate` 成单体，否则丢掉部件划分）。
同名部件用计数器加后缀去重。

## 8. 校验清单

1. 新旧 `mesh_id` 集合应完全重合（证明 Transform 数据与初版索引一致）
2. 左右对称件 `cx` 之和 ≈ 0
3. `_parts.tsv` 内不应有完全重复的 `(part, cx, cy, cz)`
4. 单型号部件数不应超过 ~60（超了基本是场景复合体混入）
5. GLB 用 `trimesh.load()` 回读，`len(scene.geometry)` 应等于部件数
6. 输出总体积 / 单文件体积设阈值报警（本次单文件 2.81 GB 是明确的 bug 信号）
7. `manifest` 行数与磁盘型号目录数必须一致（不一致 = 有型号产出 0 部件，
   目录被前一次运行留下了）
8. **UV 与顶点数必须逐部件相等**（`vt` 数 == `v` 数），否则贴图会整体错位
9. **L/R 部件名与 x 符号必须符合右手系语义**（见第 10 节，这是手性唯一的硬判据）
10. GLB 回读后每个几何块都应有 `visual.uv`，且带贴图的部件应有 `material.baseColorTexture`

---

## 9. ★ 坑 7 — OBJ 解析把 UV 和法线吃掉了

`UnityPy.export.MeshExporter.export_mesh_obj()` 的输出是**完整的**：

```
HPJ29Cannon_Turret       VCount=120  V=120  UV0=120  Normals=120
                         export 统计: {'vt': 120, 'vn': 120}
                         vt 样例: ['vt 0.69861042 0.370567678', ...]
```

UV 藏在 **`m_CompressedMesh.m_UV`** 里，由 `MeshHelper.decompress_compressed_mesh()`
解压（`m_UVInfo` 按位描述各 UV 通道的维度）。**数据一直都在**。

坏在自己写的 OBJ 解析器——第一版写成：

```python
V, F, _, _ = parse_obj(txt)     # ← UV 和法线直接丢弃
```

于是重新拼装出来的 OBJ 里 `vt=0 / vn=0`，看起来像「模型没有 UV」。

**避免方式**：`parse_obj` 必须返回并透传 4 个通道，且导出 OBJ 时写成 `f a/a/a`。
Unity 导出时顶点索引 == UV 索引 == 法线索引（`f a/a/a b/b/b c/c/c`），
所以三套索引可以直接复用同一个下标，不需要额外映射表。

**长度校验**（宁可弃用通道也不能错位）：

```python
V, F, UV, NRM = parse_obj(txt)
if len(UV) != len(V):  UV = None
if len(NRM) != len(V): NRM = None
```

**法线必须用逆转置矩阵**（含非等比缩放时直接乘法线会歪）：

```python
N_mat = np.linalg.inv(M[:3, :3]).T
Nt = N @ N_mat.T
Nt /= np.linalg.norm(Nt, axis=1, keepdims=True)   # 别忘了归一化
```

**负缩放要翻面**：`det(M[:3,:3]) < 0` 表示含镜像（Unity 常用 `scale.x = -1` 复制
左右件），此时三角形绕序需对调 `(a, c, b)`，否则法线朝内。

---

## 10. ★★ 坑 8 — 手性：世界矩阵必须做 `S·W·S` 换算（本轮最大 bug）

### 现象

用 `V' = W @ V` 直接组装，全库 **9610 个部件实例里 5900 个（61.4%）位置/姿态错误**；
449 个型号中 **377 个**属于「部分部件错位」（有害），只有 7 个是「整机纯镜像」（无害）。
典型：`IFCX260 85/95`、`Coleopter_Helicopter 66/66`、`Zeus 55/67`。

### 原理

`export_mesh_obj` 写顶点时做了 x 取反（左手系 Unity → 右手系 OBJ/glTF）：

```
p_obj = S @ p_unity,     S = diag(-1, 1, 1)
```

设 Unity 世界变换为 W，则 Unity 世界坐标 `w_unity = W @ p_unity`。
输出文件里同一个物理点必须是**导出器风格**的世界坐标：

```
w_obj = S @ w_unity = S @ W @ p_unity = S @ W @ S @ p_obj
```

→ **`M = S @ W @ S`，而不是 `W`。**

```python
S_CHIRALITY = np.diag([-1.0, 1.0, 1.0, 1.0])
def apply_chirality(W): return S_CHIRALITY @ W @ S_CHIRALITY
```

**直觉**：`S·R·S` 会把旋转矩阵第 0 行与第 0 列取反，于是

| 变换 | 是否受影响 |
|------|-----------|
| 绕 **X** 轴旋转 | 不变（`S·Rx·S = Rx`） |
| 绕 **Y** 轴旋转 | **角度反号** |
| 绕 **Z** 轴旋转 | **角度反号** |
| 沿 **X** 平移 | **符号反转** |

所以只影响「带绕 Y/Z 旋转」或「带 x 偏移」的部件。实测有网格的 GO 里
**10482 / 35673（29%）带非单位旋转**，其中就包括 `Turret`（炮塔）这类关键件。

> ⚠️ 常见的错误自检「左右对称件 cx 之和 ≈ 0」**抓不到这个 bug** —— 整体镜像后
> 对称件依然对称。`A14-B` 的 `Eleron_L01/R01` 在同错误方案下和依然是 `0.0000`。

### ★ 判定手性的唯一硬判据：部件名的 L/R 语义

不要靠感觉，也不要靠「哪个看起来顺眼」。用**命名语义 + 右手系几何约定**：

```
Unity 是左手系：船头/机头 = +z、up = +y   →   右舷(Starboard) = +x
导出器写顶点时做了 x 取反  p_obj = S · p_unity
   →  输出文件（右手系 OBJ/glTF）里  右舷 = −x，左舷(Port) = +x
几何等价校验：右手系中  right = forward × up = (0,0,1) × (0,1,0) = (−1,0,0)
```

即 **`+x` = 左舷（Port / L），`−x` = 右舷（Starboard / R）**，所以名字带 `_R_` 的部件必须 `x < 0`。

> ⚠️ **别用这句来解释**：「观察者面向机头时 `+x` 落在其左侧」——
> 面向机头时观察者的右手方向是 `+x`，而载具左舷（也是 `+x`）会落在观察者**右侧**。
> 这句话**方向说反了**。虽然最终结论 `_R_ → x<0` 恰好是对的，
> 但用它当理由，遇到镜像/取反场景就会推反。**用上面那条 Unity→导出 的取反链。**

拿实测数据一对就出结果：

```
ZeusLauncher_Turret_R_01    W=(+2.170, 1.022, 1.710)    S=(−2.170, 1.022, 1.710)   ← 只有 S 满足 R→x<0
ZeusLauncher_Turret_L_01    W=(−2.170, 1.022, 1.710)    S=(+2.170, 1.022, 1.710)
```

**全量复核**（`scripts/verify_chirality.py`，449 个 GLB 全跑）：

| 指标 | 数值 |
|---|---|
| 有判别力的左右部件实例（\|x\| ≥ 0.05） | 2538 |
| 符号正确 | **2495（98.31%）** |
| 符号错误 | 43（1.69%） |
| 型号级 全对 / 有错 | 434 / 15 |

取反方案的一致率只有 **1.69%** —— 这就是该判据的判别力。
剩余 43 处是源资产自身 L/R 命名与全局相反（成对镜像偏移、内部自洽），非导出错误。

带 `_R_` 的部件**必须**在 `x < 0` → **只有 `S·W·S` 满足**，与数学推导一致。

**为什么不能只靠几何自洽性检验**：镜像对左右对称的载具是不可区分的（A-10 镜像后
还是一架 A-10），`sum(cx)≈0`、包围盒尺寸、三角形绕序在全域同变换下都不变。
**必须引入语义锚点（L/R 命名、舷号、非对称结构）。**

### 实测影响

- 载具部件**几乎没有 x 偏移**（全部建在中轴线上，扫描 467 个根只有 15 个有非零 x，
  且全是场景物体）→ 差异**只来自旋转**，不是位置整体错位
- 所以两个方案的包围盒**尺寸完全相同**，光看 bbox 发现不了
- 载具长轴恒为 Z（`F22: X=2.71 Y=0.82 Z=3.60`、`Yamato: 6.14 / 7.67 / 38.55`）

---

## 11. 材质与贴图：走引用链，不要猜文件名

### 坑 9 — 按文件名匹配贴图会静默丢图

载具贴图命名存在大量变体，纯字符串匹配覆盖率只有 70~80%：

```
Osprey      -> Osprey_Remaster_A.png
Lynx        -> SuperLynx_A.png
BlueShark   -> DCNS_Blue_Shark_A.png
A14-B       -> A14_B_*.png        H-18 -> H18  /  TU95MS -> Tu-95MS
```

**正解：提取真实的渲染引用链**，这是权威答案：

```
MeshRenderer / SkinnedMeshRenderer
    m_GameObject  -> gameobject_id
    m_Materials[] -> material_id
Material
    m_SavedProperties.m_TexEnvs -> [(slot_name, UnityTexEnv)]
    UnityTexEnv.m_Texture       -> texture2d_id
```

实测规模（同 APK）：`MeshRenderer 66753` / `SkinnedMeshRenderer 580` /
`Material 2152`（有贴图槽 1775）/ 有材质的 GameObject `35697`。

**同一次遍历顺手把混合状态也抓下来**（透明渲染要用，见 §13）：

```python
# Material.m_SavedProperties.m_Floats -> {_Mode, _SrcBlend, _DstBlend, _ZWrite, ...}
# Material.m_CustomRenderQueue
mat_blend[obj.path_id] = (mode, src, dst, zwrite, render_queue)
```

`_materials.pkl` 结构：
```
renderer_mats : {gameobject_id: [material_id, ...]}
mat_slots     : {material_id: {slot_name: texture2d_id}}
mat_name      : {material_id: material_name}
tex_name      : {texture2d_id: texture_name}
mat_blend     : {material_id: (mode, src, dst, zwrite, render_queue)}
```

**槽位名与后缀的映射**（注意这个游戏用的是自定义变体）：

| Unity 槽位 | 用途 | 出现次数 |
|-----------|------|---------|
| `_MainTex` | A (Albedo) | 2061 |
| `_BumpMap` | N (Normal) | 1738 |
| `_MetallicGlossMap` | MGC | 1723 |
| `_EmissiveTex` | EM | 233 |
| `_AmbientOcclusion` | AO | 63 |
| `_DamageTex` | 损伤贴图（静态渲染不用） | 1602 |

> 自发光槽叫 **`_EmissiveTex`**，不是 Unity 默认的 `_EmissionMap`。

### MGC 是 Unity 打包，必须重打包才能给 glTF

```
实测通道均值:  R≈5~57(低)   G≈95~141(中)   B≈95~200   A≈21~23
判定:          R = Metallic    G = Gloss(Smoothness)     ← MGC = Metallic-Gloss-Color

glTF 的 metallicRoughness 要求:  G = Roughness, B = Metallic
转换:  out.R = 255          (AO 占位留白)
       out.G = 255 - MGC.G  (Roughness = 1 - Smoothness)
       out.B = MGC.R        (Metallic)
```

### 坑 10 — UV 的 V 轴方向（容易被忽略但一眼可见）

Unity 的 UV 原点在**左下**，glTF 在**左上**：

```python
if flipv: uv[:, 1] = 1.0 - uv[:, 1]
```

用软件渲染器对比两种约定即可判定（见 `render_preview.py`）：
正确版本涂装/面板线连续；错误版本机身出现异常色块、图案错位。

### 无贴图型号的兜底

不要给纯白（白模感）。给中性灰 + 常数粗糙度：

```python
baseColorFactor = [150, 155, 160, 255]
metallicFactor, roughnessFactor = 0.25, 0.62
```

### 实测材质覆盖率

| 型号 | 部件 | 带 UV | 带贴图 |
|------|------|-------|--------|
| A10 | 37 | 37 | 35 |
| A129CBT | 19 | 19 | 18 |
| A14-B | 32 | 32 | 31 |

部件级覆盖 **95%+**。贴图基准目录用 `_tex_cache`（按 tex_id 命名，跨型号复用）。

### GLB 内嵌贴图

```python
kw['visual'] = trimesh.visual.TextureVisuals(uv=U2, material=mat)
# mat = trimesh.visual.material.PBRMaterial(
#     baseColorTexture=..., normalTexture=...,
#     metallicRoughnessTexture=..., emissiveTexture=...)
```

同一贴图组合的部件**共用同一 material 对象**（按 `tuple(sorted(texs.items()))` 缓存），
trimesh 导出时会把纹理去重。

---

## 12. 软件渲染器（无头环境必备）

本机没有可用的 OpenGL/pyglet，验证只能自己写。纯 numpy 光栅化 + z-buffer +
重心坐标插值 + 纹理采样，约 150 行（`scripts/render_preview.py`）。

用途：
- 验证 UV 是否正确绑定（`vt` 数量对但映射错位时看不出来，渲染一眼就看出来）
- 验证 V 轴约定
- 验证手性方案（配合 L/R 语义）
- 给用户出对比图

**四个易错点**（前两个会 IndexError，后两个会**把结论带反**且看不出来）：

1. 三角形光栅化时，重心坐标公式里用的必须是**三角形的三个局部顶点**，
   不要误用全局顶点索引去查长度为 3 的数组（`ys[b]` 而非 `ys[1]` 会 IndexError）
2. UV 是按**几何块**存的局部数组，必须用「三角形 → 几何块」映射 +
   `a - GSTART[blk]` 换算成块内索引
3. ★ **深度测试方向**：相机在 `−fwd` 侧，屏幕深度 `z = fwd·p`，
   **越大越远** → 必须取**最小**者胜出（`z < zsub`，`zbuf` 初值 `+1e18`）。
   写成 `z > zsub` 会一律渲染**背面**。船体/机身是闭合体，剪影完全一样，
   **极易蒙混过关** —— 只有看俯视图才会暴露：看到的是**船底红漆**而不是甲板。
4. ★ **屏幕右方向**必须是 `r = cross(fwd, up)`（观察者的右手边）。
   写成 `cross(up, fwd)` 得到的是**左手边** → 整幅图**左右镜像**。
   一旦镜像，就**不能再**用它验证 `_L / _R` 部件语义（见 §10 坑 8 的唯一硬判据）。

修正后 `ls` 视图与 `top` 视图都应立刻"正过来"：战舰俯视能看到甲板 + 炮塔 +
上层建筑，舷侧能看到灰色干舷 + 水下红漆。

## 13. ★ 坑 11 — 特效卡片不设 `alphaMode`，会糊成一整块实心盘

**症状**：`Ka-52M` / `Mi-28NM` 渲染出来是一个**白色菱形 + 黑色十字**，
完全看不到直升机；在 Blender 里则是**一整块不透明白盘盖住整个机身**。

**原因**：直升机 / 螺旋桨飞机带 `*_Blur` 部件（旋翼动态模糊盘，内容实测为
**4 顶点 / 2 三角形**的四边形）和 `*_alpha` 部件（升力扇光晕、雷达图案叠加）。
它们的贴图 alpha 均值只有 **23/255**（99.2% 的像素 alpha<200）= 半透明，
但 glTF 材质默认 `alphaMode = OPAQUE` → 退出实心盘。

**⛔ 绝对不能反过来"凡是有 alpha 通道就设 BLEND"**：

| 事实 | 数值 |
|---|---|
| 贴图缓存总量 | 1849 张 |
| 带 RGBA 通道 | **1293 张** |
| 其中大量 alpha 全 0 | 如 `28.png` 1024²，100% 像素 alpha<200 |

这些 alpha 是 `DXT5 / ETC2_RGBA` 打包遗留的**垃圾值**（不透明材质用不到），
一刀切判透明会**把船体渲成半透明**。

**正确判据：以材质的混合状态为准，贴图 alpha 只做"二次确认"**

先从 `Material.m_SavedProperties.m_Floats` 取 4 个混合参数，外加 `m_CustomRenderQueue`：

| 参数 | 不透明态 | 透明态 |
|---|---|---|
| `_Mode` | 0 | 2 (Fade) / 3 (Transparent)，1 = Cutout |
| `_SrcBlend` / `_DstBlend` | 1 / 0 | 5 / 10（SrcAlpha / OneMinusSrcAlpha） |
| `_ZWrite` | 1 | 0 |
| `m_CustomRenderQueue` | −1（用默认） | ≥ 3000 |

> ⚠️ `m_ShaderKeywords` 在本作**全是空串**，不能当判据。
> 本作实测分布：`_Mode {0:2120, 2:10, 3:14, 4:8}`、
> `RenderQueue {−1:1990, ≥3000:71, 500~2999:91}`、真正声明透明的材质 **35 个**。

判定规则（按优先级）：

```
材质 _Mode == 1（Cutout） 且 贴图有 0.5%~99.5% 像素低于阈值  -> MASK + alphaCutoff 0.5
材质声明透明（上表任一）  且 贴图确实有透明像素               -> BLEND
部件顶点数 <= 8           且 贴图 >50% 像素透明（卡片型平面） -> BLEND
其余                                                          -> OPAQUE
```

"贴图确实有透明像素"这一步是关键安全阀：材质声明了 Fade 但贴图全不透明时，
BLEND 在渲染器里等价于 OPAQUE，无害；反之**材质不透明却强判 BLEND**才会坏事。

实测结果：449 型号里只有 **27 个部件**命中 `BLEND`（17 个 `*_Blur` + 10 个 `*_alpha`），
影响面极小但**视觉上是致命的**（挡整个机身）。

**验证渲染器也要跟着改**：BLEND 块退化为 **alpha 裁剪**（`alpha<128` 既不写颜色
也不写深度），这样能"看穿"模糊盘直接检查机体，而不必在验证工具里实现真正的透明排序。

**顺带一提**：`Rotor_Blur` 不要因为"看起来像特效"就塞进黑名单删掉。
它和已剔除的 `JetFlame` / `SmokeTrail` 不同 —— 后两者是**独立特效物体**，
前者是**载具本体的一部分**，删了就丢数据。正确做法是留几何 + 标透明。
