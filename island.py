"""可穿透浮窗。Qt 使用物理像素坐标，按所在屏 DPI 单独缩放。"""
import ctypes as ct
from ctypes import wintypes as wt
from functools import lru_cache

import psutil
from gear_rules import short_name
from PyQt5.QtCore import Qt, QPoint, QRect, QRectF, QPointF, QTimer
from PyQt5.QtGui import (QColor, QPainter, QFont, QLinearGradient, QPainterPath,
                         QPen, QPixmap, QIcon, QFontMetrics, QCursor, QTextLayout, QTextOption)
from PyQt5.QtWidgets import QWidget, QApplication
from guide import percent
from brand_icon import icon

THEMES = {
    "dark": dict(surface="#151922", end="#10121a", rim="#394052", text="#f7f9ff", muted="#c0cadd",
                 accent="#78ceff", alt="#aea6ff", info="#263244", badge="#233749", ok="#51dfbc",
                 line="#2b303e", warn="#ffd18a", panel="#1d2230", button="#303747", select="#29415a"),
    "light": dict(surface="#ffffff", end="#f2f6ff", rim="#c8d4e5", text="#14213a", muted="#43546f",
                  accent="#0058c5", alt="#6148c4", info="#e8edf7", badge="#dcf0ff", ok="#007862",
                  line="#dce3f0", warn="#995203", panel="#ffffff", button="#e5ebf6", select="#d9ecff")
}
# 选人、对局和功能体验的浮窗共用深色配色，独立于桌面主题。
HUD = dict(base="#03131f",rim="#bc9e60",text="#fff5df",soft="#ded7c9",
           gold="#ffdb87",aqua="#91ebde",key="#d2081e29",shadow="#bd00060c",
           hover="#3a4e8089",line="#638c826e")
user = ct.windll.user32
user.GetForegroundWindow.restype = wt.HWND
user.GetWindowLongW.argtypes = [wt.HWND, ct.c_int]
user.SetWindowLongW.argtypes = [wt.HWND, ct.c_int, ct.c_long]


def _screen_for(frame, fallback=None):
    """跨屏或窗口中心落在屏幕间隙时，选取可见客户区最大的显示器。"""
    center = QApplication.screenAt(frame.center())
    if center and center.geometry().contains(frame):
        return center
    def area(screen):
        r = screen.geometry().intersected(frame)
        return r.width()*r.height() if not r.isEmpty() else 0
    screens = QApplication.screens()
    if fallback and fallback not in screens and QApplication.platformName()=="offscreen":
        screens.append(fallback)
    return max(screens, key=lambda s:(area(s),s==center), default=fallback)


def game_regions(frame, visible, dead, shop):
    """按游戏客户区计算原生 HUD 占位，再裁到当前屏幕。窗口偏移时保留原点。"""
    h, w = frame.height(), frame.width()
    left, top = frame.left(), frame.top()
    # 左上目标面板包括装备和两排状态图标。阵亡时面板右移，左侧多出回放。
    target_w = round(h * (.53 if dead else .32))
    target_h = round(h * .16)
    recap_w = round(h * .225) if dead else 0
    recap_h = round(h * .315) if dead else 0
    center = w // 2 - round(h * .105)
    controls = QRect(left + center, top, 2 * round(h * .105), round(h * .08))
    blocked = [QRect(left, top, target_w, target_h), controls]
    if dead:
        blocked.append(QRect(left, top, recap_w, recap_h))

    # 在目标栏下方保持左对齐。商店或回放打开时优先沿顶边，以免挡住物品栏。
    def region(x, y, right=w):
        if x >= right or y >= h:
            return QRect()
        return QRect(left+x, top+y, right-x, h-y).intersected(visible)

    below = region(recap_w, target_h)
    beside = region(target_w, 0, center)
    choices = [beside, below] if dead or shop else [below, beside]
    if dead:
        choices.append(region(0, recap_h))
    # 跨屏时可能只剩游戏右侧的一小块可见。
    choices.append(region(max(target_w, w-center), 0))
    return blocked, [area for area in choices if not area.isEmpty()]


def foreground_bounds(selecting=False):
    """自动提示只跟随前台选人客户端或对局窗口，切到桌面时直接隐藏。"""
    hwnd = user.GetForegroundWindow()
    if not hwnd or user.IsIconic(hwnd):
        return None
    pid = wt.DWORD()
    if not user.GetWindowThreadProcessId(hwnd, ct.byref(pid)) or not pid.value:
        return None
    try:
        name = psutil.Process(pid.value).name().lower()
    except (psutil.Error, OSError):
        return None
    if name != ("leagueclientux.exe" if selecting else "league of legends.exe"):
        return None
    rect, pt = wt.RECT(), wt.POINT()
    if (not user.GetClientRect(hwnd, ct.byref(rect)) or rect.right < 320 or rect.bottom < 180
            or not user.ClientToScreen(hwnd, ct.byref(pt)) or user.GetForegroundWindow()!=hwnd):
        return None
    frame = QRect(pt.x,pt.y,rect.right,rect.bottom)
    screen = _screen_for(frame)
    if not screen:
        return None
    visible = frame.intersected(screen.geometry())
    return frame if visible.width() >= 320 and visible.height() >= 180 else None


def game_screen():
    """在多屏上跟随实际客户端或对局窗口，优先已经启动的对局。"""
    found = []
    @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(hwnd, _):
        if not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
            return 1
        text = ct.create_unicode_buffer(200)
        user.GetWindowTextW(hwnd, text, 200)
        if "League of Legends" not in text.value and "英雄联盟" not in text.value:
            return 1
        pid = wt.DWORD()
        user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        try:
            app = psutil.Process(pid.value).name().lower()
        except psutil.Error:
            return 1
        if app not in ("leagueclientux.exe", "league of legends.exe"):
            return 1
        r = wt.RECT()
        user.GetWindowRect(hwnd, ct.byref(r))
        if r.right-r.left >= 320 and r.bottom-r.top >= 180:
            screen = _screen_for(QRect(r.left,r.top,r.right-r.left,r.bottom-r.top))
            if screen:
                found.append((app == "league of legends.exe", screen))
        return 1
    user.EnumWindows(visit, 0)
    return max(found, key=lambda x: x[0])[1] if found else None


@lru_cache(maxsize=96)
def face_pix(path):
    return QPixmap(str(path))


HUD_SIZE = 15


@lru_cache(maxsize=48)
def font(size, bold=False, number=False):
    f = QFont("Segoe UI" if number else "Microsoft YaHei UI")
    f.setPixelSize(size)
    f.setWeight(QFont.DemiBold if bold else QFont.Normal)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def _input_mode(widget, passthrough):
    hwnd = int(widget.winId())
    style = user.GetWindowLongW(hwnd, -20) | 0x08080000  # WS_EX_NOACTIVATE + WS_EX_LAYERED
    user.SetWindowLongW(hwnd, -20, style | 0x20 if passthrough else style & ~0x20)


class ConditionTip(QWidget):
    """独立的穿透层，不改变三张卡的位置，也不接管游戏的鼠标。"""
    def __init__(self, owner):
        super().__init__(owner, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput |
                         Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DontShowOnScreen, owner.testAttribute(Qt.WA_DontShowOnScreen))
        self.content = None

    def display(self, name, condition, anchor):
        owner = self.parentWidget()
        panel = owner.geometry()
        bounds, _, regions = owner._sizing or (owner.screen_obj.availableGeometry(), False, None)
        regions = regions or [bounds]
        key = (name, condition, anchor, panel, owner.factor, regions)
        if self.content == key and self.isVisible():
            return
        self.content = key
        self.title = name
        self.scale = owner.factor
        self.body = QTextLayout(condition, font(HUD_SIZE))
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.body.setTextOption(opt)
        width = max(148, QFontMetrics(font(HUD_SIZE, True)).horizontalAdvance(name),
                    min(268, QFontMetrics(font(HUD_SIZE)).horizontalAdvance(condition)+3))
        self.body.beginLayout()
        y = 31
        while True:
            line = self.body.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            line.setPosition(QPointF(12, y))
            y += max(22, line.height())
        self.body.endLayout()
        w, h = round((width+24)*self.scale), round((y+8)*self.scale)
        gap = max(2, round(6*self.scale))
        # 优先贴着浮窗，避开目标栏、死亡回放和指针。边缘或负坐标屏幕也在可见区内。
        positions = [(anchor.x()-w//2, panel.top()-gap-h),
                     (panel.right()+gap, anchor.y()-h//2),
                     (panel.left()-w-gap, anchor.y()-h//2),
                     (anchor.x()-w//2, panel.bottom()+gap)]
        options = []
        for x, y in positions:
            for area in regions:
                if w > area.width() or h > area.height():
                    continue
                rect = QRect(max(area.left(), min(x,area.right()+1-w)),
                             max(area.top(), min(y,area.bottom()+1-h)), w, h)
                if not rect.contains(anchor):
                    options.append(rect)
        if not options:
            self.hide()
            return
        rect = min(options, key=lambda r:(r.intersects(panel), (r.center()-anchor).manhattanLength()))
        self.setGeometry(rect)
        self.update()
        if not self.isVisible():
            self.show()
            _input_mode(self, True)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        p.scale(self.scale, self.scale)
        w, h = self.width()/self.scale, self.height()/self.scale
        p.setPen(QPen(QColor(HUD["rim"]), .8))
        p.setBrush(QColor(3, 19, 31, 247))
        p.drawRoundedRect(QRectF(.6,.6,w-1.2,h-1.2), 5, 5)
        p.setFont(font(HUD_SIZE, True))
        p.setPen(QColor(HUD["gold"]))
        p.drawText(QRectF(12,6,w-24,22), Qt.AlignVCenter | Qt.AlignLeft, self.title)
        p.setPen(QColor(HUD["text"]))
        self.body.draw(p, QPointF())
        p.end()


class Island(QWidget):
    def __init__(self, app):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool |
                        Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.app = app
        self.setWindowTitle("海斗助手 · 实时浮窗")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.factor = 1
        self.screen_obj = None
        self.locked = None
        self.start = None
        self.hover = ""
        self.links = []
        self.view = {}
        self.select_step = 34
        self._sizing = None
        self.condition_areas = []
        self.condition_tip = None
        # 穿透模式收不到 Qt 鼠标事件。只在含任务的三选一可见时检查光标位置。
        self.condition_timer = QTimer(self)
        self.condition_timer.setInterval(60)
        self.condition_timer.timeout.connect(self.check_condition)

    def check_condition(self):
        if not self.isVisible():
            return
        pos = self.mapFromGlobal(QCursor.pos())
        point = QPointF(pos.x()/self.factor, pos.y()/self.factor)
        if self.start is None:
            for area, name in self.condition_areas:
                if area.contains(point):
                    if not self.condition_tip:
                        self.condition_tip = ConditionTip(self)
                    center = (area.center()*self.factor).toPoint()
                    if not self.condition_tip.isVisible() or self.condition_tip.title != name:
                        self.update()
                    self.condition_tip.display(name, self.view["conditions"][name], self.mapToGlobal(center))
                    return
        if self.condition_tip and self.condition_tip.isVisible():
            self.condition_tip.hide()
            self.update()

    def sync_conditions(self):
        if self.isVisible() and self.view.get("prompt")=="augment" and self.view.get("conditions"):
            if not self.condition_timer.isActive():
                self.condition_timer.start()
        else:
            self.condition_timer.stop()
            if self.condition_tip:
                self.condition_tip.hide()

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_conditions()

    def hideEvent(self, event):
        self.condition_timer.stop()
        if self.condition_tip:
            self.condition_tip.hide()
        super().hideEvent(event)

    def lock(self, lock, force=False):
        if lock == self.locked and not force:
            return
        self.locked = lock
        _input_mode(self, lock)

    def locate(self, screen, reset=False):
        self.screen_obj = screen
        self._sizing = None
        self.fit()
        bounds = screen.availableGeometry()
        gap = round(16 * self.factor)
        pos = self.app.settings.get("position", {})
        x, y = (gap, gap)
        if not reset and pos.get("screen") == screen.name():
            x, y = pos.get("x", gap), pos.get("y", gap)
        self.move(bounds.x()+max(0, min(x, bounds.width()-self.width())),
                  bounds.y()+max(0, min(y, bounds.height()-self.height())))

    def fit(self):
        v=self.view
        kind=v.get("prompt")
        self.width_dp=282
        self.height_dp=42
        if v.get("note"):
            self.width_dp = 248
        elif kind=="level":
            self.width_dp = 254 if v.get("order", "").count("→") >= 3 else 224
            self.height_dp = 58
        elif kind=="select":
            self.width_dp=296
            self.select_step=34
            self.height_dp = 36+34*len(v["rows"])+(36 if v.get("summoners") else 0)
        elif kind=="stats":
            self.width_dp=312
            self.height_dp = 36+34*len(v["lines"])
        elif kind in ("shop","augment"):
            self.width_dp=296 if kind=="shop" and not v.get("crit") else 312
            # 长名称占两行。布局和绘制复用同一字号、行高和分行判断。
            self.row_heights = [self.row_height(kind, line) for line in v["lines"]]
            if v.get("variant_rows"):
                self.row_heights[v["variant_slot"]] = 56
            self.height_dp = 36+sum(self.row_heights)
            if v.get("component"):
                self.height_dp += 35
            if v.get("crit"):
                self.height_dp += 30
            if roll := v.get("reroll"):
                self.roll_rows = self._roll_rows(roll)
                self.height_dp += 30 + sum(23 * len(titles) for titles, _ in self.roll_rows)
            if v.get("quest_pending"):
                self.height_dp += 30
        elif kind in ("history","result"):
            self.height_dp = 36+30*len(v["lines"])+(24 if v.get("footer") else 0)
        if self.screen_obj:
            b,playing,regions = self._sizing or (self.screen_obj.availableGeometry(),False,None)
            self._resize_to(b,playing,regions)
            self.move(max(b.left(),min(self.x(), b.right()-self.width()+1)),
                      max(b.top(),min(self.y(), b.bottom()-self.height()+1)))
        else:
            self.setFixedSize(self.width_dp,self.height_dp)
        self.update()

    def _preferred(self, area, playing):
        w,h=area.width(),area.height()
        dpi=self.screen_obj.logicalDotsPerInch()/96
        zoom=self.app.settings.get("zoom",100)/100
        # 对局与选人客户端的空间不同。低分屏优先保证约 13.5 像素的标准字。
        room=min(w/1280,h/1080) if playing else min(w/1200,h/720)
        base=min(dpi,max(.90,room))
        factor=max(.8,min(2.5,base*zoom))
        margin=max(1,min(round(14*factor),w//40,h//40))
        return factor,margin

    def _resize_to(self, area, playing=False, regions=None):
        """先保留可读字号与用户缩放，再按可见区域限制实际像素尺寸。"""
        w,h=area.width(),area.height()
        if w<=0 or h<=0:
            return 0
        self._sizing=(area,playing,regions)
        factor,margin=self._preferred(area,playing)
        inner_w=max(1,w-2*margin)
        inner_h=max(1,h-2*margin)
        factor=min(factor,inner_w/self.width_dp)
        kind=self.view.get("prompt")
        if kind=="select":
            spells=bool(self.view.get("summoners"))
            count=len(self.view["rows"])+int(spells)
            fixed=36+2*int(spells)
            self.select_step=max(25,min(34,int((inner_h/factor-fixed)/max(1,count))))
            self.height_dp=fixed+self.select_step*count
        if regions:
            # 先尝试原尺寸，所有安全位置都放不下时才按最大可用区域缩小。
            capacity=max(min((r.width()-2*margin)/self.width_dp,
                             (r.height()-2*margin)/self.height_dp) for r in regions)
            factor=min(factor,capacity)
        self.factor=max(.001,min(factor,inner_h/self.height_dp))
        size=max(1,round(self.width_dp*self.factor)),max(1,round(self.height_dp*self.factor))
        if size!=(self.width(),self.height()):
            self.setFixedSize(*size)
        return min(margin,round(14*self.factor))

    def shop_lines(self, description, limit=None):
        fm = QFontMetrics(font(HUD_SIZE, True))
        limit = limit or self.width_dp-79-47
        pieces = description.split(" → ")
        result = [pieces[0]]
        for piece in pieces[1:]:
            if fm.horizontalAdvance(result[-1]+" → "+piece)<=limit:
                result[-1] += " → "+piece
            else:
                result.append("→ "+piece)
        lines=[]
        for line in result:
            if fm.horizontalAdvance(line)>limit:
                line=line.removeprefix("→ ")
            while fm.horizontalAdvance(line)>limit:
                end=len(line)-1
                while end>1 and fm.horizontalAdvance(line[:end])>limit:
                    end-=1
                lines.append(line[:end])
                line=line[end:]
            lines.append(line)
        return lines

    def row_height(self, kind, line):
        fm = QFontMetrics(font(HUD_SIZE, True))
        if kind == "shop":
            count = len(self.shop_lines(line[1],self.width_dp-65 if line[0] in ("任务","理由") else None))
            return 34 if count==1 else 2+23*count
        else:
            wrapped = bool(line[1]) and fm.horizontalAdvance(line[0]) > self.reason_x(line[1])-21
        return 48 if wrapped else 34

    def reason_x(self, text):
        width = QFontMetrics(font(HUD_SIZE)).horizontalAdvance(text)+1
        return self.width_dp-136-width

    def _roll_rows(self, roll):
        fm = QFontMetrics(font(HUD_SIZE, True))
        rows = []
        for target in roll.get("targets") or [roll]:
            tag = "样本少" if target.get("n",1000)<1000 else "留意"
            title = tag + "  " + target["name"]
            if fm.horizontalAdvance(title) <= self.width_dp-149:
                titles = [title]
            elif tag == "样本少":
                titles = [target["name"],tag]
            else:
                titles = [target["name"]]
            rows.append((titles,target))
        return rows

    def render_view(self, v):
        self.condition_areas.clear()
        if self.condition_tip and self.view.get("conditions") != v.get("conditions"):
            self.condition_tip.hide()
        self.view = v
        self.fit()
        self.sync_conditions()

    def follow(self, frame):
        """选人优先靠客户端左侧；对局只在实际渲染区域内显示。"""
        if self.start is not None:
            return True
        screen = _screen_for(frame,self.screen_obj)
        if not screen:
            return False
        desk = screen.geometry()
        visible = frame.intersected(desk)
        if visible.isEmpty():
            return False
        selecting = self.view.get("prompt")=="select"
        self.screen_obj=screen
        available=screen.availableGeometry()
        area=available if selecting else visible
        pos = self.app.settings.get("position",{})
        moved=pos.get("screen")==screen.name() and "x" in pos and "y" in pos
        # 先算外侧是否放得下，避免每次跟随窗口都在屏幕尺寸与客户区尺寸间反复缩放。
        if selecting and not moved:
            factor,gutter=self._preferred(available,False)
            side_room=max(visible.left()-area.left(),area.right()-visible.right())
            if side_room<round(self.width_dp*factor)+2*gutter:
                in_client=visible.intersected(available)
                if not in_client.isEmpty():
                    area=in_client
        regions = None
        if not selecting:
            blocked,regions = game_regions(frame,visible,self.view.get("dead"),
                                           self.view.get("prompt") in ("shop","stats") or self.view.get("four_cards"))
            if self.view.get("four_cards"):
                # 四列外侧卡片更靠近屏幕边缘。给标题、说明和刷新键留出完整的取样区。
                upper = QRect(frame.left(),frame.top(),frame.width(),round(frame.height()*.33))
                above = [r.intersected(upper) for r in regions if r.intersects(upper)]
                if above and max(r.height() for r in above) >= min(120, frame.height()*.2):
                    regions = above
                    blocked.append(QRect(frame.left(),upper.bottom()+1,frame.width(),round(frame.height()*.41)))
            if not regions:
                return False
        gap=self._resize_to(area,playing=not selecting,regions=regions)
        if not selecting and self.factor < .1:
            return False
        if moved:
            x,y = available.left()+pos["x"], available.top()+pos["y"]
        elif selecting and visible.left()-area.left() >= self.width()+2*gap:
            x,y = visible.left()-self.width()-gap, visible.top()
        elif selecting and area.right()-visible.right() >= self.width()+2*gap:
            x,y = visible.right()+gap, visible.top()
        else:
            x,y = visible.left()+gap,visible.top()+gap
        x=max(area.left(),min(x,area.right()+1-self.width()))
        y=max(area.top(),min(y,area.bottom()+1-self.height()))
        if not selecting:
            # 保存位置仅在本次发生遮挡时让位，不会改写用户拖动的位置。
            requested=QRect(QPoint(x,y),self.size())
            if not moved or any(requested.intersects(zone) for zone in blocked):
                slot=next((r for r in regions if r.width()>=self.width()+2*gap
                           and r.height()>=self.height()+2*gap),None)
                if slot is None:
                    return False
                x,y=slot.left()+gap,slot.top()+gap
        if self.pos()!=QPoint(x,y):
            self.move(x,y)
        return True

    def action(self, point):
        for rect, action in self.links:
            if rect.contains(QPointF(point.x()/self.factor, point.y()/self.factor)):
                return action
        return ""

    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self.app.menu.popup(e.globalPos())
        elif e.button() == Qt.LeftButton:
            self.start = e.globalPos()
            self.origin = self.pos()
            self.dragging = False

    def mouseMoveEvent(self, e):
        if self.start is not None:
            delta = e.globalPos() - self.start
            if delta.manhattanLength() > 5:
                self.dragging = True
            if self.dragging:
                self.move(self.origin + delta)
            return
        action = self.action(e.pos())
        if action != self.hover:
            self.hover = action
            self.setCursor(Qt.PointingHandCursor if action else Qt.SizeAllCursor)
            self.update()

    def leaveEvent(self, e):
        self.hover = ""
        self.update()

    def mouseReleaseEvent(self, e):
        if self.start is None or e.button() != Qt.LeftButton:
            return
        self.start = None
        if self.dragging:
            screen = QApplication.screenAt(self.frameGeometry().center()) or self.screen_obj
            bounds = screen.availableGeometry()
            self.app.setting("position", dict(screen=screen.name(), x=self.x()-bounds.x(), y=self.y()-bounds.y()))
            self.locate(screen)
            self.app.present()
            return
        action = self.action(e.pos())
        if action == "step":
            self.app.next_step()
        elif action:
            self.app.open_panel(action)

    def paintEvent(self, e):
        p = self.p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        p.scale(self.factor, self.factor)
        self.c = {k:QColor(v) for k,v in HUD.items()}
        self.links = []
        w, h = self.width_dp, self.height_dp
        # 仅底板和边线使用透明色。文字、头像和键位不跟着底板一起变淡。
        bg = QColor(self.c["base"])
        bg.setAlpha(round(2.55 * self.app.settings.get("opacity",65)))
        edge = QColor(self.c["rim"])
        edge.setAlpha(154)
        outline = QPainterPath()
        outline.moveTo(.6, .6)
        outline.lineTo(w-6,.6)
        outline.lineTo(w-.6,6)
        outline.lineTo(w-.6,h-.6)
        outline.lineTo(6,h-.6)
        outline.lineTo(.6,h-6)
        outline.closeSubpath()
        p.setBrush(bg)
        p.setPen(QPen(edge,1))
        p.drawPath(outline)
        # 只在顶边中部加一段暖色细线，保持背景的透明度。
        glint = QLinearGradient(1,0,w-1,0)
        for at,alpha in ((0,0),(.5,166),(1,0)):
            tone = QColor(self.c["gold"])
            tone.setAlpha(alpha)
            glint.setColorAt(at,tone)
        p.fillRect(QRectF(1,0,w-7,1.15),glint)
        kind = self.view.get("prompt")
        if self.view.get("note"):
            self.text(self.view["note"],12,0,w-24,h)
        elif kind=="level":
            self.level()
        elif kind:
            self.labels()
            if kind=="select":
                self.hero_list()
            elif kind=="shop":
                self.shop()
            elif kind=="augment":
                self.augments()
            elif kind=="stats":
                self.stats()
            else:
                self.summary()
        if pending := self.view.get("quest_pending"):
            short = short_name(pending)
            self.box(13,h-35,w-26,1,0,"line")
            key = self.view.get("quest_key")
            hint = f"{key} 确认" if key else "详情页标记已选"
            left = "若选"+short
            split = 13+QFontMetrics(font(HUD_SIZE,True)).horizontalAdvance(left)+6
            if key and QFontMetrics(font(HUD_SIZE)).horizontalAdvance(hint)>w-13-split:
                hint = key
            self.text(left,13,h-34,split-15,29,"aqua",True)
            self.text(hint,split,h-34,w-13-split,29,"text",right=True)
        p.end()

    def text(self, s, x, y, width, height, color="text", bold=False, right=False, num=False, center=False):
        p = self.p
        f = font(HUD_SIZE, bold, num)
        p.setFont(f)
        flags = (Qt.AlignHCenter if center else Qt.AlignRight if right else Qt.AlignLeft) | Qt.AlignVCenter
        fm=QFontMetrics(f)
        label = fm.elidedText(str(s), Qt.ElideRight, int(width))
        area = QRectF(x,y,width,height)
        p.setPen(self.c["shadow"])
        p.drawText(area.translated(0,1),flags,label)
        p.setPen(self.c[color])
        p.drawText(area,flags,label)

    def box(self, x, y, w, h, radius, color):
        self.p.setBrush(self.c[color])
        self.p.setPen(Qt.NoPen)
        self.p.drawRoundedRect(QRectF(x,y,w,h), radius,radius)

    def link(self, x,y,w,h,key):
        self.links.append((QRectF(x,y,w,h), key))
        if key == self.hover and not self.locked:
            self.box(x,y,w,h,2,"hover")

    def picture(self, path, x,y, size, round_face=False):
        pix = face_pix(path) if path else None
        if pix is None or pix.isNull():
            return False
        rect = QRectF(x, y, size, size)
        clip = QPainterPath()
        if round_face:
            clip.addEllipse(rect)
        else:
            clip.addRoundedRect(rect, 3, 3)
        p=self.p
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(rect, pix, QRectF(pix.rect()))
        p.restore()
        p.setPen(QPen(self.c["rim"],.8))
        p.setBrush(Qt.NoBrush)
        p.drawPath(clip)
        return True

    def labels(self):
        v, w = self.view,self.width_dp
        if v.get("demo"):
            self.link(6,3,w-12,24,"step")
        if v["prompt"]=="augment":
            self.text(v.get("label",""),13,3,w-146,24,"soft",True)
            self.text(v.get("metric","选取率"),w-128,3,54,24,"soft",right=True)
            self.text(v.get("win_metric","胜率"),w-67,3,54,24,"soft",right=True)
        else:
            self.text(v.get("label",""),13,3,w-106,24,"soft",True)
            self.text(v.get("metric",""),w-93,3,80,24,"soft",right=True)
        self.box(13,28,w-26,1,0,"line")

    def hero_list(self):
        v,w = self.view,self.width_dp
        step=self.select_step
        for i,row in enumerate(v["rows"]):
            y=29+i*step
            self.link(5,y,w-10,step,row["id"])
            loaded=self.picture(self.app.hub.portraits.get(row["id"]),13,y+(step-24)//2,24,True)
            x=46 if loaded else 13
            self.text(row["name"],x,y,139-x,step,"gold" if row["current"] else "text",True)
            self.text(row["tag"],142,y,77,step,"aqua" if row["familiar"] else "soft",right=True)
            rank = row["records"].get("opgg",{}).get("rank")
            val = f"#{rank}" if v["rank_only"] and rank else percent(row["win"])
            self.text(val,w-74,y,61,step,"gold",True,True,True)
        if pair := v.get("summoners"):
            y=29+step*len(v["rows"])
            self.box(13,y,w-26,1,0,"line")
            self.text("已带" if pair["equipped"] else "召唤师技能",13,y+2,78,step,"aqua",True)
            names=" + ".join("雪球" if k==32 else n for k,n in zip(pair["ids"],pair["names"]))
            start = 58 if pair["equipped"] else 96
            self.text(names,start,y+2,w-77-start,step,"text",True)
            self.text(percent(pair["win"]),w-74,y+2,61,step,"gold",True,True,True)

    def level(self):
        v,w = self.view,self.width_dp
        self.link(6,5,w-12,48,"step" if v.get("demo") else "build")
        key = v["skill"]
        self.p.setBrush(self.c["key"])
        self.p.setPen(QPen(self.c["rim"],1.1))
        self.p.drawRoundedRect(QRectF(11,11,36,36),4,4)
        self.text(key or "+",11,9,36,37,"gold",True,False,True,True)
        self.text("体验 · 加点" if v.get("demo") else v.get("style","技能加点"),58,6,82,20,"soft")
        self.text(v["order"],58,24,w-127,26,"text",True,num=True)
        self.text("主升胜率",w-83,6,70,20,"soft",right=True)
        self.text(v["lines"][0][2],w-82,24,69,26,"gold",True,True,True)

    def shop(self):
        v,w = self.view,self.width_dp
        top=29
        for i,(kind,description,value,action) in enumerate(v["lines"]):
            y, height = top, self.row_heights[i]
            top += height
            self.link(5,y,w-10,height,action)
            if kind in ("任务","理由"):
                self.text(kind,13,y,34,34,"aqua",True)
                for j,line in enumerate(self.shop_lines(description,w-65)):
                    self.text(line,53,y+(1+23*j if height>34 else 0),w-65,22 if height>34 else 34)
                continue
            path=self.app.hub.item_path(v["first_items"][i])
            x=47 if self.picture(path,13,y+(height-24)//2,24) else 13
            limit = w-79-x
            if height>34:
                for j,line in enumerate(self.shop_lines(description)):
                    self.text(line,x,y+1+23*j,limit,22,"text" if j==0 else "soft",True)
            else:
                self.text(description,x,y,limit,height,"text",True)
            self.text(value,w-74,y,61,height,"gold",True,True,True)
            if i == 0 and (part := v.get("component")):
                self.link(5,top,w-10,34,"build")
                self.text("先合" if part["reason"]=="合成已有散件" else "先买",13,top,36,34,"aqua",True)
                icon = self.app.hub.item_path(part["name"])
                x = 81 if self.picture(icon,52,top+5,24) else 54
                self.text(part["name"],x,top,w-96-x,34,"gold",True)
                self.text(f'{part["cost"]:,} 金',w-95,top,82,34,"gold",True,right=True)
                if len(v["lines"])>1:
                    self.box(13,top+34,w-26,1,0,"line")
                top += 35
        if budget := v.get("crit"):
            self.box(13,top,w-26,1,0,"line")
            current = budget["current"]
            label = f"暴击 {current:g}%"
            if budget["source"]=="items":
                self.text(budget["reason"],13,top+2,w-26,29,"soft")
            else:
                reason = budget["reason"]
                if budget.get("followup"):
                    reason = f'再补 {budget["followup"]} +{budget["remaining"]:g}%'
                elif budget["shard"]:
                    when = "成型后" if budget["remaining"] < budget["gap"] else ""
                    reason = f'{when}差{budget["remaining"]:g}% · 锻体可补'
                self.text(label,13,top+2,90,29,"aqua",True)
                self.text(reason,104,top+2,w-117,29,"text",right=True)

    def stats(self):
        v, w = self.view, self.width_dp
        for i, (name, why, amount, _) in enumerate(v["lines"]):
            y = 29 + i*34
            best = i == v["best"]
            if best:
                tone = QColor(self.c["gold"])
                tone.setAlpha(30)
                self.p.fillRect(QRectF(6,y+2,w-12,30),tone)
                self.box(6,y+7,2,20,1,"gold")
            self.text(name,13,y,114,34,"gold" if best else "text",True)
            self.text(why,129,y,65,34,"aqua" if best else "soft",right=True)
            self.text(amount,198,y,w-211,34,"gold" if best else "text",True,True,True)

    def augments(self):
        v,w = self.view,self.width_dp
        self.condition_areas.clear()
        top=29
        for i,(name,why,pick,action,win) in enumerate(v["lines"]):
            y, height = top, self.row_heights[i]
            top += height
            self.link(5,y,w-10,height,action)
            if i == v.get("variant_slot"):
                # 同一张牌的两种可能共用一条色带，不突出任一选项。
                self.box(6,y+4,2,height-8,1,"aqua")
                self.text(name,13,y,87,height,"text",True)
                for j,(_,tag,rate,_,victory) in enumerate(v["variant_rows"]):
                    line_y=y+2+j*26
                    self.text(tag,100,line_y,w-236,26,"aqua",right=True)
                    self.text(rate,w-128,line_y,54,26,"text",True,True,True)
                    self.text(victory,w-67,line_y,54,26,"gold",True,True,True)
                continue
            selected = i==v.get("best",0)
            if selected and len(v["lines"])>1:
                shade=QLinearGradient(6,y,w-8,y)
                for at,alpha in ((0,36),(1,0)):
                    c=QColor(self.c["gold"])
                    c.setAlpha(alpha)
                    shade.setColorAt(at,c)
                self.p.fillRect(QRectF(6,y+2,w-12,height-4),shade)
                self.box(6,y+7,2,height-14,1,"gold")
            title_color = "gold" if selected else "text"
            hovering = self.condition_tip and self.condition_tip.isVisible() and self.condition_tip.title==name
            reason_color = "aqua" if selected or hovering or why.startswith("高胜率") else "soft"
            reason_end = w-136
            if height>34:
                self.text(name,13,y+1,reason_end-13,22,title_color,True)
                self.text(why,13,y+24,reason_end-13,22,reason_color)
            else:
                x=self.reason_x(why)
                self.text(name,13,y,x-21,height,title_color,True)
                self.text(why,x,y,reason_end-x,height,reason_color,right=True)
            if name in v.get("conditions", {}):
                fm = QFontMetrics(font(HUD_SIZE))
                width = fm.horizontalAdvance("有前置条件")
                end = 13+fm.horizontalAdvance(why) if height>34 else reason_end
                mid = y+35 if height>34 else y+17
                self.condition_areas.append((QRectF(end-width-3,mid-12,width+6,24),name))
                self.p.setPen(QPen(self.c[reason_color], 1, Qt.SolidLine if hovering else Qt.DotLine))
                self.p.drawLine(end-width,mid+10,end,mid+10)
            self.text(pick,w-128,y,54,height,"text",True,True,True)
            self.text(win,w-67,y,54,height,"gold",True,True,True)
        if roll := v.get("reroll"):
            self.box(13,top+1,w-26,1,0,"line")
            # 与手上的三张牌共用选取率和胜率列，所有候选只占一行概率说明。
            top += 5
            for titles,target in self.roll_rows:
                self.text(percent(target["pick"]),w-128,top,54,23,"text",True,True,True)
                self.text(percent(target["win"]),w-67,top,54,23,"gold",True,True,True)
                for title in titles:
                    self.text(title,13,top,w-149,23,"aqua",True)
                    top += 23
            left = roll["remaining"]
            attempts = f'剩余 {left} 次全刷' if left>1 else '最后 1 次刷新'
            label = "刷到任一张约" if len(self.roll_rows)>1 else "刷到概率约"
            odds = f'{label} {percent(roll["chance"])}' if roll["chance"] is not None else "概率未知"
            self.text(attempts,13,top,112,23,"soft")
            self.text(odds,129,top,w-142,23,"text",right=True)

    def summary(self):
        v,w = self.view,self.width_dp
        for i,(label,content,amount,key) in enumerate(v["lines"]):
            y=29+i*30
            self.link(5,y,w-10,30,key)
            self.text(label,13,y,38,30,"soft")
            self.text(content,59,y,w-146,30,"text",True)
            self.text(amount,w-85,y,72,30,"gold",True,True)
        if v.get("footer"):
            self.text(v["footer"],13,self.height_dp-30,w-26,26,"soft")
