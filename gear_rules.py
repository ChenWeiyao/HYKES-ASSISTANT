"""已核对的装备联动。只按精确名称与本版本商店配方生效。"""
import re

REWARDS = {
    "艾卡西亚的陷落": ("虚空献祭", ["日炎圣盾", "璀璨回响"]),
    "终极九头蛇": ("终极九头蛇", ["巨型九头蛇", "贪欲九头蛇", "亵渎九头蛇"]),
    "沃格勒特的巫师帽": ("沃格勒特的巫师帽", ["灭世者的死亡之帽", "中娅沙漏"]),
    "海牛阿福的勇士": ("金铲铲", []),
}

# 一组中满足任一件即可。老版本/特殊轮次的条目依赖商店中确有对应物品。
TARGETS = {
    "钢化你心": ("心之钢",),
    "升级：中娅": ("中娅沙漏",),
    "升级：献祭": ("日炎圣盾", "璀璨回响"),
    "升级：收集者": ("收集者",),
    "升级：无尽之刃": ("无尽之刃",),
    "升级：花晓之剑": ("花晓之剑",),
    "升级：耀光": ("三相之力", "巫妖之祸", "冰脉护手", "夺萃之镰", "黄昏与黎明"),
    "升级：贪欲九头蛇": ("贪欲九头蛇",),
    "升级：焚天": ("焚天",),
    "升级：死亡之舞": ("死亡之舞",),
    "升级：风暴狂涌": ("风暴狂涌",),
    "升级：兹若特传送门": ("兹若特传送门",),
    "升级：冥火之拥": ("冥火之拥",),
    "升级：激发之匣": ("激发之匣",),
    "黑切联盟": ("黑色切割者",),
    "真正的永恒": ("时光之杖",),
    "或杀或死": ("梅贾的窃魂卷", "利维坦之甲", "神秘之剑"),
}
FIRST = {"命运之武器", "尊我为王"}
TRACKED = frozenset((*REWARDS, *TARGETS, *FIRST, "时光发条：心之钢", "海克斯核心"))
SHORT = {"艾卡西亚的陷落":"艾卡西亚", "沃格勒特的巫师帽":"巫师帽",
         "终极九头蛇":"九头蛇", "海牛阿福的勇士":"阿福", "时光发条：心之钢":"时光发条",
         "升级：兹若特传送门":"传送门", "升级：贪欲九头蛇":"贪欲升级"}


def canonical(text):
    if not isinstance(text, str):
        return ""
    name = re.sub(r"^任务\s*[:：]\s*", "", text.strip())
    return re.sub(r"^(升级|时光发条)\s*[:：]\s*", r"\1：", name)


def short_name(text):
    name = canonical(text)
    return SHORT.get(name, name.removeprefix("升级：")[:5])


def version_rule(entry, shop):
    """从当前版本的正式描述中校验目标。机制文字变更且无法解释时停用旧路线。"""
    name = entry["name"]
    text = re.sub(r"[【】〖〗\s]", "", entry.get("description") or "")
    if name in REWARDS:
        reward, parts = REWARDS[name]
        if not parts:
            n = re.search(r"参与击杀([0-9]{1,3})次", text)
            return {"progress":f"参与击杀 {n[1]} 次"} if n and reward in text else {}
        condition, _, result = text.partition("奖励")
        goal = re.search(r"(?:持有|拥有)([^。；]+)", condition)
        if not goal or reward not in result:
            return {}
        needs = re.split(r"[、，,和与]", goal[1])
        if len(needs) in (2,3) and len(set(needs))==len(needs) and all(p in shop for p in needs):
            return {"parts":needs}
        return {}
    if name == "钢化你心":
        n = re.search(r"([0-9]{1,5})层", text)
        if "心之钢" in text and n:
            return {"targets":["心之钢"],"progress":f"心之钢目标 {n[1]} 层"}
        return {}
    if name in FIRST:
        valid = "传说" in text and "第一" in text
        if name == "命运之武器":
            valid = valid and ("无法售出" in text or "不可出售" in text)
        return {"first":True} if valid else {}
    if name == "升级：耀光":
        return {"targets":[item for item in shop if "耀光" in shop[item]]} if "咒刃" in text else {}
    targets = TARGETS.get(name, ())
    if name.startswith("升级：") and not targets:
        # 新增同名装备升级只有在描述和在售成装双重确认后才能参与。
        targets = (name[3:],)
    return {"targets":[n for n in targets if n in shop and n in text]}
