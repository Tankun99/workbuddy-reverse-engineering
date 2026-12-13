# IL2CPP metadata 加密判定与明文抢救

从 Unity IL2CPP 手游 APK 还原源码结构时，`global-metadata.dat` 常被加固。
本文是《现代战舰》0.108.0 实战总结的方法论，**推翻了一个常见误判**。

## 1. 常见误判：把"分段加密"当成"整体加密"

### 症状
用常规方式检测：

```python
md = open('global-metadata.dat','rb').read()
struct.unpack_from('<I', md, 0)[0]   # -> 0xF5E1CBE1（期望 0xFAB11BAF）
```

魔数不符 → 结论"整体加密，静态不可行" → 直接放弃。

**这个结论大概率是错的。**

### 正确的判定流程

**第一步：分段熵图（不要只看头部）**

```python
import collections, math
def H(b):
    if not b: return 0
    c = collections.Counter(b); n = len(b)
    return -sum((v/n)*math.log2(v/n) for v in c.values())

# 16KB 粒度扫描全文件
STEP = 16*1024
for off in range(0, len(md), STEP):
    e = H(md[off:off+STEP])
    # 记录 e < 7.5 的区段 —— 这些是明文
```

《现代战舰》实测结果：

| 区间 | 大小 | 熵 | 性质 |
|---|---|---|---|
| `0x0` - `0x5E5400` | 5.90 MB | 7.9998 | 加密 |
| `0x5E5400` - 末尾 | 17.17 MB | 2.4 ~ 7.9 波动 | **明文** |

→ 立刻改变结论：**加密的只有头部 + 索引表，数据区是明文。**

**第二步：精确锁定边界（512B 粒度）**

```python
for off in range(boundary-0x10000, boundary+0x10000, 512):
    e = H(md[off:off+512])
    # 找熵断崖跳变的位置（如 7.56 -> 4.47）
```

实测边界 `0x5E5400`，4KB 对齐。

**第三步：验证明文是否"真明文"（关键！）**

这一步最重要。高熵区里有时会有**巧合产生的可打印字节串**（看起来像字符串，实际是噪声）。
要用**语义证据**区分：

```python
# 决定性证据 1：能否搜到真实项目路径
md.count(b'Assets\\')            # 实测 6063 个 .cs 路径

# 决定性证据 2：能否搜到真实命名空间
md.count(b'UnityEngine')         # 实测 4440
md.count(b'Assembly-CSharp')     # 实测 87
md.count(b'ModernWarships')      # 实测 2

# 决定性证据 3：是否含 length-prefixed UTF8 结构（IL2CPP 硬特征）
i = 0
while i < len(md)-5:
    n = struct.unpack_from('<i', md, i)[0]
    if 1 <= n <= 4096:
        blob = md[i+4:i+4+n]
        if all(32 <= b < 127 for b in blob):
            ...   # 命中
            i += 4 + n
            continue
    i += 1
```

**反例警示**：`UnityEngine.MonoBehaviour` 命中 0 次是正常的——
类型名在加密区的 `stringData` 表里，而源文件路径在明文区。
**不要因为某一个串没搜到就否定明文区的存在。**

## 2. 排除其他可能

```python
# 是不是压缩？
import zlib, lzma, bz2, lz4.block
for nm, fn in [('zlib', zlib.decompress), ('lzma', lzma.decompress), ('bz2', bz2.decompress)]:
    try: fn(enc[:1024*1024]); print(nm, 'OK')
    except: pass
lz4.block.decompress(enc, uncompressed_size=len(enc))   # Unity 常用

# 是不是简单 XOR？
for k in range(256):
    if bytes(b ^ k for b in md[:4]) == b'\xaf\x1b\xb1\xfa': print('single XOR', k)

# 是不是 4 字节周期 XOR？
for k in range(0x10000):
    if struct.unpack_from('<I', md, 0)[0] ^ k == 0xFAB11BAF:
        print('u32 XOR', hex(k), 'version =', struct.unpack_from('<I', md, 4)[0] ^ k)

# 是不是 ECB？（重复块检测）
import collections
blocks = collections.Counter(enc[i:i+16] for i in range(0, len(enc)-15, 16))
print('dup blocks:', sum(1 for b,c in blocks.items() if c > 1))
```

《现代战舰》结果：全部否定 → **流密码或 CBC 类分组加密**，需动态 dump。

**ECB 重复块数 = 0 是一个强信号**（386,048 块全唯一），说明是流密码/CTR/CBC，
而这类加密**不能靠已知明文攻击在无密钥情况下破解**。

## 3. 从明文区能抢救出什么

即使头部加密，明文区（数据区）通常仍能给：

| 内容 | 《现代战舰》实测 | 提取方法 |
|---|---|---|
| 源文件路径表 | **6063 个 .cs / 1150 目录** | `re.findall(rb'Assets[\\/][\x20-\x7e]{3,220}?\.cs', md)` |
| 命名空间 | **2539 个** | `re.findall(rb'[A-Z][A-Za-z0-9_]*(?:\.[A-Z][A-Za-z0-9_]*){1,6}', md)` |
| 字符串字面量 | 873 条（去重后） | length-prefixed UTF8 扫描 |
| URL / 服务器端点 | 9 个 | `re.findall(rb'https?://[\x21-\x7e]{6,120}', md)` |
| UI 键 / 错误码 | 数千条 | 同上 |

**工程结构 = 源文件路径表**。有了这 6063 条路径，
就能画出完整的 `Assets/Scripts/**` 目录树，**比 Il2CppDumper 的类清单更直观**
（因为带真实层级）。

### 提取脚本骨架

```python
import re, io, os, collections, struct

md = open('global-metadata.dat','rb').read()

# 1) 源文件路径
cs = sorted(set(m.decode('ascii','replace')
                for m in re.findall(rb'Assets[\\/][\x20-\x7e]{3,220}?\.cs', md)))

# 2) 目录树
tree = collections.defaultdict(list)
for c in cs:
    parts = c.replace('/', '\\').split('\\')
    tree['\\'.join(parts[:-1])].append(parts[-1])

# 3) 命名空间
ns = collections.Counter(x.decode() for x in
     re.findall(rb'[A-Z][A-Za-z0-9_]*(?:\.[A-Z][A-Za-z0-9_]*){1,6}', md))

# 4) 字符串字面量（length-prefixed）
lits, i = [], 0
while i < len(md) - 5:
    n = struct.unpack_from('<i', md, i)[0]
    if 1 <= n <= 4096 and i+4+n <= len(md):
        blob = md[i+4:i+4+n]
        if all(32 <= b < 127 for b in blob):
            lits.append(blob.decode()); i += 4 + n; continue
    i += 1
```

## 4. 什么时候才真的需要动态 dump

只有当需要以下内容时：

- 函数体 / 控制流
- 字段类型布局（`FieldDefinition` 表）
- 方法地址映射（`methodPointer`）
- 泛型实例化信息

**动态方案**：

1. frida spawn 模式启动游戏（抓启动期解密）
2. hook `il2cpp_init` 或 `__libc_init`，dump 解密后的 metadata 内存镜像
3. `Il2CppDumper` 解析 dump 出的文件

**更省事的备选**：`Zygisk-Il2CppDumper`（root 环境一键 dump，不用自己写 hook）。

⚠️ **不要一开始就上动态**。先做分段熵图 + 明文抢救，
往往能拿到 80% 想要的东西（工程结构、字符串、命名空间），
且完全静态、零环境依赖。

## 5. 检查清单

评估一个加密的 `global-metadata.dat` 时依次问：

- [ ] 分段熵图做了吗？（不要只看头部魔数）
- [ ] 明文区占比多少？
- [ ] 明文区里有 `Assets\...*.cs` 路径吗？（真明文的铁证）
- [ ] 有 `length-prefixed UTF8` 结构吗？
- [ ] 排除了 zlib/lz4/XOR/ECB 吗？
- [ ] 加密区的**边界**精确在哪（4KB 对齐？）
- [ ] 需要的内容真的必须动态吗？（先穷尽静态）
