"""用合成对局数据离屏检查浮窗尺寸、跨屏位置与长文本，无需客户端和网络。"""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qa.hud4k_qa import QApplication, QImage, QRect, Qt, offscreen_island
from PyQt5.QtCore import QRectF
from PyQt5.QtGui import QFontMetrics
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
        reroll=dict(name="秘术冲拳",win=63.4,single=3.2,three=9.6))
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
    return [select, cards, level, shop, dict(shop,dead=True), stats, quest, confirm,
            dict(cards,quest_pending="升级：无尽之刃",quest_key="Ctrl+Alt+Y")]


def run():
    app=QApplication(["hud-resolution"])
    widget=offscreen_island()
    views=cases()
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
                for dpi in (96,144,192,288):
                    display=screen(area,dpi)
                    screens.return_value=[display]
                    for zoom in (90,100,115,130):
                        widget.app.settings["zoom"]=zoom
                        widget.locate(display)
                        for view in views:
                            widget.render_view(view)
                            widget.follow(area)
                            rect=widget.geometry()
                            desc=(w,h,x,y,dpi,zoom,view["prompt"],rect.getRect())
                            assert widget.isHidden() and area.contains(rect),desc
                            if view.get("dead"):
                                for zone in (QRect(0,0,round(.223*h),round(.315*h)),
                                             QRect(0,0,round(.511*h),round(.103*h)),
                                             QRect(w//2-round(.1*h),0,round(.2*h),round(.07*h))):
                                    assert not rect.intersects(zone.translated(x,y)),desc
                            elif view["prompt"]=="level":
                                assert rect.top()>=y+round(h*.103),desc
                            if (w,h,dpi,zoom)==(3840,2160,144,100):
                                assert widget.factor==1.5,desc
                                if not view.get("dead"):
                                    assert rect.left()==x+21,desc
                            labels.clear()
                            image=QImage(widget.size(),QImage.Format_ARGB32_Premultiplied)
                            image.fill(Qt.transparent)
                            widget.render(image)
                            assert not image.isNull() and labels and not errors,(desc,errors)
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
                widget.follow(client)
                bounds=left.availableGeometry() if view["prompt"]=="select" else client.intersected(left.geometry())
                assert widget.screen_obj==left and bounds.contains(widget.geometry())
                samples+=1
        widget.app.settings["position"]=dict(screen="left",x=60,y=35)
        widget.follow(left.geometry())
        assert widget.x()==-1920+48+60 and widget.y()==35
        print(f"{len(sizes)} 种尺寸，{samples} 次布局检查通过。全程离屏，使用模拟数据。")


if __name__=="__main__":
    run()
