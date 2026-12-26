"""用最近的本地终局记录对照新版规则，每次仅保存匿名汇总。"""
from __future__ import annotations
from collections import Counter
from guide import ranking, catalog_of, aug_key, analyze, augment_options, item_base, REWARDS, compatible
from stats import read, save, CACHE, ROOT, LABELS
from history import load_records


def review(records):
    data={s:read(CACHE/(s+"-0.json"),{}) for s in LABELS}
    patch, heroes = ranking(data)
    dd=read(CACHE/"dictionary-0.json",{})
    names={int(k):v for k,v in dd.get("items",{}).items()}
    meta={int(k):v for k,v in dd.get("meta",{}).items()}
    catalog=catalog_of(data.get("haidou",{}).get("catalog",[]),dd.get("catalog",[]))
    c=Counter()
    for rec in records:
        c["games"]+=1
        c["wins"]+=int(rec["win"])
        c["early_end"]+=int(rec["early_surrender"])
        c["short"]+=int((rec["duration"] or 0)<300)
        if rec["patch"]!=patch:
            continue
        c["same_patch"]+=1
        cid=rec["champion"]
        slots=rec["items"]
        c["filled_slots"]+=len(slots)
        c["known_slots"]+=sum(i in names for i in slots)
        c["named_augments"]+=len(rec["augments"])
        c["mapped_augments"]+=sum(catalog.get(aug_key(n),{}).get("name")==n for n in rec["augments"])
        c["reward_games"]+=int(any(names.get(i) in {r[0] for r in REWARDS.values()} for i in slots))
        c["transformed_games"]+=int(any(item_base(i,meta)!=i for i in slots))
        full=sum(bool(meta.get(k,{}).get("isFinal")) for k in slots)>=6
        c["full_final"]+=full
        c["full_slots"]+=len(slots)==6
        details=compatible({s:d for s in LABELS if (d:=read(CACHE/f"{s}-{cid}.json"))},patch)
        # 终局只记录已选强化。逐个核对该英雄是否有两项指标，不能推断当时另两张卡。
        if rec["augments"]:
            selected = dict(rec, choices=rec["augments"], augments=[])
            combos = augment_options(details, catalog, selected, heroes.get(cid, {}), [], names)
            candidates = {aug_key(row["name"]):row for row in combos}
            for name in rec["augments"]:
                row = candidates.get(aug_key(name), {})
                c["with_pick_and_win"] += int(row.get("pick") is not None and row.get("win") is not None)
                c["missing_pick"] += int(row.get("pick") is None)
                c["missing_win"] += int(row.get("win") is None)
        if "aramkit" not in details:
            continue
        c["checked_builds"]+=1
        a=analyze(rec,heroes,details,catalog,names,meta)
        options=a["paths"]+a["singles"]
        c["prompts_when_full"]+=int(full and bool(options))
        c["reward_suggestions"]+=sum(n in {r[0] for r in REWARDS.values()}
                                      for x in options for n in x["remaining"])
        owned={names.get(item_base(k,meta)) for k in slots}
        c["already_owned_suggestions"]+=sum(n in owned for x in options for n in x["remaining"])
    return {"patch":patch,"distinct_heroes":len({r["champion"] for r in records}),
            "totals":dict(c),"scope":"历史终局与本地版本明细的回归检查。无法验证实际加点、卡片识别、购买顺序或胜率变化。"}


if __name__=="__main__":
    rows=load_records()
    if not rows:
        raise SystemExit("客户端没有返回可读取的历史战绩。")
    out=review(rows)
    print(out)
    save(ROOT/"reports"/"history-check.json",out)
