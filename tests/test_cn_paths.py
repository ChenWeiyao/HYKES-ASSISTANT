"""离线检查海斗同版英雄明细、单件语义和降级策略。"""

import json
import unittest
from unittest.mock import patch

from sources_cn import DETAIL_SCHEMA, SOURCES


def preview(url):
    return f"""
    <link rel="canonical" href="{url}">
    <script type="module" src="/assets/app.js?v=example"></script>
    <h1>PATCH 16.24</h1><p>数据日期 2026-12-23</p>
    <table><thead><tr><th>装备</th><th>胜率</th></tr></thead>
    <tbody><tr><td><a href="/item/3031">无尽之刃</a></td><td>50.32%</td></tr></tbody></table>
    <table><thead><tr><th>海克斯</th><th>稀有度</th><th>胜率</th></tr></thead>
    <tbody><tr><td><a href="/augment/1048-x">珠光护手</a></td><td>棱彩</td><td>56.89%</td></tr></tbody></table>
    """.encode()


def fixture():
    return {
        "hero": dict(id="901", slug="901-smolder", winRatePatch="16.24", winRateDate="2026-12-23"),
        "items": [
            dict(id="3006", name="狂战士胫甲", winRate=.45, winRateGames=6000,
                 completed=False, tags=["AttackSpeed", "Boots"]),
            dict(id="3031", name="无尽之刃", winRate=.503186, winRateGames=3497464,
                 completed=True, tags=["CriticalStrike", "Damage"]),
            dict(id="2526", name="耳语头环", winRate=.77, winRateGames=1300,
                 completed=False, tags=["Health"]),
            dict(id="3072", name="饮血剑", winRate=.512237, winRateGames=738834,
                 completed=True, tags=["Damage", "LifeSteal"]),
        ],
        "augments": [
            dict(id="1048", name="珠光护手", rarity="棱彩", winRate=.568879,
                 winRateGames=1066818, pickRatePct=60.51),
            dict(id="1386", name="转得我眩晕了", rarity="黄金", winRate=.489,
                 winRateGames=5965, pickRatePct=2.24),
        ],
        "build": {"core": [{"id": "3031"}, {"id": "3072"}], "boots": [{"id": "3006"}]},
        "combos": [{"augmentIds": ["1048"], "types": ["god"]}],
    }


class TestCNPaths(unittest.TestCase):
    def read(self, payload):
        url = "https://www.haidoulab.cn/hero/901-smolder"
        if isinstance(payload, dict):
            payload = json.dumps(payload).encode()
        with patch("sources_cn._fetch", side_effect=[preview(url), payload]) as fetch:
            result = SOURCES["haidou"].detail(901, "Smolder")
        self.assertEqual([c.args[0] for c in fetch.call_args_list],
                         [url, "https://www.haidoulab.cn/data/heroes/901.json"])
        self.assertEqual(result["cn_detail_schema"], DETAIL_SCHEMA)
        self.assertEqual(result["url"], url)
        return result

    def test_singles_have_samples_but_no_combined_win_or_pick(self):
        data = self.read(fixture())
        self.assertEqual(data["detail_url"], "https://www.haidoulab.cn/data/heroes/901.json")
        self.assertEqual(data["skills"], [])
        self.assertEqual([x["item_ids"] for x in data["builds"]], [[3031], [3006], [3072]])
        first, boots, last = data["builds"]
        self.assertEqual((first["n"], first["win"], first["tags"]),
                         (3497464, 50.32, ["CriticalStrike", "Damage"]))
        self.assertTrue(first["core"] and last["core"])
        self.assertFalse(boots["core"] or first["boots"])
        self.assertTrue(boots["boots"])
        self.assertEqual([(a["id"], a["win"], a["n"]) for a in data["augments"]],
                         [(1048, 56.89, 1066818), (1386, 48.9, 5965)])
        self.assertTrue(all(x["pick"] is None for x in data["augments"] + data["builds"]))

    def test_mismatched_snapshot_or_transport_failure_keeps_preview(self):
        for bad in ({"id": "22"}, {"slug": "22-ashe"}, {"winRatePatch": "16.23"},
                    {"winRateDate": "2026-12-22"}, b'{"items":', OSError("offline"), b"[]"):
            with self.subTest(bad=bad):
                payload = fixture()
                if isinstance(bad, dict):
                    payload["hero"].update(bad)
                else:
                    payload = bad
                data = self.read(payload)
                self.assertNotIn("detail_url", data)
                self.assertEqual([s["n"] for s in data["builds"] + data["augments"]], [None, None])
                self.assertEqual(data["builds"][0]["win"], 50.32)

    def test_conflicting_or_invalid_rows_cannot_supply_new_counts(self):
        payload = fixture()
        payload["items"][1]["winRate"] = .9
        payload["augments"][0]["name"] = "名称不匹配"
        item = payload["items"][3]
        for key, value in (("winRateGames", True), ("winRateGames", 0), ("winRate", 54.5),
                           ("winRate", None), ("tags", "Damage"), ("tags", [{}])):
            payload["items"].append({**item, "id": "9999", key: value})
        data = self.read(payload)
        self.assertIsNone(data["builds"][0]["n"])
        self.assertIsNone(data["augments"][0]["n"])
        self.assertEqual([s["item_ids"] for s in data["builds"]], [[3031], [3006], [3072]])

    def test_hexdata_only_loads_public_table(self):
        url = "https://hexdata.com.cn/hero/901-smolder"
        with patch("sources_cn._fetch", return_value=preview(url)) as fetch:
            result = SOURCES["hexdata"].detail(901, "Smolder")
        fetch.assert_called_once_with(url)
        self.assertEqual(result["cn_detail_schema"], DETAIL_SCHEMA)
        self.assertNotIn("detail_url", result)


if __name__ == "__main__":
    unittest.main()
