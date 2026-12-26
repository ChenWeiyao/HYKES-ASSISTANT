import unittest
from copy import deepcopy

from crit_plan import overflow_cost, plan_crit, retained_value
from guide import analyze
from hud_view import shop_view


NAMES = {1018: "灵巧披风", 1036: "长剑", 6670: "正午箭袋", 3031: "无尽之刃", 6673: "不朽盾弓",
         3508: "夺萃之镰", 3036: "多米尼克领主的致意", 6676: "收集者",
         3072: "饮血剑", 3161: "朔极之矛", 3032: "育恩塔尔荒野箭",
         3006: "狂战士胫甲", 3078: "三相之力", 3134: "锯齿短匕"}


def equipment(points, *ingredients, final=True):
    return {"critChance": points, "from": list(ingredients), "isFinal": final}


META = {
    1018: equipment(15, final=False), 1036: equipment(0, final=False),
    6670: equipment(20, 1036, 1018, final=False), 3134: equipment(0, 1036, 1036, final=False),
    3031: equipment(25, 1018), 3508: equipment(25, 1018), 3036: equipment(25, 6670),
    6676: equipment(25, 3134, 1018), 3072: equipment(0), 3161: equipment(0),
    3032: equipment(0), 3006: equipment(0), 3078: equipment(0), 6673: equipment(25, 6670),
}


def build(*keys, **kwargs):
    return dict(remaining=[NAMES[k] for k in keys], target_id=keys[0], **kwargs)


def plan(crit, *, paths=(), singles=(), bag=(), hero=901, signal=True, augments=()):
    state = dict(champion=hero, combat=dict(critChance=crit), items=list(bag), augments=list(augments))
    return plan_crit(state, NAMES, META, list(paths), list(singles), signal)


class CritPlanTests(unittest.TestCase):
    def test_mayhem_counts_only_new_overflow_and_keeps_shield_value(self):
        # 面板已经包括正午箭袋，合成盾弓后只有新增的五点参与转化。
        for panel, inventory, expected in ((1, [], 25), (100, [6670], 5),
                                           (.95, [], 20), (110, [1018], 10)):
            state = dict(champion=11, mayhem=True, items=inventory, combat={"critChance":panel})
            _, _, b = plan_crit(state, NAMES, META, [], [build(6673)], True)
            self.assertEqual(b["next_excess"], expected)
            self.assertAlmostEqual(b["adaptive"], expected*.75)
            self.assertIn("保命盾",b["reason"])
        state = dict(champion=11, mayhem=True, items=[], combat={"critChance":.75})
        _, _, b = plan_crit(state, NAMES, META, [build(6673,3031)], [], True)
        self.assertNotIn("adaptive",b)

    def test_no_generic_conversion_for_other_modes_missing_panel_or_special_rules(self):
        base = dict(champion=11, mayhem=True, items=[], combat={"critChance":1})
        for change in (dict(mayhem=False), dict(combat={}), dict(items=[123430]),
                       dict(champion=157), dict(champion=777), dict(champion=235)):
            state = dict(base, **change)
            _, _, b = plan_crit(state, NAMES, META, [], [build(6673)], True)
            self.assertNotIn("adaptive",b or {})

    def test_shared_pickaxe_and_anti_dive_do_not_bypass_overcap(self):
        names = {**NAMES, 1037:"十字镐",1052:"增幅典籍"}
        meta = {**META,1037:equipment(0,final=False),1052:equipment(0,final=False)}
        for key, stat, amount, price in [(1018,"暴击几率",15,600),(1036,"攻击力",10,350),
                                         (1052,"法术强度",20,400),(1037,"攻击力",25,875)]:
            meta[key] = dict(meta[key],stats={stat:amount}, priceTotal=price)
        meta[6673] = dict(equipment(25,1037,6670),priceTotal=3000)
        meta[3072] = dict(equipment(0,1037),priceTotal=3400)
        rows = [dict(ids=[i],items=[names[i]],win=54,pick=6,n=4000) for i in (6673,3072)]
        details = {"aramkit":{"builds":rows}}
        heroes = {k:dict(roles=["刺客"]) for k in (11,91,238)}
        state = dict(champion=11,mayhem=True,items=[1037],enemies=[91,238],combat={"critChance":1})
        loss = overflow_cost(state,meta)
        self.assertAlmostEqual(loss,40-.45*35)
        self.assertAlmostEqual(retained_value(6673,[6670],meta,loss),1-5*loss/3000)
        self.assertEqual(retained_value(3072,[],meta,loss),1)
        for panel, target in ((.75,6673), (1,3072), (100,3072)):
            state["combat"]["critChance"] = panel
            g = analyze(state,heroes,details,{},names,meta)
            self.assertEqual(shop_view(state,g)["target_id"], target)

    def test_keep_matching_core_history_unless_next_buy_overcaps(self):
        later = build(3072, evidence="后续单件")
        general = build(3031, evidence="英雄单件")
        _, rows, _ = plan(25, singles=[later, general])
        self.assertIs(rows[0], later)
        _, rows, _ = plan(100, singles=[build(3031, evidence="后续单件"),
                                         build(3072, evidence="英雄单件")])
        self.assertEqual(rows[0]["target_id"], 3072)

    def test_panel_already_includes_gear_augments_and_shards(self):
        for panel in (0.75, 75):
            with self.subTest(panel=panel):
                _, singles, b = plan(panel, bag=[3031], augments=["关键暴击"],
                                     singles=[build(3072), build(3508), build(6676)])
                self.assertEqual(singles[0]["target_id"], 3508)
                self.assertEqual((b["source"], b["current"], b["gap"]), ("panel", 75, 25))
                self.assertEqual((b["projected"], b["excess"], b["remaining"]), (100, 0, 0))
                self.assertIn("25%", b["reason"])
                self.assertFalse(b["shard"])

    def test_shortfall_and_uncertain_anvil_never_count_as_owned_stats(self):
        for panel in (95, 90, 85, 75):
            with self.subTest(panel=panel):
                _, singles, b = plan(panel, singles=[build(3031), build(3072)])
                self.assertIn(f"{100-panel}%", b["reason"])
                if panel >= 90:
                    self.assertEqual(singles[0]["target_id"], 3072)
                    self.assertEqual((b["projected"], b["remaining"]), (panel, 100-panel))
                    self.assertEqual((b["replaced"], b["replacement"]), ("无尽之刃", "饮血剑"))
                    self.assertTrue(b["shard"])
                    self.assertIn("遇", b["reason"])
                else:
                    self.assertEqual(singles[0]["target_id"], 3031)
                    self.assertEqual(b["excess"], panel-75)
                    self.assertFalse(b["shard"])

    def test_only_chosen_path_is_counted_and_input_is_not_mutated(self):
        raw = [build(3508, 3031, 3036), build(3508, 3161, 3031)]
        before = deepcopy(raw)
        paths, _, b = plan(50, paths=raw, singles=[build(6676), build(3072)])
        self.assertEqual(paths[0], raw[1])
        self.assertEqual((b["projected"], b["excess"]), (100, 0))
        self.assertEqual((b["replaced"], b["replacement"]), ("多米尼克领主的致意", "朔极之矛"))
        self.assertEqual(raw, before)
        self.assertEqual(plan(25, paths=raw)[0][0], raw[0])

    def test_future_shortfall_is_distinguished_from_current_gap(self):
        _, _, b = plan(45, paths=[build(3031, 3508)])
        self.assertEqual((b["current"], b["gap"], b["projected"], b["remaining"]), (45, 55, 95, 5))
        self.assertIn("成型后差5%", b["reason"])
        self.assertTrue(b["shard"])

    def test_component_credit_used_once_and_completed_fragment_is_protected(self):
        path = build(3036, 3031, parts=1)
        paths, _, b = plan(65, paths=[path, build(3161, 3031)], bag=[1018])
        self.assertIs(paths[0], path)
        self.assertEqual((b["projected"], b["remaining"]), (100, 0))
        # 中间件正午箭袋已包含披风，背包中的另一件披风不能一起扣掉。
        _, _, b = plan(95, paths=[build(3036, parts=1)], bag=[6670, 1018])
        self.assertEqual((b["projected"], b["excess"]), (100, 0))

    def test_full_crit_prefers_actual_noncrit_candidate_but_not_over_owned_parts(self):
        for panel in (1.0, 100):
            paths, singles, b = plan(panel, paths=[build(3031, 3508)],
                                     singles=[build(6676), build(3072)])
            self.assertEqual(paths, [])
            self.assertEqual(singles[0]["target_id"], 3072)
            self.assertEqual(b["replacement"], "饮血剑")
            self.assertEqual((b["gap"], b["projected"]), (0, 100))
        paths, _, b = plan(100, paths=[build(6676, parts=1)], bag=[3134], singles=[build(3072)])
        self.assertEqual(paths[0]["target_id"], 6676)
        self.assertEqual(b["excess"], 25)

    def test_existing_single_beats_unrelated_route(self):
        _, _, b = plan(60, paths=[build(3161, 3036)], singles=[build(3031, parts=1)], bag=[1018])
        self.assertEqual(b["projected"], 70)

    def test_last_slot_does_not_depend_on_a_future_roll_and_full_build_allows_anvil(self):
        bag = [3161, 3078, 3006, 3508, 6676]
        _, singles, b = plan(95, bag=bag, singles=[build(3072), build(3031)])
        self.assertEqual(singles[0]["target_id"], 3031)
        self.assertFalse(b["shard"])
        _, _, b = plan(85, bag=bag+[3072])
        self.assertTrue(b["full"] and b["shard"])
        self.assertEqual((b["remaining"], b["projected"]), (15, 85))
        self.assertIn("锻体", b["reason"])

    def test_panel_missing_unknown_or_dynamic_values_do_not_force_reordering(self):
        singles = [build(3031), build(3072)]
        for value in (None, "100", float("nan"), -1):
            _, ranked, b = plan(value, singles=singles, bag=[3508], augments=["关键暴击"])
            self.assertEqual(ranked, singles)
            self.assertEqual((b["source"], b["current"]), ("items", 25))
            self.assertFalse(b["shard"])
        self.assertIsNone(plan(None, bag=[99999])[2])
        _, _, b = plan(40, singles=[build(3032)])
        self.assertEqual(b["projected"], 40)

    def test_requires_a_clear_crit_build_and_excludes_nonstandard_passives(self):
        self.assertIsNone(plan(75, signal=False)[2])
        for hero in (22, 23, 157, 202, 235, 777):
            self.assertIsNone(plan(75, hero=hero)[2])
