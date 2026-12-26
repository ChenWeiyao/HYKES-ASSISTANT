import unittest

from gear_rules import task_condition
from guide import augment_options, catalog_of
from hud_view import make_view


class TaskConditions(unittest.TestCase):
    def test_incomplete_gear_is_not_complete(self):
        row = dict(name="终极九头蛇",description="获得提亚马特。任务：持有巨型九头蛇、贪欲九头蛇和亵渎九头蛇。奖励：获得终极九头蛇。")
        catalog = catalog_of([row])
        state = dict(choices=[row["name"]],items=[1,2])
        items = {1:"巨型九头蛇",2:"贪欲九头蛇",3:"亵渎九头蛇"}
        opt, = augment_options({},catalog,state,{},[],items)
        self.assertEqual(opt["reason"],"还缺亵渎九头蛇")
        self.assertEqual(task_condition(row,items.values()),"所需装备已齐")
        self.assertEqual(task_condition(row,["提亚马特"]),"需持有巨型九头蛇、贪欲九头蛇、亵渎九头蛇")

    def test_patch_values_come_from_conditions_only(self):
        cases = [
            ("任务：需求：持有【心之钢】且层数在375层或以上。奖励：层数乘以3。","心之钢叠至 375 层"),
            ("任务：参与击杀18次。奖励：获得金铲铲。","参与击杀 18 次"),
            ("任务：用【所选技能】技能命中敌方英雄10次。奖励：获得80技能急速 任务：用【所选技能】技能命中敌方英雄30次。","所选技能命中英雄，各档需 10、30 次"),
            ("任务：用【所选技能】技能命中敌方英雄50 / 250 / 700次。奖励：发射飞弹。","所选技能命中英雄，各档需 50、250、700 次"),
            ("任务：用技能狙击15个敌方英雄。狙击 - 从600码外对敌人造成伤害。奖励：造成200点伤害。","600 码外用技能命中英雄 15 次"),
            ("每秒造成0.5%伤害。任务：对敌方英雄造成1500灼烧伤害。奖励：范围提升。","对英雄造成 1500 灼烧伤害"),
            ("任务：参与击杀（随局内状态变化）次奖励：获得100金币。","参与击杀，数值看卡面"),
            ("完成任务后增加30攻击力",""),
            ("任务：奖励：100金币",""),
        ]
        for text,expected in cases:
            with self.subTest(text=text):
                self.assertEqual(task_condition(dict(description=text),["心之钢"]),expected)

    def test_tips_follow_cards_and_keep_high_win_and_low_sample_warnings(self):
        catalog = catalog_of([
            dict(name="弹跳蜜蜂",description="任务：将普攻弹跳至敌方英雄10次 奖励：每任务等级获得30攻击力"),
            dict(name="钢化你心",description="任务：持有【心之钢】且层数在300层或以上。奖励：层数乘以3。"),
            dict(name="普通强化",description="提供攻击力"),
        ])
        state = dict(choices=["普通强化","弹跳蜜蜂","钢化你心"],items=[1],ocr=True)
        details = dict(aramkit=dict(augments=[
            dict(name="钢化你心",n=83,win=66,pick=3),
            dict(name="弹跳蜜蜂",n=3600,win=70,pick=5),
        ]))
        rows = augment_options(details,catalog,state,{},[],{1:"心之钢"})
        v = make_view(state,[],dict(augments=rows),"augment")
        self.assertEqual(v["conditions"],{"钢化你心":"心之钢叠至 300 层","弹跳蜜蜂":"普攻弹跳命中英雄 10 次"})
        self.assertEqual(v["lines"][1][1:],("高胜率 · 有前置条件","5.0%","aug","70.0%"))
        self.assertEqual(v["lines"][2][1],"样本少 · 有前置条件")
        manual = make_view(dict(state,manual=True),[],dict(augments=rows),"augment")
        self.assertEqual([r[1] for r in manual["lines"][1:]],["有前置条件"]*2)
        self.assertEqual(manual["conditions"],v["conditions"])
