"""同版本按英雄分流。整套、购买顺序和单件的统计口径始终分开。"""
import re
from collections import Counter
from scoring import valid_rate, weighted_score

LABELS = {"crit":"AD 暴击","ap":"AP 法强","on_hit":"攻击特效","ad":"AD 消耗",
          "hybrid":"混合输出","bruiser":"战士","lethality":"穿甲","tank":"坦克",
          "utility":"功能辅助","ad_hit":"AD 普攻"}
SPECIAL = {
    17:{"ap":"AP 蘑菇","on_hit":"AP 特效"},
    22:{"ap":"AP 消耗","on_hit":"AD 特效"},
    901:{"hybrid":"混合灼烧"},
}
TEEMO_AD = {3153,6672,3124,3302,3091,3085,3046}
# 仅作技能优先级。英雄整体主升数据单独保留，不能当作某流派的胜率。
PRIORITY = {
    22:{"ap":"WEQ","ad":"WQE","hybrid":"WQE","lethality":"WQE",
        "crit":"QWE","on_hit":"QWE"},
    17:{"ap":"QEW","on_hit":"EQW","ad_hit":"EWQ"},
    901:{"crit":"QWE","bruiser":"QWE","hybrid":"QWE"},
}


def label(cid, key):
    return SPECIAL.get(cid,{}).get(key) or LABELS.get(key, key)


def priority(state):
    return PRIORITY.get(state.get("champion"),{}).get(state.get("style_key"))


def classify(state, details, meta, item_base, progress, base=50.):
    """优先响应已投入的成装与配方。初始仅以流派整体表现为建议。"""
    data = details.get("aramkit",{})
    cid = state.get("champion")
    families = {}
    for x in data.get("builds", []):
        key = x.get("archetype")
        if key in LABELS and x.get("ids") and (x.get("n") or 0) >= 250:
            families.setdefault(key,[]).append(x)
    if not families:
        return {}
    bag = state.get("items") or []
    stock = Counter(item_base(i,meta) for i in bag)
    owned = {i for i in stock if i!=1001 and 1001 not in (meta.get(i,{}).get("from") or [])}
    if cid==17 and any(x.get("ids",[0])[0] in TEEMO_AD and (x.get("n") or 0)>=250
                       for x in data.get("slot_items",{}).get("1",[])):
        families["ad_hit"] = []
    scores = {}
    parts = {}
    for family, builds in families.items():
        evidence = (0,0,0)
        for row in builds:
            ids = [item_base(i,meta) for i in row["ids"]]
            target = next((i for i in ids if i not in stock), None)
            if target not in parts:
                parts[target] = progress(target,stock,meta)
            evidence = max(evidence, (len(owned.intersection(ids)), *parts[target]))
        head = builds[0] if builds else {}
        # 流派占比和三件套购买顺序的占比分母不同，只能整行回退。
        stats = ({k:head.get("archetype_"+k) for k in ("win", "pick", "n")}
                 if valid_rate(head.get("archetype_win")) else head)
        scores[family] = (*evidence, weighted_score(stats, base) if builds else -1, stats.get("n") or 0)
    options = sorted(scores,key=scores.get, reverse=True)
    forced = state.get("playstyle")
    key = options[0]
    # 同为特效流，纳什和物理特效装不能混为同一套。
    if cid==17:
        if "ad_hit" in families and owned & {3153,6672,3302,3091,3085,3046,1036,1037}:
            key = "ad_hit"
        elif "on_hit" in families and owned & {3115,2510,3124}:
            key = "on_hit"
        elif "ap" in families and owned & {3118,6653,2503,3802,4637,1052}:
            key = "ap"
    if cid==901 and "crit" in families and (owned & {3031,3036,3033,6676,3094,6673}
            or (3508 in owned and not owned & {3161,2517,3078,6653})):
        key = "crit"
    if cid==22 and "ap" in families and owned & {4005,3118,3802,6653,3108,1052} and not owned & {3031,3153,6672}:
        key = "ap"
    # 在购入能区分路线的装备前，已选专用强化可进一步消除歧义。
    # 同一路线的两件及以上证据优先于一件通用装备。
    if scores[options[0]][0]>=2 and scores[key][0]<scores[options[0]][0]:
        key = options[0]
    committed = bool(any(scores[key][:3]) or key=="ad_hit" or key!=options[0])
    augments = set(state.get("augments") or [])
    if not committed:
        for style, signals in (("crit",{"关键暴击","暴击律动","灵魂虹吸","升级：无尽之刃"}),
                               ("on_hit",{"双刀流","双发快射","战争交响乐"}),
                               ("ap",{"尤里卡","沃格勒特的巫师帽"})):
            if style in families and signals & augments:
                key = style
                break
    automatic = key
    manual = forced in families
    if manual:
        key = forced
    return dict(key=key, label=label(cid,key), automatic=automatic, options=sorted(options), manual=manual,
                locked=bool(manual or committed), families=families)


def extra_builds(style, state, details, stock, core, item_base, meta):
    """三件路线有对应的后续单件时优先。没有对应数据才退回英雄件次样本。"""
    if not style:
        return []
    bag = set(stock)
    rows = []
    candidates = style["families"][style["key"]]
    matching = [r for r in candidates if all(item_base(k,meta) in bag for k in r["ids"])]
    if matching:
        # 物品栏可重排，无法确定购买顺序，采用相同三件套中样本最多的顺序。
        selected = max(matching,key=lambda r:r.get("n") or 0)
        rows.extend(dict(x,evidence="后续单件") for x in selected.get("later_items",[]))
    slot = str(min(6,core+1))
    by_slot = details["aramkit"].get("slot_items",{}).get(slot,[])
    rows.extend(dict(x,evidence="英雄单件") for x in by_slot)
    return rows


def compatible_item(key, iid, meta, cid):
    """单件统计常混有其他流派。防装与鞋仍可作为对局备选。"""
    row = meta.get(iid,{})
    stats = row.get("stats",{})
    ad, ap = stats.get("攻击力",0),stats.get("法术强度",0)
    if key=="ad_hit" and cid==17:
        return iid in TEEMO_AD
    if key=="crit" and cid==901:
        return (bool(ad or row.get("critChance")) and not ap and iid not in (3039,))
    if not stats:
        return True
    if key=="ap":
        return bool(ap or (not ad and not stats.get("攻击速度") and not row.get("critChance")))
    if key=="on_hit" and cid==17:
        return bool(ap or iid in {3124,3087,3091})
    if key in {"ad","crit","lethality","bruiser","on_hit"}:
        return not ap or bool(ad and key=="on_hit")
    if key=="tank":
        return any(k in stats for k in ("护甲","魔法抗性","生命值"))
    return True


def order_key(row, style):
    if not style:
        return (row["matched"],row["spent"],row["parts"],row["score"])
    order = row.get("archetype")==style["key"]
    source = {"后续单件":2,"英雄单件":1}.get(row.get("evidence"),0)
    return (order, row["matched"],row["spent"],row["parts"], source, row["score"], row.get("n") or 0)


def style_effect(style, cid, text, crit):
    """加权依据仅为流派契合度，保留网站历史选取率和胜率原值。"""
    if not style:
        return 0, ""
    # 只把实际给予的属性计作补暴击，避免“基于暴击几率”之类的伤害描述误触发。
    if text.startswith("关键暴击 ") and crit is not None and crit>=100:
        return -18, "暴击已满"
    if text.startswith("尤里卡 ") and style in {"crit","ad","ad_hit","bruiser","lethality"}:
        return -9, ""
    if text.startswith("会心治疗 ") and style not in {"utility","tank"}:
        return -7, ""
    if style=="crit" and crit is not None and crit<100 and re.search(r"获得[^。]{0,16}%[）)]?暴击几率",text):
        return 9, "补暴击"
    if style=="crit" and "暴击伤害" in text:
        return 8, "暴击增伤"
    if style=="ap":
        if re.search("法术强度|法术穿透|技能急速|魔法飞弹|终极技能|灼烧|技能可产生暴击|大法师",text):
            return 9, "技能收益"
        if re.search("攻击速度|攻击特效|暴击几率",text):
            return -4, ""
    if style in {"on_hit","ad_hit"} or (style=="crit" and cid!=901):
        if re.search("攻击特效|攻击速度|普攻|攻击距离|攻击时|普通攻击",text):
            return 13, "普攻收益"
    if style in {"ad","lethality","bruiser","crit","ad_hit"}:
        if re.search("攻击力|穿甲|护甲穿透",text):
            return 6, "物理输出"
        if re.search("法术强度|法术穿透",text):
            return -4, ""
        if "技能急速" in text and style!="ad_hit":
            return 4, "技能循环"
    if style=="tank" and re.search("最大生命值|额外生命值|魔法抗性|护甲(?!穿透)",text):
        return 7, "前排承伤"
    return 0, ""
