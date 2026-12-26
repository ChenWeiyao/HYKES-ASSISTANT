import unittest
from hud_view import make_view


class HudViewTests(unittest.TestCase):
    choices=["杀戮时间到了","缩小射线","魔法飞弹"]

    def advice(self):
        return {"augments":[dict(name=self.choices[n],pick=3+n,win=45+n,reason="测试") for n in [2,1,0]]}

    def test_three_visible_cards_keep_screen_order(self):
        v=make_view(dict(ocr=True,choices=self.choices),[],self.advice(),"augment")
        self.assertTrue(v["aligned"])
        self.assertNotIn("positions",v)
        self.assertEqual([line[0] for line in v["lines"]],self.choices)
        self.assertEqual(v["best"],2)
        self.assertEqual(v["metric"],"选取率")
        self.assertEqual(v["win_metric"],"胜率")
        self.assertEqual([(r[2],r[4]) for r in v["lines"]],[("3.0%","45.0%"),("4.0%","46.0%"),("5.0%","47.0%")])

    def test_unconfirmed_or_partial_order_never_implies_position(self):
        for patch in (dict(manual=True),dict(ocr=False)):
            v=make_view(dict(choices=self.choices,**patch),[],self.advice(),"augment")
            self.assertFalse(v["aligned"])
            self.assertEqual([row[0] for row in v["lines"]],self.choices)
            self.assertEqual(v["best"],2)
        advice=self.advice()
        advice["augments"].pop(1)
        v=make_view(dict(ocr=True,choices=self.choices[::2]),[],advice,"augment")
        self.assertFalse(v["aligned"])
        self.assertIn("2 项",v["label"])
        self.assertEqual([row[0] for row in v["lines"]],self.choices[::2])
        self.assertEqual(v["best"],1)

    def test_rare_picks_are_distinct_from_zero_and_missing(self):
        for value,display in [(0.02,"0.02%"),(0.0081,"<0.01%"),(0,"0.0%"),(None,"—")]:
            guide={"augments":[dict(name="闪光弹",pick=value,reason="测试")]}
            row,=make_view({},[],guide,"augment")["lines"]
            self.assertEqual(row[2],display)

    def test_missing_values_and_rounding(self):
        rows=[dict(name="虚幻武器",reason="普攻",pick=20.88,win=52.55),
              dict(name="参考",reason="缺少统计")]
        v=make_view({},[],{"augments":rows},"augment")
        self.assertEqual((v["lines"][0][2],v["lines"][0][4]),("20.9%","52.6%"))
        self.assertEqual((v["lines"][1][2],v["lines"][1][4]),("—","—"))

    def test_no_prompt_has_no_chrome(self):
        self.assertEqual(make_view({},[],{},""),{})
        self.assertEqual(make_view({},[],{},"select"),{})
        self.assertEqual(make_view({},[],{},"shop"),{})
        self.assertEqual(make_view({},[],{},"level"),{})
        self.assertEqual(make_view({},[],{},"augment"),{})


if __name__=="__main__":
    unittest.main()
