"""按英雄及当前剩余次数提示高胜率搭配，计算至少刷到其中一张的概率。"""
from __future__ import annotations

from math import comb

from playstyle import style_effect
from scoring import PRIOR_GAMES, sample_ok, valid_rate, weighted_score

TIER = {"白银", "黄金", "棱彩"}
EXTRA = "属性叠属性叠属性！"
MIN_LIFT = 2.0
MIN_TARGET_WIN = 60.0  # 比较选取后的原始胜率，包括恰好 60%，不按显示值取整。
MIN_LEAD = 3.0
STAGE_WEIGHT = .35


def high_win(row):
    """对照该英雄选取后的同版本原始胜率，不能用显示值或阶段胜率代替。"""
    return valid_rate(row.get("win")) and row["win"] > 65 and (row.get("n") or 0) > 0


class OfferTracker:
    """标题、刷新按钮必须来自同一组卡。按卡位消耗，切轮重置次数，整局排除已见牌。"""

    def __init__(self):
        self.reset()

    def reset(self):
        self.cid = self.game = self.last = self.stage = self.level_band = None
        self.clock = 0
        self.seen = set()
        self.slots = ("", "", "")
        self.used = [0] * 3
        self.saw_disabled = False
        self.last_read = None
        self.pending_full = None
        self.bonus = self.pending_bonus = self.had_bonus = False
        self.uncertain = False

    def observe(self, state, now):
        if state.get("demo") or state.get("replay"):
            return None
        if state.get("phase") not in ("InProgress","Reconnect","Offline","GameStart","WaitingForStats"):
            self.reset()
            return None
        if not state.get("live") or not state.get("mayhem") or not state.get("champion"):
            return None
        cid, clock = state["champion"], state.get("time")
        game = state.get("gameId") or state.get("game_id")
        if (cid != self.cid or (game and self.game and self.game != game)
                or (clock is not None and clock + 10 < self.clock)):
            self.reset()
        self.cid, self.game = cid, game or self.game
        if clock is not None:
            self.clock = clock
        # 中途启动时背包里有这张牌，不能证明下一轮还享有额外刷新。
        if EXTRA in (state.get("augments") or ()) and not self.had_bonus:
            self.pending_bonus = EXTRA in self.slots
            self.had_bonus = True
        if any(state.get(k) for k in ("manual","ocr_blocked","ocr_error","stat_cards","scan_error")):
            return None
        names = state.get("choices") or []
        if len(names) not in (2,3,4):
            return None
        slots = tuple(state.get("choice_slots") or names)
        count = len(slots)
        if count not in (3,4) or [s for s in slots if s] != list(names) or len(set(names)) != len(names):
            return None
        band = 1 + sum((state.get("level") or 0) >= n for n in (7,11,15))
        buttons = state.get("reroll_slots")
        readable = isinstance(buttons, (list,tuple)) and len(buttons)==count
        # 明星卡可能无间隔地紧接普通轮。整排全换且已用的按钮恢复，可提前认作新轮。
        full = len(names)==count and readable and all(v is True for v in buttons)
        disjoint = not set(names).intersection(self.slots)
        # 上一轮直接选牌时没有灰按钮。等待新标题及其按钮稳定，避免把换牌动画当作新轮。
        if not full or slots != self.slots:
            self.pending_full = (slots,now) if full and disjoint and not self.bonus else None
        confirmed = (self.pending_full and self.pending_full[0] == slots
                     and now - self.pending_full[1] >= .30)
        new_round = self.last is None or len(self.slots)!=count or confirmed or (disjoint and (
            now - self.last > 2.0 or self.level_band != band or self.pending_bonus or (self.saw_disabled and full)
            or not set(self.slots).isdisjoint(state.get("augments") or ())
            or state.get("new_offer") is True))
        if new_round:
            self.pending_full = None
            self.stage = band if self.level_band != band else None
            self.level_band = band
            self.bonus, self.pending_bonus = self.pending_bonus, False
            self.used = [0] * count
            self.saw_disabled = False
            self.last_read = None
            self.uncertain = False
            self.slots = slots
        else:
            for i, (old, new) in enumerate(zip(self.slots, slots)):
                if old and new and old != new:
                    self.used[i] += 1
            self.slots = tuple(new or old for old, new in zip(self.slots, slots))
        self.last = now
        self.seen.update(names)
        if state.get("golden_reroll") or (state.get("rerolled") and not any(self.used)):
            self.uncertain = True
        if self.uncertain or len(names) != count:
            return None
        # 布尔值来自按钮，整数只接受明确的逐格计数。看不清时不假定还有三次。
        if not readable:
            return None
        # 鼠标悬停会盖住一枚箭头。仅同一组三个标题、另外两格相符且证据仍新鲜时沿用。
        # 部分结果不能延长有效期，换牌后更不能继承上一组的次数。
        if None in buttons:
            if buttons.count(None) != 1 or not self.last_read:
                return None
            at, old_slots, old_buttons = self.last_read
            if (now-at > .65 or slots != old_slots
                    or any(v is not None and v != b for v,b in zip(buttons,old_buttons))):
                return None
            buttons = old_buttons
        elif all(type(b) is bool for b in buttons):
            self.last_read = now, slots, tuple(buttons)
        self.saw_disabled |= any(v is False for v in buttons)
        remaining = 0
        for used, button in zip(self.used, buttons):
            if type(button) is bool:
                if button:
                    left = 1 + int(self.bonus) - used
                    if left <= 0:  # 换牌动画或未知额外次数，与当前标题冲突
                        return None
                    remaining += left
            elif type(button) is int and 0 <= button <= 2:
                remaining += button
            else:
                return None
        if not remaining:
            return None
        return dict(stage=self.stage, seen=tuple(sorted(self.seen)), remaining=remaining)


def _rating(row, base, stage, state):
    """英雄总样本和同阶段样本分别打分，不把选取率当作系统发牌概率。"""
    def lift(record):
        n = record["n"]
        return (record["win"] - base) * n / (n + PRIOR_GAMES)

    score = weighted_score(row, base)
    gain = lift(row)
    current = row.get("stages", {}).get(str(stage)) if stage else None
    if (current and current.get("n") and sample_ok(current)
            and valid_rate(current.get("win")) and valid_rate(current.get("pick"))):
        score += STAGE_WEIGHT * (weighted_score(current, base) - score)
        gain += STAGE_WEIGHT * (lift(current) - gain)
        if current["win"] <= base:
            gain = 0
    # 仅在出装已经锁定时修正，避免开局默认流派左右统计结论。
    if state.get("augment_relevance", 1.) < 1:
        change, _ = style_effect(state.get("style_key"), state.get("champion"),
                                 row["name"]+" "+(row.get("description") or ""), state.get("crit_current"))
        score += change
        if change < 0:
            gain = 0
    return score, gain


def estimate_reroll(state, hero, details, catalog, key):
    """同英雄、同轮次、同阶，按已见牌排除后的候选池等权不放回估算。"""
    info = state.get("unrolled") or {}
    remaining = info.get("remaining")
    names = state.get("choices") or ()
    if (type(remaining) is not int or len(names) not in (3,4) or not 1 <= remaining <= 2*len(names)
            or state.get("manual") or state.get("golden_reroll") or state.get("rerolled")):
        return None
    record = hero.get("records", {}).get("aramkit") or {}
    base = record.get("win")
    if not valid_rate(base) or not sample_ok(record):
        return None
    data = details.get("aramkit") or {}
    observed = {key(a["name"]):a for a in data.get("augments", [])
                if a.get("name") and (a.get("n") or 0) > 0 and a.get("tier") in TIER}
    current = {key(s) for s in names}
    if len(current) != len(names) or not current <= observed.keys():
        return None
    offered = [observed[k] for k in current]
    tier = offered[0]["tier"]
    if any(a["tier"] != tier or not valid_rate(a.get("win")) or not valid_rate(a.get("pick"))
           or not (sample_ok(a) or high_win(a)) for a in offered):
        return None
    stage = info.get("stage")
    exclude = {key(s) for s in (*info.get("seen", ()), *(state.get("augments") or ()))}
    exclude.update(current)
    pool = []
    for label, row in observed.items():
        if label in exclude or row["tier"] != tier:
            continue
        eligible = row.get("available_stages")
        if eligible == [] or (stage and eligible is not None and stage not in eligible):
            continue
        if stage and "stages" in row and not (row["stages"].get(str(stage), {}).get("n") or 0):
            continue
        pool.append(row)
    # 超过 65% 的可出目标全列，综合分只决定顺序。小样本在浮窗中单独标注。
    targets = sorted((a for a in pool if high_win(a)),
                     key=lambda a: _rating(a,base,stage,state)[0], reverse=True)
    if not targets:
        if len(pool) < 15:
            return None
        best = max(_rating(a, base, stage, state)[0] for a in offered)
        highest = max(a["win"] for a in offered)
        qualified = []
        for row in pool:
            win, pick = row.get("win"), row.get("pick")
            if (not valid_rate(win) or win < MIN_TARGET_WIN or win <= max(base, highest) or row["n"] < 1000
                    or not valid_rate(pick) or pick < .5):
                continue
            score, gain = _rating(row, base, stage, state)
            if gain >= MIN_LIFT and score >= best + MIN_LEAD:
                qualified.append((score, row))
        if not qualified:
            return None
        targets = [max(qualified, key=lambda pair: pair[0])[1]]
    rows = [dict(name=a["name"], n=a["n"], win=a["win"], pick=a.get("pick"),
                 delta=round(a["win"]-base,2)) for a in targets]
    # 所有抽法减去全部未中的抽法。卡池不完整时只报候选，不报概率。
    chance = None
    if len(pool) >= 15:
        total = comb(len(pool),remaining)
        chance = 100 * (total - comb(len(pool)-len(rows),remaining)) / total
    return dict(**rows[0], targets=rows, tier=tier, pool=len(pool), stage=stage,
                remaining=remaining, chance=chance)
