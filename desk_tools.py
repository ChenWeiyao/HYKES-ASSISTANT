"""桌面复盘和设置。战绩读取、选局、滚动和实时推荐各自独立。"""
from __future__ import annotations

from html import escape
import logging
from threading import Event, Thread
import time

from PyQt5.QtCore import Qt, QSize, QUrl, QRectF, pyqtSignal
from PyQt5.QtGui import QColor, QDesktopServices, QPainter, QPen
from PyQt5.QtWidgets import QWidget, QLabel, QScrollArea, QCheckBox, QApplication, QMessageBox

from desk_pages import Pages, Tile
from desk_widgets import glyph
from guide import compatible
from history import load_review
from match_advice import advice
from monitor import STEPS
from review_moments import highlights
import app_release
import open_startup
import update_install
from hotkey_config import DEFAULTS, TITLES, candidate, normalize
from shortcut_editor import ShortcutEditor

PROJECT = "https://github.com/ChenWeiyao/HYKES-ASSISTANT"


class Switch(QCheckBox):
    """沿用系统复选框的键盘和无障碍行为。"""
    def __init__(self, desk, title, checked, change):
        super().__init__()
        self.colors = desk.colors
        self.setAccessibleName(title)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedSize(desk.px(50), desk.px(32))
        self.clicked.connect(change)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(self.width()/50, self.height()/32)
        on = self.isChecked()
        c = self.colors
        if self.hasFocus():
            p.setPen(QPen(QColor(c["focus"]), 1.6))
            p.drawRoundedRect(QRectF(1,1,48,30),15,15)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["blue"] if on else c["stroke"]))
        p.drawRoundedRect(QRectF(5,5,40,22),11,11)
        p.setBrush(Qt.white)
        p.drawEllipse(QRectF(26 if on else 8,8,16,16))
        p.end()


def _date(row):
    stamp = row.get("started_at")
    return time.strftime("%Y.%m.%d  %H:%M", time.localtime(stamp)) if stamp else "时间未提供"


def _clock(seconds):
    return f"{seconds//60:02d}:{seconds%60:02d}"


def _outcome(row):
    return {True:"胜利",False:"失败"}.get(row.get("win"), "已结束")


def _hero(app, cid):
    return app.heroes.get(cid) or {"id":cid,"name":f"英雄 #{cid}"}


class ToolsPane(QWidget):
    loaded = pyqtSignal(int, object)
    release_checked = pyqtSignal(str, str)
    download_progress = pyqtSignal(object, int)
    update_finished = pyqtSignal(object, str, object, str)

    def __init__(self, panel):
        super().__init__()
        self.panel, self.app, self.art, self.px = panel, panel.app, panel.art, panel.px
        self.kind = ""
        self.generation = 0
        self.data = {}
        self.loading = self.expanded = False
        self.signature = None
        self.loaded.connect(self.accept_result, Qt.QueuedConnection)
        self.update_result = ("", "")
        self.update_error = ""
        self.reveal_update = False
        self.update_package = self.update_cancel = None
        self.progress_label = None
        self.progress = 0
        self.key_editor = None
        self.key_error = ""
        self.release_checked.connect(self.show_release, Qt.QueuedConnection)
        self.download_progress.connect(self.show_progress, Qt.QueuedConnection)
        self.update_finished.connect(self.finish_update, Qt.QueuedConnection)
        QApplication.instance().aboutToQuit.connect(self.stop_update)
        layout = panel.box(self, True)
        self.top, self.nav = panel.area("Top")
        layout.addWidget(self.top)
        self.back = panel.btn("返回", panel.back, "Plain")
        self.title = QLabel()
        self.title.setObjectName("Heading")
        self.source = QLabel()
        self.source.setObjectName("Hint")
        self.pick = panel.btn("切换对局", self.choose_match, "Action")
        self.reload = panel.btn("", self.request, tip="重新读取最近对局")
        self.theme = panel.btn("", self.app.toggle_theme)
        self.nav.addWidget(self.back)
        self.nav.addWidget(self.title)
        self.nav.addWidget(self.source)
        self.nav.addStretch()
        for w in (self.pick,self.reload,self.theme):
            self.nav.addWidget(w)
        self.body = QScrollArea()
        self.body.setWidgetResizable(True)
        self.body.setObjectName("Body")
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.body,1)

    def check_updates(self):
        if self.update_result[0]=="checking" or self.update_cancel:
            return
        self.show_release("checking","")

        def check():
            result = app_release.check_latest()
            try:
                self.release_checked.emit(*result)
            except RuntimeError:
                pass

        Thread(target=check,name="release-check",daemon=True).start()

    def show_release(self, status, version, error=""):
        self.update_result = status, version
        self.update_error = error
        self.reveal_update = status=="updated"
        if self.kind=="settings":
            self.render()

    def show_progress(self, cancel, percent):
        if cancel is self.update_cancel and not cancel.is_set() and percent!=self.progress:
            self.progress = percent
            if self.progress_label:
                self.progress_label.setText(f"正在下载  {percent}%")

    def stop_update(self):
        if self.update_cancel:
            self.update_cancel.set()

    def cancel_update(self):
        self.stop_update()
        self.show_release("cancelling",self.update_result[1])

    def confirm_restart(self, version):
        prompt = QMessageBox(QMessageBox.Question, "更新海斗助手",
                             f"现在重启海斗助手并安装 {version} 吗？\n更新会保留现有设置。",
                             QMessageBox.Yes | QMessageBox.No, self)
        prompt.button(QMessageBox.Yes).setText("重启安装")
        prompt.button(QMessageBox.No).setText("稍后")
        prompt.setDefaultButton(QMessageBox.No)
        return prompt.exec_() == QMessageBox.Yes

    def start_update(self):
        status,version = self.update_result
        if self.update_cancel or status not in ("new","ready"):
            return
        installing = status=="ready"
        if installing:
            if not update_install.idle(self.app):
                self.render()
                return
            if (not self.confirm_restart(version) or self.kind!="settings"
                    or not update_install.idle(self.app)):
                self.render()
                return
        package,self.update_package = self.update_package,None
        cancel = self.update_cancel = Event()
        self.progress = 0
        stage = "preparing" if installing else "downloading"
        self.show_release(stage,version)

        def run():
            result,error = None,""
            try:
                if installing:
                    result = update_install.prepare(package,cancel)
                else:
                    result = update_install.download(version,lambda n:self.download_progress.emit(cancel,n),cancel)
            except app_release.UpdateCancelled:
                cancel.set()
            except app_release.UpdateError as exc:
                error = str(exc)
            except Exception as exc:
                logging.warning("更新失败 %s",type(exc).__name__)
                error = "更新失败，请重新检查更新"
            try:
                self.update_finished.emit(cancel,stage,result,error)
            except RuntimeError:  # 窗口已销毁
                if installing and result is not None:
                    result.cancel()

        Thread(target=run,name="release-"+stage,daemon=True).start()

    def finish_update(self, cancel, stage, result, error):
        version = self.update_result[1]
        self.update_cancel = None
        if stage=="preparing" and result is not None:
            # 后台准备期间可能已开始匹配。只有在 GUI 线程再次确认后才交给安装器。
            try:
                if not cancel.is_set() and self.kind=="settings" and update_install.idle(self.app):
                    result.authorize()
                    self.app.qt.quit()
                    return
                cancel.set()
            except app_release.UpdateError as exc:
                error = str(exc)
            result.cancel()
        if cancel.is_set():
            self.show_release("new",version)
        elif error:
            self.show_release("failed",version,error)
        else:
            self.update_package = result
            self.show_release("ready",version)

    def change_startup(self, checked):
        open_startup.request_change(checked)
        # 注册表被拒绝时，立即恢复实际状态。
        self.signature = None
        self.render()

    def candidate_for(self, action, **changes):
        return candidate(self.hotkeys,action,**changes)

    def edit_key(self, action):
        if self.key_editor:
            return
        self.key_error = ""
        dialog = self.key_editor = ShortcutEditor(self,action,self.hotkeys[action])
        try:
            dialog.exec_()
        finally:
            self.key_editor = None
            dialog.deleteLater()
        if self.kind=="settings":
            self.signature = None
            self.render()

    def switch_keys(self, actions, enabled=None):
        self.key_error = ""
        try:
            updated = self.hotkeys
            if enabled is None:
                updated = {name:dict(entry,key=DEFAULTS[name]) for name,entry in updated.items()}
            else:
                for name in actions:
                    updated = candidate(updated,name,enabled=enabled)
            self.app.change_shortcuts(updated)
        except ValueError as exc:
            self.key_error = str(exc)
        except OSError:
            self.key_error = "未能保存快捷键，请检查用户目录权限"
        self.signature = None
        self.render()

    def apply_theme(self):
        self.scale, self.colors = self.panel.scale, self.panel.colors
        self.signature = None
        self.theme.setToolTip(self.panel.theme.toolTip())
        self.theme.setAccessibleName(self.theme.toolTip())
        self.panel.margins(self.nav,12,0,15,0)
        self.nav.setSpacing(self.px(8))
        self.top.setFixedHeight(self.px(56))
        for b, name in ((self.back,"back"),(self.reload,"refresh"),
                        (self.theme,"sun" if self.app.theme=="dark" else "moon")):
            b.setIcon(glyph(name,self.colors["sub"],self.px(18)))
            b.setIconSize(QSize(self.px(18),self.px(18)))
            if b!=self.back:
                b.setFixedSize(self.px(36),self.px(36))

    def open(self, kind):
        self.kind = kind
        review = kind=="review"
        self.title.setText("对局复盘" if review else "设置")
        self.body.setAccessibleName(self.title.text())
        self.reload.setVisible(review)
        self.back.setFocus()
        if review:
            self.request()
        else:
            self.render(reset=True)

    def leave(self):
        if self.update_result[0]=="preparing":
            self.stop_update()
        self.progress_label = None
        if self.key_editor:
            self.key_editor.reject()
        self.key_error = ""
        self.generation += 1
        self.kind, self.data, self.signature = "", {}, None
        self.loading = self.expanded = False
        if self.app.step>=0:
            self.app.toggle_demo()
        page = self.body.takeWidget()
        if page:
            page.deleteLater()

    def request(self, started_at=0):
        if self.app.playing or self.loading or not self.kind:
            return
        self.generation += 1
        token = self.generation
        self.data = {}
        self.loading, self.expanded = True, False
        self.render(reset=True)

        def read():
            try:
                result = load_review(started_at)
            except Exception as exc:
                logging.warning("读取复盘失败 %s",type(exc).__name__)
                result = {"error":"暂时无法读取战绩，请回到客户端大厅后重试。"}
            try:
                self.loaded.emit(token, result)
            except RuntimeError:
                pass  # 应用已退出

        Thread(target=read, name="match-review",daemon=True).start()

    def accept_result(self, token, data):
        if token!=self.generation or not self.kind or self.app.playing:
            return
        self.loading = False
        if self.kind=="settings":
            # 等资料到齐再开始，体验期间不因异步回包更换英雄。
            state = data.get("state") or {}
            self.app.toggle_demo(state if state.get("variant")=="standard" else {})
        else:
            self.data = data
        self.render(reset=True)

    def choose_match(self):
        rows = [(m["started_at"], f"{_date(m)}    {_hero(self.app,m['champion'])['name']}    "
                 f"{_outcome(m)}   {_clock(m['time'])}") for m in self.data.get("matches",())]
        current = self.data.get("state",{}).get("started_at")
        self.panel.menu(self.pick, rows, current, lambda value,_:self.request(value))

    def toggle_timeline(self):
        self.expanded = not self.expanded
        self.render()

    def render(self, reset=False):
        a = self.app
        if not self.kind:
            return
        first = next(iter(self.data.get("matches",())),{})
        selected = self.data.get("state",{}).get("started_at")
        self.source.setVisible(bool(selected and self.body.width()>=self.px(620)))
        self.source.setText("客户端最近可读的一局" if selected==first.get("started_at") else "客户端历史战绩")
        self.pick.setVisible(self.kind=="review" and bool(self.data.get("matches")))
        self.reload.setEnabled(not self.loading)
        settings = getattr(a,"settings",{})
        if self.kind=="settings":
            self.autostart = open_startup.enabled()
            status = self.update_result[0]
            self.install_blocked = status=="ready" and not update_install.idle(a)
            if status=="preparing" and not update_install.idle(a):
                self.stop_update()
                self.update_result = ("cancelling",self.update_result[1])
            self.hotkeys = normalize(settings.get("hotkeys"))
            keys = getattr(a,"keys",None)
            self.blocked = frozenset(keys.manager.blocked) if keys else frozenset()
        key = (self.kind,self.generation,self.loading,self.expanded,self.body.width(),a.theme,a.patch,
               (a.step,a.playing,a.hidden,a.monitor.ocr_enabled,settings.get("zoom"),settings.get("opacity"),
                self.autostart,self.update_result,settings.get("close_to_tray",True),bool(settings.get("position")),
                self.hotkeys,self.blocked,self.install_blocked,self.update_error)
               if self.kind=="settings" else (a.patch,a.hub.revision))
        reveal = self.kind=="settings" and self.reveal_update and self.isVisible()
        if not reset and self.signature==key and not reveal:
            return
        self.signature = key
        scroll = 0 if reset else self.body.verticalScrollBar().value()
        state = self.data.get("state",{})
        hero = _hero(a,state["champion"]) if state else {}
        page = ToolPage(self,state,hero,{}, {})
        self.progress_label = None
        if self.kind=="settings":
            page.settings(settings)
        elif self.loading:
            page.notice("正在读取对局…","从英雄联盟客户端获取海克斯大乱斗战绩")
        elif not state:
            page.notice("暂时没有可复盘的对局",self.data.get("error",""))
            row = page.box(page.col)
            row.addStretch()
            page.button(row,"重新读取",self.request,"refresh","Action")
            row.addStretch()
        else:
            page.review()
        page.col.addStretch()
        current = QApplication.focusWidget()
        focus = current.accessibleName() if current and self.body.isAncestorOf(current) else ""
        old = self.body.takeWidget()
        if old:
            old.deleteLater()
        self.body.setWidget(page.page)
        if reveal:
            self.reveal_update = False
            scroll = self.body.verticalScrollBar().maximum()
        self.body.verticalScrollBar().setValue(scroll)
        if focus:
            for widget in page.page.findChildren(QWidget):
                if widget.accessibleName()==focus:
                    widget.setFocus()
                    break


class ToolPage(Pages):
    def paragraph(self,layout,text):
        line = self.label(layout,"","Sub",wrap=True)
        line.setTextFormat(Qt.RichText)
        line.setText(f'<div style="line-height:135%">{escape(text)}</div>')

    def settings(self, values):
        a, pane = self.app, self.desk
        wide = pane.body.width() >= self.px(850)
        margin = max(self.col.contentsMargins().left(), (pane.body.width()-self.px(1040 if wide else 660))//2)
        root = self.col
        root.setContentsMargins(margin,self.px(20),margin,self.px(20))
        if wide:
            columns = self.box(root,space=24)
            left = self.box(columns,True,space=0)
            right = self.box(columns,True,space=0)
            columns.setStretch(0,1)
            columns.setStretch(1,1)
            self.col = left
        self.head("通用",space=0)
        group = self.group()
        self.toggle(group,"开机自启","登录 Windows 后在托盘静默运行",pane.autostart,pane.change_startup)
        self.sep(group)
        keep = values.get("close_to_tray",True)
        self.toggle(group,"关闭时最小化到托盘","关闭主窗口后继续运行" if keep else "关闭主窗口时退出海斗助手",
                    keep,lambda checked:self.apply_option("setting","close_to_tray",checked))
        self.sep(group)
        self.toggle(group,"深色模式","仅切换桌面主题，浮窗始终为深色",a.theme=="dark",
                    lambda _: self.apply_option("toggle_theme"))
        self.sep(group)
        self.toggle(group,"自动提示","仅对本次运行生效",not a.hidden,
                    lambda _: self.apply_option("toggle_visible"))
        self.head("局内浮窗")
        group = self.group()
        for key,title,options,default,callback in (
            ("zoom","浮窗大小",(90,100,115,130),100,"resize_island"),
            ("opacity","背景不透明度",(45,65,80,95),65,"set_opacity")):
            row = self.box(group,pad=(0,10))
            self.label(row,title,"Name",grow=1,wrap=True)
            self.option(row,title,values.get(key,default),options,callback)
            self.sep(group)
        self.toggle(group,"本机文字识别","识别商店、属性和海克斯选项",a.monitor.ocr_enabled,
                    lambda _: self.apply_option("toggle_ocr"))
        self.sep(group)
        row = self.box(group,pad=(0,10))
        self.label(row,"浮窗位置","Name",grow=1,wrap=True)
        reset = self.button(row,"恢复左上角",lambda:self.apply_option("reset_position"),"refresh","Action")
        reset.setToolTip("清除拖动保存的位置，恢复自动定位")
        if wide:
            left.addStretch()
            self.col = right
        self.head("功能体验",space=0 if wide else 19)
        group = self.group()
        group.addSpacing(self.px(14))
        if a.step<0:
            self.paragraph(group,"无需开局，预览选人、加点、海克斯、购物、属性加成和结算时的提示。")
        else:
            self.label(group,f"第 {a.step+1} 步，共 {len(STEPS)} 步    {STEPS[a.step]}","Advice",wrap=True)
            group.addSpacing(self.px(7))
            name = _hero(a,(getattr(a,"demo_base",{}) or {}).get("champion",14))["name"]
            tag = "终局取自战绩" if getattr(a,"demo_base",{}) else "模拟终局"
            self.paragraph(group,f"{name}   ·   {tag}。点击浮窗标题也可以前进，返回时结束体验。")
        row = self.box(group,pad=(0,14))
        if a.step>=0:
            self.button(row,"下一步" if a.step+1<len(STEPS) else "重新体验",a.next_step,"arrow","Action")
            self.button(row,"结束体验",a.toggle_demo,"close","Plain")
        else:
            text = "正在准备场景…" if pane.loading else "开始体验"
            button = self.button(row,text,pane.request,None,"Primary")
            button.setIcon(glyph("demo","#ffffff",self.px(16)))
            button.setEnabled(not a.playing and not pane.loading)
            if a.playing:
                self.label(row,"请在对局结束后体验","Hint",wrap=True,grow=1)
        row.addStretch()
        header = self.head("全局快捷键")
        any_on = any(item["enabled"] for item in pane.hotkeys.values())
        self.button(header,"全部关闭" if any_on else "全部开启",
                    lambda:pane.switch_keys(DEFAULTS,not any_on),None,"Plain")
        reset = self.button(header,"还原键位",lambda:pane.switch_keys(DEFAULTS),None,"Plain")
        reset.setToolTip("恢复六组默认键位，保留各项开关")
        group = self.group()
        for i,(name,item) in enumerate(pane.hotkeys.items()):
            if i:
                self.sep(group)
            row = self.box(group,pad=(0,4),space=5)
            title = TITLES[name]
            blocked = name in pane.blocked
            self.label(row,title+(" · 已占用" if blocked else ""),"Warn" if blocked else "Sub",grow=1,wrap=True)
            edit = self.button(row,item["key"],lambda action=name:pane.edit_key(action),None,"Key")
            edit.setToolTip("点击修改快捷键")
            edit.setAccessibleName("修改"+title+"快捷键")
            switch = Switch(pane,title,item["enabled"],
                            lambda checked,action=name:pane.switch_keys([action],checked))
            switch.setToolTip("停用快捷键" if item["enabled"] else "启用快捷键")
            row.addWidget(switch)
        if pane.key_error:
            self.note(pane.key_error,"Warn")
        elif pane.blocked:
            self.note("标为已占用的快捷键暂不可用，点击键位可修改。","Warn")
        self.head("关于海斗助手")
        group = self.group()
        row = self.box(group,pad=(0,10))
        lines = self.box(row,True,space=4)
        row.setStretch(0,1)
        self.label(lines,f"助手版本  {app_release.VERSION}","Name",wrap=True)
        status,ver = pane.update_result
        patch = f"适用游戏补丁  {a.patch}" if a.patch else "正在同步游戏补丁"
        ready = "排队、选人或对局期间无法安装" if pane.install_blocked else f"{ver} 已下载，更新将保留设置"
        info = {"current":"已是最新版本","error":"检查失败，请稍后重试","new":f"发现新版本  {ver}",
                "downloading":f"正在下载  {pane.progress}%","ready":ready,"preparing":"正在准备安装…",
                "cancelling":"正在取消…","failed":pane.update_error,"updated":f"已更新至 {ver}，设置已保留"}
        hint = self.label(lines,info.get(status,patch),"Warn" if status in ("error","failed") else "Hint",wrap=True)
        pane.progress_label = hint if status=="downloading" else None
        title,action = {"checking":("检查中…",None),"new":("下载更新",pane.start_update),
                        "downloading":("取消下载",pane.cancel_update),"ready":("重启安装",pane.start_update),
                        "preparing":("取消安装",pane.cancel_update),"cancelling":("取消中…",None)
                        }.get(status,("检查更新",pane.check_updates))
        update = self.button(row,title,action,None,"Action")
        update.setAccessibleName(title)
        update.setEnabled(action is not None and not (status=="ready" and pane.install_blocked))
        self.sep(group)
        links = self.box(group,vertical=pane.body.width()<self.px(395),pad=(0,7),space=3)
        for title,path in (("使用指南","/blob/main/docs/guide.md"),("反馈问题","/issues"),("项目主页","")):
            self.button(links,title,lambda path=path:self.visit(PROJECT+path),"go")
        links.addStretch()
        if wide:
            right.addStretch()
            self.col = root

    @staticmethod
    def visit(url):
        QDesktopServices.openUrl(QUrl(url))

    def toggle(self, group, title, hint, checked, change):
        row = self.box(group,pad=(0,11))
        lines = self.box(row,True,space=4)
        row.setStretch(0,1)
        self.label(lines,title,"Name",wrap=True)
        self.label(lines,hint,"Hint",wrap=True)
        switch = Switch(self.desk,title,checked,change)
        switch.setToolTip(title+("已开启" if checked else "已关闭"))
        switch.setAccessibleDescription(hint)
        row.addWidget(switch)

    def option(self, row, title, value, options, callback):
        def choose():
            self.desk.panel.menu(button,[(v,f"{v}%") for v in options],value,
                                 lambda v,_:self.apply_option(callback,v))
        button = self.button(row,f"{value}%",choose,"down","Action")
        button.setAccessibleName(title)

    def apply_option(self, method, *args):
        getattr(self.app,method)(*args)
        self.desk.render()

    def review(self):
        a, s, hub = self.app, self.state, self.app.hub
        same = bool(s.get("patch") and s["patch"]==a.patch and s.get("variant")=="standard")
        if same:
            hub.hero(s["champion"],self.hero.get("slug"))
        details = (hub.for_hero(s["champion"]) if hasattr(hub,"for_hero") else
                   compatible(hub.details.get(s["champion"],{}),a.patch)) if same else {}
        tips = advice(s,a.heroes,details,a.catalog if same else {},hub.items,hub.meta if same else {})
        self.score()
        wide = self.desk.body.width() >= self.px(900)
        root = self.col
        if wide:
            columns = self.box(root,space=22)
            left = self.box(columns,True,space=0)
            right = self.box(columns,True,space=0)
            columns.setStretch(0,2)
            columns.setStretch(1,3)
            self.col = right
        self.head("下次可以怎么打")
        if not same:
            self.label(self.col,"当前攻略与这局的版本或模式不同，已跳过装备与海克斯规则。","Warn",wrap=True)
            self.gap(8)
        if tips:
            self.notes(tips,True)
        else:
            self.label(self.col,"可核对的阵容或装备信息不足，暂时无法给出具体建议。",wrap=True)
        if wide:
            self.col.addStretch()
            self.col = left
        self.lineups()
        self.inventory("终局出装","item",[hub.items.get(i,f"装备 #{i}") for i in s.get("items",())])
        self.inventory("已选海克斯","augment",s.get("augments",()))
        if wide:
            self.col.addStretch()
            self.col = root
        self.note("结算只记录最终装备和已选海克斯，无法还原购买顺序或当时的其他选项。")
        frames = self.desk.data.get("frames",[])
        if not frames:
            self.note("这局的时间线不完整，仅展示结算数据。")
            return
        moments = highlights(frames)
        h = self.head("关键时段" if moments else "对局时间线")
        self.button(h,"收起时间线" if self.desk.expanded else "逐分钟查看",self.desk.toggle_timeline,"down")
        if moments:
            self.notes(moments,False)
        if self.desk.expanded:
            self.timeline(frames)

    def score(self):
        s = self.state
        row = self.box(self.col,space=14 if self.small else 22)
        row.addWidget(Tile(self.desk,"hero",self.hero,56))
        name = self.box(row,True,space=5)
        heading = self.box(name,space=12)
        self.label(heading,self.hero["name"],"Title")
        self.label(heading,_outcome(s),{True:"Victory",False:"Defeat"}.get(s.get("win"),"Heading"))
        heading.addStretch()
        row.setStretch(1,1)
        mode = "经典版" if s.get("variant")=="classic" else "海克斯大乱斗"
        duration = _clock(s["time"]) if s.get("time") else ""
        parts = [_date(s),mode if not self.small else "",duration,
                 f"对局补丁 {s['patch']}" if s.get("patch") else ""]
        self.label(name,"  ·  ".join(filter(None,parts)),wrap=True)
        stacked = self.desk.body.width()<self.px(790)
        if stacked:
            self.gap(14)
        stats = self.box(self.col,space=18) if stacked else row
        kda = " / ".join(str(s.get(k,"–")) for k in ("kills","deaths","assists"))
        for title,key in (("击杀 / 阵亡 / 助攻",""),("对英雄伤害","totalDamageDealtToChampions"),
                          ("承受伤害","totalDamageTaken")):
            if key and key not in s:
                continue
            stat = self.box(stats,True,space=3)
            self.label(stat,f"{s[key]:,}" if key else kda,"Big",right=not stacked)
            self.label(stat,title,"Hint",right=not stacked)
        if stacked:
            for n in range(stats.count()):
                stats.setStretch(n,1)

    def notes(self, rows, numbered):
        group = self.group()
        for i,(title,text) in enumerate(rows):
            if i:
                self.sep(group)
            row = self.box(group,pad=(0,13),space=12)
            if numbered:
                index = self.label(row,str(i+1),"FirstCap")
                index.setFixedSize(self.px(24),self.px(24))
                index.setAlignment(Qt.AlignCenter)
                row.setAlignment(index,Qt.AlignTop)
            content = self.box(row,True,space=5)
            self.label(content,title,"Advice",wrap=True)
            self.paragraph(content,text)
            row.setStretch(row.count()-1,1)

    def lineups(self):
        s = self.state
        self.head("双方阵容")
        group = self.group()
        for tag,side,builds in (("我方","allies","ally_builds"),("对方","enemies","enemy_builds")):
            ids = list(s.get(side,()))
            if tag=="我方" and ids:
                ids.insert(0,s["champion"])
            row = self.box(group,pad=(0,8),space=6)
            self.label(row,tag,"Sub")
            if not ids:
                self.label(row,"客户端未提供","Hint")
            for cid in ids:
                tile = Tile(self.desk,"hero",_hero(self.app,cid),34)
                gear = next((b["items"] for b in s.get(builds,()) if b["champion"]==cid),[])
                if gear:
                    tile.setToolTip(tile.name+"\n"+"  /  ".join(self.app.hub.items.get(k,f"#{k}") for k in gear))
                row.addStretch()
                row.addWidget(tile)
            if tag=="我方":
                self.sep(group)

    def inventory(self,title,kind,names):
        self.head(title)
        if not names:
            self.label(self.col,"没有可核对的记录","Hint")
            return
        group = self.group()
        group.addSpacing(self.px(5))
        for i in range(0,len(names),2):
            pair = self.box(group,pad=(0,5),space=10)
            for name in names[i:i+2]:
                row = self.box(pair)
                obj = name if kind=="item" else {"name":name}
                row.addWidget(Tile(self.desk,kind,obj,30))
                self.label(row,name,"Sub",grow=1,wrap=True)
                pair.setStretch(pair.count()-1,1)
            if i+1==len(names):
                pair.addStretch(1)
        group.addSpacing(self.px(5))

    def timeline(self, frames):
        self.gap(10)
        group = self.group()
        for f in [None,*frames]:
            row = self.box(group,pad=(0,7))
            if not f:
                values = ["时间","等级","击杀 / 阵亡 / 助攻","总金币","补刀"]
            else:
                kda = " / ".join(str(f.get(k,"–")) for k in ("kills","deaths","assists"))
                values = [_clock(f["time"]),f.get("level","–"),kda,f.get("total_gold","–"),f.get("cs","–")]
            for value,stretch in zip(values,(3,2,6,3,2)):
                self.label(row,value,"Sub" if f else "Name",grow=stretch,wrap=True)
            if not f:
                self.sep(group)
