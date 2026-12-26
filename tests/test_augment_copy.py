import unittest

from guide import augment_options
from hud_view import make_view


class AugmentCopyTests(unittest.TestCase):
    def test_empty_reason_preserves_ranking_screen_order_and_rates(self):
        state = dict(ocr=True, choices=["甲", "乙", "丙"])
        data = {
            "aramkit": {"augments": [
                dict(name="甲", pick=5, win=54),
                dict(name="乙", pick=5, win=51),
            ]},
            "opgg": {"augments": [dict(name="乙", pick=6)]},
        }
        rows = augment_options(data, {"丙": dict(name="丙")}, state, {}, [], {})
        self.assertEqual([r["name"] for r in rows], ["甲", "乙", "丙"])
        self.assertEqual(rows[1]["sources"], ["aramkit", "opgg"])
        without_opgg = augment_options({"aramkit": data["aramkit"]}, {}, state, {}, [], {})
        self.assertEqual(rows[1]["score"], without_opgg[1]["score"])
        view = make_view(state, [], {"augments": rows}, "augment")
        self.assertEqual(view["best"], 0)
        self.assertEqual(view["lines"], [
            ("甲", "", "5.0%", "aug", "54.0%"),
            ("乙", "", "5.0%", "aug", "51.0%"),
            ("丙", "", "—", "aug", "—"),
        ])

    def test_synergy_and_trigger_still_explain_the_choice(self):
        catalog = {
            "甲": dict(name="甲", description="施放终极技能后获得护盾"),
            "乙": dict(name="乙", description="获得法术强度和技能急速"),
        }
        rows = augment_options({}, catalog, dict(choices=["甲", "乙"]), dict(roles=["法师"]), [], {})
        self.assertEqual({r["name"]: r["reason"] for r in rows}, {"甲": "大招触发", "乙": "技能输出"})
