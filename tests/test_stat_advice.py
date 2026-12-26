"""从属性卡的模拟识别结果到推荐、浮窗和脱敏记录。"""
from queue import SimpleQueue
import unittest
from unittest.mock import Mock, patch

from audit import _overlay
from guide import analyze
from hud_view import make_view
from monitor import Monitor, _possible_anvil, rehearsal
from ocr import Scanner
from prompts import PromptGate
from stat_advice import stat_options

LIVE = dict(champion=350, phase="InProgress", live=True, mayhem=True, time=950, level=18)
CARDS = [dict(name="法术强度",value=15), dict(name="技能急速",value=11), dict(name="攻击力",value=11)]


def chosen(hero, cards, counters=(), **state):
    rows = stat_options(dict(stat_cards=cards, **state), dict(roles=[hero]), counters)
    return max(rows, key=lambda r:r["score"])["name"]


class StatAdviceTest(unittest.TestCase):
    def test_adapts_to_champion_actual_build_and_enemy(self):
        self.assertEqual(chosen("射手", CARDS), "攻击力")
        self.assertEqual(chosen("法师", CARDS), "法术强度")
        self.assertEqual(chosen("射手", CARDS, combat=dict(abilityPower=405,attackDamage=95)), "法术强度")
        self.assertEqual(chosen("法师", CARDS, items=[3031]), "攻击力")
        defenses = [dict(name=s) for s in ("护甲","魔法抗性","生命值")]
        self.assertEqual(chosen("坦克", defenses, ["射手多"]), "护甲")
        self.assertEqual(chosen("坦克", defenses, ["法师多"]), "魔法抗性")
        self.assertEqual(chosen("坦克", defenses), "生命值")
        cards = [dict(name=s) for s in ("护甲","治疗与护盾强度","技能急速")]
        self.assertEqual(chosen("辅助", cards, ["射手多"], champion=350), "治疗与护盾强度")
        self.assertEqual(chosen("法师", cards, items=[6617]), "治疗与护盾强度")

    def test_crit_damage_is_different_from_full_crit_chance(self):
        cards = [dict(name=s) for s in ("暴击几率","暴击伤害","技能急速")]
        for crit in (1.0, 100):
            self.assertEqual(chosen("射手", cards, combat=dict(critChance=crit)), "暴击伤害")

    def test_roll_size_changes_priority_and_dual_units_not_fabricated(self):
        self.assertEqual(chosen("射手", [CARDS[0],dict(name="技能急速",value=35),dict(name="攻击力",value=3)]),
                         "技能急速")
        cards = [dict(name="迅捷",components=[dict(name="攻击速度",value=10,percent=True),
                                              dict(name="技能急速",value=8)]),
                 dict(name="移动速度",components=[dict(name="移动速度",value=15,percent=True),
                                                 dict(name="体型",value=-10,percent=True)]),
                 dict(name="两个随机碎片")]
        state = dict(LIVE, stat_cards=cards)
        guide = analyze(state, {}, {}, {}, {})
        view = make_view(state, [], guide, "stats")
        self.assertEqual([l[2] for l in view["lines"]], ["+10% / +8","+15% / -10%","—"])
        self.assertNotIn("胜率", str(view))
        self.assertNotIn("收录", str(view))

    def test_no_inference_from_spending_or_two_titles(self):
        before = dict(LIVE, gold=1000, items=[1])
        after = dict(before, gold=270, stat_cards=CARDS[:2])
        self.assertTrue(_possible_anvil(before, after))
        self.assertFalse(_possible_anvil(before, dict(after, items=[1,2])))
        self.assertFalse(_possible_anvil(before, dict(after, gold=600)))
        self.assertFalse(_possible_anvil(None, after))
        guide = analyze(after, {}, {}, {}, {})
        self.assertEqual(PromptGate().update(after, guide, 30), "")
        self.assertEqual(make_view(after, [], guide, "stats"), {})

    def test_priority_full_inventory_and_return_to_shop(self):
        gate = PromptGate()
        state = dict(LIVE, shop_open=True, stat_cards=CARDS)
        guide = analyze(state, {}, {}, {}, {})
        guide["paths"] = [{"remaining":["测试装备"]}]
        self.assertEqual(gate.update(state, guide, 1), "stats")
        self.assertEqual(gate.update(state, dict(guide,full=True), 2), "stats")
        self.assertEqual(gate.update(dict(state,ocr_blocked=True), guide, 3), "")
        self.assertEqual(gate.update(dict(state,stat_cards=[]), guide, 4), "shop")
        self.assertEqual(gate.update(dict(state,stat_cards=[],shop_open=False), guide, 5), "")
        self.assertEqual(gate.update(dict(state,phase="Lobby"), guide, 6), "")
        self.assertEqual(gate.update(dict(state,mayhem=False), guide, 7), "")

    @patch("ocr.os.name", "nt")
    def test_ocr_to_gate_to_view_and_expiry(self):
        tokens = ("310,80,72,15,法术强度碎片\t610,80,60,15,技能急速碎片\t897,80,86,15,攻击力碎片\t"
                  "310,122,72,10,+15法术强度\t610,122,60,10,+11技能急速\t897,122,86,10,+11攻击力")
        scanner = Scanner()
        with patch.object(scanner, "_read", side_effect=[tokens,"",""]):
            self.assertEqual(scanner.probe([],cards_first=True), ([], False))
            self.assertEqual([s["name"] for s in scanner.stat_cards],[s["name"] for s in CARDS])
            m = Monitor.__new__(Monitor)
            m.latest, m.pending, m.stop = dict(LIVE), SimpleQueue(), Mock()
            m.names, m.ocr_enabled, m.found = [], True, None
            m.check_cards_until = 205
            m._wait_for_ocr = Mock(side_effect=[False, True])
            with patch("ocr.Scanner") as mock_scan, patch("monitor.time.monotonic", return_value=200):
                mock_scan.return_value.probe.return_value = ([],False)
                mock_scan.return_value.blocked = False
                mock_scan.return_value.stat_cards = scanner.stat_cards
                m._ocr()
                state = m.current()
                mock_scan.return_value.probe.assert_called_with([], cards_first=True)
            guide = analyze(state, {}, {}, {}, {})
            key = PromptGate().update(state, guide, 200)
            view = make_view(state, [], guide, key)
            self.assertEqual(key, "stats")
            self.assertEqual(view["best"], 0)
            self.assertEqual([row[2] for row in view["lines"]], ["+15","+11","+11"])
            evidence, _ = _overlay(dict(view,visible=True), [])
            self.assertEqual(evidence["rows"], [["stat",1],["stat",2],["stat",3]])
            self.assertNotIn("法术强度",str(evidence))
            with patch("monitor.time.monotonic", return_value=200.81):
                self.assertNotIn("stat_cards",m.current())
            scanner.probe([])
            self.assertEqual(scanner.stat_cards, [])

    def test_new_rehearsal_does_not_leak_into_live(self):
        state = rehearsal(None, {}, 4)
        view = make_view(state, [], analyze(state, {}, {}, {}, {}), "stats")
        self.assertEqual(len(view["lines"]),3)
        self.assertTrue(view["demo"])
        self.assertNotIn("stat_cards",rehearsal(None, {}, 5))
        self.assertEqual(PromptGate().update(state, {}, 10), "")
