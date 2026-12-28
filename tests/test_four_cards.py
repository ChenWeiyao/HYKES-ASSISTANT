"""四选一的卡位、同帧复读、刷新次数和显示顺序。"""
import time
import unittest
from unittest.mock import patch

from hud_view import make_view
from monitor import Monitor
from ocr import Scanner
from quest_signal import _frame
from reroll import OfferTracker


CARDS = ["终极刷新", "利刃华尔兹", "回归基本功", "踢踏舞"]
TITLES = [f"{x-32},62,64,15,{name}" for x,name in zip((198,493,787,1082),CARDS)]


class FourCards(unittest.TestCase):
    def test_refresh_order_and_advice(self):
        scanner = Scanner()
        with patch.object(scanner,"_read",return_value="\x061111") as read:
            result = scanner._choices("\x02"+"\t".join(TITLES),CARDS)
            read.assert_called_once_with(b"four")
        self.assertEqual(result, CARDS)
        monitor = Monitor(start_workers=False)
        monitor.latest = dict(live=True,mayhem=True,phase="InProgress",champion=11,level=12)
        monitor.found = (time.monotonic(),11,result,False,False,[],scanner.choice_slots,None,scanner.reroll_slots)
        state = monitor.current()
        self.assertEqual(_frame(state), tuple(CARDS))
        tracker = OfferTracker()
        self.assertEqual(tracker.observe(state,1)["remaining"],4)
        guide = dict(augments=[dict(name=n,win=52,pick=12,reason="") for n in reversed(CARDS)])
        view = make_view(state,[],guide,"augment")
        self.assertEqual([r[0] for r in view["lines"]],CARDS)
        self.assertEqual(view["best"],3)
        self.assertTrue(view["aligned"])
        fresh = ["全能龙魂","秘术冲拳","回归基本功","大法师"]
        state.update(choices=fresh,choice_slots=tuple(fresh),reroll_slots=(False,False,True,False))
        self.assertEqual(tracker.observe(state,2)["remaining"],1)
        state.update(choices=CARDS[:3],choice_slots=tuple(CARDS[:3]),reroll_slots=(True,)*3)
        self.assertEqual(tracker.observe(state,3)["remaining"],3)

    def test_missing_slot_and_partial_refresh(self):
        scanner = Scanner()
        for i in range(4):
            frame = "\x02"+"\t".join(t for j,t in enumerate(TITLES) if j!=i)
            with patch.object(scanner,"_read",return_value=TITLES[i]+"\x060010"):
                self.assertEqual(scanner._choices(frame,CARDS),CARDS)
                self.assertEqual(scanner.reroll_slots,(False,False,True,False))
            with patch.object(scanner,"_read",return_value="\x061111"):
                self.assertEqual(scanner._choices(frame,CARDS),CARDS[:i]+CARDS[i+1:])
                self.assertEqual(scanner.choice_slots[i],"")
                self.assertEqual(scanner.reroll_slots,(None,)*4)
        with patch.object(scanner,"_read",return_value=TITLES[0]+"\x05"+TITLES[3]):
            self.assertEqual(scanner._choices("\x02"+"\t".join(TITLES[1:3]),CARDS),CARDS)

    def test_fourth_slot_cannot_inherit_three_buttons(self):
        scanner = Scanner()
        with patch.object(scanner,"_read",return_value="\x06111"):
            self.assertEqual(scanner._choices("\x02"+"\t".join(TITLES),CARDS),CARDS)
        self.assertEqual(scanner.reroll_slots,(None,)*4)
        blocked = "\t".join(TITLES)+"\t586,20,101,24,暂离警告"
        self.assertEqual(scanner._choices(blocked,CARDS),[])
