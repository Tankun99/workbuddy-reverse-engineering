---
name: runtime-dynamic-extraction
description: 通用「运行时动态提取」方法论：当资源在运行时才解密、静态打不开时，用 frida 在安卓模拟器里 hook 解密/解压函数一步拿明文，或用离线密钥解密后导出。覆盖 ABI 判定、frida-server 部署、Houdini 地址计算、密钥 hook、内存提取与踩坑清单。适用任何 Unity IL2CPP / 自研引擎手游；以 EVE Echoes 为完整实例。补破壁人静态 NPK 解包之外的"运行时加密"路径。
agent_created: true
---

# 运行时动态提取（frida + 模拟器 · 通用方法论）

## 这条路径解决什么

静态解包（见 `pkg-unpack` / `neox-asset-toolchain`）的前提是**容器能被离线还原**。
但很多手游的资源**只在运行时解密**：要么是 CCZ/XXTEA 流密码，密钥在 native 层生成；
要么是函数指针表分发的解密入口，静态根本找不到调用者。

这时不要硬啃加密算法——**直接进运行时，让游戏自己把明文解密好再截获**。
本技能是这条路的通用 SOP，EVE Echoes（`com.netease.EVE`）作为一个**完整跑通的实例**贯穿说明。

---

## 通用 SOP（任何同类目标都套这个顺序）

1. **静态侦察**：手写 ELF 解析 → 按**名字**搜符号 → 找加密算法特征 → 解析 PLT 拿函数名。
   先确认"是不是真加密"，再上 frida。
2. **否证**：测 zlib 魔数 / 容器魔数 / 熵，确认不是压缩误判。高熵 ≠ 加密。
3. **定位入口**：找解密/解压函数指针表 + 密钥入口函数的 **VA**。
4. **准备环境**：判 APK ABI → 下对应 frida-server → 装模拟器开 root。
5. **动态提取（首选）**：部署 frida-server → **直接挂解压函数（如 `ZLibDecompress`）的 PLT 桩**，
   在 `onLeave` 拿解压后的明文资源，一步到位。
6. **动态提取（备份）**：若解压函数拿不到，改 hook 密钥入口（`SetXxxKey` / `InitXxxCryptor`），
   拿密钥后离线复现解密。
7. **离线解密（拿到密钥后）**：用密钥跑 keystream → XOR → 解压 → 明文。
8. **转换导出**：写目标格式转换器，输出 glTF/PNG/TSV 等。

> **经验**：第 5 步"直接挂解压函数"比"拿密钥再离线解"**更快更稳**——能跳过手动解密。
> 两条路都留着，互为备份。

---

## 一、静态侦察（通用）

### 1.1 手写 ELF64 解析

`pyelftools` 在部分环境不可用，**全部手写**。关键段：`DYNAMIC` 里的 `SYMTAB`/`STRTAB`/`RELA`/`JMPREL`。

**★ 血泪教训**：`dynsym` 的**符号顺序常被加扰**，按 index 查会错位。
必须**按名字搜符号**拿 `st_value`：遍历所有有效符号，建 `name → st_value` 映射，再按名字查。

### 1.2 加密算法指纹（通用识别法）

| 算法 | 特征 | 实例 |
|---|---|---|
| **XXTEA** | `delta = 0x9E3779B9`，**AArch64 下由 `mov w11,#0x79b9` + `movk w11,#0x9e37,lsl#16` 构造** | EVE ✅ |
| AES | 搜索 S-box（`0x63,0x7c,0x77,0x7b...`） | — |
| RC4 | 256 字节初始 S-box `00 01 02 ... FF` | — |

**★ 关键陷阱**：XXTEA 的 `0x9E3779B9` **在二进制里搜不到字面量**（因 `movz+movk` 拆分构造）。
不要因为搜不到就放弃——要反汇编可疑函数看指令序列。

标准 XXTEA `mx()` 内联形态（AArch64）：
```
add  w8, w8, w11           ← sum += delta
lsr  w14, w8, #2           ← sum >> 2
eor  w0, w14, w15          ← (sum>>2) ^ p
and  w0, w0, #3            ← & 3  ★ 必须是 3（4 个 u32 密钥）
ldr  w0, [x19, w0, uxtw #2]  ← key[(p & 3) ^ e]
lsl  w1, w17, #2 ; lsr w2, w17, #3
eor  w1, w1, w13, lsr #5 ; eor w2, w2, w13, lsl #4
add  w1, w1, w2            ← (z>>5 ^ y<<2) + (y>>3 ^ z<<4)
eor  w13, w0, w13 ; eor w0, w17, w8
add  w13, w13, w0
eor  w13, w1, w13          ← ★ mx() 完成 ★
```

### 1.3 找分发表（解密入口）

自定义引擎通常用 **8 字节步进的函数指针表 + `R_AARCH64_ABS64`(type=257) 重定位**：
在 `.rela.dyn` 里找 `type==257` 且 `addend` 落在关键函数地址区间的项；表地址 = `r_offset`，项值 = `addend`。

**实例（EVE）**：
```
Encrypt 表 @0x3963bb8:  [0] SimpleCrypt [1] RC4Crypt [2] AESEncrypt
Decrypt 表 @0x3963cb8:  [0] SimpleCrypt [1] RC4Crypt [2] AESDecrypt
Decompress 表 @0x3963eb8: [0] ZLibDecompress ★ [1] LZ4Decompress
```

### 1.4 解析 PLT（拿到真实函数名）

**★ 陷阱**：`JMPREL` 存的是 **vaddr**，不是文件偏移。必须先转：
```python
def v2o(vaddr):
    for seg in LOAD_SEGMENTS:
        if seg.vaddr <= vaddr < seg.vaddr + seg.filesz:
            return seg.offset + (vaddr - seg.vaddr)
    return None
```
拿到 PLT 映射后，就能把 `bl #0x355fba0` 翻译成 `ZLibDecompress()`——**这一步价值极高**。

---

## 二、判断 .so 是否被加密（快速否证法 · 通用）

- 测 zlib：扫描 `78 9c` / `78 01` / `78 da`，对每块试解压；命中数 ≈ 文件大小/65536*3 是随机巧合，不是 zlib 流。
- 测容器魔数：搜 `CCZ!` / `NeoX` / `.gim` / `.mesh` 的实际字节序形态。
- 熵分析：真加密数据熵 ≈ 7.99；压缩数据熵略低但可打印率低。

---

## 三、动态提取：Frida + 模拟器（通用）

### 3.1 ABI 判定（决定用哪个 frida-server）

```python
import zipfile
z = zipfile.ZipFile(apk)
from collections import Counter
c = Counter(n.split('/')[1] for n in z.namelist() if n.startswith('lib/') and n.endswith('.so'))
# {'arm64-v8a': 34}  →  只有 arm64
```

**★ 关键**：很多国产手游**只有 arm64-v8a**（无 x86）。x86 模拟器开 **ARM 转译**后，
游戏进程**仍以 arm64 运行** → 用 **`frida-server-*-android-arm64`**；`.so` 内存偏移不变，hook 脚本里的 VA 可直接用。

### 3.2 下载（国内加速 · 通用）

| 资源 | 源 |
|---|---|
| Python 包（frida 等） | `https://mirrors.aliyun.com/pypi/simple/` |
| GitHub Release | `https://ghfast.top/https://github.com/...` |

`pip download frida --no-deps -d <dir> -i https://mirrors.aliyun.com/pypi/simple/`。
frida 版本要与 server **严格一致**（如都是 17.18.0）。

**★ 本地已备，免下载**：frida-server 17.18.0 四种 ABI 全在 `D:\game\_re\frida_server\`，frida 客户端已装进 venv —— 先读 `D:\game\_re\TOOL_REGISTRY.md`，本地有就绝对不下载。

### 3.3 模拟器侧部署（以 MuMu 为例，雷电同理）

```bash
adb push frida-server-17.18.0-android-arm64 /data/local/tmp/fsrv
adb shell "su -c 'chmod 755 /data/local/tmp/fsrv'"
adb shell "su -c '/data/local/tmp/fsrv &'"
adb shell "ps -A | grep frida"      # 验证
adb forward tcp:27042 tcp:27042
```

**★ 通用踩坑（任何模拟器都适用）**：
- **frida-server 必须监听 `127.0.0.1`，不能用 `0.0.0.0`**：NAT 下 `0.0.0.0` 表现为 TCP 可连、
  afd 静默不响应、frida 报 `TransportError: connection closed`。最易被误判为 SELinux/权限问题。
- **不要用 `--policy-softener=internal`**：日志刷 SELinux 报错（无影响）且不需要，模拟器通常 Permissive。
- **adb server 会反复自杀 → forward 规则丢失**：把「起 fsrv → forward → frida 连接」放**同一个 Python 进程**；
  forward 完成后立刻 frida 连接，中途别插新 adb 调用。
- **开 Root**：不开则 `su` 不存在。
- **腾讯应用宝 Androws 不可用**（VirtualBox 壳 + MEmu x86 镜像、VM 启动报 `0x8007000D`、无 root）→ 改用 MuMu / 雷电。

### 3.4 hook 脚本模板要点（通用）

```js
// ★ 不要用 Java.perform 包裹！Unity 游戏早期无 ART，会静默失败
setImmediate(boot);

function boot() {
    const timer = setInterval(() => {
        const b = Module.findBaseAddress(SO);
        if (b !== null) { clearInterval(timer); main(b); }
    }, 1000);
}
function main(b) {
    Interceptor.attach(b.add(VA), { onEnter(args) {...}, onLeave(ret) {...} });
}
```

**★ 最高价值 hook 点：直接挂解压函数的 PLT 桩**（如 `bool ZLibDecompress(src,srcLen,dst,dstLen)`）
→ `onLeave` 时若 `ret != 0`，`args[2]` 就是**解压后的明文资源**，直接落盘，跳过手动解密。

**密钥 hook 点（按价值排序，通用模式）**：
1. `SetXxxDecryptKey` —— 参数直接是密钥（如 16 字节）
2. `InitXxxCryptor` —— cryptor 结构里 key / keystream 字段
3. `XxxCrypt` —— 可前后对比密文/明文

**★ spawn 模式才能真正抓到启动期资源加载**：游戏运行很久后 attach，大多资源早已读完，hook 一帧不触发。

### 3.5 地址计算（Houdini / ARM 转译环境 · 通用）

游戏运行在 **x86_64 容器 + Houdini ARM 转译**下：
- `Process.arch` 返回 **`x64`**（不是 arm64）
- 被映射的 `.so` 是 ARM64 ELF，映射到 x86 地址空间
- **base 必须运行时从 `Process.findModuleByName('libclient.so').base` 取**（EVE 实测 `0x72242000`）
- **偏移量与离线 ELF 的 VA 完全一致** → `runtime_addr = base + VA`

```javascript
const m = Process.findModuleByName('libclient.so');
const addr = m.base.add(0x2981ee0);   // VA 直接用
```

### 3.6 替代方案：不用 frida 读内存（通用兜底）

`/proc/<pid>/mem` 在 root + SELinux Permissive 下**可读**：
- 按 `/proc/<pid>/maps` 逐段 `dd if=/proc/pid/mem bs=4096 skip=<页号>`
- 读未映射页报 `I/O error` **属正常**，跳过即可
- 段内偏移需**页对齐**：`dd` 从 `页号*4096` 读，本地再切 `delta = 地址 % 4096`

---

## 四、离线解密（拿到密钥后 · 通用）

### XXTEA keystream 复现器（任何 XXTEA 加密资源通用）

```python
M32 = 0xffffffff
DELTA = 0x9E3779B9

def mx(sum_, y, z, p, e, key):
    t1 = (((z >> 5) ^ ((y << 2) & M32)) + ((y >> 3) ^ ((z << 4) & M32))) & M32
    t2 = ((sum_ ^ y) + (key[((p & 3) ^ e)] ^ z)) & M32
    return (t1 ^ t2) & M32

def gen_keystream(key, nrounds=6, nwords=1024):
    v = [0] * nwords
    s = 0
    for _ in range(nrounds):
        s = (s + DELTA) & M32
        e = (s >> 2) & 3          # ★ 必须 & 3，否则 IndexError
        for p in range(nwords):
            y = v[(p + 1) % nwords]
            z = v[(p - 1) % nwords]
            v[p] = (v[p] + mx(s, y, z, p, e, key)) & M32
    return v
```
自检：`key=[0,0,0,0]` → `ks[0:16] = f07af795dcb9a38d73d09965393c72fc`

### 解密 → 解压（通用模式）

```python
pt = bytes(c ^ ks[j & 0xFFF] for j, c in enumerate(ct))   # XOR
# 然后过容器头（如 CCZ）/ zlib / raw-deflate
```

**CCZ 容器格式（neox 系实例）**：
```
[+0x00] u32 magic = 0x215A4343
[+0x08] u32 checksum (大端)
[+0x0c] u32 outSize  (大端)
[+0x10] zlib 压缩数据
```
（其他引擎可能是不同容器头，先 dump 头几十字节对照，别假设统一格式。）

---

## 五、本机环境备忘（tankunsh · 通用参考）

| 项 | 值 |
|---|---|
| Python（托管） | `C:\Users\tankunsh\.workbuddy\binaries\python\versions\3.13.12\python.exe` |
| venv | `C:\Users\tankunsh\.workbuddy\binaries\python\envs\default`（已装 frida 17.18.0） |
| adb（官方） | `C:\Users\tankunsh\AppData\Local\Microsoft\WinGet\Packages\Google.PlatformTools_*\platform-tools\adb.exe` |

**★ Bash shim 完全不可用**（`ls`/`head`/`tail`/`dirname`/`mkdir` 全 exit 127）。
文件操作一律用 **Read/Write/Glob/Grep 工具或 PowerShell**；跑 Python 用绝对路径。
PowerShell stdout 有时不回显 → **写文件再 Read**。

**pull 文件名含 `?` 等特殊字符会失败** → 文件名只用 `[A-Za-z0-9_]`
