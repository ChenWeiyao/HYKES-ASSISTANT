"""模拟 Win32 注册和消息队列，不触碰机器的热键。"""
import unittest
from unittest.mock import Mock

from hotkey_config import DEFAULTS, candidate, normalize, parse
from hotkey_runtime import Hotkeys


class Registry:
    def __init__(self):
        self.held = {}
        self.external = set()

    def RegisterHotKey(self, window, code, mods, key):
        combo = (mods & 15,key)
        if combo in self.external or combo in self.held.values():
            return False
        self.held[code] = combo
        return True

    def UnregisterHotKey(self, window, code):
        del self.held[code]
        return True


class Shortcuts(unittest.TestCase):
    def setUp(self):
        self.registry = Registry()
        self.calls = []
        self.manager = Hotkeys(self.registry,None,self.calls.append)
        self.addCleanup(self.manager.close)

    def message(self, key):
        combo = parse(key)
        token = next(k for k,v in self.registry.held.items() if v==combo)
        return token, (combo[1]<<16)|combo[0]

    def test_dispatch_and_ignore_stale_message(self):
        h = self.manager
        self.assertEqual(len(self.registry.held),5)
        msg = self.message(DEFAULTS["panel"])
        h.deliver(*msg)
        h.apply(candidate(h.config,"panel",key="Ctrl+Shift+F8"))
        h.deliver(*msg)
        new = self.message("Ctrl+Shift+F8")
        h.deliver(*new)
        h.apply(candidate(h.config,"panel",enabled=False))
        h.deliver(*new)
        self.assertEqual(self.calls,["panel","panel"])
        self.assertNotIn(parse("Ctrl+Shift+F8"),self.registry.held.values())

    def test_conflict_or_failed_save_preserves_old_bindings(self):
        initial = self.registry.held.copy()
        h = self.manager
        self.registry.external.add(parse("Ctrl+Alt+P"))
        edit = candidate(h.config,"panel",key="Ctrl+Alt+O")
        edit = candidate(edit,"visible",key="Ctrl+Alt+P")
        persist = Mock()
        with self.assertRaises(ValueError):
            h.apply(edit,persist)
        persist.assert_not_called()
        self.registry.external.clear()
        with self.assertRaises(OSError):
            h.apply(edit,Mock(side_effect=OSError))
        self.assertEqual(h.config,normalize(None))
        self.assertEqual(self.registry.held,initial)

    def test_startup_conflict_does_not_block_other_settings(self):
        h = self.manager
        h.close()
        self.registry.external.add(parse(DEFAULTS["style"]))
        h = self.manager = Hotkeys(self.registry,None,self.calls.append)
        self.addCleanup(h.close)
        self.assertEqual(h.blocked,{"style"})
        h.apply(candidate(h.config,"lock",enabled=False))
        self.assertFalse(h.active("lock"))
        self.assertFalse(h.active("style"))
        h.apply(candidate(h.config,"style",key="Ctrl+Alt+F6"))
        self.assertFalse(h.blocked)

    def test_quest_rebind_and_disabled_key_reuse(self):
        h = self.manager
        saved = []
        h.apply(candidate(h.config,"quest",key="Ctrl+Shift+Y"),saved.append)
        self.assertNotIn(parse("Ctrl+Shift+Y"),self.registry.held.values())
        self.assertTrue(h.set_quest(True))
        msg = self.message("Ctrl+Shift+Y")
        h.apply(candidate(h.config,"quest",enabled=False))
        h.deliver(*msg)
        self.assertFalse(self.calls)
        h.apply(candidate(h.config,"panel",key="Ctrl+Shift+Y"))
        h.set_quest(False)
        self.assertEqual(h.active("panel"),"Ctrl+Shift+Y")
        h.close()
        restarted = Hotkeys(self.registry,saved[0],self.calls.append)
        self.addCleanup(restarted.close)
        self.assertTrue(restarted.set_quest(True))
        self.assertEqual(restarted.active("quest"),"Ctrl+Shift+Y")
