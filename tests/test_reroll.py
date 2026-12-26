import unittest

from audit import _overlay
from guide import analyze, aug_key
from hud_view import make_view
from reroll import EXTRA, OfferTracker, estimate_reroll
from sources_world import _augment_rows
from stats import needs_augment_refresh


def state(letters="甲乙丙", **extras):
    return dict(dict(phase="InProgress", live=True, champion=157, mayhem=True, ocr=True,
                     level=3, time=12, choices=list(letters), items=[], reroll_slots=(True,)*3), **extras)


class OfferTests(unittest.TestCase):
    def test_cursor_hold_is_short_and_never_crosses_a_title_change(self):
        tr = OfferTracker()
        hovering = (True,None,True)
        self.assertIsNone(tr.observe(state(reroll_slots=hovering),0))
        self.assertEqual(tr.observe(state(),.25)["remaining"],3)
        self.assertEqual(tr.observe(state(reroll_slots=hovering),.75)["remaining"],3)
        self.assertIsNone(tr.observe(state(reroll_slots=hovering),1))
        self.assertEqual(tr.observe(state(),1.1)["remaining"],3)
        self.assertIsNone(tr.observe(state(reroll_slots=(None,False,True)),1.2))
        self.assertIsNone(tr.observe(state("甲丁丙",reroll_slots=hovering),1.3))
        self.assertEqual(tr.observe(state("甲丁丙",reroll_slots=(True,False,True)),1.4)["remaining"],2)

    def test_reads_mid_round_buttons_then_updates_only_used_slots(self):
        tr = OfferTracker()
        def tick(names, buttons):
            return tr.observe(state(names,reroll_slots=buttons), 2)
        self.assertIsNone(tick("甲乙丙", (None,True,True)))
        self.assertIsNone(tick("甲乙丙", None))
        self.assertEqual(tick("甲乙丙", (True,False,True))["remaining"],2)
        self.assertIsNone(tick("丁乙丙", (True,False,True)))  # 动画中，新标题与旧按钮冲突
        current = tick("丁乙丙", (False,False,True))
        self.assertEqual(current["remaining"],1)
        self.assertEqual(tick("丁乙丙", (False,False,True)),current)
        self.assertIsNone(tick("丁乙戊", (False,False,False)))
        self.assertEqual(tr.observe(state("己庚辛", level=7), 3)["remaining"],3)
        self.assertEqual(tr.observe(state("壬癸子", new_offer=True, level=7), 4)["remaining"],3)

    def test_bonus_is_for_next_selection_only(self):
        tr = OfferTracker()
        tr.observe(state([EXTRA,"甲","乙"]), 1)
        tr.observe(state("",augments=[EXTRA]), 2)
        def tick(names, now, **kwargs):
            return tr.observe(state(names,level=7,augments=[EXTRA],**kwargs), now)
        self.assertEqual(tick("丙丁戊",3)["remaining"],6)
        self.assertEqual(tick("己丁戊",4)["remaining"],5)
        self.assertEqual(tick("庚丁戊",5,reroll_slots=(False,True,True))["remaining"],4)
        self.assertEqual(tick("辛壬癸",8,new_offer=True)["remaining"],3)
        self.assertEqual(tick("辛壬癸",9,reroll_slots=(2,0,1))["remaining"],3)
        tr.reset()
        self.assertEqual(tick("辛壬癸",10)["remaining"],3)

    def test_headliner_followed_immediately_by_an_extra_offer(self):
        tr = OfferTracker()
        self.assertEqual(tr.observe(state(), 0)["remaining"],3)
        self.assertEqual(tr.observe(state("甲丁戊",reroll_slots=(True,False,False)),.4)["remaining"],1)
        extra = tr.observe(state("己庚辛"),.7)
        self.assertEqual(extra["remaining"],3)
        self.assertIsNone(extra["stage"])
        self.assertEqual(set(extra["seen"]),set("甲乙丙丁戊己庚辛"))

    def test_back_to_back_selection_without_spending_any_reroll(self):
        tr = OfferTracker()
        tr.observe(state(),0)
        self.assertIsNone(tr.observe(state("己庚辛"),.2))
        self.assertIsNone(tr.observe(state("己庚辛"),.3))
        self.assertEqual(tr.observe(state("己庚辛"),.6)["remaining"],3)
        self.assertIsNone(tr.stage)
        self.assertEqual(tr.observe(state("壬癸子",augments=["己"]),.8)["remaining"],3)

    def test_stale_cards_ambiguous_buttons_and_new_match(self):
        tr = OfferTracker()
        for buttons in ((True,True),("1",True,False),(-1,0,1),(3,0,0)):
            self.assertIsNone(tr.observe(state(reroll_slots=buttons), 0))
        tr.observe(state(gameId="first"),1)
        self.assertEqual(set(tr.observe(state("丁戊己",gameId="second"),2)["seen"]),set("丁戊己"))
        self.assertIsNone(tr.observe(state("丁戊己",golden_reroll=True), 3))
        self.assertIsNone(tr.observe(state("丁戊己"),4))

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

    def test_raw_win_threshold_is_inclusive_and_only_applies_to_the_hint(self):
        for win, allowed in ((59.99, False), (60.0, True), (60.01, True)):
            with self.subTest(win=win):
                self.target.update(win=win)
                self.target["stages"]["1"].update(win=72, pick=23)
                guide = analyze(self.s, {157:self.hero}, self.details, {}, {})
                v = make_view(self.s, [], guide, "augment")
                self.assertEqual(len(v["lines"]), 3)
                self.assertEqual("reroll" in v, allowed)
                if allowed:
                    self.assertEqual(v["reroll"]["win"], win)
                    self.assertEqual(v["reroll"]["pool"], 20)

    def test_observed_pool_filters_stage_seen_held_and_rarity(self):
        self.s.update(augments=["牌1"])
        self.s["unrolled"]["seen"] += ("牌2",)
        self.rows[6].update(available_stages=[3])
        self.rows[7].update(tier="白银")
        self.rows[8].update(stages={"1":{"n":0}})
        r = self.result()
        self.assertEqual(r["pool"], 15)
        self.assertEqual(r["remaining"], 3)
        self.assertAlmostEqual(r["chance"], 20)
        self.assertEqual(r["delta"], 11)
        self.target["pick"] = 0.01
        self.assertIsNone(self.result())
        self.target["pick"] = 76.5
        self.rows[9].update(available_stages=[])
        self.assertIsNone(self.result())

    def test_same_rules_for_every_champion_and_hud_audit_with_no_ocr_text(self):
        for cid in (157,777,11,114,13,246,901,22,17,99,9999):
            self.s["champion"] = cid
            guide = analyze(self.s, {cid:self.hero}, self.details, {}, {})
            v = make_view(self.s, [], guide, "augment")
            self.assertEqual(len(v["lines"]), 3)
            self.assertEqual(v["reroll"]["name"], self.target["name"])
            self.assertEqual(v["reroll"]["chance"], 15)
            self.assertEqual(v["reroll"]["pick"], 76.5)
            log, _ = _overlay(dict(v,visible=True), self.s["choices"])
            self.assertTrue(log["reroll"])
            self.assertNotIn(self.target["name"], str(log))
            self.assertNotIn("reroll", make_view(self.s, [], guide, "shop"))
            self.assertNotIn("reroll", make_view(dict(self.s, manual=True), [], guide, "augment"))

    def test_strong_pair_and_sample_threshold(self):
        self.s["champion"] = 901
        self.target["win"] = 53
        self.assertIsNone(self.result())
        self.target.update(win=65, n=999)
        self.assertIsNone(self.result())
        self.target["n"] = 5000
        self.assertEqual(self.result()["name"], "秘术冲拳")
        self.rows[0].update(win=73)
        self.assertIsNone(self.result())

    def test_multiple_high_win_options_and_at_least_one_draw(self):
        self.target.update(win=65.1, pick=17.99)
        self.rows[4].update(name="弹跳蜜蜂", win=70.41, pick=5.19)
        self.rows[5].update(win=65, pick=30)
        r = self.result()
        self.assertEqual({a["name"] for a in r["targets"]},{"秘术冲拳","弹跳蜜蜂"})
        self.assertAlmostEqual(r["chance"],100*(1-18*17*16/(20*19*18)))
        self.s.update(choices=["甲","弹跳蜜蜂","丙"],reroll_slots=(True,False,True))
        tr = OfferTracker()
        tr.observe(state(),0)
        self.s["unrolled"] = tr.observe(self.s,1)
        guide = analyze(self.s,{157:self.hero},self.details,{},{})
        v = make_view(self.s,[],guide,"augment")
        self.assertEqual(v["lines"][1][1],"高胜率")
        self.assertEqual([t["name"] for t in v["reroll"]["targets"]],["秘术冲拳"])
        self.assertAlmostEqual(v["reroll"]["chance"],200/19)
        self.s.update(choices=["秘术冲拳","弹跳蜜蜂","丙"],reroll_slots=(False,False,True))
        self.s["unrolled"] = tr.observe(self.s,2)
        guide = analyze(self.s,{157:self.hero},self.details,{},{})
        v = make_view(self.s,[],guide,"augment")
        self.assertNotIn("reroll",v)
        self.assertEqual([line[1] for line in v["lines"][:2]],["高胜率"]*2)

    def test_high_win_small_sample_is_flagged_not_hidden(self):
        self.target.update(win=65, n=63, pick=0)
        self.assertIsNone(self.result())
        self.target["win"] = 65.01
        self.assertEqual(self.result()["targets"][0]["n"],63)
        self.s.update(choices=["甲","乙","秘术冲拳"],unrolled=None)
        guide = analyze(self.s,{157:self.hero},self.details,{},{})
        v = make_view(self.s,[],guide,"augment")
        self.assertEqual(v["lines"][2][1],"样本少")
        self.assertNotIn("reroll",v)

    def test_many_high_win_cards_do_not_include_wrong_stage_or_seen_cards(self):
        for row in self.rows[3:]:
            row.update(win=70)
        self.s["unrolled"]["seen"] += ("牌1",)
        self.rows[5].update(available_stages=[3])
        self.s["augments"] = ["牌3"]
        r = self.result()
        self.assertEqual(len(r["targets"]),17)
        self.assertEqual(r["chance"],100)
        self.rows[8].update(available_stages=[])
        self.rows[9].update(available_stages=[])
        self.rows[10].update(available_stages=[])
        self.assertIsNone(self.result()["chance"])

    def test_pick_can_change_target_but_never_draw_odds(self):
        self.s["champion"] = 901
        self.rows[4].update(win=62.1, pick=1.)
        before = self.result()
        self.assertEqual(before["name"], self.target["name"])
        self.rows[4]["pick"] = 80
        after = self.result()
        self.assertEqual(after["name"], self.rows[4]["name"])
        for key in ("pool", "remaining", "chance"):
            self.assertEqual(after[key], before[key])

    def test_declining_opportunities_and_hit(self):
        tr = OfferTracker()
        for i, names in enumerate((["甲","乙","丙"],["牌2","乙","丙"],["牌2","牌3","丙"])):
            self.s.update(choices=names,reroll_slots=tuple(j>=i for j in range(3)))
            self.s["unrolled"] = tr.observe(self.s, i)
            r = self.result()
            self.assertEqual(r["remaining"], 3-i)
            self.assertEqual(r["pool"], 20-i)
            self.assertAlmostEqual(r["chance"],100*(3-i)/(20-i))
        self.s.update(choices=["牌2","牌3","秘术冲拳"],reroll_slots=(False,)*3)
        self.s["unrolled"] = tr.observe(self.s,3)
        self.assertIsNone(self.result())

    def test_stage_data_changes_the_target_and_prevents_bad_stage_advice(self):
        self.rows[4].update(win=62,pick=68)
        self.rows[4]["stages"]["1"].update(win=67,pick=19)
        self.target["stages"]["1"].update(win=53,pick=1)
        self.assertEqual(self.result()["name"],self.rows[4]["name"])
        for row in (self.rows[4],self.target):
            row["stages"]["1"].update(win=50)
        self.assertIsNone(self.result())

    def test_good_offer_and_locked_style_can_suppress_the_hint(self):
        self.rows[0].update(win=61.9,pick=76.4)
        self.assertIsNone(self.result())
        self.rows[0].update(win=50,pick=.5)
        self.target.update(name="尤里卡")
        self.s.update(style_key="ad",augment_relevance=.5)
        self.assertIsNone(self.result())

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
