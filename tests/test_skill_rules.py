"""按真实技能结构逐级模拟，不依赖本机缓存或客户端。"""
import unittest

from guide import skill_options
from prompts import PromptGate
from skill_rules import available_skills, spent_skill_points


def live(cid, level, ranks, **updates):
    return dict(phase="InProgress", champion=cid, time=200, live=True, mayhem=True,
                level=level, skills=dict(zip("QWER", map(int, ranks))), **updates)


def options(state, order="QWE"):
    return skill_options({"aramkit":{"skills":[{"order":list(order)}]}}, {}, state)


class SkillRulesTest(unittest.TestCase):
    def test_free_ultimate_still_takes_points_at_6_11_16(self):
        for cid in (43, 60, 76):
            for level, ranks in ((6, "3111"), (11, "5312"), (16, "5533")):
                with self.subTest(cid=cid, level=level):
                    state = live(cid, level, ranks)
                    gate = PromptGate()
                    self.assertEqual(spent_skill_points(state), level - 1)
                    self.assertEqual(options(state)[0]["next"], "R")
                    self.assertEqual(gate.update(state, {"skills":options(state)}, 1), "level")
                    state["skills"]["R"] += 1
                    self.assertEqual(spent_skill_points(state), level)
                    self.assertEqual(options(state)[0]["next"], "")
                    self.assertEqual(gate.update(state, {"skills":options(state)}, 2), "")
            self.assertEqual(options(live(cid, 6, "3111", augments=["回归基本功"]))[0]["next"], "W")
            self.assertIsNone(spent_skill_points(live(cid, 3, "0000")))

    def test_jayce_never_upgrade_transform_even_if_live_rank_changes(self):
        for r in (1, 2, 3, 4):
            state = live(126, 11, (5, 4, 1, r))
            self.assertEqual(spent_skill_points(state), 10)
            self.assertNotIn("R", available_skills(state, 126))
            self.assertEqual(options(state)[0]["next"], "Q")
        self.assertEqual(options(live(126, 6, "3111"))[0]["next"], "W")

    def test_sixth_rank_and_w_limit_for_yuumi(self):
        self.assertEqual(options(live(350, 10, "5221"))[0]["next"], "W")
        self.assertEqual(options(live(350, 11, "5222"))[0]["next"], "Q")
        self.assertEqual(options(live(350, 17, "5453"))[0]["next"], "Q")
        self.assertEqual(options(live(350, 18, "5553"), "WEQ")[0]["next"], "Q")
        self.assertEqual(options(live(350, 18, "6553"))[0]["next"], "")

    def test_udyr_r_part_of_the_priority_and_not_a_forced_ultimate(self):
        self.assertEqual(options(live(77, 3, "0110"), "RWE")[0]["next"], "R")
        self.assertEqual(options(live(77, 6, "2111"), "QWER")[0]["next"], "Q")
        self.assertEqual(options(live(77, 10, "1125"), "RWE")[0]["next"], "W")
        self.assertEqual(options(live(77, 11, "1135"), "RWE")[0]["next"], "R")
        self.assertEqual(options(live(77, 11, "1135", augments=["回归基本功"]), "RWE")[0]["next"], "W")

    def test_automatic_paid_point_vs_free_and_no_first_frame_guess(self):
        for cid, spent in ((221, "1000"), (268, "0100")):
            self.assertEqual(spent_skill_points(live(cid, 1, spent)), 1)
            self.assertEqual(options(live(cid, 1, spent))[0]["next"], "")
            self.assertEqual(options(live(cid, 4, "1110"))[0]["next"], "Q")
        self.assertEqual(options(live(268, 1, "0000"))[0]["next"], "W")
        self.assertEqual(options(live(498, 1, "0000"), "EQW")[0]["next"], "Q")
        self.assertEqual(options(live(67, 3, "1110"))[0]["next"], "")
        self.assertEqual(options(live(67, 11, "5411"))[0]["next"], "")
        self.assertEqual(options(live(67, 11, "5311"))[0]["next"], "R")

    def test_missing_data_does_not_guess(self):
        for state in (live(350, 3, "0000"), live(523, 11, "1111"), live(14, 19, "5553"),
                      live(14, 5, "10"), live(14, 0, "0000"), live(14, 4, (1, 1, -1, 0))):
            self.assertIsNone(spent_skill_points(state))
            self.assertEqual(options(state)[0]["next"], "")
