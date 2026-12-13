# NeoX 资源包（.npk）容器格式规格

> 目标游戏：网易 NeoX 引擎手游《星际猎人》（国际名《无尽的拉格朗日》同引擎族）
> 实测客户端：`E:\t-game\apk\星际猎人\`，`res_1..6.npk`（约 1GB×6）+ `script.npk`(291MB)
> 本文只写**已验证的结论**，破解过程见同目录《破解思路复盘.md》

---

## 一、整体分层

NeoX 的资源文件是**三层嵌套**，每层各自负责一件事：

```
┌─ 容器层  NPK ─────────────────────────────────────┐
│  NXPK 头 + 尾部索引表（记录每个条目的偏移/大小/压缩与加密类型）  │
│  ↓ 取出一个条目，得到一段「块」                        │
├─ 块层    NXZ / G86 ────────────────────────────────┤
│  16 字节头 + 加密载荷；这一层决定「用什么算法解」        │
│  ↓ 解掉加密 + 解压                                    │
├─ 内容层  marshal 字节码 / 原始资源 ─────────────────┤
│  Python 3.12+ code object，或 .mesh/.gim/.dds 等原始文件 │
└───────────────────────────────────────────────────┘
```

**关键认知**：`res_*.npk` 和 `script.npk` 用的是**同一套容器格式**，但
**块层的加密强度不同**——这是解包工作量的分水岭：

| 包 | 容器层 | 块层 | 难度 |
|---|---|---|---|
| `res_1..6.npk` | NXPK version=1 | XOR-128 + zstd | 低（纯计算，无密钥） |
| `script.npk` | NXPK version=0 | RSA-4096 + 自研流密码 + zstd | 高（要扒公钥 + 逆流密码指令） |

---

## 二、容器层：NXPK

### 文件头

| 偏移 | 类型 | 含义 |
|---|---|---|
| 0x00 | 4B | magic `NXPK` |
| 0x04 | u32 | 文件条目数 |
| 0x08 | u32 | 索引表偏移（或由文件尾反推） |
| 0x0C | u32 | **version**：`res_*` 是 1，`script.npk` 是 0 |

> `script.npk`：条目数 **20141**，索引表位于**文件末尾 563948 字节** = 20141 × 28。

### 索引条目（28 字节，Python 3.12+ 的 `NeoXIndex` 布局）

| 字段 | 大小 | 说明 |
|---|---|---|
| `offset` | u32 | 数据块偏移（低 32 位） |
| `compress_size` | u32 | 压缩后大小 |
| `uncompress_size` | u32 | 解压后大小 |
| `hash1` | u32 | 内容哈希 |
| `hash2` | u32 | 内容哈希 2 |
| `decompress_type` | u16 | 压缩算法（4 = zstd） |
| `encrypt_type` | u8 | 加密类型 |
| `offset_hi` | u8 | 偏移高位（支持 >4GB） |

**踩坑**：老版本布局是 24 字节，没有 `offset_hi`（u8）这一截。
按 24 字节读 `script.npk` 会导致**整张索引表错位**，表现为「文件名像是随机的二进制」。
判断依据：`条目数 × 28 + 索引偏移 == 文件大小`，用这个等式验一下就知道该用 28 还是 24。

**重要观察**：`script.npk` 全部 20141 条都是
`decompress_type=0、encrypt_type=0`——**NPK 层完全不加密**，
说明加密全部下沉到了 NXZ 块层。这个观察省掉了很多无用功（不用去猜 NPK 的异或密钥）。

### 目录结构哪来的

NPK 索引里**不存文件名**（只有哈希）。文件名有两条获取途径：

1. **明文名字表（`NXFN`）** —— `res_*.npk` 用这条
2. **内容内嵌路径** —— `script.npk` 用这条（它没有名字表）

#### 途径 1：`NXFN` 名字表（res 包）

**索引区内部**有一块名字表，魔数 **`NXFN`**，其后 **+16 字节**起是 `\0` 分隔的明文全路径：

```
索引区 = [条目表: 条目数 × 28B] ...[NXFN][16B 头][路径1\0路径2\0...]
```

- **名字条数 == 条目数**，**按出现顺序一一对应** ← 这是最省事的映射办法
- ⚠️ 索引条目里的 `nameOff` 字段**实测对不上名字表，别用** —— 直接按序号对齐
- ⚠️ 条目里的 `hash` **不是 FNV-1a**，别拿它反查文件名

```python
q = reg.find(b'NXFN')
names = [n for n in reg[q + 16:].split(b'\x00') if n]   # 与条目按序号一一对应
```

#### 途径 2：内容内嵌路径（`script.npk`）

`script.npk` 里的每个 marshal 模块都内嵌了源码路径
（如 `common\config\client_cfg\_cfg_ship_rate_detail.py`）→ 可**完整重建文件树**
（已还原 19961 个模块路径，见 `06_参考数据/script_npk文件树.tsv`）

---

## 三、块层 A：res 包的 XOR-128 + zstd

结构简单，无密钥：

```
块 = XOR(前 min(128, packed) 字节, key[i])  ‖  明文 zstd 帧
key[i] = (0x97 + i) & 0xFF          # 滚动密钥，只作用于块的前 128 字节
```

**三个必须记住的细节**：

1. **XOR 长度恒为 128**（`min(128, packed)`）—— 帧尾之后往往还有残余字节，
   **多异或会破坏解压**
2. **整块（含开头的 `BF 2D B6 67`）都参与异或** —— 异或后前 4 字节恰好还原成
   zstd 魔数 `28 B5 2F FD`，可以拿它当自检
3. 文本类（`language\zh_CN\tb_cfg_*.txt`）解出来是 `cfg_xxx#field#id::值` 的
   `#`/`::` 分隔行 —— **验证办法是「能否 `decode('utf-8')` 且 CJK 字符数合理」**，
   这是定 XOR 长度最快的判据

**逐字节试 XOR 长度会得到一堆「长度正确但内容是垃圾」的假阳性** —— 必须用结构校验兜底：

| 类型 | 校验判据 |
|---|---|
| PNG | 走完 chunk 且 CRC 全过 |
| DDS | 头 `44 44 53 20` 且 header size == 124 |
| `.lod` | 以 `<NeoX>` 开头 |
| `.gim` / `.mtg` | 以 `C1 59 41 0D` 开头 |
| `.hlb` | 以 `#HLB` 开头 |

代码见 `05_工具链/tool/_npk_rule.py`（穷举 + 三重命中判据）。

---

## 四、块层 B：script.npk 的三层加密

### 4.1 块头：`NXZ\0G86\0`（**16 字节**，不是 20）

```
0x00  "NXZ\0"                魔数
0x04  "G86\0"                构建标签
0x08  u16  压缩类型（=4 → zstd）
0x0A  u16  （保留）
0x0C  u32
0x10  ← 载荷开始
```

> **`G86` 的来历**：nxio3 的构建标识 `3.7.6+g86mod1.0\G86\`，
> 是网易内部的模块代号。看到它就确认是这套 NXZ 变体。

> ⚠️ **最大的坑**：块头是 16 字节，早期误判成 20 字节，
> 结果**载荷整体偏移 4 字节** → 后续所有解密尝试全部失败，且失败得很"合理"
> （解出来的字节看起来就是随机噪声，让人以为是密钥不对而不是偏移不对）。
> 定位方法：载荷第一个 u32 应该是「解压后大小」，用这个自洽性反推块头长度。

### 4.2 载荷结构

```
[0 .. 3]                u32   解压后大小
[4 .. 516]              512B  RSA-4096 加密的 4 字节流密码种子
[516 ..]                      流密码密文
```

密文长度应满足：`载荷长度 - 516 == 密文长度`，且解压后大小 == 头部 u32。

### 4.3 RSA：公钥藏在 `c_common.dll` 里

客户端是**用私钥加密、公钥解密**（这是"签名"式的用法，不是常规加密）：

```
加密端：RSA_private_encrypt(seed_4bytes, RSA_PKCS1_PADDING)
解密端：RSA_public_decrypt(blob, RSA_PKCS1_PADDING) → 4 字节种子
```

PKCS#1 v1.5 的 EM 结构（可据此直接解析，不必真的做一次 RSA 运算）：

```
00 01 FF FF ... FF 00 <4 字节种子>
```

**为什么这里最费时**：`nxio3.npyd.dll` 里也有一个 RSA 公钥
（1024 位，看着像"默认值"），我先试的是它——**解不开**。
真正用的是 `c_common.dll` 里那把 **4096 位**的。
教训：**别用"看起来最像"的那把钥匙**，要把所有候选都列出来逐个验证
（验证方式：解出的种子必须能让后续流密码产生「解压后大小吻合」的结果）。

用标准库即可实现，不需要 pycryptodome：

```python
# 只做 PKCS#1 v1.5 的还原：把 EM 里的种子抠出来
em = pow(int.from_bytes(blob, 'big'), e, n).to_bytes(512, 'big')
assert em[0] == 0 and em[1] == 1
seed = em[em.index(b'\x00', 2) + 1:][:4]
```

### 4.4 流密码（从 `nxio3.npyd.dll` 逐指令还原）

```python
state = seed                                  # 4 字节小端读入
for each 4-byte word w (小端):                # 按 4 字节为单位
    out += (w ^ state).to_bytes(4, 'little')
    state = (rol32(state, 13) * 5 + 0xE6546B64) & 0xFFFFFFFF
# 尾部不足 4 字节: out[i] = data[i] ^ ((state >> (8*i)) & 0xFF)   # 不推进 state
```

关键点：
- 是 **LCG 型**（`rol13 → ×5 → +常数`），不是常见的 xorshift/MT
- 常数 `0xE6546B64` 很特别，可以当特征串去搜
- **尾部残字节不推进 state**——这个细节错了会让最后 1~3 字节错位

### 4.5 解压：zstd

`压缩类型 = 4` → zstd。解压后大小以载荷头部 u32 为准（别信 zstd 帧头里的）。

顺带说明：`zstandard` 在 Windows 上装过一次就能用，本机已装。

---

## 五、内容层：Python marshal 字节码

解出来的东西**不是 Lua，是 Python 3.12+ 的 marshal 流**：

- 首字节 `0xE3` = code object（带 `FLAG_REF`）
- **直接用 Python 3.13 自带的 `marshal.loads()` 就能还原**成 code object
  （不必自己写反序列化器；注意跨版本 marshal 布局有差异，本机 3.13 读 3.12 的流 OK）
- 每个模块内嵌源码路径 → 可重建完整目录树

```python
import marshal
co = marshal.loads(raw)          # raw = 解掉三层加密后的字节
consts = co.co_consts            # 常量池
code   = co.co_code              # 字节码
```

**为什么这个游戏用 Python 打包**：NeoX 引擎的服务端/工具链是 Python 的，
客户端配置表沿用了同一套 `marshal` 序列化，不是自研格式。
这让配置提取变得异常轻松——**只要破了加密，剩下的用标准库就行**。

---

## 六、复现（最短路径）

```python
import sys
sys.path.insert(0, r"E:\t-game\jinyan\05_工具链\tool")
import _script_npk_decode as S

fh, ents = S.load_index()                       # 20141 条索引
data = open(r"...\script.npk", "rb").read()
blk = data[ents[k]['offset']: ents[k+1]['offset']]
raw = S.decode_block(blk)                       # NXZ/G86 → 明文 marshal

import marshal
co = marshal.loads(raw)                         # → Python code object
```

`res_*.npk` 更方便，直接跑主解包器：

```bash
cd 05_工具链\tool
python _npk_unpack.py <关键词> [输出目录]
```

---

## 七、相关脚本

| 脚本 | 职责 |
|---|---|
| `_npk_unpack.py` | **主解包器**（res_1~6 通用） |
| `_npk_names_scan.py` | 扫明文名字表，定位资源 |
| `_npk_rule.py` | 确定 XOR/解压规则（穷举 + 命中判定） |
| `_npk_frame.py` | 按 zstd 帧结构递推 XOR 长度 |
| `_npk_dump.py` | dump 指定条目块头与字节 |
| `_script_npk_decode.py` | **script.npk 三层解码器**（公钥内置） |
| `_marshal311.py` / `_marshal_scan.py` | marshal 常量提取 |
| `_pydis.py` | 自定义 VM 反汇编（opcode 表待补全） |
| `_scan_paths.py` | 重建文件树 |
| `_npk_crack*.py` | 早期破解过程留档 |
