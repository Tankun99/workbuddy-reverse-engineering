# 环境注意事项（Windows / 本项目实测）

## Python 路径

不要依赖裸命令 `python`/`python3`。用全路径：

| 用途 | 路径 |
|---|---|
| 托管解释器（优先） | `C:\Users\tankunsh\.workbuddy\binaries\python\versions\3.13.12\python.exe` |
| 系统回退 | `C:\Python314\python.exe` |

本技能三个脚本**零第三方依赖**，纯标准库，任何 3.8+ 解释器都能跑。
不要为它装 `pyaxmlparser`/`androguard` —— 实测在隔离环境里装不上，且不必要。

## 输出捕获的三个陷阱

### 1. Bash 工具（Git Bash shim）

每次调用都会打印：

```
shell-runtime-bash-env.sh: line 3: dirname: command not found
shell-runtime-bash-env.sh: line 3: cd: null directory
```

**这是 shim 的噪音，命令本身正常执行**，直接忽略。
但要注意：**shim 里 `ls`/`mv`/`head`/`tail`/`mkdir` 可能不可用**，别用它们做逻辑判断。

### 2. PowerShell 的 stdout 不回显

`powershell -c "python -c 'print(1)'"` 常常**什么都不返回**（exit code 0 但无输出）。
这不是脚本失败，是 PowerShell 工具的 stdout 采集问题。

**绕过方式（二选一）：**
- 让脚本自己把结果写入 UTF-8 文件，再用 Read 工具读文件 ← **推荐**
- 改用 Bash 工具跑 `python <<'PY' ... PY` heredoc，stdout 能正常看到

### 3. PowerShell 的 `>` 和 `Tee-Object` 写的是 UTF-16

```
& python script.py > log.txt          # log.txt 是 UTF-16LE
```

Read 工具会把它判为二进制，报 `Cannot display content of binary file`。
**不要用 PowerShell 重定向抓 Python 输出。**

## 看不见 Python 报错怎么办

脚本崩了但看不到 traceback（因为 stdout 被吞了）：

```bash
python -c "import traceback,runpy
try:
    runpy.run_path(r'D:\path\to\script.py', run_name='__main__')
except Exception:
    open(r'D:\path\to\tb.txt','w',encoding='utf-8').write(traceback.format_exc())"
```

然后 Read `tb.txt`。这是本项目最常用的调试手法。

## 文件操作

- 文件搜索用 Glob，内容搜索用 Grep，读文件用 Read —— 不要用 shell 的 `find`/`grep`/`cat`
- 写文件用 Write/Edit —— 不要用 `echo >` / `Set-Content`
- 路径一律给**绝对路径**，反斜杠在 JSON 参数里要转义
