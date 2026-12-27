"""海斗 · Windows 本地实时参考浮窗。"""
import argparse
import ctypes as ct
from ctypes import wintypes as wt
import logging
import os
import sys
from threading import Thread
import time
from pathlib import Path

os.environ.setdefault("QT_AUTO_SCREEN_SCALE_FACTOR","0")
os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING","0")
ct.windll.user32.SetProcessDpiAwarenessContext(-4)

from PyQt5.QtCore import Qt, QTimer, QAbstractNativeEventFilter, QLockFile, QObject, pyqtSignal
from qt_runtime import QApplication
from PyQt5.QtWidgets import QMenu, QSystemTrayIcon
from guide import analyze, hero_rows, normalize_state, summoner_pair
from patch_sync import match_state
from prompts import PromptGate
from hud_view import make_view
from stats import Hub, ROOT, CACHE, LABELS, read, save
from island import Island, icon, game_screen, foreground_bounds, user
from panel import Panel, style
from window_fit import limits, panel_scale
from monitor import Monitor, STEPS, rehearsal
from reroll import OfferTracker
from quest_signal import QuestSignal
from playstyle import label as style_label
from league import LIVE_PHASES
import app_release
import update_install
from hotkey_runtime import Hotkeys
import open_startup

PREFS = ROOT / "preferences.json"
ACTIVE = LIVE_PHASES | {"ChampSelect"}


class Keys(QAbstractNativeEventFilter):
    def __init__(self, app):
        super().__init__()
        self.manager = Hotkeys(user, app.settings.get("hotkeys"), app.dispatch_key)
        app.qt.installNativeEventFilter(self)

    def nativeEventFilter(self, kind, msg):
        m = wt.MSG.from_address(int(msg))
        if m.message==0x312:
            code, combo = m.wParam, m.lParam
            if self.manager.action_for(code,combo):
                QTimer.singleShot(0,lambda:self.manager.deliver(code,combo))
                return True, 0
        return False, 0


class Controller(QObject):
    detection_changed = pyqtSignal()

    def __init__(self, qt, options):
        super().__init__(qt)
        self.qt, self.options = qt, options
        self.icon = icon()
        self.settings = read(PREFS,{})
        self.theme = options.theme or self.settings.get("theme","dark")
        self.hub, self.monitor = Hub(), Monitor(start_workers=not (options.check and getattr(sys,'frozen',False)))
        self.monitor.ocr_enabled = self.settings.get("ocr",True)
        self.step = -1
        self.demo_base = {}
        self.playing = self.live = False
        self.locked = self.hidden = False
        self.gate = PromptGate()
        self.offers = OfferTracker()
        self.quest_signal = QuestSignal()
        self.style_override = None
        self.prompt = ""
        self.rows = []
        self.guide = {}
        self.presented = False
        self.last_display = None
        self.revision = -1
        self.next_screen = self.next_panel = self.refresh_after = self.next_audit = 0
        self.fetch_id, self.fetch_at = 0, 0
        self.view, self.state, self.heroes, self.catalog = {}, {}, {}, {}
        self.custom, self.custom_id, self.custom_time = [], 0, 0
        self.manual_augments = []
        self.patch = ""
        self.audit = None
        if not options.check:
            from audit import Audit
            self.audit = Audit(ROOT/"reports")
        self.island = Island(self)
        if options.check:
            self.island.setAttribute(Qt.WA_DontShowOnScreen)
        home = game_screen() or min(qt.screens(),key=lambda s:s.geometry().x())
        self.island.locate(home)
        self.last_game_screen = home.name()
        self.keys = None
        self.panel = Panel(self)
        self.menu = QMenu()
        self.tray = QSystemTrayIcon(self.icon)
        self.tray.setToolTip("对局提示已启用 · 单击查看详情，右键设置")
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(lambda reason: self.toggle_panel() if reason==QSystemTrayIcon.Trigger else None)
        self.menu.aboutToShow.connect(self.update_actions)
        self.init_menu()
        self.theme_ui()
        self.keys = None if options.check else Keys(self)
        if not options.check:
            self.tray.show()
        if options.demo:
            self.toggle_demo()
        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)
        # 画面发生变化时由 Qt 主线程立即刷新，避免再等一次 280 ms 定时器。
        self.detection_changed.connect(self.tick, Qt.QueuedConnection)
        self.monitor.on_detection = self.detection_changed.emit
        self.timer.start(280)
        self.tick()
        self.qt.aboutToQuit.connect(self.close)
        for screen in self.qt.screens():
            self.watch_screen(screen)
        self.qt.screenAdded.connect(self.watch_screen)
        self.qt.screenRemoved.connect(self.screen_removed)

    def watch_screen(self, screen):
        screen.availableGeometryChanged.connect(self.display_changed)
        screen.logicalDotsPerInchChanged.connect(self.display_changed)

    def screen_removed(self, screen):
        if self.island.screen_obj == screen and self.qt.screens():
            home = self.qt.primaryScreen() or self.qt.screens()[0]
            self.island.locate(home,True)
            self.last_game_screen = home.name()
            self.next_screen = 0
        self.display_changed()

    def display_changed(self):
        if self.island.screen_obj in self.qt.screens():
            self.island.locate(self.island.screen_obj)
            self.present()
        if self.panel.isVisible():
            self.panel.apply_theme()

    def init_menu(self):
        def add(label,func):
            return self.menu.addAction(label,func)
        self.panel_action=add("英雄与详情",self.toggle_panel)
        self.compare_action=add("对比海克斯",self.compare)
        self.style_menu=self.menu.addMenu("本局流派")
        add("数据来源",lambda:self.open_panel("source"))
        self.menu.addSeparator()
        self.history_act=add("对局复盘",lambda:self.open_panel("review"))
        add("设置",lambda:self.open_panel("settings"))
        self.demo_act=add("结束体验",self.toggle_demo)
        self.next_act=add("下一步",self.next_step)
        self.menu.addSeparator()
        self.lock_act=add("鼠标穿透",self.toggle_lock)
        self.visibility=add("隐藏浮窗",self.toggle_visible)
        add("恢复左上角",self.reset_position)
        self.zoom = self.menu.addMenu("浮窗大小")
        self.scales = {}
        for pct,label in ((90,"紧凑"),(100,"标准"),(115,"大字"),(130,"特大")):
            a=self.zoom.addAction(f"{label}    {pct}%",lambda _=False,value=pct:self.resize_island(value))
            a.setCheckable(True)
            self.scales[pct]=a
        self.opacity_menu=self.menu.addMenu("背景不透明度")
        self.opacity_options={}
        for pct in (45,65,80,95):
            a=self.opacity_menu.addAction(f"{pct}%",lambda _=False,value=pct:self.set_opacity(value))
            a.setCheckable(True)
            self.opacity_options[pct]=a
        self.theme_act=add("主题",self.toggle_theme)
        self.ocr_act=add("本机文字识别",self.toggle_ocr)
        self.menu.addSeparator()
        open_startup.add_to_tray(self.menu)
        add("退出海斗助手",self.qt.quit)

    def update_actions(self):
        style = self.guide.get("style") or {}
        self.style_menu.clear()
        self.style_menu.menuAction().setVisible(bool(self.live and style))
        if self.live and style:
            for key in ["",*style["options"]]:
                name = style_label(self.state.get("champion"),key) if key else "自动判断"
                action = self.style_menu.addAction(name,lambda _=False,k=key:self.choose_style(k))
                action.setCheckable(True)
                action.setChecked(key==self.state.get("playstyle",""))
        self.demo_act.setVisible(self.step>=0)
        self.history_act.setEnabled(not self.playing)
        for pct,action in self.scales.items():
            action.setChecked(pct==self.settings.get("zoom",100))
        for pct,action in self.opacity_options.items():
            action.setChecked(pct==self.settings.get("opacity",65))
        self.next_act.setVisible(self.step>=0)
        self.next_act.setText("下一步 · "+STEPS[(self.step+1)%len(STEPS)])
        def name(label,action):
            key = self.shortcut(action)
            return label + ("    "+key if key else "")
        self.panel_action.setText(name("英雄与详情","panel"))
        self.compare_action.setText(name("对比海克斯","compare"))
        self.style_menu.setTitle(name("本局流派","style"))
        self.lock_act.setText(name(("关闭" if self.locked else "开启")+"鼠标穿透","lock"))
        self.visibility.setText(name(("恢复" if self.hidden else "暂停")+"自动提示","visible"))
        self.theme_act.setText("主窗口切换至"+("浅色" if self.theme=="dark" else "深色"))
        self.ocr_act.setText(("关闭" if self.monitor.ocr_enabled else "开启")+"商店、属性和海克斯识别")

    def choose_style(self, key):
        if self.live and self.state.get("champion"):
            self.style_override = (self.state["champion"],key) if key else None
            self.tick()

    def confirm_quest(self):
        name = self.state.get("quest_pending")
        if (name and self.live and self.presented and self.view.get("quest_pending")==name
                and name not in self.manual_augments and len(self.manual_augments)<6
                and foreground_bounds() is not None):
            self.manual_augments.append(name)
            self.tick()

    def cycle_style(self):
        # 仅在本局提示已显示时切换，不额外弹窗，也不对游戏发送按键。
        style = self.guide.get("style") or {}
        if not (self.live and self.presented and len(style.get("options",[]))>1):
            return
        options = ["",*(s for s in style["options"] if s!=style["automatic"]),style["automatic"]]
        active = style["key"] if style["manual"] else ""
        self.choose_style(options[(options.index(active)+1)%len(options)])

    def shortcut(self, action):
        return self.keys.manager.active(action) if self.keys else ""

    def dispatch_key(self, action):
        editor = self.panel.tools.key_editor
        if editor is not None:
            editor.capture(self.shortcut(action))
            return
        handlers = {"visible":self.toggle_visible, "lock":self.toggle_lock, "panel":self.toggle_panel,
                    "style":self.cycle_style, "compare":self.compare, "quest":self.confirm_quest}
        handlers[action]()

    def change_shortcuts(self, config):
        def persist(updated):
            save(PREFS, dict(self.settings,hotkeys=updated))
            self.settings["hotkeys"] = updated
        if self.keys:
            self.keys.manager.apply(config,persist)
        else:
            self.settings["hotkeys"] = config
        self.panel.signature = None

    def refresh(self):
        self.refresh_after = time.monotonic()+20
        self.hub.refresh(True)
        cid = self.panel.current_id()
        self.hub.hero(cid, self.heroes.get(cid,{}).get("slug"),True)
        self.panel.render()

    def default_id(self):
        if not self.rows and self.state.get("phase") == "ChampSelect":
            return 0
        return self.rows[0]["id"] if self.rows else next(iter(self.heroes),0)

    def setting(self, key, value):
        self.settings[key] = value
        if not self.options.check:
            try:
                save(PREFS,self.settings)
            except OSError:
                logging.warning("偏好未保存")

    def theme_ui(self):
        self.panel.apply_theme()
        self.menu.setStyleSheet(style(self.theme,self.island.factor))

    def toggle_theme(self):
        self.theme = "light" if self.theme=="dark" else "dark"
        self.setting("theme",self.theme)
        self.theme_ui()

    def toggle_ocr(self):
        self.monitor.ocr_enabled = not self.monitor.ocr_enabled
        self.setting("ocr",self.monitor.ocr_enabled)

    def toggle_lock(self):
        self.locked = not self.locked
        self.island.lock(self.locked)

    def toggle_visible(self):
        self.hidden = not self.hidden
        self.tray.setToolTip(("自动提示已暂停" if self.hidden else "对局提示已启用")+" · 单击查看详情，右键设置")
        self.present()

    def present(self):
        # 只对实际显示的窗口做事件记录。手动预览与用户暂停的自动提醒彼此独立。
        preview = self.step>=0
        prompt = self.view.get("prompt")
        target = foreground_bounds(prompt=="select") if prompt and not self.hidden and not preview else None
        wanted = bool(prompt) and (preview or target is not None)
        if target is not None:
            wanted = self.island.follow(target)
        if self.island.isVisible() != wanted:
            self.island.setVisible(wanted)
            if wanted:
                self.island.lock(self.locked, force=True)
        self.presented = self.island.isVisible()

    def set_opacity(self,value):
        self.setting("opacity",value)
        self.island.update()

    def reset_position(self):
        home = game_screen() or min(self.qt.screens(),key=lambda s:s.geometry().x())
        self.setting("position",{})
        self.island.locate(home, True)
        self.present()

    def resize_island(self, value):
        self.setting("zoom",value)
        self.island.locate(self.island.screen_obj)
        self.present()

    def toggle_panel(self):
        if self.panel.isVisible():
            self.panel.hide()
        else:
            self.open_panel("board")

    def compare(self):
        self.panel.reset()
        self.open_panel("aug")
        self.panel.search.setFocus()
        self.panel.search.selectAll()

    def open_panel(self, action):
        panel = self.panel
        if action=="review" and self.playing:
            return
        if panel.tools.kind:
            panel.back()
        if action in {"review","settings"}:
            panel.open_tool(action)
        elif isinstance(action,int):
            panel.select(action)
        else:
            if action in {"build","aug"}:
                panel.reset()
            panel.tabs.setCurrentIndex({"board":0,"build":1,"aug":2,"source":3}.get(action,0))
        if not panel.isVisible():
            b = self.island.screen_obj.availableGeometry()
            w,h,_ = limits(self.island.screen_obj)
            k = panel_scale(self.island.screen_obj)
            panel.apply_theme()
            panel.resize(min(round(1080*k),w),min(round(744*k),h))
            panel.move(b.center()-panel.rect().center())
            panel.show()
        panel.apply_theme()
        panel.raise_()
        panel.activateWindow()

    def toggle_demo(self, snapshot=None):
        if self.step >= 0:
            self.step = -1
            self.demo_base = {}
        elif not self.playing:
            # 只在开始体验时固定一次场景，不把历史状态送进实时推荐。
            keys = ("champion","allies","enemies","items","enemy_items","time","level","augments")
            self.demo_base = {key:snapshot[key] for key in keys if snapshot and key in snapshot}
            self.step = 0
        self.next_panel = 0

    def next_step(self):
        if self.step>=0:
            self.step = (self.step+1)%len(STEPS)
            self.next_panel = 0

    def tick(self):
        now = time.monotonic()
        hub = self.hub
        actual = self.monitor.current()
        hub.sync(actual.get("game_patch"))
        hub.poll()
        hub.refresh()
        hub.sync(None)
        revised = self.revision != hub.revision
        if revised:
            self.revision = hub.revision
            if self.patch != hub.patch:
                self.quest_signal.reset()
                self.offers.reset()
                self.custom.clear()
                self.manual_augments.clear()
                self.style_override = None
                self.gate.reset()
            self.patch,self.heroes = hub.patch,hub.heroes
            if self.catalog is not hub.catalog:
                self.catalog = hub.catalog
                self.monitor.names = {a["name"]: a.get("description") or "" for a in self.catalog.values()}
                self.quest_signal.allowed = frozenset(a["name"] for a in self.catalog.values()
                    if a.get("gear_rule") and any(a["gear_rule"].values()))
        actual = match_state(actual, self.catalog)
        was_playing = self.playing
        self.playing = actual["phase"] in ACTIVE
        if self.playing != was_playing:
            self.panel.hide()
            self.next_screen = 0
        if self.playing and self.step>=0:
            self.toggle_demo()
        live = actual["phase"] in LIVE_PHASES
        if live != self.live:
            self.live = live
            self.locked = live
            if live:
                self.panel.hide()
        self.island.lock(self.locked)
        state = rehearsal(self.demo_base,actual,self.step)
        state = normalize_state(state,self.heroes)
        if not (state.get("live") and actual.get("live") and state.get("mayhem")):
            self.manual_augments.clear()
        if self.manual_augments:
            if not self.quest_signal.pandora_seen and ("潘朵拉的盒子" in self.manual_augments
                                                       or "潘朵拉的盒子" in state.get("augments", [])):
                self.manual_augments[:] = [a for a in self.manual_augments if a=="潘朵拉的盒子"]
            state["augments"] = list(dict.fromkeys(state.get("augments",[]) + self.manual_augments))
        if state.get("live") and self.monitor.ocr_enabled and self.monitor.scan_error:
            state["ocr_error"] = True
        cid = state["champion"]
        if not self.playing or (cid and self.style_override and self.style_override[0]!=cid):
            self.style_override = None
        if self.style_override and self.live and self.style_override[0]==cid:
            state["playstyle"] = self.style_override[1]
        if self.custom and ((cid and self.custom_id!=cid) or now-self.custom_time>30):
            self.custom = []
        if self.custom and self.custom_id==cid and not state.get("choices") and not state.get("stat_cards"):
            state.update(choices=self.custom,manual=True)
        inferred, pending = self.quest_signal.observe(state, now)
        if inferred:
            state["augments"] = [*(state.get("augments") or []), *inferred]
            state["inferred_quests"] = inferred
        if pending and pending in self.quest_signal.allowed and len(self.manual_augments)<6 and not self.hidden:
            state["quest_pending"] = pending
        state = match_state(state, self.catalog)
        if offer := self.offers.observe(state, now):
            state["unrolled"] = offer
        if cid != self.fetch_id:
            self.fetch_id,self.fetch_at = cid,now + (.45 if state["phase"]=="ChampSelect" else 0)
        if cid in self.heroes and now>=self.fetch_at:
            hub.hero(cid,self.heroes[cid].get("slug"))
        changed = revised or state != self.state
        if changed:
            self.state = state
            self.guide = {}
            self.rows = []
            if state["phase"] in LIVE_PHASES and state.get("mayhem") is True:
                self.guide = analyze(state,self.heroes,hub.for_hero(cid),
                                     self.catalog,hub.items,hub.meta)
            else:
                candidates = state.get("candidates",[]) if state["phase"]=="ChampSelect" else None
                self.rows = hero_rows(self.heroes,state,candidates)
                if state["phase"]=="ChampSelect" and cid:
                    self.guide["summoners"] = summoner_pair(
                        state, hub.for_hero(cid), self.heroes.get(cid))
        if self.step>=0:
            self.gate.reset()
            prompt = ("select","level","augment","shop","stats","result")[self.step]
        else:
            prompt = self.gate.update(state,self.guide,now)
        if changed or self.prompt!=prompt:
            self.prompt = prompt
            self.view = make_view(state,self.rows,self.guide,prompt)
            if self.step>=0 and not self.view:
                self.view = dict(prompt="demo",note="正在载入体验资料…",demo=True)
            for h in self.view.get("rows",[]):
                hub.face(h)
            for item in self.view.get("first_items",[]):
                hub.item_icon(item)
            if self.view.get("component"):
                hub.item_icon(self.view["component"]["name"])
            if self.view and (self.island.view!=self.view or revised):
                self.island.render_view(self.view)
        self.present()
        if not self.presented:
            self.gate.pause_level()
        if self.keys:
            active = self.presented and self.view.get("quest_pending")
            self.keys.manager.set_quest(active)
            bound = self.shortcut("quest")
            if active and bound != self.view.get("quest_key"):
                self.view["quest_key"] = bound
                self.island.update()
        displayed = (self.presented,self.view.get("prompt",""),self.gate.shop_trigger)
        if self.audit and self.step < 0 and (
                changed or displayed!=self.last_display or now>=self.next_audit):
            self.last_display = displayed
            self.next_audit = now+1
            try:
                audit_view = dict(self.view, visible=self.presented, shop_trigger=self.gate.shop_trigger)
                self.audit.update(state,audit_view,{s:hub.status.get((s,0),"加载中") for s in LABELS})
            except Exception:
                logging.exception("对局记录失败")
        if now>=self.next_screen:
            self.next_screen = now + (4 if self.playing else 12)
            screen = game_screen()
            if screen and screen.name()!=self.last_game_screen:
                self.last_game_screen = screen.name()
                # 可见的实战提示刚由 present 按游戏客户区定位，不能再移回屏幕顶角。
                if not self.presented or self.step>=0:
                    self.island.locate(screen,True)
                self.theme_ui()
        if self.panel.isVisible() and (revised or now>=self.next_panel):
            self.next_panel=now+.9
            self.panel.render()

    def close(self):
        self.monitor.on_detection = None
        self.monitor.stop.set()
        self.monitor.ocr_wake.set()
        if self.keys:
            self.qt.removeNativeEventFilter(self.keys)
            self.keys.manager.close()
        self.hub.close()
        self.tray.hide()


def run():
    p = argparse.ArgumentParser()
    p.add_argument("--theme",choices=["dark","light"])
    p.add_argument("--demo",action="store_true")
    p.add_argument("--check",action="store_true")
    p.add_argument("--autostart",action="store_true")
    p.add_argument("--updated", help=argparse.SUPPRESS)
    opts = p.parse_args()
    CACHE.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(filename=str(CACHE/"app.log"),level=logging.WARNING,encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    check_failed = False
    def error(t, exc, tb):
        nonlocal check_failed
        check_failed = True
        logging.error("运行异常",exc_info=(t,exc,tb))
        if sys.stderr:
            sys.__excepthook__(t,exc,tb)
    sys.excepthook = error
    qt = QApplication(sys.argv[:1])
    qt.setApplicationName("海斗助手")
    qt.setApplicationDisplayName("海斗助手")
    qt.setQuitOnLastWindowClosed(False)
    mutex = QLockFile(str(CACHE/"running.lock"))
    if not opts.check and not mutex.tryLock(50):
        (CACHE/"show").touch()
        return 0
    if not opts.check and not opts.autostart and not opts.updated:
        open_startup.first_start()
    app = Controller(qt,opts)
    show_file = CACHE/"show"
    def show_again():
        if show_file.exists():
            show_file.unlink(missing_ok=True)
            if app.hidden:
                app.toggle_visible()
            if not app.live:
                app.open_panel("board")
    if opts.check:
        from check_ui import exercise
        QTimer.singleShot(2400,lambda: exercise(app))
    else:
        if opts.updated:
            def confirm_update():
                if update_install.started(opts.updated):
                    app.panel.tools.show_release("updated", app_release.VERSION)
                    if update_install.show_settings_after_update(app):
                        app.open_panel("settings")
            QTimer.singleShot(1200, confirm_update)
        if getattr(sys, "frozen", False):
            QTimer.singleShot(7000, lambda: Thread(target=update_install.cleanup,
                                                   name="update-cleanup", daemon=True).start())
        app.reopen = QTimer()
        app.reopen.timeout.connect(show_again)
        app.reopen.start(1200)
    code = qt.exec_()
    return 1 if opts.check and check_failed else code
