"""使用临时注册表子键和临时偏好文件，不更改真实的开机启动项。"""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

if os.name=="nt":
    import winreg
    import open_startup as startup
    from PyQt5.QtWidgets import QDialog


@unittest.skipUnless(os.name=="nt","Windows 当前用户注册表")
class StartupTest(unittest.TestCase):
    def setUp(self):
        self.test_path="Software\\HaidoStartupTest-"+uuid4().hex
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(self.remove_key)
        for attr,value in (("RUN",self.test_path),("PREFS",Path(folder.name)/"prefs.json")):
            ctx=patch.object(startup,attr,value)
            ctx.start()
            self.addCleanup(ctx.stop)

    def remove_key(self):
        try:
            winreg.DeleteKeyEx(winreg.HKEY_CURRENT_USER,self.test_path,winreg.KEY_WOW64_64KEY)
        except FileNotFoundError:
            pass

    def test_decline_never_enables_or_repeats(self):
        with patch.object(startup,"StartupDialog") as dialog:
            dialog.return_value.exec_.return_value=QDialog.Rejected
            startup.first_start()
            startup.first_start()
            dialog.assert_called_once()
        self.assertIsNone(startup.current())

    def test_opt_in_and_tray_opt_out(self):
        with patch.object(startup,"StartupDialog") as dialog:
            dialog.return_value.exec_.return_value=QDialog.Accepted
            startup.first_start()
            self.assertTrue(startup.enabled())
            self.assertEqual(startup.current(),startup.command())
            startup.request_change(False)
            self.assertIsNone(startup.current())
            startup.first_start()
            dialog.assert_called_once()

    def test_other_entry_is_preserved(self):
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,self.test_path,0,
                                winreg.KEY_SET_VALUE|winreg.KEY_WOW64_64KEY) as key:
            winreg.SetValueEx(key,startup.VALUE,0,winreg.REG_SZ,"different path")
        for value in (False,True):
            with self.assertRaises(OSError):
                startup.set_enabled(value)
            self.assertEqual(startup.current(),"different path")

    def test_quote_install_path(self):
        with patch.object(startup.sys,"frozen",True,create=True), \
                patch.object(startup.sys,"executable",r"F:\示例 目录\HaidoOpen.exe"):
            self.assertEqual(startup.command(),r'"F:\示例 目录\HaidoOpen.exe" --autostart')

    def test_source_startup_runs_main(self):
        with patch.object(startup.sys, "frozen", False, create=True):
            entry = Path(startup.__file__).with_name("main.py")
            self.assertTrue(entry.is_file())
            self.assertTrue(startup.command().endswith(f' -X utf8 "{entry}" --autostart'))


if __name__=="__main__":
    unittest.main()
