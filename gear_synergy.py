"""同一路线的成装候选比较。加分只影响排序，不更改历史胜率或面板属性。"""
from math import isfinite

from crit_plan import panel_crit
from playstyle import compatible_item


# 16.24 的 ARAMKit 装备说明。Active 包含狂妄，OnHit 包含黑切，不能仅凭标签判定。
# 这里只收录明确有冷却的装备技能，排除盈能、叠层、仅显示持续时间的效果。
_COOLDOWN = frozenset("""
舒瑞娅的战歌 猎魔人弩箭 实现器 原生质护带 基克的聚合 斯特拉克的挑战护手
海克斯注力刚壁 贪欲九头蛇 三相之力 心之钢 巫妖之祸 女妖面纱 救赎 蜕生
水银弯刀 幽梦之灵 兰顿之兆 海克斯科技枪刃 海克斯科技火箭腰带 玛莫提乌斯之噬
中娅沙漏 钢铁烈阳之匣 米凯尔的祝福 夺萃之镰 巨型九头蛇 夜之锋刃 幽魂弯刀
风暴狂涌 焚天 挺进破坏者 卢登的回声 冰脉护手 不朽盾弓 星蚀 亵渎九头蛇
""".split())
# 反复附带的攻击特效和施加额外一次攻击特效是两个方向。咒刃有独立触发条件。
_ON_HIT = frozenset("智慧末刃 纳什之牙 鬼索的狂暴之刃 破败王者之刃 界弓 海妖杀手".split())
_EXTRA_HIT = frozenset("黄昏与黎明 鬼索的狂暴之刃 卢安娜的飓风".split())
_DAMAGE = _ON_HIT | frozenset("""
无终恨意 黯炎火炬 黄昏与黎明 基克的聚合 日炎圣盾 贪欲九头蛇 荆棘之甲 三相之力
心之钢 疾射火炮 岚切 巫妖之祸 残疫 海克斯科技枪刃 海克斯科技火箭腰带
夺萃之镰 巨型九头蛇 风暴狂涌 挺进破坏者 兰德里的折磨 卢登的回声 冰脉护手
璀璨回响 星蚀 亵渎九头蛇 电震涡流剑
""".split())

_APPLIES_HITS = {"虚幻武器", "双发快射", "双刀流", "台风", "小蜜蜂！！！", "双重打击"}
_GRANTS_HITS = {"秘术冲拳", "注魔", "嗡嗡怪兽"}
_CRIT = {"珠光护手", "珠光手镯", "灵魂虹吸", "会心治疗", "暴击律动", "双发快射", "易损", "注魔"}
_MANA = {"由心及物": "法力增血", "溢流": "法力增效", "注魔": "法力增伤", "翻倍时间": "法力增伤"}
_TRANSFORMS = (
    # 同一属性存在多步转换或相反转换时，不假定结算顺序。
    ("物理转魔法", "攻击力", "攻击转法强", {"魔法转物理", "嗡嗡怪兽"}),
    ("魔法转物理", "法术强度", "法强转攻击", {"物理转魔法", "嗡嗡怪兽"}),
    ("嗡嗡怪兽", "攻击力", "攻击转攻速", {"物理转魔法", "魔法转物理", "大腕", "纯粹主义者 - 术师"}),
    ("纯粹主义者 - 术师", "攻击速度", "攻速转急速", {"大腕"}),
    ("大腕", "攻击速度", "攻速转暴伤", {"纯粹主义者 - 术师"}),
    ("溺水之赠礼", "生命值", "生命转穿甲", set()),
    ("巫妖大脑", "生命值", "生命增法强", {"溺水之赠礼", "魔法转物理"}),
    ("坚不可破", "护甲", "护甲增幅", set()),
    ("秘术卫士", "魔法抗性", "魔抗增幅", set()),
)
SYNERGIES = frozenset(_APPLIES_HITS | _GRANTS_HITS | _CRIT | _MANA.keys()
                       | {r[0] for r in _TRANSFORMS}
                       | {"尖端发明家", "大师铸就", "没法力，没问题", "会心防御", "大腕",
                          "蛋白粉奶昔", "超坚定风采", "狂热者"})
_NONE = (0, "")


def _positive(n):
    return type(n) in (int, float) and isfinite(n) and n > 0


def gear_bonus(state, key, meta):
    """只评价已确认的强化与下一件成装。取单项最强联动，多项命中不叠分。"""
    selected = SYNERGIES.intersection(state.get("augments") or ())
    row = meta.get(key) or {}
    if not selected or state.get("mayhem") is False or row.get("acquisition") != "shop":
        return _NONE
    tags = row.get("categories") or ()
    if not row.get("isFinal") or not row.get("purchasable") or "Boots" in tags:
        return _NONE
    if any(i == key or meta.get(i, {}).get("transformFrom") == key for i in state.get("items") or ()):
        return _NONE
    if state.get("style_key") and not compatible_item(state["style_key"], key, meta, state.get("champion")):
        return _NONE

    name = row.get("name")
    stats = row.get("stats") or {}
    crit = row.get("critChance")
    current = panel_crit(state)
    # 面板已包含已选强化与已购散件。未读到面板、成长暴击或有溢出风险均交给暴击预算。
    if "CriticalStrike" in tags or _positive(crit) or _positive(stats.get("暴击几率")):
        if key in {3032, 3039, 123430} or not _positive(crit) or current is None or current+crit > 100:
            return _NONE

    if "尖端发明家" in selected and name in _COOLDOWN:
        return 3, "装备急速"
    if selected & _APPLIES_HITS and name in _ON_HIT:
        return 3, "攻击特效"
    if selected & _GRANTS_HITS and name in _EXTRA_HIT:
        return 3, "追加特效"
    if name in _DAMAGE:
        if "大师铸就" in selected:
            return 3, "装备增伤"
        if "易损" in selected:
            return 3, "装备可暴击"

    if _positive(stats.get("最大法力值")):
        if "没法力，没问题" in selected:
            if "魔法转物理" not in selected:
                return 2, "法力转法强"
        else:
            for augment, reason in _MANA.items():
                if augment in selected:
                    return 2, reason
    for augment, stat, reason, conflicts in _TRANSFORMS:
        if augment in selected and _positive(stats.get(stat)) and selected.isdisjoint(conflicts):
            return 2, reason
    if _positive(stats.get("护甲")) or _positive(stats.get("魔法抗性")):
        if "蛋白粉奶昔" in selected:
            return 2, "双抗增疗盾"
        if "超坚定风采" in selected:
            return 2, "双抗增幅"
    if "狂热者" in selected and _positive(stats.get("法术强度")) and "魔法转物理" not in selected:
        return 1, "法强增攻速"
    if _positive(crit):
        if selected & _CRIT:
            return 1, "暴击联动"
        if "会心防御" in selected and current+crit <= 50:
            return 1, "暴击减伤"
    return _NONE
