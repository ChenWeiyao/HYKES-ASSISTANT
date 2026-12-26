"""ARAMKit 分流、顺序与条件统计。离线样本只用来验证字段口径。"""

import json
import unittest
from unittest.mock import Mock, patch

import sources_world as world


def equipment(*ids):
    return [{"id": i} for i in ids]


def sample(n, win, pick, **data):
    return dict(sampleCount=n, winRate=win, pickRate=pick, **data)


class WorldPathsTest(unittest.TestCase):
    def setUp(self):
        self.resources = {
            "champions": {17: {"slug": "teemo"}},
            "items": {0: {"name": "无鞋子"}, **{i: {"name": f"装备{i}"} for i in range(1, 9)}},
            "augments": {10: {"name": "强化甲"}, 20: {"name": "强化乙"}},
        }
        self.version = Mock(resources="resources/test")
        self.version.metadata.side_effect = lambda url: {"url": url, "version": "16.24"}

    def detail(self, **fields):
        self.version.stats.return_value = {"champion": {"id": 17}, **fields}
        with patch.object(world, "_patch", return_value=self.version), patch.object(
                world, "_resource", side_effect=lambda path, name: self.resources[name]):
            data = world.AramKit().detail(17, "Teemo")
        self.version.stats.assert_called_once_with("champion-details/17")
        return json.loads(json.dumps(data))

    def test_archetype_set_purchase_order_and_global_build_denominators(self):
        slow = sample(200, .54, .2, purchaseOrder=equipment(1, 2, 3),
                      starters=[sample(40, .52, .2, items=equipment(6, 6, 7))],
                      boots=[sample(80, .5, .4, item={"id": 0}), sample(60, .6, .3, item={"id": 4})],
                      laterItems=[sample(160, .56, .8, item={"id": 5}), sample(90, .63, .45, item={"id": 8})])
        common = sample(750, .51, .75, purchaseOrder=equipment(1, 3, 2))
        combo = sample(1000, .515, .5, itemSet=equipment(1, 2, 3), routes=[slow, common])
        style = sample(2000, .5, .4, key="on_hit", profiles=[combo])
        data = self.detail(builds={"unfiltered": {"sampleCount": 5000, "archetypes": [style]}})
        first, row = data["builds"]
        self.assertEqual(first["ids"], [1, 3, 2])
        self.assertEqual(first["later_items"], [])
        self.assertEqual((row["archetype"], row["archetype_n"], row["archetype_win"],
                          row["archetype_pick"]), ("on_hit", 2000, 50, 40))
        self.assertEqual((row["profile_n"], row["profile_win"], row["profile_pick"]), (1000, 51.5, 50))
        self.assertEqual((row["n"], row["win"], row["route_pick"], row["pick"]), (200, 54, 20, 4))
        self.assertEqual(row["starters"][0]["ids"], [6, 6, 7])
        self.assertEqual([v["ids"] for v in row["boots"]], [[4]])
        self.assertEqual([v["items"] for v in row["later_items"]], [["装备5"], ["装备8"]])
        self.assertEqual([v["pick"] for v in row["later_items"]], [80, 45])
        self.assertEqual(row["later_items"][1]["item_ids"], [8])

    def test_hero_slot_table_and_pairs_are_not_style_specific(self):
        data = self.detail(
            items={"unfiltered": {"slots": {"4": [sample(620, .48, .12, id=5)],
                                             "6": [sample(300, .62, .08, id=5)], "7": [{"id": 2}]}},
                   "filtered": {"slots": {"4": [{"id": 1}]}}},
            skills=[sample(900, .44, .09, order="Q>W>E")],
            augments={"all": [sample(2000, .52, .05, id=10, availableStages=[1, 2])]},
            augmentCombinations=[sample(410, .58, .011, augmentIds=[10, 20]),
                                 {"augmentIds": [10, 10]}, {"augmentIds": [10, 99]}, None])
        self.assertEqual(data["builds"], [])
        self.assertEqual(list(data["slot_items"]), list("123456"))
        self.assertEqual(data["slot_items"]["4"][0], dict(items=["装备5"], ids=[5], item_ids=[5],
                                                            n=620, win=48, pick=12))
        self.assertEqual(data["slot_items"]["5"], [])
        self.assertEqual(data["slot_items"]["6"][0]["win"], 62)
        self.assertEqual(data["augment_pairs"], [dict(ids=[10, 20], names=["强化甲", "强化乙"],
                                                      n=410, win=58, pick=1.1)])
        self.assertEqual(data["skills"][0]["order"], list("QWE"))
        self.assertEqual(data["augments"][0]["available_stages"], [1, 2])

    def test_unknown_item_skips_whole_set_and_never_reuses_another_branch(self):
        routes = [{"purchaseOrder": equipment(1, 99, 3)},
                  {"purchaseOrder": equipment(2, 3, 4),
                   "starters": [{"items": equipment(6, 99)}], "boots": [None, {"item": {}}],
                   "laterItems": [None, {"item": {"id": 6}}, {"item": {"id": 99}}]}]
        data = self.detail(builds={"unfiltered": {"archetypes": [
            {"key": "ap", "profiles": [{"routes": routes}]}]}})
        row, = data["builds"]
        self.assertEqual(row["ids"], [2, 3, 4])
        self.assertIsNone(row["pick"])
        self.assertIsNone(row["archetype_win"])
        self.assertFalse(row["starters"] or row["boots"])
        later, = row["later_items"]
        self.assertEqual(later["ids"], [6])
        self.assertIsNone(later["win"])
        self.assertEqual(data["augment_pairs"], [])
        self.assertEqual(data["summoners"], [])

    def test_summoners_keep_pairs_and_skip_non_mayhem_spells(self):
        data = self.detail(summoners=[
            sample(5070267, .5067, .6808, rank=1, spells=equipment(4, 6)),
            sample(46872, .5074, .0063, rank=2, spells=equipment(4, 1)),
            {"spells": equipment(7, 14)}, {"spells": equipment(13, 32)}, {"spells": equipment(21, 6)},
            {"spells": equipment(4, 3)}, {"spells": equipment(4, 11)}, {"spells": equipment(12, 4)},
            {"spells": equipment(4, 4)}, {"spells": equipment(4)}, {"spells": [None, {"id": 1}]}, None])
        rows = data["summoners"]
        self.assertEqual(rows[0], dict(ids=[4, 6], names=["闪现", "幽灵疾步"], rank=1,
                                       n=5070267, win=50.67, pick=68.08))
        self.assertEqual([row["names"] for row in rows[1:]], [
            ["闪现", "净化"], ["治疗术", "引燃"], ["清晰术", "标记"], ["屏障", "幽灵疾步"]])
        self.assertIsNone(rows[-1]["win"])


if __name__ == "__main__":
    unittest.main()
