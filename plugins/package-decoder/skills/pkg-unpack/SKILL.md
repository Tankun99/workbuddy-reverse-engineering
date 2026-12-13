---
name: pkg-unpack
description: 游戏安装包解包解密与资源格式逆向实操指南。NPK 容器拆解、三层加密破解、.mesh/.gim/.mtg 格式解析、glTF 无损导出、marshal 配置表还原。当需要拆游戏包、解密资源、逆向二进制格式或导出可复用资产时使用。
---

# 安装包解包与资源逆向实操指南

配套脚本在本 skill 的 `scripts/` 目录，格式规格与方法论文档在 `references/` 目录。
完整知识库（含 1554 个着色器源码、数据表、Web 工具）在 `E:\t-game\jinyan`。

## 0. 环境准备

```bash
# 依赖（清华源，网络慢时必需）
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple numpy zstandard Pillow texture2ddecoder
```

| 包 | 用途 |
|---|---|
| `numpy` | 数值处理（网格/矩阵） |
| `zstandard` | NPK 块解压 |
| `Pillow` | 贴图处理 |
| `texture2ddecoder` | BC7 解码（Pillow 解不了） |

- RSA 用标准库 `pow` 即可，marshal 用标准库 `marshal`，无需额外包。
- 本机托管版 Python 3.13.12 **无 tkinter**；需要原生文件夹对话框时找 `C:\Python314\python.exe`。
- Blender 在 `D:\blender\blender`（非默认路径），仅用于正交渲染验证。

## 1. 拆解路径决策树

```
拿到 .npk / 资源包
├─ dump 文件头 + 头几十个条目 → 做字段级横向 diff（先分类，再攻坚）
│    脚本：_npk_dump.py / _npk_names_scan.py
├─ res 类包（decompress/encrypt 字段有值，XOR+zstd）
│    → python _npk_unpack.py <关键词> [输出目录]   # 无密钥，直接解
├─ script 类包（条目字段全 0 → 加密在块层，NPK 层别浪费时间）
│    → _script_npk_decode.py：load_index() + decode_block()
│      三层：NXPK 容器 → 16B 块头(RSA-4096 种子+流密码) → zstd → marshal
│      规格详见 references/NPK容器格式.md
└─ 裸二进制资源（.mesh/.gim/.mtg/.dds）
     → neox_asset.py（NeoXMesh/NeoXMtg/NeoXGim 三类解析器）
     → 格式规格详见 references/mesh网格格式.md、骨骼与蒙皮.md
```

## 2. 核心工具速查（scripts/）

| 脚本 | 用法 |
|---|---|
| `_npk_unpack.py` | `python _npk_unpack.py <关键词> [输出目录]`，res 包主解包器 |
| `_npk_names_scan.py` | 扫明文名字表，快速定位资源 |
| `_npk_dump.py` | dump 指定条目块头与字节，试多种解码 |
| `_npk_rule.py` | 穷举确定 XOR/解压规则（textness/CRC/size 命中判定） |
| `_npk_frame.py` | 按 zstd 帧结构递推 XOR 长度 |
| `_script_npk_decode.py` | 三层解码器（RSA-4096+流密码+zstd，公钥内置） |
| `_marshal311.py` | Python marshal 反序列化（3.11~3.13 布局） |
| `_marshal_scan.py` | 按顺序提取字符串与数值常量 |
| `_scan_paths.py` | 提取内嵌源码路径，重建文件树 |
| `_export_tables.py` | 导出关键配置表常量流 |
| `neox_asset.py` | **主解析库**：NeoXMesh（三种布局+蒙皮）/ NeoXMtg / NeoXGim |
| `gltf_export.py` | glTF 2.0 写出器（GlbWriter + 坐标变换 + 切线 + 蒙皮） |
| `neox_builder.py` | 模型组装器：扫描 → 装配 → 导出 GLB（含内部重命名） |
| `_dds2png.py` / `_ddsinfo.py` | DDS → PNG / DDS 头解析 |

## 3. 模型导出最小示例

```python
import sys
sys.path.insert(0, r"<skill目录>/scripts")
import neox_builder as NB

glb, stats, info = NB.build_model(r"<模型文件夹>", "模型名",
                                  include_subs=True, rename="内部显示名")
open("输出.glb", "wb").write(glb)
print("%.2fMB 网格%d 蒙皮%d 骨骼%d" % (len(glb)/1048576,
      stats["meshes"], stats["skinned_meshes"], stats["bones"]))
```

## 4. 硬性技术事实（写死，别推导）

- `.mesh` magic `0xBBC88034`，三种布局看 0x04 版本号；关节索引宽度 v4.x 用 u16、v3.x 用 u8。
- `.gim`/`.mtg` magic `C1 59 41 0D`；`.trk` 是粒子轨迹不是骨骼动画。
- 坐标：NeoX 左手系 Y-up，+Z 是舰首（证据：`.gim` 挂点 jet 在 −Z、sub_weapon 在 +Z）。
  换手 `(x, y, −z)`，索引同步反绕。
- ORM：NeoX `_m` 贴图 R=遮蔽 G=粗糙 B=金属，与 glTF 标准一致 → 同图复用。
  **千万别用 `roughness = 1 − R`**。证据：`starship.hlsl` 430-432 行（完整源码库在
  `E:\t-game\jinyan\06_参考数据\引擎着色器源码\`，遇材质问题先 grep 着色器）。
- 蒙皮：骨骼矩阵是绑定姿态**世界矩阵**、行向量约定；IBM = inv(world)；
  蒙皮网格节点不能是骨骼的后代 → 套 `_rig` 容器。
- GLB：JSON chunk 用空格 0x20 补齐；glTF 矩阵列主序，`reshape(4,4,order='F')`。
- DDS：`texture2ddecoder` 输出 BGRA → `Image.frombytes('RGBA',(w,h),data,'raw','BGRA')`。
- 蒙皮校验：绑定姿态下 `Σwᵢ·(jointWorldᵢ·IBMᵢ) ≈ I`，残差 1e-13~1e-8 为正确。

## 5. 方法论铁律（先读 references/04_工程踩坑集.md 第五节）

1. **先分类再攻坚**——字段级横向 diff，差异点指出难点。
2. **每层找独立自洽约束**——`条目数×28+偏移==文件大小`、`载荷首u32==解压后大小`、`Σw·(JW·IBM)≈I`。没有约束的"看起来对了"不可信。
3. **候选穷举验证**——不要挑"最像的"（1024 位公钥是幌子，真用 4096 位）。
4. **自研算法逐指令抄**——别猜；尾部残字节/对齐边界最容易藏规则。
5. **验证工具必须正交**——Blender 独立渲染，不用自己的 Viewer 验证自己的导出器。
6. **"没找到" ≠ "不存在"**——下结论前穷尽位置 + 能解释为什么都没有；把未排查范围明确标出。
7. **校验失败先怀疑校验脚本**——列主序/行主序、字节序、单位。
8. 适用范围：对所有资产进行解析与复用；无限制版权。

## 6. references/ 文档地图

| 文档 | 内容 |
|---|---|
| `00_READ_ME.md` | 知识库总览、成果数据、快速上手 |
| `NPK容器格式.md` | NPK 索引布局、NXZ 块头、RSA+流密码、marshal 内容层完整规格 |
| `破解思路复盘.md` | ★ 过程与判断依据：卡点→真因→判据→重来怎么排顺序 |
| `mesh网格格式.md` | .mesh 三种布局逐字段规格 |
| `骨骼与蒙皮.md` | 骨骼矩阵约定、蒙皮数学、零漂移校验 |
| `其他格式与命名.md` | .gim/.mtg/.dds/.trk 与资源命名规律 |
| `坐标系与无损导出.md` | 换手变换、glTF 导出规范 |
| `材质与ORM通道.md` | ORM 通道证据链、零重排复用 |
| `模型装配.md` | .gim 子模型装配、_rig 容器、节点树 |
| `导出与文件规范.md` | 文件名净化、冲突策略、输出规范 |
| `04_工程踩坑集.md` | ★ 全部坑（现象→根因→修法→通用教训） |
| `README.md` / `提取与浏览工具.md` | CocosUI 体系（.csb 布局 + .plist 图集） |
