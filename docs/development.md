# 运行与构建

[返回快速开始](../README.md)

## 运行源码

需要 64 位 Windows 10 或 11 和 64 位 Python 3.12。在仓库根目录双击 `start.cmd`，会创建本地虚拟环境、安装依赖并运行 `main.py`。也可以在 PowerShell 手动执行以下命令。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 main.py
```

安装版和源码版共用 `%LOCALAPPDATA%\HaidoAssistantOpen` 下的设置、缓存和运行锁。已有实例时，重复启动会唤起原窗口。调试前先从托盘退出原实例。

## 验证

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
.\.venv\Scripts\python.exe -X utf8 qa/dialog_sizes.py
.\.venv\Scripts\python.exe -X utf8 qa/hotkeys_windows.py
.\.venv\Scripts\python.exe -X utf8 qa/settings_ui.py
.\.venv\Scripts\python.exe -X utf8 qa/ocr_resolution.py
```

本地已缓存同版词典、榜单和全英雄 ARAMKit 详情时，可运行 `python qa/reroll_coverage.py` 验证普通刷新。使用 `python qa/hud_resolution.py` 检查固定深色浮窗和多屏布局。

中文 OCR 需要 Windows 简体中文识别组件及系统 .NET Framework。热键测试只在运行时短暂注册三组空闲组合键，不向其他窗口发送输入。更多说明见[屏幕与识别测试](screens.md)和[桌面交互测试](ui-review.md)。不要提交个人配置、客户端凭据、日志或带玩家信息的截图。

## 构建 Windows 安装包

安装 [NSIS 3](https://nsis.sourceforge.io/Download)，将 `makensis.exe` 加入 PATH。建议将打包用的虚拟环境放在纯英文路径下，避免 Qt 插件目录中的中文被打包工具误读。项目目录可以包含中文。

```powershell
$envDir = Join-Path $env:LOCALAPPDATA "HaidoBuild"
py -3.12 -m venv $envDir
$python = Join-Path $envDir "Scripts\python.exe"
& $python -m pip install -r requirements.txt "pyinstaller==6.22.3"
.\packaging\windows\build.ps1 -Python $python
```

如果 NSIS 未加入 PATH，可传入 `-MakeNSIS "C:\Program Files (x86)\NSIS\makensis.exe"`。构建脚本调用系统 .NET Framework 的 64 位 C# 编译器生成更新器，从当前环境收集依赖许可到 `_internal\licenses`，在 `dist` 下生成安装包和 SHA-256 文件。

## 发布与应用内更新

发布时同步修改 `app_release.VERSION`、`client_version.txt` 和 `HaidoOpen.nsi`。以 `v主版本.次版本.修订号` 为标签发布正式版，并上传匹配版本的 `Haido-Setup-版本号.exe` 和校验文件。公开后检查 GitHub 最新正式版接口中的附件名称、大小与 SHA-256 摘要。安装版仅接受该仓库中比本机更新的正式版。

### 备用线路和发布签名

直连可用时，客户端从 GitHub 正式版接口读取大小、SHA-256 和下载地址。接口不可达时，通过备用线路获取同一发布页的 `Haido-Update.json`。客户端用内置公钥验证 Ed25519 签名，再根据版本拼出固定仓库的安装包路径。签名绑定项目、平台、发布通道、版本、大小和 SHA-256。清单不能指定下载域名。下载中断时从另一条线路重新下载，完整校验通过后才允许重启。

发布者在同一 Windows 账户下运行构建脚本并添加 `-SignUpdate`。先创建草稿，将安装包、同名 `.sha256` 和 `dist/Haido-Update.json` 一起上传，核对三份附件后再发布。勿单独更新旧版本的清单。普通源码构建不需要私钥。

私钥保存在发布者的 `%LOCALAPPDATA%\HaidoRelease\stable-ed25519.dpapi`，由 Windows 当前用户的 DPAPI 保护。发布者应妥善备份原账户和密钥。仅为独立分支首次配置签名时，运行 `python -I packaging/windows/sign_update.py --init` 并将输出公钥写入 `update_manifest.py`。原客户端不会信任新生成的密钥，不能用重新初始化代替密钥恢复。

### 安装与回滚

更新器复核安装目录、父进程、版本和文件摘要，再用 `/S /STAGE` 解压到独立目录。1.0.8 起，安装不受游戏阶段限制。用户确认后，旧助手在解包期间继续运行，主程序授权并退出后才更换文件。新进程取得单实例锁并进入事件循环后确认启动。仅在确认客户端空闲时自动打开设置页。替换出错或新进程提前退出时，更新器会尝试还原旧文件并启动原版。用户设置、快捷方式和自启项独立于替换流程。备用清单签名仅用于应用内更新，安装包尚无 Windows 代码签名。

## 校验安装包

将安装包和同名的 `.sha256` 文件下载到同一目录，在该目录打开 PowerShell。以下命令返回 `True` 表示文件与发布页提供的校验值一致。

```powershell
$file = "Haido-Setup-1.0.6.exe"
(Get-FileHash $file -Algorithm SHA256).Hash -eq ((Get-Content "$file.sha256" -Raw) -split '\s+')[0]
```

## 许可

Copyright © 2026 ChenWeiyao。项目源码采用 [GNU General Public License v3.0](../LICENSE)。第三方软件、商标、美术资源和数据见[第三方声明](../THIRD_PARTY.md)。

HYKES Assistant isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games and all associated properties are trademarks or registered trademarks of Riot Games, Inc.
