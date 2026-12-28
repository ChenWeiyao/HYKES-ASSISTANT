"""不阻塞界面的本机轮询。每个客户端只由一个线程持有。"""
from __future__ import annotations
from queue import SimpleQueue
from threading import Event, Thread
import logging
import time
from league import LeagueClient, LIVE_PHASES

SHOP_PERIOD = .10
SHOP_FRESHNESS = .40


def _waiting_for_live(state):
    return (state.get("mayhem") and not state.get("live")
            and state.get("phase") in ("GameStart", "InProgress", "Reconnect"))


def _live_changes(state):
    if state.get("live") and state.get("mayhem"):
        return tuple(state.get(key) for key in ("champion", "level", "skills", "items", "dead", "choices"))
    return None


def _bonus_round(old, state):
    """跨过 21 级时立即查牌。等级只用于唤醒，是否有额外一轮仍看画面。"""
    return bool(old and old.get("champion") == state.get("champion")
                and 0 < (old.get("level") or 0) < 21 <= (state.get("level") or 0))


def _possible_anvil(old, state):
    # 消耗品不留在背包里。这里只提前检查卡片，不能用金币变化直接触发建议。
    return bool(old and old.get("champion") == state.get("champion")
                and old.get("items") == state.get("items")
                and old.get("gold") is not None and state.get("gold") is not None
                and old["gold"] - state["gold"] >= 600)


def _probe_period(state, names, shop_open, blocked):
    """两次 OCR 开始的目标间隔。首轮三选一可能仅显示一两秒。"""
    if names:
        return .28
    if shop_open or blocked:
        return .45
    elapsed = state.get("time")
    if elapsed is not None and 0 <= elapsed < 22:
        return .32
    if state.get("dead") or (elapsed is not None and 0 <= elapsed < 45):
        return .70
    return 1.70


class Monitor:
    def __init__(self, *, start_workers=True):
        self.pending = SimpleQueue()
        self.stop = Event()
        self.ocr_wake = Event()
        self.check_cards_until = 0.0
        self.latest = {"phase": "Offline"}
        self.names = []
        self.ocr_enabled = True
        self.scan_error = False
        self.found = None
        self.shop_sample = None
        self.on_detection = None
        if not start_workers:
            return
        for job in (self._client, self._ocr, self._fast_shop):
            Thread(target=job, daemon=True).start()

    def _client(self):
        api = LeagueClient()
        previous = None
        last_live = None
        try:
            while not self.stop.is_set():
                delay = 1.15
                try:
                    state = api.poll()
                    if state.get("mayhem_variant") == "classic":
                        state["mayhem"] = False
                    changes = _live_changes(state)
                    if changes is not None or _waiting_for_live(state):
                        delay = .35
                    self.pending.put(("latest", state))
                    if changes is not None and (_bonus_round(last_live, state)
                                                or _possible_anvil(last_live, state)):
                        self._check_cards(time.monotonic())
                    last_live = state if changes is not None else None
                    if changes != previous:
                        previous = changes
                        self._notify()
                except Exception as exc:
                    logging.warning("客户端读取失败 %s", type(exc).__name__)
                    self.pending.put(("latest", {"phase":"Offline","notice":"客户端暂不可读"}))
                self.stop.wait(delay)
        finally:
            api.close()

    def _notify(self):
        notify = getattr(self, "on_detection", None)
        if notify is None:
            return
        try:
            notify()
        except Exception as exc:
            logging.warning("识别通知失败 %s", type(exc).__name__)

    def _set_detection(self, result):
        """先发布完整样本，再通知 UI。重复识别同一画面只刷新时间。"""
        previous = self.found
        self.found = result
        if (previous and previous[1:]) != (result and result[1:]):
            self._notify()

    def _check_cards(self, now):
        self.check_cards_until = now + 2.5
        self.ocr_wake.set()

    def _set_shop(self, at, cid, opened):
        previous = self.shop_sample
        if opened is None:
            # 遮挡一两帧不算关店。超时后让文字识别接管。
            if previous and (cid != previous[1] or at - previous[0] >= 2.5):
                self.shop_sample = None
                self._notify()
            return
        changed = (not previous or previous[1:3] != (cid, opened)
                   or at - previous[0] >= SHOP_FRESHNESS)
        self.shop_sample = (at, cid, opened, at if changed else previous[3])
        if changed:
            self._notify()
            if previous and previous[1:3] == (cid, True) and not opened:
                self._check_cards(at)

    def _fast_shop(self):
        """独立检查局内商店框线。文字识别耗时较长，不能堵住开关店。"""
        scanner = None
        delay = .2
        try:
            while not self.stop.wait(delay):
                state = self.latest
                cid = state.get("champion")
                if not (self.ocr_enabled and cid and state.get("live") and state.get("mayhem")
                        and not state.get("choices")):
                    self._set_shop(time.monotonic(), None, None)
                    if scanner and not (self.ocr_enabled and _waiting_for_live(state)):
                        scanner.close()
                        scanner = None
                    delay = .2
                    continue
                try:
                    if scanner is None:
                        from ocr import Scanner
                        scanner = Scanner()
                    started = time.monotonic()
                    opened = scanner.fast_shop()
                    duration = time.monotonic() - started
                    self._set_shop(started, cid, opened if duration < SHOP_FRESHNESS else None)
                    delay = max(.035, SHOP_PERIOD - duration)
                except Exception as exc:
                    logging.warning("商店快速检测不可用 %s", type(exc).__name__)
                    self._set_shop(time.monotonic(), None, None)
                    if scanner:
                        scanner.close()
                        scanner = None
                    delay = 5
        finally:
            if scanner:
                scanner.close()

    def _wait_for_ocr(self, delay):
        self.ocr_wake.wait(delay)
        self.ocr_wake.clear()
        return self.stop.is_set()

    def _ocr(self):
        scanner = None
        delay = .3
        try:
            while not self._wait_for_ocr(delay):
                delay = .35
                state = self.latest
                if not (self.ocr_enabled and state.get("live") and state.get("mayhem")
                        and state.get("champion")):
                    self._set_detection(None)
                    if self.ocr_enabled and _waiting_for_live(state):
                        # 2999 短暂失联时保留已预热的识别进程，不采样。
                        delay = .12
                        continue
                    if scanner and not (self.ocr_enabled and state.get("live") and state.get("mayhem")):
                        scanner.close()
                        scanner = None
                    continue
                try:
                    if scanner is None:
                        from ocr import Scanner
                        scanner = Scanner()
                    started = time.monotonic()
                    clock = state.get("time")
                    opening = (clock is not None and 0 <= clock < 22
                               and not state.get("items") and not state.get("dead"))
                    priority = started < self.check_cards_until or bool(state.get("choices"))
                    scanner.bonus_level = (state.get("level") or 0) >= 21
                    names, shop_open = scanner.probe(self.names, cards_first=opening or priority)
                    if shop_open is None:
                        self._set_detection(None)
                        continue
                    cards = scanner.stat_cards
                    slots = scanner.choice_slots if names else ()
                    pending = scanner.ambiguous_slot if len(names)+1==len(slots) else None
                    buttons = scanner.reroll_slots if len(names)==len(slots) and names else ()
                    self._set_detection((started, state["champion"], names, shop_open, scanner.blocked,
                                         cards, slots, pending, buttons))
                    period = _probe_period(state, names or cards, shop_open, scanner.blocked)
                    if cards or names:
                        # 重抽动画会短暂清空标题。接着检查，避免一次空帧就退回战斗间隔。
                        self.check_cards_until = max(self.check_cards_until, started + 1.25)
                    elif priority:
                        period = min(.32, period)
                    # 采样与识别用时计入本轮，慢帧后仍留空隙，不追赶漏掉的轮次。
                    delay = max(.10, period - (time.monotonic() - started))
                    self.scan_error = False
                except Exception as exc:
                    logging.warning("文字识别失败 %s", type(exc).__name__)
                    self._set_detection(None)
                    self.scan_error = True
                    delay = 12
        finally:
            if scanner:
                scanner.close()

    def current(self):
        while not self.pending.empty():
            attr, value = self.pending.get()
            setattr(self, attr, value)
        state = self.latest.copy()
        result = self.found
        if not (self.ocr_enabled and state.get("live") and state.get("mayhem")):
            return state
        now = time.monotonic()
        sample = getattr(self, "shop_sample", None)
        if sample and sample[1] != state.get("champion"):
            sample = None
        # 接口可能已给出候选牌。只在画面与其逐格一致时补入本帧按钮，绝不覆盖接口标题。
        if (result and len(result) > 8 and result[1] == state.get("champion")
                and now - result[0] < .80 and not any(result[3:6])
                and not (sample and sample[2] and result[0] < sample[3])
                and isinstance(result[8], tuple) and len(result[8]) in (3,4)
                and len(result[8]) == len(result[6])
                and tuple(result[6]) == tuple(state.get("choices") or result[2])):
            state["reroll_slots"] = result[8]
        if state.get("choices"):
            return state
        if result:
            at, cid, names, opened = result[:4]
            blocked = len(result) > 4 and result[4]
            cards = result[5] if len(result) > 5 else []
            # 从采样开始算有效期，避免迟到的结果在卡片选完后才弹出。
            ttl = .80 if names or cards else 1.10 if opened else 1.60 if blocked else 2.50
            if cid == state.get("champion") and now - at < ttl:
                if blocked:
                    state["ocr_blocked"] = True
                    return state
                # 不让开关店之前采集的 OCR 帧在返回时盖掉新状态。
                if not sample or at >= sample[3]:
                    state["shop_open"] = opened
                if not (sample and sample[2] and at < sample[3]):
                    if len(cards) == 3:
                        state.update(stat_cards=cards, ocr=True)
                    elif len(names) >= 2:
                        state.update(choices=names, ocr=True)
                        if len(result) > 6 and isinstance(result[6], tuple) and len(result[6]) in (3,4):
                            state["choice_slots"] = result[6]
                            if len(result)>7 and isinstance(result[7],tuple) and len(names)+1==len(result[6]):
                                state["ambiguous_slot"] = result[7]
        if sample and now - sample[0] < SHOP_FRESHNESS:
            # 商店被拖到屏幕一侧时，仍接受最近一次开关之后的明确文字证据。
            if sample[2]:
                state["shop_open"] = True
            elif not state.get("shop_open"):
                state["shop_open"] = False
                state["shop_confirmed_closed"] = True
        return state


STEPS = ("模拟选人", "模拟升级", "模拟三选一", "模拟商店", "模拟属性加成", "终局复盘")


def rehearsal(last, actual, step):
    """只有终局是实际数据。早期局面用终局的部分物品和阵容做沙盒测试。"""
    if step < 0:
        return actual
    base = last or dict(champion=14, allies=[22, 223, 134, 42], enemies=[75, 875, 161, 200, 11],
                        items=[3084, 3748, 2501, 3110, 3083], enemy_items=[3084, 3084, 2501, 6653],
                        time=1260, level=18, augments=["豪猪", "史上最大雪球", "史莱姆时间"])
    cid = base["champion"]
    state = dict(base, phase="InProgress", demo=STEPS[step], live=True, mayhem=True, queue=2400,
                 recent=actual.get("recent", {}), mastery=actual.get("mastery", {}))
    state["recent_full"]=actual.get("recent_full",state["recent"])
    if step == 0:
        options = [cid, *actual.get("recent", {}), 157, 99, 22, 1, 103, 145, 51, 4, 11]
        state.update(phase="ChampSelect", candidates=list(dict.fromkeys(
            c for c in options if c not in base.get("allies", [])))[:7], live=False)
    elif step < 4:
        state.update(level=6, time=188, items=[], enemy_items=[],
                     skills={"Q":2, "W":2, "E":1, "R":0}, augments=[])
        if step == 2:
            state["choices"] = list(dict.fromkeys(base.get("augments", []) +
                                                 ["歌利亚巨人", "秘术冲拳", "珠光护手"]))[:3]
        if step == 3:
            state.update(items=[k for k in base.get("items", []) if 1000 <= k < 100000][:1],
                         dead=True, shop_open=True, time=516, gold=2340,
                         skills={}, level=11, enemy_items=base.get("enemy_items", [])[:10])
    elif step == 4:
        state.update(level=18, time=1110, stat_cards=[
            dict(name="技能急速", value=11, percent=False),
            dict(name="法术强度", value=15, percent=False),
            dict(name="攻击力", value=11, percent=False)])
    elif not last:
        state.update(demo="模拟终局")
    return state
