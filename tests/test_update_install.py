"""安装交接回归。所有路径、进程和客户端状态都使用隔离数据。"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app_release import UpdateCancelled, UpdateError
import update_install as update


class GamePhaseTests(unittest.TestCase):
    def test_ui_blocks_queue_selection_and_live_game(self):
        app = SimpleNamespace(playing=False, monitor=SimpleNamespace(latest={}))
        for phase in ("Matchmaking", "ReadyCheck", "ChampSelect", "GameStart",
                      "InProgress", "WaitingForStats", "Reconnect", "unknown"):
            app.monitor.latest["phase"] = phase
            self.assertFalse(update.idle(app), phase)
        app.monitor.latest["phase"] = "Lobby"
        self.assertTrue(update.idle(app))
        app.playing = True
        self.assertFalse(update.idle(app))

    @patch("update_install.league._discover")
    @patch("update_install.psutil.process_iter")
    def test_real_process_and_fresh_lcu_read(self, processes, discover):
        processes.return_value = []
        self.assertTrue(update.safe_to_restart())
        processes.return_value = [SimpleNamespace(info={"name":"League of Legends.exe"})]
        self.assertFalse(update.safe_to_restart())
        discover.assert_not_called()
        processes.return_value = [SimpleNamespace(info={"name":"LeagueClientUX.exe"})]
        discover.return_value = None
        self.assertFalse(update.safe_to_restart())
        api = discover.return_value = Mock()
        for phase in ("ReadyCheck", None, "Lobby", "EndOfGame", "Offline", "None"):
            api.get.return_value = phase
            self.assertEqual(update.safe_to_restart(), phase in ("Lobby", "EndOfGame", "None"))
        self.assertEqual(api.close.call_count, 6)


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        installed = patch.object(update, "_installation", return_value=self.root)
        installed.start()
        self.addCleanup(installed.stop)
        self.helper = self.root / "_internal" / "HaidoUpdate.exe"
        self.helper.parent.mkdir()
        self.helper.write_bytes(b"test")
        self.work = self.root / (".haido-update-" + "c"*32)
        self.work.mkdir()
        (self.work / "owner").write_text(str(os.getpid()))
        self.package = update.Package(self.work/"Haido-Setup-1.1.0.exe","1.1.0","a"*64)
        self.cancel = Event()

    def process(self, *args, **kwargs):
        self.assertEqual(kwargs["cwd"], self.work)
        self.assertEqual(kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"], "1")
        self.assertEqual((self.work / self.helper.name).read_bytes(), self.helper.read_bytes())
        (self.work / "ready").touch()
        return Mock(poll=Mock(return_value=None))

    @patch("update_install.safe_to_restart", return_value=True)
    def test_no_swap_until_authorized_and_cleanup_only_after_ack(self, idle):
        with patch("update_install.subprocess.Popen", side_effect=self.process):
            ticket = update.prepare(self.package, self.cancel)
        self.assertEqual(idle.call_count, 2)
        self.assertFalse((self.work/"go").exists())
        ticket.authorize()
        self.assertTrue((self.work/"go").exists())
        (self.work/"previous").mkdir()
        update.cleanup()
        self.assertTrue((self.work/"previous").is_dir())
        self.assertFalse(update.started("../"+self.work.name))
        self.assertTrue(update.started(self.work.name))
        self.assertFalse(update.started(self.work.name))
        unrelated = self.root / (".haido-update-" + "f"*32)
        unrelated.mkdir()
        (unrelated/"complete").touch()
        (self.work/"complete").touch()
        update.cleanup()
        self.assertFalse(self.work.exists())
        self.assertTrue(unrelated.exists())

    @patch("update_install.safe_to_restart", side_effect=[True, False])
    def test_match_started_during_extraction(self, idle):
        with patch("update_install.subprocess.Popen", side_effect=self.process):
            with self.assertRaises(UpdateError):
                update.prepare(self.package, self.cancel)
        self.assertTrue((self.work/"cancel").exists())
        self.assertFalse((self.work/"go").exists())

    def test_failed_or_cancelled_helper_never_authorized(self):
        for code in (None, 2, 3):
            ticket = update.Ticket(self.work, Mock(poll=Mock(return_value=code)))
            if code is None:
                ticket.cancel()
            with self.assertRaises(UpdateError):
                ticket.authorize()
            self.assertFalse((self.work/"go").exists())

    def test_cancellation_before_staging(self):
        self.cancel.set()
        with patch("update_install.subprocess.Popen") as spawn:
            with self.assertRaises(UpdateCancelled):
                update.prepare(self.package, self.cancel)
            spawn.assert_not_called()

    def test_download_failure_removes_only_new_workspace(self):
        with patch("app_release.download_update", side_effect=UpdateError("校验失败")):
            with self.assertRaisesRegex(UpdateError, "校验失败"):
                update.download("1.1.0", lambda n: None, self.cancel)
        self.assertEqual(list(self.root.glob(".haido-update-*")), [self.work])
