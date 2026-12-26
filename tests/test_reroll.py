import unittest

from audit import _overlay
from guide import analyze, aug_key
from hud_view import make_view
from reroll import WATCH, OfferTracker, estimate_reroll
from sources_world import _augment_rows
from stats import needs_augment_refresh


def state(letters="甲乙丙", **extras):
    return dict(dict(phase="InProgress", live=True, champion=157, mayhem=True, ocr=True,
                     level=3, time=12, choices=list(letters), items=[]), **extras)


class OfferTests(unittest.TestCase):
    def test_refresh_after_missed_slot_stays_off_through_blanks(self):
        tr = OfferTracker()
        self.assertIsNone(tr.observe(state("甲丙", choice_slots=("甲", "", "丙")), 0))
        self.assertEqual(tr.observe(state(), 0.3)["stage"], 1)
        self.assertIsNone(tr.observe(state(""), 0.6))
        self.assertIsNone(tr.observe(state("甲丙", choice_slots=("甲", "", "丙")), 1))
        self.assertTrue(tr.observe(state(), 1.3))
        self.assertIsNone(tr.observe(state("甲丁丙"), 1.6))
        self.assertIsNone(tr.observe(state("甲丁丙"), 8))
        self.assertIsNone(tr.observe(state("甲乙丙"), 9))
        self.assertIsNone(tr.observe(state("甲乙丙", ocr_blocked=True), 9.3))
        second = tr.observe(state("一种牌", level=7), 10)
        self.assertEqual(second["stage"], 2)
        self.assertEqual(set(second["seen"]), set("甲乙丙丁一种牌"))

    def test_bonus_round_does_not_use_a_four_round_ceiling(self):
        tr = OfferTracker()
        for i, names in enumerate(["甲乙丙", "丁戊己", "庚辛壬", "甲乙丁", "丙辛戊"]):
            level = [3,7,11,15,17][i]
            r = tr.observe(state(names,level=level), i*10)
            self.assertEqual(r["stage"], [1,2,3,4,None][i])
        self.assertIsNone(tr.observe(state("一二三", level=17), 40.5))

    def test_new_game_and_hero_and_manual_and_upgrade(self):
        tr = OfferTracker()
        self.assertIsNone(tr.observe(state(manual=True), 0))
        self.assertIsNone(tr.observe(state(golden_reroll=True), 1))
        self.assertIsNone(tr.observe(state("甲丁丙",time=130), 2))
        self.assertTrue(tr.observe(state("甲丁丙",time=1), 3))
        self.assertTrue(tr.observe(state(champion=777), 4))
        self.assertIsNone(tr.observe(state(rerolled=True,champion=777), 5))
        self.assertIsNone(tr.observe(state(champion=777), 6))
        tr.observe(dict(phase="EndOfGame"), 7)
        self.assertTrue(tr.observe(state(champion=777), 8))

    def test_unknown_duplicate_and_disagreeing_positions(self):
        tr = OfferTracker()
        for s in (state("甲甲丙"), state("甲乙"), state(choice_slots=("甲","丙","乙")),
                  state(mayhem=False), state(live=False), state(replay=True)):
            self.assertIsNone(tr.observe(s, 1))
        self.assertFalse(tr.seen)


class EstimateTests(unittest.TestCase):
    def setUp(self):
        self.hero = dict(records={"aramkit":{"win":51}}, roles=[])
        self.rows = [dict(id=5000+i, name=n, tier="棱彩", n=7500, pick=0.5, win=50,
                          stages={"1":{"n":3000}}, available_stages=[1,2,3])
                     for i,n in enumerate(["甲","乙","丙"]+[f"牌{n}" for n in range(20)])]
        self.target = self.rows[-1]
        self.target.update(id=1058, name="秘术冲拳", win=62.0, pick=76.5)
        self.details = {"aramkit":{"augments":self.rows}}
        self.s = state()
        self.s["unrolled"] = OfferTracker().observe(self.s, 0)

    def result(self):
        return estimate_reroll(self.s, self.hero, self.details, {}, aug_key)

    def test_observed_pool_filters_stage_seen_held_and_rarity(self):
        self.s.update(augments=["牌1"])
        self.s["unrolled"]["seen"] += ("牌2",)
        self.rows[6].update(available_stages=[3])
        self.rows[7].update(tier="白银")
        self.rows[8].update(stages={"1":{"n":0}})
        r = self.result()
        self.assertEqual(r["pool"], 15)
        self.assertAlmostEqual(r["single"], 100/15)
        self.assertAlmostEqual(r["three"], 20)
        self.assertEqual(r["delta"], 11)
        self.target["pick"] = 0.01
        self.assertEqual(self.result(), r)
        self.rows[9].update(available_stages=[])
        self.assertIsNone(self.result())

    def test_watched_pairs_and_hud_audit_with_no_ocr_text(self):
        self.rows[4].update(win=75)
        self.assertEqual(WATCH, {157:1058,777:1058,11:1058,114:1058,13:2123,246:2123})
        for cid, aid in WATCH.items():
            self.s["champion"] = cid
            self.target.update(id=aid, name="秘术冲拳" if aid==1058 else "超负荷", win=52)
            guide = analyze(self.s, {cid:self.hero}, self.details, {}, {})
            v = make_view(self.s, [], guide, "augment")
            self.assertEqual(len(v["lines"]), 3)
            self.assertEqual(v["reroll"]["name"], self.target["name"])
            self.assertEqual(v["reroll"]["single"], 5)
            log, _ = _overlay(dict(v,visible=True), self.s["choices"])
            self.assertTrue(log["reroll"])
            self.assertNotIn(self.target["name"], str(log))
            self.assertNotIn("reroll", make_view(self.s, [], guide, "shop"))
            self.assertNotIn("reroll", make_view(dict(self.s, manual=True), [], guide, "augment"))

    def test_non_watched_strong_pair_and_sample_threshold(self):
        self.s["champion"] = 901
        self.target["win"] = 56
        self.assertIsNone(self.result())
        self.target.update(win=72, n=999)
        self.assertIsNone(self.result())
        self.target["n"] = 5000
        self.assertEqual(self.result()["name"], "秘术冲拳")
        self.rows[0].update(win=73)
        self.assertIsNone(self.result())

    def test_pick_can_change_unwatched_target_but_never_draw_odds(self):
        self.s["champion"] = 901
        self.rows[4].update(win=62.1, pick=.1)
        before = self.result()
        self.assertEqual(before["name"], self.target["name"])
        self.rows[4]["pick"] = 80
        after = self.result()
        self.assertEqual(after["name"], self.rows[4]["name"])
        for key in ("pool", "single", "three"):
            self.assertEqual(after[key], before[key])

    def test_missing_or_incompatible_evidence(self):
        for change in (dict(choices=["甲","乙","秘术冲拳"]),dict(augments=["秘术冲拳"]),
                       dict(choices=["甲","乙","未知"]),dict(choices=["甲","乙"]),
                       dict(manual=True),dict(golden_reroll=True),dict(rerolled=True),
                       dict(unrolled=None)):
            self.assertIsNone(estimate_reroll(dict(self.s, **change), self.hero, self.details, {}, aug_key))
        self.rows[1].update(tier="黄金")
        self.assertIsNone(self.result())
        self.rows[1].update(tier="棱彩")
        self.hero["records"].clear()
        self.assertIsNone(self.result())

    def test_stage_metadata_and_cache_migration(self):
        rows = _augment_rows({"all":[dict(id=1, availableStages=[]),dict(id=2, availableStages=[1,2])]},
                             {1:{"id":1},2:{"id":2}})
        self.assertEqual([r["available_stages"] for r in rows], [[], [1,2]])
        self.assertFalse(needs_augment_refresh("aramkit", dict(augments=rows)))
        del rows[1]["available_stages"]
        self.assertTrue(needs_augment_refresh("aramkit", dict(augments=rows)))


if __name__ == "__main__":
    unittest.main()
