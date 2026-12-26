"""模拟 Controller.tick 的对局快照，不连接客户端。"""
from copy import deepcopy
import unittest

from gear_rules import TRACKED
from quest_signal import QuestSignal


FALL = "艾卡西亚的陷落"
CAP = "沃格勒特的巫师帽"
HYDRA = "终极九头蛇"
CLEAVER = "黑切联盟"
CATALYST = "真正的永恒"
PANDORA = "潘朵拉的盒子"
BASE = [3084, 3801]
EMPTY = ((), "")


def cards(task):
    return ["魔法飞弹", task, "大地苏醒"]


def live(t, **changes):
    state = dict(phase="InProgress", live=True, mayhem=True, champion=14, time=t,
                 items=BASE.copy(), gold=900, choices=[], shop_open=False)
    state.update(changes)
    return state


class QuestSignalTests(unittest.TestCase):
    def setUp(self):
        self.signal = QuestSignal()

    def tick(self, t, **changes):
        state = live(t, **changes)
        before = deepcopy(state)
        result = self.signal.observe(state, 1000+t)
        self.assertEqual(state, before)
        return result

    def test_free_cinder_then_unrelated_purchase_and_quest_completion(self):
        for t in range(254, 259):
            self.assertEqual(self.tick(t, ocr=True, choices=cards(FALL),
                                       choice_slots=tuple(cards(FALL))), ((), FALL))
        for t in (259, 260):
            self.assertEqual(self.tick(t, items=BASE+[6660], gold=918), ((FALL,), ""))
        self.assertEqual(self.tick(263, shop_open=True, items=BASE+[6660, 1028], gold=520),
                         ((FALL,), ""))
        self.assertEqual(self.tick(479, items=[3084, 3068, 1001]), ((FALL,), ""))
        self.assertEqual(self.tick(585, items=[3084, 223069]), EMPTY)
        self.assertEqual(self.tick(586, items=[3084]), EMPTY)

    def test_rod_is_one_new_copy_slot_order_is_irrelevant(self):
        self.tick(40, items=[1058, 1001], choices=cards("任务：" + CAP))
        self.assertEqual(self.tick(41, items=[1058, 1058, 1001]), ((CAP,), ""))
        self.assertEqual(self.tick(42, augments=["任务: " + CAP]), EMPTY)
        self.assertEqual(self.tick(43, items=[228002]), EMPTY)

    def test_tiamat_is_not_proof_and_pending_expires_after_last_sighting(self):
        self.tick(10, choices=cards(HYDRA))
        self.tick(14, choices=cards(HYDRA))
        self.assertEqual(self.tick(15, items=BASE+[3077]), ((), HYDRA))
        self.assertEqual(self.tick(58, shop_open=True), ((), HYDRA))
        self.assertEqual(self.tick(59), EMPTY)

    def test_multiple_tasks_have_no_unique_manual_hint(self):
        self.assertEqual(self.tick(20, choices=[HYDRA, FALL, CAP]), EMPTY)
        self.assertEqual(self.tick(21, items=BASE+[1058]), ((CAP,), ""))

    def test_all_tracked_effects_can_be_confirmed_by_name_but_unrelated_gifts_never_confirm(self):
        self.assertTrue({FALL, CAP, HYDRA, CLEAVER, CATALYST, "升级：无尽之刃"} <= TRACKED)
        for name in sorted(TRACKED):
            with self.subTest(name=name):
                self.signal.reset()
                raw = name.replace("：", ": ")
                self.assertEqual(self.tick(30, choices=cards(raw)), ((), name))
                self.assertEqual(self.tick(31, items=BASE+[3077], gold=1400), ((), name))
                self.assertEqual(self.tick(32, augments=[raw]), EMPTY)

    def test_only_one_highest_priority_effect_can_be_confirmed(self):
        upgrade = "升级：无尽之刃"
        self.assertEqual(self.tick(5, choices=[upgrade, FALL, CATALYST]), ((), FALL))
        self.assertEqual(self.tick(6, choices=[upgrade, FALL, CAP]), EMPTY)
        self.assertEqual(self.tick(7, choices=[upgrade, CLEAVER, "大地苏醒"]), EMPTY)
        self.assertEqual(self.tick(8, choices=[upgrade, HYDRA, "大地苏醒"]), ((), HYDRA))
        self.assertEqual(self.tick(9, choices=[upgrade, "升级: 无尽之刃", "其他"]), EMPTY)

    def test_new_gifts_require_matching_candidate_and_free_item(self):
        for name, item_id in ((CLEAVER, 2020), (CATALYST, 3803)):
            with self.subTest(name=name):
                self.signal.reset()
                self.tick(10, choices=[name, FALL, "大地苏醒"])
                self.assertEqual(self.tick(11, items=BASE+[item_id]), ((name,), ""))
                self.assertEqual(self.tick(12, items=BASE), ((name,), ""))
                self.signal.reset()
                self.tick(20, choices=cards(name))
                self.assertEqual(self.tick(21, items=BASE+[item_id], gold=5), ((), name))
                self.signal.reset()
                self.tick(30, choices=cards("升级：耀光"))
                self.assertEqual(self.tick(31, items=BASE+[item_id]), ((), "升级：耀光"))
        self.tick(40, choices=cards(CATALYST))
        self.assertEqual(self.tick(41, items=BASE+[3010]), ((), CATALYST))

    def test_only_explicit_pandora_clears_history_and_it_does_so_once(self):
        self.tick(10, choices=cards(CLEAVER))
        self.assertEqual(self.tick(11, items=BASE+[2020]), ((CLEAVER,), ""))
        self.assertEqual(self.tick(12, choices=[PANDORA, FALL, "其他"]), ((CLEAVER,), FALL))
        self.assertEqual(self.tick(13, augments=[PANDORA], items=BASE+[6660]), EMPTY)
        self.assertEqual(self.tick(14, items=BASE+[6660]), EMPTY)
        self.assertEqual(self.tick(20, choices=cards(CAP), augments=[PANDORA]), ((), CAP))
        self.assertEqual(self.tick(21, items=BASE+[1058], augments=[PANDORA]), ((CAP,), ""))
        self.assertEqual(self.tick(22, augments=[PANDORA]), ((CAP,), ""))

    def test_two_located_cards_allow_only_manual_confirmation(self):
        pair = dict(ocr=True, choices=[FALL, "大地苏醒"], choice_slots=("", FALL, "大地苏醒"))
        self.assertEqual(self.tick(30, **pair), ((), FALL))
        self.assertEqual(self.tick(31, items=BASE+[6660]), ((), FALL))
        self.assertEqual(self.tick(32, augments=[FALL]), EMPTY)
        self.assertEqual(self.tick(33, **dict(pair, choice_slots=(FALL, "其他", ""))), EMPTY)

    def test_missing_slot_keeps_the_last_consistent_hint_but_disarms_the_gift(self):
        for i in range(3):
            with self.subTest(slot=i):
                self.signal.reset()
                self.tick(11, choices=cards(FALL))
                slots = cards(FALL)
                slots[i] = ""
                self.assertEqual(self.tick(12, choices=list(filter(None, slots)),
                                           choice_slots=slots, ocr=True), ((), FALL))
                self.assertEqual(self.tick(13, items=BASE+[6660]), ((), FALL))
                self.assertEqual(self.tick(14, choices=["魔法飞弹", "台风"],
                                           choice_slots=("魔法飞弹", "", "台风")), EMPTY)

    def test_full_frame_after_a_partial_arms_only_from_the_complete_frame(self):
        self.tick(12, choices=[CAP, "大地苏醒"], choice_slots=("", CAP, "大地苏醒"))
        self.assertEqual(self.tick(13, choices=cards(CAP), items=BASE+[1058]), ((), CAP))
        self.assertEqual(self.tick(14, items=BASE+[1058, 1058]), ((CAP,), ""))

    def test_pending_clears_if_any_offered_augment_is_known(self):
        for name in ("大地苏醒", FALL, "任务：" + FALL):
            with self.subTest(name=name):
                self.signal.reset()
                self.tick(5, choices=cards(FALL))
                self.assertEqual(self.tick(6, augments=[name], items=BASE+[6660]), EMPTY)
                self.assertEqual(self.tick(7), EMPTY)
        self.assertEqual(self.tick(8, items=[226668], choices=cards(HYDRA)), EMPTY)

    def test_no_grant_from_purchase_sale_other_item_or_lost_gold(self):
        for change in (dict(shop_open=True), dict(gold=899), dict(gold=0), dict(gold=None),
                       dict(gold=float("nan")), dict(items=[3084]), dict(items=BASE+[1058]),
                       dict(items=[3084, 6660]), dict(items=BASE+[6660, 6660]),
                       dict(items=BASE+[6660, 1001]), dict(items=None)):
            with self.subTest(change=change):
                self.signal.reset()
                self.tick(10, choices=cards(FALL))
                self.assertEqual(self.tick(11, **change), ((), FALL))
                self.assertEqual(self.tick(12, items=BASE+[6660], gold=930), ((), FALL))
        for gold in (None, 0, False, "900"):
            self.signal.reset()
            self.tick(10, gold=gold, choices=cards(FALL))
            self.assertEqual(self.tick(11, items=BASE+[6660]), ((), FALL))
        self.signal.reset()
        state = live(10, choices=cards(FALL))
        del state["gold"]
        self.signal.observe(state, 1010)
        self.assertEqual(self.tick(11, items=BASE+[6660]), ((), FALL))

    def test_free_item_without_trusted_cards_does_not_start_task(self):
        for change in (dict(manual=True), dict(ocr_blocked=True), dict(ocr_error=True),
                       dict(demo="演练"), dict(simulated=True), dict(replay=True),
                       dict(mayhem=False), dict(phase="ChampSelect"), dict(live=False),
                       dict(choices=[]), dict(choices=[FALL, "其他"]),
                       dict(choices=[FALL, FALL, "其他"]), dict(choices=cards("向心力")),
                       dict(choice_slots=tuple(reversed(cards(FALL)))), dict(rerolled=True)):
            with self.subTest(change=change):
                self.signal.reset()
                self.assertEqual(self.tick(1, **dict({"choices": cards(FALL)}, **change)), EMPTY)
                self.assertEqual(self.tick(2, items=BASE+[6660]), EMPTY)

    def test_reroll_replaces_old_offer_and_does_not_use_old_evidence(self):
        self.tick(11, choices=cards(FALL))
        self.assertEqual(self.tick(12, choices=cards(CAP), items=BASE+[6660]), ((), CAP))
        self.assertEqual(self.tick(13, choices=cards("珠光手镯")), EMPTY)
        self.assertEqual(self.tick(14, items=BASE+[1058]), EMPTY)
        self.tick(15, choices=cards(FALL))
        self.assertEqual(self.tick(16, choices=cards(FALL), rerolled=True), EMPTY)
        self.assertEqual(self.tick(17, items=BASE+[6660]), EMPTY)

    def test_both_game_and_monotonic_times_limit_the_gift_window(self):
        for t, now in ((107, 101), (101, 107)):
            self.signal.reset()
            self.signal.observe(live(100, choices=cards(FALL)), 100)
            self.assertEqual(self.signal.observe(live(t, items=BASE+[6660]), now), ((), FALL))
        self.assertEqual(self.signal.observe(live(200), 200), EMPTY)

    def test_reconnect_never_joins_two_frames_across_a_gap(self):
        self.tick(10, choices=cards(FALL))
        self.assertEqual(self.tick(11, live=False, phase="Reconnect"), EMPTY)
        self.assertEqual(self.tick(12, items=BASE+[6660]), EMPTY)
        self.tick(13, choices=cards(CAP))
        self.assertEqual(self.tick(14, items=BASE+[1058]), ((CAP,), ""))
        self.assertEqual(self.tick(15, live=False, phase="Offline"), EMPTY)
        self.assertEqual(self.tick(18), ((CAP,), ""))
        self.tick(19, live=False, phase="Reconnect")
        self.assertEqual(self.tick(140), EMPTY)

    def test_match_end_time_rollback_and_hero_change_reset_confirmed_tasks(self):
        for t, now, changes in ((31, 31, dict(phase="EndOfGame")), (31, 31, dict(champion=11)),
                                (3, 31, {}), (31, 1, {}), (31, 31, dict(gameId=2))):
            with self.subTest(t=t, now=now, changes=changes):
                self.signal.reset()
                self.signal.observe(live(28, gameId=1, choices=cards(FALL)), 28)
                self.assertEqual(self.signal.observe(live(29, items=BASE+[6660]), 29), ((FALL,), ""))
                self.assertEqual(self.signal.observe(live(t, **changes), now), EMPTY)
                self.assertEqual(self.signal.observe(live(33), 33), EMPTY)
