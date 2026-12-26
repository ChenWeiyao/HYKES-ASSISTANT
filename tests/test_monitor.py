"""仅模拟时间与 OCR 返回值，不创建监控线程或访问客户端。"""
from queue import SimpleQueue
import unittest
from unittest.mock import Mock, call, patch

from monitor import Monitor, _probe_period, SHOP_PERIOD
from prompts import PromptGate


CARDS = ["杀戮时间到了", "缩小射线", "魔法飞弹"]


class TestMonitorTiming(unittest.TestCase):
    def test_buttons_must_match_same_fresh_cards_with_or_without_api_titles(self):
        m = self.m
        buttons = (False, True, False)
        m.found = (99.8, 14, CARDS, False, False, [], tuple(CARDS), None, buttons)
        with patch("monitor.time.monotonic", return_value=100):
            self.assertEqual(m.current()["reroll_slots"], buttons)
            m.latest["choices"] = CARDS
            self.assertEqual(m.current()["reroll_slots"], buttons)
            m.latest["choices"] = CARDS[::-1]
            self.assertNotIn("reroll_slots",m.current())
            m.latest["choices"] = CARDS
            m.shop_sample = (99.9,14,True,99.9)
            self.assertNotIn("reroll_slots",m.current())
            m.shop_sample = None
        with patch("monitor.time.monotonic", return_value=101):
            self.assertNotIn("reroll_slots",m.current())

    def setUp(self):
        m = self.m = Monitor.__new__(Monitor)
        m.pending = SimpleQueue()
        m.stop = Mock()
        m.names = CARDS
        m.latest = {"champion": 14, "live": True, "mayhem": True, "time": 10}
        m.ocr_enabled = True
        m.found = None
        m.shop_sample = None
        m.ocr_wake = Mock()
        m._wait_for_ocr = m.stop.wait
        m.check_cards_until = 0.0

    def test_short_windows_and_ordinary_play(self):
        for seconds, dead, expected in (
            (0, False, .32), (10, False, .32), (22, False, .70),
            (45, False, 1.70), (600, True, .70), (None, False, 1.70),
        ):
            state = {"time": seconds, "dead": dead}
            self.assertEqual(_probe_period(state, [], False, False), expected)
            self.assertEqual(_probe_period(state, CARDS, False, False), .28)
            self.assertEqual(_probe_period(state, [], True, False), .45)
            self.assertEqual(_probe_period(state, [], False, True), .45)

    def test_probe_duration_counts_toward_next_scan_and_freshness(self):
        for duration, wait, visible in ((.12, .16, True), (.31, .10, True), (.95, .10, False)):
            with self.subTest(duration=duration), patch("ocr.Scanner") as scanner, \
                    patch("monitor.time.monotonic", side_effect=[100, 100 + duration, 100 + duration]):
                scanner.return_value.probe.return_value = (CARDS, False)
                scanner.return_value.stat_cards = []
                scanner.return_value.blocked = False
                self.m.stop.wait.side_effect = [False, True]
                self.m._ocr()
                self.assertAlmostEqual(self.m.stop.wait.call_args.args[0], wait)
                self.assertEqual("choices" in self.m.current(), visible)
                scanner.return_value.close.assert_called_once()

    def test_close_or_loss_of_focus_replaces_previous_cards_immediately(self):
        for response in (([], False), ([], None)):
            with self.subTest(response=response), patch("ocr.Scanner") as scanner:
                scanner.return_value.probe.return_value = response
                scanner.return_value.stat_cards = []
                scanner.return_value.blocked = False
                self.m.found = (100, 14, CARDS, False, False)
                self.m.stop.wait.side_effect = [False, True]
                with patch("monitor.time.monotonic", return_value=100.3):
                    self.assertIn("choices", self.m.current())
                    self.m._ocr()
                    state = self.m.current()
                self.assertNotIn("choices", state)
                self.assertIs(state.get("shop_open"), response[1])

    def test_stuck_probe_does_not_preserve_previous_prompt(self):
        with patch("monitor.time.monotonic", return_value=100):
            for age, cards, shop in ((.81, CARDS, False), (1.11, [], True)):
                self.m.found = (100 - age, 14, cards, shop, False)
                self.assertEqual(self.m.current(), self.m.latest)

    def test_notify_changes_only_and_clear_on_focus_loss(self):
        observed = []
        self.m.on_detection = lambda: observed.append(self.m.found)
        frames = [
            (100, 14, CARDS, False, False),
            (101, 14, CARDS.copy(), False, False),
            (102, 14, CARDS[::-1], False, False),
            (103, 14, [], True, False),
            (104, 14, [], False, False),
            (105, 14, [], False, True),
            None, None,
        ]
        for frame in frames:
            self.m._set_detection(frame)
            self.assertEqual(self.m.found, frame)
        self.assertEqual(observed, [frames[0], *frames[2:-1]])
        self.m.on_detection = None
        self.m._set_detection(frames[0])
        self.assertEqual(self.m.found, frames[0])

    @patch("ocr.Scanner")
    def test_2999_interruption_drops_old_cards_without_restarting_scanner(self, scanner):
        m = self.m
        states = iter([m.latest, {"phase":"InProgress", "mayhem":True, "live":False},
                       m.latest, m.latest, None])
        def advance(delay):
            m.latest = next(states)
            return m.latest is None
        m.stop.wait.side_effect = advance
        m.on_detection = Mock()
        scanner.return_value.probe.side_effect = [(CARDS, False), (CARDS, False), ([], None)]
        scanner.return_value.stat_cards = []
        scanner.return_value.blocked = False
        self.m._ocr()
        scanner.assert_called_once()
        scanner.return_value.close.assert_called_once()
        self.assertEqual(scanner.return_value.probe.call_count, 3)
        self.assertEqual(m.stop.wait.call_args_list[2], call(.12))
        self.assertEqual(m.on_detection.call_args_list, [call()] * 4)
        self.assertIsNone(m.found)

    @patch("monitor.LeagueClient")
    def test_client_fast_retry_for_waiting_and_active_mayhem_only(self, client):
        m = self.m
        m.stop.is_set.side_effect = [False] * 6 + [True]
        m.on_detection = Mock()
        client.return_value.poll.side_effect = [
            {"phase":"GameStart", "mayhem":True, "live":False}, m.latest,
            dict(m.latest, time=12), dict(m.latest, time=13, level=4),
            dict(m.latest, level=4, mayhem=False),
            {"phase":"WaitingForStats", "mayhem":True, "live":False},
        ]
        m._client()
        self.assertEqual(m.stop.wait.call_args_list, [call(.35)]*4 + [call(1.15)]*2)
        self.assertEqual(m.on_detection.call_count, 3)

    @patch("ocr.Scanner")
    def test_shop_watch_sends_only_edges_and_accounts_for_scan_time(self, scanner):
        m = self.m
        changes = []
        m.on_detection = lambda: changes.append(m.shop_sample[2])
        m.stop.wait.side_effect = [False]*5 + [True]
        scanner.return_value.fast_shop.side_effect = [False, True, None, True, False]
        times = [t for i in range(5) for t in (i/10, i/10 + .01)]
        with patch("monitor.time.monotonic", side_effect=times):
            m._fast_shop()
        self.assertEqual(changes, [False, True, False])
        self.assertAlmostEqual(m.stop.wait.call_args.args[0], SHOP_PERIOD-.01)
        scanner.return_value.close.assert_called_once()

    @patch("ocr.Scanner")
    def test_shop_watch_does_not_sample_outside_game_or_when_off(self, scanner):
        for patch_state in (dict(mayhem=False), dict(live=False), dict(choices=CARDS), {}):
            self.m.latest = dict(champion=14, live=True, mayhem=True) | patch_state
            self.m.ocr_enabled = bool(patch_state)
            self.m.stop.wait.side_effect = [False, True]
            self.m._fast_shop()
        scanner.assert_not_called()

    def test_fast_shop_beats_late_ocr_and_delayed_inventory(self):
        m = self.m
        gate = PromptGate()
        guide = dict(augments=CARDS, paths=[{}])
        m.latest.update(phase="InProgress", level=5, items=[], gold=1300)
        def ui(now):
            with patch("monitor.time.monotonic", return_value=now):
                return gate.update(m.current(), guide, now)
        m.found = (99.8, 14, CARDS, False, False)
        m._set_shop(100, 14, True)
        self.assertEqual(ui(100.01), "shop")
        m._set_shop(100.1, 14, None)
        self.assertEqual(ui(100.11), "shop")
        m._set_shop(100.2, 14, False)
        m.found = (100.1, 14, [], True, False)
        self.assertEqual(ui(100.21), "")
        m.latest.update(items=[1036], gold=950)
        self.assertEqual(ui(100.44), "")
        self.assertEqual(ui(100.81), "")
        m.found = (100.9, 14, [], True, False)
        m._set_shop(100.95, 14, None)
        self.assertEqual(ui(101), "shop")

    def test_cards_dialog_timeout_and_session_checks_with_fast_shop(self):
        m = self.m
        m._set_shop(100, 14, True)
        with patch("monitor.time.monotonic", return_value=100.3):
            m.found = (100.1, 14, CARDS, False, False)
            self.assertEqual(m.current()["choices"], CARDS)
            m.found = (100.1, 14, [], False, True)
            self.assertTrue(m.current()["ocr_blocked"])
            self.assertNotIn("shop_open", m.current())
            m.found = None
            m.latest.update(champion=22)
            self.assertNotIn("shop_open", m.current())
            m.latest.update(champion=14)
            self.assertTrue(m.current()["shop_open"])
        with patch("monitor.time.monotonic", return_value=100.5):
            self.assertNotIn("shop_open", m.current())


if __name__ == "__main__":
    unittest.main()
