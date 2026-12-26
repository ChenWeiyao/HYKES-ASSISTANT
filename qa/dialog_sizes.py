"""离屏检查首次启动对话框，不读写实际启动项。"""
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "windows" if "--windows" in sys.argv else "offscreen"
os.environ["QT_FONT_DPI"] = "96"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qt_runtime import QApplication
from PyQt5.QtCore import QRect, Qt
from PyQt5.QtWidgets import QAbstractButton, QLabel, QScrollArea
from open_startup import StartupDialog
from window_fit import limits


def inspect(app, ui, screen):
    ui.setAttribute(Qt.WA_DontShowOnScreen)
    ui.show()
    app.processEvents()
    w, h, _ = limits(screen)
    issues = []
    if ui.width() > w or ui.height() > h:
        issues.append(("溢出", (ui.width(), ui.height()), (w, h)))
    scroll = ui.findChild(QScrollArea)
    viewport = scroll.viewport() if scroll else ui
    for control in ui.findChildren((QAbstractButton, QLabel)):
        if not control.isVisible() or (scroll and not scroll.widget().isAncestorOf(control)):
            continue
        label = control.accessibleName() or control.objectName() or type(control).__name__
        if isinstance(control, QLabel):
            if not control.text():
                continue
            if not control.wordWrap() and control.minimumSizeHint().width() > control.width() + 2:
                issues.append(("文字过宽", control.text(), control.width(), control.minimumSizeHint().width()))
            if control.wordWrap() and control.heightForWidth(control.width()) > control.height() + 2:
                issues.append(("文字截断", control.text(), control.height(), control.heightForWidth(control.width())))
        if isinstance(control, QAbstractButton) and control.text():
            if control.fontMetrics().horizontalAdvance(control.text()) > control.width():
                issues.append(("按钮文字过宽", control.text(), control.width()))
        if scroll:
            # 将每个控件滚至可视区中心，检查滚动范围实际可达的区域。
            # ensureWidgetVisible 只确保输入光标可见，不保证输入框边界完整。
            center = control.mapTo(scroll.widget(), control.rect().center())
            scroll.ensureVisible(center.x(), center.y(), control.width()//2 + 1, control.height()//2 + 1)
            app.processEvents()
        box = QRect(control.mapTo(viewport, control.rect().topLeft()), control.size())
        if isinstance(control, QLabel):
            if not viewport.rect().intersects(box):
                issues.append(("不可见", label, box.getRect()))
        elif not viewport.rect().contains(box):
            issues.append(("控件不可达", label, box.getRect(), viewport.rect().getRect()))
    ui.close()
    ui.deleteLater()
    app.processEvents()
    return issues


def run():
    app = QApplication(["dialogs-audit"])
    assert app.platformName() == os.environ["QT_QPA_PLATFORM"]
    app.setQuitOnLastWindowClosed(False)
    sizes = ((320, 568), (360, 640), (480, 800), (640, 360), (800, 480), (800, 600),
             (1024, 768), (1280, 720), (1366, 768), (1920, 1080), (2560, 1440),
             (3440, 1440), (3840, 2160), (7680, 4320))
    errors = []
    total = 0
    with patch("open_startup.winreg"):
        for w, h in sizes:
            for scale in (1, 1.25, 1.5, 2, 3):
                area = QRect(0, 0, w, h-round(48*scale))
                screen = SimpleNamespace(availableGeometry=lambda: area, logicalDotsPerInch=lambda: 96*scale)
                with patch.object(QApplication, "primaryScreen", return_value=screen):
                    ui = StartupDialog()
                    issues = inspect(app, ui, screen)
                    total += 1
                    if issues:
                        errors.append((w, h, scale, type(ui).__name__, issues))
    for error in errors:
        print(error)
    print(f"{len(sizes)} 种尺寸，共 {total} 次离屏检查，{len(errors)} 个异常。")
    assert not errors


if __name__ == "__main__":
    run()
