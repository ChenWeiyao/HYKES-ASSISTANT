"""任务装备与在做的成装共用一份实际背包，每次购买或撤销后重新计算。"""
from collections import Counter
from dataclasses import dataclass
from itertools import permutations
from component_plan import _cost, _valid_recipe
from gear_rules import REWARDS, TARGETS, TRACKED, canonical, short_name


def _tasks(state, items):
    owned = {items.get(i) for i in state.get("items", ())}
    for name in dict.fromkeys(map(canonical, state.get("augments") or ())):
        if name not in REWARDS:
            continue
        reward, parts = REWARDS[name]
        if reward in owned:
            continue
        rule = state.get("gear_rules", {}).get(name)
        if rule is not None:
            if not rule:
                continue
            parts = rule.get("parts", [])
        missing = [p for p in parts if p not in owned]
        if missing or not parts:
            yield name, missing


def quest_status(state, items):
    rules = state.get("gear_rules", {})
    for name, need in _tasks(state, items):
        return "还需 " + "、".join(need) if need else rules.get(name, {}).get("progress","参与击杀 18 次")
    chosen = set(state.get("augments") or ())
    owned = {items.get(key) for key in state.get("items", ())}
    if "钢化你心" in chosen and "心之钢" in owned:
        return rules.get("钢化你心", {"progress":"心之钢目标 300 层"}).get("progress","")
    if "时光发条：心之钢" in chosen and "心之钢" not in owned:
        return "额外生命达 750 领心之钢"
    if "海克斯核心" in chosen and any("海克斯核心" in n for n in owned if n):
        return "可在商店升级核心"
    return ""


@dataclass
class Purchase:
    key: int
    price: int
    due: int
    used: Counter

    @property
    def credit(self):
        return self.price - self.due


def _buy(key, stock, meta):
    """模拟合成一件。调用方先校验配方，后续不能重复使用刚刚消耗的散件。"""
    rest = stock.copy()
    cost = _cost(key, rest, meta)
    if sum(rest.values()) >= 6:
        return None
    step = Purchase(key, meta[key]["priceTotal"], cost, stock - rest)
    rest[key] += 1
    return step, rest


def _orders(keys, stock, meta):
    # 最多三件。按可放入物品栏的顺序排列，未来赠品只在实际入包后才折价。
    for order in permutations(keys):
        bag = stock
        steps = []
        for key in order:
            result = _buy(key, bag, meta)
            if not result:
                break
            step, bag = result
            steps.append(step)
        else:
            yield steps


def _fit(name, style, roles, counters):
    if name == "璀璨回响" and "法师多" in counters:
        return "先补魔抗"
    if name == "日炎圣盾" and ("射手多" in counters or "防突进" in counters):
        return "先补护甲"
    if name == "中娅沙漏" and "防突进" in counters:
        return "先防突进"
    if name == "巨型九头蛇" and (style == "tank" or "坦克" in roles):
        return "优先生命值"
    if name == "贪欲九头蛇" and style in ("ad", "crit", "on_hit", "bruiser"):
        return "优先续航"
    if name == "亵渎九头蛇" and (style == "lethality" or "刺客" in roles):
        return "优先穿甲"
    return ""


def plan_quest(state, items, meta, builds, hero, counters):
    """只比较已选强化。任务要求全部买齐，单件联动只取一个目标。"""
    inventory = state.get("items")
    active = set(state.get("augments") or ())
    rules = state.get("gear_rules", {})
    if (not (active.intersection(TRACKED) or rules) or not meta
            or not isinstance(inventory, (list, tuple)) or len(inventory) > 6):
        return None
    stock = Counter(inventory)
    equipped = {items.get(k) for k in inventory}
    for reward, parts in REWARDS.values():
        if reward in equipped:
            equipped.update(parts)
    gold = state.get("gold")
    gold = gold if type(gold) is int and gold >= 0 else 0
    by_name = {}
    for key, item in items.items():
        if meta.get(key, {}).get("isFinal") and meta[key].get("acquisition", "shop") == "shop":
            by_name.setdefault(item, []).append(key)
    style, roles = state.get("style_key"), hero.get("roles") or ()
    unlocked = {n:rules[n].get("targets", ()) if n in rules else TARGETS[n]
                for n in sorted(active) if n in TARGETS or n in rules}
    linked = set().union(*unlocked.values()) if unlocked else set()
    shared = linked.intersection(p for _,need in _tasks(state,items) for p in need)
    preference = {b.get("target_id") for b in builds[:3]}

    def fit(step):
        name = items[step.key]
        if name in shared and name in ("中娅沙漏", "贪欲九头蛇"):
            return "同时触发升级"
        if "升级：耀光" in active:
            if name == "冰脉护手" and (style == "tank" or not style and "坦克" in roles):
                return "咒刃补护甲"
            if name in ("巫妖之祸", "黄昏与黎明") and (style == "ap" or not style and "法师" in roles):
                return "法强咒刃"
            if name == "夺萃之镰" and (style == "crit" or not style and "射手" in roles):
                return "暴击咒刃"
            if name == "三相之力" and (style in ("bruiser","ad","on_hit") or not style and "战士" in roles):
                return "普攻咒刃"
        return _fit(name, style, roles, counters)

    def rank(steps):
        first = steps[0]
        # 同次能做出来的装备优先，再考虑双重联动、实际合成价及阵容。
        linked_bonus = 600 if fit(first) == "同时触发升级" else 500 if fit(first) else 0
        return (first.due > gold, first.due - linked_bonus, -first.credit,
                first.key not in preference, sum(s.due for s in steps), tuple(s.due for s in steps))

    def valid(item):
        candidates = by_name.get(item, ())
        return len(candidates) == 1 and _valid_recipe(candidates[0], meta)

    def order(keys, bag):
        return min(_orders(keys, bag, meta), key=rank, default=None)

    options = []
    def add(group, name, names):
        if not all(valid(n) for n in names):
            return
        keys = [by_name[n][0] for n in names]
        steps = order(keys, stock)
        if steps:
            options.append((group, name, keys, steps))

    for name, need in _tasks(state, items):
        if need:
            add(0, name, need)

    for name, alternatives in unlocked.items():
        repeat = name in ("黑切联盟", "真正的永恒")
        if name == "钢化你心" and "时光发条：心之钢" in active:
            continue
        # 持有任一件咒刃/献祭装备就不再建议另一件，除非多件任务要求。
        if not repeat and equipped.intersection(alternatives):
            continue
        for part in alternatives:
            if not valid(part):
                continue
            key = by_name[part][0]
            if repeat and stock[key]:
                # 允许重复购买不代表要填满六个格子。已有下一件材料才继续。
                if not stock.keys() & set(meta[key].get("from") or ()):
                    continue
            if name == "升级：耀光" and not any(items.get(k) == "耀光" for k in meta[key].get("from") or ()):
                continue
            add(1, name, [part])

    # 首件强化只在没有传说装备时介入，按当前流派的可靠路线先做核心，跳过鞋子。
    def legend(key):
        info = meta.get(key, {})
        return (info.get("isFinal") and "Boots" not in (info.get("categories") or ())
                and key != 1111 and 1001 not in (info.get("from") or ())
                and info.get("acquisition") != "conditional")

    first_rule = next((name for name in ("命运之武器", "尊我为王") if name in active and (name not in rules or rules[name].get("first"))), None)
    if first_rule and not any(map(legend, inventory)):
        for build in builds:
            core = next((n for n in build["remaining"] if valid(n) and legend(by_name[n][0])), None)
            if core:
                add(2, first_rule, [core])
                break
    if not options:
        return None
    group, name, keys, steps = min(options, key=lambda x: (x[0], len(x[2]), rank(x[3])))
    first = steps[0]
    finishing = group == 0 and len(steps) == 1
    if group == 2:
        why = "首件传说不可出售" if name == "命运之武器" else "带传说装进敌方门"
    elif group == 1:
        why = "尽早开始叠层" if name == "钢化你心" else fit(first) or short_name(name)+"联动"
        if name == "升级：耀光" and "耀光" in equipped:
            why = "已有耀光，继续合成"
    elif first.due <= gold:
        why = "这次可完成任务" if finishing else "现在可合任务装"
    elif finishing:
        why = "只缺最后一件"
    elif fit(first):
        why = fit(first)
    elif first.credit:
        why = f"已有散件抵 {first.credit:,} 金"
    else:
        why = "成装可领提亚马特" if name == "终极九头蛇" else "先做任务装"

    # 只有无法转作任务的投入才支持延后任务。任务已到最后一步时提高收尾门槛。
    old = builds[0].get("target_id") if builds else None
    finish_old = False
    if (group < 2 and old and old not in keys and not stock[old] and first.due > gold
            and legend(old) and _valid_recipe(old, meta)):
        original = _buy(old, stock, meta)
        if original:
            prior, after = original
            reusable = sum((s.used for s in steps), Counter())
            exclusive = prior.used - reusable
            invested = sum(meta[k]["priceTotal"] * n for k, n in exclusive.items())
            # 已可合成，或再攒约一把长剑的钱即可合成且已投入过半。
            close = prior.due <= gold or (prior.due <= gold + 350 and prior.credit * 2 >= prior.price)
            lead = first.due - prior.due
            if (invested and close and lead >= (800 if finishing else 450 if group == 0 else 250)
                    and (prior.credit * 3 >= prior.price or sum(prior.used.values()) >= 2)):
                then = order(keys, after)
                if then:
                    finish_old = True
                    steps = [prior, *then]
                    why = ("现在可合，随后转"+("任务" if group == 0 else "联动装") if prior.due <= gold
                           else f"差 {prior.due-gold:,} 金，先收尾")
    first = steps[0]
    kind = "先收尾" if finish_old else ("先做任务", "强化联动", "首件传说")[group]
    return dict(name=name, target_id=first.key, remaining=[items[s.key] for s in steps],
                due=first.due, credit=first.credit, finish_old=finish_old, reason=why,
                allow_duplicate=bool(stock[first.key] and name in ("黑切联盟","真正的永恒")), kind=kind)
