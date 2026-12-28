# 海斗助手

## 快速开始

1. **[下载 Windows 安装包](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/download/v1.0.10/Haido-Setup-1.0.10.exe)**，双击安装。支持 64 位 Windows 10 / 11。
2. 从开始菜单打开 **海斗助手**，按需选择是否开机自启。助手会驻留在系统托盘，单击魄罗图标或使用默认快捷键 **Ctrl + Alt + D** 打开主窗口。
3. 打开《英雄联盟》，进入**海克斯大乱斗**。选人、购物、升级和选择强化时会自动出现提示，大厅和排队时保持隐藏。

想先试试看？打开 **设置 → 功能体验 → 开始体验**，不用开一局游戏。对局结束后，保持游戏客户端登录，点 **对局复盘** 查看阵容、装备和强化选择建议。

### 推荐显示设置

- **游戏里**按 **Esc → 视频**，将窗口模式设为**无边框**，也可以用**窗口模式**。独占全屏可能会盖住局内提示。
- **Windows 设置 → 系统 → 显示**，选中玩游戏的那块屏幕，分辨率和缩放优先用系统推荐值。无边框模式下，游戏分辨率与桌面保持一致。

| 屏幕 | 分辨率 | Windows 缩放参考 |
| --- | --- | --- |
| 1080p | 1920 × 1080 | 100% |
| 2K | 2560 × 1440 | 125% |
| 4K | 3840 × 2160 | 150% |

缩放比例可按习惯调整。只想放大提示，可在海斗助手的 **设置 → 局内浮窗 → 浮窗大小** 中调整。

**连选人时也看不到提示？** 右键点击系统托盘里的魄罗图标，若菜单显示 **恢复自动提示**，点击它。换过显示器或移动过浮窗，可再点 **恢复左上角** 重置位置。检查后切回选人或游戏窗口，让它保持在前台。

> **使用须知**　这是独立的玩家工具，未经 Riot Games 或腾讯认证。

![海斗助手的英雄概览、核心出装与技能顺序](docs/images/dark-board.png)

## 常用操作

在 **设置 → 全局快捷键** 点击键位即可修改。每项都可以独立开关，也可一键关闭全部。下表列出默认键位。

| 想做什么 | 操作 |
| --- | --- |
| 查看英雄攻略、出装和技能 | Ctrl + Alt + D |
| 暂停或恢复局内提示 | Ctrl + Alt + H |
| 切换本局出装流派 | Ctrl + Alt + B |
| 更改开机自启、关闭窗口时的行为或桌面主题 | 设置 → 通用 |
| 调整浮窗大小、透明度、位置和文字识别 | 设置 → 局内浮窗 |
| 查看助手版本、检查更新或反馈问题 | 设置 → 关于海斗助手 |

首次使用需要联网。

**对局中也能更新吗？** 已安装 1.0.8 或更高版本时，打开 **设置 → 关于海斗助手 → 检查更新 → 下载更新 → 重启安装**。只重启助手，游戏继续运行，提示会短暂中断。

还在用 1.0.7 或更早版本？对局中可先下载上方安装包，右键托盘魄罗图标退出助手，装到原目录后重新打开助手。无需退出游戏。

**连不上 GitHub 怎么更新？** 在 **设置 → 关于海斗助手 → 检查更新** 里照常操作。1.0.6 起会自动切换线路。如果你用的是更早的版本，请先从托盘退出助手，用朋友从官方发布页下载的新版安装包覆盖安装一次。

## 更新记录

| 版本 | 更新内容 |
| --- | --- |
| [**1.0.10**](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/tag/v1.0.10)（最新版） | 支持海克斯四选一，按画面顺序显示四张牌并识别各自的刷新按钮。 |
| [1.0.9](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/tag/v1.0.9) | 修复「纯粹主义者 - 术师」因横线、字距或「术士」写法导致的漏读。 |
| [1.0.8](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/tag/v1.0.8) | 支持在排队、选人和对局中更新。重启助手后自动接回当前对局。 |
| [1.0.7](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/tag/v1.0.7) | 改善 21 级额外海克斯的识别，减少刷新后只显示两张牌的情况。 |
| [1.0.6](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/tag/v1.0.6) | 检查或下载更新时，GitHub 连不上会自动尝试备用线路。 |
| [1.0.5](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/tag/v1.0.5) | 鼠标移到“有前置条件”上即可查看任务要求。装备任务只列还缺的装备。 |
| [1.0.4](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/tag/v1.0.4) | 同轮有多张选后胜率超过 65% 的海克斯时全部提醒，并估算刷到其中任意一张的概率。 |
| [1.0.3](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/tag/v1.0.3) | 浮窗固定深色，避开英雄信息和伤害回放。刷新提醒按剩余次数估算，只考虑选后胜率达到 60% 的搭配。 |
| [1.0.2](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/tag/v1.0.2) | 以后可以直接在助手里更新，原来的设置都会保留。 |
| [1.0.1](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/tag/v1.0.1) | 快捷键可以单独修改或关闭，遇到按键冲突时会提醒。 |
| [1.0.0](https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/tag/v1.0.0) | 首个正式版，支持选人推荐、局内提示和对局复盘。 |

## 版本适配与反馈

游戏更新后，如果海斗助手还没适配新版本，欢迎[提交 Issue](https://github.com/ChenWeiyao/HYKES-ASSISTANT/issues/new) 或发邮件到 [wx535353@gmail.com](mailto:wx535353@gmail.com) 催更。

反馈时请尽量注明游戏版本、助手版本和遇到的问题。有截图的话，也可以一起附上。

[设置预览](docs/images/settings.png) · [使用指南](docs/guide.md) · [源码运行与构建](docs/development.md) · [反馈问题](https://github.com/ChenWeiyao/HYKES-ASSISTANT/issues) · [GPLv3](LICENSE) · [第三方声明](THIRD_PARTY.md)
