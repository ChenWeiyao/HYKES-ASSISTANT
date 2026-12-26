"""桌面窗口的配色、矢量按钮、英雄列表和封面。局内浮窗独立使用自己的绘制逻辑。"""
import re

from PyQt5.QtCore import Qt, QSize, QRectF, QRect, QAbstractListModel, QModelIndex, QByteArray
from PyQt5.QtGui import (QPainter, QColor, QPixmap, QIcon, QPainterPath, QFont, QPalette,
                         QLinearGradient, QPen)
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import (QWidget, QStyledItemDelegate, QStyle, QLineEdit,
                             QAbstractItemView, QListView, QSizePolicy)
from guide import percent

PALETTE = {
    "dark": dict(bg="#101319", rail="#161a22", surface="#1b202a", border="#2b3240",
                 ink="#f3f6fc", sub="#b5bfce", muted="#9daabe", accent="#89b9ff",
                 soft="#203654", hover="#242d3c", stroke="#677892", focus="#86b5ff",
                 good="#6bdab6", alert="#ffc476", danger="#ff9c9c", key="#2a3342",
                 blue="#2068d6", platinum="#c6a6ff"),
    "light":dict(bg="#f5f7fb", rail="#edf1f7", surface="#ffffff", border="#dfe5ef",
                 ink="#182236", sub="#42516a", muted="#596984", accent="#175cc7",
                 soft="#dceaff", hover="#e4eaf4", stroke="#74839a", focus="#2169d6",
                 good="#08745e", alert="#945500", danger="#ac3035", key="#edf1f7",
                 blue="#165fd6", platinum="#7540af"),
}

# 在目标屏幕分辨率绘制图标，避免字体图标在不同 Windows 版本下缺字。
PATHS = {
    "search": '<circle cx="10.5" cy="10.5" r="6.8"/><path d="M16 16l5 5"/>',
    "sun": '<circle cx="12" cy="12" r="4.3"/><path d="M12 1v3m0 16v3M1 12h3m16 0h3M4.2 4.2l2.2 2.2m11.2 11.2 2.2 2.2M4.2 19.8l2.2-2.2M17.6 6.4l2.2-2.2"/>',
    "moon": '<path d="M21 14.5A9.6 9.6 0 0 1 9.5 3 9.4 9.4 0 1 0 21 14.5Z"/>',
    "refresh": '<path d="M21 4v6h-6M3 20v-6h6M20.6 9A9 9 0 0 0 5 6.5M3.4 15A9 9 0 0 0 19 17.5"/>',
    "follow": '<circle cx="12" cy="12" r="7.6"/><circle cx="12" cy="12" r="2.5"/><path d="M12 1v4m0 14v4M1 12h4m14 0h4"/>',
    "history": '<path d="M3 4v6h6M3.5 9A9 9 0 1 1 4 16M12 6.8V12l3.6 2.5"/>',
    "settings": '<path d="m10 2-.6 2.5-2.1 1.2-2.4-.8-2 3.5 1.9 1.8v3.6l-1.9 1.8 2 3.5 2.4-.8 2.1 1.2.6 2.5h4l.6-2.5 2.1-1.2 2.4.8 2-3.5-1.9-1.8v-3.6l1.9-1.8-2-3.5-2.4.8-2.1-1.2L14 2z"/><circle cx="12" cy="12" r="3.4"/>',
    "back": '<path d="M20 12H4m7-7-7 7 7 7"/>',
    "demo": '<rect x="2.5" y="4" width="19" height="16" rx="4"/><path d="M10 8.7v6.6l5.2-3.3z"/>',
    "sort": '<path d="M8 4H3m10 5H3m11 5H3m17-9v14m-3.5-3.5L20 19l3-3.5"/>',
    "right": '<path d="m9 5 7 7-7 7"/>',
    "down": '<path d="m5 9 7 7 7-7"/>',
    "arrow": '<path d="M4 12h15m-6-6 6 6-6 6"/>',
    "go": '<path d="M8 5h11v11M5 19 19 5"/>',
    "close": '<path d="M5 5l14 14M19 5 5 19"/>',
    "check": '<path d="m4 12 5 5L20 6"/>',
    "data": '<path d="M5 20v-7m7 7V4m7 16V9"/>',
    "filter": '<path d="M3 7h4m4 0h10M3 17h10m4 0h4"/><circle cx="9" cy="7" r="2.2"/><circle cx="15" cy="17" r="2.2"/>',
}


def glyph(name, color, size):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{color}" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">'
           + PATHS[name] + '</svg>')
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    return QIcon(pm)


def text_rendering():
    # 只设渲染策略，让控件继续从样式表获得字号和字重。
    f = QFont()
    f.setStyleStrategy(QFont.PreferAntialias)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def font(size, heavy=False, digits=False):
    f = text_rendering()
    f.setFamily("Segoe UI" if digits else "Microsoft YaHei UI")
    f.setPixelSize(size)
    f.setWeight(QFont.DemiBold if heavy else QFont.Normal)
    return f


def style(theme, scale=1):
    c = PALETTE[theme]
    css = """
    QWidget {font-size:14px; font-family:'Microsoft YaHei UI'; color:%(ink)s;}
    QWidget#Desk, QScrollArea#Body, QWidget#Page {background:%(bg)s;}
    QWidget#Rail {background:%(rail)s; border-right:1px solid %(border)s;}
    QWidget#Top {background:%(bg)s; border-bottom:1px solid %(border)s;}
    QWidget#Bottom {background:%(bg)s; border-top:1px solid %(border)s;}
    QWidget#Surface {background:%(surface)s; border:1px solid %(border)s; border-radius:14px;}
    QWidget#Line {background:%(border)s;}
    QLabel {background:transparent; border:0;}
    QLabel#Title {font-size:22px; font-weight:600;}
    QLabel#Heading {font-size:17px; font-weight:600;}
    QLabel#Name {font-size:14px; font-weight:600;}
    QLabel#Sub {font-size:14px; color:%(sub)s;}
    QLabel#Hint {font-size:13px; color:%(muted)s;}
    QLabel#Rank {font:600 16px 'Segoe UI'; color:%(accent)s;}
    QLabel#Number {font:600 15px 'Segoe UI';}
    QLabel#Big {font:600 22px 'Segoe UI';}
    QLabel#Good {font-size:13px; color:%(good)s;}
    QLabel#Warn {font-size:13px; color:%(alert)s;}
    QLabel#Tier {font-size:13px; color:%(platinum)s;}
    QLabel#Badge {font-size:13px; color:%(accent)s; background:%(soft)s; border-radius:6px; padding:3px 8px;}
    QPushButton#Key {font:600 13px 'Segoe UI'; color:%(accent)s; background:%(soft)s; border-radius:6px; padding:4px 9px; min-width:84px;}
    QPushButton#Key:hover,QPushButton#Key:focus {border-color:%(focus)s;}
    QPushButton#FilterBtn:checked {color:%(accent)s; background:%(soft)s; border-color:%(focus)s;}
    QLabel#Lead {font-size:14px; color:%(accent)s; font-weight:600;}
    QLabel#Advice {font-size:16px; font-weight:600;}
    QLabel#Victory {font-size:17px; color:%(good)s; font-weight:600;}
    QLabel#Defeat {font-size:17px; color:%(danger)s; font-weight:600;}
    QWidget#Priority {background:%(soft)s; border-radius:11px;}
    QLabel#Cap {font:600 15px 'Segoe UI'; background:%(key)s; border-radius:7px;}
    QLabel#FirstCap {font:600 15px 'Segoe UI'; color:%(accent)s; background:%(soft)s; border-radius:7px;}
    QLineEdit {background:%(surface)s; border:1px solid %(stroke)s; padding:6px 8px; border-radius:10px; selection-background-color:%(blue)s;selection-color:white;}
    QLineEdit:focus {border:2px solid %(focus)s; padding:5px 7px;}
    QListView {background:transparent; outline:0; padding:0px; border:none;}
    QPushButton {background:transparent; color:%(sub)s; border:1px solid transparent; border-radius:8px; font-size:13px; padding:6px 9px;}
    QPushButton#Link {color:%(accent)s; padding:4px 5px; font-size:14px;}
    QPushButton#Action {background:%(soft)s; color:%(accent)s; font-weight:600;}
    QPushButton#Plain {padding:4px 7px; font-size:13px;}
    QPushButton#FilterBtn {background:%(surface)s; border:1px solid %(stroke)s; padding:6px 9px;}
    QPushButton#FilterBtn:hover {background:%(hover)s; color:%(accent)s;}
    QPushButton#FilterBtn:focus {border-color:%(focus)s;}
    QPushButton#FilterBtn:disabled, QWidget#Filter QPushButton:disabled {background:%(key)s; color:%(muted)s; border-color:%(border)s;}
    QPushButton#Primary {background:%(blue)s; color:white; font-weight:600;}
    QPushButton:hover,QPushButton#Link:hover,QPushButton#Plain:hover,QPushButton#Action:hover {background:%(hover)s; color:%(accent)s;}
    QPushButton#Primary:hover {background:#1157bf;}
    QPushButton:pressed,QPushButton:checked {background:%(soft)s; color:%(accent)s;}
    QPushButton:disabled,QPushButton#Action:disabled,QPushButton#Primary:disabled {background:transparent; color:%(muted)s;}
    QPushButton:focus,QPushButton#Link:focus,QPushButton#Action:focus,QPushButton#Plain:focus {border-color:%(focus)s;}
    QPushButton#Primary:focus {border:2px solid white; padding:5px 8px;}
    QPushButton::menu-indicator {image:none;width:0px;}
    QTabBar {background:transparent; border:none; font-size:15px; font-weight:500;}
    QTabBar::tab {background:transparent; color:%(sub)s; margin-right:16px; padding:0 5px; height:57px; border-bottom:3px solid transparent;}
    QTabBar::tab:selected {color:%(accent)s; border-bottom:3px solid %(accent)s;}
    QTabBar::tab:hover {color:%(accent)s;}
    QTabBar::tab:focus {background:%(hover)s;}
    QTabBar::scroller {width:14px;}
    QScrollArea {border:none; background:transparent;}
    QScrollBar:vertical {width:7px; background:transparent; border:none; margin:4px 0;}
    QScrollBar::handle:vertical {background:%(stroke)s; border-radius:3px; min-height:32px;}
    QScrollBar::handle:vertical:hover {background:%(muted)s;}
    QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0px;}
    QMenu {background:%(surface)s; color:%(ink)s; padding:6px; border:1px solid %(border)s;}
    QMenu::item {padding:8px 24px; border-radius:6px; font-size:14px;}
    QMenu::item:selected {background:%(soft)s; color:%(accent)s;}
    QMenu::item:disabled {color:%(muted)s;}
    QMenu::separator {background:%(border)s; height:1px; margin:4px;}
    QToolTip {background:%(surface)s; color:%(ink)s; padding:5px; border:1px solid %(stroke)s;}
    """ % c
    return re.sub(r"(\d+)px", lambda m: f"{round(int(m[1])*scale)}px", css)


def image_tile(p, pm, rect, radius, color, letter="", contain=False):
    r = QRectF(rect)
    mask = QPainterPath()
    mask.addRoundedRect(r, radius, radius)
    p.save()
    p.setClipPath(mask)
    p.fillRect(r, QColor(color))
    if pm and not pm.isNull():
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if contain:
            i = r.width()*.06
            r.adjust(i, i, -i, -i)
        p.drawPixmap(r, pm, QRectF(pm.rect()))
    elif letter:
        p.setPen(QColor("#b8cbe8"))
        p.setFont(font(round(r.height()*.42), True))
        p.drawText(r, Qt.AlignCenter, letter[0])
    p.restore()


class Search(QLineEdit):
    def __init__(self, hint):
        super().__init__()
        self.setClearButtonEnabled(True)
        self.setMaxLength(80)
        self.setPlaceholderText(hint)
        self.setAccessibleName(hint)
        self.symbol = self.addAction(QIcon(), QLineEdit.LeadingPosition)
        self.symbol.setEnabled(False)

    def apply(self, panel):
        self.setFixedHeight(panel.px(37))
        self.symbol.setIcon(glyph("search", panel.colors["muted"], panel.px(17)))
        pal = self.palette()
        pal.setColor(QPalette.PlaceholderText, QColor(panel.colors["muted"]))
        self.setPalette(pal)


class HeroModel(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == Qt.UserRole:
            return row
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole):
            return f'{row["name"]}  胜率 {percent(row["win"])}  {row["mark"]}'
        if role == Qt.ToolTipRole:
            return (f'{row.get("title","")}  {row["name"]}   {row.get("slug","")}\n'
                    f'近玩 {row["played"]} 局    熟练度 {row["points"]:,}')

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class HeroDelegate(QStyledItemDelegate):
    def __init__(self, panel, parent):
        super().__init__(parent)
        self.desk = panel

    def sizeHint(self, option, index):
        return QSize(0, self.desk.px(62))

    def paint(self, p, option, index):
        d, row, r = self.desk, index.data(Qt.UserRole), option.rect
        c, px = d.colors, d.px
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        chosen = d.current_id() == row["id"]
        focus = bool(option.state & QStyle.State_HasFocus)
        if chosen or focus or option.state & QStyle.State_MouseOver:
            p.setPen(QPen(QColor(c["focus"]),px(1)) if focus else Qt.NoPen)
            p.setBrush(QColor(c["soft" if chosen else "hover"]))
            p.drawRoundedRect(r.adjusted(px(1),px(2),-px(1),-px(2)),px(10),px(10))
        def draw(x, y, w, h, txt, col="ink", size=13, heavy=False, align=Qt.AlignLeft, number=False):
            p.setFont(font(px(size), heavy, number))
            p.setPen(QColor(c[col]))
            p.drawText(QRect(r.x()+x,r.y()+px(y),w,px(h)),align|Qt.AlignVCenter,
                       p.fontMetrics().elidedText(str(txt),Qt.ElideRight,w))
        draw(px(3), 0, px(29), 62, index.row()+1, "accent" if chosen else "muted", 13, False, Qt.AlignCenter, True)
        image_tile(p,d.art.hero(row),QRect(r.x()+px(36),r.y()+px(12),px(38),px(38)),px(10),"#27364c",row["name"])
        x = px(85)
        available = r.width()-x-px(68)
        draw(x,5,available,26,row["name"], "accent" if chosen else "ink",15,True)
        desc = row["mark"] or " · ".join(row.get("roles",[])) or row.get("title","")
        if row["current"]:
            desc = "本局英雄" if d.app.state.get("live") else "当前英雄"
        elif d.sort_key == "mastery":
            desc = f'熟练度 {row["points"]:,}' if row["points"] else "暂无熟练度"
        draw(x,31,available,24,desc,"accent" if chosen else "muted",13)
        metric = percent(row["win"])
        if d.sort_key=="opgg":
            rank = row.get("records",{}).get("opgg",{}).get("rank")
            metric = f"#{rank}" if rank else "—"
        draw(r.width()-px(70),0,px(57),62,metric,"accent" if chosen else "sub",14,True,Qt.AlignRight,True)
        p.restore()


class Roster(QListView):
    def __init__(self, desk):
        super().__init__()
        self.setAccessibleName("英雄列表，回车查看出装与技能")
        self.setModel(HeroModel(self))
        self.setItemDelegate(HeroDelegate(desk, self))
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.desk = desk
        self.clicked.connect(lambda i:desk.browse(i.data(Qt.UserRole)["id"]))

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and self.currentIndex().isValid():
            self.desk.select(self.currentIndex().data(Qt.UserRole)["id"])
        else:
            super().keyPressEvent(e)


class HeroCover(QWidget):
    """保留右侧原画焦点，左侧文字始终落在深色遮罩上。"""
    def __init__(self, desk, hero):
        super().__init__()
        self.desk, self.hero = desk, hero
        self.setFixedHeight(desk.px(168))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        rec = hero.get("records",{})
        self.stats = [("英雄胜率", percent(hero["win"])),
                      ("选取率", percent(rec.get("aramkit",{}).get("pick"))),
                      ("OP.GG 排名", "#"+str(rec["opgg"]["rank"]) if rec.get("opgg",{}).get("rank") else "—")]
        self.setAccessibleName(hero["name"]+"  "+hero.get("title","")+"  "+"  ".join(k+v for k,v in self.stats))
        self.setToolTip("胜率取同版本各站中位数，选取率来自 ARAMKit，排名来自 OP.GG。")
        desk.art.splash(hero)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        p.save()
        p.scale(self.desk.scale,self.desk.scale)
        w,h = self.width()/self.desk.scale, self.height()/self.desk.scale
        r = QRectF(0,0,w,h)
        clip = QPainterPath()
        clip.addRoundedRect(r,16,16)
        p.setClipPath(clip)
        p.fillRect(r,QColor("#192940"))
        art = self.desk.art.splash(self.hero)
        if art and not art.isNull():
            # 窗口拉宽时控制裁切幅度，不将人物拉伸。
            width = min(w, h*4.05)
            height = width*art.height()/art.width()
            focus = {141:.47,157:.32,11:.37,22:.31,901:.42}.get(self.hero["id"],.38)
            top = min(0,max(h-height,h*.46-height*focus))
            p.drawPixmap(QRectF(w-width,top,width,height),art,QRectF(art.rect()))
        else:
            image_tile(p, self.desk.art.hero(self.hero), QRectF(w-159,24,120,120),22,
                       "#283f61",self.hero["name"])
        shade = QLinearGradient(max(0,w-h*4.05),0,w,0)
        for t,color in [(0,"#192940"),(.16,"#f0192940"),(.38,"#d016253d"),(.60,"#28132237"),(.85,"#00132237")]:
            shade.setColorAt(t,QColor(color))
        p.fillRect(r,shade)
        p.restore()
        # 背景按比例缩放，文字按屏幕实际像素排版，避免小字号落在半像素上。
        px = self.desk.px
        def line(x,y,w,h,text,size,bold=False,color="#ffffff",num=False):
            p.setFont(font(px(size),bold,num))
            p.setPen(QColor(color))
            p.drawText(QRect(px(x),px(y),px(w),px(h)),Qt.AlignLeft|Qt.AlignVCenter,text)
        label = self.hero["name"]
        line(25,16,400,46,label,29,True)
        shift = p.fontMetrics().horizontalAdvance(label)/self.desk.scale+38
        line(shift,24,240,37,self.hero.get("title",""),15,False,"#e1e9f6")
        roles = "   /   ".join(self.hero.get("roles",[]))
        info = self.desk.personal(self.hero["id"])
        line(26,60,500,26,"    ·    ".join(filter(None,(roles,info))),14,False,"#e1ebfa")
        for i,(name,value) in enumerate(self.stats):
            x = 25+i*114
            if i:
                p.fillRect(QRect(px(x-19),px(103),px(1),px(42)),QColor("#45ffffff"))
            line(x,96,100,32,value,23,True,num=True)
            line(x+1,130,105,23,name,13,False,"#e0e7f4")
        p.end()
