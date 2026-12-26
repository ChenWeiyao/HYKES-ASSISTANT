"""装备推荐在真实购买、合成、卖出和撤销后只依据当下物品栏决定。"""
import unittest
from collections import Counter

from guide import analyze, _recipe_progress
from hud_view import shop_view


class ShopPlanTests(unittest.TestCase):
    names = {3184:"守护者战锤",1001:"鞋子",3006:"狂战士胫甲",1036:"长剑",1037:"十字镐",
             1053:"吸血鬼节杖",3134:"锯齿短匕",3153:"破败王者之刃",3124:"鬼索的狂暴之刃",
             3302:"界弓",6676:"收集者",3031:"无尽之刃",3036:"多米尼克领主的致意"}
    meta = {1036:{"priceTotal":350}, 1037:{"priceTotal":875},
            1053:{"from":[1036],"priceTotal":900},3134:{"from":[1036,1036],"priceTotal":1000},
            3006:{"from":[1001,1042,1042],"isFinal":True},
            3153:{"from":[1053,1043,1037],"isFinal":True},3124:{"isFinal":True,"from":[1052,1043,1037]},
            6676:{"from":[1037,3134,1018],"isFinal":True},3031:{"isFinal":True},3302:{"isFinal":True}}

    def build(self, ids, win):
        return dict(ids=ids,items=[self.names[i] for i in ids],n=4000,win=win)

    def plan(self, items, more=None):
        paths=[self.build([3153,3124,3302],55),self.build([6676,3031,3036],53)]
        state=dict(items=items,champion=67)
        data={"aramkit":{"builds":paths+(more or [])}}
        details=analyze(state,{},data,{},self.names,self.meta)
        return shop_view(state,details),details

    def test_starters_and_boots_are_neutral(self):
        for bag in ([],[3184,1001],[3184,3006]):
            self.assertEqual(len(self.plan(bag)[0]["lines"]),2)

    def test_live_swords_then_undo(self):
        initial=[3184,1001]
        self.assertEqual(self.plan(initial+[1036])[0]["first_items"],["破败王者之刃"])
        hud,guide=self.plan(initial+[1036,1036])
        self.assertEqual(hud["first_items"],["收集者"])
        self.assertEqual(len(guide["paths"]),2)
        self.assertEqual(guide["paths"][0]["spent"],700)
        self.assertEqual(len(self.plan(initial)[0]["lines"]),2)

    def test_more_specific_components_override_winrate_and_slot_order(self):
        for stock in ([3134],[1001,3184,3134],[3134,3184,1001]):
            self.assertEqual(self.plan(stock)[0]["first_items"],["收集者"])
        self.assertEqual(self.plan([1053])[0]["first_items"],["破败王者之刃"])

    def test_finished_core_advances_to_next_item_only(self):
        for stock,want in (([3153],"鬼索的狂暴之刃"),([6676,1001],"无尽之刃"),
                           ([3153,3124,3006],"界弓")):
            self.assertEqual(self.plan(stock)[0]["first_items"],[want])

    def test_recipe_consumes_each_piece_once(self):
        items=Counter([1036,1036,3134])
        self.assertEqual(_recipe_progress(6676,items,self.meta),(1000,1))
        self.assertEqual(_recipe_progress(3153,items,self.meta),(350,1))
        self.assertEqual(items,Counter([1036,1036,3134]))
        self.assertEqual(_recipe_progress(6676,Counter([1036]),self.meta),(350,1))

    def test_singles_after_three_cores_also_show_one(self):
        hud,_=self.plan([3153,3124,3302],[self.build([6676],53),self.build([3031],52)])
        self.assertEqual(hud["first_items"],["收集者"])
        self.assertEqual(hud["metric"],"单件胜率")

    def test_cycle_in_incomplete_metadata(self):
        self.assertEqual(_recipe_progress(1,Counter(),{1:{"from":[2]},2:{"from":[1]}}),(0,0))
