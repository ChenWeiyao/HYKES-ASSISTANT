"""刷新按钮只与同帧完整的三张候选绑定。Windows 测试只走离线图卡接口。"""

from contextlib import ExitStack
import os
import unittest
from unittest.mock import patch

from ocr import Scanner, _compile


NAMES = ["杀戮时间到了", "缩小射线", "魔法飞弹"]
LEFT, MIDDLE, RIGHT = "295,79,98,15,杀戮时间到了", "605,79,66,15,缩小射线", "900,79,66,15,魔法飞弹"
ALL = "\x02" + "\t".join((LEFT, MIDDLE, RIGHT))
PAIR = "\x02" + LEFT + "\t" + RIGHT
UNKNOWN = (None, None, None)


class TestButtonProtocol(unittest.TestCase):
    def test_read_and_clear_for_each_frame(self):
        scanner = Scanner()
        for status, expected in (("111", (True, True, True)), ("1?0", (True, None, False)),
                                 ("000", (False, False, False)), ("01", UNKNOWN),
                                 ("102", UNKNOWN), ("?0?0", UNKNOWN)):
            with self.subTest(status=status), patch.object(scanner, "_read", return_value="\x06"+status):
                self.assertEqual(scanner._choices(ALL, NAMES), NAMES)
                self.assertEqual(scanner.reroll_slots, expected)
            self.assertEqual(scanner._choices(ALL[1:], NAMES), NAMES)
            self.assertEqual(scanner.reroll_slots, UNKNOWN)

    def test_title_recovery_preserves_buttons_but_missing_cards_and_lost_focus_do_not(self):
        scanner = Scanner()
        with patch.object(scanner, "_read", return_value=MIDDLE+"\x06101"):
            self.assertEqual(scanner._choices(PAIR, NAMES), NAMES)
            self.assertEqual(scanner.reroll_slots, (True, False, True))
        with patch.object(scanner, "_read", return_value="\x06111"):
            self.assertEqual(scanner._choices(PAIR, NAMES), [NAMES[0], NAMES[2]])
            self.assertEqual(scanner.reroll_slots, UNKNOWN)
        with patch.object(scanner, "_read", return_value=None):
            self.assertIsNone(scanner._choices(ALL, NAMES))
            self.assertEqual(scanner.reroll_slots, UNKNOWN)

    @patch("ocr.os.name", "nt")
    def test_shop_pass_and_both_card_scan_orders(self):
        scanner = Scanner()
        for first in (True, False):
            replies = ([] if first else [""]) + [ALL, "\x06110"]
            with patch.object(scanner, "_read", side_effect=replies):
                self.assertEqual(scanner.probe(NAMES, cards_first=first), (NAMES, False))
                self.assertEqual(scanner.reroll_slots, (True, True, False))
            with patch.object(scanner, "_read", return_value=None):
                self.assertEqual(scanner.probe(NAMES, cards_first=first), ([], None))
                self.assertEqual(scanner.reroll_slots, UNKNOWN)


@unittest.skipUnless(os.name == "nt", "Windows 中文 OCR")
class TestButtonVision(unittest.TestCase):
    def test_same_frame_buttons_without_a_game_window(self):
        from PIL import Image, ImageDraw
        from qa.ocr_resolution import Fixture, Scene, encoded

        with ExitStack() as stack:
            reader = Fixture(stack, _compile(), "--fixture-screen-review")
            for size, buttons, expected in (
                ((800, 540), "101", (True, False, True)),
                ((1280, 720), "101", (True, False, True)),
                ((1080, 1920), "101", (True, False, True)),
                ((1920, 1080), "111", (True, True, True)),
                ((3440, 1440), "100", (True, False, False)),
                ((3840, 2160), "000", (False, False, False)),
                ((1920, 1080), "1?0", (True, None, False)),
                ((1920, 1080), "x*?", UNKNOWN),
                ((1920, 1080), "1111", (True, True, True, True)),
                ((2560, 1440), "0010", (False, False, True, False)),
                ((3840, 2160), "1001", (True, False, False, True)),
            ):
                scene = Scene(*size)
                image = Image.new("RGB", scene.size, "#05161c")
                # 此处专测按钮取样，小分辨率也将标题保持在 17 像素以上。
                names = NAMES if len(buttons)==3 else ["终极刷新", "利刃华尔兹", "回归基本功", "踢踏舞"]
                slots = [i-(len(names)-1)/2 for i in range(len(names))]
                scene.text(image, names, [736*i for i in slots], .414, max(40, round(2160*17/scene.basis)))
                draw = ImageDraw.Draw(image)
                scale = scene.basis / 1080
                for slot, glyph in zip(slots, buttons):
                    x = round(scene.center + (6+369*slot)*scale)
                    y = round(scene.top + 766*scale)
                    radius = round(6*scale)
                    bg = {"0": "#1e2327", "?": "#ae8d4a"}.get(glyph, "#402f19")
                    draw.rectangle((x-32*scale, y-18*scale, x+32*scale, y+18*scale), fill=bg)
                    bounds = x-radius, y-radius, x+radius, y+radius
                    if glyph == "x":  # 有底色，没有图案
                        continue
                    if glyph == "*":  # 实心圆，不是刷新箭头
                        draw.ellipse(bounds, fill="#fff7e3")
                        continue
                    color = "#535657" if glyph == "0" else "#dbc69c"
                    draw.arc(bounds, 56, 335, fill=color, width=round(2*scale))
                    draw.polygon([(x+radius, y-radius), (x+radius, y-2*scale),
                                  (x+scale, y-2*scale)], fill=color)
                with self.subTest(size=size, buttons=buttons):
                    try:
                        result = reader._choices(reader.send(encoded(image)), names)
                    except RuntimeError as error:
                        if str(error).startswith("!中文 OCR"):
                            self.skipTest("Windows 未安装中文 OCR 语言包")
                        raise
                    self.assertEqual(result, names)
                    self.assertEqual(reader.reroll_slots, expected)
