"""用临时注册表和模拟版本响应检查设置。真实启动项与用户偏好不参与。"""
import sys
import winreg
from pathlib import Path
from threading import Event, get_ident
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qa.desktop_review import Fixture, QApplication, QTest, Qt, settle
from qa.review_ui import button, check, OUT
from PyQt5.QtWidgets import QLabel, QMenu, QMessageBox, QPushButton
from PyQt5.QtGui import QCloseEvent
from desk_tools import Switch
from shortcut_editor import ShortcutEditor
from hotkey_config import DEFAULTS, TITLES
import open_startup
import app_release
import update_install


def updates(a):
    """只使用模拟下载和模拟安装器，不会关闭应用、访问发布页或读取客户端。"""
    p,qt = a.panel,a.qt
    pane = p.tools
    gui = get_ident()
    package = object()

    def wait_for(condition):
        for _ in range(200):
            QTest.qWait(10)
            if condition():
                return
        raise AssertionError((pane.update_result,pane.update_error))

    def status(wanted):
        wait_for(lambda:pane.update_result[0]==wanted)

    def has(text):
        return any(text in label.text() for label in pane.body.widget().findChildren(QLabel))

    def capture(name):
        settle(p)
        bar = pane.body.verticalScrollBar()
        bar.setValue(bar.maximum())
        check(p,f"update-{name}-{a.theme}-{round(p.width()/p.scale)}-150")

    def delayed_download(version,progress,cancel):
        assert get_ident()!=gui and version=="1.1.0"
        progress(39)
        if not cancel.wait(10):
            raise AssertionError("取消下载未生效")
        raise app_release.UpdateCancelled()

    def check_latest():
        button(p,"检查更新").click()
        status("new")

    def download():
        button(p,"下载更新").click()
        status("ready")

    def inspect_prompt(prompt):
        assert "保留现有设置" in prompt.text()
        assert prompt.button(QMessageBox.Yes).text()=="重启安装"
        assert prompt.defaultButton().text()=="稍后"
        return QMessageBox.No

    with patch.object(QMessageBox,"exec_",inspect_prompt):
        assert not pane.confirm_restart("1.1.0")

    with (patch("app_release.check_latest",return_value=("new","1.1.0")),
          patch.object(update_install,"download",return_value=package) as fetch,
          patch.object(update_install,"prepare") as prepare,
          patch.object(update_install,"idle",return_value=True) as idle,
          patch.object(QMessageBox,"exec_",return_value=QMessageBox.Yes) as confirm,
          patch.object(qt,"quit") as quit_app):
        check_latest()
        p.resize(p.px(360),p.px(744))
        settle(p)
        fetch.side_effect = delayed_download
        button(p,"下载更新").click()
        body = pane.body.widget()
        wait_for(lambda:has("39%"))
        assert body is pane.body.widget()
        capture("download")
        button(p,"取消下载").click()
        status("new")
        prepare.assert_not_called()
        fetch.side_effect = app_release.UpdateError("安装包校验失败，请重新下载")
        button(p,"下载更新").click()
        status("failed")
        assert has("安装包校验失败")
        fetch.side_effect = None
        check_latest()
        download()
        assert has("保留设置")
        capture("ready")
        idle.return_value = False
        a.toggle_theme()
        capture("busy")
        assert has("排队") and not next(b for b in pane.body.widget().findChildren(QPushButton)
                                          if b.text()=="重启安装").isEnabled()
        idle.return_value = True
        p.resize(p.px(1080),p.px(744))
        settle(p)
        confirm.return_value = QMessageBox.No
        button(p,"重启安装").click()
        prepare.assert_not_called()
        confirm.return_value = QMessageBox.Yes
        for action in ("cancel","busy","busy-then-idle","leave"):
            ticket = Mock()
            gate = Event()
            def delayed_prepare(value,cancel):
                assert get_ident()!=gui and value is package
                assert gate.wait(10)
                return ticket
            prepare.side_effect = delayed_prepare
            button(p,"重启安装").click()
            assert has("准备安装")
            if action=="cancel":
                button(p,"取消安装").click()
            elif action=="busy":
                idle.return_value = False
            elif action=="busy-then-idle":
                idle.return_value = False
                settle(p)
                idle.return_value = True
            else:
                pane.back.click()
            gate.set()
            status("new")
            ticket.cancel.assert_called_once()
            ticket.authorize.assert_not_called()
            quit_app.assert_not_called()
            idle.return_value = True
            if action=="leave":
                p.settings_btn.click()
                settle(p)
            download()
        prepare.side_effect = None
        ticket = prepare.return_value = Mock()
        ticket.authorize.side_effect = app_release.UpdateError("安装准备已失效，请重新检查")
        button(p,"重启安装").click()
        status("failed")
        assert has("安装准备已失效")
        ticket.cancel.assert_called_once()
        quit_app.assert_not_called()
        check_latest()
        download()
        ticket = prepare.return_value = Mock()
        calls = []
        ticket.authorize.side_effect = lambda:calls.append(("authorize",get_ident()))
        quit_app.side_effect = lambda:calls.append(("quit",get_ident()))
        button(p,"重启安装").click()
        wait_for(lambda:quit_app.called)
        assert calls==[("authorize",gui),("quit",gui)]
        ticket.cancel.assert_not_called()
        pane.back.click()
        p.hide()
        pane.show_release("updated",app_release.VERSION)
        p.open_tool("settings")
        p.resize(p.px(460),p.px(744))
        p.show()
        p.apply_theme()
        settle(p)
        assert has("已更新至 "+app_release.VERSION)
        bar = pane.body.verticalScrollBar()
        assert bar.value()==bar.maximum()>0,(bar.value(),bar.maximum())
        capture("updated")
        p.resize(p.px(1080),p.px(744))
        capture("updated")


def run():
    OUT.mkdir(exist_ok=True,parents=True)
    qt = QApplication(["settings-qa"])
    qt.setQuitOnLastWindowClosed(False)
    a = Fixture(qt)
    a.playing = a.live = False
    a.state = {"phase":"Lobby"}
    a.settings = {}
    a.setting = a.settings.__setitem__
    a.change_shortcuts = lambda config:a.setting("hotkeys",config)
    a.toggle_visible = lambda: setattr(a, "hidden", not a.hidden)
    a.toggle_ocr = lambda: setattr(a.monitor, "ocr_enabled", not a.monitor.ocr_enabled)
    a.reset_position = Mock()
    a.resize_island = lambda value:a.setting("zoom",value)
    a.set_opacity = lambda value:a.setting("opacity",value)
    p = a.panel
    p.resize(1080,744)
    p.show()
    settle(p)
    assert "补丁" in p.status.text() and a.patch in p.status.text()
    p.settings_btn.click()
    settle(p)

    def switch(title):
        return next(s for s in p.tools.body.widget().findChildren(Switch) if s.accessibleName()==title)

    def flip(title):
        old = switch(title).isChecked()
        QTest.keyClick(switch(title), Qt.Key_Space)
        settle(p)
        assert switch(title).isChecked()!=old,title

    tray = QMenu()
    open_startup.add_to_tray(tray)
    flip("开机自启")
    tray.aboutToShow.emit()
    assert open_startup.enabled() and tray.actions()[0].isChecked()
    tray.actions()[0].trigger()
    settle(p)
    assert not switch("开机自启").isChecked() and not open_startup.enabled()
    with patch("open_startup.set_enabled",side_effect=OSError),patch("open_startup.QMessageBox.warning") as warn:
        switch("开机自启").click()
        settle(p)
        warn.assert_called_once()
        assert not switch("开机自启").isChecked()
    flip("开机自启")
    for title in ("深色模式","自动提示","关闭时最小化到托盘"):
        flip(title)
        if title=="关闭时最小化到托盘":
            with patch.object(qt,"quit") as quit_app:
                p.closeEvent(QCloseEvent())
                quit_app.assert_called_once()
        flip(title)
    with patch.object(qt,"quit") as quit_app:
        p.closeEvent(QCloseEvent())
        quit_app.assert_not_called()
    flip("本机文字识别")
    assert a.monitor.ocr_enabled
    button(p,"恢复左上角").click()
    a.reset_position.assert_called_once()
    with patch.object(p,"menu",side_effect=lambda b,rows,v,cb:cb(*rows[-1])):
        button(p,"100%").click()
        settle(p)
        button(p,"65%").click()
        settle(p)
    assert a.settings["zoom"]==130 and a.settings["opacity"]==95
    a.settings.clear()
    for z in (100,125,150):
        a.island.screen_obj.logicalDotsPerInch = lambda:96*z/100
        for theme in ("dark","light"):
            a.theme = theme
            p.apply_theme()
            for w in (360,460,680,850,1080):
                p.resize(p.px(w),p.px(744))
                p.tools.body.verticalScrollBar().setValue(0)
                check(p,f"settings-{theme}-{w}-{z}")
                assert len(p.tools.body.widget().findChildren(Switch))==11
                if w in (360,1080):
                    editor = ShortcutEditor(p.tools,"panel",p.tools.hotkeys["panel"])
                    editor.setAttribute(Qt.WA_DontShowOnScreen)
                    editor.show()
                    QTest.qWait(40)
                    QTest.keyClick(editor.base,Qt.Key_H,Qt.ControlModifier|Qt.AltModifier)
                    assert not editor.save.isEnabled() and "暂停" in editor.info.text()
                    QTest.keyClick(editor.base,Qt.Key_F11,Qt.ControlModifier|Qt.AltModifier|Qt.ShiftModifier)
                    assert editor.combo=="Ctrl+Alt+Shift+F11" and editor.save.isEnabled()
                    assert editor.grab().save(str(OUT/f"editor-{theme}-{w}-{z}.png"))
                    QTest.keyClick(editor.base,Qt.Key_Escape)
                    assert not editor.isVisible() and "hotkeys" not in a.settings
                    editor.deleteLater()
    editor = ShortcutEditor(p.tools,"panel",p.tools.hotkeys["panel"])
    editor.capture("Ctrl+Shift+F8")
    editor.save.click()
    settle(p)
    assert button(p,"Ctrl+Shift+F8").isVisible()
    flip(TITLES["panel"])
    button(p,"还原键位").click()
    settle(p)
    assert p.tools.hotkeys["panel"]=={"enabled":False,"key":DEFAULTS["panel"]}
    button(p,"全部关闭").click()
    settle(p)
    assert not any(item["enabled"] for item in p.tools.hotkeys.values())
    button(p,"全部开启").click()
    settle(p)
    assert all(item["enabled"] for item in p.tools.hotkeys.values())
    for status,version in (("error",""),("current","1.0.0")):
        with patch("app_release.check_latest",return_value=(status,version)):
            button(p,"检查更新").click()
            settle(p)
            assert p.tools.update_result==(status,version)
    with patch("desk_tools.QDesktopServices.openUrl") as visit:
        updates(a)
        visit.assert_not_called()
        for title in ("使用指南","反馈问题","项目主页"):
            button(p,title).click()
        assert visit.call_count==3
        assert all(item.args[0].host()=="github.com" for item in visit.call_args_list)
    p.close()
    print("设置页 30 组布局、自启同步、关闭行为、模拟下载与取消、对局拦截、重启交接和链接均通过")


if __name__=="__main__":
    key = "Software\\HaidoSettingsQA-"+uuid4().hex
    with patch.object(open_startup,"RUN",key):
        try:
            run()
        finally:
            try:
                winreg.DeleteKeyEx(winreg.HKEY_CURRENT_USER,key,winreg.KEY_WOW64_64KEY)
            except FileNotFoundError:
                pass
