"""用 qa/desktop_review.py 的本地凯隐缓存验收详情窗口，禁止真实显示和激活。"""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app_host
import panel as panel_module
from qa.desktop_review import Fixture, QApplication, QLabel, QTest, Qt
from PyQt5.QtCore import QRect
from PyQt5.QtGui import QFont

OUT = ROOT / "previews" / "screens"
PAGES = ("overview", "build", "aug", "source")
SIZES = ((640, 360), (800, 480), (800, 600), (1024, 600), (1024, 768), (1080, 1920),
         (1280, 720), (1366, 768), (1600, 900), (1920, 1080), (1920, 1200), (2560, 1440),
         (2560, 1600), (3440, 1440), (3840, 2160), (5120, 1440))
EXTRA = ((320, 640), (360, 720), (400, 1280), (480, 800), (7680, 4320))


class Display:
    def __init__(self, w, h, z, x=0, y=0):
        self.area = QRect(x, y, w, h)
        self.zoom = z

    def availableGeometry(self):
        return self.area.adjusted(0, 0, 0, -round(48*self.zoom/100))

    def geometry(self):
        return self.area

    def logicalDotsPerInch(self):
        return 96*self.zoom/100


def screens(qt):
    yield from qt.screens()
    for w, h in SIZES:
        for zoom in (100, 125, 150, 175, 200):
            if w >= 1920 or zoom != 175:
                yield Display(w, h, zoom)
    for zoom in (225, 250, 275):
        yield Display(640, 360, zoom)
    for w, h in SIZES + EXTRA:
        yield Display(w, h, 300)
    for w, h in EXTRA:
        yield Display(w, h, 100)


def move_visible(p, screen):
    # 只模拟窗口已拖动到新屏幕中央后的 Qt 通知，不修改机器的显示设置。
    p.move(screen.availableGeometry().center() - p.rect().center())
    with patch.object(panel_module, "QScreen", Display), \
         patch.object(p, "windowHandle", return_value=SimpleNamespace(screen=lambda: screen)):
        p.screen_changed(screen)
        QTest.qWait(55)


def check(fixture, screen, moving=False):
    p = fixture.panel
    bounds = screen.availableGeometry()
    w, h = screen.geometry().width(), screen.geometry().height()
    z = round(screen.logicalDotsPerInch()/96*100)
    native = not isinstance(screen, Display)
    fixture.island.screen_obj = screen
    if moving:
        move_visible(p, screen)
    else:
        p.hide()
        p.apply_theme()
        p.tabs.setCurrentIndex(0)
        p.reset()
        if native and p.windowHandle():
            p.windowHandle().setScreen(screen)
        app_host.Controller.open_panel(fixture, "board")
        QTest.qWait(55)

    problems = []
    expected = app_host.panel_scale(screen)
    if abs(p.scale-expected) > .01:
        problems.append(["scale", p.scale, expected])
    if p.width() > bounds.width() or p.height() > bounds.height():
        problems.append(["overflow-window", p.width(), p.height()])
    if p.tabs.width() < p.tabs.sizeHint().width():
        problems.append(["tabbar", p.tabs.width(), p.tabs.sizeHint().width()])
    # 页签用外层字号测量，Qt 可能按 ::tab 的另一字号绘制。两者须一致。
    if p.tabs.font().pixelSize() != p.px(15):
        problems.append(["tab-font", p.tabs.font().pixelSize(), p.px(15)])
    if not bounds.contains(p.geometry()):
        problems.append(["position", p.geometry().getRect(), bounds.getRect()])

    for i, name in enumerate(PAGES):
        p.tabs.setCurrentIndex(i)
        for _ in range(2):
            p.render()
            fixture.qt.processEvents()
        for j in range(p.tabs.count()):
            label = p.tabs.tabText(j)
            available = p.tabs.tabRect(j).width() - p.px(16) - 2*p.px(5)
            need = p.tabs.fontMetrics().horizontalAdvance(label)
            if available < need:
                problems.append([name, "tab-text", label, available, need])
        overflow = p.view.horizontalScrollBar().maximum()
        if overflow:
            problems.append([name, "scroll-width", overflow])
        if not p.view.isVisible() or p.view.height() < p.px(60):
            problems.append([name, "body", p.view.height(), p.px(60)])
        if p.body.isVisible():
            for child in p.body.widget().findChildren(QLabel):
                if not child.isVisible() or not child.text():
                    continue
                if child.width() < 1 or (not child.wordWrap() and child.minimumSizeHint().width() > child.width()+3):
                    problems.append([name, child.text()[:20], child.width()])
        if native or problems or (w == 640 and z == 300) or (z == 100 and w in (320, 640, 800, 1280, 1366, 3440)) or (w == 1280 and z == 150):
            prefix = "move-" if moving else ""
            if not p.grab().save(str(OUT / f"{prefix}{w}x{h}-{z}-{name}.png")):
                raise RuntimeError("无法保存窗口截图")

    record = dict(w=w, h=h, z=z, native=native, moving=moving, scale=p.scale,
                  window=[p.width(), p.height()], issues=problems)
    if native or moving or problems:
        print(record, flush=True)
    return record


def run():
    os.environ.pop("QT_FONT_DPI", None)
    qt = QApplication(["screen-audit"])
    qt.setQuitOnLastWindowClosed(False)
    qt.setFont(QFont("Microsoft YaHei UI", 10))
    fixture = Fixture(qt)
    p = fixture.panel
    if not p.testAttribute(Qt.WA_DontShowOnScreen):
        raise RuntimeError("窗口没有启用离屏模式")
    p.raise_ = p.activateWindow = lambda: None
    OUT.mkdir(exist_ok=True, parents=True)
    try:
        records = [check(fixture, screen) for screen in screens(qt)]
        for screen in (Display(1920, 1080, 100, -1920, 100), Display(3840, 2160, 150),
                       Display(800, 480, 200, -800, -200), Display(2560, 1440, 125, 3840)):
            records.append(check(fixture, screen, moving=True))
    finally:
        p.close()
        qt.processEvents()
    (OUT / "desktop-check.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf8")
    issues = sum(bool(r["issues"]) for r in records)
    print(len(records), "组配置及跨屏切换", len(records)*len(PAGES), "次页面检查", issues, "组异常")
    if issues:
        raise SystemExit(1)


if __name__ == "__main__":
    run()
