---
name: mumu-frida-connect
description: 在 MuMu 模拟器（网易 neox/Unity 手游、x86_64 + Houdini 转译环境）上打通 frida-server 的完整可靠流程与踩坑清单。当需要 attach/spawn 安卓手游进程做动态 hook、frida 报 TransportError "connection closed"、enumerate_processes 失败、adb forward 规则丢失、或需要从内存提取加密资源时使用。
agent_created: true
---

# MuMu 模拟器 frida-server 打通手册

## 核心结论（血泪换来的）

**1. frida-server 必须监听 `127.0.0.1`，不能用 `0.0.0.0`。**
```bash
# ✗ 错误 —— 在 MuMu NAT 下表现为「TCP 可连、afd 静默不响应、frida 客户端 connection closed」
fsrv -D -l 0.0.0.0:27042 -d <dir> -P

# ✓ 正确
fsrv -D -l 127.0.0.1:27042 -d <dir> -P
```
症状：`netstat` 显示 `0.0.0.0:27042 LISTEN`、`connect()` 返回 OPEN、但 `recv()` 永远超时，
frida Python 报 `TransportError: connection closed`。**这是最容易被误判为 SELinux/权限问题的坑。**

**2. 不要用 `--policy-softener=internal`。** 它会在日志刷
`Unable to save SELinux policy to the kernel: Permission denied`（无实际影响），
且不需要 —— MuMu 通常 `getenforce` = Permissive。

**3. fsrv 以什么身份跑都可以，root 或游戏 uid 都行**（SELinux Permissive 下无域隔离）。
`run-as <pkg> sh -c '...'` 方式仍推荐，因为能写 app 私有目录。

**4. adb server 会反复自杀 → 所有 forward 规则丢失。**
必须用 `Popen` 持有一个常驻 server，且 **forward 完成后立刻做 frida 连接，中途不要插入新的 adb 调用**。
更稳的做法：把「起 fsrv → forward → frida 连接」全部放在**同一个 Python 进程**里。

**5. adb 用 MuMu 自带的**：`D:\mumu\MuMuPlayer\nx_main\adb.exe`
（platform-tools 的 adb 也能用，但 MuMu 自带的与模拟器版本最匹配）

**6. 设备连接**：`adb connect 127.0.0.1:16384`（主实例）、`127.0.0.1:7555`（备）

**7. spawn 模式才能真正抓到启动期资源加载。**
游戏运行很久后 attach，大多资源早已读完，hook 一帧都不触发。

## 标准启动流程

```python
import subprocess, time
ADB = r"D:\mumu\MuMuPlayer\nx_main\adb.exe"
DEV = "127.0.0.1:16384"
PKG = "com.netease.EVE"
PORT = 27042

def R(a, t=90):
    p = subprocess.run([ADB] + a, capture_output=True, timeout=t)
    return p.stdout.decode('utf-8','replace').strip(), p.stderr.decode('utf-8','replace').strip()

R(['start-server'])                       # ★ 保持这一进程存活
R(['connect', DEV]); time.sleep(1)

# fsrv：127.0.0.1 + 后台 + 不用 policy-softener
R(['-s', DEV, 'shell', 'pkill -9 -f fsrv']); time.sleep(1)
R(['-s', DEV, 'shell',
   'setsid /data/local/tmp/fsrv -D -l 127.0.0.1:27042 -d /data/local/tmp/fd -P '
   '>/dev/null 2>/data/local/tmp/p.log & echo OK'])
time.sleep(3)

R(['-s', DEV, 'forward', '--remove-all'])
R(['-s', DEV, 'forward', 'tcp:27042', 'tcp:27042'])

import frida
dev = frida.get_device_manager().add_remote_device('127.0.0.1:27042')
print(len(dev.enumerate_processes()))     # ★ 应返回 80+ 进程
```

## attach 已知 pid

```python
pid = int(R(['-s', DEV, 'shell', 'pidof ' + PKG])[0].split()[0])
sess = dev.attach(pid)
sc = sess.create_script(open('hook.js', encoding='utf-8').read())
sc.on('message', lambda m, d: print(m))
sc.load()
```

## spawn 抓启动期（推荐用于资源解密）

```python
R(['-s', DEV, 'shell', 'am force-stop ' + PKG]); time.sleep(3)
spawn_pid = dev.spawn(PKG)
sess = dev.attach(spawn_pid)
sc = sess.create_script(js); sc.on('message', cb); sc.load()
dev.resume(spawn_pid)     # ★ 装好 hook 再 resume
```

## 地址计算（Houdini 环境特别注意）

游戏运行在 **x86_64 容器 + Houdini ARM 转译**下：
- `Process.arch` 返回 **`x64`**（不是 arm64）
- `libclient.so` 是 ARM64 ELF，被映射到 x86 地址空间
- **base 需运行时从 `Process.findModuleByName('libclient.so').base` 取**（实测 `0x72242000`）
- **偏移量与离线 ELF 的 VA 完全一致** → `runtime_addr = base + VA`

```javascript
const m = Process.findModuleByName('libclient.so');
const addr = m.base.add(0x2981ee0);   // VA 直接用
```

## 替代方案：不用 frida 读内存

`/proc/<pid>/mem` 在 root 下**可读**（SELinux Permissive 时）。
- 按 `/proc/<pid>/maps` 逐段 `dd if=/proc/pid/mem bs=4096 skip=<页号>`
- 读未映射页会报 `I/O error`，**属正常**，跳过即可
- 段内偏移需**页对齐**：`GIM 实际位置 = 段起始 + grep偏移`，`dd` 从 `页号*4096` 读，本地再切 `delta = 地址 % 4096`

## 本机环境速查

| 项 | 值 |
|---|---|
| adb | `D:\mumu\MuMuPlayer\nx_main\adb.exe` |
| 设备 | `127.0.0.1:16384` / `127.0.0.1:7555` |
| venv | `C:\Users\tankunsh\.workbuddy\binaries\python\envs\default\Scripts\python.exe` |
| fsrv(x86_64) | `D:\game\_re\frida_server\frida-server-17.18.0-android-x86_64` |
| 设备 fsrv | `/data/local/tmp/fsrv` |
| 工具总清单 | `D:\game\_re\TOOL_REGISTRY.md`（frida-server 四 ABI / apktool / keystore 本地已备，**免下载**） |

## 环境限制

- **本机 bash 严重残缺**（`ls/cd/dirname/head/tail/cat/grep/awk` 全 not found）
  → 所有逻辑走 venv Python 绝对路径；文件操作优先用 Read/Write/Glob 工具
- pull 文件名含 `?` 等特殊字符会失败 → 文件名只用 `[A-Za-z0-9_]`
