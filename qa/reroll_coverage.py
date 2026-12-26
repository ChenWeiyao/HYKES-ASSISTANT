"""离线复核同版英雄的普通刷新、同轮多目标及命中后的剩余目标。"""
import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from guide import aug_key, augment_options, percent, ranking
from hud_view import make_view
from patch_sync import mode_catalog, mode_details
from reroll import OfferTracker, estimate_reroll
from stats import CACHE, LABELS, read, save

OUT = ROOT / "scratch" / "preview-hex-103" / "coverage.json"


def simulate(hero, details, catalog, tier, stage, level):
    """在同阶同阶段有记录的卡中，取胜率排序约后 1/3 的六张，依次替换。"""
    rows = [row for row in details["aramkit"]["augments"]
            if row["tier"] == tier and stage in row.get("available_stages", ())
            and row.get("stages", {}).get(str(stage), {}).get("n", 0) >= 250]
    rows.sort(key=lambda r: (r["win"], -r["pick"], r["name"]))
    start = max(0, len(rows) // 3 - 3)
    cards = [r["name"] for r in rows[start:start+6]]
    cid, name = hero["id"], hero["name"]
    assert len(set(cards)) == 6, (name, tier, stage, "可用于模拟的卡不足")
    baseline = hero["records"]["aramkit"]["win"]
    # 250 场只用于挑选稳定的模拟起手牌。卡池保留本阶段有记录的低频牌。
    valid = {r["name"]: r for r in details["aramkit"]["augments"]
             if r["tier"] == tier and stage in r.get("available_stages", ())
             and r.get("stages", {}).get(str(stage), {}).get("n")}
    mandatory = {n for n, row in valid.items() if row["win"] > 65}

    def step(tracker, choices, used):
        state = dict(phase="InProgress", live=True, mayhem=True, champion=cid, level=level,
                     choices=choices, ocr=True, time=12 + used,
                     reroll_slots=tuple(i >= used for i in range(3)))
        state["unrolled"] = tracker.observe(state, 1 + used)
        result = estimate_reroll(state, hero, details, catalog, aug_key)
        remaining = 3 - used
        pool = valid.keys() - set(cards[:3]) - set(choices)
        expected = mandatory & pool if remaining else set()
        context = (name, tier, stage, choices)
        assert result or not expected, (context, "漏提醒", expected)
        if mandatory.intersection(choices):
            options = augment_options(details, catalog, state, hero, [], {})
            view = make_view(state, [], dict(augments=options, reroll=result), "augment")
            assert view["aligned"] and view.get("reroll") == result, context
            for card in mandatory.intersection(choices):
                row = valid[card]
                tag = "样本少" if row["n"] < 1000 else "高胜率"
                line = view["lines"][choices.index(card)]
                assert line == (card, tag, percent(row["pick"]), "aug", percent(row["win"])), context
        if result:
            assert remaining > 0 and result["remaining"] == remaining
            assert result["tier"] == tier and result["pool"] == len(pool)
            targets = result["targets"]
            names = {t["name"] for t in targets}
            assert names and names <= pool and len(names) == len(targets), (context, names)
            if expected:
                assert names == expected, (context, names, expected)
            else:
                assert len(names) == 1, (context, names)
            assert all(result[k] == targets[0][k] for k in ("name", "n", "pick", "win", "delta"))
            for target in targets:
                row = valid[target["name"]]
                assert all(target[k] == row[k] for k in ("n", "pick", "win"))
                assert target["delta"] == round(row["win"] - baseline, 2)
                if row["win"] <= 65:
                    assert row["win"] >= 60 and row["n"] >= 1000 and row["pick"] >= .5
                    assert row["win"] > max(baseline, *(valid[n]["win"] for n in choices))
            # 按恰好抽到 1、2、3 个目标分开计数，避免重复计算一次抽到多张的情况。
            if len(pool) >= 15:
                ways = sum(math.comb(len(names), k) * math.comb(len(pool)-len(names), remaining-k)
                           for k in range(1, remaining+1))
                chance = 100 * ways / math.comb(len(pool), remaining)
                assert math.isclose(result["chance"], chance, abs_tol=.001), (context, chance, result)
            else:
                assert expected and result["chance"] is None, context
        return dict(choices=choices, result=result)

    tracker = OfferTracker()
    initial = step(tracker, cards[:3], 0)
    after = [step(tracker, cards[3:3+i] + cards[i:3], i) for i in (1, 2, 3)]
    # 分别模拟先刷到列表中的任意一张，包括先得到高胜率第一名的情况。
    hits = []
    for target in (initial["result"] or {}).get("targets", ()):
        tracker = OfferTracker()
        step(tracker, cards[:3], 0)
        hits.append(step(tracker, [target["name"], *cards[1:3]], 1))
    return dict(cid=cid, name=name, baseline=baseline, tier=tier, stage=stage,
                **initial, after=after, hit=hits[0] if hits else None, other_hits=hits[1:])


def check():
    ranks = {key: read(CACHE / f"{key}-0.json", {}) for key in LABELS}
    patch, heroes = ranking(ranks)
    date = ranks["aramkit"].get("date")
    catalog = mode_catalog(read(CACHE / "dictionary-0.json", {}), ranks, patch)
    if not catalog or not heroes or not date:
        raise ValueError("需要同版英雄榜单、词典和统计日期")
    cases = []
    for cid, hero in sorted(heroes.items()):
        source = read(CACHE / f"aramkit-{cid}.json", {})
        details = mode_details({"aramkit": source}, patch, catalog, True)
        if "aramkit" not in details or source.get("date") != date or "aramkit" not in hero["records"]:
            raise ValueError(f"{hero['name']} 缺少 {patch} 版 {date} 的英雄明细或基准胜率")
        for stage, level in enumerate((3, 7, 11, 15), 1):
            for tier in ("白银", "黄金", "棱彩"):
                cases.append(simulate(hero, details, catalog, tier, stage, level))

    triggered = [case for case in cases if case["result"]]
    targets = [(case["cid"], target) for case in triggered for target in case["result"]["targets"]]
    high = [(cid, t) for cid, t in targets if t["win"] > 65]
    hits = [h for case in triggered for h in (case["hit"], *case["other_hits"])]
    summary = dict(heroes=len(heroes), cases=len(cases), states=4 * len(cases) + len(hits),
                   heroes_with_reminder=len({case["cid"] for case in triggered}),
                   targets=len({t["name"] for _, t in targets}),
                   high_pairs=len({(cid, t["name"]) for cid, t in high}),
                   high_targets=len(high), low_sample_high=sum(t["n"] < 1000 for _, t in high),
                   high_cases=sum(any(t["win"] > 65 for t in c["result"]["targets"]) for c in triggered),
                   multi_target=sum(len(c["result"]["targets"]) > 1 for c in triggered),
                   initial=len(triggered), by_tier=Counter(c["tier"] for c in triggered),
                   by_stage=Counter(c["stage"] for c in triggered),
                   after=[sum(bool(c["after"][i]["result"]) for c in cases) for i in range(3)],
                   hits=len(hits), after_hit=sum(bool(h["result"]) for h in hits))
    assert triggered and not summary["after"][-1]
    save(OUT, dict(version=patch, date=date, simulated=True, summary=summary, cases=cases))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    check()
