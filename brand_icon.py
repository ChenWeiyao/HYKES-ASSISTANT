"""托盘、应用窗口和安装包共用一份多尺寸 Windows 图标。"""
from pathlib import Path

from PyQt5.QtGui import QIcon


SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
ICON_PATH = Path(__file__).resolve().parent / "data" / "haidou.ico"


def icon():
    return QIcon(str(ICON_PATH))
