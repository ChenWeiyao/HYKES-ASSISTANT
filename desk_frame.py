"""仅调整桌面窗口的原生标题栏颜色，拖动、吸附和窗口按钮仍由系统处理。"""
import ctypes
import sys

from PyQt5.QtGui import QGuiApplication


class _HighContrast(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint), ("flags", ctypes.c_uint), ("scheme", ctypes.c_void_p)]


def _system_contrast():
    info = _HighContrast(ctypes.sizeof(_HighContrast))
    # SPI_GETHIGHCONTRAST。读不到系统偏好时同样交给 Windows 配色。
    ok = ctypes.windll.user32.SystemParametersInfoW(0x42, info.size, ctypes.byref(info), 0)
    return not ok or bool(info.flags & 1)


def _colorref(rgb):
    # Qt 调色板为 #RRGGBB，DWM 接受 0x00BBGGRR。
    return int.from_bytes(bytes.fromhex(rgb[1:]), "little")


def apply_titlebar(widget, theme, colors):
    """在 showEvent 和切换主题时调用。不要为隐藏或离屏的 Qt 对象创建 HWND。"""
    if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
        return
    if not widget.isWindow() or widget.windowHandle() is None:
        return
    try:
        hwnd = ctypes.c_void_p(int(widget.winId()))
        build = sys.getwindowsversion().build
        if not hwnd.value or build < 17763:
            return
        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute

        def set_value(key, value):
            data = ctypes.c_uint32(value)
            return set_attribute(hwnd, key, ctypes.byref(data), ctypes.sizeof(data)) == 0

        system = _system_contrast()
        # DWMWA_USE_IMMERSIVE_DARK_MODE 在早期 Windows 10 中使用编号 19。
        set_value(20 if build >= 18985 else 19, theme == "dark" and not system)
        if build >= 22000:
            default = 0xFFFFFFFF  # DWMWA_COLOR_DEFAULT
            caption = default if system else _colorref(colors["bg"])
            text = default if system else _colorref(colors["ink"])
            if not set_value(35, caption) or not set_value(36, text):
                # 不支持自定义配色时，避免只改变背景或文字造成低对比度。
                set_value(35, default)
                set_value(36, default)
        # RDW_INVALIDATE | RDW_FRAME，切换主题后无需来回激活窗口。
        ctypes.windll.user32.RedrawWindow(hwnd, None, None, 0x0401)
    except (AttributeError, OSError):
        # 旧系统或桌面合成不可用时保留系统样式。
        return
