"""重放三条已核对的同帧标题，正文仅作模拟。"""
from hud4k_qa import (ROOT, QApplication, QImage, QColor, FRAME, offscreen_island,
                      CACHE, read, LABELS, ranking, compatible, catalog_of, make_view, analyze)
import json
from ocr import Scanner
from audit import _overlay


def check():
    app = QApplication(["yi-cards"])
    widget = offscreen_island()
    ranks = {s:read(CACHE/f"{s}-0.json",{}) for s in LABELS}
    patch, heroes = ranking(ranks)
    details = compatible({s:read(CACHE/f"{s}-11.json",{}) for s in LABELS},patch)
    d = read(CACHE/"dictionary-0.json")
    catalog = catalog_of(ranks["haidou"]["catalog"],d["catalog"])
    names = [r["name"] for r in catalog.values()]
    items,meta = ({int(k):v for k,v in d[x].items()} for x in ("items","meta"))
    base = "328,62,32,16,惊惧\t579,62,120,15,升级无尽之刃\t902,62,64,15,罪恶快感"
    report = []
    for variant, body in (("missing",""),("speed","参与击杀后获得持续4秒的移动速度"),
                          ("rocket","将一个召唤师技能替换为罪恶快感")):
        s = Scanner()
        raw = base+"".join(f"\t{845+11*j},{115+j%3},10,11,{c}" for j,c in enumerate(body))
        cards = s._choices(raw,names)
        state = dict(phase="InProgress",champion=11,live=True,mayhem=True,items=[],choices=cards,
                     choice_slots=s.choice_slots,ambiguous_slot=s.ambiguous_slot,ocr=True,level=3)
        g = analyze(state,heroes,details,catalog,items,meta)
        view = make_view(state,[],g,"augment")
        assert len(view["lines"])==3 and (view["best"]<0)==(not body)
        if not body:
            assert view["variant_slot"]==2 and len(view["variant_rows"])==2
        else:
            assert cards[-1]==("罪恶快感" if variant=="speed" else "罪恶快感！")
        summary,_=_overlay(dict(view,visible=True),cards)
        assert len(summary["rows"])==3
        widget.render_view(view)
        widget.follow(FRAME)
        image=QImage(widget.size(),QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor("#263b47"))
        widget.render(image)
        assert image.save(str(ROOT/"previews"/f"yi-{variant}.png"))
        report.append(dict(simulated_body=variant,lines=view["lines"],variants=view.get("variant_rows"),
                           visible=summary,highlighted=view["best"]))
        print(variant,cards)
    (ROOT/"reports"/"yi-cards.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")


if __name__=="__main__":
    check()
