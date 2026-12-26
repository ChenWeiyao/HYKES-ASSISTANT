"""Offline regression tests for the scoring rules and the evidence shown to users."""

import unittest

import guide


def hero(cid, rate, roles=(), **extra):
    return {"id": cid, "name": f"英雄{cid}", "win": rate, "roles": list(roles), **extra}


class GuideTest(unittest.TestCase):
    def test_consensus_patch_median_and_low_sample_cutoff(self):
        sources = {
            "opgg": {"version": "16.24", "rows": [hero(1, None, slug="Annie")]},
            "aramkit": {"version": "16.24.1", "rows": [
                hero(1, 48.0, ["Mage"], n=250, name="安妮"),
                hero(2, 93.0, n=249),
            ]},
            "haidou": {"version": "16.24", "rows": [hero(1, 52.0, n=19500)]},
            "hexdata": {"version": "16.23", "rows": [hero(1, 91.0, n=20000)]},
        }
        patch, heroes = guide.ranking(sources)
        self.assertEqual(patch, "16.24")
        self.assertEqual(heroes[1]["win"], 50.0)
        self.assertEqual(heroes[1]["rates"], {"aramkit": 48.0, "haidou": 52.0})
        self.assertEqual(heroes[1]["roles"], ["法师"])
        self.assertEqual(heroes[1]["slug"], "Annie")
        self.assertIsNone(heroes[2]["win"])
        self.assertNotIn("hexdata", guide.compatible(sources, patch))
        self.assertEqual(guide.percent(None), "—")

    def test_latest_patch_when_counts_tied(self):
        patch, heroes = guide.ranking({
            "aramkit": {"version": "16.9", "rows": [hero(1, 52)]},
            "hexdata": {"version": "16.10", "rows": [hero(2, 48)]},
        })
        self.assertEqual((patch, list(heroes)), ("16.10", [2]))
        self.assertEqual(guide.ranking({}), ("", {}))

    def test_normalize_chinese_and_english_without_mutating_state(self):
        heroes = {1: hero(1, 51, name="安妮", title="黑暗之女", slug="Annie")}
        source = {"champion": "ANNIE", "candidates": [1, "安妮", "黑暗之女", "未知", "14"],
                  "enemies": [None, 11, 11]}
        state = guide.normalize_state(source, heroes)
        self.assertEqual(state["champion"], 1)
        self.assertEqual(state["candidates"], [1, 14])
        self.assertEqual(state["enemies"], [11])
        self.assertEqual(source["champion"], "ANNIE")

    def test_candidate_personalization_keeps_true_rate_and_team_fit(self):
        heroes = {cid: hero(cid, 51) for cid in range(1, 7)}
        heroes[4] = hero(4, 50, ["坦克"])
        heroes[6]["win"] = 54
        state = {"mastery": {4: 14000}, "recent": {4: 2}, "allies": [1, 2, 3], "champion": 5}
        rows = guide.hero_rows(heroes, state, [4, 5, 999])
        self.assertEqual([r["id"] for r in rows], [4, 5])
        self.assertEqual(rows[0]["fit"], "补前排")
        self.assertTrue(rows[0]["familiar"] and rows[1]["current"])
        self.assertEqual(rows[0]["win"], 50)
        self.assertEqual(guide.hero_rows(heroes, state)[0]["id"], 6)
        self.assertEqual(guide.hero_rows(heroes, state, []), [])

    def test_highlight_keeps_winner_current_and_familiar(self):
        heroes = {i: hero(i, 60 - 3 * i) for i in range(1, 7)}
        state = {"recent": {5: 3}, "champion": 6}
        rows = guide.hero_rows(heroes, state, list(heroes))
        shortlist = guide.highlight(rows, 3)
        self.assertEqual([row["id"] for row in shortlist], [1, 5, 6])
        self.assertEqual([row["id"] for row in guide.highlight(rows, 1)], [1])
        self.assertEqual(guide.highlight([], 3), [])

    def test_paths_account_for_owned_items_counter_and_duplicates(self):
        names = {1: "甲", 2: "兰顿之兆", 3: "乙", 4: "丙"}
        heroes = {i: hero(i, 50.0, ["射手"]) for i in (1, 2)}
        state = {"enemies": [1, 2], "items": [1]}
        counters = guide.context(state, heroes, names)
        self.assertIn("射手多", [name for name, pattern in counters])
        build = {"items": ["甲", "兰顿之兆"], "ids": [1, 2], "n": 2000, "win": 55}
        details = {"aramkit": {"builds": [
            build, dict(build), dict(build, items=["甲", "乙"], ids=[1, 3]),
            {"items": ["甲"], "n": 5000, "win": 97},
            {"items": ["丙"], "n": 1000, "win": 55},
            {"items": ["小样本"], "n": 249, "win": 100},
        ]}}
        paths, singles = guide.routes(details, state, heroes[1], names, counters)
        self.assertEqual([p["remaining"] for p in paths], [["兰顿之兆"], ["乙"]])
        self.assertEqual(paths[0]["reason"], "射手多")
        self.assertEqual([p["remaining"] for p in singles], [["丙"]])
        self.assertEqual(build["items"], ["甲", "兰顿之兆"])

    def test_skill_points_follow_level_caps_and_exceptions(self):
        data = {"aramkit": {"skills": [
            {"order": ["Q", "W", "E"], "n": 1000, "win": 50},
            {"order": ["E", "Q", "W"], "n": 32, "win": 100},
        ]}}

        def skill(level, ranks, cid=14):
            state = {"level": level, "skills": dict(zip("QWER", ranks))}
            options = guide.skill_options(data, hero(cid, 50), state)
            self.assertEqual(len(options), 1)
            return options[0]["next"]

        self.assertEqual(skill(3, (1, 1, 0, 0)), "E")
        self.assertEqual(skill(6, (3, 1, 1, 0)), "R")
        self.assertEqual(skill(6, (3, 1, 1, 1)), "")
        self.assertEqual(skill(7, (3, 1, 1, 1)), "Q")
        self.assertEqual(skill(6, (3, 1, 1, 0), cid=523), "")
        self.assertEqual(skill(8, ()), "")

    def test_augment_card_filter_evidence_and_owned_upgrade(self):
        catalog = guide.catalog_of([
            {"id": 1, "name": "升级·心之钢", "description": "升级你的心之钢"},
            {"id": 2, "name": "普通强化"},
            {"id": 3, "name": "未出现在本次卡片"},
        ])
        data = {
            "aramkit": {"augments": [
                {"name": "普通强化", "n": 800, "pick": 2.0},
                {"name": "未出现在本次卡片", "n": 20000, "pick": 85.0},
            ]},
            "hexdata": {"augments": [{"name": "普通强化", "n": 1200, "pick": 8.0}]},
        }
        state = {"choices": ["升级 心之钢", "普通强化", "普通强化", "未知"], "items": [3084]}
        rows = guide.augment_options(data, catalog, state, hero(14, 50), [], {3084: "心之钢"})
        by_name = {r["name"]: r for r in rows}
        self.assertEqual(len(rows), 2)
        self.assertEqual(by_name["升级·心之钢"]["reason"], "已有装备")
        popular = by_name["普通强化"]
        self.assertEqual((popular["pick"], popular["n"]), (2.0, 800))
        self.assertEqual(set(popular["sources"]), {"aramkit", "hexdata"})
        self.assertNotIn("win", popular)
        state = {"augments": ["普通强化"]}
        remaining = guide.augment_options(data, catalog, state, hero(14, 50), [], {})
        self.assertEqual([r["name"] for r in remaining], ["未出现在本次卡片"])

    def test_no_guidance_fabricated_for_empty_source(self):
        result = guide.analyze({}, {}, {}, {}, {})
        self.assertFalse(any(result.values()))


if __name__ == "__main__":
    unittest.main()
