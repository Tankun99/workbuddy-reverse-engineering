---
name: unity-il2cpp-frida-extract
description: 从 Unity IL2CPP / 腾讯 neox 引擎手游 APK 中动态提取加密资源（模型/贴图/配置）的完整实战流程。当需要逆向 Unity 手游、APK 内资源被 XXTEA/AES/RC4 加密无法静态解开、需要 hook libclient.so 拿密钥、或要在 MuMu/雷电模拟器上跑 frida-server 时使用。包含：APK 容器(.idx/.wpk/1DPW)解析、neox 加密分发表定位、XXTEA keystream 复现器、Frida hook 脚本模板、模拟器部署与 ABI 判定、GitHub/PyPI 国内镜像加速。
agent_created: true
---

# Unity IL2CPP 手游加密资源动态提取

本机（tankunsh）逆向 EVE Echoes (`com.netease.EVE`, 又称 g85) 时沉淀的完整流程。适用于任何 Unity IL2CPP + 自研引擎加密容器的游戏。

## 何时用这个技能

- APK 内资源是加密容器（二进制魔数 + 高熵数据），静态解不开
- `.so` 巨大（几十 MB）、符号被加扰、关键函数没有直接调用者（函数指针表分发）
- 需要在模拟器里跑游戏 + 注入 hook 拿运行时密钥

---

## 一、静态侦察：先确认加密算法（别急着上 Frida）

### 1.1 定位 `.so` 并解析 ELF

```python
# 手写 ELF64 解析（本机 pyelftools 不可用，全部手写）
# 关键：DYNAMIC 段里的 SYMTAB/STRTAB/RELA/JMPREL
```

**★ 血泪教训**：`dynsym` 的**符号顺序被加扰**，按 index 查会错位。
必须**按名字搜符号**拿 `st_value`：

```python
# 遍历所有有效符号，建 name -> st_value 映射，再按名字查
```

### 1.2 找加密算法特征

| 算法 | 特征 | 实例 |
|---|---|---|
| **XXTEA** | `delta = 0x9E3779B9`，**AArch64 下由 `mov w11,#0x79b9` + `movk w11,#0x9e37,lsl#16` 构造** | EVE ✅ |
| AES | 搜索 S-box（`0x63,0x7c,0x77,0x7b...`） | — |
| RC4 | 256 字节初始 S-box `00 01 02 ... FF` | — |

**★ 关键陷阱**：XXTEA 的 `0x9E3779B9` **在二进制里搜不到字面量**（因 movz+movk 拆分构造）。
不要因为搜不到就放弃 —— 要反汇编可疑函数看指令序列。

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

```python
# 在 .rela.dyn 里找 type==257 且 addend 落在关键函数地址区间的项
# 表地址 = r_offset，项值 = addend
```

EVE 实测结果：
```
Encrypt 表 @0x3963bb8:
  [0] SimpleCrypt  [1] RC4Crypt  [2] AESEncrypt
Decrypt 表 @0x3963cb8:
  [0] SimpleCrypt  [1] RC4Crypt  [2] AESDecrypt
Decompress 表 @0x3963eb8:
  [0] ZLibDecompress ★  [1] LZ4Decompress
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

拿到 PLT 映射后，就能把 `bl #0x355fba0` 翻译成 `ZLibDecompress()` —— **这一步价值极高**。

---

## 二、判断 .so 是否被加密（快速否证法）

**测试 zlib**：
```python
# 扫描 78 9c / 78 01 / 78 da，对每块试解压
# 若命中数 ≈ 文件大小 / 65536 * 3，那是随机巧合，不是 zlib 流
```

**测试容器魔数**：搜 `CCZ!` / `NeoX` / `.gim` / `.mesh` 的实际字节序形态。

**熵分析**：真加密数据熵 ≈ 7.99；压缩数据熵略低但可打印率低。

---

## 三、动态提取：Frida + 模拟器

### 3.1 ABI 判定（决定用哪个 frida-server）

```python
import zipfile
z = zipfile.ZipFile(apk)
from collections import Counter
c = Counter(n.split('/')[1] for n in z.namelist() if n.startswith('lib/') and n.endswith('.so'))
# {'arm64-v8a': 34}  →  只有 arm64
```

**★ 关键**：很多国产手游**只有 arm64-v8a**（无 x86）。
MuMu/雷电 是 x86 宿主，但开 **ARM 转译**后游戏进程**仍以 arm64 运行** →
- 要用 **`frida-server-*-android-arm64`**
- `.so` 的内存偏移**不变**，hook 脚本里的 VA 可直接用

### 3.2 下载（国内加速）

| 资源 | 源 | 备注 |
|---|---|---|
| Python 包（frida 等） | `https://mirrors.aliyun.com/pypi/simple/` | PyPI 直连常超时，阿里云 2 分钟 |
| GitHub Release | `https://ghfast.top/https://github.com/...` | 直连常 `RemoteDisconnected`，加前缀 15 秒 |

```bash
pip download frida --no-deps -d <dir> -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com
```

frida 版本要与 server 严格一致（如都是 17.18.0）。

**★ 本地已备，免下载**：frida-server 17.18.0 四种 ABI 在 `D:\game\_re\frida_server\`，venv 已装 frida 客户端 —— 见 `D:\game\_re\TOOL_REGISTRY.md`。

### 3.3 模拟器侧部署

```bash
adb push frida-server-17.18.0-android-arm64 /data/local/tmp/fsrv
adb shell "su -c 'chmod 755 /data/local/tmp/fsrv'"
adb shell "su -c '/data/local/tmp/fsrv &'"
adb shell "ps -A | grep frida"      # 验证
adb forward tcp:27042 tcp:27042
```

**MuMu 要点**：
- 多开器 → 设置 → **开 Root**（不开则 su 不存在）
- adb 端口通常 **16384**（多开递增 16416/16448）
- 自带 adb 在 `<安装目录>\shell\adb.exe`

### 3.4 hook 脚本模板要点

```js
// ★ 不要用 Java.perform 包裹！Unity 游戏早期无 ART，会静默失败
setImmediate(boot);

function boot() {
    // 轮询等 .so 加载（最多 120s）
    const timer = setInterval(() => {
        const b = Module.findBaseAddress(SO);
        if (b !== null) { clearInterval(timer); main(b); }
    }, 1000);
}

function main(b) {
    Interceptor.attach(b.add(VA), { onEnter(args) {...}, onLeave(ret) {...} });
}
```

**★ 最高价值 hook 点：直接挂 `ZLibDecompress` 的 PLT 桩**
签名：`bool ZLibDecompress(const char* src, size_t srcLen, char* dst, size_t dstLen)`
→ `onLeave` 时若 `ret != 0`，`args[2]` 就是**解压后的明文资源**，直接落盘。
**这一招能跳过手动解密，一步拿到明文。**

密钥 hook 点（按价值排序）：
1. `SetCczDecryptKey` —— 参数直接是 16 字节密钥
2. `InitCczCryptor` —— cryptor 结构：`+0x00 key[16]`，`+0x10 keystream[4096]`
3. `CczCrypt` —— `data[i] ^= ks[i & 0x3ff]`，可前后对比

---

## 四、离线解密（拿到密钥后）

### XXTEA keystream 复现器（已跑通）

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

### 解密 → 解压

```python
pt = bytes(c ^ ks[j & 0xFFF] for j, c in enumerate(ct))   # XOR
# 然后过 CCZ 容器 / zlib / raw-deflate
```

CCZ 容器格式（neox）：
```
[+0x00] u32 magic = 0x215A4343
[+0x08] u32 checksum (大端)
[+0x0c] u32 outSize  (大端)
[+0x10] zlib 压缩数据
```

---

## 五、本机环境备忘（tankunsh）

| 项 | 值 |
|---|---|
| Python（托管） | `C:\Users\tankunsh\.workbuddy\binaries\python\versions\3.13.12\python.exe` |
| venv | `C:\Users\tankunsh\.workbuddy\binaries\python\envs\default`（已装 frida 17.18.0） |
| Node | `C:\Users\tankunsh\.workbuddy\binaries\node\versions\22.22.2-3\node.exe` |
| adb（官方） | `C:\Users\tankunsh\AppData\Local\Microsoft\WinGet\Packages\Google.PlatformTools_*\platform-tools\adb.exe` |
| 引擎数据（应用宝） | `D:\AndrowsData\`（`app\logs\` 日志量最大最有价值） |

**★ Bash shim 完全不可用**（`ls`/`head`/`tail`/`dirname` 全 exit 127）。
文件操作一律用 **Read/Write/Glob/Grep 工具或 PowerShell**；跑 Python 用绝对路径。
PowerShell stdout 有时不回显 → **写文件再 Read**。

**❌ 已踩坑：腾讯应用宝 Androws 模拟器不可用于 Frida**
- 它是 VirtualBox 壳 + MEmu 的 Android x86 镜像
- VM 启动报 `0x8007000D 'Neither Uefi nor LinuxKernelDirect defined'`（HCS 配置无效）
- 镜像基于 MEmu 商用版，**无 root**
- 结论：**改用 MuMu / 雷电**

---

## 六、标准作业顺序（SOP）

1. **静态**：解 `.so` → 按名搜符号 → 找加密算法 → 解析 PLT 拿函数名
2. **否证**：测 zlib/魔数/熵，确认是不是真加密
3. **定位**：找分发表 + 密钥入口函数 VA
4. **准备**：判 APK ABI → 下对应 frida-server → 装模拟器开 root
5. **动态**：部署 frida-server → 挂 `ZLibDecompress`（首选）+ 密钥入口
6. **离线**：用密钥跑 keystream → XOR → 解压 → 拿明文资源
7. **转换**：写目标格式转换器 → 输出

**经验**：第 5 步的「直接挂 ZLibDecompress」比「拿密钥再离线解」**更快更稳** —— 能一步到位。
两条路都留着，互为备份。
