"""纯文本框模拟，不初始化扫描器或连接游戏。"""

import unittest

from ocr import _text_rows
from stat_cards import match_stat_cards


def row(*words, height=15, centers=(345, 640, 935)):
    return [(x-60, x+60, height, text) for x, text in zip(centers, words) if text]


def card(name, value=None, percent=False):
    return dict(name=name, value=value, percent=percent)


class TestStatCards(unittest.TestCase):
    headings = row("攻击力碎片", "法术强度碎片", "攻击速度碎片")

    def test_whole_word_ocr_variants_require_corroborating_titles(self):
        titles = row("治疔与护盾强度碎片","护甲穿透碎片","法术穿透碎片")
        values = row("+25％氵台疗与护盾强度","+17．5％护甲穿透","+17．5％氵去术穿透")
        self.assertEqual(match_stat_cards([titles,values]), [
            card("治疗与护盾强度",25,True),card("护甲穿透",17.5,True),card("法术穿透",17.5,True)])
        self.assertEqual(match_stat_cards([values]), [])

    def test_full_width_punctuation_and_name_after_value(self):
        numbers = row("+9攻击力。", "＋ １２．５ 法术强度", " ＋ 15 ％ 攻击速度。", height=9)
        self.assertEqual(match_stat_cards([self.headings[::-1], numbers]), [
            card("攻击力", 9), card("法术强度", 12.5), card("攻击速度", 15, True)])

    def test_short_split_symbols_survive_stats_row_grouping(self):
        tokens = ("302,80,72,15,魔法抗性碎片\t609,80,60,15,暴击碎片\t897,80,86,15,法术穿透碎片\t"
                  "309,129,5,5,+\t326,127,13,9,12\t341,127,18,9,魔抗\t"
                  "608,129,5,5,+\t619,127,10,9,12\t630,133,2,2,.\t634,127,6,9,5\t642,127,8,9,%\t"
                  "652,127,37,9,暴击几率\t901,127,18,9,10%\t928,127,39,9,法术穿透")
        self.assertEqual(match_stat_cards(list(_text_rows(tokens, stats=True))), [
            card("魔法抗性", 12), card("暴击几率", 12.5, True), card("法术穿透", 10, True)])

    def test_titles_alone_are_valid_values_are_not_inferred(self):
        headings = row("護甲碎片", "技能急速碎片", "法術穿透碎片")
        self.assertEqual(match_stat_cards([headings]), [card("护甲"), card("技能急速"), card("法术穿透")])
        self.assertEqual(match_stat_cards([headings, row("生命值+50", "技能急速+11", "1O法术穿透")]),
                         [card("护甲"), card("技能急速", 11), card("法术穿透")])

    def test_hybrid_cards_associate_by_heading_and_stat_even_on_separate_lines(self):
        titles = row("力量碎片", "迅捷碎片", "坚不可摧碎片")
        cards = match_stat_cards([titles, row("+12法术强度。", "+8%攻击速度", "+6护甲。"),
                                  row("+7攻击力", "+3.5技能急速", "+5魔抗")])
        self.assertEqual([c["name"] for c in cards], ["力量", "迅捷", "坚不可摧"])
        self.assertTrue(all(c["value"] is None and not c["percent"] for c in cards))
        self.assertEqual(cards[0]["components"], [card("攻击力", 7), card("法术强度", 12)])
        self.assertEqual(cards[1]["components"], [card("攻击速度", 8, True), card("技能急速", 3.5)])
        self.assertEqual(cards[2]["components"], [card("护甲", 6), card("魔法抗性", 5)])

    def test_random_and_signed_size_changes(self):
        titles = row("生命值与体型碎片", "移动速度碎片", "两个随机碎片")
        values = row("+12%生命值和10%体型", "+7移动速度和−10%体型", "提供2个随机属性碎片。")
        cards = match_stat_cards([titles, values])
        self.assertEqual(cards[0]["components"], [card("生命值", 12, True), card("体型", 10, True)])
        self.assertEqual(cards[1]["components"], [card("移动速度", 7), card("体型", -10, True)])
        self.assertEqual(cards[2], card("两个随机碎片"))
        for observed in ("10%体型", "．10％体型", "+10%体型"):
            incomplete = match_stat_cards([titles, row("", "5移动速度和" + observed, "")])
            self.assertEqual(incomplete[1]["components"], [card("移动速度", 5), card("体型", None, True)])

    def test_amp_requires_explicit_value_ignores_range(self):
        titles = row("碎片增幅碎片", "护甲穿透碎片", "穿甲碎片")
        cards = match_stat_cards([titles, row("+20%效能给所有其它的属性碎片 (20%至80%)", "12%护甲穿透", "+6穿甲")])
        self.assertEqual(cards, [card("碎片增幅", 20, True), card("护甲穿透", 12, True), card("穿甲", 6)])
        for text in ("20%至80%", "+20", "", "最高+80%"):
            self.assertIsNone(match_stat_cards([titles, row(text)])[0]["value"])

    def test_other_legal_names_and_partial_rows(self):
        titles = row("治疗与护盾强度碎片", "全能吸血碎片", "暴击伤害碎片")
        self.assertEqual(match_stat_cards([titles, row("+4%治疗和护盾强度", "", "+5%暴击伤害")]), [
            card("治疗与护盾强度", 4, True), card("全能吸血", None, True), card("暴击伤害", 5, True)])

    def test_reject_unrelated_or_conflicting_values(self):
        values = row("获得12攻击力", "1.2.3法术强度", "+500%攻击速度")
        self.assertTrue(all(c["value"] is None for c in match_stat_cards([self.headings, values])))
        cards = match_stat_cards([self.headings, row("+10攻击力"), row("+12攻击力")])
        self.assertIsNone(cards[0]["value"])

    def test_no_shop_augment_or_bare_numbers(self):
        for rows in (
            [], [row("珠光护手", "台风", "魔法飞弹"), row("+10攻击力", "+12法术强度", "+5%攻击速度")],
            [row("攻击力", "法术强度", "技能急速")], [row("+12", "+13", "+15%")],
            [row("推荐", "所有物品", "配装方案"), self.headings],
            [row("暂离警告"), self.headings], [row("提供法术强度碎片", "护甲碎片", "攻击力碎片")],
            [row("护甲碎片", "护甲碎片", "攻击力碎片")], [self.headings[:2]],
            [row("护甲碎片", "法术强度碎片", "攻击力碎片", centers=(80,245,415))],
            [self.headings[:2], self.headings[2:]],
        ):
            with self.subTest(rows=rows):
                self.assertEqual(match_stat_cards(rows), [])


if __name__ == "__main__":
    unittest.main()
