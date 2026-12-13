# 材质与 ORM 通道 —— 一个价值极高的"免费"发现

> 这一节的核心结论，是靠**读引擎自己的着色器源码**得到的，
> 而不是靠反复试错。方法本身比结论更值得记住。

---

## 一、结论：NeoX 的 ORM 与 glTF 标准**完全一致**

```
NeoX  _m 贴图：  R = Occlusion(遮蔽)   G = Roughness(粗糙)   B = Metalness(金属)
glTF 标准：      metallicRoughnessTexture  → G = Roughness, B = Metalness
                 occlusionTexture          → R = Occlusion
```

**两者排布一模一样**。所以同一张贴图可以：

```
_m 贴图 ──┬──> metallicRoughnessTexture  (读 G/B)
          └──> occlusionTexture          (读 R)
```

**零通道重排、零像素重编码** —— 这正是"无损导出"成立的关键之一。

```python
if orm_tex is not None:
    pbr["metallicRoughnessTexture"] = {"index": orm_tex, "texCoord": 0}
    mat["occlusionTexture"] = {"index": orm_tex, "texCoord": 0, "strength": 1.0}
    # 注意是同一张图的同一个 texture 索引，不是复制两份
```

---

## 二、为什么这个发现重要（之前的做法错在哪）

早期实现用的是**猜**：

```python
roughness = 1 - R      # ✗ 错误
metallic  = G          # ✗ 错误
```

这个猜法看起来"有道理"（很多引擎的粗糙度图确实是反着存的），
但在这个游戏上是**彻底错的**，症状是：

- 模型发暗、没有金属感
- 高光位置不对
- 整体像"蒙了一层灰"

**为什么会猜错**：把"常见的做法"当成了"这个引擎的做法"。
不同引擎的打包方式差异很大，没有任何理由假设一致。

---

## 三、★ 正确做法：去读引擎自己的代码

这个游戏客户端里**带着着色器源码**：`shader/starship/starship.hlsl`。

原文（可直接搜到）：

```hlsl
float4 ORMColor = ORM_Texture.Sample(WorstSampler, BaseUV.ORM);
Parameter.Occlusion = ORMColor.x;   // R = 环境光遮蔽
Parameter.Roughness = ORMColor.y;   // G = 粗糙度
Parameter.Metalness = ORMColor.z;   // B = 金属度
```

**三行注释就解决了几小时的试错。**

### 怎么想到去找的

思路链条：
1. 客户端是 Unity/自研引擎 → 引擎的着色器必须以某种形式存在于包里
2. 解包 `res_*.npk` 时确实看到过 `shader/` 目录
3. 直接在解出的文件里 grep `ORM` / `Roughness` → 命中

### 这个方法的普适性

**任何自研引擎，只要客户端带着色器（`.hlsl` / `.glsl` / `.shader` / `.nfx`），
就优先去读它**，而不是靠渲染结果反推。理由：

| 读源码 | 靠渲染反推 |
|---|---|
| 语义明确，一次到位 | 需要多次假设-验证循环 |
| 能处理"反直觉"的排布 | 只能猜到"常见"的排布 |
| 成本：grep 一下 | 成本：几小时试错 |

反推法唯一的优势是"源码被剥离时还能用"。只要源码在，就别反推。

---

## 四、贴图槽位的实际绑定

`.mtg` 里记录的槽位名是**声明**，实际绑定靠**命名约定**——两者不一定一致。

```python
def tex_index(slot, role):
    # 1) 优先用 .mtg 记录的路径
    p = _find_texture(dir, basename(tex_slots[slot][0]))
    # 2) 回退到命名约定 <mtg_base>_<role>
    if p is None: p = _find_texture(dir, mtg_base + "_" + role)
    # 3) 再回退 <model_name>_<role>
    if p is None: p = _find_texture(dir, name + "_" + role)
```

**为什么要有回退**：实测发现 `.mtg` 里声明的槽位有时是空的或指向不存在的文件，
而按 `_d` / `_n` / `_m` / `_e` 命名约定去找**反而都能找到**。

> ⚠️ **一个显示 bug 的教训**：
> 前端面板最初显示的是 `.mtg` 声明的槽位，导致**日志说 `d=✓ m=✓ n=✓ e=✓`
> 而面板显示"未找到"**——两边数据源不一致。
> 修正：**后端返回"实际绑定成功"的结果**，前端只显示这一份。
>
> **通用原则**：同一件事只能有一个数据源。如果有两个地方各自算一遍，
> 迟早会出现"两个都显示、但互相矛盾"的情况，而且很难查。

---

## 五、金属度/粗糙度的兜底值

当 ORM 贴图缺失时，材质参数需要有合理默认值：

```python
metallic  = 1.0 if t_orm else 0.35
roughness = 1.0 if t_orm else 0.55
```

- 有 ORM 图 → `metallicFactor = 1.0`、`roughnessFactor = 1.0`
  （让贴图完全决定；glTF 里 factor 与 texture 是**相乘**关系）
- 无 ORM 图 → 给个"半金属半粗糙"的中间值，不至于看起来像塑料或镜子

**注意 glTF 的语义**：`metallicFactor` / `roughnessFactor` 与对应贴图是
**乘法**关系，所以有贴图时 factor 应该设 1.0，而不是设成"典型值"。

---

## 六、自发光与其他通道

| 通道 | 处理 |
|---|---|
| 自发光 `_e` | 挂 `emissiveTexture`；有图时 `emissiveFactor = (1,1,1)`，无图时 `(0,0,0)` |
| 法线 `_n` | 挂 `normalTexture`；**必须配合切线**（见下） |
| `_id`（涂装） | **未接入**。属涂装系统，需要运行时按 ID 查表重着色 |
| `_skinmask` | **未接入**。同上 |

### 法线贴图与切线

法线贴图必须配合切线使用（引擎着色器里 `TBN = (tangent, binormal, normal)`）。

**NeoX 的 `.mesh` 里带切线数据**（v7.5 的流 2、v4.x/v3.x 的 `mid` 标志后那段），
**必须保留**。如果原始数据缺切线，才用 MikkTSpace 近似算法补算——
但补算的切线不等于原始值，严格来说是**有损**的。

```python
if tan is not None and len(tan) == len(P):
    T4 = np.zeros((len(tan), 4), np.float32)
    T4[:, :3] = 切线方向（同样要 (x, y, -z) 变换）
    T4[:, 3] = 1.0        # 副切线手性
    attrs["TANGENT"] = ...
```

glTF 的 `TANGENT` 是 `VEC4`，第 4 分量是**副切线方向的手性**（+1 / −1），
不是没用的填充位。

---

## 七、无损清单（哪些是真无损，哪些不是）

| 项 | 是否无损 | 说明 |
|---|---|---|
| 位置 | ✅ | snorm16 → f32 精确可逆 |
| 法线 | ✅ | 原值直存，**不重新归一化** |
| 切线 | ✅ | 原值保留，同样只做坐标变换 |
| UV1 / UV2 | ✅ | unorm16 → f32 可逆 |
| 索引 | ✅ | 原序（只做绕向反转） |
| ORM | ✅ | **同图复用，零重编码** |
| 漫反射 | ✅ | 已是 PNG，直接内嵌 |
| DDS 贴图 | ⚠️ | 需转 PNG，**这是唯一有损的一步**（BC 有损压缩的损失已存在，转 PNG 只是不追加损失） |
| 顶点标志 | ❌ | 引擎自定义位域，glTF 无对应概念，丢弃 |
| 材质数值参数 | ⚠️ | 启发式提取，未完整映射 |
| 切线（原始缺失时补算） | ⚠️ | 近似算法，不等于原始值 |

**诚实说明**：README 里写"无损导出"，准确含义是
**「几何、UV、切线、ORM/漫反射贴图零损失」**，
DDS 转 PNG 与材质数值参数这两处是有妥协的。

---

## 八、脚本

| 脚本 | 职责 |
|---|---|
| `05_工具链/tool/neox_asset.py` | `NeoXMtg` 类（材质解析） |
| `05_工具链/tool/gltf_export.py` | `add_material()`（ORM 同图复用逻辑所在） |
| `05_工具链/tool/neox_builder.py` | `get_material()`（三级回退查找 + 实际绑定记录） |
| `05_工具链/tool/_dds2png.py` | DDS → PNG |
