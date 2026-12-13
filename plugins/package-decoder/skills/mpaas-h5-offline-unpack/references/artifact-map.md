# mPaaS 文件 / 目录语义速查

## 离线包相关

| 路径 | 语义 |
|---|---|
| `assets/*.amr` | H5 离线包。三层嵌套：ZIP → `Manifest.xml`/`CERT.json`/`SIGN.json` + `<appId>.tar` |
| `assets/mriver/packages/*.amr` | Tiny/AppX 小程序包 |
| `<appId>.tar` | 离线包正文，**标准 TAR，不是 ZIP**。用 `tarfile` |
| `hpmfile.json` | 包内清单：`appid`/`name`/`version`/`launchParams`/`host{dev,test,online}`/`build` |
| `CERT.json` | 对 `.tar` 与 `Manifest.xml` 的 Base64 定长签名 |
| `SIGN.json` | 部分小程序包额外的签名 |
| `assets/meta-data/{manifest.mf,rsa.pub,rsa.sig}` | 离线包校验用：清单 + RSA-2048 公钥（`N=`/`E=010001`）+ 256B 签名 |
| `src/www/**` | 业务源码树（js/css/html/img） |
| `src/appx/`、`appx-ng/`、`appx-t2/` | Tiny/AppX 小程序运行时（三代：旧 / NG / T2），含 `af-appx.min.js`、`worker.min.js`、`appx-portal.min.js` |
| `src/mobile.<域名>/otsmobile/app/mdsweb/<tenantId>-product-<name>/` | **MDS 动态发布**资源（vue/fsc/trace 等共享依赖） |
| `src/mobile.<域名>/mcube/<tenantId>_<env>/` | **mcube 离线包服务**资源（字库、ECharts 等） |

### appId 命名习惯（12306 实例）

| 段 | 用途 |
|---|---|
| `60000001`–`60000016` | 业务主包（查询下单 / 行程服务 / 订单退改 / 登录风控 / 乘车人 / 会员积分 / 快递凭证 / 候补抢票 …） |
| `70000001`–`70000005` | 共享依赖（Vue、字库、ECharts），无业务逻辑 |
| `666xxxxx`、`686xxxxx` | Tiny 小程序运行时与小程序业务包 |

## 前端契约相关

| 形态 | 含义 |
|---|---|
| `dispatch({method:"get", api:"queryLeftTicket", data:{...}, cacheDataKeys:[...]})` | **统一 RPC 派发器**。`api` 值 = 业务操作名，由原生 mPaaS RPC 层实现并转发 |
| `AlipayJSBridge.call("toast12306", {...}, cb)` | H5 → 原生能力调用（JSAPI 桥） |
| `AlipayJSBridge.call("getConfig", ...)` | mPaaS 标准桥方法（框架自带） |
| `alipay.kylinbridge/?data=` | 本地调试桥 |
| `hpm.local.alipay.net` | 本地离线包调试域 |

## 宿主识别

| 指纹 | 含义 |
|---|---|
| `com.secneo.apkwrapper.{AP,AW,CP,H,a}` | **梆梆安全**加固壳（DexHelper + DexVMP），5 个类 |
| `###HAVEX86###` / `###SOPHIX###` | 梆梆的加固标记 |
| `libDexHelper*.so` / `libdexvmp.so` / `libdexjni.so` | 梆梆壳的原生模块 |
| `com.alibaba.ariver` | Nebula/H5 容器运行时（Alipay 系） |
| `com.alipay.mobile.h5container` | H5 容器 |
| `:lite1`–`:lite5`、`:tools` | mPaaS 多实例 H5 容器进程 |
| `com.mpaas.<x>-build_version.properties` | mPaaS 组件版本标记（在 `META-INF/`） |
| `META-INF/services/com.mpaas.core.spi.MpaasComponentSpi` | mPaaS 组件 SPI 注册表 |
| `assets/mpaas.properties` / `mpaas_netconfig.properties` | 网关与网络配置（常含明文域名与 GM 算法声明） |

## 常见加固与保护的取舍

**同梆梆/360/腾讯这类壳，通常只保护应用自有代码，不保护：**

- 第三方 SDK（mPaaS、OkHttp、Kotlin、HMS…）的字符串
- 资源文件（`assets/**`、`res/**`）—— **离线包就是从这里白拿**
- `AndroidManifest.xml`、`resources.arsc` 里的 meta-data 常量
- 类描述符（异常表和调试信息里会留下）

**会被保护/搬走的：**

- 业务 DEX 的**结构表**（`string_ids`/`type_ids`/`method_ids`）—— 运行时由 native 重建
- 部分方法体的字节码
- 少数敏感字符串

→ 所以正确策略是：**先吃资源层和第三方库层，再啃业务 DEX**。
