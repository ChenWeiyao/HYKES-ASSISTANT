"""No game or desktop access. Drive the recorder with synthetic snapshots."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from audit import Audit


PICK = dict(phase="ChampSelect", mayhem=True, queue=2400, champion=14, candidates=[14, 22])
PLAY = dict(phase="InProgress", mayhem=True, live=True, queue=2400, champion=14,
            time=0, level=3, items=[], skills={"Q": 1, "W": 1, "E": 1, "R": 0})
END = dict(phase="EndOfGame", queue=None, mayhem=None)
VIEW = dict(kind="live", title="赛恩", state="等级 3", lines=[
    ("主升", "Q → W → E", "51.0%", "build"),
    ("成装", "心之钢", "53.0%", "build"),
    ("热门", "豪猪", "海克斯", "aug"),
])


class AuditTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "reports"
        self.audit = Audit(self.root)
        timer = patch("audit.time")
        self.clock = timer.start().monotonic
        self.addCleanup(timer.stop)

    def push(self, t, state, view=None, sources=None):
        self.clock.return_value = t
        self.audit.update(state, view or {}, sources or {"aramkit": "在线"})

    def result(self):
        return json.loads((self.root / "latest.json").read_text(encoding="utf-8"))

    def events(self):
        path = self.root / self.result()["event_file"]
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def start(self):
        self.push(0, PICK, {"kind": "heroes", "rows": [{"id": 14, "win": 50.5}]})
        self.push(1, dict(phase="GameStart", mayhem=True, queue=2400))
        self.push(2, PLAY, VIEW)

    def test_demo_other_modes_and_unrelated_results_create_no_files(self):
        for state in (dict(PICK, demo="模拟选人"), dict(PLAY, demo="模拟升级"),
                      dict(PLAY, replay=True), dict(PLAY, mayhem=False, queue=450),
                      dict(PICK, mayhem=None), END, {"phase": "Offline"}):
            self.push(0, state)
        self.assertFalse(self.root.exists())

    def test_visible_shop_evidence_only_keeps_numeric_target_and_panel_rate(self):
        self.start()
        state = dict(PLAY, time=1, combat={"critChance":1.0, "private":"不要记录"})
        view = dict(kind="live", prompt="shop", visible=True, target_id=6673,
                    lines=[("单件","不朽盾弓","50%","build")])
        self.push(3, state, view)
        recorded = self.events()[-1]["view"]
        self.assertEqual((recorded["target_id"], recorded["crit_pct"]), (6673, 100))
        self.push(4,dict(state,time=2,combat={"critChance":.95}),view)
        self.assertEqual(self.events()[-1]["view"]["crit_pct"], 95)
        self.push(5,dict(state,time=3),dict(view,visible=False))
        self.assertNotIn("target_id",self.events()[-1]["view"])
        self.assertNotIn("crit_pct",self.events()[-1]["view"])
        self.assertNotIn("不朽盾弓",str(self.events()))
        self.assertNotIn("不要记录",str(self.events()))

    def test_evidence_chain_and_advice_types(self):
        self.start()
        for i in range(1, 18):
            self.push(2 + i, dict(PLAY, time=i), dict(VIEW, footer=f"{i} 金币"))
        upgrade = dict(PLAY, time=18, level=6, items=[3084])
        self.push(20, upgrade, dict(VIEW, lines=[("可加 R", "Q → W → E", "51%", "build"),
                                                 ("单件", "兰顿之兆", "52%", "build")]))
        cards = dict(upgrade, time=19, skills={**PLAY["skills"], "R": 1},
                     choices=["甲", "乙", "丙"], ocr=True)
        self.push(21, cards, dict(kind="live", choice=True, lines=[
            ("乙", "前排耐久", "2.4%", "aug"), ("甲", "已有装备", "3.1%", "aug")]))
        self.push(22, {"phase": "WaitingForStats"})
        self.assertEqual(self.result()["status"], "waiting_for_result")
        self.assertFalse(self.result()["complete"])
        self.push(23, {"phase": "PreEndOfGame"})
        self.assertFalse(self.result()["end_of_game"])
        self.push(24, END)
        result = self.result()
        self.assertEqual(result["status"], "ended")
        self.assertTrue(result["end_of_game"] and result["complete"])
        self.assertEqual(result["missing"], [])
        self.assertEqual(result["feature_gaps"], [])
        self.assertEqual(result["first_game_s"], 0)
        self.assertEqual(result["last_game_s"], 19)
        self.assertEqual(result["counts"]["heartbeat_live"], 1)
        self.assertEqual(result["counts"]["ocr"], 1)
        self.assertEqual(result["counts"]["ocr_view"], 1)
        events = self.events()
        self.assertLess(len(events), result["live_samples"])
        self.assertEqual(events[-1]["events"], ["phase", "settlement"])
        self.assertEqual(next(r["view"]["rows"] for r in events if "ocr" in r["events"]),
                         [["card", 2], ["card", 1]])
        self.assertIn(["skill", "QWE", "R"],
                      next(r["view"]["rows"] for r in events if "skill_prompt" in r["events"]))
        self.assertTrue(any("augment_view" in r["events"] for r in events))
        self.push(25, {"phase": "Lobby"})
        self.assertEqual(self.result(), result)

    def test_disconnect_and_lobby_do_not_prove_settlement(self):
        self.start()
        self.push(18, dict(PLAY, time=16), VIEW)
        self.push(19, {"phase": "Offline"})
        self.assertEqual(self.result()["status"], "interrupted")
        self.assertFalse(self.result()["complete"])
        self.push(70, {"phase": "Lobby"})
        self.assertEqual(self.result()["status"], "incomplete")
        self.push(80, END)
        self.assertFalse(self.result()["end_of_game"])
        self.assertIn("interruption", self.result()["warnings"])

    def test_mid_match_or_missing_heartbeat_is_partial(self):
        self.push(0, dict(PLAY, time=237), VIEW)
        self.push(2, END)
        result = self.result()
        self.assertTrue(result["end_of_game"])
        self.assertFalse(result["complete"])
        self.assertFalse(result["selection"])
        self.assertTrue(result["missing"] and result["feature_gaps"])

    def test_large_gap_even_when_game_ends(self):
        self.start()
        self.push(18, dict(PLAY, time=16), VIEW)
        self.push(123, dict(PLAY, time=121), VIEW)
        self.push(128, END)
        self.assertEqual(self.result()["max_gap_s"], 105)
        self.assertFalse(self.result()["complete"])

    def test_new_selection_starts_an_independent_log(self):
        self.start()
        previous = self.root / self.result()["event_file"]
        self.push(4, {"phase": "Lobby"})
        self.push(10, PICK)
        self.assertEqual(len(list(self.root.glob("*.jsonl"))), 2)
        self.assertEqual(json.loads(previous.read_text(encoding="utf-8").splitlines()[-1])["status"],
                         "incomplete")
        self.assertIsNone(self.result()["first_game_s"])

    def test_private_fields_raw_card_strings_and_manual_input_not_logged(self):
        value = "NEVER_STORE_THIS"
        self.push(0, dict(PICK, gameId=value, puuid=value, mastery={14: 975314}, recent={14: 5}),
                  {"kind": "heroes", "rows": [{"id": 14, "tag": value, "points": 975314}]})
        self.push(1, dict(PLAY, summonerName=value, manual=True, notice=value, ocr_error=True,
                          choices=[value], screenshot=value),
                  dict(VIEW, title=value, footer=value, lines=[(value, value, value, "aug")]),
                  {"opgg": "HTTP 403 · 缓存", "hexdata": value, value: value})
        result = self.result()
        self.assertNotIn("ocr", result["counts"])
        self.assertIn("source_error", result["warnings"])
        self.assertIn("ocr_error", result["warnings"])
        self.assertTrue(result["last"]["manual"])
        for path in self.root.iterdir():
            text = path.read_text(encoding="utf-8")
            for forbidden in (value, "975314", "puuid", "mastery", "recent", "gameId", "screenshot"):
                self.assertNotIn(forbidden, text)

    def test_hidden_background_work_does_not_count_as_viewed(self):
        self.push(0, PICK, dict(visible=False, prompt="select", kind="heroes",
                               rows=[{"id": 14, "win": 50.5}]))
        for t in range(1, 12):
            state = dict(PLAY, time=t, choices=["甲", "乙"], ocr=True, shop_open=True)
            view = dict(VIEW, visible=False, prompt="augment", lines=[
                ("乙", "仅计算", "6%", "aug"), ("可加 R", "QWE", "56%", "build"),
                ("单件", "未显示", f"{t}%", "build")])
            self.push(t, state, view)
        self.push(12, END)
        result = self.result()
        self.assertEqual(result["counts"]["ocr"], 1)
        for key in ("selection_view", "view", "item_view", "skill_view", "skill_prompt", "ocr_view",
                    "live_view_change", "visibility_change", "prompt_switch", "shop_ocr"):
            self.assertNotIn(key, result["counts"])
        self.assertEqual(len(self.events()), 3)
        self.assertFalse(next(r["view"]["visible"] for r in self.events() if "ocr" in r["events"]))

    def test_prompt_edges_and_direct_switches(self):
        self.push(0, PICK, dict(kind="heroes", visible=True, prompt="select",
                               rows=[{"id": 14, "win": 50.5}]))
        self.push(1, dict(phase="GameStart", mayhem=True), dict(visible=False, prompt=""))
        level = dict(kind="live", visible=True, prompt="level",
                     lines=[("可加 R", "QWE", "56%", "build")])
        for t in (2, 3, 4):
            self.push(t, dict(PLAY, time=t-2), level)
        card_view = dict(visible=True, prompt="augment", kind="live", choice=True,
                         lines=[("罪恶快感！", "仅展示", "3.1%", "aug")])
        cards = dict(PLAY, time=3, ocr=True, choices=["罪恶快感", "罪恶快感！"])
        self.push(5, cards, card_view)
        self.push(6, dict(cards, time=4), dict(card_view, visible=False))
        self.push(7, dict(cards, time=5), card_view)
        self.push(8, END)
        counts = self.result()["counts"]
        for key, n in (("select", 1), ("level", 1), ("augment", 2)):
            self.assertEqual(counts[f"prompt_{key}_show"], n)
            self.assertEqual(counts[f"prompt_{key}_hide"], n)
        self.assertEqual(counts["visibility_change"], 6)
        self.assertEqual(counts["prompt_switch"], 1)
        self.assertEqual(counts["ocr_view"], 2)
        self.assertTrue(all(r["view"]["rows"] == [["card", 2]] for r in self.events()
                            if "ocr_view" in r["events"]))
        self.assertFalse(self.events()[-1]["view"]["visible"])

    def test_shop_trigger_edges_and_inactive_session(self):
        shop = dict(kind="live", visible=True, prompt="shop",
                    lines=[("成装", "购买参考", "52.5%", "build")])
        self.push(0, PLAY, shop)
        for t in range(1, 10):
            self.push(t, dict(PLAY, time=t, shop_open=True), dict(shop, shop_trigger="ocr"))
        self.push(10, dict(PLAY, time=10, shop_open=False), dict(shop, shop_trigger="purchase"))
        self.push(11, dict(PLAY, time=11), dict(visible=False, prompt=""))
        self.push(12, dict(PLAY, time=12, dead=True), shop)
        self.push(13, {"phase":"Offline"}, shop)
        counts = self.result()["counts"]
        self.assertEqual(counts["prompt_shop_show"], 2)
        self.assertEqual(counts["prompt_shop_hide"], 2)
        self.assertEqual(counts["visibility_change"], 4)
        self.assertNotIn("prompt_switch", counts)
        self.assertEqual(counts["item_view"], 2)
        for trigger in ("opening", "ocr", "purchase", "death"):
            self.assertEqual(counts[f"shop_{trigger}"], 1)
        events = self.events()
        self.assertEqual([e["view"]["shop_trigger"] for e in events if e["view"]["visible"]],
                         ["opening", "ocr", "purchase", "death"])
        self.assertFalse(events[-1]["view"]["visible"])

    def test_session_reset_closes_prompt_and_does_not_record_arbitrary_fields(self):
        raw = "PRIVATE_NOT_A_TRIGGER"
        self.push(0, dict(PLAY, time=45), dict(VIEW, prompt="shop", visible=True, shop_trigger=raw))
        old = self.root / self.result()["event_file"]
        self.push(1, PICK, dict(VIEW, prompt=raw, visible=True))
        self.assertIn("prompt_shop_hide", json.loads(old.read_text(encoding="utf-8").splitlines()[-1])["events"])
        self.assertNotIn("visibility_change", self.result()["counts"])
        self.assertNotIn("item_view", self.result()["counts"])
        for path in self.root.iterdir():
            self.assertNotIn(raw, path.read_text(encoding="utf-8"))

    def test_gate_and_overlay_integration(self):
        from hud_view import make_view
        from prompts import PromptGate

        gate = PromptGate()
        row = dict(id=14, win=51.3, score=51.3, current=True, familiar=False)
        advice = dict(paths=[dict(remaining=["装备甲", "装备乙"], win=49.3)],
                      skills=[dict(order=["Q", "W", "E"], next="Q", win=52.3)],
                      augments=[dict(name="甲", reason="讲解", pick=4.1),
                                dict(name="乙", reason="说明", pick=2.1)])
        sequence = [PICK, dict(PLAY, time=11), dict(PLAY, time=12, shop_open=True),
                    dict(PLAY, time=13, shop_open=False), dict(PLAY, time=14, level=4),
                    dict(PLAY, time=15, level=4, choices=["乙","甲"], ocr=True),
                    dict(PLAY, time=16, level=4, skills=dict(Q=2,W=1,E=1,R=0), dead=True),
                    dict(PLAY, time=17, level=4, skills=dict(Q=2,W=1,E=1,R=0)), END]
        for n, state in enumerate(sequence):
            key = gate.update(state, advice, n)
            view = make_view(state, [row], advice, key)
            self.push(n, state, dict(view, prompt=key, visible=bool(view), shop_trigger=gate.shop_trigger))
        counts = self.result()["counts"]
        self.assertEqual(counts["visibility_change"], 4)
        self.assertEqual(counts["prompt_switch"], 3)
        self.assertEqual(counts["prompt_shop_show"], 2)
        for name in ("shop_opening", "shop_ocr", "shop_death", "skill_prompt", "ocr_view"):
            self.assertEqual(counts[name], 1)


if __name__ == "__main__":
    unittest.main()
