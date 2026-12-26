"""离屏验收 Qt 详情窗口。只读取本地缓存，截图仅来自 Panel 自身。"""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from urllib.parse import urlsplit

sys.dont_write_bytecode = True
os.environ.update(QT_QPA_PLATFORM="windows" if sys.platform=="win32" else "offscreen", QT_AUTO_SCREEN_SCALE_FACTOR="0",
                  QT_SCALE_FACTOR="1", QT_FONT_DPI="96")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtTest import QTest
from qt_runtime import QApplication
from PyQt5.QtWidgets import QAbstractButton, QAbstractScrollArea, QLabel
from desk_widgets import PALETTE
from guide import analyze, catalog_of, compatible, hero_rows, ranking
from panel import Panel
from stats import CACHE, LABELS


OUT = ROOT / "previews" / "desktop"
PAGES = ("board", "builds", "catalog", "sources")
KAYN = 141


def cached(name):
    return json.loads((CACHE / name).read_text(encoding="utf-8-sig"))


class LocalHub:
    """不创建真实 Hub，也不使用后台线程、下载器或刷新计时器。"""
    def __init__(self):
        self.ranks = {s: cached(f"{s}-0.json") for s in LABELS}
        data = cached("dictionary-0.json")
        self.catalog = data["catalog"]
        self.meta = {int(k): v for k, v in data["meta"].items()}
        self.items = {int(k): v for k, v in data["items"].items()}
        self.item_icons = data.get("item_icons", {})
        self.portraits = {}
        for path in CACHE.glob("face-*.webp"):
            key = path.stem.removeprefix("face-")
            self.portraits[int(key) if key.isdecimal() else key] = path
        self.status = {(s, 0): "本地缓存" for s in LABELS}
        self.details, self.busy, self.revision = {}, set(), 1
        self.hero(KAYN)

    def hero(self, cid, slug=None, force=False):
        if not cid or cid in self.details:
            return
        rows = {}
        for source in LABELS:
            name = f"{source}-{cid}.json"
            if (CACHE / name).is_file():
                rows[source] = cached(name)
                self.status[source, cid] = "本地缓存"
        self.details[cid] = rows

    def face(self, hero):
        return self.portraits.get(hero.get("id"))

    def item_path(self, name):
        url = self.item_icons.get(name)
        if url:
            return self.portraits.get("item-" + Path(urlsplit(url).path).stem)

    item_icon = item_path


class Fixture:
    def __init__(self, qt):
        self.qt = qt
        self.hub = hub = LocalHub()
        self.theme = "dark"
        self.island = SimpleNamespace(screen_obj=SimpleNamespace(logicalDotsPerInch=lambda: 96))
        self.monitor = SimpleNamespace(scan_error=False, ocr_enabled=False)
        self.step = -1
        self.playing = self.live = True
        self.hidden = self.paused = False
        self.style_override = None
        self.refresh_after = self.custom_time = self.custom_id = 0
        self.manual_augments, self.custom = [], []
        self.patch, self.heroes = ranking(hub.ranks)
        self.catalog = catalog_of(hub.ranks["haidou"].get("catalog", []), hub.catalog)
        details = compatible(hub.details[KAYN], self.patch)
        if set(details) != set(LABELS) or self.heroes.get(KAYN, {}).get("slug") != "Kayn":
            raise RuntimeError("本机缺少同一版本的凯隐四站缓存")
        # 英雄统计和物品来自本机缓存。对局状态、近期场次和熟练度均为合成数据。
        recent = {KAYN: 6, 157: 4, 11: 3, 22: 2, 67: 2, 901: 1}
        self.state = dict(phase="InProgress", live=True, mayhem=True, champion=KAYN,
                          recent=recent, recent_full=dict(recent), mastery={
                              KAYN: 168240, 157: 130850, 11: 90170, 22: 64530, 67: 31800, 901: 16590},
                          enemies=[11, 22, 67, 14, 99], allies=[350, 901, 25, 14],
                          items=[126697, 3133], enemy_items=[], level=10, time=474, gold=1080,
                          combat=dict(critChance=0, attackDamage=181), skills=dict(Q=5, W=3, E=1, R=1),
                          augments=["全凭身法"], choices=[])
        self.rows = hero_rows(self.heroes, self.state)
        self.guide = analyze(self.state, self.heroes, details, self.catalog, hub.items, hub.meta)
        if not (self.rows and self.guide["paths"] and self.guide["skills"] and self.guide["augments"]):
            raise RuntimeError("本地英雄、出装、技能或强化资料不完整")
        self.panel = Panel(self)
        self.panel.setAttribute(Qt.WA_DontShowOnScreen, True)

    def default_id(self):
        return KAYN

    def toggle_theme(self):
        self.theme = "light" if self.theme == "dark" else "dark"
        self.panel.apply_theme()

    def refresh(self):
        self.panel.render()

    def toggle_demo(self, snapshot=None):
        self.step = 0 if self.step < 0 else -1

    def next_step(self):
        self.step = (self.step + 1) % 6


def settle(panel):
    panel.render()
    # 让搜索防抖、布局及滚动范围更新完成。
    QTest.qWait(140)
    QApplication.processEvents()


def capture(panel, stem, width, height, problems):
    settle(panel)
    panel.view.verticalScrollBar().setValue(0)
    QApplication.processEvents()
    if (panel.width(), panel.height()) != (width, height):
        problems.append(f"{stem} 实际尺寸 {panel.width()}×{panel.height()}，预期 {width}×{height}")
    areas = [panel.view, *panel.view.findChildren(QAbstractScrollArea)]
    overflow = max((a.horizontalScrollBar().maximum() for a in areas if a.isVisible()), default=0)
    if overflow:
        problems.append(f"{stem} 横向溢出 {overflow} px")
    if not panel.view.isVisible() or panel.view.height() < 100:
        problems.append(f"{stem} 正文区域未正确显示")
    if hasattr(panel.view, "toPlainText") and not panel.view.toPlainText().strip():
        problems.append(f"{stem} 正文为空")
    pixmap = panel.grab()
    if pixmap.isNull() or not pixmap.save(str(OUT / f"{stem}.png"), "PNG"):
        raise RuntimeError(f"{stem} 无法保存离屏画面")
    print(f"{stem}  {pixmap.width()}×{pixmap.height()}  横向溢出 {overflow} px")


def interact(app):
    p = app.panel
    p.tabs.setCurrentIndex(0)
    p.reset()
    p.search.setText("no-such-hero-998877")
    settle(p)
    if hasattr(p, "filtered"):
        assert not p.filtered(), "英雄搜索无匹配时仍显示结果"
    p.confirm()
    assert p.current_id() == KAYN and p.tabs.currentIndex() == 0
    p.search.clear()
    p.search.setFocus()
    QTest.keyClicks(p.search, "MasterYi")
    settle(p)
    QTest.keyClick(p.search, Qt.Key_Return)
    settle(p)
    assert p.current_id() == 11 and p.tabs.currentIndex() == 1, "回车未选中易"
    p.select(157)
    assert p.current_id() == 157
    p.reset()
    assert p.current_id() == KAYN and not p.search.text(), "未恢复跟随凯隐"
    p.tabs.setCurrentIndex(2)
    p.search.setText("no-such-augment-998877")
    settle(p)
    if hasattr(p, "match"):
        assert not p.match(), "强化搜索无匹配时仍显示结果"
    p.confirm()
    assert not app.custom
    names = ["旋转至胜", "牙仙子", "珠光手镯"]
    for expected in (True, False):
        p.search.setText(names[0])
        settle(p)
        assert p.mark.isVisible() and p.mark.isEnabled(), "单项强化无法标记"
        QTest.keyClick(p.mark, Qt.Key_Space)
        assert (names[0] in app.manual_augments) == expected, "标记或取消标记失败"
    p.search.setText(" ".join(names))
    settle(p)
    QTest.keyClick(p.search, Qt.Key_Return)
    settle(p)
    assert app.custom_id == KAYN and app.custom == names, "回车比较未保留强化顺序"
    assert p.compare.text()=="结束" and p.compare.isEnabled()
    QTest.keyClick(p.compare, Qt.Key_Space)
    assert not app.custom and p.compare.text()=="比较"
    app.state["choices"] = names
    p.search.setText("大力")
    settle(p)
    assert not p.compare.isEnabled() and not p.quality.isEnabled()
    QTest.keyClick(p.search, Qt.Key_Return)
    assert not app.custom, "存在自动识别选项时，回车不应启动手动比较"
    app.state["choices"] = []
    p.reset()
    assert not app.custom and not p.search.text() and p.current_id() == KAYN
    if isinstance(getattr(p, "theme", None), QAbstractButton):
        before = app.theme
        QTest.keyClick(p.theme, Qt.Key_Space)
        assert app.theme != before, "主题按钮无法通过键盘切换"
        QTest.keyClick(p.theme, Qt.Key_Space)
    print(f"{app.theme} {p.width()}×{p.height()}  搜索、空态、回车、标记、重置通过")


def check_layout(app,problems):
    p=app.panel
    p.reset()
    p.tabs.setCurrentIndex(2)
    p.resize(460,590)
    app.theme="light"
    p.apply_theme()
    p.search.setText("珠光手镯")
    settle(p)
    app.qt.setActiveWindow(p)  # 仅将离屏测试窗设为本进程内的输入目标。
    p.aug_search.setFocus()
    QTest.keyClick(p.aug_search,Qt.Key_Tab)
    assert p.compare.hasFocus()
    edge=p.compare.grab().toImage()
    assert all(edge.pixelColor(i,edge.height()//2).name()=="#ffffff" for i in (0,1))
    capture(p,"single-light",460,590,problems)
    assert p.pages.aug_list.parentWidget().height()<p.px(180), "单项结果被纵向拉伸"
    QTest.keyClick(p.compare,Qt.Key_Space)
    assert app.custom==["珠光手镯"]
    QTest.keyClick(p.compare,Qt.Key_Space)
    assert not app.custom
    app.qt.setActiveWindow(None)
    p.search.clear()
    p.resize(1080,744)
    settle(p)
    assert p.rail.isVisible() and p.body.isVisible()
    remaining=len(p.pages.more)
    bar=p.body.verticalScrollBar()
    assert remaining>0 and bar.maximum()>0
    bar.setValue(bar.maximum())
    settle(p)
    assert len(p.pages.more)<remaining and bar.value()>0
    p.tier="棱彩"
    settle(p)
    assert p.quality.text()=="棱彩" and bar.value()==0
    labels=[w.text() for w in p.body.widget().findChildren(QLabel)]
    assert "棱彩" in labels and "白银" not in labels and "黄金" not in labels
    p.search.setText("旋转至胜 牙仙子 珠光手镯")
    settle(p)
    QTest.keyClick(p.search, Qt.Key_Return)
    capture(p,"light-compare",1080,744,problems)
    p.reset()
    p.tabs.setCurrentIndex(0)
    p.sort_key="mastery"
    settle(p)
    assert p.roster.model().rows[0]["id"]==KAYN
    target=p.roster.model().index(1,0)
    QTest.mouseClick(p.roster.viewport(),Qt.LeftButton,pos=p.roster.visualRect(target).center())
    settle(p)
    assert p.current_id()==157 and p.tabs.currentIndex()==0
    p.resize(540,690)
    settle(p)
    assert p.shortcut.isVisible() and "亚索" in p.shortcut.text() and not p.body.isVisible()
    p.shortcut.click()
    settle(p)
    assert p.tabs.currentIndex()==1 and p.body.isVisible() and not p.rail.isVisible()
    app.island.screen_obj.logicalDotsPerInch=lambda:144
    app.theme="dark"
    p.sort_key=""
    p.reset()
    p.apply_theme()
    p.resize(1620,1116)
    p.tabs.setCurrentIndex(0)
    capture(p,"dark-board-150",1620,1116,problems)
    assert p.scale==1.5 and not p.narrow and p.rail.isVisible()
    print("筛选、连续滚动、单项布局、点选、宽窄切换、150% 缩放通过")


def check_contrast():
    def lum(hex_color):
        channels=[int(hex_color[i:i+2],16)/255 for i in (1,3,5)]
        return .05+sum(k*(s/12.92 if s<=.04045 else ((s+.055)/1.055)**2.4)
                       for k,s in zip([.2126,.7152,.0722],channels))
    for name,c in PALETTE.items():
        def ratio(a,b):
            high,low=sorted([lum(c.get(k,k)) for k in (a,b)],reverse=True)
            return high/low
        edge=min(ratio("stroke",bg) for bg in ("surface","rail","bg"))
        text=min(ratio(a,b) for a,b in (("blue","#ffffff"),("accent","soft"),("muted","rail"),
                                        ("muted","surface"),("muted","key"),("sub","bg")))
        assert edge>=3 and text>=4.5
        print(f"{name} 受测边线最低 {edge:.2f}，受测文本最低 {text:.2f}")


def run():
    check_contrast()
    QApplication.setAttribute(Qt.AA_DisableHighDpiScaling)
    qt = QApplication(["desktop-review"])
    qt.setQuitOnLastWindowClosed(False)
    qt.setFont(QFont("Microsoft YaHei UI", 10))
    app = Fixture(qt)
    p = app.panel
    problems = []
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        for prefix, w, h in (("", 1080, 744), ("narrow-", 540, 690)):
            for theme in ("dark", "light"):
                app.theme = theme
                p.apply_theme()
                p.resize(w, h)
                p.show()
                p.reset()
                for i, name in enumerate(PAGES):
                    p.tabs.setCurrentIndex(i)
                    capture(p, prefix+theme+"-"+name, w, h, problems)
                try:
                    interact(app)
                except AssertionError as exc:
                    problems.append(f"{prefix}{theme} 交互失败 {exc!s}")
                    app.custom.clear()
                    app.manual_augments.clear()
                    p.reset()
        check_layout(app,problems)
    finally:
        p.close()
        qt.processEvents()
    if problems:
        raise SystemExit("\n".join(problems))
    print(f"{app.patch} 凯隐 · 19 张离屏截图通过，保存在 {OUT}")


if __name__ == "__main__":
    run()
