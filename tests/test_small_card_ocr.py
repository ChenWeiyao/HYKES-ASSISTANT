"""小字标题的完整词条与卡位约束，使用模拟 OCR 坐标。"""
import unittest

from ocr import _match


class SmallCardOCRTest(unittest.TestCase):
    def test_six_character_alias_needs_full_width_and_exact_neighbor(self):
        titles = ["杀戮时间到了", "缩小射线", "魔法飞弹"]
        left = "300,68,91,15,杀戮时问到了"
        center = "610,68,60,15,缩小射线"
        right = "905,68,60,15,麾法飞弹"
        self.assertEqual(_match("\t".join((left, center, right)), titles), titles)
        self.assertEqual(_match("\t".join((left, right)), titles), [])
        for bad in (left.replace(",91,", ",60,"), left[:-1], left+"奖励"):
            self.assertEqual(_match(bad+"\t"+center, titles), [])

    def test_does_not_complete_truncated_titles_or_replace_new_catalog_entries(self):
        words = ["秘术冲拳", "超负荷", "魔法飞弹"]
        center = "618,71,44,15,超负荷"
        left = "314,71,61,15,秘术冲季"
        broken = "908,71,58,15,魔法飞"
        row = "\t".join((left, center, broken))
        self.assertEqual(_match(row, words), words[:2])
        self.assertEqual(_match(row, words + ["秘术冲季"]), ["秘术冲季", "超负荷"])
        self.assertEqual(_match(row.replace("冲季", "冲"), words), [])
