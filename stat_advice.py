"""属性锻造器三选一。仅在读到三张卡时作相对比较，不伪造统计数据。"""
import math

# 只用于比较同一批属性的量级。卡片未读出的数值绝不用基准值补写。
REFERENCE = {"攻击力":11, "法术强度":15, "攻击速度":11, "技能急速":11,
             "护甲":12, "魔法抗性":14, "生命值":110, "暴击几率":8, "穿甲":8, "法术穿透":8,
             "护甲穿透":17.5, "暴击伤害":25, "全能吸血":15, "韧性":30,
             "治疗与护盾强度":25, "移动速度":15}
COMBOS = {"力量":("攻击力","法术强度"), "迅捷":("攻击速度","技能急速"),
          "坚不可摧":("护甲","魔法抗性"), "生命值与体型":("生命值","体型")}
HEALERS = {16, 25, 37, 40, 43, 117, 267, 350, 427, 497, 902, 147}
SUPPORT_GEAR = {6617, 6616, 3504, 3107, 3222, 6621}
PHYSICAL_GEAR = {3031, 3036, 6672, 3153, 6676, 3078, 3085, 3094, 6675}
MAGIC_GEAR = {3089, 3135, 6653, 4645, 6655, 3116, 3115, 3157}


def _preferences(state, hero, counters):
    roles, combat = set(hero.get("roles", [])), state.get("combat") or {}
    inventory = set(state.get("items", []))
    ap, ad = combat.get("abilityPower", 0), combat.get("attackDamage", 0)
    crit = combat.get("critChance", 0)
    if 0 < crit <= 1:
        crit *= 100
    healer = state.get("champion") in HEALERS or bool(inventory & SUPPORT_GEAR)
    tank = "坦克" in roles or combat.get("maxHealth", 0) >= 4500
    magic = ap >= 120 or bool(inventory & MAGIC_GEAR)
    physical = ad >= 180 or bool(inventory & PHYSICAL_GEAR)
    if not magic and not physical:
        magic = "法师" in roles or healer
        physical = bool(roles & {"射手","战士","刺客"}) and not magic
    ranged = "射手" in roles or combat.get("attackSpeed", 0) >= 1.5
    style = state.get("style_key")
    if style=="ap":
        magic, physical = True, False
    elif style in {"crit","ad_hit","on_hit","lethality","ad","bruiser"}:
        physical = True
        magic = style=="on_hit" and (ap >= 100 or state.get("champion")==17)
        ranged = ranged or style in {"on_hit","ad_hit","crit"}
    front = "多前排" in counters
    burst = "防突进" in counters
    preferences = {
        "攻击力": (8 if physical else 2, "物理输出" if physical else "普攻增伤"),
        "法术强度": (9 if magic else 2, "强化技能" if magic else ""),
        "攻击速度": (9 if ranged and physical else 5 if physical else 2, "普攻收益" if physical else ""),
        "技能急速": (5 if combat.get("abilityHaste",0) >= 100 else 8 if magic or healer else 6, "技能循环"),
        "护甲": (10 if "射手多" in counters else 7 if tank else 4, "对抗射手" if "射手多" in counters else "物理防护"),
        "魔法抗性": (10 if "法师多" in counters else 7 if tank else 4, "对抗法师" if "法师多" in counters else "魔法防护"),
        "生命值": (9 if tank else 7 if burst else 5, "前排承伤" if tank else "防爆发"),
        "暴击几率": (1 if crit >= 100 else 8 if physical and (ranged or crit) else 2,
                   "暴击已满" if crit >= 100 else "普攻暴击" if physical else ""),
        "暴击伤害": (10 if crit >= 75 else 7 if crit >= 40 else 2, "高暴击率" if crit >= 75 else "暴击增伤"),
        "穿甲": (8 if physical else 1, "物理穿透" if physical else ""),
        "法术穿透": (8 if magic and not healer else 3 if magic else 1, "魔法输出" if magic else ""),
        "护甲穿透": (10 if physical and front else 8 if physical else 1, "对抗前排" if physical and front else "物理穿透" if physical else ""),
        "全能吸血": (7 if physical or magic else 4, "持续作战"),
        "治疗与护盾强度": (12 if healer else 3, "保护队友" if healer else ""),
        "移动速度": (2 if state.get("champion")==350 else 7, "走位拉扯"),
        "韧性": (8 if tank or "战士" in roles else 5, "缩短控制"),
        "两个随机碎片": (5, "随机收益"),
        "碎片增幅": (6, "强化碎片"),
        "体型": (0, ""),
    }
    if style in {"on_hit","ad_hit"}:
        preferences["攻击速度"] = (10,"攻击特效")
    if style=="crit" and state.get("crit_current") is not None and crit<100:
        preferences["暴击几率"] = (10,"补暴击")
    if state.get("champion") == 350:
        for key in ("护甲","魔法抗性","生命值","全能吸血","韧性"):
            preferences[key] = (2, "")
    return preferences


def stat_options(state, hero, counters):
    cards = state.get("stat_cards") or []
    if len(cards) != 3:
        return []
    weights = _preferences(state, hero, counters)

    def grade(card):
        name = card["name"]
        score, reason = weights.get(name, (3, ""))
        value = card.get("value")
        base = REFERENCE.get(name)
        if name == "法术穿透" and card.get("percent"):
            base = 17.5
            if "多前排" in counters and score >= 8:
                score, reason = 10, "对抗前排"
        # 数值作为小幅修正，不直接比较不同单位的绝对值。
        if base and isinstance(value, (int, float)) and value > 0:
            score *= max(.75, min(1.32, (value/base)**.33))
            current = state.get("crit_current")
            if name=="暴击几率" and current is not None and 0 < 100-current <= value:
                score,reason = 13,"补满暴击"
        return score, reason

    results = []
    for card in cards:
        if not isinstance(card, dict) or not card.get("name"):
            return []
        name = card["name"]
        parts = card.get("components") or [{"name":key} for key in COMBOS.get(name, ())]
        if parts and name in COMBOS:
            scores = [grade(p) for p in parts if p.get("name") != "体型"]
            if not scores:
                return []
            score, reason = max(scores)
            if len(scores) > 1:
                score = .80 * score + .36 * min(scores)[0]
                if name == "坚不可摧" and "多" not in "".join(counters):
                    reason = "双抗提升"
        else:
            score, reason = grade(card)
        if not math.isfinite(score):
            return []
        results.append(dict(card, score=score, reason=reason))
    return results
