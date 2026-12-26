"""用独立的同口径候选覆盖基础评分和各个实际入口。"""
import math
import unittest

import guide
from hud_view import make_view
from scoring import WIN_WEIGHT, hero_baseline, valid_rate, weighted_score


def candidate(win, pick, n=100000, **extra):
    return dict(win=win, pick=pick, n=n, **extra)


class WeightedScoringTest(unittest.TestCase):
    def test_default_and_weight_endpoints(self):
        self.assertEqual(WIN_WEIGHT, .70)
        row = candidate(56, 12, n=2500)
        win = weighted_score(row, 52, win_weight=1)
        pick = weighted_score(row, 52, win_weight=0)
        self.assertAlmostEqual(win, 50 + 25 * math.tanh(.5))
        self.assertAlmostEqual(pick, 100 * math.log(13) / math.log(101))
        self.assertAlmostEqual(weighted_score(row, 52), .7 * win + .3 * pick)

    def test_higher_win_and_pick_help_independently_without_counting_popularity_twice(self):
        score = weighted_score(candidate(50, 6))
        self.assertGreater(weighted_score(candidate(51, 6)), score)
        self.assertGreater(weighted_score(candidate(50, 7)), score)
        self.assertEqual(weighted_score(candidate(50, 6, n=250)), score)
        self.assertGreater(weighted_score(candidate(57, 3)), weighted_score(candidate(51, 22)))
        self.assertGreater(weighted_score(candidate(51, 22)), weighted_score(candidate(51.1, 3)))

    def test_small_samples_missing_and_real_zero(self):
        self.assertEqual(weighted_score(candidate(98, 30, n=249)), 0)
        self.assertLess(weighted_score(candidate(98, 1, n=250)), weighted_score(candidate(53, 6)))
        self.assertLess(weighted_score(candidate(98, 1, n=None)), weighted_score(candidate(53, 6)))
        self.assertEqual(weighted_score({}), 0)
        self.assertTrue(valid_rate(0))
        self.assertFalse(valid_rate(None))
        self.assertGreater(weighted_score(candidate(0, 0)), 0)
        for bad in (-1, 101, float("nan"), float("inf"), "53", True):
            self.assertEqual(weighted_score(candidate(bad, bad)), 0)
        self.assertEqual(weighted_score(candidate(54, 3, n=float("nan"))), 0)

    def test_same_source_baseline_and_multi_site_selection(self):
        _, heroes = guide.ranking({
            "aramkit": dict(version="1.0", rows=[candidate(51, 16, id=1), candidate(51.2, 2, id=2)]),
            "haidou": dict(version="1.0", rows=[candidate(51, 20, id=1), candidate(51.2, 3, id=2)]),
            "hexdata": dict(version="1.0", rows=[candidate(62, None, id=1), candidate(3, 100, n=20, id=2)]),
        })
        self.assertEqual(hero_baseline(heroes[1], "hexdata"), 62)
        self.assertEqual(hero_baseline(heroes[2], "hexdata"), 51.2)
        expected = sum(weighted_score(candidate(51, p)) for p in (16, 20)) / 2
        first = guide.hero_rows(heroes, {}, [2, 1])[0]
        self.assertAlmostEqual(first["score"], expected)
        self.assertEqual((first["id"], first["win"]), (1, 51))
        self.assertEqual(guide.hero_rows(heroes, {})[0]["id"], 2)

    def test_tradeoff_preserves_card_positions_and_raw_values(self):
        cards = [candidate(47.81, 5.43, 306220, name="万用瞄准镜"),
                 candidate(50.20, 5.33, 300508, name="渴血"),
                 candidate(50.37, .48, 26914, name="由心及物")]
        state = dict(ocr=True, choices=[c["name"] for c in cards])
        def compare(rows):
            return guide.augment_options({"aramkit": dict(augments=rows)}, {}, state, {"win":50.11}, [], {})
        result = compare(cards)
        self.assertEqual(result[0]["name"], "渴血")
        self.assertEqual(result[0]["score"], compare(cards[1:])[0]["score"])
        view = make_view(state, [], {"augments":result}, "augment")
        self.assertEqual([r[0] for r in view["lines"]], state["choices"])
        self.assertEqual(view["best"], 1)
        self.assertEqual(view["lines"][1][2:], ("5.3%", "aug", "50.2%"))

    def test_spell_order_and_skill_order_use_both_rates(self):
        spells = [candidate(51, 21, ids=[4, 32], names=["闪现", "标记"], rank=1),
                  candidate(56, 8, ids=[4, 6], names=["闪现", "幽灵疾步"], rank=2)]
        skills = [candidate(54.1, 1, order=list("WEQ")), candidate(54, 30, order=list("QEW"))]
        state = dict(champion=14, phase="ChampSelect", spells=[6, 4])
        data = {"aramkit": dict(summoners=spells, skills=skills)}
        self.assertTrue(guide.summoner_pair(state, data)["equipped"])
        self.assertEqual(guide.skill_options(data, {}, state)[0]["order"], list("QEW"))

    def test_crit_cap_on_special_heroes_is_not_a_missing_stat(self):
        card = candidate(55, 15, name="关键暴击", description="获得25%暴击几率")
        data = {"aramkit": {"augments": [card]}}
        for hero in (22, 157, 202):
            for crit in (1, 100, None):
                state = dict(champion=hero, style_key="crit", combat=dict(critChance=crit))
                row, = guide.augment_options(data, {}, state, {}, [], {})
                self.assertNotEqual(row["reason"], "补暴击")
                if crit is not None:
                    self.assertEqual(row["reason"], "暴击已满")

    def test_flow_and_order_are_scored_separately_and_respect_purchases(self):
        names = {i:str(i) for i in range(1, 10)}
        def build(ids, family, fw, fp, win, pick):
            return candidate(win, pick, items=[names[i] for i in ids], ids=ids,
                             archetype=family, archetype_win=fw, archetype_pick=fp, archetype_n=500000)
        rows = [build([1,2,3], "ad", 52.1, 6, 56, 2),
                build([4,5,6], "ap", 52, 75, 54, 1), build([7,8,9], "ap", 52, 75, 53.9, 14)]
        def check(items, **kw):
            s = dict(champion=1, items=items, **kw)
            g = guide.analyze(s, {1:{"win":50}}, {"aramkit":{"builds":rows}}, {}, names)
            return g["style"]["key"], g["paths"][0]["target_id"]
        self.assertEqual(check([]), ("ap", 7))
        self.assertEqual(check([4]), ("ap", 5))
        self.assertEqual(check([1]), ("ad", 2))
        self.assertEqual(check([], playstyle="ad"), ("ad", 1))


if __name__ == "__main__":
    unittest.main()
