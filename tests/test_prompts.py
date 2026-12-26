"""Synthetic game updates only. These tests never inspect a running client."""
import unittest

from prompts import PromptGate
from guide import skill_options
from hud_view import make_view


LIVE = dict(phase="InProgress", mayhem=True, live=True, champion=14,
            time=180, level=5, skills=dict(Q=2, W=2, E=1, R=0),
            gold=1200, dead=False, items=[])
GUIDE = dict(paths=[{"remaining": ["心之钢"]}], skills=[{"next": "R"}],
             augments=[{"name": "豪猪"}])


class TestPromptGate(unittest.TestCase):
    def setUp(self):
        self.gate = PromptGate()

    def tick(self, now, guide=GUIDE, **patch):
        return self.gate.update(dict(LIVE, **patch), guide, now)

    def test_only_confirmed_champ_select_with_candidates(self):
        pick = dict(phase="ChampSelect", mayhem=True, live=False, candidates=[14, 34])
        self.assertEqual(self.gate.update(pick, {}, 0), "select")
        for patch in [dict(mayhem=None), dict(mayhem=False), dict(candidates=[]),
                      dict(phase="Lobby"), dict(phase="ReadyCheck"), dict(demo="模拟选人")]:
            self.assertEqual(self.gate.update(dict(pick, **patch), {}, 1), "")

    def test_quiet_outside_actual_events(self):
        for t in (0, 100, 3600):
            self.assertEqual(self.tick(t), "")
            self.assertEqual(self.gate.shop_trigger, "")

    def test_game_dialog_takes_precedence_over_all_tips(self):
        self.assertEqual(self.tick(0, ocr_blocked=True, choices=["豪猪","灵巧"]), "")
        self.assertEqual(self.tick(1, ocr_blocked=True, level=6, shop_open=True), "")
        self.assertEqual(self.tick(2, ocr_blocked=True, level=6), "")
        self.assertEqual(self.tick(20, level=6), "level")

    def test_upgrade_expires_even_on_identical_ticks(self):
        self.assertEqual(self.tick(10, level=6), "level")
        self.assertEqual(self.tick(17.99, level=6), "level")
        self.assertEqual(self.tick(18, level=6), "")
        self.assertEqual(self.tick(29, level=6), "")
        self.assertEqual(self.tick(30, level=7), "level")
        self.assertEqual(self.tick(31, level=7, skills=dict(Q=2, W=2, E=1, R=1)), "level")
        self.assertEqual(self.tick(32, level=7, skills=dict(Q=3, W=2, E=1, R=1)), "")
        self.assertEqual(self.tick(33, level=7), "")

    def test_no_key_or_incomplete_abilities(self):
        self.assertEqual(self.tick(0, level=6, skills={"Q": 2}), "")
        self.assertEqual(self.tick(1, {"skills": [{"next": ""}]}, level=6), "")
        self.assertEqual(self.tick(2, {}, level=6), "")
        self.assertEqual(self.tick(3, level=6), "level")

    def test_free_w_and_unspent_levels_from_yuumi_game(self):
        detail = {"aramkit":{"skills":[{"order":["Q","E","W"], "n":1000, "win":52}]}}
        for seconds, level, observed, expected in (
            (17, 3, "0100", "Q"), (41, 3, "1210", ""),
            (83, 4, "1210", "Q"), (98, 4, "1220", ""),
            (144, 5, "1220", "Q"), (147, 5, "1230", ""),
            (215, 6, "1230", "R"), (234, 6, "1231", ""),
            (271, 7, "1231", "Q"), (275, 7, "1241", ""),
            (337, 8, "1241", "Q"), (346, 8, "1341", ""),
            (419, 9, "1341", "Q"), (421, 9, "1351", ""),
            (475, 10, "1351", "Q"), (542, 11, "2351", "R"),
        ):
            with self.subTest(level=level, at=seconds):
                ranks = dict(zip("QWER", map(int, observed)))
                state = dict(LIVE, champion=350, level=level, time=seconds, skills=ranks.copy())
                guide = dict(GUIDE, skills=skill_options(detail, {"id":350}, state))
                prompt = self.gate.update(state, guide, seconds)
                self.assertEqual(prompt, "level" if expected else "")
                self.assertEqual(make_view(state, [], guide, prompt).get("skill",""), expected)
                self.assertEqual(state["skills"], ranks)

    def test_free_w_already_unlocked_and_counts_toward_cap(self):
        detail = {"opgg":{"skills":[{"order":["E","W","Q"]}]}}
        state = dict(LIVE, champion=350, level=3, skills=dict(Q=1, W=1, E=1, R=0))
        self.assertEqual(skill_options(detail, {}, state)[0]["next"], "E")
        state.update(level=4, skills=dict(Q=1, W=2, E=1, R=0))
        detail["opgg"]["skills"][0]["order"] = ["W","Q","E"]
        self.assertEqual(skill_options(detail, {}, state)[0]["next"], "Q")
        self.assertEqual(skill_options(detail, {"id":14}, state)[0]["next"], "")
        state.update(skills=dict(Q=1, W=0, E=1, R=0))
        self.assertEqual(skill_options(detail, {}, state)[0]["next"], "")

    def test_level_timer_counts_only_visible_time_and_never_revives_if_spent(self):
        self.assertEqual(self.tick(17, level=6), "level")
        self.assertEqual(self.tick(17.25, level=6, choices=["豪猪"]), "augment")
        self.assertEqual(self.tick(26, level=6, shop_open=True), "shop")
        self.assertEqual(self.tick(30, level=6, ocr_blocked=True), "")
        self.assertEqual(self.tick(35, level=6), "level")
        self.gate.pause_level()
        self.assertEqual(self.tick(50, level=6), "level")
        self.assertEqual(self.tick(57.74, level=6), "level")
        self.assertEqual(self.tick(57.75, level=6), "")
        self.assertEqual(self.tick(62, level=7), "level")
        self.assertEqual(self.tick(63, level=7, shop_open=True, skills=dict(Q=3,W=2,E=1,R=1)), "shop")
        self.assertEqual(self.tick(64, level=7), "")

    def test_observed_close_is_not_undone_by_delayed_purchase(self):
        self.assertEqual(self.tick(1, shop_open=True), "shop")
        self.assertEqual(self.tick(1.1, shop_open=False, shop_confirmed_closed=True), "")
        self.assertEqual(self.tick(2, gold=1000, items=[1052]), "")
        self.assertEqual(self.tick(4, gold=700, items=[1052,1052], shop_confirmed_closed=True), "")
        self.assertEqual(self.tick(4.1, shop_open=True), "shop")

    def test_short_reroll_gap_does_not_flash_level_or_delay_shop(self):
        self.assertEqual(self.tick(1, level=6), "level")
        self.assertEqual(self.tick(1.2, level=6, choices=["豪猪"]), "augment")
        self.assertEqual(self.tick(1.55, level=6), "")
        self.assertEqual(self.tick(1.67, level=6, choices=["豪猪"]), "augment")
        self.assertEqual(self.tick(1.89, level=6, shop_open=True), "shop")
        self.assertEqual(self.tick(2.30, level=6), "level")

    def test_opening_is_once_only_and_tied_to_game_time(self):
        self.assertEqual(self.tick(200, time=0, level=0), "")
        self.assertEqual(self.tick(204, time=3), "")
        self.assertEqual(self.tick(207, time=6, level=6), "")
        self.assertEqual(self.tick(211, time=10), "shop")
        self.assertEqual(self.gate.shop_trigger, "opening")
        self.assertEqual(self.tick(219, time=18), "")
        self.assertEqual(self.tick(220, time=19), "")
        self.gate.reset()
        self.assertEqual(self.tick(220, time=31), "")
        self.gate.reset()
        self.assertEqual(self.tick(225, time=10, items=[3031]), "")

    def test_death_and_respawn(self):
        self.assertEqual(self.tick(10, dead=True), "shop")
        self.assertEqual(self.gate.shop_trigger, "death")
        self.assertEqual(self.tick(18, dead=True), "")
        self.assertEqual(self.tick(20), "")
        self.assertEqual(self.tick(30, dead=True), "shop")
        self.assertEqual(self.tick(31), "")
        self.assertEqual(self.gate.shop_trigger, "")

    def test_ocr_wins_and_close_cancels_fallback(self):
        self.assertEqual(self.tick(1, dead=True), "shop")
        self.assertEqual(self.tick(2, dead=True, shop_open=True), "shop")
        self.assertEqual(self.gate.shop_trigger, "ocr")
        self.assertEqual(self.tick(3, dead=True, shop_open=False), "")
        self.assertEqual(self.tick(4, shop_open=True), "shop")
        self.assertEqual(self.tick(100, shop_open=True), "shop")
        self.assertEqual(self.tick(101), "")
        self.assertEqual(self.gate.shop_trigger, "")

    def test_augment_then_observed_shop_then_unspent_skill(self):
        card = dict(choices=["豪猪","灵巧"], shop_open=True, level=6)
        self.assertEqual(self.tick(0, **card), "augment")
        self.assertEqual(self.tick(9, shop_open=True, level=6), "shop")
        self.assertEqual(self.tick(13, shop_open=False, level=6), "level")
        self.assertEqual(self.tick(21, level=6), "")
        self.assertEqual(self.tick(22, level=7, dead=True), "level")
        self.assertEqual(self.tick(23, dead=True), "shop")
        self.assertEqual(self.gate.shop_trigger, "death")
        self.assertEqual(self.tick(24, dead=True, choices=["豪猪"]), "augment")
        self.assertEqual(self.gate.shop_trigger, "")
        self.assertEqual(self.tick(25, {"augments":[]}, **card), "")
        self.assertEqual(self.tick(30, manual=True, choices=["豪猪"]), "augment")
        self.assertEqual(self.tick(32), "")

    def test_paying_for_duplicate_components_extends_briefly(self):
        self.assertEqual(self.tick(0, dead=True), "shop")
        self.assertEqual(self.tick(6, dead=True, gold=800, items=[1052]), "shop")
        self.assertEqual(self.gate.shop_trigger, "purchase")
        self.assertEqual(self.tick(10, dead=True, gold=400, items=[1052, 1052]), "shop")
        self.assertEqual(self.tick(14, dead=True, gold=401, items=[1052, 1052]), "shop")
        self.assertEqual(self.tick(15, dead=True, gold=402, items=[1052, 1052]), "")

    def test_reorder_transform_or_sale_is_not_a_purchase(self):
        self.assertEqual(self.tick(0, items=[3003, 1052]), "")
        self.assertEqual(self.tick(1, items=[1052, 3003], gold=1000), "")
        self.assertEqual(self.tick(2, items=[1052, 3040], gold=1010), "")
        self.assertEqual(self.tick(3, items=[3040], gold=1100), "")
        self.assertEqual(self.tick(4, items=[3040, 1052], gold=700), "shop")
        self.assertEqual(self.gate.shop_trigger, "purchase")

    def test_full_or_unavailable(self):
        self.assertEqual(self.tick(0, {}, dead=True), "")
        self.assertEqual(self.tick(1, {"singles":[{"items":["心之钢"]}]}, dead=True), "shop")
        self.assertEqual(self.tick(2, dict(GUIDE, full=True), dead=True, shop_open=True), "")
        self.assertEqual(self.tick(3, dict(GUIDE, full=True), dead=True, level=6), "level")
        self.assertEqual(self.tick(4, {"quest":"还需日炎圣盾"}, shop_open=True), "shop")

    def test_phase_reset_and_new_game(self):
        for patch in [dict(live=False), dict(phase="Offline"), dict(phase="EndOfGame"),
                      dict(phase="WaitingForStats"), dict(phase="Reconnect"), dict(mayhem=False),
                      dict(mayhem=None), dict(champion=0), dict(replay=True), dict(demo="演练")]:
            with self.subTest(patch=patch):
                self.gate.reset()
                self.assertEqual(self.tick(0, level=6), "level")
                self.assertEqual(self.tick(8, level=6), "")
                self.assertEqual(self.tick(9, dead=True, shop_open=True, **patch), "")
                self.assertEqual(self.gate.shop_trigger, "")
                self.assertEqual(self.tick(10, level=6), "level")
                self.assertEqual(self.tick(11, champion=10), "")


if __name__ == "__main__":
    unittest.main()
