"""独立、离线的来源解析测试，不随网站当日数据变化。"""

import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from sources_cn import SOURCES


def page(body="", *, version="16.10", build=""):
    return BeautifulSoup(
        f'<meta name="hexdata-build-id" content="{build}">'
        f"<h1>PATCH {version}</h1><p>数据日期 2026-05-13</p>{body}", "lxml"
    )


def board(hexdata=False):
    def row(i):
        url = f"/hero/{i}-test"
        if hexdata:
            name = "测试甲" if i == 1 else "称号（测试乙）"
            return (f'<tr><td><a href="{url}">{name}</a></td>'
                    '<td>胜率 50.1% · 样本 12,345</td><td>查看详情</td></tr>')
        return (f'<tr><td>{i}</td><td><a href="{url}"><b>测试甲</b>称号</a></td>'
                '<td>T0</td><td>坦克 / 战士</td><td>51.31%</td>'
                '<td>0.31%</td><td>3,612</td></tr>')

    return page("<table><tbody>" + "".join(row(i) for i in range(1, 104)) + "</tbody></table>",
                build="hexdata-demo" if hexdata else "")


class TestCN(unittest.TestCase):
    @patch("sources_cn.get_page")
    def test_ranking_and_catalog(self, get):
        get.side_effect = [board(), page("""
            <table><tbody><tr><td class="rarity">黄金</td>
            <td class="aug-name"><b><a href="/augment/99-a">测试强化</a></b>
            <span class="sub">测试效果。</span></td></tr></tbody></table>
        """)]
        data = SOURCES["haidou"].ranking()
        self.assertEqual(data["version"], "16.10")
        self.assertEqual(data["rows"][0], {
            "id": 1, "slug": "test", "name": "测试甲", "tier": "T0", "win": 51.31,
            "roles": ["坦克", "战士"], "pick": 0.31, "n": 3612,
        })
        self.assertEqual(data["catalog"], [
            {"id": 99, "name": "测试强化", "tier": "黄金", "description": "测试效果。"}
        ])
        self.assertTrue(data["catalog_url"].endswith("/augments"))

    @patch("sources_cn.get_page")
    def test_catalog_independent_failure(self, get):
        for failure in (OSError("offline"), page(version="16.9"), page()):
            get.side_effect = [board(), failure]
            data = SOURCES["haidou"].ranking()
            self.assertNotIn("catalog", data)
            self.assertEqual(len(data["rows"]), 103)
            self.assertIn("图鉴暂不可用", data["note"])

    @patch("sources_cn.get_page")
    def test_hexdata_ranking_and_attribution(self, get):
        get.return_value = board(hexdata=True)
        data = SOURCES["hexdata"].ranking()
        first, second = data["rows"][:2]
        self.assertEqual((first["name"], second["name"]), ("测试甲", "测试乙"))
        self.assertEqual((first["n"], first["win"], first["pick"]), (12345, 50.1, None))
        for expected in ("数据来源：Hexdata（hexdata.com.cn）", "2026-05-13", "hexdata-demo"):
            self.assertIn(expected, data["note"])
        self.assertEqual(data["url"], "https://hexdata.com.cn/heroes")

    @patch("sources_cn.get_page")
    def test_haidou_equipment_not_cost_or_zero(self, get):
        get.return_value = page("""
            <table><thead><tr><th>装备</th><th>金币</th><th>胜率</th></tr></thead>
            <tbody><tr><td><a href="/item/123">甲装备</a></td>
            <td>3,200</td><td>—</td></tr></tbody></table>
            <table><thead><tr><th>海克斯</th><th>稀有度</th><th>胜率</th></tr></thead>
            <tbody><tr><td><a href="/augment/45-test">甲强化</a></td>
            <td>棱彩</td><td>61.12%</td></tr></tbody></table>
        """)
        data = SOURCES["haidou"].detail(62, "MonkeyKing")
        get.assert_called_once_with("https://www.haidoulab.cn/hero/62-monkeyking")
        item, = data["builds"]
        self.assertEqual((item["items"], item["item_ids"]), (["甲装备"], [123]))
        self.assertIsNone(item["win"])
        self.assertIsNone(item["n"])
        aug, = data["augments"]
        self.assertEqual((aug["tier"], aug["id"]), ("棱彩", 45))
        self.assertIsNone(aug["n"])
        self.assertEqual(data["skills"], [])

    @patch("sources_cn.get_page")
    def test_hexdata_score_and_sample_are_distinct(self, get):
        get.return_value = page("""
            <table><thead><tr><th>装备</th><th>HexScore</th><th>胜率</th><th>样本</th></tr></thead>
            <tbody><tr><td><a href="/item/987654">测试装备</a></td>
            <td>89.1</td><td>57.9%</td><td>2,340</td></tr></tbody></table>
        """)
        item, = SOURCES["hexdata"].detail(1, "Annie")["builds"]
        self.assertEqual((item["win"], item["n"]), (57.9, 2340))
        self.assertEqual(item["item_ids"], [987654])

    @patch("sources_cn.get_page")
    def test_malformed_or_wrong_page_rejected(self, get):
        source = SOURCES["hexdata"]
        with self.assertRaises(ValueError):
            source.detail(62, "../other")
        get.assert_not_called()
        get.return_value = page()
        with self.assertRaises(ValueError):
            source.ranking()
        with self.assertRaises(ValueError):
            source.detail(62, "MonkeyKing")


if __name__ == "__main__":
    unittest.main()
