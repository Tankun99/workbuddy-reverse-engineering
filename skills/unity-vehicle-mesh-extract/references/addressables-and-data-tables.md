# Addressables catalog 破解 + 数值属性参数表（ScriptableObject 数据）提取

> 适用：Unity IL2CPP + Addressables 手游，需要**定位并导出数值配置 / 运行时预制体 / UI 资源**。
> 本作实测：Modern Warships 0.108.0（Unity 2022.3.69f1）。

## 0. 一句话结论

数值表**不是** `.asset` 独立文件、**不是** JSON/CSV，而是
**`data.unity3d` 主包里的 MonoBehaviour 形态 ScriptableObject**；
Catalog 地址形如 `Data/UnitData/<名>`。**类名可拿（MonoScript 自带），字段名拿不到（metadata 加密），
但数值字节本身完整可读。**

---

## 1. 先破解 Addressables catalog（拿到全量地址 → bundle）

`catalog.json`（`assets/aa/catalog.json`）里三个字段是 **base64 编码的二进制**：

| 字段 | 内容 |
|---|---|
| `m_KeyDataString` | key 表 |
| `m_BucketDataString` | bucket 表 |
| `m_EntryDataString` | entry 表 |
| `m_InternalIds` | 25184 条 = bundle 路径 + 资产路径 |
| `m_InternalIdPrefixes` | 本作为空数组 |

### 二进制布局（Addressables 1.x `ContentCatalogData.WriteCompact`）

```
KeyDataString:      i32 count; 每条: u8 keyType + payload
                    keyType 0=string(i32 len+utf8) 1=uint32 2=int32 3=Hash128(16B) 4=Type
BucketDataString:   i32 count; 每条: i32 keyOffset, i32 entryCount, entryCount × i32 entryIndex
EntryDataString:    i32 count; 每条 7 × i32:
                    [0] internalIdIndex  [1] providerIndex  [2] dependencyKeyOffset
                    [3] dependencyHash   [4] dataIndex      [5] primaryKeyOffset
                    [6] resourceTypeIndex
```

### ⚠️ 两个必踩的坑

1. **key 必须按偏移直读，不要顺序扫描。** 顺序扫描遇到 keyType=4（Type）会因长度编码歧义漂移，
   本作实测卡死在 38869/47093。正解：`bucket[i].keyOffset` 直接指向 KeyDataString 内的偏移，
   对每个 offset 单独 `read_key(off)`。
2. **打印 internalId 时别只取末段**。`Data/AI/LAV` 的真实 internalId 是
   `Assets/Addressables/Content/Data/AI/LAV.asset`，`v.split('/')[-1]` 会让你误判成独立短名。

产物：`地址 → internalId`（本作 88748 条）。

### bundle 命名规律（定位文件用）

```
contentseparated_assets_<资产路径，/ 换 _ 且小写>_<hash>.bundle
例： Assets/Addressables/Content/Effects/Camoskins/p_vfx_camo_astrolabe.prefab
 →  contentseparated_assets_assets_addressables_content_effects_camoskins_p_vfx_camo_astrolabe.prefab_48....bundle
```
**注意**：`Data/*Data/*` 这类主包资产**不生成** bundle —— 别在 bundle 名里找 `unitdata`，
它们在 `assets/bin/Data/data.unity3d`。

---

## 2. MonoBehaviour 头部布局（★ 核心结论）

typetree 不可用时（IL2CPP 必然如此），手写解析：

```
+0   PPtr<GameObject> m_GameObject   (12B = i32 fileID + i64 pathID，资产恒为 0)
+12  UInt8  m_Enabled + 3B pad
+16  PPtr<MonoScript> m_Script       (12B = i32 fileID + i64 pathID)
+28  string m_Name                   (i32 len + utf8, 4B 对齐)  ← 就是资产名
payload = raw[(28 + 4 + len(m_Name) + pad4):]
```

**★ player build 不序列化 `m_EditorClassIdentifier`**（编辑器专用字段）。
多读 4 字节会：要么把 payload 首字段的首 4 字节吃掉（静默错位），
要么读出垃圾长度直接拒载（本作因此丢 784/9707 个对象，CameraPreset 364、WaterRenderSettings 52…）。

**MonoScript 布局**（同样可手读）：`m_ClassName / m_Namespace / m_AssemblyName` 三段 string 在文件头，
`obj.read()` 直接可用 → **类名不需要 metadata**。本作 10139 个 MonoScript。

### 验证方法（自检，别靠猜）

```python
fid, pid = struct.unpack_from('<iq', raw, 16)
assert pid in monoscript_path_ids     # 6/6 命中即布局正确
```

---

## 3. 建立「类名 + 资产名 → path_id」索引

一次性遍历 `env.objects`（1.78GB 仅需 ~15s）：

```python
for obj in env.objects:               # UnityPy
    t = obj.type.name
    if t == 'MonoScript':  SCR[obj.path_id] = ms.m_ClassName
    elif t == 'MonoBehaviour':
        raw = obj.get_raw_data()
        sl = struct.unpack_from('<i', raw, 28)[0]      # m_Name len
        name = raw[32:32+sl].decode()
        cls  = SCR.get(struct.unpack_from('<iq', raw, 16)[1])
```

本作 435889 个 MonoBehaviour 中**只有 9707 个具名**（其余是挂在预制体上的组件）。

### 与 catalog 对账（自检，必须 100%）

把 catalog 的 `Data/UnitData/*` 名字集合与索引里的名字比对。
本作实测：UnitData 530/530、WeaponData 1671/1671、SubSystemData 1926/1926、ProjectileData 1696/1696 —— 全命中。

### 类 ↔ Catalog 目录对应（本作）

| Catalog 目录 | 脚本类 | 数量 |
|---|---|---|
| `Data/UnitData` | `Units.ShipData` + `Units.SubSystemAircraftData` | 272 + 258 |
| `Data/WeaponData` | `Units.WeaponData` + `Units.TurretData` | 1671 + 1649 |
| `Data/ProjectileData` | `Weapons.ProjectileData` + `Weapons.CruiseMissileData` | 1025 + 647 |
| `Data/CamouflagesData` | `.CamouflagesData` | 441 |
| `Data/OfferData` | `Managers.OfferData` | 1619 |
| `CameraPresets` | `Units.CameraPreset` + `Units.FighterCameraPreset` | 369 + 171 |
| `Data/MapData` / `WaterRenderSettings` | `Maps.MapData` / `Water.WaterRenderSettings` | 60 / 52 |

---

## 4. 字段名为什么拿不到（诚实边界）

| 尝试 | 结果 |
|---|---|
| `UnityPy read_typetree()` | **全失败**（本作 9708/9708）：IL2CPP 无 metadata 无 typetree |
| `global-metadata.dat` 明文区搜字段名 | **搜不到**（`reloadTime`/`hitPoints`/`m_Damage` 均 0 命中）；明文区只有字符串字面量 + 枚举成员 |
| `libil2cpp.so` 符号 | **0**：release build 不保留 `WeaponData`/`get_Damage` 等符号 |

→ **能拿：类名、资产名、原始数值字节、对外显示名字符串。**
→ **拿不到：字段名 → 字段的映射。**

payload 内容实测（`Units.ShipData/Zumwalt`）：
```
+0  string "Zumwalt"                 （短名/id）
+12 string "USS Zumwalt (DDG-1000)"  （对外全名）
+..  int32 计数 + ushort[]（疑为反作弊混淆，参照 metadata 里的 WeaponDataHash/ByteProtector 字串）
+..  string 舰种串 "DestroyerT3_2"
+..  float 数值区（27.35 / 3.656 / 6.241 …）
```
`Units.CameraPreset/07X` 开头：`1.5, 0.6, 0.35, 0.4, 0.3, 1.0, 14.0, 30.0, 0.0, 6.0`（相机参数，一眼可读）

### 要字段名的两条路

1. **Frida 动态 dump（推荐）**：hook `il2cpp_class_get_fields` / `il2cpp_field_get_offset` /
   `il2cpp_field_get_type`，一次拿全字段名+偏移+类型 → 配合导出的 `.bin` 完整解码。
2. **静态啃 `libil2cpp.so`**：定位 `g_MetadataRegistration` → `fieldOffsets` 数组
   （每类字段偏移+尺寸，拿不到名字但能配数值）。

---

## 5. 不要走的弯路

- ❌ 在 bundle 名里搜 `unitdata` / `weapondata` —— 主包资产不生成 bundle
- ❌ 指望 TextAsset 里有 JSON 数值表 —— 本作仅 63 个（本地化/日志/设备分级）
- ❌ 用 `m_Enabled` 之后直接 4 字节对齐就当 payload —— 会差一个 `m_EditorClassIdentifier`
- ❌ 贪心 token 扫描器猜字段流（字符串/u16数组/float 混合）—— 会在第一个变长字段后全部错位
- ✅ 正解：先拿 MonoScript 类名 → 按 (类,资产名) 索引 → 与 catalog 对账 → 导出 payload + hexdump
