"""QWER 升级规则。按 16.24 核对，版本升级可用 qa/skill_caps.py 查差异。"""
from __future__ import annotations

# Q、W、E、R 的面板等级上限。初始赠送的等级已包含在内。
STANDARD_CAPS = (5, 5, 5, 3)
SPECIAL_CAPS = {
    43: (5, 5, 5, 4),   # 卡尔玛
    60: (5, 5, 5, 4),   # 伊莉丝
    76: (5, 5, 5, 4),   # 奈德丽
    77: (6, 6, 6, 6),   # 乌迪尔的四个姿态
    126: (6, 6, 6, 1),  # 杰斯的 R 只切换形态
    350: (6, 5, 5, 3),  # 悠米
    523: (6, 6, 6, 3),  # 厄斐琉斯的属性与自动大招
}
FREE_RANK = {43: "R", 60: "R", 76: "R", 126: "R", 350: "W"}
# 首级受限的普通技能。泽丽自动学 Q、阿兹尔首学 W 均花费技能点。
LEVEL_TWO = {26:"W", 98:"W", 143:"W", 221:"WE", 268:"QE", 498:"E"}


def spent_skill_points(state, cid=None) -> int | None:
    """读不到可靠等级时返回 None。不能把首次读到的玩家加点当成赠送。"""
    cid = cid or state.get("champion")
    level, raw = state.get("level"), state.get("skills") or {}
    if (cid == 523 or type(level) is not int or not 1 <= level <= 18
            or set(raw) != set("QWER")
            or any(type(rank) is not int or rank < 0 for rank in raw.values())):
        return None
    free = FREE_RANK.get(cid)
    if free and not raw[free]:
        # 开局可能先收到全零的过渡帧，等赠送等级同步后再计算。
        return None
    if cid == 126:
        # 不同形态的 R 即使显示成长等级也不消耗点数。
        return sum(raw[k] for k in "QWE")
    return sum(raw.values()) - int(bool(free))


def available_skills(state, cid) -> tuple[str, ...]:
    """已花点数控制能否升级，按原始等级检查具体可点的按键。"""
    spent = spent_skill_points(state, cid)
    if spent is None or spent >= state["level"]:
        return ()
    level, raw = state["level"], state["skills"]
    available = []
    for key, maximum in zip("QWER", SPECIAL_CAPS.get(cid, STANDARD_CAPS)):
        if key == "R" and (cid == 126 or "回归基本功" in (state.get("augments") or ())):
            continue
        if key == "R" and cid != 77:
            limit = int(FREE_RANK.get(cid) == "R") + sum(level >= n for n in (6, 11, 16))
        elif level == 1 and key in LEVEL_TWO.get(cid, ""):
            continue
        else:
            limit = (level + 1) // 2
        if raw[key] < min(maximum, limit):
            available.append(key)
    return tuple(available)


def recommended_key(state, cid, order, available) -> str:
    if not available:
        return ""
    if "R" in available and cid != 77:
        return "R"
    # R 是乌迪尔的普通姿态，按出装数据的实际主升顺序参与比较。
    choices = [k for k in order if k in available]
    return min(choices, key=lambda k: state["skills"][k] > 0, default="")
