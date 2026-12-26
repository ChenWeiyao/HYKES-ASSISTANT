"""4K 中文标题的离线识别测试，仅送入合成文字条，不读取屏幕。"""
import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import time

os.environ["QT_QPA_PLATFORM"]="offscreen"
from PyQt5.QtCore import Qt,QBuffer,QIODevice,QRect
from PyQt5.QtGui import QImage,QPainter,QColor,QFont,QFontDatabase
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from qt_runtime import QApplication
from ocr import _compile,_match,_shop_header,_text_rows,_blocking_dialog
from stats import read

CARD=["杀戮时间到了","缩小射线","魔法飞弹"]
TABS=["推荐","所有物品","配装方案","可合成为"]
CARD_SIZES=(28,32,36,40,44,48)
# 固定首次扩展测试的顺序，词库更新后仍可对照同样的卡位和字号。
EXTENDED_CARDS=[
    ["泰坦的坚决","尖端发明家","回归基本功"],
    ["喂呜喂呜","利刃华尔兹","你摸不到"],
    ["星界躯体","死亡之环","巨像的勇气"],
    ["全凭身法","俯冲轰炸","唯快不破"],
    ["大地苏醒","虚幻武器","尤里卡"],
    ["防护面纱","火上浇油","急救用具"],
]


def title_strip(mode, height, labels):
    w,h=(3196,648) if mode=="card" else (2678,777)
    image=QImage(w,h,QImage.Format_RGB32)
    image.fill(QColor("#05161c"))
    p=QPainter(image)
    p.setRenderHint(QPainter.TextAntialiasing)
    f=QFont("Microsoft YaHei")
    f.setBold(True)
    f.setPixelSize(height)
    p.setFont(f)
    p.setPen(QColor("#efe5cd"))
    xs=[862,1598,2334] if mode=="card" else [395,770,1126,1940]
    if labels==["暂离警告"]:
        xs=[w//2]
    for name,x in zip(labels,xs):
        half=320 if mode=="card" else 172
        p.drawText(QRect(x-half,h//2-60,half*2,120),Qt.AlignCenter,name)
    p.end()
    buf=QBuffer()
    buf.open(QIODevice.WriteOnly)
    image.save(buf,"PNG")
    return base64.b64encode(bytes(buf.data()))+b"\n"


def run(extended=False):
    app=QApplication(["4K OCR"])
    QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"])/"Fonts"/"msyhbd.ttc"))
    names=[s["name"] for s in read(ROOT/".cache/dictionary-0.json")["catalog"]]
    data=[]
    cases=(
        ("card",[(s,CARD) for s in CARD_SIZES]+[(40,CARD[:1])]),
        ("shop",[(s,TABS) for s in (22,26,30,34,38,42)]+[(38,["所有物品"]),(44,["暂离警告"])]))
    if extended:
        cases=(("card",[(size,group) for size in CARD_SIZES for group in EXTENDED_CARDS]),)
    for mode, examples in cases:
        payload=b"".join(title_strip(mode,size,words) for size,words in examples)
        then=time.perf_counter()
        probe=subprocess.run([str(_compile()),"--fixture" if mode=="card" else "--fixture-shop"],
                             input=payload,check=True,capture_output=True,timeout=30,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        rows=probe.stdout.decode().splitlines()
        assert len(rows)==len(examples)
        print(mode,"ms/strip incl startup",round((time.perf_counter()-then)*1000/len(rows)))
        for (size,words),s in zip(examples,rows):
            if s.startswith("!"):
                raise RuntimeError(s)
            if mode=="card":
                detected=_match(s,names)
                expected=words if len(words)==3 else []
            else:
                detected="blocked" if _blocking_dialog(_text_rows(s)) else _shop_header(s)[0]
                expected="blocked" if words==["暂离警告"] else len(words)==4
            record=dict(mode=mode,font_px=size,labels=words,detected=detected,passed=detected==expected)
            if extended:
                # 同时保存系统原始结果，区分 OCR 误读、整条别名修正与卡位过滤。
                record["ocr_rows"]=[[part[3] for part in row] for row in _text_rows(s)]
                record["matched_titles"]=sum(title in (detected or []) for title in expected)
            print(record)
            data.append(record)
    report=dict(synthetic=True,screen=[3840,2160],samples=data)
    if extended:
        report["summary"]=dict(groups=len(data),passed_groups=sum(r["passed"] for r in data),
                               titles=sum(len(r["labels"]) for r in data),
                               matched_titles=sum(r["matched_titles"] for r in data))
        print(report["summary"])
    dest=ROOT/"reports"/("4k-ocr-extended.json" if extended else "4k-ocr.json")
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    return 0 if all(s["passed"] for s in data) else 1

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extended",action="store_true",help="单独复测 36 组三选一，共 108 个标题")
    raise SystemExit(run(parser.parse_args().extended))
