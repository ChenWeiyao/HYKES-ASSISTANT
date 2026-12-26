"""同一帧的卡名、卡位与效果说明，不能借用上一帧或邻栏。"""
import unittest
from unittest.mock import patch

from ocr import Scanner


BOMB = "俯冲轰炸"
TEXT = "在你阵亡时爆炸，对附近的敌人们造成目标20%最大生命值的真实伤害。"
NAMES = {BOMB:TEXT, "缩小射线":"你的攻击会对敌人造成持续3秒的伤害削减效果。", "魔法飞弹":"造成技能伤害会发射飞弹。"}
PAIR = "314,62,62,16,缩小射线\t903,62,63,16,魔法飞弹"
FX = "\t557,121,166,10,在你阵亡时爆炸对附近的敌人们造成\t568,136,144,10,目标20最大生命值的真实伤害"


class StickerTests(unittest.TestCase):
    def test_covered_title_and_clear_body(self):
        s = Scanner()
        for title in ("", "\t609,62,74,16,俯冲炸令", "\t630,59,21,25,0"):
            self.assertEqual(s._choices(PAIR+title+FX, NAMES), ["缩小射线",BOMB,"魔法飞弹"])
            self.assertEqual(s.choice_slots[1], BOMB)
            s._choices(PAIR+title, NAMES)
            self.assertEqual(s.choice_slots[1], "")

    def test_new_patch_removed_renamed_or_ambiguous(self):
        s = Scanner()
        for pool in (dict(NAMES, 另一个=TEXT),dict(NAMES,俯冲轰炸="投掷弹药"),list(NAMES)[1:],
                     {**NAMES,"俯冲轰炸！":""}):
            s._choices(PAIR+FX, pool)
            self.assertEqual(s.choice_slots[1], "")

    def test_neighbor_and_insufficient_evidence(self):
        s = Scanner()
        for phrase in ("\t262,121,155,10,在你阵亡时爆炸对附近的敌人们造成",
                       "\t557,75,166,10,在你阵亡时爆炸对附近的敌人们造成",
                       "\t557,120,166,10,在你阵亡时爆炸", "\t600,135,58,11,真实伤害"):
            self.assertEqual(s._choices(PAIR+phrase,NAMES),["缩小射线","魔法飞弹"])
        self.assertFalse(s._choices(FX.lstrip(), NAMES))

    def test_title_fragment_and_one_exclusive_effect(self):
        s = Scanner()
        s._choices(PAIR+"\t615,62,42,16,俯冲轰\t587,120,104,10,在你阵亡时爆炸", NAMES)
        self.assertEqual(s.choice_slots[1], BOMB)

    def test_shared_death_clause_needs_independent_ordered_evidence(self):
        s = Scanner()
        names = dict(NAMES, 最终都市列车="在你阵亡时，朝击杀你的敌人发动一辆列车")
        for body,expected in (
            ("在你阵亡时每作对附近的敌人们适成目标20最大生",BOMB),
            ("在你阵亡时",""),
            ("在你阵亡时你阵亡时",""),
            ("造成目标20在你阵亡时",""),
            ("在你阵亡时朝击杀你的敌人发动一辆列车","最终都市列车"),
            ("在你阵亡时发动一辆列车造成目标20",""),
        ):
            with self.subTest(body=body):
                s._choices(PAIR+"\t536,120,195,10,"+body,names)
                self.assertEqual(s.choice_slots[1],expected)

    def test_local_body_retry_and_focus_loss(self):
        s = Scanner()
        with patch.object(s, "_read", return_value="\x04"+FX.lstrip()) as p:
            s._choices("\x02"+PAIR,NAMES)
            self.assertTrue(p.call_args.args[0].endswith(b" body"))
            self.assertEqual(s.choice_slots[1],BOMB)
        with patch.object(s,"_read",return_value=None):
            self.assertIsNone(s._choices("\x02"+PAIR+FX, NAMES))
            self.assertFalse(any(s.choice_slots))

    def test_two_local_retries_require_real_confirmation(self):
        s = Scanner()
        pool = ["台风","魔法飞弹","注魔"]
        frame = "\x02608,122,62,16,魔法飞弹\t918,122,31,16,汪魔"
        with patch.object(s,"_read",return_value="\x03330,123,29,15,台风\x05\x03918,122,31,16,汪魔"):
            self.assertEqual(s._choices(frame,pool),pool)
        with patch.object(s,"_read",return_value="\x05"):
            self.assertEqual(s._choices(frame,pool),[])
            self.assertFalse(any(s.choice_slots))
