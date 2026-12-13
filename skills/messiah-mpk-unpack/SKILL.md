---
name: messiah-mpk-unpack
description: 网易 Messiah 引擎 .mpk / .mpkinfo 资源包解包（燕云十六声 / Where Winds Meet / 一梦江湖 等同引擎游戏）。当遇到 .mpk + .mpkinfo 成对出现的资源目录、需要列出条目清单、导出 blob、或判断"这里面有没有模型"时使用。含已完整逆向的 v3 容器格式规格、自洽约束校验方法、blob 类型识别表，以及 EZST/LZMA/.MESSIAH 三种内部格式的现状与解压方式。
agent_created: true
---

# 网易 Messiah 引擎 .mpk 解包

## 何时用

- 目录里有 `.mpk` + `.mpkinfo` 成对出现（尤其中文游戏客户端、PC `LocalData/Patch/**`）
- 游戏是 燕云十六声(Where Winds Meet, yysls/h72)、一梦江湖 等 **Messiah** 引擎游戏
- 需要：列条目清单 / 导出资源 / 判断包里有没有模型 / 提取贴图音频配置

**不要**把它和 NeoX 的 `.npk`（`inroot.idx` + `inroot*.wpk`）搞混——那是另一套容器，走 `neox-asset-toolchain`。

## 关键识别信号

| 信号 | 说明 |
|---|---|
| `assets/Resources.mpk` + `assets/Resources1.mpk` + `assets/Resources.mpkinfo` | 手机版典型布局（双包分片 + 单索引） |
| `assets/Engine/Config/Built.branch` / `Built.version` / `Built.key` | Messiah 引擎配置目录 |
| `assets/Engine/Content/PhysXBinaryMetaData*` | PhysX 元数据 |
| `com.netease.game.MessiahNativeActivity`（Manifest） | 确证 Messiah |
| `assets/TotalPackage/LT*.mpk` | **Lua 5.4 字节码**脚本包（`LUAL` 容器头） |

## v3 容器格式（已完整逆向并三重验证）

`.mpkinfo`：

```
偏移 0     u32  version      = 3
偏移 4     u32  entry_count
偏移 8     entry_count × 20 字节记录：
           +0   u32  hash_a      名字哈希（32bit 自定义 MurmurHash3 变体，末常数 0xFADDAF14）
           +4   u32  hash_b      次级哈希 / 目录层级索引
           +8   u32  offset  ★   blob 在所属 mpk 中的字节偏移
           +12  u32  size    ★   blob 字节数
           +16  u32  group   ★   0 → 第一个 mpk
                                 2 → 第二个 mpk（Resources1.mpk）
                                 1 → 空占位（size 恒为 0）
末尾 16 B  footer
```

**必须做三重自洽校验，任一不成立说明版本不是 v3：**

1. `8 + count × 20 + 16 == mpkinfo 文件大小`
2. `group0.size 合计 == Resources.mpk 文件大小` 且 `group2.size 合计 == Resources1.mpk 文件大小`
3. 各 group 内按 offset 排序后 `offset + size == next.offset` 应 **100% 成立、缺口 0**

> 2026-09 实测（燕云十六声 r63301）：
> count=37823；group0=21968(size=1075223164)；group2=12346(size=500717676)；group1=3509；
> 铺砖 21967/21967 与 12345/12345，缺口全 0。

## blob 类型识别表

| 魔数 | 类型 | 处理 |
|---|---|---|
| `45 5a 53 54` (`EZST`) + u32(X) | 网易资源容器 | **有两种形态，别一概而论**：①**明文**——小文件（骨骼 `.subskel`，数百字节）里 X 后面直接是二进制骨骼数据（含 `Pelvis`/`Neck`/`Bip001` 名 + IEEE-754 矩阵），X 不是 rawSize；②**压缩**——大文件（贴图，MB 级）里数据高熵，zlib/deflate/±15/lzma/xz/bz2/lz4-block/zstd/zstd-magicless/brotli 全失败。社区靠 quickbms `where_winds_meet_texture_convert_v3.bms` 转 .dds |
| `02 02 02 01` | 未压缩贴图 | 直接可用 |
| `4c 5a 4d 41` (`LZMA`) + u32(rawSize) + props(1) + dict(u32) + **raw LZMA1 流** | LZMA 块 | **可直接解**：`lzma.LZMADecompressor(format=FORMAT_RAW, filters=[{id: FILTER_LZMA1, lc/lp/pb 由 props 推, dict_size}]).decompress(blob[13:])`。props 实测恒为 `0x5d`(=lc3/lp0/pb2)。注意数据从 **offset 13** 起，不是 8 |
| `2e 4d 45 53 53 49 41 48` (`.MESSIAH`) | **模型容器** | 见 §模型 |
| `52 49 46 46` (RIFF) | 音频 | 直接可用 |
| `7b 22` / `7b 0d 0a` | JSON（剧情/玩法图 Storyline graph） | 直接可用 |
| `<` / `<?xml` | XML 配置 | 直接可用 |
| `50 4b 03 04` | ZIP 内嵌 | 按 zip 处理 |

## 模型（.MESSIAH）—— 先判断"在不在包里"

**判定没有模型的最快方法**：全量扫 `.MESSIAH` 魔数 + 顶点描述符串 `P3F_N4B_T2F` / `T4H_B4H`。
两者都为 0 或只命中极少数（且那条是 `magic + u32 count + count×u32` 的纯索引表）→ **包里没有网格**。

2026-09 实测燕云十六声手机版：1.5 GB 归档里 `.MESSIAH` **仅 1 次**，且
`12 + 13848×4 == 55404` 精确吻合 → 是索引表。结论：**角色/时装模型走分包 CDN 下载，不在 APK 内**。

网格格式（社区 reshax / wq223 & monowire 还原，**未经本机样本复验**）：

```
magic 8B ".MESSIAH" | padding 4B | data length 4B
identifier 2B (普通 0，燕云为 2) | subgrid 2B | vertex 4B | index 4B
descriptors 4 组 [u16 长度][字符串]，例 0B00 "P3F_N4B_T2F" 0700 "T4H_B4H" 0400 "None" 0400 "None"
bounding box 40B | subgrid data 16B
index data 每索引 2B | vertex data 按描述符定长
    P3F_N4B_T2F = 12B 位置 + 4B 法线 + 8B UV = 24B
    T4H_B4H     =  8B 切线 + 8B 副切线  = 16B
trailer 52B
```
已知难点：部分网格 `122 + 索引 + 顶点 + 52` 与实际文件长度对不上（约缺一半数据），原因未明。

## 拿到模型的两条路

1. **让游戏自己下**：装包 → 登录 → 进衣柜/角色创建触发下载 → adb pull 设备目录
   `Android/data/<包名>/files/` 下的 `LocalData/Patch/HD/*.mpk` 等 → 对本工具跑 `audit` 再 `extract`
2. **PC 客户端**：数据最全（燕云约 120 GB）。PC 路线靠 `Patch.mpkdb` → csv → quickbms `mpk_v3(pc).bms`

## 原生库注意

`libGame.so`（燕云手机版 150 MB）的**自定义常量字符串被加密**——搜 `.MESSIAH`/`EZST`/`P3F_N4B_T2F` 都是 0 命中，
只有库名残留（`nbs`×204、`zstd`、`lz4`、`BC7`）。**不要因为搜不到就以为格式不存在**，
要改用数据侧特征（魔数统计、铺砖约束）判定。想拿字符串得走 frida 动态。

## 工具

- 解包器：`E:\t-game\yanyun\_re\mpk_unpack.py`（audit / manifest / extract 三模式，自带铺砖自检）
- 目录约定：<资源目录> 下需有 `Resources.mpkinfo`、`Resources.mpk`、`Resources1.mpk`
  （若 mpk 数量/命名不同，改 `open_streams()` 的映射即可，group 语义不变）

---

## 分包下载协议（2026-09 实测，h72 / r63301）

APK 内**不含**模型/时装，全部走网络分包。协议线索**不在 so 里** —— `libGame.so`(150MB) 常量串被加密，
`http(s)://` 与域名 **0 命中**；真身在 `Resources.mpk` **内嵌的 31 个 `@patch/*.lua`**
（Lua 5.4 字节码，字符串常量明文）。**别在 so 里找下载地址，要去 mpk 里翻 Lua。**

### 已确证
| 项 | 值 |
|---|---|
| 清单文件名 | `md5.txt` |
| inner(国内) md5_host | `"h72." .. ".gph.netease.com"`（拼接式，非单一串） |
| outer(海外) | `update.nieapps.com` / prefix `pl` / `oversea` / `h72naxx2gb` / `review` / `-audit` / `hotfix` |
| HTTPDNS host | `dns.update.nieapps.com`，AUTH 路径 `/hdserver`，PROJECT `h72` |
| HTTPDNS 节点 IP | 滨江 `103.71.201.4`、东京 `13.248.222.62` |
| 资源路径模板 | `%s/pak%s`（`bg_pak_vault.lua`） |
| 下载器 | `bytes=%s-%s` HTTP Range 续传；UA 伪装 **`curl/7.29.0`** |
| 本地索引 | `lsqlite3`，`CREATE TABLE IF NOT EXISTS meta (key BLOB PRIMARY KEY, val ...)` |
| 校验/加密 | `mmh3`(MurmurHash3) + `md5`，另有 `XorEncrypt` |
| 游戏服务器 | `h72-ms-prod.netease.com:10400`(123.58.168.21) / `h72-ms-iosaudit.easebar.com` |

**实测唯一可用的现成接口**（HTTPDNS 节点表，无需 token）：

```bash
curl -s "https://dns.update.nieapps.com/hdserver" | base64 -d
# {"mainland":["1.95.233.187","103.71.201.4"],
#  "oversea":["34.96.71.105","13.248.222.62","76.223.88.1"]}
```

### 分包枚举（`@patch/fenbao_consts.lua`）
- 类型 `CORE` / `EXTEND` / `PRELOAD` / `NORMAL` / `LITE`
- **分区 `BAICAOYE`(百草野) / `QINGHE`(清河) / `KAIFENG`(开封) / `WAIGUAN`(外观·时装)**
- 内容 `VIDEO` / `CUTSCENE` / `WORLD` / `PVE` / `PVP`
- 状态 `DOWN` / `PAUSE` / `WAIT` / `FINISH` / `SWITCH`；等级 `LEVEL_LOW/MID/HIGH`

### 关键 Lua 模块（`Resources.mpk` 偏移 78.97M~79.04M 区段）
`@patch/`：`config_consts.lua` / `hex_downloader.lua` / `hex_httpfetcher.lua` / `fenbao_downloader.lua` /
`fenbao_loader.lua` / `fenbao_manager.lua` / `hotfix_fetcher.lua` / `httpdns.lua` / `httpdns_config.lua` /
`bg_pak_vault.lua` / `mpk_db.lua` / `simple_mpk.lua` / `orbit_downloader.lua` / `url.lua`(LuaSocket url 0.9.0)

### 未解决的卡点
清单的**确切 path/prefix** 与 **HTTPDNS 域名解析端点及参数名**无法由字符串常量推断：
`h72.gph.netease.com/md5.txt`、`{host}/pl/md5.txt`、`{host}/list/md5.txt` 全 404（OSS 响应）；
HTTPDNS `/d` 404、`/?...` 403，仅 `/hdserver` 可用。
→ 需 **Lua 5.4 字节码反编译**，或**抓一次真实请求**（PC 客户端最容易）。

### Lua 字节码速查
- 外层容器：`LUAL` + u32 count + u32 0 + 若干 `\x1bLua` chunk 顺连（一个 chunk = 一个 .lua 文件）
- chunk 头：`\x1bLua 54 01 19 93 0d 0a 1a 0a 04 08 08 78 56`（`54`=5.4；`01`=非官方 format；
  `sizeof(Instruction)=8` 是网易魔改点，**标准 unluac 会报错**）
- 提字符串：无需解析器，正则 `[\x20-\x7e]{2,}` 直接捞正文即可（常量明文）
- 用 `d.rfind(b'\x1bLua',0,pos)` / `d.find(b'\x1bLua',pos)` 定位某个模块所属 chunk

---

## ★ 真机 ADB 直读路线（2026-09 打通，**优先级高于 CDN 与模拟器**）

游戏装到真机后，**已下载资源就完整躺在外部存储里，且容器不加密**，无需模拟器、无需 CDN：

```
/sdcard/Android/data/com.netease.yyslscn/files/LocalData/Patch/     ← 实测 76 GB
├── Patch1.mpk ~ Patch150.mpk          主资源（0.2~1.2 GB/个，明文顺序拼接，无索引头）
├── Patch74000~75300 等五位数子包        细分资源（7~20 MB）
├── LT*.mpk                            34 个 Lua 脚本包（头 `LUAL`/`LuaT`）
├── Patch.mpkdb  ★★                    93.9 MB **明文 SQLite 资源索引**
├── HD/v2/                             高清库：`MANIFEST` + `index*` + `data*`（ZSTD，带字典）
├── Other/                             `model_dyeing_info.json` 等明文表
└── patch_log/                         补丁日志（含完整 CDN URL 与下载协议参数）
```

### Patch.mpkdb —— 资源坐标机（★ 最重要）

```sql
CREATE TABLE info0 (v0 INT PRIMARY KEY, v1 INT, v2 INT, v3 INT, v4 BOOL, v5 BOOL, v6 INT);
CREATE TABLE pak   (v0 INT, v1 INT, v2 INT, v3 INT, PRIMARY KEY(v0,v1));
CREATE TABLE meta  (key BLOB PRIMARY KEY, val BLOB);
```

| 列 | 语义 | 证据 |
|---|---|---|
| `v0` | **资源标识**：64 位哈希（1,450,472 条）或**明文路径**（96 条，patch 系统自身文件） | `max(v0)` 返回字符串 `'patch.repository'` —— SQLite 列类型是建议性的，务必用 `typeof(v0)` 过滤 |
| `v1` | **文件大小** | 与切片实测字节数 100% 吻合 |
| `v2` | **pak 编号 1~150** → `Patch{v2}.mpk` | distinct = 150 |
| `v3` | 第二哈希（~127 万差异值，语义未定；**不是内容 md5**） | 实测排除 md5/sha1 前 8 字节 |
| `v6` | **pak 内偏移** | max ≈ 1.24 GB，与最大 pak 尺寸吻合 |

**已字节级验证**：`('LuaText/launcher.lua', size=4275, pak=1, off=395047986)` → 读 `Patch1.mpk@395047986` 得到的正是含 `LuaT` 头与明文 chunk 名 `launcher.lua` 的 Lua 5.4 字节码。

```python
# 通用取字节（bash 沙箱不可靠；PowerShell 重定向会损坏二进制，必须走 Python subprocess）
import subprocess
ADB = r"C:\Users\<u>\AppData\Local\Microsoft\WinGet\Packages\Google.PlatformTools_*\platform-tools\adb.exe"
BASE = "/sdcard/Android/data/com.netease.yyslscn/files/LocalData/Patch"
def dd(remote, off, size, bs=4096):
    r = subprocess.run([ADB,'exec-out','dd if=%s bs=%d skip=%d count=%d 2>/dev/null'
                        % (remote, bs, off//bs, size//bs+2)], capture_output=True)
    return r.stdout[off % bs: off % bs + size]
```

### 真机 grep 极快，适合全盘普查

1.04 GB 的 pak 扫一遍仅 **2.1 s** → 76 GB 全量扫 ≈ 3 分钟。用 `grep -a -b -o -E '<pattern>'` 可拿到**文件内绝对偏移**，再用 `info0` 的 (offset,size) 边界表把偏移映射回具体资源记录。

### 服装/角色资源命名体系（明文存在于容器内）

```
逻辑名 （Other/model_dyeing_info.json，4,351 条 / hair_dye_info.json 6,170 条）
  C1/F/P/<套装>/<部件>         C1=主角 F/M=女/男 P=Player
  部件: _hat 帽 / _cloak 披风 / _pants 裤 / _tops1..5 上衣 / _underwear / _pendants 挂饰 / _kuzi 裤 / _peishi 配饰

物理路径（容器内明文，全盘扫得 2,552 条唯一 `Char/` 路径）
  Char/j_model_skel/C1/{F,M}/P/<名>.subskel        ← .subskel 991 个（主力，服装部件）
  Char/j_01_model_skel/...                          ← 另一套 skel 目录
  Char/j_model_skel/E/A/fashion/weap/...            ← fashion 时装武器
  Char/j_model_skel/C{i}/{M,F}/{阵营}/...           ← NPC/怪物
  Char/graph/*.graph                                ← 动画状态图（74）
  Char/i_01_world_anim/...skeleton                  ← 场景物件骨骼
```

### `.subskel` = **EZST 明文容器 + 骨骼数据**（已本地复验）

```
"EZST" + u32 X + 二进制骨骼数据(含 "Pelvis"/"Neck"/"Bip001 Head" + IEEE-754 矩阵)
       + 0x000000 + "0002Char/<...>.subskel"(自引用明文路径) + 尾部数据
```
典型仅 322~1183 字节 → **是骨骼/挂点定义，不是网格本体**。

> `0002` 是路径前缀字面量；结束后紧跟的字母（如 `subskelD`）是**解析噪声**，真实扩展名就是 `.subskel`。

### HD/v2 高清库

```
magic 0xDEADBEEF(efbeadde) | ver=2 | type(4=MANIFEST, 6=index/data) | blockSize=65536 | groupId | size
```
- `MANIFEST` **无需字典**即可 zstd 解压 → 解出 16.99 MB，内为 `[u16 len][name]` 序列 → **313,920 个资源名**（`AL.behavior.*`、`model_mesh_info_mobile`、`guise_model_random_replace_data`、`dyeing_datas.model_dyeing_data` 等配置表名）
- `index*` / `data*` 的 zstd 帧报 **Dictionary mismatch**，`Other/lua_zstd.dict`（本身也是 EZST 头）**不匹配** → 字典待定

---

## ★ libCommonLib.so 符号分析（未 strip，逆向资源层入口）

**`libGame.so`（157 MB）被 strip 且常量串加密**，但 **`libCommonLib.so`（3.9 MB）保留了完整 `.dynsym`（9,050 个符号）** —— 资源层 API 全在这里。

### 关键符号（`CC::` = 网易通用库）

```
CC::ResourceManager::Exist / UnZip / Download / GetResourceDir / CheckFileTree
CC::ResourceManager::EncryptedName(std::string)      ← 路径→"加密名"
CC::ResourceManager::ResourceFormatPath / UpdateList / Clear / Remove
CC::MakeMd5Value(std::string)   CC::CreateRc4(std::string, std::string)
CC::CreateRequestEncryptedData  CC::SplitString  CC::GetRandomString
```

### 已确认的实现（PLT 解析 + 反汇编）

| 函数 | 实际调用 |
|---|---|
| `ResourceManager::Exist(path)` | `access(path, 0)` —— 纯文件系统检查 |
| `CC::MakeMd5Value(str)` | `hash_md5sum(ptr,len,out)` → `strlen` → `string::assign`（**MD5 hex 字符串**） |
| `ResourceManager::EncryptedName(path)` | 找最后一个 `.` 截断扩展名 → `MakeMd5Value(主干)` → `append(扩展名部分)`；返回**字符串**，故**不是** `Patch.mpkdb` 的 64 位 `v0` |
| `CC::CreateRc4(key, data)` | `operator new(0x100)` 分配 **RC4 S-box** → key setup → `icrypt_rc4_crypt` |

### 可用的 GOT 符号（`icrypt_*` / `hash_*` 为网易自研）

```
icrypt_rc4_init / icrypt_rc4_crypt        RC4
hash_crc32 / hash_md5sum                  CRC32 / MD5
ibase64_encode / iproxy_base64            Base64
getFileMD5(string)                       文件 MD5
leveldb::Hash / leveldb::crc32c::Extend   leveldb
zlib: inflate/deflate/compress2/uncompress2/…   OpenSSL: 全套 AES/DES/RSA/…（AES_cbc/gcm/ccm/xts/wrap）
```

### 通用技巧：PLT 延迟绑定桩 → 符号名

AArch64 的 PLT stub 形如
```
adrp x16, page(GOT) ; ldr x17, [x16, #imm] ; add x16, x16, #imm ; br x17
```
解析这 16 字节即得 GOT 地址；再用 `.rela.plt` 的 `r_offset → dynsym 索引 → 名字` 建表（`libCommonLib.so` 可解出 **3406 项**）。
有了它，反汇编里每个 `bl #0x104c00` 都能标注成 `; -> CC::MakeMd5Value`。**排查"某函数到底调了什么"时，这是最快的手段。**

### 仍在卡点

1. **`Patch.mpkdb.v0` 的 64 位哈希算法未知** —— 已排除 FNV-1a/FNV-1、Murmur64A、MurmurHash3(x64_128 与 x86_32)、xxh64、md5/sha1 截断、crc64，以及基于 `MakeMd5Value` 的组合。
2. **EZST 大文件（贴图）的压缩算法**未定；`libCommonLib.so` 里虽同时存在 zlib 与 RC4，但直接套用均失败（疑为 RC4 预加密 + zlib，或引擎自研）。
3. **`.subskel` 是骨骼，网格本体位置待定** —— 全机 `.MESSIAH` 仅约 50 个（多为 `Char/i_01_world_anim/` 场景物件），`.mesh`/`.model` 在 pak 内 0 命中。

### ★★ 社区权威结论（reshax 论坛 wq223 / Myro，2026 复核）

**来源**：https://reshax.com/topic/1498-has-anyone-know-how-to-get-audio-resources-in-netease-new-game-where-winds-meet/
**配套教程**：https://sites.google.com/view/3d-model-archives/tutorials/where-winds-meet

| 结论 | 内容 |
|---|---|
| **压缩栈** | LZ4 / ZSTD / LZMA；**`EZST` 是 AES 加密的** ← 这解释了为什么所有标准解压器都失败 |
| 两类容器语义 | `Resource*.mpk` = 基础资源池；**`Patch*.mpk` = 覆盖层（同 FileID 替换）** |
| 提取难度 | **`Patch*.mpk` 基本是"扁平资源"，直接可用**；`Resource*.mpk` 含大量间接引用/共享块 |
| ⚠️ 大坑 | `Resource*.mpk` 的 **Size 字段常是逻辑/展开后大小**，按原始长度读会把填充与共享块当独立文件写出，**2 GB 能炸成几十 GB**。必须做去重 + 严格解压校验 + 资源类型验证 |
| 模型提取 | 头为 `Messiah`，用 hex `2E4D4553494148` 切出 `.mesh` → **MeshtoOBJ** 或 **Noesis + DKDave 脚本** 转 OBJ |
| 贴图提取 | EZST → quickbms **`where_winds_meet_texture_convert_v3.bms`** 批量转 `.dds` |
| 固有限制 | 不是所有文件都能转（部分本身损坏） |

### ★ 熵分析：EZST 并非一律加密

对 `.subskel` 做滑动窗口熵（window=64）：实测 **5.3~5.9 bit/byte**，远低于 AES 应有的 ~7.99。
→ **小文件（骨骼）未加密**，载荷里可直接读到 `Pelvis`/`Neck` 与明文自引用路径。
→ 头部 u32 与文件长度比值稳定在 **≈1.37**，确为「解压后大小」；但载荷保留字面量，属 **LZ 类压缩而非熵编码**。
**结论：AES 只作用于部分资源类型（疑贴图），不要一概而论。**

### ★ `libGame.so` 段名加密 = XOR 0xBB

段名表（shstrtab）整段按 **XOR 0xBB** 加密，解后完整：
`.init_array .fini_array .text .got .comment .note.android.ident .got.plt .rela.plt .bss
.dynstr .eh_frame_hdr .gnu.version_r .data.rel.ro .rela.dyn .gnu.version .dynsym .gnu.hash
.relro_padding .eh_frame .gcc_except_table protodesc_cold .dynamic .shstrtab .rodata .data .text1`

**但 `.dynstr` 本身是明文**（`__cxa_finalize` 等正常），只有少数符号是**故意注入的反逆向垃圾串**
（如 `_[V!2FR?pkn)...`、`_#1FFHMPKuVR00p@...`）→ 段名解密价值有限，别指望借此拿到资源格式线索。

### ⚠️ Android 端性能坑（实测）

| 写法 | 1 GB pak | 说明 |
|---|---|---|
| `grep -a -b -o -E '<pat>'` | **极慢**（全盘 40 min 超时） | `-b`（字节偏移）在 toybox 里代价极高，**禁用** |
| `grep -a -o -E '<pat>'` | **~2 秒** | 全盘 76 GB ≈ 3~11 分钟，可接受 |
| `grep -a -c -F '<pat>'` | 快 | 只数次数 |

另：循环里 `grep` 未命中的**返回码会打断 `for` 循环** → 结果必须先 `> /sdcard/xxx.txt`，再 `adb pull`。

### ★ 全盘 `.MESSIAH` 分布（h72 r63301 真机实测）

**48 个 pak 共 64 个 `.MESSIAH`**：

- **小包（8~17 MB，疑似外观/时装区间）**：`Patch63010 63020 69010 75030 75040 75060 75080 75120 75130 81020 81040`，各 1~2 个
- **大包（200 MB~1 GB）**：`Patch5/12/15/19/20/26/28/29/30/31/32/33/37/39/43/44/45/46/49/50/56/57/58/59/60/70/90/100/108/114/117/119/122/130/132/146/150`
- **`Patch1.mpk` 内 0 个** → 服装骨骼（`.subskel`）容器里没有网格
- `P3F_N4B_T2F` / `T4H_B4H` 顶点描述符 **全盘 0 命中** → 这些 `.MESSIAH` 可能不是标准网格，或描述符随类型加密

### 离线快照清单（无需设备即可继续）

`_re/device/` 共 **1.94 GB**：
`Patch.mpkdb`(93.9 MB) · `Patch1.mpk`(1.04 GB) · `HD_v2_full/v2/`(41 文件 441.6 MB，含 MANIFEST + 全部 index*/data*) ·
`mpkinfo/`(94 个) · `Other/`(128 文件) · `pk3/`(11 个含 MESSIAH 小包 127.7 MB) ·
`charpaths.txt`(2552 路径) · `mes.txt`(48 pak 清单) · `out/clothes_subskel/`(46 部件)

---

## ★★ CDN 侧完整打法（2026-09 实测链路）

### 1) 静态资源桶

```
https://h72.gph.netease.com/   （= h72.gph.nieapps.com，同一 OSS 桶不同 CNAME）
```
| 文件 | 说明 |
|---|---|
| `Resources.mpkinfo` | 全量索引，22,027,384 B，**1,101,368 条**，格式同 v3 |
| `Resources.mpk` + `Resources1..47.mpk` | **48 分片**，每个约 2.1 GB，合计 ~100 GB |
| 映射 | **`part = group >> 1`**（已 8/8 字节级验证） |

支持 `Range:`，可精确取任意字节（`Accept-Ranges: bytes`）。
`Patch*.mpk` 在此桶 **全部 404** —— 补丁包不走静态桶。

### 2) 补丁清单（关键发现）

**明文 JSON（无需认证）**：
```
https://h72.update.netease.com/pl/patchmd5_publish_android_formal_o_fenbao.txt
https://h72.update.netease.com/pl/patchmd5_publish_android_formal_o_fenbao_bg.txt
https://h72.update.netease.com/pl/patchmd5_publish_android_formal_o_fenbao_bg_major.txt
```
返回字段要点：`patch_version`、`mapping_version`、`fenbao_dedup_sizes`（分包总 GB 数）、
`patchlist_dict.txt` / `patchlist_subitems_dict_{common,low,mid}.txt` 的 md5+size、
`compact_params`、`RemoteMpkPackStartIndex`(901) / `RemoteMpkPackCount`(10)。

**patchlist 真实 URL 模板**（用 `mapping_version` 拼，实测 200）：
```
https://h72.gph.nieapps.com/{mapping_version}/patchlist_dict.txt
https://h72.gph.nieapps.com/{mapping_version}/patchlist_subitems_dict_mid.txt
```
⚠️ **内容是 `HEX_` 编码，base64 解码后固定以 `16bf` 开头**（加密/特殊压缩）。
zstd（含 dict / magicless）/ lzma / zlib / lz4 / bz2 **全部失败** → 这是当前最后一堵墙。

### 3) ★ `hash_a` = `mpkdb.v0` 的低 32 位（已证）

```
v0低32位 ∈ CDN索引.hash_a 的命中率 = 16270 / 17895 = 90.9%
```
（缺口 9.1% 是 patch 独有文件，不在基础池 —— 语义自洽）
- `hash_a` 仅 121,743 个不同值（**平均 9 条/key，必须用 size 联合消歧**）
- 用 `(hash_a, size)` 联合可精确定位：46 个 `.subskel` 中 16 个精确命中
- `v3` 与 `hash_a`/`hash_b` 均无关；`hash_b` 近唯一（1,101,231 值）

**定位 CDN 位置的正确姿势**：
```python
ha = v0 & 0xFFFFFFFF                 # 或 v3 无关
cands = byA[ha]                      # 平均 ~9 条
exact = [e for e in cands if e[3] == size]   # 用 size 消歧
part, off, sz = exact[0][4] >> 1, exact[0][2], exact[0][3]
```

### 4) 采样普查结论：**CDN 的 Resources*.mpk 里没有模型**

对 48 分片 × 6 个采样点（每点 512 KB，共 142 MB）grep：
- `.MESSIAH` **0 命中**；`P3F_N4B_T2F` **0 命中**
- `.subskel` 零星命中于 part `22, 23, 27, 30, 40, 43, 45, 46`
- 区块特征是 **`EZST`（贴图）成片聚集**

⇒ **资源在分片内是按类型聚集的**；模型只存在于 `Patch*.mpk`。

### 5) `Patch*.mpk` 内资源是**明文**的（已证）

`LuaText/launcher.lua` 头部：
```
a9180000 (=6313) | f603 (=1014) | 1b4c756154 ("\x1bLuaT") | Lua 5.4 字节码
```
`6313` 是 **Lua 源码长度**，`4275` 是**字节码长度**（比 1.48）→ **无压缩、无加密**。
因此可对 `Patch*.mpk` 直接 `grep` 定位 `.subskel` / `.MESSIAH` 的绝对偏移。

### 6) `.MESSIAH` 内部结构（实测）

```
".MESSIAH" | u32 count | count × u32 (索引值) | … | "CCCCZZZ4" + <块名，如 "Model"> + 数据
```
- 前置零区与头字段因包而异（例：`0b417c02 0060 0003 0200 5000…`）
- **`CCCCZZZ4`**（`43 43 43 43 5A 5A 5A 34`）是**数据块 magic**，后跟块类型名
- `P3F_N4B_T2F` / `T4H_B4H` 顶点描述符在这些包里 **0 命中**（说明不是标准网格，或描述符也被处理）

### 7) 卡点汇总（纯静态、无设备时）

| # | 卡点 | 说明 |
|---|---|---|
| 1 | 服装/角色网格只在 `Patch5~150.mpk`（0.2~1 GB/个） | 不在静态 CDN，需 patch 流程 |
| 2 | patchlist 是 `16bf` 头加密数据 | 解开即可得 71.88 GB 资源清单与下载 URL |
| 3 | `v0` 64 位哈希算法未知 | 已排除 14 种算法 × 9 路径变换 × 3 编码 = 378 组合 |
| 4 | EZST 贴图 AES 密钥未知 | 见社区结论 |

### 8) 已排除的哈希算法（针对 `v0` 64 位）

FNV-1a/FNV-1(32/64) · Murmur64A · MurmurHash2(32/64A) · MurmurHash3(x64_128 h1/h2、x86_32) ·
xxh64 · CityHash64 · md5/sha1/sha256 截断 · crc32 · crc64 —— **全部 0 命中**。
另：`v3` 也不是已知文件（launcher.lua / checker.lua）的**内容**哈希。

---

## ★★★★ 最终定论（2026-09-27，手机端穷尽）

### 手机端 76 GB 里**没有网格**

对全盘 **64 处 `.MESSIAH`** 逐块提取内容判型（不要只看头字段！）：

| 类型 | 分布 | 内部特征 |
|---|---|---|
| **Wwise 音频库** | Patch100/108/114/117/119/122/130/146/150/70 | `Language` `Chinese` `SchemaVersion` `SoundBankVersion` `Bus/` `Event/` |
| **纯索引表** | Patch90(9416) / 122(644) / 132(751) | `u32 count` + 递减 u32 列表，无数据 |
| **场景物件** | Patch63010/63020/69010/75030/75040/75060/75080/75120/75130/81020/81040 | `HLSZ_` `jiayuan_` `ROCK_` `Effect_` `cBLOCK` `waterDrop` |
| **角色/服装网格** | **0** | —— |

⇒ **`.MESSIAH` 是通用容器魔数**（可装音频库/索引表/场景模型），
**手机端从不下发角色/服装网格**。不要再用 `.MESSIAH` 数量作为"有没有模型"的判据，
必须**打开看内容**。

### 社区权威结论（reshax #18641 / Myro）

https://reshax.com/topic/18641-findings-summary-mpk-patch-vs-resource-analysis-where-winds-meet/

| 项 | 结论 |
|---|---|
| 压缩栈 | **LZ4 / ZSTD / LZMA**；**EZST = AES 加密** |
| `Patch*.mpk` | delta/override 容器，偏移接近原始、结构基本可识别 |
| `Resource*.mpk` | 主资源池，含间接引用/共享块；Size 常是"逻辑大小"，盲提会把 2 GB 炸成几十 GB |
| ✅ 已完成 | 全部 mpk/lt 可解包；**音频 99% 恢复**；MP4 可播；Lua 可提取 |
| ❌ 未解决 | **图片/模型**头含 `messiah` 但"不是有效数据"；**Lua 提取后仍不可读** |
| 他们的下一步 | 逆向 `Resource*.mpk` 的**二次加密层**、压缩链、块/流重排 |
| ⚠️ | 明确表示**不发布任何工具/脚本** |

**⇒ EZST 的 AES 层是社区级未解难题。** 静态破解成本极高，不要在此恋战。

### ★ PC 客户端 = 社区唯一验证可用的模型路径

https://sites.google.com/view/3d-model-archives/tutorials/where-winds-meet

1. PC 客户端下载完整数据（约 120 GB）
2. dump `Patch.mpkdb` → CSV → 跑 `where_winds_meet_mpk_v3(pc).bms`
3. 批量跑 `where_winds_meet_texture_convert_v3.bms` → 贴图转 `.dds`（头为 EZST）
4. **模型：用 VGM Toolbox 按 hex `2E4D455353494148` 直接切割出 `.mesh`**
5. **MeshtoOBJ** 或 **Noesis + DKDave 脚本** 转 OBJ
6. 提示：并非所有文件都能转换（部分本身损坏）

⇒ **PC 端的模型 `.MESSIAH` 块是未加密的**（与手机端不同），故可用纯 hex 切割法。

### ★★ 索引驱动精确提取（不必整包下载）

`Patch.mpkdb` 的 `info0` 给出 `v2=1..150` 每个 pak 内**每条资源精确的 (offset, size)**，
且**记录尾部嵌有自身路径名**（`.subskel` 类资源）：

```python
rows = con.execute("select v0,v1,v6 from info0 where v2=150 order by v6")  # v1=size, v6=offset
# 用 (v6, v1) 直接 adb exec-out dd 取该区间
```

**低成本探查 pak 的方法**（157 MB 约 30 秒）：
```bash
adb shell "grep -a -b -o -F '.MESSIAH' <pak绝对路径>"
adb exec-out "dd if=<pak> bs=4096 skip=<off/4096-256> count=512" > seg.bin
```
⚠️ **`grep -b` 在 toybox 上极慢**（全盘 40 min 超时）；仅对单包使用可接受。

### EZST 攻坚记录（全部失败，勿重复）

| 项 | 值 |
|---|---|
| 结构 | `"EZST"` + u32(≈解压后大小) + 载荷；**u32/载荷比稳定在 1.1~1.4** |
| 载荷熵 | **7.97~8.0**（≈随机） |
| 已试失败 | zlib · raw-deflate（wb=15/-15/31/47，skip 0~40）· lz4 block+frame · zstd（含 magicless、多字典）· lzma（含 raw）· bz2 · brotli |
| 明文样本 | 仅极小文件（36~174 B）为明文；**无任何未压缩的大资源**（51 个低熵件全部 <200 B） |
| 结论 | **EZST = AES 加密**（社区确认） |

### `libGame.so` 符号分析到头

- 段名表 XOR `0xBB` 可解（29 段），**但 `.dynstr` 内的符号名被整体混淆**
  （形如 `_#1FFHMPKuVR00p@QnePkJK1hny)QTxN...`、`j1hq_EX[lz4os`）
- 仅剩零星真名：`kMinCompressedSize`、`AAssetManager_*`、`arc4random_buf`、`getentropy`、`vpx_codec_*`
- `libCommonLib.so` 的 `ResourceManager::UnZip` 用的是 **minizip(zlib) API**（`unzOpen`/`unzGetGlobalInfo`/`unzGetCurrentFileInfo`），是解 ZIP 的，不是 EZST 解压器
- **不要指望从符号名找到解压器**

---

## ★★★ HD/v2 MANIFEST = 游戏数据表总目录（2026-09 破解）

`HD/v2/v2/MANIFEST`（1.76 MB，`DEADBEEF` 容器 type=4）**无需字典即可 zstd 解压**：
- 解出 16.99 MB，格式为 `[u16 len][name]` 序列 → **313,920 个资源/表名**
- 解析脚本：`_re/manifest.py`；输出：`_re/device/MANIFEST.names.txt`

**这是全书目录，价值极高。** 关键表名：

| 表名 | 作用 |
|---|---|
| **`fashion_taozhuang_table_data`** | **套装表**（taozhuang=套装） |
| **`model_mesh_info_mobile`** | **model_no → 网格文件映射** ★★★ |
| `model_mesh_info_pc` / `_pclow` / `ios_model_mesh_info` / `pc_model_mesh_info` | 各平台变体 |
| `guise_stuff_to_suit` / `guise_stuff_to_suit_female` / `guise_stuff_to_suit_no` | 外观件→套装 |
| `guise_all_no` / `guise_classify_data` / `guise_category_config` / `guise_category_slots` | 外观编号与分类 |
| `guise_model_random_replace_data` / `guise_fashion_suits` / `guise_dyeing_config` | 外观模型/染色 |
| `fashion_items` / `fashion_set_config` / `fashion_stuff_to_set_no` | 时装件与套装 |
| `dyeing_datas.model_dyeing_data` | 染色表（对应 `Other/model_dyeing_info.json`）|
| `model_no_to_wk_id_data` / `weapon_skeleton2model` / `weapon_view_model_index` | 编号映射 |
| `all_fashion_gadge_models` / `entity_model` / `merged_prefab_model_info` | 模型相关 |

⇒ **装备名 → 模型 → 网格 的完整链路已明确**，只差把表数据读出来（卡在字典）。

## ★ patchlist 加密攻坚（16bf）—— 结论与线索

| 项 | 结果 |
|---|---|
| 编码 | `HEX_` 前缀 + **base64**；解码后固定头 **`16bf`** |
| 熵 | **7.965** → 加密 |
| md5 | 解码结果与 JSON 声明的 md5 **不匹配**（还有一层） |

**★★ 决定性线索：两个不同文件的密文前缀高度重合**

```
low:  16bf a0d8 badd4917 e678 8eb1 d777beec ...
mid:  16bf a0d8 bcbd4867 e678 0ec0 df77be2a ...
```

AES-CBC（随机 IV）会完全扩散，**不可能前缀重合**。
只有「**固定密钥 + 无 IV 的流密码**」才会如此 —— 而 `libCommonLib.so` 正有
**`CC::CreateRc4(std::string, std::string)`**（反汇编确认 `new(0x100)` 分配 RC4 S-box → `icrypt_rc4_crypt`）。

**已试失败**：RC4 × 10 个密钥候选 × 3 偏移(0/2/6)。
候选来源：Lua 常量里的 `aktOF3xzB1TYhx8w`、`aktQBHxzB1TYhx81/82/83`，
及配置里的 `tPYvyVC0`、`4d83oWhl`、`h72naxx2gb`。
⇒ **密钥需从 `libGame.so` 常量池或运行时获取。**

## ★ HD/v2 的 `index*`/`data*` —— 卡点从「字典缺失」变「字典被加密」

- `index*`/`data*` 的 zstd 帧 **dictID = 131**，报 `Dictionary mismatch`
- `index1` 前 177,433 B 的**前言区熵 = 8.00** → **字典本身被加密**
- 字典候选全试过：`Other/lua_zstd.dict`(95 KB)、`MANIFEST.raw`、`dev_i.bin`、
  `enc_c.bin`/`enc_g.bin`、各 `data*` 的前缀段 —— **全部不匹配**
- 数据中 CJK 占比 0.4%~2.7%（**合法 UTF-8，说明未加密而是 LZ 类压缩的字面量泄露**），
  但 zstd（含魔法less/dict）/lzma/zlib/deflate/lz4/bz2/brotli **全部失败**

**判定技巧**：中文若以**合法 UTF-8**出现 → 该数据**未加密**（加密必破坏 UTF-8 结构）→ 是压缩问题，不是密钥问题。

## ★ `libGame.so` 字符串加密的**修正**

- **段名表（shstrtab）整段 XOR 0xBB**，解出 29 个段名：
  `.init_array .fini_array .text .got .comment .note.android.ident .got.plt .rela.plt
  .bss .dynstr .eh_frame_hdr .gnu.version_r .data.rel.ro .rela.dyn .gnu.version .dynsym
  .gnu.hash .relro_padding .eh_frame .gcc_except_table protodesc_cold .dynamic .shstrtab
  .rodata .data .text1`
- **但 `.dynstr` 本身是明文**（13,141 个符号可直接读）
- 全文件 XOR 0xBB 扫描**未发现新的密钥/URL 常量池**
- ⇒ 修正此前「`libGame.so` 常量串全部加密」的判断：
  **只有段名与少量注入串被 XOR**；找不到 URL 是**因为本来就没写在 so 里**（在 Lua/mpk 内）

## ★ 检查某个 pak 是否含角色/服装模型的低成本流程

**不要整包下载**，用 `adb exec-out dd` 只取区段：

```bash
# 1) 拿 .MESSIAH 在 pak 内的绝对偏移（157 MB 文件约 30 s）
adb shell "grep -a -b -o -F '.MESSIAH' /sdcard/Android/data/com.netease.yyslscn/files/LocalData/Patch/Patch119.mpk"
# 2) 只取周边 ~2 MB
adb exec-out "dd if=<pak> bs=4096 skip=<off/4096-256> count=512" > seg.bin
```

**判据**：
- 命中 → `.MESSIAH` 内出现 `Char/j_model_skel/C1/*`、服装部件名 → 是角色/服装
- 排除 → 出现 `HLSZ_` / `jiayuan_` / `ROCK_` / `cBLOCK` / `Effect_` → 场景，换下一个

**实测已排除的小包**（全是场景）：
`Patch63010/63020/69010/75030/75040/75060/75080/75120/75130/81020/81040`

**待查（按体积升序）**：`Patch119`(157 MB/1)、`Patch114`(180 MB/1)、`Patch117`(205 MB/1)、
`Patch146`(207 MB/1)、`Patch122`(214 MB/2)、`Patch100`(215 MB/1)、`Patch130`(235 MB/1)、
`Patch150`(239 MB/1)

### 下一步优先级

1. 用 PLT 解析技术转攻 **`libGame.so`**（需先解决其 section header / shstrtab 被混淆的问题）找 `StringHash` 与 EZST 解码
2. **frida 挂运行时**：直接 hook `CC::ResourceManager::UnZip` / `icrypt_rc4_crypt` 拿明文与密钥
3. 用 `HD/v2/MANIFEST` 的 313,920 个表名 + `model_mesh_info_mobile` 反查 model_no→mesh 映射
