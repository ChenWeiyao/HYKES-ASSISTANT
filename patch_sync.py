"""让普通海克斯大乱斗的词库、合成树与统计按客户端版本一起切换。"""
from gear_rules import canonical, version_rule, TRACKED
from guide import aug_key, catalog_of, compatible, version

MODE = "aram-mayhem"


def standard(data, patch):
    return bool(patch and version(data) == patch and data.get("mode", MODE) == MODE
                and "/aram-mayhem-classic" not in str(data.get("url", "")))


def mode_catalog(bundle, ranks, patch):
    """普通模式有场次的词条及同版 OP.GG 模式名单可用。综合图鉴仅补充同名说明。"""
    if not standard(bundle, patch) or bundle.get("mode") != MODE:
        return {}
    ids = set(bundle.get("active_ids") or ())
    world = bundle.get("catalog") or ()
    op = ranks.get("opgg", {})
    names = {aug_key(canonical(n)) for n in op.get("standard_names", ())} if standard(op, patch) else set()
    admitted = {aug_key(canonical(a["name"])) for a in world if not ids or a.get("id") in ids}
    admitted.update(names)
    cn = ranks.get("haidou", {})
    supplement = cn.get("catalog", ()) if standard(cn, patch) else ()
    def clean(rows):
        return [dict(row, name=canonical(row["name"])) for row in rows
                if row.get("name") and aug_key(canonical(row["name"])) in admitted]
    catalog = catalog_of(clean(supplement), clean(world))
    items = {int(k):v for k,v in bundle.get("items", {}).items()}
    shop = {items[int(k)]: [items.get(i) for i in row.get("from") or ()]
            for k,row in bundle.get("meta", {}).items() if int(k) in items
            and row.get("purchasable") and row.get("isFinal") and row.get("acquisition")=="shop"}
    for row in catalog.values():
        if row["name"] in TRACKED or row["name"].startswith("升级："):
            row["gear_rule"] = version_rule(row,shop)
    return catalog


def match_state(state, catalog):
    """旧缓存、延迟返回的截图和经典模式卡片不能激活本版规则。"""
    safe = dict(state)
    if state.get("mayhem_variant") == "classic":
        safe.update(mayhem=False, choices=[], augments=[], stat_cards=[])
        return safe
    def known(n):
        return aug_key(canonical(n)) in catalog
    if state.get("augments"):
        safe["augments"] = [canonical(n) for n in state["augments"] if known(n)]
    if state.get("choices"):
        safe["choices"] = [canonical(n) for n in state["choices"] if known(n)]
        if state.get("choice_slots"):
            safe["choice_slots"] = tuple(canonical(n) if known(n) else "" for n in state["choice_slots"])
    return safe


def mode_details(rows, patch, catalog, ready):
    """统计缺少版本不能用于对局。等待新字典时可继续使用同版本的技能数据。"""
    result = {}
    for src, data in compatible(rows, patch).items():
        if not standard(data, patch):
            continue
        if not ready:
            result[src] = {key: data[key] for key in ("version","url","skills","summoners") if key in data}
            continue
        result[src] = dict(data, augments=[dict(a, name=canonical(a["name"])) for a in data.get("augments", ())
                                          if aug_key(canonical(a.get("name"))) in catalog])
    return result
