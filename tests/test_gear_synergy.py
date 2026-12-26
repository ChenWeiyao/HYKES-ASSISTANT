"""离线测试，仅含与本次断言有关的 16.24 商店固定属性。"""
from copy import deepcopy
import unittest

from gear_synergy import SYNERGIES, gear_bonus
from guide import routes


def item(name, *tags, **stats):
    return dict(name=name, stats=stats, isFinal=True, purchasable=True, acquisition="shop",
                categories=tags, critChance=stats.get("暴击几率", 0))


META = {
    1053: dict(isFinal=False, priceTotal=900),
    3003: item("大天使之杖", 最大法力值=600, 法术强度=70),
    3040: dict(transformFrom=3003, acquisition="transform", purchasable=False),
    3031: item("无尽之刃", "CriticalStrike", 攻击力=75, 暴击几率=25),
    3032: item("育恩塔尔荒野箭", "CriticalStrike", 攻击力=50, 攻击速度=45),
    3046: item("幻影之舞", "CriticalStrike", 攻击速度=65, 暴击几率=25),
    3053: item("斯特拉克的挑战护手", 生命值=400),
    3071: item("黑色切割者", "OnHit", 攻击力=45, 生命值=400),
    3083: item("狂徒铠甲", 生命值=1000),
    3089: item("灭世者的死亡之帽", 法术强度=130),
    3091: item("智慧末刃", "OnHit", 攻击速度=50, 魔法抗性=45),
    3115: item("纳什之牙", "OnHit", 攻击速度=50, 法术强度=80),
    3124: item("鬼索的狂暴之刃", "OnHit", 攻击力=30, 攻击速度=25, 法术强度=30),
    3153: dict(item("破败王者之刃", "OnHit", 攻击力=40, 攻击速度=25), **{"from": [1053]}),
    3157: item("中娅沙漏", "Active", 法术强度=105, 护甲=50),
    3504: item("炽热香炉", 基础法力回复=125, 法术强度=45),
    6653: item("兰德里的折磨", 法术强度=60, 生命值=300),
    6655: item("卢登的回声", 法术强度=100, 最大法力值=600),
    6673: item("不朽盾弓", "CriticalStrike", 攻击力=55, 暴击几率=25),
    126697: item("狂妄", "Active", 攻击力=55),
}
ZERO = (0, "")


def bonus(key, *chosen, crit=.25, **state):
    return gear_bonus(dict(augments=chosen, combat=dict(critChance=crit), **state), key, META)


class GearSynergyTests(unittest.TestCase):
    def test_explicit_selection_only(self):
        for name in ("", "尖端发明", "升级：中娅", "命运之武器", "任务：沃格勒特的巫师帽"):
            self.assertEqual(bonus(3157, name, choices=["尖端发明家"]), ZERO)
        self.assertEqual(bonus(3157, "尖端发明家", mayhem=False), ZERO)
        self.assertEqual(bonus(0, "尖端发明家"), ZERO)

    def test_only_available_final_items(self):
        self.assertEqual(bonus(3003, "由心及物", items=[3040]), ZERO)
        self.assertEqual(bonus(3003, "由心及物", items=[3003]), ZERO)
        for changes in (dict(isFinal=False), dict(purchasable=False), dict(acquisition="conditional"),
                        dict(categories=["Boots"])):
            row = dict(META[3003], **changes)
            self.assertEqual(gear_bonus({"augments": ["由心及物"]}, 3003, {3003: row}), ZERO)

    def test_cooldown_and_damage_are_independent(self):
        self.assertEqual(bonus(3157, "尖端发明家"), (3, "装备急速"))
        self.assertEqual(bonus(126697, "尖端发明家"), ZERO)
        self.assertEqual(bonus(6653, "尖端发明家"), ZERO)
        for name in ("易损", "大师铸就"):
            self.assertGreater(bonus(6653, name)[0], 0)
            self.assertEqual(bonus(3157, name), ZERO)
            self.assertEqual(bonus(3089, name), ZERO)

    def test_on_hit_direction(self):
        for name in ("虚幻武器", "双刀流", "双发快射", "台风", "小蜜蜂！！！", "双重打击"):
            self.assertEqual(bonus(3115, name), (3, "攻击特效"))
            self.assertEqual(bonus(3071, name), ZERO)
        for name in ("秘术冲拳", "注魔", "嗡嗡怪兽"):
            self.assertEqual(bonus(3124, name), (3, "追加特效"))
            self.assertEqual(bonus(3115, name), ZERO)

    def test_mana_and_mana_regeneration(self):
        for name in ("由心及物", "溢流", "翻倍时间", "注魔", "没法力，没问题"):
            self.assertEqual(bonus(6655, name)[0], 2)
            self.assertEqual(bonus(3504, name), ZERO)
        self.assertEqual(bonus(6655, "没法力，没问题", "溢流"), (2, "法力转法强"))
        self.assertEqual(bonus(6655, "没法力，没问题", "溢流", "魔法转物理")[1], "法强转攻击")

    def test_conversions_and_conflicts(self):
        self.assertEqual(bonus(3153, "物理转魔法"), (2, "攻击转法强"))
        self.assertEqual(bonus(3089, "魔法转物理"), (2, "法强转攻击"))
        self.assertEqual(bonus(3089, "物理转魔法"), ZERO)
        self.assertEqual(bonus(3153, "物理转魔法", "魔法转物理"), ZERO)
        self.assertEqual(bonus(3091, "大腕", "纯粹主义者 - 术师"), ZERO)
        self.assertEqual(bonus(3083, "溺水之赠礼", "巫妖大脑"), (2, "生命转穿甲"))
        self.assertEqual(bonus(3091, "坚不可破"), ZERO)
        self.assertEqual(bonus(3157, "秘术卫士"), ZERO)

    def test_use_panel_once_and_never_boost_overflow(self):
        original = deepcopy(META)
        for name in ("珠光护手", "珠光手镯", "灵魂虹吸", "会心治疗", "暴击律动", "双发快射"):
            for value in (.75, 75):
                self.assertEqual(bonus(3031, name, crit=value), (1, "暴击联动"))
            for value in (1, 100, .85, 95, None, float("nan")):
                self.assertEqual(bonus(6673, name, "尖端发明家", crit=value), ZERO)
        self.assertEqual(bonus(3032, "大腕", crit=.5), ZERO)
        self.assertEqual(bonus(3031, "关键暴击", crit=.5), ZERO)
        self.assertEqual(bonus(3031, "会心防御", crit=.25), (1, "暴击减伤"))
        self.assertEqual(bonus(3031, "会心防御", crit=.5), ZERO)
        self.assertEqual(META, original)

    def test_bounded_and_deterministic(self):
        selected = ["尖端发明家", "易损", "大师铸就", "溢流", "溢流"]
        self.assertEqual(bonus(6655, *selected), bonus(6655, *reversed(selected)))
        self.assertEqual(bonus(6655, *selected)[0], 3)
        for name in SYNERGIES:
            with self.subTest(name=name):
                results = [bonus(i, name) for i in META]
                self.assertTrue(any(points for points, _ in results))
                for points, reason in results:
                    self.assertTrue(0 <= points <= 4)
                    self.assertLessEqual(len(reason), 5)
                    self.assertEqual(bool(points), bool(reason))

    def test_respect_style_and_purchase_order(self):
        self.assertEqual(bonus(3153, "虚幻武器", style_key="ap", champion=17), ZERO)
        names = {k: v.get("name") for k, v in META.items()}
        builds = [dict(ids=[k], items=[names[k]], win=win, n=10000) for k, win in ((3153, 50.5), (3157, 50))]
        def order(augs, items):
            state = dict(items=items, augments=augs, champion=67, mayhem=True)
            _, single = routes({"aramkit": {"builds": builds}}, state, {}, names, [], META)
            return [(r["target_id"], r["win"]) for r in single]
        self.assertEqual(order([], []), [(3153, 50.5), (3157, 50)])
        self.assertEqual(order(["尖端发明家"], []), [(3157, 50), (3153, 50.5)])
        self.assertEqual(order(["尖端发明家"], [1053]), [(3153, 50.5), (3157, 50)])
        self.assertEqual(order(["尖端发明家"], [3157]), [(3153, 50.5)])
        builds[0]["win"] = 54
        self.assertEqual(order(["尖端发明家"], []), [(3153, 54), (3157, 50)])


if __name__ == "__main__":
    unittest.main()
