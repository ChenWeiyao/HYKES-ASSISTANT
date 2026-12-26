"""复盘与设置的原生 Qt 离屏交互验收。仅 --client 读取当前客户端的脱敏战绩。"""
from pathlib import Path
import sys
from threading import Event
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from qa.desktop_review import Fixture, QApplication, QLabel, QTest, Qt, cached, settle
from PyQt5.QtWidgets import QPushButton
from patch_sync import mode_catalog
from history import load_review

OUT = ROOT/"previews"/"review"


def sample():
    state = dict(phase="EndOfGame", champion=20, win=False, patch="16.24", variant="standard",
                 started_at=1755264480, time=180, kills=1, deaths=2, assists=5,
                 totalDamageTaken=130000, physicalDamageTaken=80000, totalDamageDealtToChampions=54321,
                 allies=[22,81,99,51], enemies=[107,18,41,11,114],
                 enemy_builds=[dict(champion=c,items=[3036,3031]) for c in (107,18)],
                 items=[3084,3083,3065,2502,4633,3068], augments=["钢化你心","深红钴蓝闪光","逃跑计划"])
    frames = [dict(time=t*60,level=t+3,kills=int(t>0),deaths=min(t,2),assists=min(2*t,5),
                   total_gold=t*1500,cs=t*8) for t in range(4)]
    return dict(state=state,frames=frames,error="",matches=[
        dict(champion=c,started_at=state["started_at"]-1800*i,time=180,win=i==1)
        for i,c in enumerate((20,202))])


def wait(p):
    for _ in range(150):
        if not p.tools.loading:
            settle(p)
            return
        QTest.qWait(80)
    raise AssertionError("战绩读取超过 12 秒")


def button(p, text):
    b = next(b for b in p.tools.body.widget().findChildren(QPushButton) if b.text()==text)
    assert b.isEnabled() and b.isVisible(),text
    return b


def check(p,name):
    settle(p)
    area = p.tools.body
    content = area.widget()
    assert not area.horizontalScrollBar().maximum(),name
    for w in content.findChildren((QLabel,QPushButton)):
        if not w.isVisible() or not w.text():
            continue
        assert w.width()>=5 and w.geometry().right()<content.width(),(name,w.text(),w.geometry())
        if isinstance(w,QLabel) and w.wordWrap():
            assert w.heightForWidth(w.width())<=w.height()+3,(name,w.text(),w.heightForWidth(w.width()),w.height())
        else:
            assert w.minimumSizeHint().width()<=w.width()+3,(name,w.text(),w.width())
    assert p.grab().save(str(OUT/f"{name}.png"))


def run(client):
    qt = QApplication(["review"])
    qt.setQuitOnLastWindowClosed(False)
    a = Fixture(qt)
    p = a.panel
    a.live = a.playing = False
    a.state = {"phase":"Lobby","champion":0}
    a.catalog = mode_catalog(cached("dictionary-0.json"),a.hub.ranks,a.patch)
    assert p.testAttribute(Qt.WA_DontShowOnScreen)
    OUT.mkdir(exist_ok=True,parents=True)
    p.resize(1080,744)
    p.show()
    p.select(157)
    settle(p)
    original = (p.current_id(), p.tabs.currentIndex(),dict(a.state))
    gate = Event()
    def delayed(stamp):
        gate.wait(10)
        return sample()
    with patch("desk_tools.load_review", delayed):
        p.history.click()
        assert p.tools.loading and not p.home.isVisible()
        old = p.tools.generation
        p.tools.back.click()
        gate.set()
        p.settings_btn.click()
        p.tools.accept_result(old,sample())
        settle(p)
        assert p.tools.kind=="settings" and not p.tools.data and a.step==-1
        p.tools.back.click()
    with patch("desk_tools.load_review",return_value={"error":"请先打开英雄联盟客户端并登录，再试一次。"}):
        p.history.click()
        wait(p)
        assert not p.tools.data.get("state")
        check(p,"empty")
        p.back()
    with patch("desk_tools.load_review",load_review if client else lambda stamp:sample()):
        p.history.click()
        wait(p)
        assert p.tools.data.get("state"),p.tools.data.get("error")
        state = p.tools.data["state"]
        print("champion",state["champion"],"matches",len(p.tools.data["matches"]))
        for z in (100,125,150):
            a.island.screen_obj.logicalDotsPerInch = lambda:96*z/100
            for theme in ("dark","light"):
                a.theme = theme
                p.apply_theme()
                for width in (460,680,900,1080):
                    p.resize(p.px(width),p.px(744))
                    check(p,f"review-{theme}-{width}-{z}")
                assert (p.current_id(),p.tabs.currentIndex(),a.state)==original
                if p.tools.data["frames"]:
                    button(p,"逐分钟查看").click()
                    assert p.tools.expanded
                    p.tools.body.verticalScrollBar().setValue(p.tools.body.verticalScrollBar().maximum())
                    check(p,f"timeline-{theme}-{z}")
                    button(p,"收起时间线").click()
                    p.tools.body.verticalScrollBar().setValue(0)
        if client and len(p.tools.data["matches"])>1:
            second = p.tools.data["matches"][1]
            with patch.object(p,"menu",side_effect=lambda b,rows,v,cb:cb(*rows[1])):
                p.tools.pick.click()
                assert p.tools.loading and not p.tools.data
            wait(p)
            assert p.tools.data["state"]["started_at"]==second["started_at"]
            assert p.tools.data["state"]["champion"]==second["champion"]
            check(p,"second")
        p.tools.back.click()
        assert (p.current_id(),p.tabs.currentIndex(),a.state)==original
        p.settings_btn.click()
        check(p,"settings")
        button(p,"开始体验").click()
        wait(p)
        for ix in range(6):
            assert a.step==ix
            if ix!=5:
                button(p,"下一步").click()
                settle(p)
        button(p,"结束体验").click()
        settle(p)
        assert a.step==-1
        p.hide()
        assert not p.tools.kind
    print("OK",OUT)


if __name__=="__main__":
    run("--client" in sys.argv)
