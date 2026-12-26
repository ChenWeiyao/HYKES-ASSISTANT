# 第三方软件与资源

海斗助手的[源代码](https://github.com/ChenWeiyao/HYKES-ASSISTANT)采用 [GPLv3](LICENSE)。依赖和第三方资源各自适用原作者的许可。安装目录下的 `_internal/licenses` 收录项目许可、构建环境中的依赖许可及版本记录。

## 界面与运行环境

- [PyQt5 5.15.10](https://pypi.org/project/PyQt5/5.15.10/#files) 由 Riverbank Computing Limited 提供，使用 GPLv3 发行包。另见 [PyQt5-sip 源码](https://pypi.org/project/PyQt5-sip/12.13.0/#files)。
- [Qt 5.15.2](https://pypi.org/project/PyQt5-Qt5/5.15.2/) 使用 LGPLv3 发行包。[Qt 源码下载](https://download.qt.io/archive/qt/5.15/5.15.2/single/)。Qt 动态库和插件位于 `_internal/PyQt5/Qt5`，可使用兼容版本替换。
- [Python 3.12](https://www.python.org/downloads/source/) 提供运行环境。网络与解析使用 Requests、Beautiful Soup、lxml 等组件，进程查询使用 psutil，图像工具使用 Pillow。各包的源码可按 `versions.txt` 中的名称和版本在 [PyPI](https://pypi.org/) 查询。
- Windows 构建使用 [PyInstaller](https://pyinstaller.org/) 和 [NSIS](https://nsis.sourceforge.io/)。Microsoft 运行库和系统组件适用各自的许可条款。

## 应用更新

- 使用 [cryptography](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ed25519/) 校验备用更新清单的 Ed25519 签名。
- 用户主动检查或下载更新时优先连接 GitHub。直连故障时会尝试 [GH-Proxy](https://gh-proxy.com/docs/github-accelerator)（gh-proxy.org、gh-proxy.com）和 [ghproxy.net](https://ghproxy.net/) 的公开转发服务。这些服务会收到公开资源路径、网络地址和常规 HTTP 请求信息。更新请求不附带游戏账号、战绩或客户端凭据。第三方服务在部分网络下也可能无法访问。

## 游戏与数据

《英雄联盟》、游戏角色、图标和原画的相关权利归原权利人所有。海斗助手使用 [Riot Data Dragon](https://developer.riotgames.com/docs/lol#data-dragon)、[CommunityDragon](https://www.communitydragon.org/)、[ARAMKit](https://aramkit.cn/zh-CN)、[海斗实验室](https://www.haidoulab.cn/)、[Hexdata](https://hexdata.com.cn/) 和 [OP.GG](https://op.gg/zh-cn/lol/modes/aram-mayhem) 的资料。项目源码许可不授予第三方商标、美术资源或数据的使用权。
