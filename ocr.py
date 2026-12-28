"""只在局内调用的本地中文 OCR。原始图像不离开隐藏的 Windows 辅助进程。"""

from __future__ import annotations

import hashlib
from functools import lru_cache
import os
from pathlib import Path
import re
import subprocess
from queue import Empty, SimpleQueue
from threading import Thread, get_ident
import unicodedata


def _compile() -> Path:
    """随源码变更重编译。不需要 SDK、网络或管理员权限。"""
    source = Path(__file__).resolve().with_name("ocr_bridge.cs")
    from stats import CACHE
    cache = CACHE / "ocr"
    cache.mkdir(parents=True,exist_ok=True)
    marker = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    exe = cache / f"ocr_bridge.{marker}.exe"
    if exe.is_file():
        return exe
    windows = Path(os.environ["SystemRoot"])
    net = windows / "Microsoft.NET" / "Framework64" / "v4.0.30319"
    metadata = windows / "System32" / "WinMetadata"
    components = ("Foundation", "Globalization", "Graphics", "Media", "Storage")
    refs = [net / "System.Runtime.dll", net / "System.Drawing.dll", net / "System.Runtime.WindowsRuntime.dll"]
    refs.extend(metadata / f"Windows.{name}.winmd" for name in components)
    # 商店与文字识别线程可能同时首次启动。
    tmp = exe.with_suffix(f".{os.getpid()}.{get_ident()}.exe")
    try:
        subprocess.run(
            [str(net / "csc.exe"), "/nologo", "/utf8output", "/codepage:65001",
             "/optimize+", "/target:exe", "/platform:x64", *(f"/r:{ref}" for ref in refs),
             f"/out:{tmp}", str(source)],
            check=True, timeout=15, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if not exe.exists():
            tmp.replace(exe)
    finally:
        tmp.unlink(missing_ok=True)
    return exe


# zh-Hans 也会把小字读成「暫离警告」「縮小射线」。只折叠明确的繁简异体，
# 保留原始词典名与标点消歧，避免用近似匹配猜测强化选择。
_OCR_VARIANTS = str.maketrans(
    "暫離遊戲連斷開載時須處積極狀態參與記為閒長場對無檢請薦裝點擊進選擇備購買銷殺間縮線飛彈",
    "暂离游戏连断开载时须处积极状态参与记为闲长场对无检请荐装点击进选择备购买销杀间缩线飞弹",
)
_OCR_VARIANTS.update(str.maketrans("衝轟陣實傷敵標鯊", "冲轰阵实伤敌标鲨"))


def _normalize(text):
    normalized = unicodedata.normalize("NFKC", text).lower().translate(_OCR_VARIANTS)
    return "".join(c for c in normalized if c.isalnum())


_PURIST = "纯粹主义者术师"
# 仅用于整条卡名。横线可能被读成“一”，小字“术”也可能丢掉右上角的点。
_PURIST_READ = re.compile(r"纯粹主义者一?[术木][师士]")


def _purist_match(key, width, height):
    return 6.5*height <= width <= 11*height and _PURIST_READ.fullmatch(key)


def _text_rows(tokens: str, *, stats=False, positions=False, min_height=10):
    """按中心高度聚类，把 Windows OCR 的单字框组合成相邻短语。"""
    rows = []
    for token in tokens.strip().split("\t"):
        if not token:
            continue
        x, y, w, h, text = token.split(",", 4)
        x, y, w, h = map(int, (x, y, w, h))
        # 系统 OCR 常将感叹号单独分框，合并标题前需要保留它。
        symbol = stats and text.strip() in ("+", "＋", "-", "−", "－", "%", "％", ".", "．", "。")
        minimum = 6 if stats and any(c.isdigit() for c in text) else 8 if stats else min_height
        # “一”在标题中常只有一两个像素高。保留中心线，用字宽估算字号，仍须整词命中。
        thin = positions and not stats and text == "一" and minimum <= w <= 38 and 1 <= h <= 4
        if not symbol and not thin and (h < minimum or not (_normalize(text) or "!" in text or "！" in text)):
            continue
        mid = y + h / 2
        if thin:
            h = w
        for baseline, parts in rows:
            if abs(mid - baseline) <= (6 if symbol else min(11, h * 0.5)):
                parts.append((x, x + w, h, text))
                break
        else:
            rows.append((mid, [(x, x + w, h, text)]))

    for baseline, parts in sorted(rows):
        spans = []
        for x, end, height, text in sorted(parts):
            if spans and x - spans[-1][1] < max(18, height * 1.45):
                spans[-1][1] = end
                spans[-1][3] += text
            else:
                spans.append([x, end, height, text])
        if positions and not stats:
            # 空格较宽时横线两侧可能分成两块。仅合并同排同字号的完整卡名。
            for i in range(len(spans)-1, 0, -1):
                left, right = spans[i-1], spans[i]
                if (right[0]-left[1] <= 3*left[2] and .7 <= right[2]/left[2] <= 1.4
                        and _purist_match(_normalize(left[3]+right[3]), right[1]-left[0], left[2])):
                    left[1] = right[1]
                    left[3] += right[3]
                    spans.pop(i)
        yield (baseline, spans) if positions else spans


_SHOP_LABELS = re.compile("推荐|所有物品|配装方案|可合成为|点击此处进行搜索|选择一件装备以合成")
_SHOP_BUTTONS = re.compile("出售|撤销|购买")


def _shop_lines(tokens, labels):
    for parts in _text_rows(tokens):
        line = []
        for _, _, _, text in parts:
            phrase = _normalize(text)
            matches = labels.findall(phrase)
            # 只认标签或合并在同一文本框中的完整按钮组，不在聊天/说明句子中搜关键词。
            if matches and "".join(matches) == phrase:
                line.extend(matches)
        if line:
            yield line


def _aligned_pair(line, expected):
    order = [expected.index(label) for label in line if label in expected]
    return len(order) >= 2 and order == sorted(set(order))


def _shop_header(tokens: str) -> tuple[bool, bool]:
    """第一位为成组商店标签已命中，第二位为需采集底部按钮做交叉确认。"""
    lines = list(_shop_lines(tokens, _SHOP_LABELS))
    labels = {word for line in lines for word in line}
    tabs = ("推荐", "所有物品", "配装方案", "可合成为")
    if any(_aligned_pair(line, tabs) for line in lines):
        return True, False
    if (labels & {"所有物品", "配装方案", "可合成为"} and
            labels & {"点击此处进行搜索", "选择一件装备以合成"}):
        return True, False
    return False, bool(labels)


def _shop_buttons(tokens: str) -> bool:
    return any(_aligned_pair(line, ("出售","撤销","购买"))
               for line in _shop_lines(tokens, _SHOP_BUTTONS))


def _blocking_dialog(rows) -> bool:
    """仅匹配屏幕中央的系统弹窗，忽略聊天和其他玩家的掉线播报。"""
    for spans in rows:
        for x, end, height, text in spans:
            if abs((x + end) / 2 - 640) > 60:
                continue
            phrase = _normalize(text)
            if height >= 14 and phrase in {"暂离警告", "游戏连接已断开", "连接断开", "加载超时"}:
                return True
            # 三选一截图可能裁掉弹窗标题，此时用完整的正文片段。
            if any(s in phrase for s in (
                "必须处于积极状态并参与", "记为闲散状态", "离开泉水否则你将被",
                "长时间处于休止状态", "您已断开连接要重新连接吗", "重新连接中请稍候",
                "本场对局的连接已断开", "无法连接服务器请检查", "你已经断开连接请检查",
            )):
                return True
    return False


# 离线样本中 Windows OCR 反复出现的整条标题误读。只用于卡片，
# 不替换单个字或补任意缺字。词库中存在同名标题时优先采用词库。
_CARD_OCR_ALIASES = {
    "俯冲炸": "俯冲轰炸",
    "俯冲螽炸": "俯冲轰炸",
    "俯冲蕞炸": "俯冲轰炸",
    "鼓声暴起低音鸣": "鼓声暴起 低音轰鸣",
    "鼓声暴起低音螽鸣": "鼓声暴起 低音轰鸣",
    "睢快不破": "唯快不破",
    "火上浇氵由": "火上浇油",
    "虚却武器": "虚幻武器",
    "珠光手躅": "珠光手镯",
    "珠光手濁": "珠光手镯",
    # 720p / 768p 的 12–14 像素标题里可重复出现的整词替换。
    # 只收录字数不变的误读。残缺的“魔法飞”“小射线”仍然不猜。
    "杀戮时问到了": "杀戮时间到了",
    "秘术冲季": "秘术冲拳",
    "麾法飞弹": "魔法飞弹",
    "庶幻武器": "虚幻武器",
    "火上尧油": "火上浇油",
    "死亡之坏": "死亡之环",
    "回力OK瞟": "回力OK镖",
    "回力OK縹": "回力OK镖",
    "回力OK漂": "回力OK镖",
    "面包和果茜": "面包和果酱",
}


def _complete_title(text, key):
    # 单字卡“邦！”需要叹号也被完整读到，不能只凭一个汉字触发。
    return len(key) >= 2 or unicodedata.normalize("NFKC", text).strip() == "邦!"


def _resolve_title(text, width, height, known):
    key = _normalize(text)
    if not _complete_title(text, key):
        return None
    matches = known.get(key)
    alias = matches is None
    if alias and _purist_match(key, width, height):
        matches = known.get(_PURIST)
        if not matches or len(matches) != 1:
            return None
    elif alias:
        # 字框总跨度仍要接近完整标题的字数，避免把局部片段当作完整词。
        target = _CARD_OCR_ALIASES.get(text)
        length = len(_normalize(target)) if target else 0
        if not target or not (length - .3) * height <= width <= (length + (1.25 if length >= 8 else .5)) * height:
            return None
        matches = known.get(_normalize(target))
        if matches != [target]:
            return None
    if len(matches) > 1:
        # 1322「罪恶快感」与 3004「罪恶快感！」效果完全不同。
        # 没识别出叹号时，不能断定原文没有叹号。
        title = "".join(unicodedata.normalize("NFKC", text).split())
        if "!" not in title:
            return None
        matches = [n for n in matches if "".join(unicodedata.normalize("NFKC", n).split()) == title]
        if len(matches) != 1:
            return None
    return matches[0], alias


class _FourSlots(dict):
    """四选一卡位按 0..3 编号。三选一沿用以中央为 0 的坐标。"""
    centers = (198, 493, 787, 1082)

    def missing(self, baseline):
        height = round(sum(t[2] for t in self.values()) / len(self))
        return {i: (x, round(baseline), 264, 2*height+6)
                for i,x in enumerate(self.centers) if i not in self}


def _four_slots(spans, known):
    # 标题带归一化宽 1280。四选一的中线两侧各空半个卡距，
    # 必须有内侧标题作为证据，不能将普通三选一的两张外牌误判为四选一。
    slots = _FourSlots()
    exact = False
    for a,b,h,text in spans:
        cx = (a+b)/2
        if abs(cx-640) <= 60 and _normalize(text) in known:
            return None
        slot = next((i for i,x in enumerate(slots.centers) if abs(x-cx)<=30), None)
        if slot is None or not 10 <= h <= 38:
            continue
        hit = _resolve_title(text,b-a,h,known)
        if not hit:
            continue
        if slot in slots or any(t[0]==hit[0] for t in slots.values()):
            return None
        exact |= not hit[1]
        slots[slot] = (hit[0], cx-640, h)
    if len(slots)<2 or not exact or not ({1,2} & slots.keys()):
        return None
    heights = [v[2] for v in slots.values()]
    if max(heights)<=1.5*min(heights):
        return slots


def _match_row(tokens, names, *, partial=False):
    """返回已验证的同行卡位与几何信息。None 表示有系统遮挡。"""
    rows = list(_text_rows(tokens, positions=True))
    if _blocking_dialog(parts for _, parts in rows):
        return None
    known = {}
    for name in dict.fromkeys(names):
        if name:
            known.setdefault(_normalize(name), []).append(name)
    single = None
    for baseline, spans in rows:
        four = _four_slots(spans, known)
        if four:
            return baseline, four, spans
        choices = {}
        exact = False
        for x, end, height, text in spans:
            resolved = _resolve_title(text, end-x, height, known)
            if not resolved:
                continue
            name, alias = resolved
            # 辅助进程已将坐标归一化至 1280px。标题应在中、左、右三个区域。
            offset = (x + end) / 2 - 640
            if abs(offset) <= 85:
                slot = 0
            elif 170 <= abs(offset) <= 510:
                slot = 1 if offset > 0 else -1
            else:
                continue
            if slot in choices:
                choices.clear()
                break
            choices[slot] = (name, offset, height)
            if not alias:
                exact = True
        # 至少另一张卡必须直接命中词库，不允许仅凭别名触发推荐。
        if partial and exact and len(choices) == 1 and len(spans) >= 2 and single is None:
            single = (baseline, choices, spans)
        if len(choices) < 2 or not exact:
            continue
        if -1 in choices and 1 in choices and abs(choices[-1][1] + choices[1][1]) > 100:
            continue
        heights = [v[2] for v in choices.values()]
        if max(heights) > min(heights) * 1.6:
            continue
        result = [choices[slot][0] for slot in sorted(choices)]
        if len(set(result)) == len(result):
            return baseline, choices, spans
    return single or (0, {}, [])


def _match(tokens: str, names: list[str]) -> list[str] | None:
    row = _match_row(tokens, names)
    return None if row is None else [row[1][i][0] for i in sorted(row[1])]


def _complete_band(row, names, *reads):
    """两张可靠卡片定位空位，补读必须在同一行、同一卡位，冲突时保留空位。"""
    plan = _review_plan(row)
    if not plan:
        return
    cx, cy, width, height = plan
    known = {}
    for name in dict.fromkeys(names):
        if name:
            known.setdefault(_normalize(name), []).append(name)
    candidates = {}
    for tokens in reads:
        for baseline, spans in _text_rows(tokens, positions=True):
            if abs(baseline-cy) > min(6, height/6):
                continue
            parts = [(a,b,h,t) for a,b,h,t in spans if abs((a+b)/2-cx) < width/2]
            if len(parts) != 1:
                continue
            a,b,h,t = parts[0]
            if (abs((a+b)/2-cx) > 26 or a <= cx-width/2 or b >= cx+width/2
                    or any(not .7 <= h/item[2] <= 1.4 for item in row[1].values())):
                continue
            hit = _resolve_title(t, b-a, h, known)
            if hit:
                candidates[hit[0]] = (hit[0], (a+b)/2-640, h)
    if len(candidates) == 1:
        name, choice = candidates.popitem()
        if all(item[0] != name for item in row[1].values()):
            row[1][-sum(row[1])] = choice


def _title_band(tokens, *, purist_only=False):
    """小字整排漏读时，只定位同排的标题带，不用残字猜牌。"""
    if purist_only and ("义" not in tokens or "者" not in tokens):
        return
    for cy, spans in _text_rows(tokens, positions=True):
        if purist_only and not any("主义者" in _normalize(s[3]) for s in spans):
            continue
        centers = set()
        for a, b, h, text in spans:
            if not 10 <= h <= 22 or not 2 <= len(_normalize(text)) <= 14:
                continue
            for slot in (345, 640, 935):
                if abs((a+b)/2-slot) <= 30:
                    centers.add(slot)
        if len(centers) >= 2:
            return round(cy)


def _review_plan(row):
    """只由本帧两个可靠的中心点推算空位；几何异常时保留原来的两张。"""
    baseline, choices, _ = row
    if len(choices) != 2:
        return None
    left, right = sorted(choices)
    step = (choices[right][1] - choices[left][1]) / (right - left)
    offset = choices[left][1] - left * step
    if not 205 <= step <= 415 or abs(offset) > 35:
        return None
    missing = -left - right
    cx = round(640 + offset + missing * step)
    height = round(sum(c[2] for c in choices.values()) / 2)
    if not 10 <= height <= 38:
        return None
    return cx, round(baseline), min(300, round(step * .9)), 2 * height + 6


def _other_slots(row):
    """仅有一张可信标题时，用同排同高的邻列定位，不把未知字框当作已读标题。"""
    cy, choices, spans = row
    if len(choices) != 1:
        return {}
    anchor, (_, delta, height) = next(iter(choices.items()))
    if not 10 <= height <= 38:
        return {}
    for a, b, h, raw in spans:
        x = (a+b)/2 - 640
        if abs(x-delta) < 180 or not .75*height <= h <= 1.3*height or len(_normalize(raw)) < 2:
            continue
        slot = 0 if abs(x) <= 35 else (1 if x > 0 else -1)
        if slot == anchor:
            continue
        step = (x-delta)/(slot-anchor)
        offset = delta - anchor * step
        if not 205 <= step <= 415 or abs(offset) > 24:
            continue
        return {i: (round(640 + offset + i*step), round(cy), min(300, round(step*.9)),
                    max(34, round(2*height+4))) for i in (-1, 0, 1) if i != anchor}
    return {}


@lru_cache(maxsize=1)
def _description_index(entries):
    """只索引本次下发的同版效果，保留每个五字片段的全部候选。"""
    index = {}
    for name, description in entries:
        text = _normalize(description)
        for i in range(len(text)-4):
            part = text[i:i+5]
            index.setdefault(part, set()).add(name)
    return index


def _effect_card(row, plan, tokens, names):
    """卡名被贴纸覆盖时，在同帧同一空位内核对效果。绝不沿用上一帧。"""
    if not plan or len(row[1]) < 2 or not isinstance(names, dict):
        return
    cx, cy, width, height = plan
    size = (height - 6) / 2
    # 先按字框裁出本栏，邻卡说明、标签和其他界面文字不能参与拼接。
    selected = []
    for token in tokens.strip().split("\t"):
        if not token:
            continue
        a, b, w, h, _ = token.split(",", 4)
        a, b, w, h = map(int, (a, b, w, h))
        if (cx-width/2 <= a and a+w <= cx+width/2 and 5 <= h <= size*1.08
                and cy+2.15*size < b+h/2 <= cy+10*size):
            selected.append(token)
    text = _normalize("".join(r[3] for group in _text_rows("\t".join(selected), min_height=5)
                              for r in group))
    if len(text) < 5:
        return
    index = _description_index(tuple(names.items()))
    hits = [(i, index[text[i:i+5]]) for i in range(len(text)-4) if text[i:i+5] in index]
    unique = {next(iter(options)) for _,options in hits if len(options)==1}
    if len(unique) != 1:
        return
    name = unique.pop()
    if any(v[0] == name for v in row[1].values()):
        return
    key = _normalize(name)
    if sum(_normalize(n) == key for n in names) != 1:
        return
    titles = [_normalize(s) for a,b,h,s in row[2]
              if abs((a+b)/2-cx) < width*.32 and .7*size <= h <= 1.4*size]
    if any(_normalize(n) in titles and n != name for n in names):
        return
    # “在你阵亡时”由俯冲轰炸和最终都市列车共用。只在另有独有片段时
    # 允许两者共用的短语辅助确认。两段在画面和词库中都不能重叠或倒序。
    description = _normalize(names[name])
    evidence = [(i, description.find(text[i:i+5]), len(group)) for i,group in hits
                if name in group and len(group) <= 2]
    corroborated = any(i+5 <= j and a+5 <= b and min(m,n)==1
                       for i,a,m in evidence for j,b,n in evidence)
    partial = any(key[i:i+2] in t for i in range(len(key)-1) for t in titles)
    blast = (name == "俯冲轰炸" and "阵亡时爆炸" in text and "真实伤害" in text
             and "阵亡时爆炸" in description and "真实伤害" in description)
    if corroborated or partial or blast:
        return name


def _recover_title(row, plan, second, names, slot=None):
    """仅接受完整标题或短标题三次一致的特例。不补字，不覆盖已知卡位。"""
    cx, cy, width, height = plan
    _, choices, spans = row
    short = second.startswith("\x03")
    second = second.removeprefix("\x03")
    parts = [(y, *span) for y, group in _text_rows(second, positions=True, min_height=8)
             if abs(y-cy) <= height / 4 for span in group]
    if len(parts) != 1:
        return
    y, x, end, h, text = parts[0]
    if (abs(y-cy) > min(7, h*.4) or abs((x+end)/2-cx) > 26
            or x <= cx-width/2+1 or end >= cx+width/2-1
            or any(not .70 <= h/item[2] <= 1.4 for item in choices.values())):
        return
    key = _normalize(text)
    matches = [name for name in dict.fromkeys(names) if name and _normalize(name) == key]
    if not matches and _purist_match(key, end-x, h):
        matches = [n for n in dict.fromkeys(names) if n and _normalize(n) == _PURIST]
    # 只有整块短标题三份一致且词典无冲突时，处理实测的固定误读。
    if short and not matches and text == "汪魔" and "注魔" in names:
        matches = ["注魔"]
    if not _complete_title(text, key) or len(matches) != 1 or any(item[0] == matches[0] for item in choices.values()):
        return
    # 不把第一次的长句、长标题被裁掉前后缀后的片段误作短标题。
    if any(abs((a+b)/2-cx) < width/2 and key in _normalize(raw) and key != _normalize(raw)
           for a, b, _, raw in spans):
        return
    choices[-sum(choices) if slot is None else slot] = (matches[0], (x+end)/2-640, h)


def _ambiguous_title(row, plan, tokens, second, names, slot=None):
    """1322 和 3004 都是黄金。仅用本帧、同一卡位的标题和效果文字区分。"""
    if not plan or len(row[1]) != (2 if slot is None else 3) or not {"罪恶快感", "罪恶快感！"}.issubset(names):
        return None
    cx, cy, width, height = plan
    _, choices, spans = row
    missing = -sum(choices) if slot is None else slot
    if any(_normalize(title)=="罪恶快感" for title,_,_ in choices.values()):
        return None
    evidence = [(x, end, h, text) for x,end,h,text in spans
                if abs((x+end)/2-cx) <= 26 and _normalize(text)=="罪恶快感"
                and all(.70 <= h/item[2] <= 1.4 for item in choices.values())]
    if len(evidence)!=1:
        return None
    x, end, h, title = evidence[0]
    # 局部复读看清叹号可确认飞弹版。丢失标点本身不算反向证据。
    punctuated = False
    if second and not second.startswith("\x03"):
        copy = [s for y,group in _text_rows(second,positions=True,min_height=8)
                if abs(y-cy)<=height/4 for s in group if abs((s[0]+s[1])/2-cx)<=26]
        punctuated = (len(copy)==1 and
                      unicodedata.normalize("NFKC",copy[0][3]).strip()=="罪恶快感!")
    # 逐个字框筛选后再拼行，防止把相邻卡片上“参与击杀”等描述混进来。
    parts = []
    for token in tokens.strip().split("\t"):
        if not token:
            continue
        a,b,w,t,word = token.split(",",4)
        a,b,w,t = map(int,(a,b,w,t))
        if (cy+h < b+t/2 <= cy+12*h and 5<=t<=1.25*h
                and cx-width/2 <= a and a+w <= cx+width/2):
            parts.append(token)
    body = _normalize("".join(s[3] for group in _text_rows("\t".join(parts),min_height=5)
                              for s in group))
    speed = ("参与击杀" in body or "參與擊殺" in body or
             ("移动速度" in body and "攻击速度" in body))
    rocket = punctuated or any(t in body for t in ("召唤师技能","飞弹","一枚导弹","駕駛","建筑物或地形"))
    if speed==rocket:
        return missing+1 if slot is None else slot, "罪恶快感"
    choices[missing] = ("罪恶快感" if speed else "罪恶快感！",(x+end)/2-640,h)
    return None


class Scanner:
    """由监控线程独占。关闭标准输入即可让辅助进程退出。"""

    def __init__(self):
        self.bonus_level = False
        self._child = None
        self._responses = None
        self._clear_cards()

    def _clear_cards(self):
        self.blocked = False
        self.stat_cards = []
        self.choice_slots: tuple[str, ...] = ("", "", "")
        # 仅表示每格的普通刷新按钮是否可用。未知既不计为已用，也不计为可用。
        self.reroll_slots: tuple[bool | None, ...] = (None, None, None)
        self.ambiguous_slot = None

    @staticmethod
    def _receive(pipe, responses):
        """每个辅助进程只启动一次读取线程，避免每秒创建十几个超时定时器。"""
        try:
            for line in iter(pipe.readline, b""):
                responses.put(line)
        except (OSError, ValueError):
            pass
        finally:
            responses.put(b"")

    def _read(self, area: bytes) -> str | None:
        if not self._child or self._child.poll() is not None:
            self.close()
            self._child = subprocess.Popen(
                [str(_compile())], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self._responses = SimpleQueue()
            Thread(target=self._receive, args=(self._child.stdout, self._responses),
                   daemon=True).start()
        child = self._child
        try:
            request = b"scan-review" if area == b"scan" else area
            child.stdin.write(request + b"\n")
            child.stdin.flush()
            line = self._responses.get(timeout=3)
        except Empty as exc:
            child.kill()
            self.close()
            raise TimeoutError("识别进程响应超时") from exc
        if not line or line.startswith(b"!"):
            raise RuntimeError("系统文字识别不可用")
        text = line.decode("utf-8").rstrip("\r\n")
        return None if text == "-" else text

    def _choices(self, tokens, names):
        from stat_cards import combine_stat_reads, match_stat_cards
        self._clear_cards()
        # \x01 是碎片的同帧原尺寸结果。\x02 表示本帧可选取一个区域复读。
        review = tokens.startswith("\x02")
        tokens, _, detail = tokens.removeprefix("\x02").partition("\x01")
        plan, second, provisional, peers = None, "", None, {}
        effect = band = four = None
        try:
            row = _match_row(tokens, names, partial=review)
            self.blocked = row is None
            if not self.blocked:
                self.stat_cards = match_stat_cards(list(_text_rows(tokens, stats=True)))
                if detail:
                    full = match_stat_cards(list(_text_rows(detail, stats=True)))
                    self.stat_cards = combine_stat_reads(self.stat_cards, full)
                elif not self.stat_cards and isinstance(row[1], _FourSlots):
                    four = row[1].missing(row[0])
                elif not self.stat_cards:
                    # 一张短标题完全漏读，同时另一张缺叹号。仅借后者的几何位置
                    # 定位短标题，正式判定前删除临时卡名，仍需两张可信标题。
                    if review and len(row[1]) < 2 and "罪" in tokens and "罪恶快感！" in names:
                        located = _match_row(tokens, [n for n in names if n!="罪恶快感！"])
                        if located and not isinstance(located[1], _FourSlots) and len(located[1])==2:
                            for index,(name,_,_) in located[1].items():
                                if name=="罪恶快感":
                                    row, provisional = located, index
                                    break
                    plan = _review_plan(row)
                    if plan and provisional is None:
                        effect = _effect_card(row, plan, tokens, names)
                    elif review:
                        peers = _other_slots(row)
                        if not peers and len(row[1]) < 2:
                            band = _title_band(tokens, purist_only=not self.bonus_level)
        finally:
            if review:
                command = b"done"
                if four is not None:
                    command = b"four"
                    if four:
                        areas = list(four.values())
                        command += (" %d %d %d %d" % areas[0]).encode("ascii")
                        if len(areas)==2:
                            command += (" %d" % areas[1][0]).encode("ascii")
                        elif isinstance(names, dict):
                            command += b" body"
                elif plan:
                    command = ("retry %d %d %d %d" % plan).encode("ascii")
                    if isinstance(names, dict) and provisional is None and not effect:
                        command += b" body"
                elif peers:
                    left, right = peers.values()
                    command = ("retry %d %d %d %d %d" % (*left, right[0])).encode("ascii")
                    if self.bonus_level:
                        command += b" bonus"
                elif band is not None:
                    command = ("titles %d" % band).encode("ascii")
                second = self._read(command)
        if review and second is None:
            self._clear_cards()
            return None
        if self.blocked or self.stat_cards:
            return []
        # 桥仅在同帧复读响应中附加按钮状态，避免复读标题混入额外数字。
        buttons = ""
        if review:
            second, _, buttons = second.partition("\x06")
        if four is not None:
            choices = row[1]
            for (slot, area), detail in zip(four.items(), second.split("\x05")):
                title, _, body = detail.partition("\x04")
                for attempt in title.split("\x07"):
                    if attempt and slot not in choices:
                        _recover_title(row, area, attempt, names, slot)
                if slot not in choices:
                    self.ambiguous_slot = _ambiguous_title(row, area, tokens, title.split("\x07")[0], names, slot)
                if slot not in choices and not self.ambiguous_slot:
                    effect = _effect_card(row, area, body or tokens, names)
                    if effect:
                        choices[slot] = (effect, area[0]-640, (area[3]-6)/2)
            self.choice_slots = tuple(choices[i][0] if i in choices else "" for i in range(4))
            self.reroll_slots = (None,)*4
            if all(self.choice_slots) and re.fullmatch(r"[01?]{4}", buttons):
                self.reroll_slots = tuple({"1": True, "0": False}.get(c) for c in buttons)
            return [name for name in self.choice_slots if name]
        second, _, shifted = second.partition("\x08")
        if band is not None:
            revised = _match_row(second, names)
            if not revised or abs(revised[0] - band) > 7 or len(revised[1]) < 2:
                return []
            if isinstance(revised[1], _FourSlots):
                self.choice_slots = tuple(revised[1][i][0] if i in revised[1] else "" for i in range(4))
                self.reroll_slots = (None,)*4
                return [name for name in self.choice_slots if name]
            row = revised
            _complete_band(row, names, shifted, tokens)
            plan, second = _review_plan(row), ""
            effect = _effect_card(row, plan, tokens, names)
        if peers:
            for (slot, area), detail in zip(peers.items(), second.split("\x05")):
                for attempt in detail.split("\x07"):
                    if attempt and slot not in row[1]:
                        _recover_title(row, area, attempt, names, slot)
            if self.bonus_level:
                _complete_band(row, names, shifted, tokens)
            plan, second = _review_plan(row), ""
        if len(row[1]) < 2:
            return []
        if plan and second:
            second, _, body = second.partition("\x04")
            second, _, alternate = second.partition("\x07")
            _recover_title(row, plan, second, names)
            if alternate and len(row[1]) == 2:
                # 按原有字框和整词规则验证。与本帧唯一的正文证据冲突时不填。
                trial = (row[0], row[1].copy(), row[2])
                _recover_title(trial, plan, alternate, names)
                missing = -sum(row[1])
                if missing in trial[1] and (not effect or trial[1][missing][0] == effect):
                    row = trial
            if body and len(row[1]) == 2:
                effect = _effect_card(row, plan, body, names)
        if provisional is not None:
            del row[1][provisional]
            if len(row[1])<2:
                return []
            plan = _review_plan(row)
        self.ambiguous_slot = _ambiguous_title(row,plan,tokens,second,names)
        choices = row[1]
        if not self.ambiguous_slot and plan and len(choices) == 2 and provisional is None:
            if peers:
                effect = _effect_card(row, plan, tokens, names)
            if effect:
                choices[-sum(choices)] = (effect, plan[0]-640, (plan[3]-6)/2)
        self.choice_slots = tuple(choices[i][0] if i in choices else "" for i in (-1, 0, 1))
        if all(self.choice_slots) and re.fullmatch(r"[01?]{3}", buttons):
            self.reroll_slots = tuple({"1": True, "0": False}.get(c) for c in buttons)
        return [name for name in self.choice_slots if name]

    def fast_shop(self) -> bool | None:
        """只检查商店框线。遮挡、暗场和未处于前台时交给常规识别。"""
        if os.name != "nt":
            return None
        return {"1": True, "0": False}.get(self._read(b"shop-fast"))

    def scan(self, names: list[str] | dict[str, str]) -> list[str]:
        self._clear_cards()
        if not names or os.name != "nt":
            return []
        return self._choices(self._read(b"scan") or "", names) or []

    def probe(self, names: list[str] | dict[str, str], *, cards_first=False) -> tuple[list[str], bool | None]:
        """返回卡片与商店状态。blocked 只描述本次画面是否被系统弹窗遮挡。"""
        self._clear_cards()
        if os.name != "nt":
            return [], None
        # 开局三选一可能只停留一秒。三张同排标题均确认时无需先等商店 OCR。
        # 两张卡的情况仍要排查挡住第三张卡的系统弹窗。
        early = None
        if cards_first:
            raw = self._read(b"scan")
            if raw is None:
                return [], None
            early = self._choices(raw, names)
            if early is None:
                return [], None
            if self.blocked or self.stat_cards or len(early) == len(self.choice_slots):
                return early, False
            early_slots, uncertain = self.choice_slots, self.ambiguous_slot
            self._clear_cards()
        header = self._read(b"shop")
        if header is None:
            return [], None
        if _blocking_dialog(_text_rows(header)):
            self.blocked = True
            return [], False
        opened, verify = _shop_header(header)
        if verify:
            buttons = self._read(b"buttons")
            if buttons is None:
                return [], None
            opened = _shop_buttons(buttons)
        if opened:
            return [], opened
        if early is not None:
            self.choice_slots = early_slots
            self.ambiguous_slot = uncertain
            return early, False
        cards = self._read(b"scan")
        if cards is None:
            return [], None
        result = self._choices(cards, names)
        return ([], None) if result is None else (result, False)

    def close(self):
        child, self._child = self._child, None
        self._responses = None
        if child:
            try:
                child.stdin.close()
                child.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                child.kill()
                child.wait()
            finally:
                child.stdout.close()
