"""使用小型离线样例验证公开数据解析和缺失值处理。"""

import json
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

import sources_world as world


def op_page(body="", n=100):
    heroes = [dict(key=f"hero{i}", name=f"英雄{i}", champion_id=i, rank=n + 1 - i, tier=3)
              for i in range(1, n + 1)]
    payload = json.dumps({"champions": heroes}, ensure_ascii=False, separators=(",", ":"))
    chunks = [payload[:29], payload[29:]]
    scripts = "".join(f"<script>self.__next_f.push({json.dumps([1, chunk], separators=(',', ':'))})</script>"
                      for chunk in chunks)
    return BeautifulSoup(f"<title>海克斯大乱斗 16.7 版本</title>{body}{scripts}", "lxml")


class TestOpGG(unittest.TestCase):
    @patch("sources_world.get_page")
    def test_ranking_across_chunks(self, get):
        get.return_value = op_page()
        result = world.SOURCES["opgg"].ranking()
        self.assertEqual(result["version"], "16.7")
        self.assertEqual(result["rows"][0]["id"], 100)
        self.assertEqual(result["rows"][0]["rank"], 1)
        self.assertIsNone(result["rows"][0]["win"])
        get.return_value = op_page(n=4)
        with self.assertRaises(ValueError):
            world.SOURCES["opgg"].ranking()

    @patch("sources_world.get_page")
    def test_build_and_skills(self, get):
        get.return_value = op_page("""
            <table><caption>Builds Table</caption><tbody><tr><td>
                <img src="/item/1.png?v=1" alt="甲"><img src="/item/2.png" alt="乙">
                <img src="/item/3.png" alt="丙">
            </td></tr></tbody></table>
            <table><caption>SkillOrder Table</caption><tbody><tr><td>
                <strong>Q</strong><strong>E</strong><strong>W</strong>
                <strong>W</strong><strong>Q</strong>
            </td></tr></tbody></table>
            <img src="/aram-augment/test.png" alt="测试强化">
            <img src="/aram-augment/test.png" alt="测试强化">
        """)
        result = world.SOURCES["opgg"].detail(1, "Hero1")
        self.assertEqual(result["builds"][0]["ids"], [1, 2, 3])
        self.assertIsNone(result["builds"][0]["win"])
        self.assertEqual(result["skills"][0]["order"], list("QEW"))
        self.assertEqual(result["skills"][0]["sequence"], list("WQ"))
        self.assertEqual(len(result["augments"]), 1)
        self.assertNotIn("win", result["augments"][0])
        with self.assertRaises(ValueError):
            world.SOURCES["opgg"].detail(2, "Hero1")
        with self.assertRaises(ValueError):
            world.SOURCES["opgg"].detail(1, "../example")


class TestAramKit(unittest.TestCase):
    def test_manifest_uses_latest(self):
        html = ('aramKitDataVersions:{latest:"16.7",versions:[{version:"16.6",dataPath:"data/old"},'
                '{version:"16.7",dataPath:"data/16.7-abc123",resourcePath:"resources/16.7-abc123",'
                'allMatches:123,dataDate:"2026-04-03"}]}')
        result = world._parse_patch(html)
        self.assertEqual(result.version, "16.7")
        self.assertEqual(result.resources, "resources/16.7-abc123")
        with self.assertRaises(ValueError):
            world._parse_patch(html.replace("data/16.7", "https://example.com"))

    @patch("sources_world._resource")
    @patch("sources_world._patch")
    def test_dictionary(self, current, resource):
        current.return_value = world._Patch("16.7", "data/x", "resources/x", "2026-01-01")
        resource.side_effect = [
            {92: {"name": "测试强化", "rarity": "gold", "tooltip": {
                "blocks": [{"spans": [{"text": "法术强度"}, {"text": "提升"}]}]}}},
            {0: {"name": "无鞋子"}, 10: {"name": "测试装备"}},
        ]
        item, = world.get_augments()
        self.assertEqual((item["tier"], item["description"]), ("黄金", "法术强度提升"))
        self.assertEqual(world.get_items(), {10: "测试装备"})

    @patch("sources_world._resource")
    @patch("sources_world._patch")
    def test_item_metadata(self, current, resource):
        current.return_value = world._Patch("16.7", "data/x", "resources/x", "2026-01-01")
        resource.return_value = {
            0: {"name": "无鞋子"},
            3040: {"name": "炽天使之拥", "transformFrom": "3003", "acquisition": "transform",
                   "from": ["3003"], "isFinal": True, "purchasable": False, "priceTotal": 2900,
                   "tooltip": {"blocks": []}},
            3145: {"name": "海克斯科技发电机", "from": ["1052", "1052"], "transformFrom": "invalid"},
            994403: {"name": "金铲铲", "acquisition": "conditional", "purchasable": True},
        }
        meta = world.get_item_meta()
        self.assertNotIn(0, meta)
        self.assertEqual(meta[3040], {
            "name": "炽天使之拥", "transformFrom": 3003, "acquisition": "transform",
            "from": [3003], "isFinal": True, "purchasable": False, "priceTotal": 2900,
            "stats": {}, "critChance": None, "categories": [],
        })
        self.assertEqual(meta[3145]["from"], [1052, 1052])
        self.assertIsNone(meta[3145]["transformFrom"])
        self.assertIsNone(meta[994403]["transformFrom"])
        self.assertTrue(meta[994403]["purchasable"])
        self.assertEqual(meta[994403]["acquisition"], "conditional")

    def test_augment_combo_rates_are_distinct_from_overall(self):
        entry = dict(id=1, sampleCount=2500, winRate=.75, pickRate=.203, augmentWinRate=.51)
        rows = world._augment_rows(
              {"all": [entry], "stages": {"2": [dict(entry, sampleCount=200, pickRate=.05, winRate=.65)]}},
            {1: {"name": "测试强化", "id": 1}})
        self.assertEqual(rows[0]["pick"], 20.3)
        self.assertEqual(rows[0]["stages"], {"2": {"n": 200, "pick": 5.0, "win":65.0}})
        self.assertEqual(rows[0]["win"],75.0)

    def test_route_percent_uses_all_builds(self):
        route = {"purchaseOrder": [{"id": 3}, {"id": 2}, {"id": 1}],
                 "sampleCount": 500, "pickRate": .8, "winRate": .62}
        raw = {"sampleCount": 4000, "archetypes": [{"profiles": [{"routes": [route]}]}]}
        rows = world._build_rows(raw, {i: {"name": str(i)} for i in range(1, 4)})
        self.assertEqual(rows[0]["items"], ["3", "2", "1"])
        self.assertEqual((rows[0]["win"], rows[0]["pick"]), (62, 12.5))
        self.assertIsNone(world._percent(1.01))
        self.assertIsNone(world._percent(None))


if __name__ == "__main__":
    unittest.main()
