"""仅用合成卡片验证同帧复读，所有子进程都走禁用屏幕采样的入口。"""
import base64
import io
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from ocr import Scanner, _compile


NAMES = ["杀戮时间到了", "缩小射线", "魔法飞弹"]
TITLES = ["295,79,98,15,杀戮时间到了", "605,79,66,15,缩小射线", "900,79,66,15,魔法飞弹"]
PAIR = TITLES[0] + "\t" + TITLES[2]
EMPTY = ("", "", "")


class TestCardRecovery(unittest.TestCase):
    def test_purist_requires_the_full_title_in_one_slot(self):
        scanner = Scanner()
        target = "纯粹主义者 - 术师"
        names = NAMES + [target]
        split = "576,79,75,15,纯粹主义者\t675,79,30,15,术师"
        for title in (split, "578,79,124,15,纯粹主义者一术师",
                      "578,79,124,15,纯粹主义者-术士", "578,79,124,15,纯粹主义者木师"):
            self.assertEqual(scanner._choices(PAIR+"\t"+title, names), [NAMES[0],target,NAMES[2]])
            with patch.object(scanner, "_read", return_value=title):
                self.assertEqual(scanner._choices("\x02"+PAIR, names), [NAMES[0],target,NAMES[2]])
        for title in ("576,79,75,15,纯粹主义者", "675,79,30,15,术师",
                      split.replace("675,79", "675,117"), split.replace("675,", "776,"),
                      "578,79,124,15,纯粹主义者战士"):
            self.assertEqual(scanner._choices(PAIR+"\t"+title, names), [NAMES[0],NAMES[2]])
        alias = "纯粹主义者-术士"
        raw = PAIR+"\t578,79,124,15,"+alias
        self.assertEqual(scanner._choices(raw, NAMES), [NAMES[0],NAMES[2]])
        self.assertEqual(scanner._choices(raw, names+[alias])[1], alias)

    def test_long_title_requires_whole_span_and_current_dictionary(self):
        s = Scanner()
        name = "鼓声暴起 低音轰鸣"
        raw = "鼓声暴起低音鸣"
        full = PAIR + "\t574,79,132,15," + raw
        self.assertEqual(s._choices(full, NAMES + [name])[1], name)
        self.assertEqual(s._choices(full, NAMES + [name, raw])[1], raw)
        short = PAIR + "\t588,79,105,15," + raw
        for row, names in ((short, NAMES + [name]), (full, NAMES)):
            self.assertEqual(s._choices(row, names), [NAMES[0], NAMES[2]])

    def test_second_band_cannot_override_conflicting_evidence(self):
        s = Scanner()
        s.bonus_level = True
        pair = TITLES[0] + "\t" + TITLES[2]
        partial = "\x02295,79,98,15,戮时间到了\t900,79,66,15,廑法飞弹"
        reply = pair + "\x08" + TITLES[1] + "\x06111"
        with patch.object(s, "_read", return_value=reply):
            self.assertEqual(s._choices(partial, NAMES), NAMES)
        with patch.object(s, "_read", return_value=pair+"\x08"+TITLES[1]+"\t610,84,60,15,秘术冲拳"):
            self.assertEqual(s._choices(partial, NAMES+["秘术冲拳"]), [NAMES[0], NAMES[2]])

    def test_bonus_band_requires_confirmed_titles_at_same_height(self):
        s = Scanner()
        partial = "\x02611,123,73,14,戮时间到了\t905,123,59,14,廑法飞弹"
        good = "\t".join(TITLES).replace(",79,", ",123,")
        with patch.object(s, "_read", return_value="") as reply:
            self.assertEqual(s._choices(partial, NAMES), [])
            reply.assert_called_once_with(b"done")
        s.bonus_level = True
        for response, expected in ((good, NAMES), ("\t".join(TITLES), []), (partial[1:], [])):
            with patch.object(s, "_read", return_value=response) as reply:
                self.assertEqual(s._choices(partial, NAMES), expected)
                reply.assert_called_once_with(b"titles 130")

    def test_bonus_round_replaces_refreshed_card_from_same_frame_only(self):
        from monitor import _bonus_round
        before = {"champion": 11, "level": 20}
        after = dict(before, level=21)
        self.assertTrue(_bonus_round(before, after))
        for old in (None, after, dict(before, champion=22)):
            self.assertFalse(_bonus_round(old, after))
        s = Scanner()
        names = dict.fromkeys(NAMES + ["鲨鱼诱饵"], "")
        self.assertEqual(s._choices("\t".join(TITLES), names), NAMES)
        for i, original in enumerate(TITLES):
            pair = "\x02" + "\t".join(t for t in TITLES if t != original)
            title = original.rsplit(",", 1)[0] + ",鯊鱼诱饵"
            expected = NAMES.copy()
            expected[i] = "鲨鱼诱饵"
            with self.subTest(slot=i), patch.object(s, "_read", return_value="\x07"+title+"\x04\x06101"):
                self.assertEqual(s._choices(pair, names), expected)
                self.assertEqual(s.reroll_slots, (True, False, True))
            with patch.object(s, "_read", return_value="\x07"+title[:-1]+"\x04\x06101"):
                self.assertEqual(len(s._choices(pair, names)), 2)
                self.assertEqual(s.choice_slots[i], "")

    def test_thin_character_and_single_character_title(self):
        s = Scanner()
        names = NAMES+["一起抱抱", "邦！", "珠光手镯"]
        for raw, title in (
            ("610,86,14,1,一\t625,79,45,15,起抱抱", "一起抱抱"),
            ("624,79,15,15,邦\t642,79,3,13,！", "邦！"),
            ("610,79,60,15,珠光手濁", "珠光手镯"),
            ("610,79,60,15,珠光手躅", "珠光手镯"),
        ):
            self.assertEqual(s._choices(PAIR+"\t"+raw, names), [NAMES[0],title,NAMES[2]])
        for raw in ("624,79,15,15,邦", "625,79,45,15,起抱抱", "624,79,15,15,邦邦"):
            self.assertEqual(s._choices(PAIR+"\t"+raw, names), [NAMES[0],NAMES[2]])

    def test_each_missing_slot_in_left_to_right_order(self):
        s = Scanner()
        for i, title in enumerate(TITLES):
            pair = "\t".join(t for t in TITLES if t != title)
            with self.subTest(i=i), patch.object(s, "_read", return_value=title) as reply:
                self.assertEqual(s._choices("\x02" + pair, NAMES), NAMES)
                self.assertEqual(s.choice_slots, tuple(NAMES))
                self.assertTrue(reply.call_args.args[0].startswith(b"retry "))
                reply.assert_called_once()

    def test_no_reuse_after_partial_refresh_or_unavailable_slot(self):
        s = Scanner()
        self.assertEqual(s._choices("\t".join(TITLES), NAMES), NAMES)
        with patch.object(s, "_read", return_value="") as reply:
            self.assertEqual(s._choices("\x02" + PAIR, NAMES), [NAMES[0], NAMES[2]])
            self.assertEqual(s.choice_slots, (NAMES[0], "", NAMES[2]))
            self.assertEqual(s._choices(TITLES[1], NAMES), [])
            self.assertEqual(s.choice_slots, EMPTY)
            reply.assert_called_once()

    def test_no_guess_from_alias_text_fragments_conflicts_or_wrong_geometry(self):
        s = Scanner()
        names = NAMES + ["罪恶快感", "罪恶快感！", "俯冲轰炸"]
        for detail in (
            "605,79,64,15,缩小射", "605,79,64,15,获得缩小射线", "605,79,64,15,俯冲炸",
            "605,79,64,15,罪恶快感", "605,79,64,15,魔法飞弹", "605,105,64,15,缩小射线",
            "605,79,64,8,缩小射线", "795,79,64,15,缩小射线", "504,79,260,15,缩小射线",
            TITLES[1] + "\t707,79,38,15,台风",
        ):
            with self.subTest(detail=detail), patch.object(s, "_read", return_value=detail):
                self.assertEqual(s._choices("\x02" + PAIR, names), [NAMES[0], NAMES[2]])
        with patch.object(s, "_read", return_value=TITLES[1]):
            raw = "\x02" + PAIR + "\t585,79,108,15,获得缩小射线"
            self.assertEqual(s._choices(raw, names), [NAMES[0], NAMES[2]])

    def test_no_retry_for_full_single_unaligned_or_blocked_frame(self):
        s = Scanner()
        for frame in (
            "\t".join(TITLES), TITLES[0], PAIR + "\t586,20,101,24,暂离警告",
            "414,79,98,15,杀戮时间到了\t605,79,66,15,缩小射线",
        ):
            with self.subTest(frame=frame), patch.object(s, "_read", return_value="") as reply:
                s._choices("\x02" + frame, NAMES)
                reply.assert_called_once_with(b"done")

    def test_stat_reread_protocol_unchanged(self):
        s = Scanner()
        titles = "295,79,98,15,攻击力碎片\t605,79,66,15,护甲碎片\t900,79,66,15,法术强度碎片"
        detail = titles + "\t308,125,60,11,+9攻击力\t601,126,70,11,+8护甲\t887,126,90,11,+12.5法术强度"
        with patch.object(s, "_read") as reply:
            self.assertEqual(s._choices(titles + "\x01" + detail, NAMES), [])
            self.assertEqual(s.choice_slots, EMPTY)
            self.assertEqual([c["value"] for c in s.stat_cards], [9, 8, 12.5])
            reply.assert_not_called()

    @patch("ocr.os.name", "nt")
    def test_lost_focus_during_retry_or_shop_pass_discards_slots(self):
        s = Scanner()
        for responses in (["\x02" + PAIR, None], [PAIR, None], [PAIR, "110,20,110,20,推荐所有物品"]):
            with self.subTest(responses=responses), patch.object(s, "_read", side_effect=responses):
                self.assertEqual(s.probe(NAMES, cards_first=True)[0], [])
                self.assertEqual(s.choice_slots, EMPTY)

    @unittest.skipUnless(os.name == "nt", "Windows 中文 OCR")
    def test_bridge_rereads_requested_title_from_original_bitmap(self):
        from PIL import Image, ImageDraw, ImageFont

        pic = Image.new("RGB", (3196, 648), "#05161c")
        draw = ImageDraw.Draw(pic)
        font = ImageFont.truetype(str(Path(os.environ["WINDIR"]) / "Fonts" / "msyhbd.ttc"), 40)
        for x, title in zip((862, 1598, 2334), NAMES):
            draw.text((x, 216), title, font=font, anchor="mm", fill="#efe5cd")
        buf = io.BytesIO()
        pic.save(buf, "PNG")
        data = base64.b64encode(buf.getvalue()) + b"\nretry 638 86 265 36\n"
        out = subprocess.run([str(_compile()), "--fixture-review"], input=data,
                             capture_output=True, check=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        lines = out.stdout.decode().splitlines()
        if lines[0].startswith("!中文 OCR"):
            self.skipTest("Windows 未安装中文 OCR 语言包")
        self.assertTrue(lines[0].startswith("\x02"))
        self.assertEqual(len(lines), 2)
        s = Scanner()
        # 仅在 Python 端模拟首读漏掉中列，复读结果必须来自上述同一张图。
        with patch.object(s, "_read", return_value=lines[1]):
            self.assertEqual(s._choices("\x02" + PAIR, NAMES), NAMES)


if __name__ == "__main__":
    unittest.main()
