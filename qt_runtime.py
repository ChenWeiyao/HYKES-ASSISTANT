"""从当前解释器的 PyQt5 包查找 Qt 插件，兼容中文目录内的虚拟环境。"""
from pathlib import Path

import PyQt5
from PyQt5.QtCore import QCoreApplication
from PyQt5.QtWidgets import QApplication

__all__ = ["QApplication"]

# 部分 Windows wheel 在非 ASCII 路径下将插件目录解析到项目根目录。
# 只使用已加载 PyQt5 自带的插件。没有随包目录时保留系统或 Conda 的路径。
_plugins = Path(PyQt5.__file__).resolve().parent / "Qt5" / "plugins"
if (_plugins / "platforms" / "qwindows.dll").is_file():
    QCoreApplication.addLibraryPath(str(_plugins))
