"""只用本局已观察到的卡片、金币和背包变化补充缺失的装备联动选择。"""
from collections import Counter
from dataclasses import dataclass
from math import isfinite

from gear_rules import TRACKED, canonical


# 本模式物品字典中催化神石对应万世催化石 3803，可合成时光之杖 6657。
_GIFTS = {6660: "艾卡西亚的陷落", 1058: "沃格勒特的巫师帽", 2020: "黑切联盟", 3803: "真正的永恒"}
_REWARDS = {223069: _GIFTS[6660], 228002: _GIFTS[1058], 226668: "终极九头蛇", 994403: "海牛阿福的勇士"}
_FULL_BUILDS = frozenset((_GIFTS[6660], _GIFTS[1058], "终极九头蛇"))
_GIFT_SECONDS = 6
_PENDING_SECONDS = 45


def _pending(names, allowed=TRACKED):
    # 同优先级只能有一个候选。优先确认会改变整条合成路线的任务。
    tracked = allowed.intersection(names)
    options = tracked.intersection(_FULL_BUILDS) or tracked
    return next(iter(options)) if len(options) == 1 else ""


def _number(value):
    return type(value) in (int, float) and isfinite(value) and value >= 0


def _bag(items):
    if isinstance(items, (tuple, list)) and all(type(i) is int and i > 0 for i in items):
        return Counter(items)
    return None


def _frame(state):
    """返回三格或四格标题。空元组表示卡片已收起，None 表示不可信。"""
    if any(state.get(k) for k in ("manual", "stat_cards", "ocr_blocked", "ocr_error",
                                  "scan_error", "rerolled")):
        return None
    names = tuple(map(canonical, state.get("choices") or ()))
    if not names:
        return ()
    if len(names) not in (2, 3, 4) or not all(names) or len(set(names)) != len(names):
        return None
    slots = tuple(map(canonical, state["choice_slots"])) if state.get("choice_slots") else names
    if len(slots) not in (3,4) or tuple(filter(None, slots)) != names:
        return None
    return slots


@dataclass
class _Offer:
    names: tuple
    selected: frozenset
    seen: float
    clock: float
    bag: Counter | None
    gold: float | None
    partial: bool

    def age(self, now, clock):
        return max(now - self.seen, clock - self.clock)

    def grant(self, items, gold, closed):
        """一次异常就停止这组卡的自动判断，仍可由玩家手动确认。"""
        if self.bag is None:
            return ""
        bag = _bag(items)
        if not closed or bag is None or not _number(gold) or gold < self.gold:
            self.bag = None
            return ""
        self.gold = gold
        if bag == self.bag:
            return ""
        before, self.bag = self.bag, None
        if before - bag:
            return ""
        extra = bag - before
        if sum(extra.values()) != 1:
            return ""
        task = _GIFTS.get(next(iter(extra)))
        return task if task in self.names and task in TRACKED else ""


class QuestSignal:
    """observe 返回需要补入 augments 的装备联动元组，以及唯一可手动确认的候选。"""
    def __init__(self):
        self.allowed = TRACKED
        self.reset()

    def reset(self):
        self.champion = self.clock = self.last = self.game = None
        self.offer = None
        self.confirmed = []
        self.completed = set()
        self.disconnected = False
        self.pandora_seen = False

    def observe(self, state, now):
        phase = state.get("phase", "InProgress")
        cid, clock = state.get("champion"), state.get("time")
        if (phase not in ("InProgress", "Offline", "Reconnect") or state.get("mayhem") is False
                or state.get("demo") or state.get("simulated") or state.get("replay")
                or not _number(now)):
            self.reset()
            return (), ""
        if (phase != "InProgress" or not state.get("live") or state.get("mayhem") is not True
                or not cid or not _number(clock)):
            self.disconnected = True
            self.offer = None
            return (), ""

        game = state.get("gameId") or state.get("game_id")
        if (self.champion != cid or now < self.last or clock < self.clock
                or (self.game and game and game != self.game)
                or (self.disconnected and now - self.last > _PENDING_SECONDS)):
            self.reset()
        self.champion, self.clock, self.last = cid, clock, now
        self.game, self.disconnected = game or self.game, False
        items, gold = state.get("items"), state.get("gold")
        if isinstance(items, (list, tuple)):
            self.completed.update(_REWARDS[i] for i in items if type(i) is int and i in _REWARDS)
        selected = frozenset(filter(None, map(canonical, state.get("augments") or ())))
        # 仅在明确选中盒子的当帧丢弃旧推断，避免每次轮询都清掉后续新选择。
        if "潘朵拉的盒子" in selected and not self.pandora_seen:
            self.pandora_seen = True
            self.offer = None
            self.confirmed.clear()
            return (), ""
        known = selected.union(self.confirmed, self.completed)
        pending = ""

        choices = _frame(state)
        if choices is None:
            self.offer = None
        else:
            if state.get("new_offer") or (self.offer and self.offer.age(now, clock) >= _PENDING_SECONDS):
                self.offer = None
            partial = "" in choices
            task_visible = not self.allowed.isdisjoint(choices)
            if partial and self.offer and len(choices)==len(self.offer.names) and all(not new or new == old
                                              for new, old in zip(choices, self.offer.names)):
                # 短暂漏读同位置的一列时保留最后完整候选，不跨帧拼出新任务。
                # 两张可见时只能手动确认，完整帧重新出现后才重新观察赠品。
                choices = self.offer.names
                self.offer.bag = None
                self.offer.partial = True
            elif choices and self.offer and (choices != self.offer.names or self.offer.partial):
                self.offer = None
            closed = not state.get("shop_open")
            if task_visible and not self.offer and known.isdisjoint(choices):
                # 客户端缺失金币时可能给出 0。此时不以“未扣钱”为证据。
                bag = _bag(items) if not partial and closed and _number(gold) and gold > 0 else None
                self.offer = _Offer(choices, selected, now, clock, bag, gold, partial)
            offer = self.offer
            if offer and (selected - offer.selected or not known.isdisjoint(offer.names)):
                self.offer = None
            elif offer:
                if offer.age(now, clock) > _GIFT_SECONDS:
                    offer.bag = None
                if task_visible:
                    offer.seen, offer.clock = now, clock
                if task := offer.grant(items, gold, closed):
                    self.confirmed.append(task)
                    self.offer = None
                else:
                    pending = _pending(offer.names, self.allowed)
        return tuple(t for t in self.confirmed if t not in self.completed and t not in selected), pending
