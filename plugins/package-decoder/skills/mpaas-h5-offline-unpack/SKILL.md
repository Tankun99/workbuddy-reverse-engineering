---
name: mpaas-h5-offline-unpack
description: 解包支付宝 mPaaS / Nebula / Tiny 系 App（铁路12306、支付宝生态小程序宿主、各类接入 mPaaS 的超级 App）内嵌的 H5 离线包并还原前后端契约。覆盖 .amr 三层嵌套容器（ZIP→TAR→源码树）解包、hpmfile.json 路由还原、`api:"..."` 统一 RPC 派发器契约抽取、AlipayJSBridge JSAPI 桥方法清单、以及"加固保护边界"对照实验。当用户给出 APK/ipa 或 .amr 文件，要求提取 H5 业务逻辑、页面清单、接口清单、前端路由，或判断某个加固 App 里哪些字符串没被保护时使用。
agent_created: true
---

# mPaaS / Alipay 系 H5 离线包解包与契约还原

一句话：**大多数 mPaaS 系 App 的真正业务逻辑躺在 `assets/**.amr` 里，而且完全没有加固。**
先拆包，再去啃 DEX —— 顺序反了会浪费大量时间。

## 何时用

- 目标 APK 里有 `assets/*.amr`、`assets/mriver/packages/*.amr`
- 需要 H5 页面清单 / 路由 / 接口清单 / JSAPI 清单
- 需要判断加固到底保护了哪些字符串（"加固边界对照实验"）

**不属于本技能**：纯原生 App（无 mPaaS）→ 用 `reverse-engineering-toolkit`。
游戏资源包（NPK/AssetBundle）→ 用 `neox-asset-toolchain`。

## 认出 mPaaS 系 App 的指纹

| 指纹 | 含义 |
|---|---|
| `assets/*.amr` | H5 离线包（本技能主目标） |
| `assets/mriver/packages/*.amr` | Tiny/AppX 小程序包 |
| `META-INF/services/com.mpaas.*` | mPaaS 组件 SPI 注册 |
| `META-INF/com.alipay.mobile_nebulaengine-build_version.properties` | Nebula H5 容器 |
| `assets/mpaas.properties` / `mpaas_netconfig.properties` | 网关配置 |
| 类名含 `com.alipay.mobile.h5container`、`com.alibaba.ariver` | H5 容器运行时 |
| 进程名 `:lite1..:lite5`、`:tools` | 多实例 H5 容器 |

## 三层嵌套容器结构（关键认知）

```
xxx.amr                     ZIP, deflate
 ├─ Manifest.xml            3 行：<uid>/<name>/<version>，不含路由
 ├─ CERT.json               Base64 定长签名（对应 assets/meta-data/rsa.pub）
 ├─ SIGN.json               部分小程序包才有
 └─ <appId>.tar             正文，标准 TAR
      ├─ hpmfile.json       路由/launchParams/host 三套域名
      └─ www/**             源码树（js/css/html/img）
```

⚠️ **最大的坑**：内层 `.tar` **不是 ZIP**。用 `zipfile` 去开必然报
`File is not a zip file`。必须用 `tarfile.open(fileobj=io.BytesIO(...), mode="r:")`。
另外 `pkg.tar` 常以 `ZIP_STORED` 存在外层，所以 `.amr` 的 `compress_size == file_size` 不代表没压缩。

## 用法

```bash
PY=<python 全路径>            # 见 references/env-notes.md

# 1) 盘点 + 解包
$PY scripts/amr_unpack.py <apk_or_dir> --out <输出目录>

# 2) 契约抽取（页面/RPC/JSAPI/字段）
$PY scripts/h5_contract.py <解包输出目录>

# 3) 抓运行时页面（静态包之外的那部分）
$PY scripts/fetch_remote_pages.py <url清单.txt> --dest <输出目录> --depth 1

# 4) 加固边界对照实验（可选，需原始 classes.dex）
$PY scripts/boundary_probe.py <classes.dex> --candidates candidates.json
```

四个脚本都**只读输入**（`fetch_remote_pages.py` 只写自己的输出目录），零第三方依赖。

## ⚠️ 静态包之外的页面：一定要关注

mPaaS 系 App 有相当一部分业务页**没打进 APK**，只在离线包里以 URL 形式引用
（如 `https://mobile.12306.cn/otsmobile/h5/otsbussiness/**`）。
这些页面往往承载**最核心的规则文本**（退改签费率、候补并发限制、跨境规则…）。

抓取两步走，缺一不可：

1. 从**已解出的离线包 + `assets/*.json` 配置**里提取 URL 引用 → 得到种子清单
2. 抓种子页 + **同源 JS/CSS**，再从 JS 里迭代发现新页面（一般 2~4 轮收敛）

**最大的坑：这些页面是 SPA 空壳。**
```html
<body><div id="app"></div></body>     <!-- 正文 0 字符 -->
```
正文全在同名 JS（`本名.<7位内容hash>.js`）里，实测 HTML 提取 0 字符、
JS 里能提取 499 条规则文本。**只抓 HTML 会以为页面是空的而放弃。**

资源文件名带内容 hash，不能拼固定名；相对链接要按页面 URL 用 `urljoin` 解析
（根目录页与子目录页的解析结果不同，404 多半源于此）。

## 输出怎么读

### `amr_unpack.py`
- 每个 `.amr` 解到 `<out>/<appId>/{Manifest.xml,CERT.json,src/**}`
- 汇总表给出每个包的 appId / 大小 / 文件数
- **appId 解析必须取 basename 的首个数字段**：`60000001_5.9.0.75.amr` → `60000001`。
  用 `\d+\.amr$` 会错截成 `75`（这是真实踩过的 bug）。

### `h5_contract.py`
四张表，按价值排序：

1. **路由表** — 读 `src/hpmfile.json`。注意 mPaaS 脚手架生成的模板里
   `launchParams.url` 恒为 `/www/index.html`，**不反映真实页面**，别当成路由清单。
2. **页面清单** — 145 个 `.html` 的场景很常见，页面名本身就是功能名
   （`refund-joint.html` = 联程退票）。这是最高信噪比的信息。
3. **RPC 契约** — 正则 `api\s*:\s*["']([A-Za-z][\w]{2,60})["']`。
   mPaaS 前端用统一派发器 `dispatch({method, api, data})`，`api` 值即业务操作名。
   同时抓 `method:"get|post"` 配对，可生成 OpenAPI 风格清单。

   ⚠️ **最容易犯的错**：不要用宽泛正则 `\(\s*0\s*,\s*\w+(\.\w+)*\s*\)\s*\(\s*["']…` 去抽调用点。
   那会把 `(0,o.getParam)("fromPage")` 这类 **URL 参数取值器**一并算进来 ——
   实测会让接口数从 65 虚高到 361。**必须按调用点函数名过滤**，
   排除 `getParam` / `getUrlParam` / `setUrlParam` / `getParsedParam` /
   `getMetaContent` / `Watch` / `pushOperationRecord`。
   只保留被压缩成 `.default` / `.rpc` / `.post` / `.get` / `.call` / `.send` 别名的真 RPC helper。

   另一个坑：**纯小写通用英文词必假**。`add`/`bind`/`login`/`ocr`/`decode` 在载荷里命中
   上千次，但它们只是普通英文字符串。统计"操作名是否留在原生明文里"时，
   必须只统计**含大写或下划线的独特名**，否则命中率会被噪声抬到 100%。

   还有：操作名可以是**点分全限定名**（`afterNate.confirmOrder`、`passenger.queryContact`）、
   可用三元表达式**运行时拼接**、可带 **`apiPrefix`** 指定命名空间（如 `com.cars.otsmobile`）。
   → **纯静态扫描无法穷尽操作名**，要如实说明这一点。

4. **JSAPI 桥** — 正则 `AlipayJSBridge\.call\(["']([\w.]+)["']`。
   自研桥方法名（如 `toast12306`）通常是 App 私有能力，直接暴露功能面。

## 加固边界对照实验（本技能最有价值的一招）

**不要问"这 App 加固了吗"，要问"加固保护了哪一层"。**

方法：选三组对照字面量，在原始载荷字节流上直扫，命中的**分布**就是策略指纹。

| 组 | 样本 | 典型结果 | 结论 |
|---|---|---|---|
| A | 自研业务**操作名** | 低命中 | 不持有/被保护 |
| B | 自研**类描述符** | 高命中 | 类名留存 |
| C | 第三方框架标识 | 高命中 | 框架层不加固 |
| D | 自研 **JSAPI 桥方法名** | 高命中 | 被原生注册故留存 |

**关键判读规则**：A 组低命中**不能直接推出"被加密"**。有两种截然不同的原因：

1. **策略性不存在** —— 原生侧只做透明转发，不需要持有操作名常量（正常架构）。
2. **被加密/剥离** —— 操作名本该存在但被壳拿掉了。

区分方法：看 A 组命中项的**偏移分布**。若少数命中项集中落在高可打印区（字符串池岛），
说明该存的原生引用都在，缺失项属于情形 1；若连"必须原生实现"的操作名也 0 命中，
则属情形 2。

配套的**可打印率分区扫描**用来找明文岛：按 1 MB 块统计可打印字符占比，
>75% 的块是字符串池密集区，0.0% 的块是完全加密区。

## 关键判断

**先给"业务逻辑在不在 H5 层"的结论，再决定要不要投入啃 DEX。**

- mPaaS 系 App 的 H5 层通常承载 60%~80% 的业务面，且**零加固**。
  先把这层拿满，往往已经能满足"理解业务流程 / 设计工具"的目标。
- 部分业务页**没打进包**，只在 H5 里以 URL 形式引用（如
  `mobile.<domain>/otsmobile/h5/otsbussiness/**`），需要联网抓取才能补齐。
  静态分析要**明确标注这部分为缺口**，不能假装覆盖完整。
- 动态发布路径 `mdsweb/<tenantId>-product-<name>/` 与 `mcube/<tenantId>_<env>/`
  是 mPaaS 的 MDS / mcube 资源寻址，可据此判断资源是包内还是运行时下载。

## 参考

- `references/env-notes.md` — 各平台的 Python 路径、输出重定向陷阱、调试脚本报错的办法
- `references/artifact-map.md` — mPaaS 常见文件/目录语义速查（hpmfile.json、mdsweb、mcube、appx、mriver 等）
