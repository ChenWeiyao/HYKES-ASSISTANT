"""合成同帧 OCR 文本，验证“罪恶快感”两种卡的正文消歧。"""

import unittest
from unittest.mock import patch

from ocr import Scanner


PLAIN, MISSILE = "罪恶快感", "罪恶快感！"
KNOWN = ["缩小射线", "珠光护手"]
NAMES = KNOWN + [PLAIN, MISSILE]
CENTERS = (344, 640, 936)
SPEED = ("参与击杀后，获得持续4秒的", "100%移动速度和15%攻击速度。")
FLIGHT = ("将一个召唤师技能替换为", "罪恶快感！驾驶一枚飞弹")


def slots(index, title):
    result = KNOWN.copy()
    result.insert(index, title)
    return tuple(result)


def frame(index, body=(), *, neighbor=(), title=PLAIN, omit=()):
    tokens = [f"{cx-32},79,64,16,{name}"
              for i, (cx, name) in enumerate(zip(CENTERS, slots(index, title)))
              if i not in omit]
    adjacent = index - 1 if index else 1
    for column, lines in ((index, body), (adjacent, neighbor)):
        for line, text in enumerate(lines):
            w = len(text) * 12
            tokens.append(f"{CENTERS[column]-w//2},{116+line*17},{w},12,{text}")
    return "\t".join(tokens)


class TestAmbiguousCard(unittest.TestCase):
    def test_each_column_resolved_from_its_own_body_in_screen_order(self):
        s = Scanner()
        for index in range(3):
            for body, expected in ((SPEED, PLAIN), (FLIGHT, MISSILE)):
                with self.subTest(index=index, expected=expected):
                    ordered = slots(index, expected)
                    self.assertEqual(s._choices(frame(index, body), NAMES), list(ordered))
                    self.assertEqual(s.choice_slots, ordered)
                    self.assertIsNone(s.ambiguous_slot)

    def test_missing_mixed_or_adjacent_evidence_leaves_only_that_slot_blank(self):
        s = Scanner()
        for index in range(3):
            for body, neighbor in (((), ()), (SPEED + FLIGHT, ()), ((), SPEED), ((), FLIGHT)):
                with self.subTest(index=index, body=body, neighbor=neighbor):
                    raw = frame(index, body, neighbor=neighbor)
                    self.assertEqual(s._choices(raw, NAMES), KNOWN)
                    self.assertEqual(s.choice_slots, slots(index, ""))
                    self.assertEqual(s.ambiguous_slot, (index, PLAIN))

    def test_adjacent_contradictory_text_does_not_cancel_local_evidence(self):
        s = Scanner()
        for body, neighbor, expected in ((SPEED, FLIGHT, PLAIN), (FLIGHT, SPEED, MISSILE)):
            with self.subTest(expected=expected):
                raw = frame(1, body, neighbor=neighbor)
                self.assertEqual(s._choices(raw, NAMES[::-1]), list(slots(1, expected)))
                self.assertIsNone(s.ambiguous_slot)

    def test_one_known_card_cannot_turn_a_description_into_a_second_title(self):
        s = Scanner()
        for body in (SPEED, FLIGHT, ()):
            with self.subTest(body=body):
                self.assertEqual(s._choices(frame(1, body, omit=(2,)), NAMES), [])
                self.assertEqual(s.choice_slots, ("", "", ""))
                self.assertIsNone(s.ambiguous_slot)

    def test_same_frame_reread_can_confirm_exclamation_but_not_override_conflicting_body(self):
        s = Scanner()
        for body, expected in (((), MISSILE), (SPEED, "")):
            with self.subTest(body=body), patch.object(s, "_read", return_value="608,79,64,16,罪恶快感！"):
                choices = s._choices("\x02" + frame(1, body), NAMES)
                self.assertEqual(s.choice_slots, slots(1, expected))
                self.assertEqual(choices, [name for name in slots(1, expected) if name])
                self.assertEqual(s.ambiguous_slot, None if expected else (1, PLAIN))

    def test_no_carryover_when_card_is_rerolled_resolved_or_missing(self):
        s = Scanner()
        self.assertEqual(s._choices(frame(2), NAMES), KNOWN)
        self.assertEqual(s.ambiguous_slot, (2, PLAIN))
        self.assertEqual(s._choices(frame(2, title=MISSILE), NAMES), [*KNOWN, MISSILE])
        self.assertIsNone(s.ambiguous_slot)
        self.assertEqual(s._choices(frame(0), NAMES), KNOWN)
        self.assertEqual(s.ambiguous_slot, (0, PLAIN))
        self.assertEqual(s._choices(frame(0, SPEED, omit=(0,)), NAMES), KNOWN)
        self.assertIsNone(s.ambiguous_slot)


if __name__ == "__main__":
    unittest.main()
