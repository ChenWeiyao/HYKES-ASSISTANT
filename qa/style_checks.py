"""同版实数、模拟背包、离屏绘制。不会使用客户端或读取桌面。"""
from hud4k_qa import (ROOT, QApplication, QImage, QColor, FRAME, offscreen_island, hero_rows,
                      CACHE, read, LABELS, ranking, compatible, catalog_of, make_view, analyze)
from guide import summoner_pair
from league import _selection
from stats import save
import json


def check():
    app=QApplication(["styles"])
    widget=offscreen_island()
    ranks={s:read(CACHE/f"{s}-0.json",{}) for s in LABELS}
    patch,heroes=ranking(ranks)
    dictionary=read(CACHE/"dictionary-0.json")
    items,meta=({int(k):v for k,v in dictionary[s].items()} for s in ("items","meta"))
    catalog=catalog_of(ranks["haidou"]["catalog"],dictionary["catalog"])
    def detail(i):
        return compatible({s:read(CACHE/f"{s}-{i}.json",{}) for s in LABELS},patch)
    def render(view, name):
        widget.render_view(view)
        widget.follow(FRAME)
        assert FRAME.contains(widget.geometry()) and widget.isHidden()
        im=QImage(widget.size(),QImage.Format_ARGB32_Premultiplied)
        im.fill(QColor("#263b47"))
        widget.render(im)
        assert im.save(str(ROOT/"previews"/f"{name}.png"))
    report=dict(version=patch,simulation=True,cases=[])
    candidates=[901,22,17,79,145]
    for i in candidates[:4]:
        state=_selection(dict(localPlayerCellId=1,myTeam=[dict(cellId=1,championId=i,spell1Id=4,spell2Id=32)],
                              benchChampions=[dict(championId=k) for k in candidates if k!=i]),
                         None,{k:True for k in candidates})
        state.update(mayhem=True,phase="ChampSelect")
        s=summoner_pair(state,detail(i),heroes[i])
        v=make_view(state,hero_rows(heroes,state,state["candidates"]),dict(summoners=s),"select")
        assert v["summoners"]["champion"]==i and len(v["rows"])==5
        assert s["equipped"]==(set(s["ids"])=={4,32})
        render(v,f"spells-{i}")
        report["cases"].append(dict(hero=i,spells=s))
    cards=["战争交响乐","尤里卡","双刀流"]
    for i,bag,style,order in [(22,[3153],"crit","QWE"),(22,[1052],"ap","WEQ"),
                              (17,[3118],"ap","QEW"),(17,[3115],"on_hit","EQW"),(17,[1036],"ad_hit","EWQ")]:
        name=f"{i}-{style}"
        st=dict(champion=i,level=4,phase="InProgress",live=True,mayhem=True,items=bag,gold=680,
                combat=dict(critChance=0),skills=dict(Q=1,W=1,E=1,R=0))
        summary=dict(hero=i,style=style,items=bag)
        for mode in ["level","shop","augment"]:
            state=dict(st, choices=cards,ocr=True) if mode=="augment" else st
            g=analyze(state,heroes,detail(i),catalog,items,meta)
            v=make_view(state,[],g,mode)
            assert g["style"]["key"]==style and v["style"]==g["style"]["label"]
            if mode=="level":
                assert v["skill"]==order[0] and v["order"]==" → ".join(order)
                summary["order"]=v["order"]
            elif mode=="shop":
                assert len(v["first_items"])==1
                summary["next"]=v["first_items"][0]
            else:
                assert len(v["lines"])==3
                assert (v["best"]==1)==(style=="ap")
                summary["highlight"]=v["lines"][v["best"]][0]
            render(v,f"{name}-{mode}")
        report["cases"].append(summary)
    for name,bag,crit in [("start",[],0),("bonus",[3508],50),("75",[3508,3031],75),
                          ("95",[3508,3031],95),("100",[3508,3031],100),
                          ("cloak",[3508,3031,1018],90),("fourth",[3508,3031,3036],75),
                          ("bruiser",[2517,3508,3161],25)]:
        st=dict(phase="InProgress",live=True,mayhem=True,champion=901,items=bag,gold=675,combat=dict(critChance=crit))
        g=analyze(st,heroes,detail(901),catalog,items,meta)
        v=make_view(st,[],g,"shop")
        b=g["crit"]
        if name=="bruiser":
            assert not b and g["style"]["key"]=="bruiser"
        else:
            assert b["current"]==crit and g["style"]["key"]=="crit"
            if name=="95":
                assert b["shard"] and b["remaining"]==5 and b["projected"]==95
            if name in {"bonus","75","100","cloak","fourth"}:
                assert b["projected"]==100,(name,b)
            if name=="start":
                assert b["followup"] and b["remaining"]==25
        print(name,v["first_items"],(b or {}).get("reason"),flush=True)
        report["cases"].append(dict(hero=901,scenario=name,bag=bag,budget=b,shop=v["lines"],part=g["component"]))
        render(v,f"smolder-{name}")
    for crit in (95,100):
        st=dict(phase="InProgress",live=True,mayhem=True,champion=901,items=[3508,3031,3036,3161,6333,2517],
                combat=dict(critChance=crit),playstyle="crit",
                stat_cards=[dict(name="攻击力",value=11),dict(name="暴击几率",value=8,percent=True),
                            dict(name="技能急速",value=11)])
        g=analyze(st,heroes,detail(901),catalog,items,meta)
        v=make_view(st,[],g,"stats")
        assert (v["best"]==1)==(crit==95) and not make_view(st,[],g,"shop")
        report["cases"].append(dict(hero=901,crit=crit,stats=v))
        render(v,f"smolder-shard-{crit}")
    (ROOT/"reports"/"style-checks.json").write_text(
        json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print(len(report["cases"]),"cases")


if __name__=="__main__":
    check()
