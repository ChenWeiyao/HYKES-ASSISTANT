"""一次选择只在首组三张完整可见时给同阶刷新估算。无按键监听。"""
from __future__ import annotations
from scoring import PRIOR_GAMES, weighted_score

# 用户关注的组合始终优先，同样要求对应英雄有足够的同版本选取记录。
WATCH = {157:1058, 777:1058, 11:1058, 114:1058, 13:2123, 246:2123}
TIER = {"白银", "黄金", "棱彩"}


class OfferTracker:
    """跟踪本局见过的卡和本轮变动。短暂遮挡或少一列不会重置刷新状态。"""

    def __init__(self):
        self.reset()

    def reset(self):
        self.cid = None
        self.clock = 0
        self.seen = set()
        self.slots = ("", "", "")
        self.changed = False
        self.last = None
        self.stage = None
        self.level_band = None

    def observe(self, state, now):
        if state.get("demo") or state.get("replay"):
            return None
        if state.get("phase") not in ("InProgress","Reconnect","Offline","GameStart","WaitingForStats"):
            self.reset()
            return None
        if not state.get("live") or not state.get("mayhem") or not state.get("champion"):
            return None
        cid, clock = state["champion"], state.get("time")
        if cid != self.cid or (clock is not None and clock + 10 < self.clock):
            self.reset()
        self.cid = cid
        if clock is not None:
            self.clock = clock
        if state.get("manual") or state.get("ocr_blocked"):
            return None
        names = state.get("choices") or []
        if len(names) not in (2,3):
            return None
        slots = tuple(state.get("choice_slots") or names)
        if len(slots) != 3 or [s for s in slots if s] != list(names) or len(set(names)) != len(names):
            return None
        band = 1 + sum((state.get("level") or 0) >= n for n in (7,11,15))
        # 普通轮按等级约束统计池。明星卡等额外轮同样可以出现，不设四轮上限。
        disjoint = not set(names).intersection(self.slots)
        new_round = self.last is None or (disjoint and (
            now - self.last > 2.0 or self.level_band != band or state.get("new_offer") is True))
        if new_round:
            self.stage = band if self.level_band != band else None
            self.level_band = band
            self.changed = False
            self.slots = slots
        else:
            if any(old and new and old != new for old, new in zip(self.slots, slots)):
                self.changed = True
            self.slots = tuple(new or old for old, new in zip(self.slots, slots))
        self.last = now
        self.seen.update(names)
        if state.get("rerolled"):
            self.changed = True
        if len(names) != 3 or self.changed or state.get("golden_reroll"):
            return None
        return dict(stage=self.stage, seen=tuple(sorted(self.seen)))


def estimate_reroll(state, hero, details, catalog, key):
    """以当前英雄同阶历史可见池作等权、不放回估算，选取率不参与抽取概率。"""
    round_info = state.get("unrolled")
    names = state.get("choices") or ()
    if (not round_info or len(names) != 3 or state.get("manual")
            or state.get("rerolled") or state.get("golden_reroll")):
        return None
    baseline = (hero.get("records", {}).get("aramkit") or {}).get("win")
    if type(baseline) not in (int, float) or not 0 <= baseline <= 100:
        return None
    data = details.get("aramkit") or {}
    observed = {key(a["name"]):a for a in data.get("augments", [])
                if a.get("name") and (a.get("n") or 0) > 0 and a.get("tier") in TIER}
    current = {key(s) for s in names}
    tiers = {(observed.get(k) or catalog.get(k) or {}).get("tier") for k in current}
    if len(current) != 3 or len(tiers) != 1 or not tiers <= TIER:
        return None
    tier = next(iter(tiers))
    stage = round_info.get("stage")
    exclude = {key(s) for s in (*round_info.get("seen", ()), *(state.get("augments") or ()))}
    exclude.update(current)
    pool = []
    for label, row in observed.items():
        if label in exclude or row["tier"] != tier:
            continue
        eligible = row.get("available_stages")
        if eligible == [] or (stage and eligible is not None and stage not in eligible):
            continue
        # 可用阶段包括部分只能间接获得的牌。只统计这一英雄在本轮有样本的牌。
        if stage and "stages" in row and not (row["stages"].get(str(stage), {}).get("n") or 0):
            continue
        pool.append(row)
    # 不把只给出热门前几项的榜单当完整卡池。
    if len(pool) < 15:
        return None
    watched = WATCH.get(state.get("champion"))
    if watched and any(observed.get(k,{}).get("id") == watched for k in current):
        return None
    current_max = max(observed.get(k,{}).get("win") or 0 for k in current)
    qualified = []
    for row in pool:
        win, n = row.get("win"), row["n"]
        if type(win) not in (int, float) or not baseline < win <= 100 or n < 1000:
            continue
        gain = win - baseline
        target = watched is not None and row.get("id") == watched
        # 未点名的目标只展示有明显差距的组合，并对小样本打折。
        conservative = gain * n / (n + PRIOR_GAMES)
        if not target and (conservative < 5 or current_max >= win):
            continue
        qualified.append((target, weighted_score(row, baseline), row))
    if not qualified:
        return None
    _, _, target = max(qualified, key=lambda x:x[:2])
    count = len(pool)
    return dict(name=target["name"], tier=tier, pool=count, stage=stage, n=target["n"],
                win=target["win"], delta=round(target["win"] - baseline, 2),
                single=100/count, three=300/count)
