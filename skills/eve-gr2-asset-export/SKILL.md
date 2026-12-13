---
name: eve-gr2-asset-export
description: EVE Online（PC 端，国服 Serenity / 欧服 TQ 通用）舰船等 3D 资产提取全链路：明文 resfileindex 索引解析 → SharedCache/ResFiles 内容寻址缓存定位 → Granny2 .gr2 网格导出 OBJ（含 64 位指针补丁与半精度 UV 解码）→ DDS(BCn) 贴图转 PNG → 按 阵营/舰级 归档出 manifest；含缺失资源按索引从 CCP 官方 CDN 精确补齐（逐文件 md5 校验）。当目标是「从 EVE 客户端拿模型/贴图」「resfileindex」「ResFiles」「.gr2」「Granny」时使用。
agent_created: true
---

# EVE Online 资产提取（GR2 → OBJ/PNG）

已在本机验证过端到端产出（2026-09-29，D:\eve\export）。整套工具在 `D:\eve\_re\`。

## 数据模型（先记住这三件事）

1. **索引是明文的**：`<SharedCache>/<region>/resfileindex.txt`
   每行 `res:/路径, <2hex>/<16hex>_<md5hex>, <md5>, <size>, <cdn压缩尺寸>`。
   第 3 列 md5 == 缓存文件的 md5（原样资源，无加密）；第 5 列只是 CDN 传输尺寸。
2. **缓存是内容寻址的**：`<SharedCache>/ResFiles/<2hex>/<16hex>_<md5>`，256 个桶，
   文件即资源本体。`.dds` 以 `44 44 53 20` 开头；`.gr2` 以 Granny 魔数开头。
3. **CDN 是同一个寻址空间**：`https://resources.eveonline.com/<2hex>/<16hex>_<md5>`
   直接给原始资源，md5 与国服索引一致（国服/欧服共用内容）。缺什么补什么。

## .gr2 = RAD Granny 2.x，三个必踩的坑

| 坑 | 现象 | 修法 |
|---|---|---|
| 指针宽度 | 32 位魔数 `0xC06CDE29…` 与 64 位 `0x5E499BE5…` 并存；64 位文件根类型链只解析出 1 个成员 | DataTypeDefinition 记录跨度：32 位=32B(name@4,ref@8,width@12)；**64 位=44B(name@4,ref@12,width@20)** |
| 伪指针步长 | 大文件（区段解压 >1MB）字符串/类型名全变 member_N | 合成指针步长从 0x100000 改 0x4000000（base 0x10000000） |
| 顶点通道 | 上游只认 real32；EVE 舰船是 Position(real32×3)+Tangent(normal_uint8×4 打包帧)+TextureCoordinates0(**real16 半精度**)，无 real32 法线 | 自行按类型链解码；UV 半精度展开；法线几何重算（或解打包帧） |

另外：EVE 的 `.gr2` 里 Materials 数组常为空，材质/涂装走 spaceobjectfactory（`.black`），
贴图靠同目录后缀约定：`_a` 反照率、`_n` 法线、`_m` 遮罩、`_g` 自发光、`_r` 粗糙、`_p3` 涂装遮罩、`_lowdetail` LOD。

## 工具与命令（D:\eve\_re\）

- `gr2lib.py` — blendergranny 的 64 位类型记录补丁（stride 44）+ 伪指针 64MB 步长补丁 + 容错解压
- `eve_gr2_obj.py` — GR2→OBJ（自解码顶点流：real32 / real16 半精度 / normal_uint8）
- `eve_dds_png.py` — DDS(BC1/3/4/5/7)→PNG（Pillow）
- `eve_export_all.py` — 批量导出+manifest（支持 --contains 类别过滤、断点续跑）
- `eve_fetch_missing.py` — 按 CDN 精确补量（md5 校验，--contains 过滤）
- `eve_obj_glb.py` — OBJ+PNG → GLB（纯标准库 glTF 2.0 写出，一舰一文件，贴图内嵌）
- `glb_verify.py` / `obj_preview.py` — 独立验证（回读比对 / 正交渲染）

```bash
PY="C:/Users/tankunsh/.workbuddy/binaries/python/versions/3.13.12/python.exe"

# 1) 单文件体检（头部/区段/压缩方式/网格概要）
$PY gr2_probe.py <file.gr2>

# 2) 网格 → OBJ（默认只导主网格；--lod all 导全部 LOD；--zup 转 Z-up）
$PY eve_gr2_obj.py <file.gr2> --out <dir>

# 3) 贴图 DDS → PNG（支持 BC1/BC3/BC4/BC5/BC7(DX10)，Pillow 已装）
$PY eve_dds_png.py <file.dds|dir> --out <dir> --names <映射文件>

# 4) 全量批量：按 阵营/舰级/舰 归档 + manifest（默认跳过 lowdetail）
$PY eve_export_all.py --out D:/eve/export        # 20,194 条 ~80s

# 5) 缺失资源按索引补齐（md5 校验、可断点续传，写入独立镜像目录，不碰游戏缓存）
$PY eve_fetch_missing.py --limit 24 --workers 8   # 先小批量试速
$PY eve_fetch_missing.py                          # 全量（约 5 GB / 5h @300KB/s）

# 6) 独立验证：6 视角正交软件渲染（不要用导出器验证导出器）
$PY obj_preview.py <dir-with-obj> --size 240

# 7) 全部舰船转 GLB（一舰一文件，贴图内嵌；源=已验证的 OBJ，不再重解 GR2）
$PY eve_obj_glb.py                                  # 22 舰 ~13s -> export/glb/
$PY eve_obj_glb.py --only amarr/titan               # 只转子集
$PY glb_verify.py <ship.glb> ...                    # GLB↔OBJ 回读比对（顶点/面/包围盒/抽样坐标）
```

## 验收口径

- 逐文件 md5 对索引（下载侧自洽约束）；
- OBJ 顶点数/三角面/包围盒与游戏内尺寸自洽（舰船长度几十~上千米量级，单位约=米）；
- 正交渲染肉眼确认是舰船而不是一坨顶点；
- manifest 里明确列出 缺失/失败 明细，不把「没解出来」说成「没有」。

## 已知缺口（诚实清单）

- **BitKnit2 区段解压不完整**：`orede1_t1.gr2` 主区段 12.7 MB 只解出 3.8 MB
  （blendergranny 的 bitknit2 对 EVE 变体不兼容）。影响少数大模型。
- 打包切线帧（normal_uint8×4）未解包，法线是几何重算的；做法线贴图渲染时需补。
- 涂装/派生色（spaceobjectfactory）未还原：导出的是素模+原贴图，不是游戏里各派系涂装成品。

## 外观后处理（关键！否则是灰白模）

EVE 的 `_a` 是**灰度**细节图（颜色由 SOF 派系色板运行时叠加），`_n` 只有 RG 通道（B=0）。
直接绑原贴图 = 灰白模。后处理链 `eve_tex_post.py` 每舰生成 `__pbr/` 四件套：

- basecolor = 派系色板 × rescale(_a)；无贴图舰程序化生成板缝
- orm：G=roughness(0.62−0.34×mask)、B=metallic（mask 取 `_m`）
- normal：_n 的 RG 重建 Z，**翻转 G** 适配 glTF 的 Y+
- emissive：派系辉光色 × `_g` × 2.2

`eve_obj_glb.py` 检测到 `__pbr/` 就自动改绑 PBR 四件套，
emissiveFactor=[1,1,1] + KHR_materials_emissive_strength。
查看器 `export/viewer.html`（three.js + RoomEnvironment + ACES），本地起服务看：
`python -m http.server 8741 --bind 127.0.0.1`（在 export 目录）→ http://127.0.0.1:8741/viewer.html

## 舰船中文名（国服本地化）

模型/清单要用游戏内中文名时的数据链（全部客户端本体数据，不用外部 SDE）：

1. `bin64/typesLoader.pyd`、`graphicidsLoader.pyd` 是 **Stackless Py2.7** 扩展，py3 导入不了。
   解法：`ctypes.WinDLL(bin64/python27.dll, winmode=0x8)` 加载客户端自带的 Stackless py2
   运行时，设 `Py_NoSiteFlag=1`、`Py_IgnoreEnvironmentFlag=1`（导出的 int 变量，直接改内存），
   `Py_Initialize()` 后 `PyRun_SimpleString("execfile(r'...')")`。
2. 嵌入的 py2 **没有任何标准库**（无 site/encodings）：脚本里 `str.encode` 会抛
   "no codec search functions registered"。全部用内建 + 手写 JSON 序列化，文件写 'wb'。
3. `graphicidsLoader.pyd` 的 init 导出名是 `initgraphicIDsLoader`（大写 IDs），
   文件必须重命名为 `graphicIDsLoader.pyd`（NTFS 保大小写）再 `import graphicIDsLoader`。
4. `load()` 返回 `cfsd.dict` / `typesLoader.type` 对象，用 getattr 取字段：
   types 行有 graphicID / typeNameID / groupID；graphicids 行有 sofHullName / graphicFile。
5. 中文名：`res:/localizationfsd/localization_fsd_zh.pickle` 是 py2 protocol-0 pickle，
   py3 `pickle.loads(data, encoding='utf-8')` 直接读 → {rowID: (文本,..)}；
   types.typeNameID 即 rowID。
6. 舰体代码关联：graphicids.sofHullName 形如 `adn1_t1` → 代码 `adn1`；一个代码会挂多个
   typeID（本舰/涂装/NPC 变体），主名按过滤（蓝图/Non-interactable/♦/涂装/入侵的/
   自动开采/公民/持有者/停滞的/民用）后投票，别名全记进 manifest。

工具：`py27_host.py` + `py2_dump2.py` + `eve_name_zh.py`（D:/eve/_re/）。
