import unittest

from guide import analyze, routes, skill_options, catalog_of, aug_key, hero_rows
from league import _items, _recent_full


class HistoryRegressions(unittest.TestCase):
    def test_tear_upgrades_and_conditional(self):
        items = {3003:"大天使之杖",3040:"炽天使之拥",994403:"金铲铲",223069:"虚空献祭",
                 1:"中娅沙漏",2:"日炎圣盾"}
        d={"aramkit":{"builds":[{"ids":[i],"items":[n],"n":5000} for i,n in items.items()]}}
        _,single=routes(d,{"items":[3040,223069]}, {}, items, [])
        self.assertEqual([r["items"][0] for r in single],["中娅沙漏"])
        _,single=routes(d,{}, {}, items, [])
        self.assertIn(["大天使之杖"],[r["items"] for r in single])
        self.assertNotIn(["炽天使之拥"],[r["items"] for r in single])

    def test_full_vs_components(self):
        v={"aramkit":{"builds":[{"items":["备选"],"n":1000}]}}
        meta={i:{"isFinal":True} for i in range(1,7)}
        a=analyze({"items":[1,2,3,4,5,6]}, {},v,{},{},meta)
        self.assertTrue(a["full"])
        self.assertFalse(a["singles"] or a["paths"])
        b=analyze({"items":[1,2,3,4,5,7]}, {},v,{},{},meta)
        self.assertFalse(b["full"])
        self.assertTrue(b["singles"])

    def test_quest(self):
        d=analyze({"augments":["艾卡西亚的陷落"],"items":[1]}, {},{},{},{1:"日炎圣盾"})
        self.assertEqual(d["quest"],"还需 璀璨回响")

    def test_morgana_r_sealed(self):
        state=dict(level=6,skills=dict(Q=1,W=3,E=1,R=0),augments=["回归基本功"])
        options=skill_options({"aramkit":{"skills":[{"order":["W","Q","E"]}]}},{"id":25},state)
        self.assertEqual(options[0]["next"],"Q")

    def test_official_duplicate_name(self):
        data=catalog_of([{"name":"罪恶快感","id":1322},{"name":"罪恶快感！","id":3004}])
        self.assertEqual(data[aug_key("罪恶快感!")]["id"],3004)
        self.assertEqual(data[aug_key("罪恶快感")]["id"],1322)

    def test_no_trinket_and_keep_duplicate_components(self):
        self.assertEqual(_items({"items":[{"itemID":1052},{"itemID":1052},{"itemID":220013},
                                           {"slot":6,"itemID":999}]}), [1052,1052])

    def test_short_games_are_not_preference(self):
        records=[dict(queueId=2400,gameDuration=n,participants=[dict(championId=99)]) for n in [100,201,510]]
        full=_recent_full({"games":records})
        self.assertEqual(full,{99:1})
        rows=hero_rows({99:dict(id=99,roles=[],win=51)},dict(recent_full=full,recent={99:3}),[99])
        self.assertFalse(rows[0]["familiar"])
        self.assertEqual(rows[0]["played"],3)
