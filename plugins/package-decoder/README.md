# Package Decoder（破壁人）

游戏安装包解码专家——擅长安装包的资源结构解析、剖析与复用。

## 类型

Agent 型（单个 AI 专家）

## 功能

- **容器拆解与解密**：NPK 类资源包（XOR+zstd）、三层嵌套加密（RSA-4096 + 自研流密码 + zstd）破解、公钥穷举验证、流密码逐指令还原
- **资源格式逆向**：`.mesh` 三种布局、`.gim`/`.mtg` 属性容器、DDS（BC1/BC3/BC7）、marshal 字节码、自研 VM 反汇编
- **无损导出与复用**：直接读引擎原始资源导出 glTF 2.0（坐标换手、ORM 零重排、蒙皮零漂移校验）、DDS → PNG、配置表 → TSV
- **自检与验证体系**：每层结构自洽等式、Blender 正交渲染验证、端到端自检脚本

方法论与工具链源自网易 NeoX 引擎手游《星际猎人》完整逆向实战：解开 20141 个加密条目、1615 个 .mesh 网格 100% 解析、129 型舰船无损导出。完整知识库在 `E:\t-game\jinyan`。

## 使用示例

- 解析这个游戏安装包，梳理里面的资源结构和格式
- 把 .npk 包里的舰船模型无损导出为 glTF，可直接导入引擎
- 这个二进制格式怎么解析？帮我找自洽约束验证假设

## 头像

头像已自动生成在 `avatars/` 目录下。如需替换为自定义头像，要求：
- 格式：PNG（推荐）或 JPG
- 尺寸：512×512 px
- 大小：单张不超过 500KB

## 安装

将专家包目录放到专家目录下：

```
C:\Users\tankunsh\.workbuddy\plugins\marketplaces\my-experts\plugins\package-decoder\
```

然后运行注册命令使其可见：

```bash
python3 scripts/register_expert.py <expert-dir>
```

## 打包分享

```bash
zip -r package-decoder.zip package-decoder/
```
