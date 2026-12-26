"""比较暴击流出装和满暴后的边际收益。暴击数值统一使用百分点。"""
from collections import Counter
from math import isfinite


# 暴击换算、临时怒气或额外收益会改变 100% 上限的意义。
_SPECIAL = {22, 23, 157, 202, 235, 777}
# 育恩塔尔靠普攻叠层，阿塔玛随额外生命成长，毁坏仪式的部分增益会过期。
_VARIABLE = {3032, 3039, 123430}
# 海克斯大乱斗 25.24 通用规则，不能与英雄已有的暴击转换叠加。
_ADAPTIVE_PER_POINT = .75
_AD_PER_ADAPTIVE = .6


def _points(key, meta):
    n = meta.get(key, {}).get("critChance")
    return n if type(n) in (int, float) and 0 <= n <= 100 else None


def panel_crit(state):
    """即使英雄的暴击转换机制特殊，面板上的满暴仍可供强化比较使用。"""
    n = (state.get("combat") or {}).get("critChance")
    if type(n) in (int, float) and isfinite(n) and n >= 0:
        return round(100*n if 0 < n <= 1 else n, 3)
    return None


def mayhem_conversion(state):
    """对自带转换、临时暴击及特殊机制保守处理，不假设有第二份收益。"""
    return (state.get("mayhem") is True and bool(state.get("champion"))
            and state["champion"] not in _SPECIAL and 123430 not in (state.get("items") or ()))


def overflow_cost(state, meta):
    """按基础散件估算每点满暴后新增暴击的折价。只用于候选比较。"""
    if not mayhem_conversion(state) or (panel_crit(state) or 0) < 100:
        return 0.

    def unit(key, stat):
        row = meta.get(key, {})
        amount = row.get("stats", {}).get(stat)
        price = row.get("priceTotal")
        if amount and price and amount > 0 and price > 0:
            return price / amount
        return 0.

    crit = unit(1018, "暴击几率")
    ad, ap = unit(1036, "攻击力"), unit(1052, "法术强度")
    if not (crit and ad and ap):
        return 0.
    # 取两种自适应收益中较高的金币估值，避免过度惩罚，也不把两份属性相加。
    return max(0., crit - _ADAPTIVE_PER_POINT * max(_AD_PER_ADAPTIVE * ad, ap))


def retained_value(key, inventory, meta, loss):
    """从当前目标的总价中只扣本次新增暴击的折价。装备其他属性和被动保留。"""
    points = _points(key, meta)
    price = meta.get(key, {}).get("priceTotal")
    if not points or not price or key in _VARIABLE:
        return 1.
    credit = _credits(key, Counter(inventory), meta, {key})
    if credit is None:
        return 1.
    return max(0., 1 - max(0., points - credit) * loss / price)


def _current(state, inventory, meta):
    current = panel_crit(state)
    if current is not None:
        return current, "panel"
    values = [_points(k, meta) for k in inventory]
    if None in values or not inventory:
        return None, None
    # 面板缺失时只能给出装备的固定数值，不依据下限改动玩家的出装。
    return round(sum(values), 3), "items"


def _consume(key, stock, meta, seen):
    """先抵扣已持有的中间件。路径内同一件材料只允许抵扣一次。"""
    if key in seen:
        return None
    if stock[key]:
        stock[key] -= 1
        return _points(key, meta)
    return _credits(key, stock, meta, seen | {key})


def _credits(key, stock, meta, seen):
    credit = 0
    for child in meta.get(key, {}).get("from") or ():
        n = _consume(child, stock, meta, seen)
        if n is None:
            return None
        credit += n
    return credit


def _gains(build, inventory, meta, by_name):
    """仅模拟这一条路线，不合并其他候选。物品栏装不下的后续件不计入预算。"""
    stock = Counter(inventory)
    gains = []
    for i, name in enumerate(build.get("remaining") or []):
        key = (build.get("target_id") if i == 0 else None) or by_name.get(name)
        value = _points(key, meta)
        if value is None or key in _VARIABLE:
            return None
        used = _credits(key, stock, meta, {key})
        if used is None:
            return None
        if sum(stock.values()) >= 6:
            break
        stock[key] += 1
        gains.append(round(value-used, 3))
    return gains or None


def _rank(gains, gap, last_slot):
    """优先接近满暴。只差少量且还有空位时，允许先出不溢出的成装。"""
    total = sum(gains)
    distance = abs(gap-total)
    if last_slot and 0 < gap and total < gap:
        return (1, distance, 0)
    # 同一套组合中，满暴后不再优先买纯溢出的那一件。
    return (0, distance, max(0, gains[0]-gap))


def _ordered(rows, plans, gap, last_slot):
    if not rows or rows[0].get("parts") or not plans[id(rows[0])]:
        return rows
    # 同等已购路线证据内稳定排序。保留已买的散件和针对阵容的明确推荐。
    lead = rows[0]
    if lead.get("reason"):
        return rows
    # 补暴击时保留当前三件套的后续样本。只有下一件会溢出才跨到英雄通用件次。
    overflow = plans[id(lead)][0] > gap
    peers = [r for r in rows if r.get("matched", 0) == lead.get("matched", 0)
             and (overflow or r.get("evidence") == lead.get("evidence"))
             and not r.get("parts") and not r.get("reason") and plans[id(r)]]
    peers.sort(key=lambda r: _rank(plans[id(r)], gap, last_slot))
    ranked = iter(peers)
    indexes = {id(r) for r in peers}
    return [next(ranked) if id(r) in indexes else r for r in rows]


def _reason(budget):
    gap, left = budget["gap"], budget["remaining"]
    if budget["source"] == "items":
        return f"装备暴击 {budget['current']:g}%"
    if budget.get("adaptive"):
        return f'{budget["benefit"]} · +{budget["adaptive"]:g}自适应'
    if not gap:
        return "暴击已满" if not budget["replacement"] else "满暴 · 可换" + budget["replacement"]
    if budget["shard"]:
        when = "成型后" if left < gap else ""
        return f"{when}差{left:g}% · 锻体遇暴击可补"
    if budget["excess"]:
        return f"差{gap:g}% · 将溢出{budget['excess']:g}%"
    if not left:
        return f"差{gap:g}% · 本路线可满暴"
    if left < gap:
        return f"成型后差{left:g}%暴击"
    return f"暴击差{gap:g}%"


def _swap(old, chosen, plans, gap):
    """仅在确有过量、且新旧方案实际换件时，给出一对可核对的装备名称。"""
    if not old or not chosen or old[0] is chosen[0]:
        return "", ""
    before, after = plans[id(old[0])], plans[id(chosen[0])]
    if not before or not after or sum(before) <= gap or sum(after) >= sum(before):
        return "", ""
    a = dict(zip(old[0]["remaining"], before))
    b = dict(zip(chosen[0]["remaining"], after))
    for item in a:
        if item not in b and a[item] > 0:
            for alt in b:
                if alt not in a and b[alt] < a[item]:
                    return item, alt
    return "", ""


def plan_crit(state, items, meta, paths, singles, is_crit):
    """返回两组候选及预算。只用首选路线的净增量，绝不预支未来的暴击碎片。"""
    if state.get("champion") in _SPECIAL:
        return paths, singles, None
    if not is_crit and not (mayhem_conversion(state) and (panel_crit(state) or 0) >= 100):
        return paths, singles, None
    meta = meta or {}
    inventory = state.get("items") or []
    current, source = _current(state, inventory, meta)
    if current is None:
        return paths, singles, None
    gap = max(0, round(100-current, 3))
    finished = sum(bool(meta.get(i, {}).get("isFinal")) for i in inventory)
    full = finished >= 6
    by_name = {name: key for key, name in items.items()}
    plans = {id(r): _gains(r, inventory, meta, by_name) for r in [*paths, *singles]}
    # 与 guide.prefer_routes 一致，不能把另一条路线的候选叠加到当前预算。
    use_paths = bool(paths) and not (singles and singles[0].get("parts") and
                                    not paths[0].get("parts") and not paths[0].get("matched"))
    old = paths if use_paths else singles
    if source == "panel" and not full and 123430 not in inventory:
        paths = _ordered(paths, plans, gap, finished == 5)
        singles = _ordered(singles, plans, gap, finished == 5)
        # 整套推荐下一件纯溢出，但单件列表有已验证的无暴击替代品。
        if use_paths and singles and not paths[0].get("parts") and not paths[0].get("reason"):
            route = plans[id(paths[0])]
            single = plans[id(singles[0])]
            if route and single and route[0] > 2*gap and single[0] == 0 and (not gap or finished < 5):
                paths, use_paths = [], False
    chosen = paths if use_paths else singles
    gains = plans[id(chosen[0])] if chosen and not full else None
    projected = round(current + sum(gains or ()), 3)
    remaining = max(0, round(100-projected, 3))
    replaced, replacement = _swap(old, chosen, plans, gap)
    budget = dict(current=current, gap=gap, projected=projected,
                  remaining=remaining, excess=max(0, round(projected-100, 3)),
                  replacement=replacement, replaced=replaced, source=source, full=full,
                  shard=source=="panel" and remaining > 0 and (full or remaining <= 10))
    if source == "panel" and mayhem_conversion(state) and gains and gains[0] > gap:
        # 面板已计入散件。只解释下一件产生的新增溢出，不预支其余两件或已有收益。
        excess = round(gains[0] - gap, 3)
        target = chosen[0].get("target_id")
        benefit = {6673:"保命盾", 3031:"暴伤", 3033:"重伤", 3036:"穿甲"}.get(target, "溢出")
        budget.update(next_excess=excess, adaptive=round(excess * _ADAPTIVE_PER_POINT, 2),
                      benefit=benefit)
    budget["reason"] = _reason(budget)
    return paths, singles, budget
