"""装备强化的商店联动。仅使用固定配方和合成对局，不访问客户端、网络或个人缓存。"""
from copy import deepcopy
import unittest

from guide import analyze
from hud_view import shop_view


# 字典的最小配方快照。每行是名称、总价、配件 ID，配件重复出现时保留对应数量。
PARTS = {
    1004: ("仙女护符", 200, ()),
    1006: ("治疗宝珠", 300, ()),
    1011: ("巨人腰带", 900, (1028,)),
    1018: ("灵巧披风", 600, ()),
    1026: ("爆裂魔杖", 850, ()),
    1028: ("红水晶", 400, ()),
    1029: ("布甲", 300, ()),
    1031: ("锁子甲", 800, (1029,)),
    1033: ("抗魔斗篷", 400, ()),
    1036: ("长剑", 350, ()),
    1037: ("十字镐", 875, ()),
    1038: ("暴风之剑", 1300, ()),
    1042: ("短剑", 250, ()),
    1043: ("反曲之弓", 700, (1042,)),
    1052: ("增幅典籍", 400, ()),
    1053: ("吸血鬼节杖", 900, (1036,)),
    1058: ("无用大棒", 1200, ()),
    2019: ("钢铁印章", 1100, (1029, 1036, 1029)),
    2020: ("残暴之力", 1337, (2022, 1037)),
    2021: ("掘道钻头", 1150, (1036, 1028)),
    2022: ("荧尘", 250, ()),
    2420: ("探索者的护臂", 1600, (1052, 1029, 1052)),
    3044: ("净蚀", 1100, (1028, 1036)),
    3051: ("缚炉之斧", 1200, (1036, 1042, 1036)),
    3057: ("耀光", 900, (2022,)),
    3067: ("燃烧宝石", 800, (1028, 2022)),
    3077: ("提亚马特", 1200, (1036, 1036)),
    3113: ("以太精魂", 900, (1052,)),
    3114: ("禁忌雕像", 600, (1004,)),
    3133: ("考尔菲德的战锤", 1050, (1036, 2022, 1036)),
    3134: ("锯齿短匕", 1000, (1036, 1036)),
    3145: ("海克斯科技发电机", 1100, (1052, 1052)),
    3211: ("幽魂斗篷", 1250, (1028, 1033, 1006)),
    3801: ("晶体护腕", 800, (1028, 1006)),
    6660: ("斑比的熔渣", 900, (1028, 2022)),
}
FINALS = {
    2510: ("黄昏与黎明", 3100, (3057, 1026, 3067, 1042)),
    3031: ("无尽之刃", 3500, (1038, 1037, 1018)),
    3068: ("日炎圣盾", 2800, (6660, 1031, 1028)),
    3074: ("贪欲九头蛇", 3300, (3077, 1053, 3133)),
    3078: ("三相之力", 3333, (3057, 3044, 3051)),
    3084: ("心之钢", 3000, (1011, 3801, 1011)),
    3089: ("灭世者的死亡之帽", 3500, (1058, 1058)),
    3100: ("巫妖之祸", 2900, (3057, 3113, 1026)),
    3153: ("破败王者之刃", 3200, (1053, 1043, 1037)),
    3157: ("中娅沙漏", 3250, (1058, 2420)),
    3508: ("夺萃之镰", 3050, (3057, 3133, 1018)),
    3748: ("巨型九头蛇", 3300, (3077, 2021, 1011)),
    4646: ("风暴狂涌", 2800, (3145, 3113)),
    6333: ("死亡之舞", 3300, (2019, 1037, 3133)),
    6610: ("焚天", 3100, (2021, 3133)),
    6662: ("冰脉护手", 2900, (3057, 1028, 1031)),
    6664: ("璀璨回响", 2800, (6660, 3211)),
    6676: ("收集者", 3000, (1037, 3134, 1018)),
    6698: ("亵渎九头蛇", 2850, (3077, 2020)),
    124011: ("花晓之剑", 2350, (3114, 1052, 3067)),
}
REWARDS = {223069: "虚空献祭", 226668: "终极九头蛇", 228002: "沃格勒特的巫师帽"}
NAMES = {i: row[0] for i, row in {**PARTS, **FINALS}.items()}
NAMES.update(REWARDS)
META = {
    i: {"name": name, "priceTotal": price, "from": list(parts), "isFinal": i in FINALS,
        "acquisition": "shop", "purchasable": True, "critChance": 25 if i in (3031, 3508, 6676)
        else 15 if i == 1018 else 0}
    for i, (name, price, parts) in {**PARTS, **FINALS}.items()
}
for key in REWARDS:
    META[key] = dict(acquisition="conditional", isFinal=True, purchasable=True, priceTotal=6000)

DIRECT = {
    "升级：中娅": 3157,
    "升级：收集者": 6676,
    "升级：无尽之刃": 3031,
    "升级：花晓之剑": 124011,
    "升级：贪欲九头蛇": 3074,
    "升级：焚天": 6610,
    "升级：死亡之舞": 6333,
    "升级：风暴狂涌": 4646,
}
ALTERNATIVES = {"升级：献祭": (3068, 6664), "升级：耀光": (2510, 3078, 3100, 3508, 6662)}
UPGRADES = {**{k: (v,) for k, v in DIRECT.items()}, **ALTERNATIVES}
STEEL = "钢化你心"
NORMAL = 3153


class GearUpgradeTests(unittest.TestCase):
    def shop(self, *chosen, bag=(), gold=0, offered=()):
        state = dict(champion=67, mayhem=True, items=list(bag), gold=gold,
                     augments=list(chosen), choices=list(offered))
        details = {"aramkit": {"builds": [
            dict(ids=[NORMAL], items=[NAMES[NORMAL]], n=4000, win=56),
        ]}}
        before = deepcopy((state, details, NAMES, META))
        g = analyze(state, {}, details, {}, NAMES, META)
        hud = shop_view(state, g)
        self.assertEqual((state, details, NAMES, META), before)
        self.assertEqual(hud.get("component"), g["component"])
        plan = g["quest_plan"]
        if plan:
            self.assertEqual(plan["target_id"], hud["target_id"])
            self.assertIn(plan["target_id"], FINALS)
            self.assertEqual(plan["remaining"][0], NAMES[hud["target_id"]])
            self.assertEqual(hud["first_items"], plan["remaining"][:1])
            self.assertEqual(len(plan["remaining"]), len(set(plan["remaining"])))
            self.assertTrue(set(plan["remaining"]).isdisjoint(NAMES[i] for i in bag))
            self.assertEqual(plan["due"] + plan["credit"], FINALS[hud["target_id"]][1])
        if g["component"]:
            self.assertLessEqual(g["component"]["cost"], gold)
            self.assertEqual(g["component"]["target"], NAMES[hud["target_id"]])
        return g, hud

    def test_pending_card_alone_does_not_change_build(self):
        for name in (*UPGRADES, STEEL):
            with self.subTest(name=name):
                g, hud = self.shop(offered=[name, "魔法飞弹", "台风"])
                self.assertIsNone(g["quest_plan"])
                self.assertEqual(hud["target_id"], NORMAL)

    def test_all_ten_selected_upgrades_target_one_applicable_final(self):
        for name, options in UPGRADES.items():
            with self.subTest(name=name):
                g, hud = self.shop(name)
                self.assertIn(hud["target_id"], options)
                self.assertEqual(g["quest_plan"]["remaining"], [NAMES[hud["target_id"]]])
                self.assertEqual(g["quest_plan"]["credit"], 0)
                self.assertIsNone(g["component"])

    def test_upgrade_stops_after_any_valid_final_is_owned(self):
        for name, options in UPGRADES.items():
            for key in options:
                with self.subTest(name=name, key=key):
                    g, hud = self.shop(name, bag=[key], gold=4000)
                    self.assertIsNone(g["quest_plan"])
                    self.assertEqual(hud["target_id"], NORMAL)

    def test_sheen_alone_is_not_the_finished_spellblade_item(self):
        g, hud = self.shop("升级：耀光", bag=[3057])
        self.assertIn(hud["target_id"], ALTERNATIVES["升级：耀光"])
        self.assertEqual(g["quest_plan"]["credit"], 900)

    def test_spellblade_and_immolate_select_the_finishable_branch(self):
        for name, options in ALTERNATIVES.items():
            for key in options:
                with self.subTest(name=name, key=key):
                    _, price, ingredients = FINALS[key]
                    fee = price - sum(PARTS[i][1] for i in ingredients)
                    g, hud = self.shop(name, bag=ingredients, gold=fee)
                    self.assertEqual(hud["target_id"], key)
                    self.assertEqual(g["quest_plan"]["due"], fee)
                    self.assertIsNone(g["component"])

    def test_steel_advances_from_equipment_to_stacks(self):
        g, hud = self.shop(STEEL, bag=[1011], gold=900)
        self.assertEqual(hud["target_id"], 3084)
        self.assertEqual(g["quest_plan"]["due"], 2100)
        self.assertEqual(g["component"]["name"], NAMES[1011])
        g, hud = self.shop(STEEL, bag=[3084], gold=3000)
        self.assertIsNone(g["quest_plan"])
        self.assertEqual(hud["target_id"], NORMAL)
        self.assertIn("300", g["quest"])

    def test_gold_grant_is_not_added_to_current_balance_again(self):
        # 两把长剑还差 300 金才能合锯齿短匕。强化金币只有进入实际余额后才能花。
        for gold in (299, 300):
            with self.subTest(gold=gold):
                g, hud = self.shop("升级：收集者", bag=[1036, 1036], gold=gold)
                self.assertEqual(hud["target_id"], 6676)
                self.assertEqual(g["quest_plan"]["due"], 2300)
                if gold == 299:
                    self.assertIsNone(g["component"])
                else:
                    self.assertEqual(g["component"]["name"], NAMES[3134])
                    self.assertEqual(g["component"]["cost"], 300)

    def test_gifts_reduce_cost_only_after_they_enter_inventory(self):
        for name, gift in (("艾卡西亚的陷落", 6660), ("沃格勒特的巫师帽", 1058),
                           ("终极九头蛇", 3077)):
            for bag in ([], [gift]):
                with self.subTest(name=name, bag=bag):
                    g, hud = self.shop(name, bag=bag)
                    self.assertEqual(g["quest_plan"]["credit"], PARTS[gift][1] if bag else 0)
                    self.assertIsNone(g["component"])

    def test_combined_task_and_upgrade_prioritize_shared_final_once(self):
        for name, upgrade, target, others in (
                ("沃格勒特的巫师帽", "升级：中娅", 3157, (3089,)),
                ("终极九头蛇", "升级：贪欲九头蛇", 3074, (3748, 6698))):
            for chosen in ((name, upgrade), (upgrade, name)):
                with self.subTest(chosen=chosen):
                    g, hud = self.shop(*chosen)
                    self.assertEqual(hud["target_id"], target)
                    g, hud = self.shop(*chosen, bag=[target])
                    self.assertIn(hud["target_id"], others)
                    self.assertCountEqual(g["quest_plan"]["remaining"], [NAMES[i] for i in others])

    def test_completed_rewards_never_trigger_repurchase_of_consumed_items(self):
        for task, upgrade, reward in (
                ("沃格勒特的巫师帽", "升级：中娅", 228002),
                ("终极九头蛇", "升级：贪欲九头蛇", 226668),
                ("艾卡西亚的陷落", "升级：献祭", 223069)):
            with self.subTest(reward=reward):
                g, hud = self.shop(task, upgrade, bag=[reward], gold=5000)
                self.assertIsNone(g["quest_plan"])
                self.assertEqual(hud["target_id"], NORMAL)


if __name__ == "__main__":
    unittest.main()
