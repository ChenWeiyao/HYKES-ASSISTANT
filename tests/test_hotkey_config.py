import unittest
from copy import deepcopy

from hotkey_config import DEFAULTS, TITLES, candidate, canonical, normalize, parse


class HotkeyConfigTest(unittest.TestCase):
    def test_defaults_and_virtual_keys(self):
        self.assertEqual(list(DEFAULTS), ["panel","visible","lock","style","compare","quest"])
        self.assertEqual(list(DEFAULTS), list(TITLES))
        cfg = normalize(None)
        for action, letter in zip(DEFAULTS, "DHJBKY"):
            self.assertEqual(cfg[action], {"enabled":True,"key":"Ctrl+Alt+"+letter})
            self.assertEqual(parse(cfg[action]["key"]), (3, ord(letter)))

    def test_canonical_order_and_win32_codes(self):
        self.assertEqual(canonical(" shift + ALT+Ctrl + d "), "Ctrl+Alt+Shift+D")
        self.assertEqual(parse("shift+ctrl+alt+0"), (7, 0x30))
        self.assertEqual(parse("Alt+9"), (1, 0x39))
        self.assertEqual(parse("Ctrl+g"), (2, 0x47))
        self.assertEqual(parse("Shift+F11"), (4, 0x7A))
        for i in range(1,12):
            self.assertEqual(parse(f"f{i}"), (0, 0x6F+i))

    def test_invalid_or_reserved(self):
        for value in (None, 4, [], "", "Ctrl", "D", "4", "Shift+Q", "Shift+0", "F0", "F01",
                      "CTRL+F12", "F13", "Ctrl+F", "Alt+F4", "Win+D", "CTRL+Shift+Win+A",
                      "Ctrl+Ctrl+Q", "Ctrl++D", "Ctrl+;", "Alt+鼠标", "Alt+Tab", "Alt+ſ",
                      "Ctrl+Shift", "Ctrl+A+B", "Ctrl+Home", "Ctrl+Y", "Ctrl+V", "Ctrl+Z",
                      "Ctrl+C", "Ctrl+X", "Ctrl+A", "Ctrl+1", "Ctrl+2", "Ctrl+3", "Ctrl+4"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse(value)

    def test_bad_preferences_are_safe(self):
        raw = {"panel":{"key":"Alt+D"}, "visible":{"key":"alt+d"},
               "lock":{"key":[], "enabled":False}, "quest":{"enabled":"false"},
               "compare":14, "other":{}}
        config = normalize(raw)
        self.assertEqual(set(config), set(DEFAULTS))
        self.assertTrue(config["panel"]["enabled"])
        self.assertFalse(config["visible"]["enabled"])
        self.assertEqual(config["lock"], {"key":DEFAULTS["lock"],"enabled":False})
        self.assertFalse(config["quest"]["enabled"])
        self.assertEqual(config["compare"]["key"],DEFAULTS["compare"])
        self.assertEqual(normalize(config),config)

    def test_conflict_names_other_action_without_mutating_preferences(self):
        initial = normalize({})
        original = deepcopy(initial)
        with self.assertRaisesRegex(ValueError,TITLES["quest"]):
            candidate(initial,"panel",key="alt + ctrl + y")
        updated = candidate(initial,"quest",key="f2")
        updated["panel"]["enabled"] = False
        self.assertEqual(initial,original)
        self.assertEqual(updated["quest"],{"key":"F2","enabled":True})

    def test_disabled_combination_can_be_reused(self):
        cfg = candidate({},"panel",enabled=False)
        cfg = candidate(cfg,"lock",key="Ctrl+Alt+D")
        self.assertFalse(cfg["panel"]["enabled"])
        with self.assertRaisesRegex(ValueError,TITLES["lock"]):
            candidate(cfg,"panel",enabled=True)
        cfg = candidate(cfg,"panel",key="Alt+F3")
        self.assertFalse(cfg["panel"]["enabled"])
        self.assertTrue(candidate(cfg,"panel",enabled=True)["panel"]["enabled"])

    def test_bad_edit_is_rejected(self):
        for options in ({"action":"fake"}, {"action":"style","enabled":1},
                        {"action":"quest","key":"Alt+F4","enabled":False}):
            with self.subTest(options=options),self.assertRaises(ValueError):
                candidate({},**options)
