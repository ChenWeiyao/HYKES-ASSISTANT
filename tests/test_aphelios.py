"""Regression cases for Aphelios' attribute upgrades in ARAM Mayhem."""
import unittest

from guide import analyze, skill_options
from prompts import PromptGate


class ApheliosTest(unittest.TestCase):
    def test_historical_order_is_for_attributes_only(self):
        row = dict(order=list("EWQ"), n=94314, pick=4.23, win=52.97)
        opgg = dict(order=list("QWE"), sequence=list("QQQWQRWQ"))
        details = {"aramkit": {"skills": [row]}, "opgg": {"skills": [opgg]}}
        a, b = skill_options(details, {"id": 523}, {})
        self.assertEqual(a["order"], ["E穿甲", "W攻速", "Q攻击力"])
        self.assertEqual(a["keys"], list("EWQ"))
        self.assertEqual((a["win"], a["source"]), (52.97, "aramkit"))
        self.assertEqual(b["order"], ["Q攻击力", "W攻速", "E穿甲"])
        self.assertNotIn("sequence", b)
        self.assertEqual(row["order"], list("EWQ"))
        self.assertIn("R", opgg["sequence"])

    def test_only_complete_unique_attributes_with_adequate_samples(self):
        rows = [dict(order=list(keys)) for keys in ("QWR", "QWER", "QW", "QQE", "WEQ", "WEQ")]
        rows.append(dict(order=list("QEW"), n=249))
        options = skill_options({"aramkit": {"skills": rows}}, {"id": 523}, {})
        self.assertEqual([r["keys"] for r in options], [list("WEQ")])

    def test_weapon_levels_never_count_as_unspent_stat_points(self):
        gate = PromptGate()
        details = {"aramkit": {"skills": [dict(order=list("EWQ"))]}}
        # The live client reported Q1 W1 E1 at levels 1, 3 and 4.
        for level, ult in [(1, 0), (3, 0), (4, 0), (6, 0), (6, 1), (11, 1), (16, 2), (18, 3)]:
            with self.subTest(level=level, ult=ult):
                state = dict(phase="InProgress", live=True, mayhem=True, champion=523,
                             level=level, skills=dict(Q=1, W=1, E=1, R=ult))
                # The champion ID is still known while the ranking table loads.
                guide = analyze(state, {}, details, {}, {})
                self.assertEqual(guide["skills"][0]["next"], "")
                self.assertEqual(gate.update(state, guide, level * 30), "")

    def test_other_champions_retain_normal_ultimate_and_sequence(self):
        row = dict(order=list("QWE"), sequence=list("QWEQQR"))
        options = skill_options({"opgg": {"skills": [row]}}, {"id": 14},
                                dict(level=6, skills=dict(Q=3, W=1, E=1, R=0)))
        self.assertEqual(options[0]["next"], "R")
        self.assertEqual(options[0]["order"], row["order"])
        self.assertEqual(options[0]["sequence"], row["sequence"])
