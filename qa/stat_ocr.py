"""用本机 Windows 中文识别实测合成的 4K 属性卡文字条，不读取游戏画面。"""
import base64
import json
import subprocess
from unittest.mock import patch

from hud4k_qa import (ROOT, QApplication, Qt, QImage, QColor, QPainter, QRect, FRAME,
                      offscreen_island, analyze, PromptGate, make_view)
from PyQt5.QtCore import QBuffer, QIODevice
from PyQt5.QtGui import QFont
from ocr import Scanner, _compile

CASES = [
    (["攻击力碎片","法术强度碎片","攻击速度碎片"], ["+11攻击力","+15法术强度","+11%攻击速度"],
     ["攻击力","法术强度","攻击速度"]),
    (["力量碎片","迅捷碎片","坚不可摧碎片"], ["+8攻击力\n+12法术强度","+10%攻击速度\n+8技能急速","+10护甲\n+10魔抗"],
     ["力量","迅捷","坚不可摧"]),
    (["护甲碎片","技能急速碎片","魔法抗性碎片"], ["+12护甲","+11技能急速","+14魔抗"],
     ["护甲","技能急速","魔法抗性"]),
    (["治疗与护盾强度碎片","护甲穿透碎片","法术穿透碎片"],
     ["+25%治疗与护盾强度","+17.5%护甲穿透","+17.5%法术穿透"], ["治疗与护盾强度","护甲穿透","法术穿透"]),
    (["移动速度碎片","生命值与体型碎片","暴击伤害碎片"], ["+15%移速和-10%体型","+15%生命值和10%体型","+25%暴击伤害"],
     ["移动速度","生命值与体型","暴击伤害"]),
    (["杀戮时间到了","缩小射线","魔法飞弹"], ["+11攻击力","+15法术强度","+11%攻击速度"], []),
]

# 以卡片实际展示顺序核对数值和单位。体型负号被漏读时只能留空。
VALUES = [
    [(11,False),(15,False),(11,True)],
    [(8,False),(12,False),(10,True),(8,False),(10,False),(10,False)],
    [(12,False),(11,False),(14,False)],
    [(25,True),(17.5,True),(17.5,True)],
    [(15,True),(-10,True),(15,True),(10,True),(25,True)],
    [],
]


def strip(names, descriptions, expected, size):
    image = QImage(3196,648,QImage.Format_RGB32)
    image.fill(QColor("#05161c"))
    painter = QPainter(image)
    for x, title, desc in zip([862,1598,2334], names, descriptions):
        for y, px, bold, text in [(165,40,True,title), (245,25,False,"属性锻造器" if expected else "强化符文"),
                                  (325,size,False,desc)]:
            font = QFont("Microsoft YaHei")
            font.setBold(bold)
            font.setPixelSize(px)
            painter.setFont(font)
            painter.setPen(QColor("#efe5cd" if bold else "#d0c9bc"))
            painter.drawText(QRect(x-233,y,466,120), Qt.AlignHCenter|Qt.AlignTop,text)
    painter.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    assert image.save(buf,"PNG")
    return base64.b64encode(bytes(buf.data()))


def run():
    app = QApplication(["stats_qa"])
    widget = offscreen_island()
    scanner = Scanner()
    popen = subprocess.Popen
    exe = str(_compile())
    def fixture(args, **kwargs):
        assert args == [exe]
        return popen([exe, "--fixture"], **kwargs)
    records = []
    correct = blank = wrong = 0
    try:
        with patch("ocr.subprocess.Popen", fixture):
            for size in (32, 24):
                for i,(names,desc,expected) in enumerate(CASES):
                    raw = scanner._read(strip(names,desc,expected,size))
                    scanner._choices(raw, CASES[-1][0])
                    cards = scanner.stat_cards
                    hit = [c["name"] for c in cards] == expected
                    observed = [(p["value"],p["percent"]) for c in cards for p in c.get("components",[c])]
                    hit &= len(observed) == len(VALUES[i])
                    for received, actual in zip(observed,VALUES[i]):
                        if received == actual:
                            correct += 1
                        elif received[0] is None:
                            blank += 1
                        else:
                            hit = False
                            wrong += 1
                    print(size, names, "匹配" if hit else "未匹配", [c.get("value") for c in cards])
                    records.append(dict(px=size, titles=names, recognized=cards, matched=hit))
                    if cards and size == 32:
                        state = dict(champion=350, level=18, live=True, mayhem=True, phase="InProgress",
                                     time=950, items=[6617,6616,3504], stat_cards=cards, shop_open=True)
                        guide = analyze(state,{350:dict(id=350,roles=["辅助","法师"])},{},{},{})
                        prompt = PromptGate().update(state,guide,100)
                        assert prompt == "stats"
                        view = make_view(state, [], guide, prompt)
                        widget.render_view(view)
                        widget.follow(FRAME)
                        out = QImage(widget.size(), QImage.Format_ARGB32_Premultiplied)
                        out.fill(QColor("#263b47"))
                        widget.render(out)
                        assert out.save(str(ROOT / "previews" / f"stat-choices-{i}.png"))
    finally:
        scanner.close()
    report = dict(synthetic=True, passed=sum(r["matched"] for r in records), total=len(records),
                  values=dict(correct=correct,unknown=blank,wrong=wrong),
                  scope="离线合成 4K 文字条，核对标题、顺序、已读数值和单位，无法确认的数字单独计入 unknown。", cases=records)
    (ROOT/"reports"/"4k-stat-ocr.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    return int(report["passed"] != report["total"])


if __name__ == "__main__":
    raise SystemExit(run())
