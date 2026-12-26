import unittest
from copy import deepcopy

from component_plan import recommend_component
from guide import analyze, normalize_state, routes
from hud_view import make_view
from league import _in_game


def item(price, *parts, final=False):
    return dict(priceTotal=price, acquisition="shop", purchasable=True,
                isFinal=final, **{"from": list(parts)})


class ComponentPlanTests(unittest.TestCase):
    # 取自商店字典，测试不依赖本地缓存或联网。
    names = {
        1001: "鞋子", 1018: "灵巧披风", 1036: "长剑", 1037: "十字镐",
        1042: "短剑", 1043: "反曲之弓", 1053: "吸血鬼节杖", 3006: "狂战士胫甲",
        3035: "最后的轻语", 3036: "多米尼克领主的致意", 3134: "锯齿短匕",
        3153: "破败王者之刃", 6670: "正午箭袋", 6676: "收集者",
        3042: "魔切", 3004: "魔宗",
    }
    meta = {
        1001: item(300), 1018: item(600), 1036: item(350), 1037: item(875),
        1042: item(250), 1043: item(700, 1042), 1053: item(900, 1036),
        3006: item(1100, 1001, 1042, 1042, final=True),
        3035: item(1450, 1036, 1036), 3036: item(3300, 3035, 6670, final=True),
        3134: item(1000, 1036, 1036), 3153: item(3200, 1053, 1043, 1037, final=True),
        6670: item(1300, 1036, 1018), 6676: item(3000, 1037, 3134, 1018, final=True),
        3042: dict(transformFrom=3004, isFinal=True, purchasable=False),
    }

    def pick(self, target, bag, gold, meta=None):
        build = dict(remaining=[self.names[target]], target_id=target)
        return recommend_component(build, dict(items=bag, gold=gold), self.names,
                                   self.meta if meta is None else meta)

    def shop_snapshot(self, builds, slots, gold):
        # 使用本地构造的对局响应，饰品格及对手的长剑不应计入自己的合成树。
        payload = {
            "gameData": {"gameMode": "KIWI", "gameTime": 135},
            "activePlayer": {"riotId": "fixture#1", "currentGold": gold, "level": 6},
            "allPlayers": [
                dict(riotId="fixture#2", team="CHAOS", items=[dict(slot=0, itemID=1036)]),
                dict(riotId="fixture#1", team="ORDER", championId=67,
                     items=[dict(slot=i, itemID=k) for i, k in slots] + [dict(slot=6, itemID=1036)]),
            ],
        }
        state = normalize_state(_in_game(payload, {}), {})
        self.assertEqual(state["gold"], int(gold))
        self.assertEqual(state["items"], [k for i, k in slots])
        rows = [dict(ids=ids, items=[self.names[k] for k in ids], n=4000, win=win)
                for ids, win in builds]
        guide = analyze(state, {}, {"aramkit": {"builds": rows}}, {}, self.names, self.meta)
        view = make_view(state, [], guide, "shop")
        self.assertEqual(view["component"], guide["component"])
        return view

    def test_shop_follows_committed_route_when_gold_and_inventory_change(self):
        builds = [([3153, 3036], 55), ([6676, 3036], 53)]
        swords = [(0, 1036), (5, 1036)]
        short = self.shop_snapshot(builds, swords, 299.9)
        self.assertEqual(short["first_items"], ["收集者"])
        self.assertIsNone(short["component"])
        ready = self.shop_snapshot(builds, swords, 300)
        self.assertEqual(len(ready["lines"]), 1)
        self.assertEqual(ready["component"], dict(
            name="锯齿短匕", cost=300, target="收集者", reason="合成已有散件"))
        combined = self.shop_snapshot(builds, [(2, 3134)], 600)
        self.assertEqual(combined["component"]["name"], "灵巧披风")
        undone = self.shop_snapshot(builds, [(5, 1036)], 550)
        self.assertEqual(undone["first_items"], ["破败王者之刃"])
        self.assertEqual(undone["component"]["name"], "吸血鬼节杖")

    def test_shop_single_with_owned_parts_beats_unrelated_route_until_affordable(self):
        builds = [([6676, 3036], 60), ([3153], 51)]
        bag = [(4, 1053)]
        view = self.shop_snapshot(builds, bag, 700)
        self.assertEqual(view["metric"], "单件胜率")
        self.assertEqual(view["first_items"], ["破败王者之刃"])
        self.assertEqual(view["component"]["name"], "反曲之弓")
        ready = self.shop_snapshot(builds, bag, 2300)
        self.assertEqual(ready["first_items"], ["破败王者之刃"])
        self.assertIsNone(ready["component"])

    def test_finish_or_convert_owned_piece_before_an_expensive_fresh_purchase(self):
        self.assertEqual(self.pick(3153, [1036], 880), dict(
            name="吸血鬼节杖", cost=550, target="破败王者之刃", reason="合成已有散件"))
        self.assertEqual(self.pick(3153, [1036], 549)["name"], "短剑")
        self.assertIsNone(self.pick(3153, [1036], 2850))
        self.assertIsNone(self.pick(3153, [], 3200))

    def test_start_with_affordable_piece_and_stop_when_no_upgrade_is_possible(self):
        self.assertEqual(self.pick(3153, [], 875), dict(
            name="十字镐", cost=875, target="破败王者之刃", reason="成装配件"))
        self.assertEqual(self.pick(3153, [], 250)["name"], "短剑")
        self.assertIsNone(self.pick(3153, [], 249))
        self.assertIsNone(self.pick(3153, [1053, 1043, 1037], 724))

    def test_duplicate_ingredients_use_distinct_copies_and_do_not_rebuy(self):
        self.assertEqual(self.pick(6676, [1036], 350)["name"], "长剑")
        self.assertIsNone(self.pick(6676, [1036], 300))
        self.assertEqual(self.pick(6676, [1036, 1036], 300)["cost"], 300)
        self.assertIsNone(self.pick(6676, [3134], 350))
        self.assertIsNone(self.pick(6676, [3134, 1037, 1018], 524))

    def test_shared_sword_can_upgrade_either_branch_but_counts_once_for_target(self):
        # 同一把长剑能抵扣最后的轻语或正午箭袋。当前只够买后者。
        bag = [1036]
        self.assertEqual(self.pick(3036, bag, 950)["name"], "正午箭袋")
        self.assertEqual(self.pick(3036, bag, 1100)["name"], "最后的轻语")
        self.assertIsNotNone(self.pick(3036, bag, 2949))
        self.assertIsNone(self.pick(3036, bag, 2950))
        self.assertEqual(bag, [1036])

    def test_full_inventory_requires_a_combine(self):
        bag = [1036, 1001, 1043, 7777, 8888, 9999]
        self.assertIsNone(self.pick(3153, bag, 500))
        self.assertEqual(self.pick(3153, bag, 875)["name"], "吸血鬼节杖")
        self.assertEqual(self.pick(6676, [1036] * 2 + bag[2:], 300)["name"], "锯齿短匕")

    def test_follow_route_after_transformation_and_do_not_change_input(self):
        data = {"aramkit": {"builds": [dict(
            ids=[3004, 3153, 6676], items=["魔宗", "破败王者之刃", "收集者"], n=1000)]}}
        state = dict(items=[3042, 1036], gold=550)
        before = deepcopy((data, state, self.meta))
        paths, _ = routes(data, state, {}, self.names, [], self.meta)
        self.assertEqual(paths[0]["target_id"], 3153)
        result = recommend_component(paths[0], state, self.names, self.meta)
        self.assertEqual(result["target"], "破败王者之刃")
        self.assertEqual(result["name"], "吸血鬼节杖")
        self.assertEqual((data, state, self.meta), before)

    def test_skip_uncertain_prices_restricted_items_and_cyclic_recipes(self):
        for patch in (dict(priceTotal=None), dict(priceTotal=0), dict(acquisition="conditional"),
                      dict(purchasable=False), {"from": [999999]}, {"from": [3153]}):
            with self.subTest(patch=patch):
                meta = deepcopy(self.meta)
                meta[1053].update(patch)
                self.assertIsNone(self.pick(3153, [], 950, meta))
        self.assertIsNone(self.pick(3153, [], None))
        self.assertIsNone(self.pick(3153, [3153], 900))
        self.assertIsNone(self.pick(3006, [3006], 600))


if __name__ == "__main__":
    unittest.main()
