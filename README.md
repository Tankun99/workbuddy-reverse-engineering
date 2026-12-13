# WorkBuddy 逆向技能包

本仓库归档 WorkBuddy 的「墨石」与「破壁人」专家插件，以及用户级逆向技能。入口见 [reverse-engineering-router](skills/reverse-engineering-router/SKILL.md)。

| 内容 | 位置 |
| --- | --- |
| WorkBuddy 市场清单 | [.codebuddy-plugin/marketplace.json](.codebuddy-plugin/marketplace.json) |
| 墨石 · 反编译与代码还原 | [plugins/reverse-engineering-expert](plugins/reverse-engineering-expert) |
| 破壁人 · 容器分析与资源导出 | [plugins/package-decoder](plugins/package-decoder) |
| 路由、Messiah MPK、MuMu/Frida、Unity IL2CPP、EVE GR2 和 Unity 载具网格 | [skills](skills) |

专家插件沿用 WorkBuddy 市场目录结构。用户级技能各有独立的 SKILL.md。放到新机器时，将所需的用户级技能目录放入 .workbuddy/skills，并按实际安装位置调整路由和各技能中的绝对路径。部分流程还需要独立安装的本地工具、Python 依赖或 REA MCP。各技能的 SKILL.md 列出了对应的环境要求。
