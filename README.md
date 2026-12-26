# 海斗助手

## 快速开始

1. **[下载 Windows 安装包](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/download/v1.0.1/Haido-Setup-1.0.1.exe)**，双击安装。支持 64 位 Windows 10 / 11，无需注册或安装 Python。
2. 从开始菜单打开 **海斗助手**，按需选择是否开机自启。助手会驻留在系统托盘，单击魄罗图标或使用默认快捷键 **Ctrl + Alt + D** 打开主窗口。
3. 打开《英雄联盟》，进入**海克斯大乱斗**。选人、购物、升级和选择强化时会自动出现提示，大厅和排队时保持隐藏。建议使用无边框模式。

想先试试看？打开 **设置 → 功能体验 → 开始体验**，不用开一局游戏。对局结束后，保持游戏客户端登录，点 **对局复盘** 查看阵容、装备和强化选择建议。

> **使用须知**　这是独立的玩家工具，未经 Riot Games 或腾讯认证。当前版本展示强化胜率，与 [Riot 开发者政策](https://developer.riotgames.com/docs/lol#game-policy) 有冲突。请在使用前了解适用规则。

![海斗助手的英雄概览、核心出装与技能顺序](docs/images/dark-board.png)

## 常用操作

在 **设置 → 全局快捷键** 点击键位即可修改。每项都可以独立开关，也可一键关闭全部。下表列出默认键位。

| 想做什么 | 操作 |
| --- | --- |
| 查看英雄攻略、出装和技能 | Ctrl + Alt + D |
| 暂停或恢复局内提示 | Ctrl + Alt + H |
| 切换本局出装流派 | Ctrl + Alt + B |
| 更改开机自启、关闭窗口时的行为或深色模式 | 设置 → 通用 |
| 调整浮窗大小、透明度、位置和文字识别 | 设置 → 局内浮窗 |
| 查看助手版本、检查更新或反馈问题 | 设置 → 关于海斗助手 |

首次使用需要联网。主窗口的补丁号（例如 16.24）用于匹配游戏攻略。文字识别在本机进行，助手不会操作游戏。遮挡和版本变化可能导致漏识别。

升级前先右键托盘选择 **退出海斗助手**，再将[最新版](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/latest)安装到原目录。安装包未做代码签名，可用发布页的 `.sha256` 文件校验。

[设置预览](docs/images/settings.png) · [使用指南](docs/guide.md) · [源码运行与构建](docs/development.md) · [反馈问题](https://github.com/ChenWeiyao/HYKES-ASSISTANT/issues) · [GPLv3](LICENSE) · [第三方声明](THIRD_PARTY.md)
