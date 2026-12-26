"""合成数据只验证流派、单件与浮窗的联动，不代表游戏当前版本的排行。"""

from copy import deepcopy
import unittest

import guide
from hud_view import history_view, make_view


NAMES = {
    3031: "无尽之刃", 3036: "多米尼克领主的致意", 3508: "夺萃之镰",
    3118: "残疫", 6653: "兰德里的折磨", 3089: "灭世者的死亡之帽", 3802: "遗失的章节",
    3115: "纳什之牙", 3085: "卢安娜的飓风", 3124: "鬼索的狂暴之刃",
    3153: "破败王者之刃", 6672: "海妖杀手", 3078: "三相之力", 3161: "朔极之矛",
    3072: "饮血剑", 3156: "玛莫提乌斯之噬", 3006: "狂战士胫甲",
}
META = {key: dict(isFinal=key != 3802, priceTotal=1200 if key == 3802 else 3000,
                  stats={"法术强度" if key in (3802, 3115, 3118, 6653, 3089) else "攻击力": 40},
                  critChance=25 if key in (3031, 3036, 3508, 3085) else 0)
        for key in NAMES}
META[3118]["from"] = [3802]
META[3006]["from"] = [1001]
CHOICES = ["攻速强化", "移速强化", "法强强化"]


def single(key, win=53):
    return dict(ids=[key], items=[NAMES[key]], n=2000, win=win)


def route(style, ids, win=52, later=None):
    return dict(ids=ids, items=[NAMES[k] for k in ids], n=15000, win=win,
                archetype=style, archetype_n=120000, archetype_win=win,
                later_items=[single(later)] if later else [])


def evidence(cid):
    slots = {}
    if cid == 22:
        paths = [route("crit", [3031, 3036, 3072], 55), route("ap", [3118, 6653, 3089]),
                 route("ad", [3161, 3078, 3072], 50)]
    elif cid == 17:
        paths = [route("on_hit", [3115, 3085, 3124]), route("ap", [3118, 6653, 3089], 56)]
        slots = {"1": [single(3153)], "2": [single(3118, 69), single(6672)]}
    else:
        paths = [route("crit", [3508, 3031, 3036], 55, 3072),
                 route("bruiser", [3078, 3161, 3036], 52, 3156)]
        slots = {"4": [single(3089, 70), single(3078, 65), single(3508, 62)]}
    augments = [dict(name=name, description=effect, n=30000, pick=22, win=51)
                for name, effect in zip(CHOICES, ("获得攻击速度", "获得移动速度", "获得法术强度"))]
    return {"aramkit": dict(builds=paths, slot_items=slots, augments=augments,
                            skills=[dict(order=list("QWE"), n=80000, win=56)])}


def state_for(cid, *items, **extra):
    return dict(champion=cid, phase="InProgress", items=list(items), choices=CHOICES, ocr=True,
                skills=dict(Q=1, W=1, E=1, R=0), level=4, **extra)


def analyze(state, details=None):
    cid = state["champion"]
    heroes = {cid: dict(id=cid, roles=["射手"], win=51)}
    return guide.analyze(state, heroes, details or evidence(cid), {}, NAMES, META)


class TestPlaystyle(unittest.TestCase):
    def assert_linked(self, state, key, order, choice, target):
        result = analyze(state)
        self.assertEqual(result["style"]["key"], key)
        level, aug, shop = (make_view(state, [], result, prompt) for prompt in ("level", "augment", "shop"))
        self.assertEqual((level["skill"], level["order"]), (order[0], " → ".join(order)))
        self.assertEqual([line[0] for line in aug["lines"]], CHOICES)
        self.assertEqual(aug["best"], choice)
        self.assertEqual(shop["first_items"], [NAMES[target]])
        for view in (level, aug, shop):
            self.assertEqual(view["style"], result["style"]["label"])
        self.assertEqual([(a["pick"], a["win"]) for a in result["augments"]], [(22, 51)] * 3)
        return result

    def test_ashe_ad_and_ap_change_purchase_ability_and_augment_together(self):
        self.assert_linked(state_for(22, 3031), "crit", "QWE", 0, 3036)
        self.assert_linked(state_for(22, 3118), "ap", "WEQ", 2, 6653)

    def test_ashe_poke_ad_and_ap_differ_after_maxing_w(self):
        for item, style, next_skill in ((3161, "ad", "Q"), (3118, "ap", "E")):
            with self.subTest(style=style):
                state = state_for(22, item)
                state.update(level=10, skills=dict(Q=1, W=5, E=1, R=1))
                result = analyze(state)
                self.assertEqual(result["style"]["key"], style)
                self.assertEqual(make_view(state, [], result, "level")["skill"], next_skill)

    def test_teemo_three_styles_keep_on_hit_ap_distinct_from_both_others(self):
        ad = self.assert_linked(state_for(17, 3153), "ad_hit", "EWQ", 0, 6672)
        self.assertFalse(ad["paths"])
        self.assertEqual(ad["singles"][0]["evidence"], "英雄单件")
        self.assert_linked(state_for(17, 3115), "on_hit", "EQW", 0, 3085)
        self.assert_linked(state_for(17, 3118), "ap", "QEW", 2, 6653)

    def test_teemo_full_ap_on_hit_evidence_beats_one_shared_ad_item(self):
        self.assert_linked(state_for(17, 3115, 3085), "on_hit", "EQW", 0, 3124)
        result = analyze(state_for(17, 3085, 3124, 3115))
        self.assertEqual(result["style"]["key"], "on_hit")
        self.assertEqual(result["skills"][0]["order"], list("EQW"))

    def test_teemo_manual_ad_is_only_offered_with_supported_first_item(self):
        state = state_for(17, playstyle="ad_hit")
        self.assert_linked(state, "ad_hit", "EWQ", 0, 3153)
        data = evidence(17)
        data["aramkit"]["slot_items"]["1"][0]["n"] = 249
        result = analyze(state, data)
        self.assertFalse(result["style"]["manual"])
        self.assertNotIn("ad_hit", result["style"]["options"])

    def test_recipe_then_sell_then_manual_override_and_return_to_automatic(self):
        data = evidence(22)
        original = deepcopy(data)
        state = state_for(22)
        initial = analyze(state, data)
        self.assertEqual(initial["style"]["key"], "crit")
        self.assertFalse(initial["style"]["locked"])
        self.assertEqual(len(make_view(state, [], initial, "shop")["first_items"]), 2)
        state["items"].append(3802)
        purchased = analyze(state, data)
        self.assertEqual(purchased["style"]["key"], "ap")
        self.assertTrue(purchased["style"]["locked"])
        self.assertEqual(purchased["paths"][0]["spent"], 1200)
        state["items"].clear()
        self.assertEqual(analyze(state, data)["style"], initial["style"])
        state.update(items=[3031], playstyle="ap")
        forced = self.assert_linked(state, "ap", "WEQ", 2, 3118)
        self.assertTrue(forced["style"]["manual"])
        self.assertEqual(forced["style"]["automatic"], "crit")
        state.pop("playstyle")
        self.assert_linked(state, "crit", "QWE", 0, 3036)
        self.assertNotIn("style_key", state)
        self.assertEqual(data, original)

    def test_augment_signal_before_purchase_cannot_override_gear(self):
        state = state_for(22, augments=["尤里卡"])
        self.assertEqual(analyze(state)["style"]["key"], "ap")
        state["items"] = [3031]
        self.assertEqual(analyze(state)["style"]["key"], "crit")
        state["playstyle"] = "tank"
        self.assertFalse(analyze(state)["style"]["manual"])

    def test_rule_based_skill_does_not_claim_hero_win_or_break_history(self):
        state = state_for(22, 3118)
        result = analyze(state)
        skill = result["skills"][0]
        self.assertIsNone(skill["win"])
        self.assertEqual(skill["source"], "rules")
        self.assertNotIn("胜率来自", history_view(state, result, NAMES)["footer"])

    def test_smolder_completed_trio_prefers_its_own_followup_over_other_routes(self):
        for bag, style, target in (([3036, 3508, 3031], "crit", 3072),
                                   ([3161, 3036, 3078], "bruiser", 3156)):
            with self.subTest(style=style):
                state = state_for(901, 3006, *bag)
                result = analyze(state)
                self.assertEqual(result["style"]["key"], style)
                self.assertFalse(result["paths"])
                first = result["singles"][0]
                self.assertEqual((first["target_id"], first["evidence"]), (target, "后续单件"))
                shop = make_view(state, [], result, "shop")
                self.assertEqual(shop["first_items"], [NAMES[target]])
                self.assertEqual(shop["metric"], "单件胜率")


if __name__ == "__main__":
    unittest.main()
