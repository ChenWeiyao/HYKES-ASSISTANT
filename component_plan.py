"""根据当前背包和商店配方，为选定路线的下一件成装挑选一个可买的散件。"""
from collections import Counter


def _valid_recipe(key, meta, ancestors=()):
    """价格不完整、配方循环或包含非商店装备时，无法可靠估算实付金额。"""
    if type(key) is not int or key in ancestors:
        return False
    row = meta.get(key) or {}
    price = row.get("priceTotal")
    parts = row.get("from") or ()
    if (type(price) is not int or price <= 0 or not isinstance(parts, (list, tuple))
            or row.get("acquisition", "shop") != "shop" or not row.get("purchasable", True)
            or row.get("transformFrom") or (ancestors and row.get("isFinal"))):
        return False
    return (all(_valid_recipe(part, meta, ancestors + (key,)) for part in parts)
            and sum(meta[part]["priceTotal"] for part in parts) <= price)


def _cost(key, stock, meta, missing=None):
    """扣除实际能消耗的原料。已有中间件时不再展开其子树。"""
    cost = meta[key]["priceTotal"]
    for part in meta[key].get("from") or ():
        credit = meta[part]["priceTotal"]
        if stock[part]:
            stock[part] -= 1
        else:
            if missing is not None:
                missing[part] = None
            credit -= _cost(part, stock, meta, missing)
        cost -= credit
    return cost


def recommend_component(build, state, items, meta):
    """只补当前目标。能直接买成装、买不起配件或依据不足时不额外提示。"""
    todo = build.get("remaining") or []
    gold = state.get("gold")
    inventory = state.get("items")
    if (not todo or not meta or type(gold) is not int or gold <= 0
            or not isinstance(inventory, (list, tuple)) or len(inventory) > 6):
        return None
    target = build.get("target_id")
    if target is None:
        matches = [key for key, name in items.items() if name == todo[0]]
        if len(matches) != 1:
            return None
        target = matches[0]
    if not _valid_recipe(target, meta) or items.get(target) != todo[0]:
        return None
    if not build.get("allow_duplicate") and any(
            target == i or target == meta.get(i, {}).get("transformFrom") for i in inventory):
        return None
    # 一双鞋已经升级后，不能再为另一双鞋推荐原料。
    if 1001 in (meta[target].get("from") or ()) and any(
            1001 in (meta.get(i, {}).get("from") or ()) for i in inventory):
        return None

    stock = Counter(inventory)
    missing = {}
    required = _cost(target, stock.copy(), meta, missing)
    if gold >= required:
        return None

    best = None
    priority = ()
    for part in missing:
        name = items.get(part)
        # 不同分支可能共用长剑等原料。每次只模拟买一件，按商店实际能用的背包重算。
        after = stock.copy()
        cost = _cost(part, after, meta)
        if not name or not 0 < cost <= gold:
            continue
        consumed = len(inventory) - sum(after.values())
        after[part] += 1
        if sum(after.values()) > 6 or _cost(target, after, meta) != required - cost:
            continue
        # 先合已有材料，优先腾出物品栏，再尽量推进当前成装。同分按原配方顺序。
        rank = (consumed, cost)
        if rank > priority:
            priority = rank
            best = dict(name=name, cost=cost, target=todo[0],
                        reason="合成已有散件" if consumed else "成装配件")
    return best
