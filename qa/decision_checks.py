"""用同版英雄数据离屏运行完整提示链。仅保存公开统计与模拟结果。"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qa.hud4k_qa import (QApplication, QColor, QImage, FRAME, ROOT, load_data, offscreen_island)
from guide import analyze, compatible, version
from hud_view import make_view
from prompts import PromptGate
from reroll import OfferTracker
from stats import read, CACHE, LABELS

# 仅用于与历史截图对照。全英雄覆盖见 reroll_coverage.py。
EXAMPLES = (157,777,11,114,13,246)


def check(fetch=False):
    app = QApplication(["Decision checks"])
    widget = offscreen_island()
    heroes, _, catalog, items, meta = load_data()
    ranks = read(CACHE/"aramkit-0.json")
    patch = version(ranks)
    data_path = ROOT/"scratch"/"decision-samples.json"
    if fetch:
        from sources_world import AramKit
        adapter = AramKit()
        data = {str(i):adapter.detail(i, heroes[i]["slug"]) for i in EXAMPLES}
        data_path.parent.mkdir(exist_ok=True)
        data_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    else:
        data = read(data_path, {})
    report = dict(version=patch, date=ranks["date"], simulated=True, examples=[])
    def render(v, name):
        widget.render_view(v)
        widget.follow(FRAME)
        assert FRAME.contains(widget.geometry()) and widget.isHidden()
        image = QImage(widget.size(), QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor("#263b47"))
        widget.render(image)
        assert image.save(str(ROOT/"previews"/(name+".png")))

    base = dict(phase="InProgress", mayhem=True, live=True, time=12, level=3,
                items=[], skills=dict(Q=1,W=1,E=1,R=0))
    for cid in EXAMPLES:
        record = data.get(str(cid)) or read(CACHE/f"aramkit-{cid}.json")
        assert record and version(record)==patch, "缺少同版明细，先运行 --fetch"
        options = [r["name"] for r in record["augments"]
                   if r["tier"]=="棱彩" and r["win"] is not None
                   and r["win"] < heroes[cid]["records"]["aramkit"]["win"]
                   and 1 in r.get("available_stages",[]) and "1" in r.get("stages",{})]
        tr, gate = OfferTracker(), PromptGate()
        for i in range(4):
            offered = options[3:3+i] + options[i:3]
            state = dict(base, champion=cid, choices=offered, ocr=True,
                         reroll_slots=tuple(j>=i for j in range(3)))
            state["unrolled"] = tr.observe(state, 1+i)
            g = analyze(state, heroes, {"aramkit":record}, catalog, items, meta)
            v = make_view(state, [], g, gate.update(state, g, 1+i))
            assert v["aligned"] and len(v["lines"])==3
            if i==3:
                assert "reroll" not in v
                continue
            r = v.get("reroll")
            if r:
                assert r["win"]>=60 and r["remaining"]==3-i and r["name"] not in offered
            if i:
                if cid==157 and i==1:
                    render(v, "after-reroll")
                continue
            if cid in (13,157):
                render(v, "reroll-"+heroes[cid]["slug"].lower())
            report["examples"].append(dict(hero=heroes[cid]["name"], source=record["url"],
                baseline=heroes[cid]["records"]["aramkit"]["win"], offered=offered,
                **{k:round(val,3) if type(val)==float else val for k,val in (r or {}).items()}))
    details = compatible({s:read(CACHE/f"{s}-145.json",{}) for s in LABELS},patch)
    state = dict(base, champion=145, items=[1036], shop_open=True, gold=675, playstyle="on_hit")
    g = analyze(state, heroes, details, catalog, items, meta)
    v = make_view(state, [], g, PromptGate().update(state,g,5))
    assert v["component"]["target"] == v["first_items"][0] and v["component"]["cost"]<=state["gold"]
    assert len(v["first_items"])==1
    report["shop"] = dict(gold=state["gold"], held=items[1036], **v["component"])
    render(v, "shop-component")
    dest = ROOT/"reports"/"refresh-examples.json"
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="从 ARAMKit 更新六名英雄的公开明细")
    check(parser.parse_args().fetch)
