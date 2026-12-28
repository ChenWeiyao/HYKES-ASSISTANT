"""用合成对局数据离屏检查浮窗尺寸、跨屏位置与长文本，无需客户端和网络。"""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qa.hud4k_qa import QApplication, QImage, QRect, Qt, offscreen_island
from PyQt5.QtCore import QRectF
from PyQt5.QtGui import QFontMetrics
from guide import percent
from island import HUD_SIZE, font


def screen(box, dpi, label="test", inset=0):
    return SimpleNamespace(name=lambda:label, logicalDotsPerInch=lambda:dpi,
                           geometry=lambda:box, availableGeometry=lambda:box.adjusted(inset,0,0,0))


def cases():
    select=dict(prompt="select",label="可选英雄  5",metric="胜率",rank_only=False,
                rows=[dict(id=i,name=name,tag="当前 · 常玩",current=i==1,
                           familiar=True,records={},win=53.2)
                      for i,name in enumerate(("卡莎","菲奥娜","努努和威朗普","小炮","艾希"))],
                summoners=dict(names=["闪现","幽灵疾步"],ids=[4,6],equipped=False,win=51))
    cards=dict(prompt="augment",label="海克斯",lines=[
        (name,"物理输出","11.7%","aug","53.7%") for name in
        ("鼓声暴起 低音轰鸣","属性叠属性叠属性！","升级：兹若特传送门")],
        reroll=dict(name="属性叠属性叠属性！",win=63.4,pick=17.7,remaining=6,chance=40.0))
    targets=[dict(name="弹跳蜜蜂",pick=5.19,win=70.41,n=294700),
             dict(name="秘术冲拳",pick=17.99,win=65.1,n=1020776)]
    double=dict(cards,dead=True,reroll=dict(targets[0],targets=targets,remaining=3,chance=15.8))
    rare=[dict(name="和我一起困在这里",pick=.02,win=66.2,n=850),
          dict(name="沃格勒特的巫师帽",pick=.03,win=67.3,n=500)]
    pending=dict(cards,quest_pending="升级：无尽之刃",quest_key="Ctrl+Alt+Y",
                 lines=[("升级：无尽之刃","高胜率","9.3%","aug","66.1%"),*cards["lines"][1:]],
                 reroll=dict(rare[0],targets=rare,remaining=6,chance=65.7))
    shop=dict(prompt="shop",label="2,010 金币",metric="整套胜率",first_items=["无尽之刃","狂妄"],
              lines=[("成装","无尽之刃 → 多米尼克领主的致意 → 卢安娜的飓风","52.1%","build"),
                     ("备选","狂妄 → 鳄鱼的长名字装备测试测试","51.2%","build")],
              component=dict(name="十字镐",cost=875,reason="购买"))
    level=dict(prompt="level",skill="W",order="Q → W → E",lines=[("可加 W","","53.4%","build")])
    stats=dict(prompt="stats",label="属性加成",best=1,lines=[
        ("暴击几率","暴击已满","+8%","stat"),("攻击力","物理输出","+11","stat"),
        ("技能急速","技能循环","+11","stat")],dead=True)
    quest=dict(prompt="shop",label="12,000 金币  ·  强化联动",metric="合成价",first_items=["贪欲九头蛇"],
               lines=[("成装","贪欲九头蛇 → 巨型九头蛇","2,100","build"),
                      ("理由","现在可合，随后转联动装","","build")],
               component=dict(name="考尔菲德的战锤",cost=1050,reason="成装配件"))
    confirm=dict(quest,quest_pending="终极九头蛇",quest_key="Ctrl+Alt+Shift+F11",dead=True)
    tasks=dict(cards,lines=[("钢化你心","有前置条件","14.1%","aug","51.2%"),
                            ("弹跳蜜蜂","高胜率 · 有前置条件","5.2%","aug","70.4%"),
                            ("终极九头蛇","有前置条件","3.7%","aug","48.9%")],
               conditions={"钢化你心":"心之钢叠至 300 层","弹跳蜜蜂":"普攻弹跳命中英雄 10 次",
                           "终极九头蛇":"需持有巨型九头蛇、贪欲九头蛇、亵渎九头蛇"})
    four=dict(double,four_cards=True, best=3,
              lines=[(n,"技能触发","11.7%","aug","53.7%") for n in
                     ("终极刷新","利刃华尔兹","回归基本功","踢踏舞")])
    return [select, cards, level, shop, dict(shop,dead=True), stats, quest, confirm,
            dict(stats,dead=False), dict(level,dead=True), double, pending, tasks, four, dict(four,dead=False)]


def check_targets(view, labels):
    """确认所有目标及其统计都实际画出，包含换行后的名称和风险提示。"""
    roll = view["reroll"]
    content = "".join(labels)
    for target in roll["targets"]:
        for value in (target["name"], percent(target["pick"]), percent(target["win"])):
            assert value in content, (value,labels)
    assert f'刷到任一张约 {percent(roll["chance"])}' in labels, labels
    assert content.count("样本少") == sum(t["n"] < 1000 for t in roll["targets"]), labels
    if view.get("quest_pending"):
        assert "高胜率" in content and view["quest_key"] in content, labels


def check_safe(frame, rect, view):
    """HUD coordinates are relative to the full client, even when it spans displays."""
    if view["prompt"] == "select":
        return
    h = frame.height()
    dead = view.get("dead")
    zones = [QRect(0, 0, round((.53 if dead else .32)*h), round(.16*h)),
             QRect(frame.width()//2-round(.105*h), 0, 2*round(.105*h), round(.08*h))]
    if dead:
        zones.append(QRect(0, 0, round(.225*h), round(.315*h)))
    for zone in zones:
        blocked = zone.translated(frame.topLeft()).intersected(frame)
        assert not rect.intersects(blocked), (view["prompt"], dead, frame, rect, blocked)


def check_dark_hud(widget, views):
    """切换桌面主题后逐像素比较实际浮窗，另验底板仍为用户指定透明度的深色。"""
    demos = {}
    for v in views:
        demos.setdefault(v["prompt"], dict(v, demo=True, label="体验 · "+v.get("label","技能加点")))
    result = dict(prompt="history", label="体验 · 终局复盘", demo=True,
                  lines=[("战绩","8 / 3 / 5","等级 18","board")])
    cases = [*views, *demos.values(), result, dict(result,prompt="result"),
             dict(prompt="demo", demo=True, note="正在载入体验资料…")]
    for opacity in (65,85):
        with patch.dict(widget.app.settings, opacity=opacity):
            for i, view in enumerate(cases):
                images = []
                for theme in ("dark","light"):
                    with patch.object(widget.app, "theme", theme):
                        widget.render_view(view)
                        image = QImage(widget.size(), QImage.Format_ARGB32_Premultiplied)
                        image.fill(Qt.transparent)
                        widget.render(image)
                        assert widget.isHidden() and widget.app.theme == theme
                        # 取标题左侧内边距，避开描边、高光和文字。
                        bg = image.pixelColor(round(5*widget.factor), round(12*widget.factor))
                        assert bg.lightness() < 64 and abs(bg.alpha()-255*opacity/100) <= 1, (
                            i,view["prompt"],theme,bg.getRgb())
                        images.append(image)
                assert images[0] == images[1], (i,view["prompt"],opacity)
    print(f"{len(cases)} 个浮窗场景、两档透明度，切换桌面主题后深色画面逐像素一致。")


def run():
    app=QApplication(["hud-resolution"])
    widget=offscreen_island()
    views=cases()
    check_dark_hud(widget,views)
    text=widget.text
    labels=[]
    errors=[]
    def observe(s,x,y,width,height,color="text",bold=False,right=False,num=False,center=False):
        if not QRectF(0,0,widget.width_dp,widget.height_dp).contains(QRectF(x,y,width,height)):
            errors.append(("文字区域",s,x,y,width,height))
        if QFontMetrics(font(HUD_SIZE,bold,num)).elidedText(str(s),Qt.ElideRight,int(width))!=str(s):
            errors.append(("文字省略",s,width))
        labels.append(s)
        text(s,x,y,width,height,color,bold,right,num,center)
    widget.text=observe
    assert app.platformName()=="offscreen"
    samples=0
    sizes=((320,180),(427,239),(640,360),(800,600),(981,553),(1024,768),
           (1280,720),(1366,768),(1600,900),(1920,1080),(1920,1200),(2560,1440),
           (2560,1600),(3440,1440),(3840,2160),(5120,1440),(1080,1920),(768,3072),
           (6400,540),(7680,4320))
    with patch.object(QApplication,"screenAt",return_value=None),patch.object(QApplication,"screens") as screens:
        for w,h in sizes:
            for x,y in ((0,0),(-w,137)):
                area=QRect(x,y,w,h)
                for dpi in (96,120,144,192,288):
                    display=screen(area,dpi)
                    screens.return_value=[display]
                    for zoom in (90,100,115,130):
                        widget.app.settings["zoom"]=zoom
                        widget.locate(display)
                        for view in views:
                            widget.render_view(view)
                            assert widget.follow(area), (area,view["prompt"],view.get("dead"))
                            rect=widget.geometry()
                            desc=(w,h,x,y,dpi,zoom,view["prompt"],rect.getRect())
                            assert widget.isHidden() and area.contains(rect),desc
                            check_safe(area,rect,view)
                            if view.get("four_cards"):
                                assert rect.bottom()<y+round(h*.33),desc
                            elif not view.get("dead") and view["prompt"] in ("level","augment"):
                                assert rect.top()>=y+round(h*.16),desc
                            if (w,h,dpi,zoom)==(3840,2160,144,100):
                                assert widget.factor==1.5,desc
                                if view.get("four_cards") or view.get("dead") or view["prompt"] in ("shop","stats"):
                                    assert rect.top()==y+21 and rect.left()>=x+round(h*(.53 if view.get("dead") else .32)),desc
                                else:
                                    assert rect.left()==x+21,desc
                            labels.clear()
                            image=QImage(widget.size(),QImage.Format_ARGB32_Premultiplied)
                            image.fill(Qt.transparent)
                            widget.render(image)
                            assert not image.isNull() and labels and not errors,(desc,errors)
                            if view.get("reroll",{}).get("targets"):
                                check_targets(view,labels)
                            samples+=1

        # 左侧任务栏、跨屏及部分移出屏幕，使用可见客户区最大的屏幕。
        left=screen(QRect(-1920,0,1920,1080),144,"left",48)
        right=screen(QRect(0,0,2560,1440),96,"right")
        screens.return_value=[left,right]
        widget.app.settings.update(zoom=100)
        widget.locate(right)
        for client in (QRect(-990,60,1400,850),QRect(-2100,-80,1120,680),
                       QRect(-1530,200,800,600),QRect(-1010,247,780,461)):
            for view in views:
                widget.render_view(view)
                assert widget.follow(client)
                bounds=left.availableGeometry() if view["prompt"]=="select" else client.intersected(left.geometry())
                assert widget.screen_obj==left and bounds.contains(widget.geometry())
                check_safe(client,widget.geometry(),view)
                samples+=1

        # The client has room on one side for the champion list. Keep it outside.
        widget.render_view(views[0])
        for client,side in ((QRect(-1350,100,1300,720),"left"),(QRect(-1850,100,1300,720),"right")):
            assert widget.follow(client)
            rect=widget.geometry()
            assert left.availableGeometry().contains(rect)
            assert (rect.right()<client.left() if side=="left" else rect.left()>client.right())
            samples+=1

        # A conflict is temporary. A safe offset, relative to the taskbar, must survive.
        for dx,dy in ((60,35),(60,210),(60,440),(820,21),(1290,35)):
            saved=dict(screen="left",x=dx,y=dy)
            widget.app.settings["position"]=saved.copy()
            for view in views:
                widget.render_view(view)
                assert widget.follow(left.geometry())
                rect=widget.geometry()
                assert left.geometry().contains(rect)
                check_safe(left.geometry(),rect,view)
                if view.get("four_cards") and dy in (210,440):
                    assert rect.bottom()<round(left.geometry().height()*.33)
                elif view["prompt"]=="select" or dy==440 or dx==1290 or (dy==210 and not view.get("dead")):
                    assert (rect.x(),rect.y())==(-1920+48+dx,dy), (view["prompt"],rect,saved)
                assert widget.app.settings["position"]==saved
                samples+=1
        # A clipped 4K client can expose only the protected HUD, even at 340×190.
        blocked=QRect(2220,1250,3840,2160)
        for view in views[1:]:
            widget.render_view(view)
            assert widget.follow(blocked) is False, (view["prompt"],widget.geometry())
            assert widget.follow(right.geometry())
            check_safe(right.geometry(),widget.geometry(),view)
            samples+=2
        print(f"{len(sizes)} 种尺寸，{samples} 次布局检查通过。全程离屏，使用模拟数据。")


if __name__=="__main__":
    run()
