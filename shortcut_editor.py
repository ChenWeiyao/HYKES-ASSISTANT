"""单项快捷键录入。仅在编辑对话框接收键盘事件，不安装系统键盘钩子。"""
from PyQt5.QtCore import Qt, QEvent
from PyQt5.QtWidgets import QDialog, QLabel, QPushButton, QMenu

from desk_frame import apply_titlebar
from hotkey_config import DEFAULTS, TITLES, canonical


class ShortcutEditor(QDialog):
    def __init__(self, pane, action, item):
        super().__init__(pane.panel,Qt.Dialog|Qt.WindowTitleHint|Qt.WindowCloseButtonHint)
        self.pane, self.action = pane, action
        self.enabled = item["enabled"]
        self.setWindowTitle("修改快捷键")
        self.setObjectName("Desk")
        self.setStyleSheet(pane.panel.styleSheet())
        self.setFixedWidth(min(pane.px(410),pane.panel.width()))
        col = pane.panel.box(self,True)
        pane.panel.margins(col,18,16,18,15)
        col.setSpacing(pane.px(12))
        heading = QLabel(TITLES[action])
        heading.setObjectName("Heading")
        col.addWidget(heading)
        note = QLabel("按下新组合键，或点选下方按键。Esc 取消。")
        note.setObjectName("Sub")
        note.setWordWrap(True)
        col.addWidget(note)
        row = pane.panel.box(col)
        row.setSpacing(pane.px(6))
        self.mods = {}
        for name in ("Ctrl","Alt","Shift"):
            b = QPushButton(name)
            b.setObjectName("FilterBtn")
            b.setCheckable(True)
            b.clicked.connect(self.preview)
            row.addWidget(b,1)
            self.mods[name] = b
        self.base = pane.panel.btn("",self.pick_key,"FilterBtn","选择主键")
        row.addWidget(self.base,1)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(pane.px(42))
        col.addWidget(self.info)
        footer = pane.panel.box(col)
        footer.setSpacing(pane.px(6))
        self.save = pane.panel.btn("保存",self.submit,"Primary")
        footer.addWidget(pane.panel.btn("用默认键",lambda:self.capture(DEFAULTS[action]),"Plain"))
        footer.addStretch()
        footer.addWidget(pane.panel.btn("取消",self.reject,"Plain"))
        footer.addWidget(self.save)
        for b in self.findChildren(QPushButton):
            b.setCursor(Qt.PointingHandCursor)
            b.setAutoDefault(False)
            b.installEventFilter(self)
        self.save.setDefault(True)
        self.installEventFilter(self)
        self.capture(item["key"])

    def showEvent(self, event):
        super().showEvent(event)
        apply_titlebar(self,self.pane.app.theme,self.pane.colors)

    def pick_key(self):
        m = QMenu(self)
        for group in ("ABCDEFGHI","JKLMNOPQR","STUVWXYZ","0123456789",
                      [f"F{i}" for i in range(1,12)]):
            sub = m.addMenu(f"{group[0]} – {group[-1]}")
            for key in group:
                sub.addAction(key).setData(key)
        choice = m.exec_(self.base.mapToGlobal(self.base.rect().bottomLeft()))
        if choice and choice.data():
            self.base.setText(choice.data())
            self.preview()
        m.deleteLater()

    def eventFilter(self, obj, event):
        if event.type() not in (QEvent.ShortcutOverride,QEvent.KeyPress):
            return False
        k = event.key()
        if k in (Qt.Key_Control,Qt.Key_Alt,Qt.Key_Shift,Qt.Key_Meta,Qt.Key_Escape,
                 Qt.Key_Tab,Qt.Key_Backtab,Qt.Key_Return,Qt.Key_Enter,Qt.Key_Space):
            return False
        event.accept()
        if event.type()==QEvent.ShortcutOverride or event.isAutoRepeat():
            return True
        flags = event.modifiers()
        if Qt.Key_A<=k<=Qt.Key_Z or Qt.Key_0<=k<=Qt.Key_9:
            base = chr(k)
        elif Qt.Key_F1<=k<=Qt.Key_F12:
            base = f"F{k-Qt.Key_F1+1}"
        else:
            self.error("主键请使用字母、数字或 F1 至 F11")
            return True
        mods = [name for name,flag in (("Ctrl",Qt.ControlModifier),("Alt",Qt.AltModifier),
                ("Shift",Qt.ShiftModifier),("Win",Qt.MetaModifier)) if flags & flag]
        self.capture("+".join(mods+[base]))
        return True

    def capture(self, text):
        if "Win" in text:
            self.error("请勿使用 Windows 键")
            return
        *mods,key = text.split("+")
        for name,button in self.mods.items():
            button.setChecked(name in mods)
        self.base.setText(key)
        self.preview()

    def preview(self):
        mods = [name for name,b in self.mods.items() if b.isChecked()]
        try:
            self.combo = canonical("+".join(mods+[self.base.text()]))
            self.pane.candidate_for(self.action,key=self.combo)
        except ValueError as exc:
            self.error(str(exc))
            return
        self.save.setEnabled(True)
        self.info.setStyleSheet("")
        self.info.setText(self.combo.replace("+"," + ")+("" if self.enabled else "   ·   当前已关闭"))

    def error(self, message):
        self.info.setStyleSheet(f"color:{self.pane.colors['alert']}")
        self.info.setText(message)
        self.save.setEnabled(False)

    def submit(self):
        if not self.save.isEnabled():
            return
        try:
            self.pane.app.change_shortcuts(self.pane.candidate_for(self.action,key=self.combo))
        except (ValueError,OSError) as exc:
            self.error(str(exc) if isinstance(exc,ValueError) else "未能保存设置，请检查用户目录权限")
            self.save.setEnabled(True)
            return
        self.accept()
