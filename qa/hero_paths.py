"""按需复核所有同版 ARAMKit 英雄。默认只读本机，--fetch 时限速补齐缺少的明细。"""
import argparse
from pathlib import Path
from collections import Counter
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from stats import CACHE, read, save, fetch, needs_augment_refresh
from guide import analyze, ranking, version, summoner_pair, catalog_of
from playstyle import label
from scoring import WIN_WEIGHT
from hud_view import make_view


def check(refresh):
    ranks=read(CACHE/"aramkit-0.json")
    patch, heroes=ranking({"aramkit":ranks})
    path=CACHE/"dictionary-0.json"
    d=read(path)
    if refresh and "critChance" not in d["meta"]["3031"]:
        save(path,dict(fetch("dictionary",0,""),fetched_at=time.time()))
        d=read(path)
    items,meta=({int(k):v for k,v in d[field].items()} for field in ("items","meta"))
    catalog=catalog_of(d["catalog"])
    result=[]
    missing=[]
    styles=Counter()
    then=time.monotonic()
    last=0
    for cid,hero in sorted(heroes.items()):
        path=CACHE/f"aramkit-{cid}.json"
        data=read(path,{})
        if version(data)!=patch or data.get("date")!=ranks["date"] or needs_augment_refresh("aramkit",data):
            if not refresh:
                missing.append(cid)
                continue
            time.sleep(max(0,last+.45-time.monotonic()))
            last=time.monotonic()
            try:
                data=fetch("aramkit",cid,hero["slug"])
                if version(data)!=patch or data.get("date")!=ranks["date"]:
                    raise ValueError("公开榜单版本变化，请同步刷新")
                save(path,dict(data,fetched_at=time.time()))
            except Exception as e:
                missing.append(cid)
                print("missing",cid,type(e).__name__,flush=True)
                response=getattr(e,"response",None)
                if getattr(response,"status_code",0) in (403,429):
                    break
                continue
        details={"aramkit":data}
        state=dict(champion=cid,phase="ChampSelect")
        pair=summoner_pair(state,details,hero)
        state.update(phase="InProgress",level=3,skills=dict(Q=1,W=1,E=1,R=0),gold=800,
                     items=[],live=True,mayhem=True,combat=dict(critChance=0))
        g=analyze(state,heroes,details,catalog,items,meta)
        v=make_view(state,[],g,"shop")
        routes=[x for x in data.get("builds",[]) if (x["n"] or 0)>=250 and x["win"] is not None
                and len(x["ids"])==3 and all(meta.get(k,{}).get("acquisition")=="shop" for k in x["ids"])]
        best=max(routes,key=lambda x:x["win"],default=None)
        styles.update(x.get("archetype") for x in routes)
        def rates(r):
            pick = f'{r["pick"]:.4f}'.rstrip("0").rstrip(".")+"%" if r.get("pick") is not None else "—"
            return f'胜 {r["win"]:.2f}% · 选 {pick}'
        def route(r):
            if not r:
                return "—"
            return f'{label(cid,r.get("archetype",""))}　'+" → ".join(r["items"])+f'<br>{rates(r)}（{r["n"]:,} 场）'
        rec=g["paths"][0] if g.get("paths") else None
        spell=" + ".join(pair["names"])+"<br>"+rates(pair) if pair else "—"
        result.append((f'[{hero["name"]}]({data["url"]})',spell,route(rec),route(best),bool(v)))
        if len(result)%30==0:
            print(len(result),round(time.monotonic()-then),flush=True)
    head=["# 海克斯大乱斗 · 全英雄出装与召唤师技能", "",
          f'数据取自 [ARAMKit 全分段](https://aramkit.cn/zh-CN/champions)，{patch} 版，统计日 {ranks["date"]}。共核对 {len(result)}/{len(heroes)} 名英雄。点击名字可查看原始页面。', "",
          f"初始建议按英雄空背包、没有已选强化、没有阵容偏向进行模拟。流派、购买顺序和召唤师技能分别按修正胜率 {WIN_WEIGHT:.0%}、选取率 {1-WIN_WEIGHT:.0%} 加权。实战会按已购装备、阵容和面板继续调整。表内“胜”和“选”分别为原始胜率和选取率，标记即雪球。", "",
          "最高胜率列只比较站内列出的购买顺序，筛选至少 250 场、可直接购买的核心三件。不包含其余未收录组合。先完成三件的队伍可能本就领先，历史差异不能解释为换装带来的胜率提升。空白处用 — 表示。", "",
          "| 英雄 | 召唤师技能 | 初始建议 | 收录顺序中胜率最高 |",
          "| --- | --- | --- | --- |"]
    text="\n".join(head+["| "+" | ".join(r[:4])+" |" for r in result])
    if missing:
        text+="\n\n缺少同版明细的英雄编号为 "+", ".join(map(str,missing))
    if result:
        (ROOT/"reports"/"全英雄出装与召唤师技能.md").write_text(text+"\n",encoding="utf8")
    print("heroes",len(result),"spells",sum(r[1]!="—" for r in result),
          "shop",sum(r[-1] for r in result),"core",sum(r[2]!="—" for r in result),
          "missing",missing,"styles",styles)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fetch",action="store_true")
    check(p.parse_args().fetch)
