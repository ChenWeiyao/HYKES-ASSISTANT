"""离线端到端检查任务出装、实付散件与购物浮窗。价格、配方为合成测试数据。"""
from copy import deepcopy
import unittest

from guide import analyze
from hud_view import shop_view


FALL = "艾卡西亚的陷落"
HYDRA = "终极九头蛇"
CAP = "沃格勒特的巫师帽"
NORMAL = 3153
QUESTS = {
    FALL: ((3068, 6664), 223069),
    HYDRA: ((3748, 3074, 6698), 226668),
    CAP: ((3089, 3157), 228002),
}
NAMES = {
    1036: "长剑", 1037: "十字镐", 1058: "无用大棒", 1006: "治疗宝珠",
    1028: "红水晶", 1029: "布甲", 3077: "提亚马特", 3140: "水银饰带",
    NORMAL: "破败王者之刃", 3068: "日炎圣盾", 6664: "璀璨回响",
    3748: "巨型九头蛇", 3074: "贪欲九头蛇", 6698: "亵渎九头蛇",
    3089: "灭世者的死亡之帽", 3157: "中娅沙漏",
    223069: "虚空献祭", 226668: HYDRA, 228002: CAP,
}


def item(price, *parts, final=False):
    return {"priceTotal": price, "from": list(parts), "isFinal": final,
            "acquisition": "shop", "purchasable": True}


META = {
    1036: item(350), 1037: item(875), 1058: item(1250), 1006: item(250),
    1028: item(400), 1029: item(300), 3077: item(1200, 1036, 1036),
    3140: item(2400), NORMAL: item(3000, 3140, 1036, final=True),
    3068: item(2700, 1028, 1029, final=True), 6664: item(2900, 1028, 1006, final=True),
    3748: item(3300, 3077, 1028, final=True), 3074: item(3200, 3077, 1037, final=True),
    6698: item(3100, 3077, 1036, final=True),
    3089: item(3000, 1058, 1058, final=True), 3157: item(2900, 1058, 1029, final=True),
}
for _, reward in QUESTS.values():
    META[reward] = dict(acquisition="conditional", purchasable=False, isFinal=True)


class QuestShopTests(unittest.TestCase):
    def snapshot(self, aug=None, *, bag=(), gold=0, choices=(), ordinary=True, meta=None):
        state = dict(champion=67, mayhem=True, items=list(bag), gold=gold,
                     augments=[aug] if aug else [], choices=list(choices))
        rows = [dict(ids=[NORMAL], items=[NAMES[NORMAL]], n=5000, win=56)] if ordinary else []
        details = {"aramkit": {"builds": rows}}
        meta = META if meta is None else meta
        before = deepcopy((state, details, NAMES, meta))
        g = analyze(state, {}, details, {}, NAMES, meta)
        hud = shop_view(state, g)
        self.assertEqual((state, details, NAMES, meta), before)
        self.assertEqual(hud.get("component"), g["component"])
        target = hud.get("target_id")
        if target is not None:
            self.assertEqual(hud["first_items"][0], NAMES[target])
        if g["component"]:
            self.assertEqual(g["component"]["target"], NAMES[target])
            self.assertLessEqual(g["component"]["cost"], gold)
        plan = g["quest_plan"]
        if plan:
            self.assertTrue(plan["reason"])
            self.assertEqual(plan["target_id"], target)
            self.assertEqual(plan["remaining"][0], NAMES[target])
        return g, hud

    def test_offered_quests_without_a_selection_do_not_redirect_shop(self):
        for aug in (None, "魔法飞弹", "海牛阿福的勇士"):
            with self.subTest(aug=aug):
                g, hud = self.snapshot(aug, choices=list(QUESTS), gold=350)
                self.assertIsNone(g["quest_plan"])
                self.assertEqual(hud["target_id"], NORMAL)
                self.assertEqual(hud["component"]["name"], "长剑")

    def test_selected_quests_with_and_without_prefix_work_without_build_stats(self):
        for name, (parts, _) in QUESTS.items():
            for prefix in ("", "任务："):
                with self.subTest(name=name, prefix=prefix):
                    g, hud = self.snapshot(prefix + name, gold=3500, ordinary=False)
                    self.assertIn(hud["target_id"], parts)
                    self.assertCountEqual(g["quest_plan"]["remaining"], [NAMES[i] for i in parts])
                    self.assertIsNone(g["component"])

    def test_complete_almost_finished_ordinary_item_first_when_quest_is_far(self):
        g, hud = self.snapshot(CAP, bag=[3140, 1036], gold=250)
        self.assertEqual(hud["target_id"], NORMAL)
        self.assertIsNone(g["component"])

    def test_finish_quest_when_both_quest_and_ordinary_item_are_affordable(self):
        g, hud = self.snapshot(CAP, bag=[3140, 1036, 3157, 1058, 1058], gold=500)
        self.assertEqual(hud["target_id"], 3089)
        self.assertEqual(g["quest_plan"]["remaining"], [NAMES[3089]])
        self.assertIsNone(g["component"])

    def test_each_owned_final_is_skipped_regardless_of_bag_order(self):
        for name, (parts, _) in QUESTS.items():
            for missing in parts:
                bag = [i for i in reversed(parts) if i != missing]
                with self.subTest(name=name, missing=missing):
                    g, hud = self.snapshot(name, bag=bag, gold=3500)
                    self.assertEqual(hud["target_id"], missing)
                    self.assertEqual(g["quest_plan"]["remaining"], [NAMES[missing]])

    def test_reward_or_pending_reward_resumes_normal_route(self):
        for name, (parts, reward) in QUESTS.items():
            for bag in ([reward], parts):
                with self.subTest(name=name, bag=bag):
                    g, hud = self.snapshot(name, bag=bag, gold=350)
                    self.assertIsNone(g["quest_plan"])
                    self.assertEqual(hud["target_id"], NORMAL)
                    self.assertEqual(hud["component"]["name"], "长剑")

    def test_shared_component_does_not_make_two_items_affordable(self):
        # 一把提亚马特可抵任一九头蛇的费用，合成后背包里不再有这把提亚马特。
        g, hud = self.snapshot(HYDRA, bag=[3077], gold=1900, ordinary=False)
        self.assertEqual(hud["target_id"], 6698)
        self.assertIsNone(g["component"])
        g, hud = self.snapshot(HYDRA, bag=[6698], gold=1900, ordinary=False)
        self.assertIn(hud["target_id"], (3748, 3074))
        self.assertIsNotNone(g["component"])
        self.assertNotIn(NAMES[6698], g["quest_plan"]["remaining"])

    def test_duplicate_ingredients_require_two_actual_copies(self):
        g, hud = self.snapshot(CAP, bag=[3157, 1058], gold=1250, ordinary=False)
        self.assertEqual(hud["target_id"], 3089)
        self.assertEqual(g["component"]["name"], NAMES[1058])
        self.assertEqual(g["component"]["cost"], 1250)
        g, hud = self.snapshot(CAP, bag=[3157, 1058, 1058], gold=500, ordinary=False)
        self.assertEqual(hud["target_id"], 3089)
        self.assertIsNone(g["component"])

    def test_unreliable_recipe_never_generates_a_guessed_component(self):
        for broken in ({"priceTotal": None}, {"from": [999999]}, {"from": [3089]},
                       {"acquisition": "conditional"}, {"purchasable": False}):
            with self.subTest(broken=broken):
                meta = deepcopy(META)
                meta[1058].update(broken)
                g, _ = self.snapshot(CAP, bag=[3157], gold=1250, meta=meta, ordinary=False)
                self.assertIsNone(g["component"])

    def test_full_bag_allows_only_an_upgrade_that_consumes_existing_parts(self):
        g, _ = self.snapshot(CAP, bag=[3157, 1036, 1037, 1028, 1006, 1029],
                             gold=1250, ordinary=False)
        self.assertIsNone(g["component"])
        g, hud = self.snapshot(HYDRA, bag=[3748, 6698, 1036, 1036, 1028, 1029],
                               gold=500, ordinary=False)
        self.assertEqual(hud["target_id"], 3074)
        self.assertEqual(g["component"]["name"], NAMES[3077])
        self.assertEqual(g["component"]["cost"], 500)

    def test_six_finished_items_suppress_shop(self):
        g, hud = self.snapshot(CAP, bag=[3068, 6664, 3074, 3748, 6698, NORMAL], gold=5000)
        self.assertTrue(g["full"])
        self.assertFalse(hud)
        self.assertIsNone(g["quest_plan"])


if __name__ == "__main__":
    unittest.main()
