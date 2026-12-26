"""结算复盘只使用有证据的阵容、装备与已选海克斯。"""
from copy import deepcopy
import unittest

from guide import aug_key
from match_advice import advice


def item(name, **stats):
    return dict(name=name, stats=stats, isFinal=True, acquisition="shop", purchasable=True,
                critChance=stats.get("暴击几率", 0))


META = {
    3084: item("心之钢", 生命值=900),
    3068: item("日炎圣盾", 生命值=350, 护甲=50),
    3065: item("振奋盔甲", 生命值=400, 魔法抗性=50),
    4633: item("裂隙制造者", 生命值=350, 法术强度=70),
    3143: item("兰顿之兆", 生命值=350, 护甲=75),
    3031: item("无尽之刃", 暴击几率=25),
    3036: item("多米尼克领主的致意", 暴击几率=25),
    3033: item("凡性的提醒", 暴击几率=25),
    3157: item("中娅沙漏", 法术强度=105, 护甲=50),
    3089: item("灭世者的死亡之帽", 法术强度=130),
    3135: item("虚空之杖", 法术强度=95),
    6664: item("璀璨回响", 魔法抗性=40),
    223069: dict(item("虚空献祭"), acquisition="conditional"),
}
ITEMS = {k: r["name"] for k, r in META.items()}
HEROES = {
    20: dict(name="努努和威朗普", roles=["坦克", "法师"]),
    81: dict(name="伊泽瑞尔", roles=["射手", "法师"]),
    41: dict(name="普朗克", roles=["战士"]),
    107: dict(name="雷恩加尔", roles=["刺客", "战士"]),
    18: dict(name="崔丝塔娜", roles=["射手", "刺客"]),
}
CATALOG = {
    aug_key("命运之武器"): dict(gear_rule=dict(first=True)),
    aug_key("艾卡西亚的陷落"): dict(gear_rule=dict(parts=["日炎圣盾", "璀璨回响"])),
    aug_key("钢化你心"): dict(gear_rule=dict(targets=["心之钢"], progress="心之钢目标 300 层")),
    aug_key("升级：无尽之刃"): dict(gear_rule=dict(targets=["无尽之刃"])),
    aug_key("深红钴蓝闪光"): dict(description="攻击标记目标，缩减冷却时间。"),
    aug_key("关键暴击"): dict(description="获得50%暴击几率。"),
    aug_key("尖端发明家"): dict(description="获得装备急速。"),
    aug_key("坦克引擎"): dict(description="参与击杀时叠层。阵亡时损失65%层数。"),
    aug_key("亮出你的剑"): dict(description="你现在是近战状态。获得的属性已基于攻击距离的损失而提升。"),
    aug_key("冷门强化"): dict(description="每次重生获得额外移动速度。"),
    aug_key("万用瞄准镜"): dict(description="获得75 /50攻击距离。"),
}
STATE = dict(
    phase="EndOfGame", champion=20, mayhem=True, patch="16.24",
    allies=[81], enemies=[41, 107, 18], items=[3084, 3068, 4633, 3065],
    augments=["钢化你心", "深红钴蓝闪光"], physicalDamageTaken=79963, totalDamageTaken=135248,
    enemy_builds=[dict(champion=41, items=[3031, 3089]), dict(champion=107, items=[3031, 3036]),
                  dict(champion=18, items=[3031, 3036])],
)


def report(*, details=None, meta=META, **changes):
    rows = advice(dict(STATE, **changes), HEROES, details or {}, CATALOG, ITEMS, meta)
    return "\n".join(f"{title} {body}" for title, body in rows)


class MatchAdviceTest(unittest.TestCase):
    def test_explain_nunu_without_attributing_crit_to_mixed_build_or_assuming_stacks(self):
        before = deepcopy((STATE, HEROES, META, CATALOG))
        out = report()
        self.assertEqual(len(out.splitlines()), 4)
        for term in ("努努和威朗普", "伊泽瑞尔", "雷恩加尔、崔丝塔娜", "59%", "兰顿之兆",
                     "裂隙制造者", "300 层", "无法确认实际层数", "深红钴蓝闪光"):
            self.assertIn(term, out)
        self.assertNotIn("普朗克", out)
        self.assertEqual(before, (STATE, HEROES, META, CATALOG))

    def test_flat_inventory_never_assigns_gear_to_opponents(self):
        out = report(enemy_builds=[], enemy_items=[3031, 3036] * 3, totalDamageTaken=0)
        self.assertNotIn("各有", out)
        self.assertNotIn("59%", out)

    def test_no_locked_item_swap_or_already_owned_buy(self):
        out = report(augments=["命运之武器"])
        self.assertIn("首件传说装", out)
        self.assertNotIn("把裂隙制造者换成", out)
        self.assertNotIn("考虑兰顿之兆", report(items=[3084, 3068, 3065, 3143]))
        self.assertNotIn("兰顿之兆", report(meta={**META, 3143: dict(META[3143], purchasable=False)}))

    def test_magical_threat_and_item_synergy(self):
        out = report(items=[3157, 3089], enemy_items=[3065, 6664], augments=["尖端发明家"])
        self.assertIn("虚空之杖", out)
        self.assertIn("中娅沙漏", out)
        self.assertIn("装备急速", out)
        self.assertNotIn("开团时", out)

    def test_missing_quest_equipment_not_assumed_if_reward_exists_or_inventory_partial(self):
        augments = ["任务：艾卡西亚的陷落"]
        self.assertIn("还缺璀璨回响", report(augments=augments))
        for bag in ([223069], [], [3068, 777777]):
            self.assertNotIn("还缺", report(items=bag, augments=augments))

    def test_upgrade_condition_and_crit_boundaries(self):
        self.assertIn("无尽之刃", report(augments=["升级:无尽之刃"]))
        for champion in (18, 157):
            out = report(items=[3031, 3033], augments=["关键暴击"], enemy_items=[3143, 3068], champion=champion)
            self.assertEqual("另给 50%" in out, champion == 18)
            self.assertNotIn("多米尼克", out)

    def test_triggers_include_actual_death_count_and_use_fallback_only_when_needed(self):
        out = report(augments=["坦克引擎", "亮出你的剑", "冷门强化"], deaths=6)
        self.assertIn("阵亡 6 次", out)
        self.assertIn("65%", out)
        self.assertIn("牺牲射程", out)
        self.assertNotIn("提供额外攻击距离", out)
        self.assertNotIn("冷门强化", out)
        self.assertIn("提供额外攻击距离", report(augments=["万用瞄准镜"]))
        self.assertIn("每次重生获得额外移动速度", report(augments=["冷门强化"]))

    def test_missing_style_evidence_does_not_assume_the_popular_route(self):
        details = {"aramkit": {"version": "16.24", "builds": [
            {"archetype": "ap", "ids": [3157, 3089], "n": 5000, "win": 57}]}}
        out = report(details=details)
        self.assertNotIn("偏向AP", out)
        self.assertIn("兰顿之兆", out)

    def test_jhin_balances_existing_penetration_and_crit_healing(self):
        state = dict(STATE, champion=202, items=[3036,3031,6676],
                     augments=["穿针引线","灵魂虹吸","科学狂人"])
        meta = {**META,6676:item("收集者",暴击几率=25)}
        catalog = {aug_key(name):dict(description=text) for name,text in [
            ("穿针引线","获得18%护甲穿透和法术穿透。"),
            ("灵魂虹吸","获得25%暴击几率和作用于暴击的12%生命偷取。"),
            ("科学狂人","每次重生时，体型要么变大，要么变小，获得移动速度。")]}
        rows = advice(state,HEROES,{},catalog,{**ITEMS,6676:"收集者"},meta)
        output = str(rows)
        for term in ("穿针引线","多米尼克领主的致意","灵魂虹吸","75%","25%","重生"):
            self.assertIn(term,output)
        self.assertNotIn("算进去",output)

    def test_finished_reward_replaces_task_components(self):
        output = report(augments=["艾卡西亚的陷落"],items=[223069,3084])
        self.assertIn("虚空献祭已在结算栏",output)
        self.assertNotIn("还缺",output)

    def test_no_suggestions_from_foreign_patch_or_unselected_offers(self):
        for kw in (dict(details={"aramkit": {"version": "16.23"}}), dict(variant="classic"),
                   dict(augments=[], choices=["钢化你心", "深红钴蓝闪光"])):
            out = report(**kw)
            self.assertNotIn("钢化你心", out)
            self.assertNotIn("深红钴蓝闪光", out)
        self.assertEqual(report(phase="InProgress"), "")
        self.assertEqual(advice({}, {}, {}, {}, {}, {}), [])


if __name__ == "__main__":
    unittest.main()
