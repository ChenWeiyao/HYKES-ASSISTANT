"""用本地同版英雄统计模拟普通三选一和逐格刷新，不读取玩家数据。"""
import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from guide import aug_key, ranking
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
    valid = {r["name"]: r for r in details["aramkit"]["augments"]
             if r["tier"] == tier and stage in r.get("available_stages", ())
             and r.get("stages", {}).get(str(stage), {}).get("n")}

    def step(tracker, choices, used):
        state = dict(phase="InProgress", live=True, mayhem=True, champion=cid, level=level,
                     choices=choices, ocr=True, time=12 + used,
                     reroll_slots=tuple(i >= used for i in range(3)))
        state["unrolled"] = tracker.observe(state, 1 + used)
        result = estimate_reroll(state, hero, details, catalog, aug_key)
        if result:
            remaining = 3 - used
            pool = valid.keys() - set(cards[:3]) - set(choices)
            assert remaining > 0 and result["remaining"] == remaining
            assert result["name"] in pool and result["pool"] == len(pool)
            target = valid[result["name"]]
            assert all(result[k] == target[k] for k in ("tier", "n", "pick", "win"))
            assert result["win"] >= 60
            assert result["win"] > max(baseline, *(valid[n]["win"] for n in choices))
            assert result["delta"] == round(result["win"] - baseline, 2)
            assert math.isclose(result["chance"], 100 * remaining / len(pool), abs_tol=.001)
        return dict(choices=choices, result=result)

    tracker = OfferTracker()
    initial = step(tracker, cards[:3], 0)
    after = [step(tracker, cards[3:3+i] + cards[i:3], i) for i in (1, 2, 3)]
    hit = None
    if initial["result"]:
        target = initial["result"]["name"]
        tracker = OfferTracker()
        step(tracker, cards[:3], 0)
        hit = step(tracker, [target, *cards[1:3]], 1)
        assert not hit["result"] or hit["result"]["name"] != target
    return dict(cid=cid, name=name, baseline=baseline, tier=tier, stage=stage,
                **initial, after=after, hit=hit)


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
    summary = dict(heroes=len(heroes), cases=len(cases), states=4 * len(cases) + len(triggered),
                   heroes_with_reminder=len({case["cid"] for case in triggered}),
                   targets=len({case["result"]["name"] for case in triggered}),
                   initial=len(triggered), by_tier=Counter(c["tier"] for c in triggered),
                   by_stage=Counter(c["stage"] for c in triggered),
                   after=[sum(bool(c["after"][i]["result"]) for c in cases) for i in range(3)],
                   after_hit=sum(bool(c["hit"]["result"]) for c in triggered))
    assert triggered and not summary["after"][-1]
    save(OUT, dict(version=patch, date=date, simulated=True, summary=summary, cases=cases))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    check()
