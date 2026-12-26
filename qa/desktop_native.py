"""在实际 Windows 显示器上验证窗口边框、字号、选中态和窄窗口。

仅在没有对局时手动运行。使用本机公开数据缓存和合成战绩，
测试窗口不激活，不向其他应用发送输入，只保存本进程的窗口。
"""
import json
import os
from pathlib import Path
import sys

import psutil
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFontInfo, QFont
from PyQt5.QtWidgets import QStyleOptionTab
from PyQt5.QtTest import QTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from qa import desktop_review as fixtures
from qa.native_capture import probe
from brand_icon import icon

OUT = ROOT / "previews" / "desktop-native"


def guard():
    if any((p.info["name"] or "").casefold() == "league of legends.exe"
           for p in psutil.process_iter(["name"])):
        raise RuntimeError("已检测到对局，停止原生窗口验收")


def measure(panel):
    tabs = panel.tabs
    results = []
    assert tabs.width() >= tabs.sizeHint().width()
    for i in range(tabs.count()):
        op = QStyleOptionTab()
        tabs.initStyleOption(op, i)
        rect = tabs.tabRect(i)
        name = tabs.tabText(i)
        size = op.fontMetrics
        need = max(size.horizontalAdvance(name), size.tightBoundingRect(name).width())
        room = rect.width() - panel.px(16) - 2 * panel.px(5)
        assert room >= need + 2 and rect.right() < tabs.width(), (name, room, need, rect, tabs.width())
        results.append(dict(name=name, room=room, need=need, selected=i==tabs.currentIndex()))
    return results


def run():
    guard()
    os.environ.pop("QT_FONT_DPI", None)
    qt = fixtures.QApplication(["native-check"])
    qt.setApplicationName("海斗助手")
    qt.setApplicationDisplayName("海斗助手")
    qt.setQuitOnLastWindowClosed(False)
    app = fixtures.Fixture(qt)
    p = app.panel
    p.setAttribute(Qt.WA_DontShowOnScreen, False)
    p.setAttribute(Qt.WA_ShowWithoutActivating, True)
    p.setWindowIcon(icon())
    p.raise_ = p.activateWindow = lambda: None
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    try:
        for screen in sorted(qt.screens(), key=lambda s:s.logicalDotsPerInch()):
            guard()
            app.island.screen_obj = screen
            p.hide()
            app.theme = "dark"
            p.apply_theme()
            p.winId()
            p.windowHandle().setScreen(screen)
            area = screen.availableGeometry()
            p.resize(p.px(1080),p.px(744))
            p.move(area.center() - p.rect().center())
            p.show()
            p.reset()
            p.browse(157)
            fixtures.settle(p)
            for width in (1080, 460):
                p.resize(p.px(width), p.px(744 if width==1080 else 600))
                p.move(area.center() - p.rect().center())
                for theme in ("dark","light"):
                    guard()
                    if app.theme != theme:
                        p.theme.click()
                    assert app.theme == theme
                    QTest.qWait(75)
                    matrix = []
                    for idx in (1,2,3,0):
                        p.tabs.setCurrentIndex(idx)
                        p.render()
                        qt.processEvents()
                        matrix.extend(measure(p))
                    fixtures.settle(p)
                    zoom = round(screen.logicalDotsPerInch()*100/96)
                    stem = OUT / f"{zoom}-{theme}-{width}"
                    result = probe(int(p.winId()), os.getpid(), stem, theme=theme)
                    assert result["passed"] and result["dpi"] == round(screen.logicalDotsPerInch()), result
                    assert result["caption_sample"] == p.colors["bg"]
                    assert p.windowHandle().screen() == screen
                    assert abs(result["scale"]-p.scale) < .01
                    font = p.tabs.font()
                    assert font.pixelSize() == p.px(15)
                    assert font.styleStrategy() & QFont.PreferAntialias
                    assert font.hintingPreference() == QFont.PreferNoHinting
                    rows.append(dict(image=stem.name, scale=p.scale, font=QFontInfo(font).family(),
                                     px=font.pixelSize(), caption=result["caption_sample"], tabs=matrix))
                    print(stem.name, result['dpi'], result['caption_sample'], matrix[1], flush=True)
            p.hide()
    finally:
        p.close()
        qt.processEvents()
    (OUT/"checks.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf8")
    print(len(rows), "个原生窗口状态", sum(len(r["tabs"]) for r in rows), "项标签测量通过")


if __name__ == "__main__":
    run()
