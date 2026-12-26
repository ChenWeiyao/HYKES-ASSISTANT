"""本地解析属性锻造器的三张碎片。输入为 _text_rows(tokens, stats=True) 的行。"""

import re
import unicodedata


# 国服文本 cherry_*statanvil_* 与 kiwi_statanvil_* 中的卡名和说明有不同写法。
_STATS = {
    "攻击力", "法术强度", "攻击速度", "技能急速", "护甲", "魔法抗性", "生命值",
    "法术穿透", "穿甲", "护甲穿透", "韧性", "暴击几率", "暴击伤害", "全能吸血",
    "治疗与护盾强度", "移动速度", "碎片增幅",
}
_ALIASES = {
    "魔抗": "魔法抗性", "暴击": "暴击几率", "暴击率": "暴击几率", "移速": "移动速度",
    "治疗和护盾强度": "治疗与护盾强度", "生命值和体型": "生命值与体型",
    # 4K 中文识别样本中可复现的完整属性名误读。只在本卡允许的属性范围内使用。
    "治疔与护盾强度": "治疗与护盾强度", "氵台疗与护盾强度": "治疗与护盾强度",
    "氵去术穿透": "法术穿透", "舄击伤軎": "暴击伤害", "攻击涑度": "攻击速度",
}
_PAIRS = {
    "力量": ("攻击力", "法术强度"),
    "迅捷": ("攻击速度", "技能急速"),
    "坚不可摧": ("护甲", "魔法抗性"),
    "生命值与体型": ("生命值", "体型"),
}
_RANDOM = "两个随机碎片"
_PERCENT = {"攻击速度", "护甲穿透", "暴击几率", "暴击伤害", "治疗与护盾强度", "全能吸血", "体型", "碎片增幅"}
_VARIANTS = str.maketrans(
    "擊術強護體與療堅兩個隨機傷韌幾動屬鍛暫離遊戲連斷開選擇−",
    "击术强护体与疗坚两个随机伤韧几动属锻暂离游戏连断开选择-",
)
_NUMBER = r"[0-9]{1,4}(?:\.[0-9]{1,2})?"
_AMOUNT = re.compile(rf"([一-鿿]*)([+-]?)({_NUMBER})(%?)([一-鿿]*)")
_AMP = re.compile(rf"\+({_NUMBER})%效能给所有其[它他]的属性碎片(?:\({_NUMBER}%至{_NUMBER}%?\))?")


def _text(text):
    return "".join(unicodedata.normalize("NFKC", text).translate(_VARIANTS).split())


def _name(text):
    if text in (_RANDOM, "2个随机碎片"):
        return _RANDOM
    label = text.removesuffix("碎片")
    name = _ALIASES.get(label, label)
    if name in _STATS or name in _PAIRS:
        return name
    return None


def _title_row(row, heading):
    # 1280 宽坐标。必须三张同排、近似对称、字号相近。
    if len(row) != 3:
        return None
    centers = [(x + end) / 2 for x, end, _, _ in row]
    left, mid, right = centers
    if (abs(mid - 640) > 65 or abs(left + right - 2*mid) > 65
            or not 210 <= mid - left <= 410 or not 210 <= right - mid <= 410):
        return None
    heights = [span[2] for span in row]
    if min(heights) < 10 or max(heights) > min(heights) * 1.6:
        return None
    labels = [span[3] for span in row]
    if not heading and sum(label.endswith("碎片") for label in labels) < 2:
        return None
    names = [_name(label) for label in labels]
    if None in names or len(set(names)) != 3:
        return None
    return list(zip(centers, names))


def _reading(text, allowed):
    """只接收完整的单项加成，说明句、范围、多个数字或单位不符时不报数值。"""
    m = _AMOUNT.fullmatch(text.rstrip("。"))
    if not m:
        return None
    before, sign, number, percent, after = m.groups()
    if before and after:
        return None
    label = before or after
    if not label:
        if not sign or len(allowed) != 1:
            return None
        label = allowed[0]
    name = _ALIASES.get(label, label)
    if name not in allowed or (not percent and (name in _PERCENT or allowed == _PAIRS["生命值与体型"])):
        return None
    # 移动速度碎片附带的是负体型，OCR 漏掉负号时宁可只保留类型。
    negative = name == "体型" and allowed[0] == "移动速度"
    if (sign == "-") != negative:
        return None
    value = float(number)
    if value <= 0 or (percent and value > 100):
        return None
    return name, (-value if negative else value, bool(percent))


def _card(name, lines):
    allowed = _PAIRS.get(name, (name,))
    if name == "移动速度" and any("体型" in line for line in lines):
        allowed = ("移动速度", "体型")
    readings = {}
    for text in lines:
        # 生命值/体型等两项也可能出现在同一行。
        if name == "碎片增幅":
            amp = _AMP.fullmatch(text.rstrip("。"))
            if amp:
                text = "+" + amp[1] + "%"
        # Windows 有时把体型前的负号读作点，仍可独立读取前半条。
        for part in re.split(r"(?<=移动速度)[和与]|(?<=移速)[和与]|(?<=生命值)[和与]|。(?=[+-])", text):
            hit = _reading(part, allowed)
            if hit:
                stat, amount = hit
                readings.setdefault(stat, set()).add(amount)

    def component(stat):
        amounts = readings.get(stat, set())
        value, percent = next(iter(amounts)) if len(amounts) == 1 else (None, stat in _PERCENT)
        return dict(name=stat, value=value, percent=percent)

    if name == _RANDOM:
        return dict(name=name, value=None, percent=False)
    if len(allowed) == 2:
        return dict(name=name, value=None, percent=False, components=[component(n) for n in allowed])
    return component(name)


def combine_stat_reads(scaled, native):
    """同一帧两种分辨率复读。仅在三个标题和顺序一致时互补数字。"""
    if not native or not scaled:
        return native or scaled
    if [c["name"] for c in native] != [c["name"] for c in scaled]:
        return []

    def merge(a, b):
        if a["name"] != b["name"]:
            return b
        parts = a.get("components") or []
        other = b.get("components") or []
        if parts and other and len(parts) == len(other):
            return dict(b, components=[merge(x,y) for x,y in zip(parts,other)])
        if a.get("value") is not None and b.get("value") is None and not other:
            return a
        return b
    return [merge(a,b) for a,b in zip(scaled,native)]


def match_stat_cards(rows) -> list[dict]:
    """从左到右返回完整的三选一。只读到标题时保留类型，未知数值为 None。"""
    rows = [sorted((x, end, height, _text(text)) for x, end, height, text in row) for row in rows]
    phrases = {s[3] for row in rows for s in row}
    if phrases & {"所有物品", "配装方案", "可合成为", "点击此处进行搜索", "暂离警告", "游戏连接已断开"}:
        return []
    heading = bool(phrases & {"属性锻造器", "选择属性碎片", "选择一个属性碎片"})
    for index, row in enumerate(rows):
        titles = _title_row(row, heading)
        if not titles:
            continue
        cards = []
        for center, name in titles:
            lines = []
            for parts in rows[index+1:index+7]:
                # 同一行中可能将“+”、数值与属性名分开；不跨卡或跨行补数值。
                group = [s for s in parts if abs((s[0]+s[1])/2 - center) <= 105]
                if (group and abs((group[0][0]+group[-1][1])/2 - center) <= 65
                        and all(b[0]-a[1] <= 28 for a, b in zip(group, group[1:]))):
                    lines.append("".join(s[3] for s in group))
            cards.append(_card(name, lines))
        return cards
    return []
