"""从同批 ARAMKit 本地缓存生成五组权重的离线对比，不启动助手。"""

import json
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))

from scoring import weighted_score


HEROES = {11: "剑圣", 22: "寒冰", 901: "斯莫德"}
WEIGHTS = (0, .5, .7, .8, 1)
OUT = ROOT / "reports" / "加权推荐验收.md"
TABLE = [
    "| 候选 | 场次 | 原始胜率 | 选取率 | 只看选取率 | 50/50 | 70/30 | 80/20 | 只看修正胜率 |",
    "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
]


def candidates(rows, base):
    result = []
    for row in rows:
        if (row.get("n") or 0) < 250 or not all(
                type(row.get(k)) in (int, float) and 0 <= row[k] <= 100 for k in ("win", "pick")):
            continue
        scores = tuple(weighted_score(row, base, win_weight=w) for w in WEIGHTS)
        result.append((row, scores))
    return result


def ranking(rows, prefix=""):
    """在完整候选中计算名次，再挑选冠军和原始胜率最高者。相同分数并列。"""
    if not rows:
        raise ValueError(f"{prefix}没有符合口径的候选")
    raw_max = max(row["win"] for row, _ in rows)
    for row, scores in rows:
        ranks = [1 + sum(other[i] > score for _, other in rows) for i, score in enumerate(scores)]
        if len(rows) > 3 and 1 not in ranks and row["win"] < raw_max:
            continue
        if "items" in row:
            name = " → ".join(row["items"])
        elif "names" in row:
            name = " + ".join(row["names"])
        elif "order" in row:
            name = " → ".join(row["order"])
        else:
            name = row["name"]
        places = " | ".join("**1**" if n == 1 else str(n) for n in ranks)
        pick = f"{row['pick']:.4f}".rstrip("0").rstrip(".")
        yield f"| {prefix}{name} | {row['n']:,} | {row['win']:.2f}% | {pick}% | {places} |"


def tradeoff(groups):
    """展示一个选择发生变化的例子，不用特选的三张牌评价模型效果。"""
    best, margin = None, 0
    for hero, tier, cards in groups:
        for popular, middle, strong in combinations(sorted(cards, key=lambda c: -c[0]["pick"]), 3):
            a, b, c = popular[1], middle[1], strong[1]
            if (popular[0]["win"] < middle[0]["win"] < strong[0]["win"]
                    and a[0] > b[0] > c[0] and a[-1] < b[-1] < c[-1]):
                gap = b[2] - max(a[2], c[2])
                if gap > margin:
                    margin = gap
                    best = hero, tier, (popular, middle, strong)
    return best


def report(cache):
    def read(cid):
        return json.loads((cache / f"aramkit-{cid}.json").read_text(encoding="utf-8-sig"))

    index = read(0)
    version, date = index["version"], index["date"]
    heroes = {row["id"]: row for row in index["rows"]}
    sections, groups = [], []
    for cid, name in HEROES.items():
        hero, data = heroes[cid], read(cid)
        url = f"https://aramkit.cn/zh-CN/champions/{hero['slug'].lower()}"
        if (data.get("version"), data.get("date"), data.get("url")) != (version, date, url):
            raise ValueError(f"{name}的英雄明细与榜单版本、日期或来源不符")
        base = hero["win"]
        lines, counts = [], []
        for key, label in (("builds", "三件套"), ("summoners", "召唤师技能组合"), ("skills", "加点顺序")):
            rows = candidates(data[key], base)
            counts.append(f"{len(rows)} 种{label}")
            lines.extend(ranking(rows, label + " · "))
        sections.extend([f"## [{name}]({url})", "",
                         f"英雄基准胜率为 {base:.2f}%。分组比较了 {'、'.join(counts)}。", "",
                         *TABLE, *lines, ""])
        for tier in ("棱彩", "黄金", "白银"):
            pool = [row for row in data["augments"] if row.get("tier") == tier
                    and (row.get("stages", {}).get("1", {}).get("n") or 0) >= 250]
            groups.append((name, tier, candidates(pool, base)))

    lines = ["# 加权推荐离线验收", "",
             f"仅使用本地 ARAMKit {version} 全分段数据，统计日期为 {date}。"
             "每组均在同一英雄内比较，要求胜率、选取率齐全且至少有 250 场。", "",
             "权重按修正胜率和选取率的顺序书写。胜率分根据与英雄基准的差距及场次修正，"
             "选取率取对数以减小热门项的优势。最后五列是基础排序的名次，**1** 表示首选。"
             "没有加入阵容、流派、已有装备或已选强化等情境加成。名次变化不代表实战胜率提升。", ""]
    example = tradeoff(groups)
    if example:
        name, tier, trio = example
        a, b, c = (row["name"] for row, _ in trio)
        lines.extend([f"## {name}的三张{tier}强化", "",
                      f"只看选取率时，{a}排第一。只看修正胜率时，{c}排第一。"
                      f"采用 70/30 后，{b}在两项上都居中，综合排名第一。", "",
                      *TABLE, *ranking(trio), "",
                      "三张牌在该英雄第一轮均有至少 250 场记录，表中使用该英雄各轮合计的统计值。"
                      "三张牌是用真实数据组合的示例，并未核实它们曾同时出现。"
                      "选例时要求原始胜率和修正后的胜率分排名一致，并取 70/30 首选领先第二名最多的一组。", ""])
    else:
        lines.extend(["当前数据未找到两项均排第二、按 70/30 加权后排第一的同阶强化示例。", ""])
    lines.extend(["## 读表说明", "",
                  "超过三种选择时只列出至少一次排第一或原始胜率最高的候选，名次按各组全部可比项计算。"
                  "三件套按购买顺序区分，选取率以该英雄出装样本为分母。"
                  "能买齐三件装备的对局本身存在筛选偏差。召唤师技能和加点只比较来源列出的组合，未将选取率重新归一。", "",
                  "这里把同英雄的三件套放在一起比较。实战中助手先判断流派，再在流派内比较购买顺序。"
                  "可在[全英雄出装与召唤师技能](全英雄出装与召唤师技能.md)查看各英雄空背包时的实际推荐。", ""])
    return "\n".join(lines + sections)


def check():
    text = report(ROOT / ".cache")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    check()
