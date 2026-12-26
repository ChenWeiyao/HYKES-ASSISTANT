"""本机 Qt 视觉与交互验收，使用只读客户端，测试期间不往游戏发送任何输入。"""
import json
from PyQt5.QtCore import Qt, QRect
from PyQt5.QtTest import QTest
from island import user
from stats import ROOT, LABELS


def exercise(app):
    target = ROOT / "previews"
    target.mkdir(exist_ok=True)
    result = {}
    try:
        screen = app.island.screen_obj
        result.update(screen=screen.name(), size=str(screen.geometry()),
                      phase=app.state["phase"], heroes=len(app.heroes),
                      rankings={s:app.hub.status.get((s,0)) for s in LABELS})
        assert app.heroes, "no data"
        app.island.lock(True)
        assert user.GetWindowLongW(int(app.island.winId()),-20) & 0x20
        app.island.lock(False)
        assert not user.GetWindowLongW(int(app.island.winId()),-20) & 0x20
        app.panel.setAttribute(Qt.WA_DontShowOnScreen)
        QTest.qWait(1800)
        for theme in ("dark","light"):
            app.theme=theme
            app.theme_ui()
            app.step=-1
            app.tick()
            assert not app.island.isVisible(), "idle overlay"
            result["idle_hidden"]=True
            for i,name in enumerate(("select","live","aug","shop","stats","last")):
                app.step=i
                app.tick()
                QTest.qWait(2400 if i==0 and theme=="dark" else 300)
                app.tick()
                v=app.view
                assert app.island.isVisible()
                assert v.get("prompt")==("select","level","augment","shop","stats","history")[i],v
                result[name]=[v.get("kind"),len(v.get("lines",v.get("rows",[])))]
                if name=="shop":
                    QTest.qWait(600)
                app.island.grab().save(str(target / f"{theme}-{name}.png"))
            app.step=-1
            app.tick()
            app.open_panel("board")
            for j, name in enumerate(("board","builds","catalog","sources")):
                app.panel.tabs.setCurrentIndex(j)
                QTest.qWait(330)
                app.panel.render()
                app.panel.grab().save(str(target/f"{theme}-{name}.png"))
                result[f"{theme}-{name}"]=app.panel.view.horizontalScrollBar().maximum()
            app.panel.hide()
        app.open_panel("board")
        p = app.panel
        previous = p.current_id()
        p.history.click()
        assert p.tools.kind=="review" and p.tools.loading
        for _ in range(120):
            QTest.qWait(100)
            if not p.tools.loading:
                break
        assert not p.tools.loading
        data = p.tools.data
        assert data.get("error") or data.get("state",{}).get("champion")
        assert p.current_id()==previous and not app.island.isVisible()
        p.grab().save(str(target/"review.png"))
        result["review"] = dict(frames=len(data.get("frames",())),matches=len(data.get("matches",())))
        p.tools.back.click()
        p.settings_btn.click()
        assert p.tools.kind=="settings"
        p.grab().save(str(target/"settings.png"))
        p.tools.back.click()
        p.hide()
        # 在实际多显示器坐标里测试自动跟随窗口，包含左屏负坐标与不同 DPI。
        result["game_bounds"]=[]
        saved_position=app.settings.pop("position",None)
        for display in app.qt.screens():
            g=display.geometry()
            for h in (min(1080,g.height()),g.height()):
                box=QRect(0,0,min(g.width(),round(16*h/9)),h)
                box.moveCenter(g.center())
                app.island.render_view(dict(prompt="augment",kind="live",lines=[
                    ("甲","试验","1%","aug","53%"),("乙","试验","2%","aug","50%"),("丙","试验","3%","aug","48%")]))
                assert app.island.follow(box)
                target_panel=QRect(box.left(),box.top(),round(h*.32),round(h*.16))
                assert not app.island.geometry().intersects(target_panel)
                assert box.contains(app.island.geometry()), (box,app.island.geometry())
                result["game_bounds"].append([box.x(),box.y(),box.width(),box.height(),
                                              app.island.x(),app.island.y(),app.island.width(),app.island.height()])
                shop=dict(prompt="shop",lines=[
                    ("成装","卢安娜的飓风 → 无尽之刃","52.1%","build")],first_items=["卢安娜的飓风"])
                for prompt in (shop,dict(prompt="stats",best=0,lines=[
                        ("攻击力","物理输出","+11","stat"),("生命值","生存","+80","stat")])):
                    app.island.render_view(prompt)
                    assert app.island.follow(box)
                    assert box.contains(app.island.geometry())
                    assert not app.island.geometry().intersects(target_panel)
                app.island.render_view(dict(shop,dead=True))
                assert app.island.follow(box)
                # 排除阵亡回放、目标面板和屏幕正上方的控制条。
                for region in (QRect(0,0,round(h*.223),round(h*.315)),
                               QRect(0,0,round(h*.53),round(h*.16)),
                               QRect(box.width()//2-round(.10*h),0,round(.2*h),round(.07*h))):
                    assert not app.island.geometry().intersects(region.translated(box.topLeft()))
                assert box.contains(app.island.geometry())
                assert not app.island.grab().isNull()
                app.island.render_view(dict(prompt="level",skill="W",order="Q → W → E",
                                            lines=[("可加 W","Q → W → E","53.4%","build")]))
                assert app.island.follow(box)
                assert app.island.y() >= box.top() + round(.16*h)
                assert box.contains(app.island.geometry())
        result["death_anchor"]="beside_recap"
        result["level_anchor"]="below_target"
        result["target_panel_clear"]=["level","augment","shop","stats"]
        if saved_position:
            app.settings["position"]=saved_position
        app.island.locate(screen)
        sizes=[]
        for size in (90,100,115,130):
            app.resize_island(size)
            sizes.append(app.island.grab().width())
        assert sorted(set(sizes))==sizes
        result["overlay_widths"]=sizes
        result["alpha"]=[]
        for opacity in (45,65,80,95):
            app.set_opacity(opacity)
            a=app.island.grab().toImage().pixelColor(6,9).alpha()
            result["alpha"].append(a)
            assert abs(a-round(2.55*opacity))<=1
        result["rankings"]={s:app.hub.status.get((s,0)) for s in LABELS}
        print(json.dumps(result,ensure_ascii=False),flush=True)
        (target/"checks.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
        app.qt.exit(0)
    except Exception:
        import logging
        logging.exception('窗口验收失败')
        app.qt.exit(1)
