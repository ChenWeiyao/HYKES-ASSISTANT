"""Windows 登录启动选项，所有操作仅限当前用户。"""
import sys
import winreg
from pathlib import Path
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QApplication, QDialog, QLabel, QPushButton, QVBoxLayout,
                             QHBoxLayout, QMessageBox)
from stats import read,save,ROOT
from island import icon
from window_fit import fit_dialog, limits

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "HaidoAssistantOpen"
PREFS = ROOT/"preferences.json"


def command():
    exe=Path(sys.executable)
    if getattr(sys,"frozen",False):
        return f'"{exe}" --autostart'
    return f'"{exe.with_name("pythonw.exe")}" -X utf8 "{Path(__file__).with_name("main.py")}" --autostart'


def current():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN,0,winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as key:
            return winreg.QueryValueEx(key,VALUE)[0]
    except FileNotFoundError:
        return None


def enabled():
    try:
        return current()==command()
    except OSError:
        return False


def set_enabled(enable):
    existing=current()
    cmd=command()
    if not enable and existing is None:
        return
    if existing is not None and existing!=cmd:
        raise OSError("已存在其他路径的启动项")
    if enable and len(cmd)>260:
        raise OSError("启动路径过长")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,RUN,0,winreg.KEY_SET_VALUE|winreg.KEY_WOW64_64KEY) as key:
        if enable:
            winreg.SetValueEx(key,VALUE,0,winreg.REG_SZ,cmd)
        else:
            winreg.DeleteValue(key,VALUE)
    if enabled()!=enable:
        raise OSError("未能保存启动状态")


def request_change(checked):
    try:
        set_enabled(checked)
    except OSError:
        QMessageBox.warning(None,"海斗助手","无法更新开机启动项，请检查文件位置和当前用户的权限。")


class StartupDialog(QDialog):
    def __init__(self):
        super().__init__(None,Qt.Dialog|Qt.WindowTitleHint|Qt.WindowCloseButtonHint)
        self.setWindowTitle("海斗助手")
        self.setWindowIcon(icon())
        screen=QApplication.primaryScreen()
        width,height,dpi=limits(screen)
        k=max(.85,min(dpi,width/408,height/274))
        def px(n):
            return round(n*k)
        self.setFixedWidth(px(408))
        self.setStyleSheet(f"""
        QDialog {{background:#f6f8fc;}}
        QLabel {{font:{px(14)}px 'Microsoft YaHei UI';color:#47607a;}}
        QLabel#Heading {{font-size:{px(22)}px;font-weight:600;color:#172b43;}}
        QPushButton {{font:{px(14)}px 'Microsoft YaHei UI';font-weight:600;background:#e5ecf5;
                     color:#304760;border:{px(2)}px solid transparent;border-radius:{px(9)}px;}}
        QPushButton:hover {{background:#d9e5f2;}}
        QPushButton:focus {{border-color:#1962ca;}}
        QPushButton#Yes {{background:#145cc7;color:white;}}
        QPushButton#Yes:hover {{background:#0d4fab;}}
        QPushButton#Yes:focus {{border-color:white;}}
        """)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(px(28),px(28),px(28),px(26))
        layout.setSpacing(0)
        mark=QLabel()
        mark.setPixmap(self.windowIcon().pixmap(px(48),px(48)))
        layout.addWidget(mark)
        layout.addSpacing(px(18))
        title=QLabel("开机时自动启动海斗助手？")
        title.setObjectName("Heading")
        layout.addWidget(title)
        layout.addSpacing(px(10))
        hint=QLabel("登录 Windows 后，助手会在托盘中静默运行。你可以随时在托盘菜单里更改此设置。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addSpacing(px(26))
        actions=QHBoxLayout()
        actions.setSpacing(px(10))
        layout.addLayout(actions)
        self.no=QPushButton("暂不开启")
        self.yes=QPushButton("开启自启")
        self.yes.setObjectName("Yes")
        for btn in (self.no,self.yes):
            btn.setFixedHeight(px(42))
            btn.setCursor(Qt.PointingHandCursor)
            btn.setAutoDefault(False)
            actions.addWidget(btn)
        self.no.setFocus()
        self.no.clicked.connect(self.reject)
        self.yes.clicked.connect(self.accept)
        fit_dialog(self,screen)


def first_start():
    prefs=read(PREFS,{})
    if prefs.get("startup_asked") or enabled():
        return
    accepted=StartupDialog().exec_()==QDialog.Accepted
    if accepted:
        request_change(True)
    try:
        save(PREFS,dict(prefs,startup_asked=True))
    except OSError:
        QMessageBox.warning(None,"海斗助手","无法保存偏好，下次启动时可能会再次询问。")


def add_to_tray(menu):
    action=menu.addAction("开机自启")
    action.setCheckable(True)
    action.setChecked(enabled())
    action.triggered.connect(request_change)
    menu.aboutToShow.connect(lambda:action.setChecked(enabled()))
