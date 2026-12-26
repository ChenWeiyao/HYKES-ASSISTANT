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

更新器复核安装目录、父进程、版本和文件摘要，再用 `/S /STAGE` 解压到独立目录。排队、选人和对局中暂停交接。只有在主程序同意并退出后才更换程序文件。新进程取得单实例锁并进入事件循环后确认启动。替换出错或新进程提前退出时，更新器会尝试还原旧文件并启动原版。用户设置、快捷方式和自启项独立于替换流程。校验依赖 GitHub 发布信息，安装包尚无独立代码签名。

## 校验安装包

将安装包和同名的 `.sha256` 文件下载到同一目录，在该目录打开 PowerShell。以下命令返回 `True` 表示文件与发布页提供的校验值一致。

```powershell
$file = "Haido-Setup-1.0.5.exe"
(Get-FileHash $file -Algorithm SHA256).Hash -eq ((Get-Content "$file.sha256" -Raw) -split '\s+')[0]
```

## 许可

Copyright © 2026 ChenWeiyao。项目源码采用 [GNU General Public License v3.0](../LICENSE)。第三方软件、商标、美术资源和数据见[第三方声明](../THIRD_PARTY.md)。

HYKES Assistant isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games and all associated properties are trademarks or registered trademarks of Riot Games, Inc.
