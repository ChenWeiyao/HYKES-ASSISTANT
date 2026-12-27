"""按需打开的英雄资料窗口。局内覆盖层始终单独绘制。"""
import re
import time
from PyQt5.QtCore import Qt, QUrl, QTimer, QSize
from PyQt5.QtGui import QIcon, QScreen
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QScrollArea, QTabBar,
                             QMenu, QLabel, QShortcut, QSizePolicy)

from desk_art import Artwork
from desk_frame import apply_titlebar
from window_fit import limits, panel_scale
from desk_widgets import PALETTE, style, glyph, Search, Roster, HeroCover, text_rendering
from desk_pages import Pages, Tile
from desk_tools import ToolsPane
from guide import hero_rows, norm, aug_key, compatible, analyze
from stats import HOME, LABELS


class PageTabs(QTabBar):
    """标签共用同一字体，留出字形边缘和分数缩放的余量。"""
    def tabSizeHint(self, index):
        size = super().tabSizeHint(index)
        size.setWidth(size.width() + max(3, round(self.fontMetrics().height() * .2)))
        return size


class Panel(QWidget):
    def __init__(self, app):
        super().__init__(None, Qt.Window)
        self.app=app
        self.setObjectName("Desk")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle("海斗助手")
        if hasattr(app,"icon"):
            self.setWindowIcon(app.icon)
        self.cid=0
        self.pinned=False
        self.scale=1.
        self._screen_hooked=False
        self.colors=PALETTE[app.theme]
        self.narrow=False
        self.sort_key=self.tier=""
        self.pages=self.signature=self.list_key=self.last_page=None
        self.art=Artwork(app.hub,self)
        self.art.changed.connect(self.redraw)
        self.pending=QTimer(self)
        self.pending.setSingleShot(True)
        self.pending.timeout.connect(self.render)
        self.shell=self.box(self,True)
        self.top, self.nav = self.area("Top")
        self.tabs=PageTabs()
        self.tabs.setDrawBase(False)
        self.tabs.setElideMode(Qt.ElideNone)
        self.tabs.setExpanding(False)
        self.tabs.setAccessibleName("攻略页面")
        for text in ("概览","出装与技能","海克斯","数据来源"):
            self.tabs.addTab(text)
        self.nav.addWidget(self.tabs)
        self.nav.addStretch()
        self.update_btn=self.btn("",app.refresh,tip="刷新数据")
        self.theme=self.btn("",app.toggle_theme)
        self.nav.addWidget(self.update_btn)
        self.nav.addWidget(self.theme)

        self.home,self.middle=self.area("Home")
        self.shell.addWidget(self.home,1)
        self.rail,self.left=self.area("Rail",True)
        self.middle.addWidget(self.rail)
        self.header=self.box(self.left)
        self.shortcut=self.btn("",lambda:self.select(self.current_id()),"Plain","查看当前英雄出装")
        self.header.addWidget(self.shortcut)
        self.heading=QLabel("英雄榜")
        self.heading.setObjectName("Heading")
        self.total=QLabel()
        self.total.setObjectName("Hint")
        self.header.addWidget(self.heading)
        self.header.addWidget(self.total)
        self.header.addStretch()
        self.sort=self.btn("胜率",self.sort_list,"Plain","排序方式")
        self.header.addWidget(self.sort)
        self.hero_search=Search("搜索英雄、称号或英文名")
        self.left.addWidget(self.hero_search)
        self.roster=Roster(self)
        self.left.addWidget(self.roster,1)
        self.empty=QLabel()
        self.empty.setObjectName("Hint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.left.addWidget(self.empty,1)
        self.follow=self.btn("跟随本局英雄",self.reset,"Action")
        self.left.addWidget(self.follow)

        self.right,self.stack=self.area("Content",True)
        self.middle.addWidget(self.right,1)
        self.stack.addWidget(self.top)
        self.bar,self.controls=self.area("Filter")
        self.aug_search=Search("搜索海克斯，空格分隔")
        self.controls.addWidget(self.aug_search,1)
        self.quality=self.btn("全部品质",self.filter_menu,"FilterBtn")
        self.compare=self.btn("比较",self.confirm,"Primary","比较 1 至 3 个海克斯，持续 30 秒")
        self.mark=self.btn("标记已选",self.mark_selected,"Action","手动补记本局强化，再次点击取消")
        for b in (self.quality,self.compare,self.mark):
            self.controls.addWidget(b)
        self.stack.addWidget(self.bar)
        self.body=QScrollArea()
        self.body.setWidgetResizable(True)
        self.body.setObjectName("Body")
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body.setAccessibleName("攻略正文")
        self.body.verticalScrollBar().valueChanged.connect(self.more_rows)
        self.stack.addWidget(self.body,1)
        self.bottom,self.foot=self.area("Bottom")
        self.status=QLabel()
        self.status.setObjectName("Hint")
        self.status.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.foot.addWidget(self.status,1)
        self.history=self.btn("对局复盘",lambda:self.open_tool("review"),"Plain")
        self.settings_btn=self.btn("设置",lambda:self.open_tool("settings"),"Plain")
        for b in (self.history,self.settings_btn):
            self.foot.addWidget(b)
        self.stack.addWidget(self.bottom)
        self.tools=ToolsPane(self)
        self.shell.addWidget(self.tools,1)
        self.tools.hide()
        self.tabs.currentChanged.connect(self.switch)
        for search in (self.hero_search,self.aug_search):
            search.textChanged.connect(lambda:self.pending.start(90))
            search.returnPressed.connect(self.confirm)
        self.follow.setToolTip("取消固定和手动对比，恢复当前英雄")
        QShortcut("Esc",self,self.back)
        QShortcut("Ctrl+F",self,self.find)
        for i in range(4):
            QShortcut(f"Ctrl+{i+1}",self.home,lambda ix=i:self.tabs.setCurrentIndex(ix),context=Qt.WidgetWithChildrenShortcut)
        for widget in self.findChildren((QLabel, QTabBar, Search, QPushButton)):
            widget.setFont(text_rendering())
        self.apply_theme()

    def open_tool(self,kind):
        if kind=="review" and self.app.playing:
            return
        self.home.hide()
        self.tools.show()
        self.tools.open(kind)

    def back(self):
        if self.tools.kind:
            self.tools.leave()
            self.tools.hide()
            self.home.show()
            self.reflow()
            self.render()
        else:
            self.hide()

    def hideEvent(self,event):
        # 开局时会自动收起面板。已确认的安装继续准备，主动按返回或取消仍可中止。
        if self.tools.kind and not event.spontaneous() and self.tools.update_result[0]!="preparing":
            self.back()
        super().hideEvent(event)

    def closeEvent(self,event):
        super().closeEvent(event)
        if event.isAccepted() and not getattr(self.app,"settings",{}).get("close_to_tray",True):
            self.app.qt.quit()

    @staticmethod
    def box(parent,vertical=False):
        cls=QVBoxLayout if vertical else QHBoxLayout
        if isinstance(parent,QWidget):
            layout=cls(parent)
        else:
            layout=cls()
            parent.addLayout(layout)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(0)
        return layout

    def area(self,name,vertical=False):
        widget=QWidget()
        widget.setObjectName(name)
        return widget,self.box(widget,vertical)

    def btn(self, title, action, kind="", tip=""):
        button=QPushButton(title)
        button.setObjectName(kind)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(lambda _:action())
        if tip:
            button.setToolTip(tip)
        button.setAccessibleName(tip or title)
        return button

    def px(self,n):
        return round(n*self.scale)

    def margins(self,layout,*values):
        layout.setContentsMargins(*[self.px(v) for v in values])

    def apply_theme(self):
        screen=self.app.island.screen_obj
        if isinstance(screen,QScreen) and self.isVisible() and self.windowHandle():
            screen=self.windowHandle().screen() or screen
        self.scale=panel_scale(screen)
        self.colors=PALETTE[self.app.theme]
        self.setStyleSheet(style(self.app.theme,self.scale))
        if self.isVisible():
            apply_titlebar(self, self.app.theme, self.colors)
        w,h,_=limits(screen)
        self.setMinimumSize(min(w,self.px(460)),min(h,self.px(390)))
        if self.isVisible() and (self.width()>w or self.height()>h) and not self.isMaximized():
            self.resize(min(w,self.width()),min(h,self.height()))
            self.move(screen.availableGeometry().center()-self.rect().center())
        self.theme.setToolTip("切换至浅色" if self.app.theme=="dark" else "切换至深色")
        self.theme.setAccessibleName(self.theme.toolTip())
        for b,icon,size in ((self.theme,"sun" if self.app.theme=="dark" else "moon",19),
                            (self.update_btn,"refresh",18),(self.follow,"follow",17),
                            (self.history,"history",16),(self.settings_btn,"settings",16),
                            (self.sort,"sort",15),(self.quality,"filter",16)):
            b.setIcon(glyph(icon,self.colors["accent" if b==self.follow else "sub"],self.px(size)))
            b.setIconSize(QSize(self.px(size),self.px(size)))
        for b in (self.theme,self.update_btn):
            b.setFixedSize(self.px(36),self.px(36))
        for search in (self.hero_search,self.aug_search):
            search.apply(self)
        self.margins(self.left,12,0,12,13)
        self.margins(self.header,6,0,0,0)
        self.header.setSpacing(self.px(8))
        self.left.setSpacing(self.px(8))
        self.heading.setFixedHeight(self.px(52))
        self.follow.setMinimumHeight(self.px(36))
        self.shortcut.setIconSize(QSize(self.px(31),self.px(31)))
        self.shortcut.setFixedHeight(self.px(48))
        for b in (self.mark,self.quality,self.compare):
            b.setFixedHeight(self.px(37))
        self.top.setFixedHeight(self.px(61))
        self.bottom.setFixedHeight(self.px(50))
        self.controls.setSpacing(self.px(7))
        self.foot.setSpacing(self.px(7))
        self.signature=self.list_key=None
        self.tools.apply_theme()
        self.reflow()
        self.render()

    @property
    def search(self):
        return self.aug_search if self.tabs.currentIndex()==2 else self.hero_search

    @property
    def view(self):
        if self.tools.kind:
            return self.tools.body
        return self.roster if self.narrow and self.tabs.currentIndex()==0 else self.body

    def reflow(self):
        self.narrow=self.width()<self.px(860)
        front=self.tabs.currentIndex()==0
        self.tabs.setTabText(0,"英雄榜" if self.narrow else "概览")
        self.rail.setFixedWidth(self.px(282))
        if self.narrow and self.stack.indexOf(self.rail)<0:
            self.stack.insertWidget(1,self.rail,1)
        elif not self.narrow and self.middle.indexOf(self.rail)<0:
            self.middle.insertWidget(0,self.rail)
        if self.narrow:
            self.rail.setMinimumWidth(0)
            self.rail.setMaximumWidth(16777215)
        short=self.narrow and front and self.height()<self.px(380)
        self.bottom.setVisible(not short and self.height()>=self.px(275))
        self.top.setFixedHeight(self.px(43 if self.height()<self.px(275) else 61))
        self.margins(self.left,12,0,12,4 if short else 13)
        self.left.setSpacing(self.px(4 if short else 8))
        self.shortcut.setFixedHeight(self.px(36 if short else 48))
        self.rail.setVisible(front or not self.narrow)
        self.heading.setVisible(not self.narrow)
        self.total.setVisible(not self.narrow)
        self.shortcut.setVisible(self.narrow)
        self.body.setVisible(not (front and self.narrow))
        self.bar.setVisible(self.tabs.currentIndex()==2)
        inset=14 if self.narrow else 24
        self.margins(self.nav,inset,0,inset-5,0)
        self.margins(self.controls,inset,15,inset,0)
        self.margins(self.foot,inset,0,inset-6,0)
        self.layout().activate()

    def resizeEvent(self,e):
        super().resizeEvent(e)
        if not hasattr(self,"body"):
            return
        self.reflow()
        self.pending.start(35)

    def showEvent(self,e):
        super().showEvent(e)
        apply_titlebar(self, self.app.theme, self.colors)
        if not self._screen_hooked and self.windowHandle():
            self.windowHandle().screenChanged.connect(self.screen_changed)
            self._screen_hooked=True
        self.reflow()
        self.pending.start(0)

    def screen_changed(self,screen):
        if self.isVisible() and screen and isinstance(self.app.island.screen_obj,QScreen):
            QTimer.singleShot(0,self.apply_theme)

    def redraw(self):
        if self.tools.kind:
            for tile in self.tools.findChildren(Tile):
                tile.update()
            return
        self.roster.viewport().update()
        if self.narrow:
            self.update_shortcut(self.current_id())
        if self.body.widget():
            for cls in (Tile,HeroCover):
                for widget in self.body.widget().findChildren(cls):
                    widget.update()

    def menu(self,button,options,key,callback):
        m=QMenu(self)
        for value,text in options:
            action=m.addAction(text)
            action.setCheckable(True)
            action.setChecked(value==key)
            action.triggered.connect(lambda _,v=value,t=text:callback(v,t))
        m.exec_(button.mapToGlobal(button.rect().bottomLeft()))
        m.deleteLater()

    def sort_list(self):
        def choose(value,text):
            self.sort_key=value
            self.render()
            self.roster.scrollToTop()
        options=[("","默认排序"),("win","胜率"),("recent","近玩"),("mastery","熟练度"),("opgg","OP.GG")]
        self.menu(self.sort,options,self.sort_key,choose)

    def filter_menu(self):
        def choose(value,text):
            self.tier=value
            self.quality.setText(text)
            self.render()
        self.menu(self.quality,[("","全部品质"),("棱彩","棱彩"),("黄金","黄金"),("白银","白银")],self.tier,choose)

    def switch(self):
        if self.tabs.currentIndex()!=2:
            self.aug_search.clear()
        self.reflow()
        self.render()

    def find(self):
        if self.tools.kind:
            return
        if self.narrow and self.tabs.currentIndex()!=2:
            self.tabs.setCurrentIndex(0)
        self.search.setFocus()
        self.search.selectAll()

    def reset(self):
        self.cid=0
        self.pinned=False
        self.hero_search.clear()
        self.aug_search.clear()
        self.app.custom=[]
        self.tier=""
        self.quality.setText("全部品质")
        self.render()

    def current_id(self):
        return (self.cid if self.pinned else self.app.state.get("champion")) or self.app.default_id()

    def personal(self,cid):
        n=self.app.state.get("recent",{}).get(cid,0)
        mastery=self.app.state.get("mastery",{}).get(cid,0)
        return "    ·    ".join(filter(None,[f"近玩 {n} 局" if n else "",f"熟练度 {mastery:,}" if mastery else ""]))

    def browse(self,cid):
        self.cid,self.pinned=cid,True
        self.app.custom=[]
        if self.narrow or self.tabs.currentIndex()==3:
            self.tabs.setCurrentIndex(1 if self.narrow else 0)
        self.render()

    def select(self,cid):
        self.cid,self.pinned=cid,True
        self.app.custom=[]
        self.tabs.setCurrentIndex(1)
        self.render()

    def open_url(self,text):
        url=QUrl(text)
        if url.scheme()=="https" and url.host() in {QUrl(x).host() for x in HOME.values()}:
            QDesktopServices.openUrl(url)

    def filtered(self):
        q=norm(self.hero_search.text())
        state=self.app.state
        ids=state.get("candidates") if state.get("phase")=="ChampSelect" and not q else None
        rows=[h for h in hero_rows(self.app.heroes,state,ids)
              if not q or any(q in norm(h.get(k,"")) for k in ("name","slug","title","id"))]
        if self.sort_key=="opgg":
            rows.sort(key=lambda h:h.get("records",{}).get("opgg",{}).get("rank") or 999)
        elif self.sort_key:
            key={"recent":"played","mastery":"points","win":"win"}[self.sort_key]
            rows.sort(key=lambda h:h.get(key) if h.get(key) is not None else -1,reverse=True)
        return rows

    def match(self):
        text=self.aug_search.text().strip()
        if not text:
            return []
        names=self.app.catalog
        if aug_key(text) in names:
            return [names[aug_key(text)]]
        keys=[aug_key(x) for x in re.split(r"[，,、\s]+",text) if x]
        if keys and all(k in names for k in keys):
            return [names[k] for k in dict.fromkeys(keys)]
        return [a for key,a in names.items() if any(q in key for q in keys)]

    def auto_choices(self):
        state=self.app.state
        return (self.current_id()==state.get("champion") and bool(state.get("choices"))
                and not state.get("manual"))

    def confirm(self):
        if self.tabs.currentIndex()!=2 or self.sender() is self.hero_search:
            rows=self.filtered()
            if rows:
                self.select(rows[0]["id"])
        else:
            if self.auto_choices():
                return
            if not self.aug_search.text().strip() and self.app.custom and self.current_id()==self.app.custom_id:
                self.app.custom=[]
                self.render()
                return
            found=self.match()
            if 1<=len(found)<=3 and self.aug_search.text().strip():
                self.app.custom=[x["name"] for x in found]
                self.app.custom_time=time.monotonic()
                self.app.custom_id=self.current_id()
                self.aug_search.clear()
                self.render()

    def mark_selected(self):
        matches=self.match()
        if (len(matches)!=1 or not self.app.live or not self.app.state.get("live")
                or self.current_id()!=self.app.state.get("champion")):
            return
        name=matches[0]["name"]
        chosen=self.app.manual_augments
        if name in chosen:
            chosen.remove(name)
        elif len(chosen)<6:
            chosen.append(name)
        self.app.custom=[]
        self.aug_search.clear()
        self.render()

    def update_roster(self,cid):
        state=self.app.state
        if self.narrow:
            self.update_shortcut(cid)
        key=(id(self.app.heroes),str([state.get(k) for k in ("champion","phase","candidates","recent",
             "recent_full","mastery","allies","unverified_candidates")]),self.sort_key,self.hero_search.text())
        if self.list_key!=key:
            rows=self.filtered()
            bar=self.roster.verticalScrollBar()
            old=bar.value() if self.list_key and key[-2:]==self.list_key[-2:] else 0
            self.list_key=key
            self.roster.model().replace(rows)
            self.roster.doItemsLayout()
            bar.setValue(old)
            self.total.setText(str(len(rows)))
            self.heading.setText("可选英雄" if state.get("phase")=="ChampSelect" and not key[-1] else "英雄榜")
            self.empty.setText("正在确认可用英雄…" if state.get("unverified_candidates") and not key[-1]
                               else "没有匹配的英雄" if key[-1] else "暂无英雄资料")
            self.roster.setVisible(bool(rows))
            self.empty.setVisible(not rows)
            self.sort.setText({"win":"胜率","recent":"近玩","mastery":"熟练度","opgg":"OP.GG"}.get(
                self.sort_key,"综合" if state.get("phase")=="ChampSelect" else "胜率"))
        self.roster.viewport().update()

    def update_shortcut(self,cid):
        hero=self.app.heroes.get(cid)
        self.shortcut.setEnabled(bool(hero))
        self.shortcut.setText("  "+hero["name"]+"   ·   查看出装  ›" if hero else "等待英雄资料")
        self.shortcut.setIcon(QIcon(self.art.hero(hero)) if hero else QIcon())

    def update_controls(self,cid):
        a=self.app
        phase=a.state.get("demo") or ("已暂停" if a.hidden else
            "等待客户端" if a.state.get("phase")=="Offline" else "对局中" if a.live else "自动提示")
        ocr="识别不可用" if a.monitor.scan_error else "识别已开" if a.monitor.ocr_enabled else "识别已关"
        online=sum(a.hub.status.get((s,0))=="在线" for s in LABELS)
        if a.state.get("mayhem_variant")=="classic":
            phase="经典版 · 暂停提示"
        elif a.patch and not getattr(a.hub,"ready",True):
            phase="等待版本同步"
        patch_label="游戏补丁" if getattr(a.hub,"game_patch","") else "攻略补丁"
        patch=f"{patch_label} {a.patch}" if a.patch else "补丁同步中"
        base="   ·   ".join([phase,patch])
        source="本地缓存" if not online and a.hub.ranks else f"{online}/4 站在线"
        detail=f"{base}   ·   {source}   ·   {ocr}"
        available=self.status.width()
        metrics=self.status.fontMetrics()
        options=(base,patch) if self.narrow else (detail,base,patch)
        self.status.setText(next((text for text in options if metrics.horizontalAdvance(text)<=available),phase))
        self.status.setToolTip(detail+"\n补丁号用于匹配英雄联盟攻略。助手版本可在设置中查看。")
        self.follow.setEnabled(bool(self.pinned or a.custom or self.hero_search.text() or self.aug_search.text()))
        self.follow.setText("跟随本局英雄" if a.state.get("champion") else "恢复默认浏览")
        self.history.setEnabled(not a.playing)
        self.history.setToolTip("选人或对局结束后可查看" if a.playing else "查看最近的海克斯大乱斗战绩和建议")
        self.update_btn.setEnabled(time.monotonic()>=a.refresh_after)
        show=self.tabs.currentIndex()==2 and a.live and a.state.get("live") and cid==a.state.get("champion")
        self.mark.setVisible(bool(show))

    def more_rows(self,value):
        if self.pages and self.pages.more and value>=self.body.verticalScrollBar().maximum()-self.px(150):
            self.pages.append_batch()

    def render(self):
        if not self.isVisible():
            return
        if self.tools.kind:
            self.tools.render()
            return
        a,cid,tab=self.app,self.current_id(),self.tabs.currentIndex()
        self.update_controls(cid)
        self.update_roster(cid)
        if self.narrow and tab==0:
            return
        hero=a.heroes.get(cid,{})
        if hero and tab!=3:
            a.hub.hero(cid,hero.get("slug"))
        me=a.state.get("champion")
        state=a.state if cid==me else {"champion":cid}
        # 已结束的手动比较不用等下一次客户端轮询才收起。
        if state.get("mayhem_variant")=="classic":
            state={"champion":cid}
        if state.get("manual"):
            state=dict(state,choices=[])
        query=self.aug_search.text().strip()
        key=(cid,tab,query,self.tier)
        # 只响应会改变本页的内容。忽略心跳、游戏时钟和空闲时的金币变化。
        live_keys=("champion","items","enemies","enemy_items","augments","choices","playstyle",
                   "live","mayhem","spells","allies","recent","mastery","skills","level")
        fingerprint=(key,self.narrow,self.body.width()//self.px(10),a.hub.revision,
                     str([state.get(k) for k in live_keys]),(state.get("combat") or {}).get("critChance"),
                     str(a.custom),a.custom_id,str(a.manual_augments),a.patch,str(a.hub.status) if tab==3 else "")
        if self.signature==fingerprint and tab!=1 and not (tab==0 and self.pages and self.pages.guide.get("quest_plan")):
            return
        found=self.match() if query else []
        if tab==2:
            comparing=bool(state.get("choices") or (a.custom and cid==a.custom_id))
            self.quality.setEnabled(not query and not comparing)
            self.quality.setText("全部品质" if query or comparing else self.tier or "全部品质")
            self.quality.setToolTip("清空搜索或结束比较后可筛选品质" if query or comparing else "筛选品质")
            end=bool(a.custom and cid==a.custom_id and not query and not self.auto_choices())
            self.compare.setText("结束" if end else "比较")
            self.compare.setToolTip("结束比较" if end else "当前优先显示对局选项" if self.auto_choices() else "比较 1 至 3 个海克斯，持续 30 秒")
            self.compare.setAccessibleName(self.compare.toolTip())
            self.compare.setEnabled(end or (1<=len(found)<=3 and not self.auto_choices()))
            self.mark.setEnabled(len(found)==1 and (len(a.manual_augments)<6 or found[0]["name"] in a.manual_augments))
            self.mark.setText("取消标记" if len(found)==1 and found[0]["name"] in a.manual_augments else "标记已选")
        if a.custom and cid==a.custom_id and not state.get("choices"):
            state=dict(state,choices=a.custom)
        if tab==2 and query:
            state=dict(state,choices=[x["name"] for x in found])
        details=a.hub.for_hero(cid) if hasattr(a.hub,"for_hero") else compatible(a.hub.details.get(cid,{}),a.patch)
        g=analyze(state,a.heroes,details,a.catalog,a.hub.items,a.hub.meta) if hero and tab!=3 else {}
        if (tab in (0,1) and fingerprint==self.signature and self.pages
                and self.pages.guide.get("component")==g.get("component")
                and self.pages.guide.get("quest_plan")==g.get("quest_plan")):
            return
        self.signature=fingerprint
        page=Pages(self,state,hero,details,g)
        if tab==3:
            page.sources()
        elif not hero:
            if a.patch and not a.heroes:
                page.notice(f"等待 {a.patch} 数据同步","其他版本的攻略已暂停。助手会自动重试。")
            else:
                page.notice("等待可选英雄" if a.state.get("phase")=="ChampSelect" else "暂时没有英雄资料","可在数据来源页查看同步状态")
        elif tab==0:
            page.overview()
        else:
            page.summary()
            if tab==1:
                page.builds()
            elif tab==2:
                rows=g["augments"] if found or not query else []
                if self.tier and not query and not state.get("choices"):
                    rows=[r for r in rows if r.get("tier")==self.tier]
                if query:
                    desc=("正在查看搜索结果。清空搜索返回对局选项。" if self.auto_choices()
                          else "回车比较，结果保留 30 秒" if 1<=len(found)<=3
                          else f"找到 {len(found)} 项，最多同时比较 3 项")
                elif state.get("choices"):
                    desc="本次比较    "+"  /  ".join(state["choices"])
                elif self.mark.isVisible():
                    marked=list(dict.fromkeys((state.get("augments") or [])+a.manual_augments))
                    desc="本局已选    "+"  /  ".join(marked) if marked else "可搜索单项海克斯，补记本局已选强化。"
                else:
                    desc="同一英雄和站点的历史选取率与胜率，缺失项显示为 —。"
                page.catalog(rows,desc)
        page.col.addStretch(1)
        old=self.body.verticalScrollBar().value() if key==self.last_page else 0
        if old and self.pages and self.pages.more:
            while page.more and len(page.more)>len(self.pages.more):
                page.append_batch()
        self.pages=page
        self.last_page=key
        self.body.setWidget(page.page)
        self.body.verticalScrollBar().setValue(old)
