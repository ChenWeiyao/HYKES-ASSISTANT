@echo off
setlocal EnableExtensions DisableDelayedExpansion
for /f "tokens=2 delims=:" %%A in ('chcp') do set "oldcp=%%A"
chcp 65001 >nul
pushd "%~dp0" || goto folder_error
set "PYTHONHOME="
set "PYTHONPATH="
set "PYLAUNCHER_ALLOW_INSTALL="
set "PIP_REQUIRE_VIRTUALENV=1"
set "venv_python=.venv\Scripts\python.exe"
set "snapshot=.venv\haidou-requirements.txt"

if not exist "main.py" goto files_error
if not exist "requirements.txt" goto files_error
if exist ".venv" goto check_env

echo 正在创建海斗助手的本地环境...
py -3.12 -I -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))" >nul 2>&1
if not errorlevel 1 (
    py -3.12 -I -m venv .venv
) else (
    python.exe -I -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))" >nul 2>&1
    if errorlevel 1 goto python_error
    python.exe -I -m venv .venv
)
if errorlevel 1 goto env_error

:check_env
if not exist "%venv_python%" goto env_error
if not exist ".venv\Scripts\pythonw.exe" goto env_error
"%venv_python%" -I -c "import sys; sys.exit(sys.prefix == sys.base_prefix or sys.version_info[:2] != (3, 12))"
if errorlevel 1 goto env_error
if not exist "%snapshot%" goto install
fc.exe /b "requirements.txt" "%snapshot%" >nul
if errorlevel 1 goto install
"%venv_python%" -X utf8 -c "import main; from qt_runtime import QApplication; app=QApplication(['startup-check'])" >nul 2>&1
if not errorlevel 1 goto launch

:install
echo 正在安装依赖，首次启动可能需要几分钟...
"%venv_python%" -I -m pip --disable-pip-version-check install --no-input -r requirements.txt
if errorlevel 1 goto install_error
"%venv_python%" -X utf8 -c "import main; from qt_runtime import QApplication; app=QApplication(['startup-check'])"
if errorlevel 1 goto launch_error
copy /y "requirements.txt" "%snapshot%" >nul
if errorlevel 1 goto env_error

:launch
echo 正在启动海斗助手。按 Ctrl + Alt + D 打开桌面窗口。
start "" ".venv\Scripts\pythonw.exe" -X utf8 "main.py"
if errorlevel 1 goto launch_error
popd
if defined oldcp chcp %oldcp% >nul
exit /b 0

:files_error
echo 未找到 main.py 或 requirements.txt，请先完整解压项目。
goto failed
:python_error
echo 未找到 Python 3.12。请安装 Python 3.12 并启用 Python 启动器或加入 PATH。
goto failed
:env_error
echo 无法使用项目的 .venv。请确认目录可写，已有环境损坏时先将它改名再重试。
goto failed
:install_error
echo 依赖安装失败。请检查网络和上方错误信息，然后重新双击 start.cmd。
goto failed
:launch_error
echo 海斗助手启动失败。请检查上方错误信息和 .cache\app.log。
:failed
popd
goto wait_error
:folder_error
echo 无法进入项目目录。请将项目解压到可写目录。
:wait_error
pause
if defined oldcp chcp %oldcp% >nul
exit /b 1
