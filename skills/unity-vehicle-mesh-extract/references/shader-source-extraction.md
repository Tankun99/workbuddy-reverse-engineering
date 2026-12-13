# 着色器源码提取（Unity 玩家构建）

从 `data.unity3d` 里把 shader 的真实 GLSL 源码完整扒出来。
**实测可 174/177 命中**，产出 33001 段程序 / 244.5 MB 可读源码。

---

## 一、核心结论（先看这个）

> **ShaderLab 源码（`m_Script`）确实被剥离，但编译产物里的 GLSL 是纯文本，可以直接解码。**

Unity 玩家构建里的 `Shader` 资产有三个关键字段：

| 字段 | 状态 | 说明 |
|---|---|---|
| `m_Script` | ❌ `None` | ShaderLab 源码被剥离 —— 这就是"shader 源码拿不到"的由来 |
| `m_ParsedForm` | ✅ 保留 | 解析后的结构：Properties / SubShader / Pass / 渲染状态 / Tags / 关键字 |
| `compressedBlob` | ✅ 保留 | 按平台**分段 LZ4** 压缩的编译产物 |

**关键点**：Android 构建的 shader 平台是 `kShaderCompPlatformGLES3Plus`，
Unity 存进 blob 的是 **HLSLcc 转译后的 GLSL 文本**，不是二进制字节码。
所以解压后 `搜 #version 300 es` 直接命中源码。

```
#ifdef VERTEX
#version 300 es

#define HLSLCC_ENABLE_UNIFORM_BUFFERS 1
...
uniform mediump vec3 _WaterFullColor;
uniform mediump vec4 _WaterParams;
void main() { ... }
```

---

## 二、正确做法（三步）

### 1. 逐平台分段 LZ4 解压

```python
import UnityPy
from UnityPy.helpers import CompressionHelper

env = UnityPy.load(UNITY3D)
for obj in env.objects:
    if obj.type.name != 'Shader':
        continue
    d = obj.read()
    blob = bytes(d.compressedBlob)
    for i in range(len(d.platforms)):
        cl = d.compressedLengths[i]; dl = d.decompressedLengths[i]; of = d.offsets[i]
        # 每项可能是 list（多阶段 shader），要分别取值
        cls = cl if isinstance(cl, (list, tuple)) else [cl]
        dls = dl if isinstance(dl, (list, tuple)) else [dl]
        ofs = of if isinstance(of, (list, tuple)) else [of]
        for j in range(len(cls)):
            raw = blob[ofs[j]:ofs[j] + cls[j]]
            data = CompressionHelper.decompress_lz4(raw, dls[j])
```

⚠️ `compressedLengths` / `decompressedLengths` / `offsets` 的元素**可能是 list**（多阶段），
按标量处理会漏掉后面的阶段。

### 2. 抽可打印连续段

GLSL 全是可打印 ASCII + `\t\n\r`，所以整段程序是一个连续可打印 run：

```python
runs = re.findall(rb'[\x09\x0a\x0d\x20-\x7e]{64,}', data)
```

### 3. 按 stage 守卫切分程序

每个程序以 `#ifdef VERTEX` / `#ifdef FRAGMENT` 开头：

```python
STAGE_RX = re.compile(rb'#ifdef\s+(VERTEX|FRAGMENT|GEOMETRY|HULL|DOMAIN)\b')
VER_RX   = re.compile(rb'#version\s+\d+\s+es')

idxs = [m.start() for m in STAGE_RX.finditer(text)]
for i, s in enumerate(idxs):
    e = idxs[i+1] if i+1 < len(idxs) else len(text)
    seg = text[s:e]
    if VER_RX.search(seg) and len(seg) > 200:      # 过滤空壳
        save(seg)
```

---

## 三、★ 不要走 UnityPy 的 `ShaderConverter`（会拿到空壳）

`UnityPy.export.ShaderConverter.export_shader()` 在 GLES 分支里确实写了
`bytes(self.m_ProgramCode).decode("utf8")` —— 思路对，但**本作（Unity 2022.3）拿不到程序体**。

原因：它依赖 `SerializedPass.progVertex.m_SubPrograms` 非空，
而 **Unity 2022 改了序列化布局** —— 实测：

```
progVertex = SerializedProgram(m_SubPrograms=[], m_CommonParameters=SerializedProgramParameters(
                 m_BufferParams=[], m_ConstantBufferBindings=[BufferBinding(m_Index=0, m_NameIndex=1, ...)], ...))
m_ProgramMask = 6
```

`m_SubPrograms` **是空列表**，于是 `ConvertSerializedPass` 里
`if len(m_Passe.progVertex.m_SubPrograms) > 0:` 判假 → **一个 `Program "vp"` 块都不输出**，
只剩 `GpuProgramID 12345` 一行。

**结论**：`ShaderConverter` 只用它生成 **ShaderLab 外壳**（Properties/SubShader/Pass/渲染状态），
程序体必须自己解 blob。

**顺带**：`ShaderConverter.export_shader()` 直接跑还会因 `ShaderProgram()` 解析越界而抛
`unpack_from requires a buffer of at least N bytes`。约 1/5 的 shader 会失败（177 个里 33 个），
但不影响外壳导出 —— 逐 shader try/except 即可。

---

## 四、能拿到什么 / 拿不到什么

### ✅ 完整保留
- **全部 uniform 名**（`_WaterFullColor` / `_CamoTex` / `_DamageTex` / `_BloomIntensity` …）
- **纹理槽名**、**varying 名**
- **算法逻辑** —— 菲涅尔、反射 LOD、HDR 解码、光照链路，全在
- **关键字组合**（`#ifdef` 分支）—— 可见原作的 multi_compile 维度
- **ShaderLab 外壳**：Properties / SubShader / Pass / ZWrite / Cull / Tags / Queue / LOD

### ❌ 拿不到
- **原作者的变量名** —— HLSLcc 压成 `u_xlat0` / `u_xlat16_1`（寄存器名）
- 原始 HLSL 写法（数学被展开、常量折叠）
- `Properties` 块常为空 —— 自定义 shader 的参数多靠脚本 `Material.SetVector` 传，
  正式参数名去 GLSL 的 `uniform` 声明里找

> **定位**：语义 100% 可读、可完整还原算法与参数，但不是逐字符的原稿。

---

## 五、产出组织（实战建议）

变体爆炸是最大噪声：`Environment/LitSpecularBump` 一个 shader 就有 **7402 段**程序
（关键字组合的笛卡尔积）。

**读源码只读「最完整的片元程序」**：

```python
frag_items = [(f, open(f).read()) for f in files if f.endswith('.frag')]
largest = max(frag_items, key=lambda x: len(x[1]))     # ← 读这个
```

⚠️ **别读最短的** —— 最短的通常是**阴影投射 Pass**（只有 3 个 uniform），
会让你误以为这个 shader 参数很少。这是实际踩过的坑。

组织方式：
```
<out>/glsl/<Shader名>/<Shader>_NN.vert|frag   全部变体
<out>/<Shader>.shader                         ShaderLab 外壳
<out>/_GLSL_INDEX.tsv                         索引：程序数 / uniform 并集 / largest_frag 文件名
<out>/PARAM_DICT.md                           参数词典（按用途分组）
<out>/PRIORITY.md                             移植优先级
```

`_GLSL_INDEX.tsv` 里必须带 **`largest_frag` 列**（文件名），否则使用者不知道读哪个。

---

## 六、跨平台注意

| 平台 | blob 内容 | 能否拿到源码 |
|---|---|---|
| Android (GLES3Plus) | **GLSL 文本** | ✅ 直接解码 |
| iOS (Metal) | Metal 源码文本（前面有个 `0xF00DCAFE` 头 → 跳过 offset → 读 null 结尾 entry 名 → 剩下是源码） | ✅ |
| Windows (D3D11) | DXBC 字节码 | ❌ 只能反汇编 |
| Vulkan/SPIR-V | SPIR-V 字节码 | ⚠️ 需 SPIRV-Cross 反编译 |

判断方法：读 `d.platforms`，对照 `ShaderCompilerPlatform` 枚举。
移动包（Android）通常就是最优情况。

---

## 七、一行命令验证可行性

拿到 shader 后先跑这个，能立刻判断有没有源码：

```python
blob = bytes(d.compressedBlob)
dec = CompressionHelper.decompress_lz4(blob[0:len(blob)], d.decompressedLengths[0])
print(dec[:96].hex())
print(b'#version' in dec, dec.count(b'void main'))
```

只要 `#version` 命中且 `void main` 计数 > 0，就一定能提出源码。
