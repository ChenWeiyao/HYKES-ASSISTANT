"""OCR 行列约束和 Windows 原生中文识别。无需游戏窗口。"""

import base64
import io
import os
from pathlib import Path
from queue import SimpleQueue
import subprocess
import unittest
from unittest.mock import patch

from monitor import Monitor
from ocr import _compile, _match, _shop_buttons, _shop_header, Scanner


NAMES = ["珠光护手", "质变：棱彩阶", "回归基本功", "小蜜蜂！！！", "台风"]


class TestMatching(unittest.TestCase):
    @patch("ocr.os.name", "nt")
    def test_fast_shop_keeps_unknown_distinct_from_closed(self):
        scanner = Scanner()
        with patch.object(scanner, "_read", side_effect=["1", "0", None, ""]) as read:
            self.assertEqual([scanner.fast_shop() for _ in range(4)], [True, False, None, None])
            read.assert_called_with(b"shop-fast")

    def test_split_words_and_punctuation(self):
        line = ("936,83,97,24,回归基本功\t260,82,45,25,珠光\t305,81,45,24,护手\t"
                "578,80,44,24,质变\t645,81,66,24,棱彩阶\t")
        self.assertEqual(_match(line, NAMES), NAMES[:3])

    def test_two_distinct_aligned_titles(self):
        self.assertEqual(_match("280,126,79,22,小蜜蜂!!!\t939,132,44,23,台风", NAMES),
                         ["小蜜蜂！！！", "台风"])

    def test_small_mixed_script_titles_return_original_catalog_names(self):
        titles = ["杀戮时间到了", "缩小射线", "魔法飞弹"]
        text = "311,125,67,11,殺戮時間到了\t617,125,45,11,縮小射线\t912,125,45,11,魔法飛彈"
        self.assertEqual(_match(text, titles), titles)
        self.assertEqual(_match(text.replace("魔法", "廑法"), titles), titles[:2])

    def test_4k_whole_title_aliases_require_an_exact_neighbor(self):
        titles = ["全凭身法", "俯冲轰炸", "唯快不破"]
        left = "320,124,50,12,全凭身法"
        right = "909,124,50,12,睢快不破"
        for word in ("俯冲炸", "俯冲螽炸", "俯冲蕞炸"):
            middle = f"614,124,50,12,{word}"
            self.assertEqual(_match("\t".join((left, middle, right)), titles), titles)
            self.assertEqual(_match("\t".join((middle, right)), titles), [])
        for observed, target in (("火上浇氵由", "火上浇油"), ("虚却武器", "虚幻武器")):
            self.assertEqual(_match(left + f"\t614,124,50,12,{observed}", titles + [target]),
                             ["全凭身法", target])

    def test_4k_aliases_do_not_infer_missing_words_or_override_catalog(self):
        titles = ["全凭身法", "俯冲轰炸"]
        left = "320,124,50,12,全凭身法\t"
        for word in ("俯冲", "俯冲轰", "俯冲宝炸", "俯冲炸！", "获得俯冲炸"):
            self.assertEqual(_match(left + f"614,124,50,12,{word}", titles), [])
        self.assertEqual(_match(left + "614,124,36,12,俯冲炸", titles), [])
        frame = left + "614,124,50,12,俯冲炸"
        self.assertEqual(_match(frame, titles[:1]), [])
        self.assertEqual(_match(frame, titles + ["俯冲轰炸！"]), [])
        self.assertEqual(_match(frame, titles + ["俯冲炸"]), ["全凭身法", "俯冲炸"])

    def test_ambiguous_title_is_omitted_when_punctuation_is_missing(self):
        left = "260,95,93,22,罪恶快感"
        middle = "\t593,94,94,23,珠光护手"
        right = "\t931,96,69,23,小蜜蜂"
        for pair in (["罪恶快感", "罪恶快感！"], ["罪恶快感！", "罪恶快感"]):
            names = NAMES + pair
            self.assertEqual(_match(left + middle, names), [])
            self.assertEqual(_match(left + middle + right, names), ["珠光护手", "小蜜蜂！！！"])
            self.assertEqual(_match(left + "!!" + middle + right, names), ["珠光护手", "小蜜蜂！！！"])

    def test_explicit_exclamation_disambiguates_even_as_separate_token(self):
        names = NAMES + ["罪恶快感", "罪恶快感！"]
        for mark in ("!", "！", "\t358,96,4,18,！"):
            line = "260,95,93,22,罪恶快感" + mark + "\t593,94,94,23,珠光护手"
            self.assertEqual(_match(line, names), ["罪恶快感！", "珠光护手"])

    def test_reject_incidental_text(self):
        for words in [
            "", "290,112,90,23,珠光护手",  # 空白、单张
            "281,50,90,23,珠光护手\t603,98,50,23,台风",  # 不同行
            "305,51,90,23,珠光护手\t575,50,90,23,珠光护手",  # 重复
            "210,50,90,23,珠光护手\t381,50,50,23,台风",  # 在同一卡位
            "222,51,178,23,获得珠光护手。\t604,52,47,23,台风",  # 说明文字
            "246,41,52,12,珠光护手\t604,38,53,21,台风",  # 字号差异过大
        ]:
            with self.subTest(words=words):
                self.assertEqual(_match(words, NAMES), [])

    def test_empty_dictionary_does_not_start_helper(self):
        s = Scanner()
        self.assertFalse(s.scan([]))
        self.assertIsNone(s._child)
        s.close()


class TestShopSignals(unittest.TestCase):
    def test_group_required_and_fragmented_titles(self):
        text = "145,50,44,18,推荐\t300,51,36,19,所有\t336,50,35,18,物品"
        self.assertEqual(_shop_header(text), (True, False))
        self.assertEqual(_shop_header("100,33,230,20,所有物品配装方案"), (True, False))
        self.assertEqual(_shop_header("100,33,230,20,推薦配裝方案"), (True, False))
        self.assertEqual(_shop_header("60,35,76,18,配装方案\t128,84,128,17,点击此处进行搜索"), (True, False))
        for words in ("", "110,25,52,20,推荐", "110,25,76,20,所有物品", "110,25,68,20,选择一件装备以合成",
                      "110,25,290,20,试试推荐所有物品中的新装备", "300,40,82,20,所有物品\t100,95,50,18,推荐",
                      "90,45,75,17,配装方案\t200,44,72,17,所有物品"):
            with self.subTest(words=words):
                self.assertFalse(_shop_header(words)[0])

    def test_secondary_button_evidence(self):
        self.assertTrue(_shop_buttons("100,70,43,20,出售\t220,69,43,20,撤销"))
        self.assertFalse(_shop_buttons("100,70,43,20,购买"))
        self.assertFalse(_shop_buttons("100,70,43,20,出售\t220,100,43,20,撤销"))

    @patch("ocr.os.name", "nt")
    def test_probe_private_session_and_lost_focus(self):
        s = Scanner()
        tab = "110,25,76,20,所有物品"
        buttons = "100,70,43,20,出售\t220,69,43,20,撤销"
        cards = "280,126,79,22,小蜜蜂!!!\t939,132,44,23,台风"
        for responses, expected in (
            ([None], ([], None)), ([tab, None], ([], None)),
            ([tab, buttons], ([], True)),
            ([tab, "", cards], (["小蜜蜂！！！", "台风"], False)),
            (["", ""], ([], False)), (["", None], ([], None)),
        ):
            with self.subTest(responses=responses), patch.object(s, "_read", side_effect=responses):
                self.assertEqual(s.probe(NAMES), expected)

    def test_stale_foreign_or_disabled_sample_does_not_claim_shop_state(self):
        m = Monitor.__new__(Monitor)  # 不启动线程或联网
        m.pending = SimpleQueue()
        m.ocr_enabled = True
        m.latest = {"champion": 14, "live": True, "mayhem": True}
        with patch("monitor.time.monotonic", return_value=10):
            m.found = (9.86, 14, [], True)
            self.assertTrue(m.current()["shop_open"])
            m.found = (9.86, 14, [], False)
            self.assertFalse(m.current()["shop_open"])
            for other in (None, (8.0, 14, [], True), (7.0, 14, [], False), (9.8, 22, [], True)):
                m.found = other
                self.assertNotIn("shop_open", m.current())
            m.found = (9.86, 14, [], True)
            for k, v in (("mayhem", False), ("live", False), ("choices", ["珠光护手"])):
                with patch.dict(m.latest, {k:v}):
                    self.assertNotIn("shop_open", m.current())
            m.ocr_enabled = False
            self.assertNotIn("shop_open", m.current())


class TestBlockingDialog(unittest.TestCase):
    cards = "295,79,98,15,杀戮时间到了\t900,79,66,15,魔法飞弹"
    titles = ["杀戮时间到了", "魔法飞弹"]

    @patch("ocr.os.name", "nt")
    def test_opening_cards_avoid_shop_pass_only_with_all_three_titles(self):
        s = Scanner()
        names = [self.titles[0], "缩小射线", self.titles[1]]
        full = self.cards + "\t605,79,66,15,缩小射线"
        with patch.object(s, "_read", return_value=full) as read:
            self.assertEqual(s.probe(names, cards_first=True), (names, False))
            read.assert_called_once_with(b"scan")
        with patch.object(s, "_read", side_effect=[self.cards, "586,43,101,24,暂离警告"]):
            self.assertEqual(s.probe(names, cards_first=True), ([], False))
            self.assertTrue(s.blocked)
        with patch.object(s, "_read", side_effect=[self.cards, ""]):
            self.assertEqual(s.probe(names, cards_first=True), (self.titles, False))
            self.assertFalse(s.blocked)
        with patch.object(s, "_read", side_effect=["", "200,92,160,17,所有物品配装方案"]):
            self.assertEqual(s.probe(names, cards_first=True), ([], True))
        with patch.object(s, "_read", return_value=None):
            self.assertEqual(s.probe(names, cards_first=True), ([], None))

    @patch("ocr.os.name", "nt")
    def test_header_blocks_then_clears_on_next_frame(self):
        s = Scanner()
        for title in ("暂离警告", "暫离警告", "暫離警告", "游戏连接已断开", "遊戲連接已斷開", "连接断开", "加载超时"):
            header = f"586,43,101,24,{title}\t200,92,160,17,所有物品配装方案"
            with self.subTest(title=title), patch.object(s, "_read", side_effect=[header, "", self.cards]):
                self.assertEqual(s.probe(self.titles), ([], False))
                self.assertTrue(s.blocked)
                self.assertEqual(s.probe(self.titles), (self.titles, False))
                self.assertFalse(s.blocked)

    @patch("ocr.os.name", "nt")
    def test_middle_crop_only_sees_warning_body_and_two_uncovered_cards(self):
        s = Scanner()
        for body in (
            "455,19,365,15,您必须处于积极状态并参与到游戏中否则您将会被标\t589,38,91,14,记为闲散状态",
            "523,19,236,15,您已断开连接，要重新连接吗？",
            "508,19,246,15,由于您长时间处于休止状态，连接已断开。",
            "539,19,178,15,重新连接中，请稍候。",
        ):
            frame = self.cards + "\t" + body
            with self.subTest(body=body), patch.object(s, "_read", side_effect=[frame, "", frame, None]):
                self.assertEqual(s.scan(self.titles), [])
                self.assertTrue(s.blocked)
                self.assertEqual(s.probe(self.titles), ([], False))
                self.assertTrue(s.blocked)
                self.assertEqual(s.probe(self.titles), ([], None))
                self.assertFalse(s.blocked)

    def test_chat_and_another_players_disconnect_announcement_do_not_block(self):
        text = "31,19,90,22,暂离警告\t540,45,200,18,队友已断开连接"
        self.assertEqual(_match(self.cards + "\t" + text, self.titles), self.titles)

    def test_monitor_gates_by_freshness_and_champion(self):
        m = Monitor.__new__(Monitor)
        m.pending = SimpleQueue()
        m.ocr_enabled = True
        m.latest = {"champion": 14, "live": True, "mayhem": True}
        with patch("monitor.time.monotonic", return_value=10):
            m.found = (9.86, 14, [], False, True)
            self.assertEqual(m.current(), {**m.latest, "ocr_blocked": True})
            for other in ((8.0, 14, [], False, True), (9.86, 22, [], False, True),
                          (9.86, 14, self.titles, False, False)):
                m.found = other
                self.assertNotIn("ocr_blocked", m.current())
            self.assertEqual(m.current()["choices"], self.titles)


def _fixture(names, size=25):
    # 图卡只在内存生成，走独立的测试入口，禁止抓屏。
    from PIL import Image, ImageDraw, ImageFont

    pic = Image.new("RGB", (1280, 264), "#234159")
    draw = ImageDraw.Draw(pic)
    fonts = Path(os.environ["SystemRoot"]) / "Fonts"
    title = ImageFont.truetype(str(fonts / "msyhbd.ttc"), size)
    body = ImageFont.truetype(str(fonts / "msyh.ttc"), 16)
    for x, name in zip([321, 640, 959], names):
        draw.rectangle((x - 130, -35, x + 130, 300), fill="#17202a", outline="#cc9c4d", width=3)
        draw.text((x, 110), name, fill="#f9eabf", font=title, anchor="mm")
        draw.text((x, 162), "获得额外护盾和治疗。", fill="#dddddd", font=body, anchor="mm")
    buf = io.BytesIO()
    pic.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()) + b"\n"


def _shop_fixture(tabs, size=19):
    from PIL import Image, ImageDraw, ImageFont
    pic = Image.new("RGB", (1280, 335), "#0e1922")
    draw = ImageDraw.Draw(pic)
    font = ImageFont.truetype(str(Path(os.environ["SystemRoot"]) / "Fonts" / "msyhbd.ttc"), size)
    for x, label in zip([188, 390, 590, 960], tabs):
        draw.text((x, 110), label, fill="#d9c69e", anchor="mm", font=font)
    buf = io.BytesIO()
    pic.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()) + b"\n"


@unittest.skipUnless(os.name == "nt", "Windows 中文 OCR")
class TestSystemOCR(unittest.TestCase):
    def test_synthetic_shop_titles(self):
        data = _shop_fixture(["推荐", "所有物品", "配装方案", "可合成为"]) + _shop_fixture(["所有物品"])
        probe = subprocess.run(
            [str(_compile()), "--fixture-shop"], input=data, capture_output=True, check=True,
            timeout=12, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        lines = probe.stdout.decode().splitlines()
        if lines and lines[0].startswith("!中文 OCR"):
            self.skipTest("Windows 未安装中文 OCR 语言包")
        self.assertEqual(len(lines), 2)
        self.assertTrue(_shop_header(lines[0])[0])
        self.assertFalse(_shop_header(lines[1])[0])

    def test_synthetic_three_card_selection(self):
        names = ["珠光护手", "火上浇油", "回归基本功"]
        data = _fixture(names) + _fixture(["珠光护手", "", ""])
        probe = subprocess.run(
            [str(_compile()), "--fixture"], input=data, capture_output=True, check=True,
            timeout=12, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        lines = probe.stdout.decode().splitlines()
        if lines and lines[0].startswith("!中文 OCR"):
            self.skipTest("Windows 未安装中文 OCR 语言包")
        self.assertEqual(len(lines), 2)
        self.assertEqual(_match(lines[0], NAMES + names), names)
        self.assertEqual(_match(lines[1], NAMES + names), [])


if __name__ == "__main__":
    unittest.main()
