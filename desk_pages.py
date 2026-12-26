"""用原生 Qt 组件排版详情。所有建议和原始统计均由现有决策层提供。"""
import time
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPainter
from PyQt5.QtWidgets import (QWidget, QLabel, QPushButton, QHBoxLayout, QVBoxLayout, QSizePolicy)

from desk_widgets import image_tile, glyph, HeroCover, text_rendering
from guide import percent, count, version, prefer_routes, summoner_pair
from scoring import WIN_WEIGHT
from stats import HOME, LABELS


class Tile(QWidget):
    def __init__(self, desk, kind, obj, size):
        super().__init__()
        self.desk, self.kind, self.obj = desk, kind, obj
        self.setFixedSize(desk.px(size), desk.px(size))
        self.name = obj if kind=="item" else obj["name"]
        self.setAccessibleName(self.name)
        self.setToolTip(self.name)

    def paintEvent(self, event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        image_tile(p,getattr(self.desk.art,self.kind)(self.obj),self.rect(),
                   self.desk.px(9),"#18263b",self.name,self.kind=="augment")
        p.end()


class Pages:
    def __init__(self, desk, state, hero, details, guide):
        self.desk, self.app, self.px = desk, desk.app, desk.px
        self.state, self.hero, self.details, self.guide = state, hero, details, guide
        self.small = desk.body.width()/desk.scale < 635
        self.compact = desk.body.width()/desk.scale < 520
        self.page = QWidget()
        self.page.setObjectName("Page")
        self.page.setMinimumWidth(0)
        self.page.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.col = self.box(self.page, True, space=0)
        m = self.px(16 if self.small else 25)
        self.col.setContentsMargins(m, self.px(16 if self.small else 20), m, self.px(12))
        self.col.setAlignment(Qt.AlignTop)
        self.more = []

    def box(self, parent, vertical=False, pad=(0,0), space=8):
        cls=QVBoxLayout if vertical else QHBoxLayout
        if isinstance(parent,QWidget):
            layout=cls(parent)
        else:
            layout=cls()
            parent.addLayout(layout)
        x,y = map(self.px,pad)
        layout.setContentsMargins(x,y,x,y)
        layout.setSpacing(self.px(space))
        return layout

    def group(self):
        surface = QWidget()
        surface.setObjectName("Surface")
        self.col.addWidget(surface)
        return self.box(surface,True,(14 if self.small else 18,3),0)

    def label(self, layout, text, theme="Sub", *, grow=0, wrap=False, width=None, right=False, tip=None):
        label=QLabel()
        label.setFont(text_rendering())
        label.setTextFormat(Qt.PlainText)
        label.setText(str(text))
        label.setObjectName(theme)
        if wrap:
            label.setWordWrap(True)
            label.setMinimumWidth(0)
            label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        elif grow:
            label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
            label.setMinimumWidth(0)
        if right:
            label.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        if width:
            label.setFixedWidth(self.px(width))
        if tip:
            label.setToolTip(tip)
        layout.addWidget(label,grow)
        return label

    def sep(self, parent):
        line = QWidget()
        line.setObjectName("Line")
        line.setFixedHeight(self.px(1))
        parent.addWidget(line)

    def gap(self, size=14):
        self.col.addSpacing(self.px(size))

    def note(self, text, theme="Hint"):
        self.gap(8)
        self.label(self.col,text,theme,wrap=True)

    def button(self,layout,text,action,icon="right",name="Link"):
        b=QPushButton(text)
        b.setFont(text_rendering())
        b.setObjectName(name)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(lambda _:action())
        if icon:
            b.setIcon(glyph(icon,self.desk.colors["accent"],self.px(15)))
            b.setIconSize(b.icon().actualSize(b.sizeHint()))
        layout.addWidget(b)
        return b

    def head(self,title,tag="",jump=None,space=19):
        self.gap(space)
        h = self.box(self.col)
        self.label(h,title,"Heading")
        if tag:
            self.label(h,tag,"Badge")
        h.addStretch()
        if jump is not None:
            self.button(h, "查看详情" if jump==1 else "查看全部",
                        lambda:self.desk.tabs.setCurrentIndex(jump))
        self.gap(8)
        return h

    def notice(self,title,extra=""):
        self.gap(40)
        for text,mode in ((title,"Heading"),(extra,"Sub")):
            if text:
                line=self.label(self.col,text,mode,wrap=True)
                line.setAlignment(Qt.AlignCenter)
                self.gap(9)

    def summary(self):
        hero, me = self.hero, self.app.state.get("champion")
        r=self.box(self.col,space=13)
        r.addWidget(Tile(self.desk,"hero",hero,49))
        lines=self.box(r,True,space=5)
        bio=self.box(lines,space=10)
        self.label(bio,hero["name"],"Title")
        if not self.compact:
            self.label(bio,hero.get("title",""),"Sub")
        bio.addStretch()
        info = "本局英雄" if me==hero["id"] and self.state.get("live") else "英雄资料"
        desc = "  ·  ".join(filter(None,[info,self.desk.personal(hero["id"])]))
        self.label(lines,desc,"Hint",wrap=True)
        r.setStretch(1,1)
        for label,value in (("英雄胜率",percent(hero["win"])),("选取率",percent(hero.get("records",{}).get("aramkit",{}).get("pick")))):
            if self.compact and label=="选取率":
                continue
            group=self.box(r,True,space=3)
            self.label(group,value,"Big",right=True)
            self.label(group,label,"Hint",right=True,tip="同版本多站中位数" if label=="英雄胜率" else "ARAMKit 全分段")

    def caps(self, layout, order):
        simple=all(len(k)==1 for k in order)
        if not simple:
            self.label(layout," › ".join(order),"Name",grow=1,wrap=True)
            return
        for i, k in enumerate(order):
            if i:
                self.label(layout,"›","Hint")
            cap=self.label(layout,k,"Cap" if i else "FirstCap")
            cap.setFixedSize(self.px(27),self.px(27))
            cap.setAlignment(Qt.AlignCenter)

    @staticmethod
    def source(row):
        if row.get("source")=="rules":
            return "流派规则"
        return "  ·  ".join(filter(None,[LABELS.get(row.get("source")),count(row.get("n"))]))

    def metrics(self, parent, row, *, simple=False):
        for key, title in (("pick","选取率"),("win","胜率")):
            if key=="pick" and simple:
                continue
            col=self.box(parent,True,space=2)
            col.addStretch()
            self.label(col,percent(row.get(key)), "Rank" if key=="win" else "Number",
                       width=62 if not self.compact else 52, right=True,
                       tip=title+"    "+self.source(row))
            self.label(col,title,"Hint",right=True)
            col.addStretch()

    def gear(self, group, row, primary=False, first=False):
        gear=row["items"]
        r=self.box(group,pad=(0,13),space=12 if not self.small else 8)
        if self.small and len(gear)>1:
            content=self.box(r,True,space=7)
            icons=self.box(content,space=6)
            for name in gear:
                icons.addWidget(Tile(self.desk,"item",name,31))
            icons.addStretch()
            self.label(content," → ".join(gear),"Lead" if first else "Name",wrap=True)
        elif primary or len(gear)==1:
            content=self.box(r,space=8)
            for i,name in enumerate(gear):
                if i:
                    self.label(content,"›","Hint")
                content.addWidget(Tile(self.desk,"item",name,40 if primary else 36))
                line=self.box(content,True,space=2)
                self.label(line,name,"Name",wrap=True)
                if not primary:
                    self.label(line,self.source(row),"Hint",wrap=True)
                content.setStretch(content.count()-1,1)
        else:
            content=self.box(r,space=12)
            icons=self.box(content,space=4)
            for name in gear:
                icons.addWidget(Tile(self.desk,"item",name,35))
            line=self.box(content,True,space=4)
            self.label(line,"  →  ".join(gear),"Lead" if first else "Name",wrap=True)
            detail="  ·  ".join(filter(None,[self.source(row),row.get("reason")]))
            self.label(line,detail,"Hint",wrap=True)
            content.setStretch(1,1)
        r.setStretch(0,1)
        if self.small and not primary and len(gear)>1:
            self.label(content,self.source(row),"Hint",wrap=True)
        if len(gear)==1 and row.get("reason") and not self.small:
            self.label(r,row["reason"],"Badge")
        self.metrics(r,row,simple=primary)

    def spells(self):
        pair = summoner_pair(dict(self.state,phase="ChampSelect",champion=self.hero["id"]),
                             self.details,self.hero)
        return pair

    def overview(self):
        self.col.addWidget(HeroCover(self.desk,self.hero))
        g=self.guide
        style=g.get("style") or {}
        self.head("出装与技能",style.get("label",""),jump=1)
        group=self.group()
        paths=prefer_routes(g["paths"],g["singles"])
        builds=g["paths"] if paths else g["singles"]
        if plan := g.get("quest_plan"):
            self.label(group," → ".join(plan["remaining"]),"Lead",wrap=True)
            self.label(group,plan["name"]+"  ·  "+plan["reason"],"Sub",wrap=True)
            self.sep(group)
        elif builds:
            self.gear(group,builds[0],True)
            self.sep(group)
        elif g.get("full"):
            self.label(group,"已集齐六件成装","Sub")
        elif not self.details:
            self.label(group,self.loading(),"Sub",wrap=True)
        line=self.box(group,pad=(0,12),space=8)
        if g["skills"]:
            self.label(line,"主升顺序","Sub")
            self.caps(line,g["skills"][0]["order"])
        line.addStretch()
        if pair:=self.spells():
            self.label(line,"召唤师技能","Sub")
            self.label(line,"  +  ".join(pair["names"]),"Name")
        if not g["skills"] and not pair:
            self.label(line,"暂无技能样本","Hint")
        self.head("海克斯推荐",jump=2)
        if not g["augments"]:
            self.note(self.loading() if not self.details else "暂无强化统计")
            return
        group=self.group()
        for i,row in enumerate(g["augments"][:3]):
            if i:
                self.sep(group)
            self.augment(group,row,True)

    def loading(self):
        if any((s,self.hero.get("id")) in self.app.hub.busy for s in LABELS):
            return "正在同步英雄详情…"
        return "暂无同版本明细，请在数据来源页检查更新。"

    def builds(self):
        g=self.guide
        style=g.get("style") or {}
        tag=style.get("label","")
        if style:
            tag+=" · "+("手动指定" if style["manual"] else "本局判断" if style["locked"] else "初始参考")
        self.head("出装路线",tag)
        prefer=prefer_routes(g["paths"],g["singles"])
        choices=g["paths"] if prefer else g["singles"]
        plan=g.get("quest_plan")
        if (choices or plan) and not g.get("full"):
            banner=QWidget()
            banner.setObjectName("Priority")
            self.col.addWidget(banner)
            tipline=self.box(banner,pad=(14,11),space=12)
            part=g.get("component")
            next_item=(plan or choices[0])["remaining"][0]
            target=part["name"] if part else next_item
            tipline.addWidget(Tile(self.desk,"item",target,36))
            desc=self.box(tipline,True,space=3)
            tipline.setStretch(1,1)
            if part:
                action="先合成" if part["reason"]=="合成已有散件" else "先买"
                self.label(desc,f'{action}{target}    {part["cost"]:,} 金',"Lead",wrap=True)
                self.label(desc,"合成目标    "+next_item,"Sub",wrap=True)
            else:
                self.label(desc,("下一件    " if self.state.get("items") else "首件    ")+target,"Lead",wrap=True)
            if plan:
                self.label(desc,f'{plan["name"]}  ·  {plan["reason"]}',"Name",wrap=True)
                self.label(desc," → ".join(plan["remaining"])+f'    当前合成需 {plan["due"]:,} 金',"Sub",wrap=True)
            if g.get("counters") and not self.small:
                self.label(tipline,"   ·   ".join(g["counters"][:2]),"Sub")
            self.gap(10)
        if (g.get("counters") and (self.small or not choices)) or g.get("crit") or (g.get("quest") and not plan):
            tip=[]
            if g.get("counters") and (self.small or not choices):
                tip.append("  ·  ".join(g["counters"]))
            if budget:=g.get("crit"):
                tip.append(budget["reason"])
                if budget.get("replacement"):
                    tip.append(budget["replaced"]+" → "+budget["replacement"])
            if g.get("quest") and not plan:
                tip.append(g["quest"])
            self.label(self.col,"    ·    ".join(tip),"Sub",wrap=True)
            self.gap(10)
        def gear_list(rows):
            group=self.group()
            for i,row in enumerate(rows[:5]):
                if i:
                    self.sep(group)
                self.gear(group,row,first=i==0 and rows is choices)
        if plan and choices:
            self.head("常规出装参考")
        if g["full"]:
            self.label(self.col,"六件成装已满，暂停购买提示。","Sub")
        elif g["paths"]:
            gear_list(g["paths"])
        elif not plan:
            self.label(self.col,"当前背包适合参考单件出装。" if g["singles"] else self.loading(),"Sub",wrap=True)
        if g["singles"] and (not g["paths"] or not prefer_routes(g["paths"],g["singles"])):
            self.head("单件参考")
            gear_list(g["singles"])
        self.head("属性加点" if self.hero["id"]==523 else "技能主升顺序")
        if g["skills"]:
            group=self.group()
            for i,row in enumerate(g["skills"][:3]):
                if i:
                    self.sep(group)
                line=self.box(group,pad=(0,8),space=8)
                self.caps(line,row["order"])
                line.addStretch()
                if not self.small:
                    self.label(line,self.source(row),"Hint")
                self.metrics(line,row)
            if "回归基本功" in self.state.get("augments",[]):
                self.note("回归基本功已封印终极技能，暂停 R 提示。","Warn")
            elif self.hero["id"]==523:
                self.note("厄斐琉斯分配的是属性点，大招随等级自动提升。")
            elif style:
                self.note("加点优先级结合当前流派。技能胜率来自英雄整体样本。")
            else:
                seq=next((x.get("sequence") for x in self.details.get("opgg",{}).get("skills",[]) if x.get("sequence")),None)
                if seq:
                    self.note("OP.GG 前几级    "+"  ".join(seq[:8]))
        else:
            self.label(self.col,"暂无同版本加点记录","Hint")
        if pair:=self.spells():
            self.head("召唤师技能","已带" if pair.get("equipped") else "")
            line=self.box(self.group(),pad=(0,9))
            self.label(line,"  +  ".join(pair["names"]),"Name",grow=1,wrap=True)
            if not self.small:
                self.label(line,"ARAMKit  ·  "+count(pair.get("n")),"Hint")
            self.metrics(line,dict(pair,source="aramkit"))
        if g["singles"] and prefer_routes(g["paths"],g["singles"]):
            self.head("单件参考")
            gear_list(g["singles"])
        rates=self.hero.get("rates",{})
        if rates:
            self.note("英雄胜率    "+"     ".join(LABELS[s]+" "+percent(n) for s,n in rates.items()))
        self.note("成装先后会影响历史胜率。单件数据不代表购买顺序。")
        if self.state.get("live"):
            key = getattr(self.app,"shortcut",lambda _: "")("style")
            self.note(f"局内浮窗显示时，可按 {key} 切换流派。" if key else "右键托盘图标可切换本局流派。")

    def augment(self,group,row,brief=False):
        line=self.box(group,pad=(0,10 if brief else 14),space=12 if not self.small else 8)
        line.addWidget(Tile(self.desk,"augment",row,38 if brief else 42),0,Qt.AlignVCenter if brief else Qt.AlignTop)
        desc=self.box(line,True,space=4)
        line.setStretch(1,1)
        top=self.box(desc,space=10)
        self.label(top,row["name"],"Name",wrap=True if self.compact else False)
        tier=row.get("tier","")
        if tier and not self.compact:
            self.label(top,tier,{"黄金":"Warn","棱彩":"Tier"}.get(tier,"Hint"))
        if not self.compact:
            top.addStretch()
        if brief:
            self.label(desc,row.get("reason") or self.source(row),"Hint",wrap=True)
        else:
            self.label(desc,row.get("description") or "暂无效果描述","Sub",wrap=True)
            tags=[tier if self.compact else "", row.get("reason"), self.source(row) if row.get("source") else ""]
            if any(tags):
                text="  ·  ".join(filter(None,tags))
                if self.compact:
                    text=text.replace("  ·  "," · ").replace(" 万场","万场").replace(" 场","场")
                self.label(desc,text,"Hint",wrap=True)
        self.metrics(line,row)

    def catalog(self, rows, description):
        if description:
            self.note(description)
        if not rows:
            self.notice("没有匹配的海克斯" if self.desk.aug_search.text() or self.desk.tier else "暂无强化明细",
                        "试试完整名称或其他品质。" if self.details else self.loading())
            return
        self.gap(14)
        self.aug_list=self.group()
        self.more=list(rows)
        self.append_batch()

    def append_batch(self):
        for row in self.more[:16]:
            if self.aug_list.count():
                self.sep(self.aug_list)
            self.augment(self.aug_list,row)
        del self.more[:16]

    def sources(self):
        app, hub=self.app,self.app.hub
        head=self.box(self.col)
        self.label(head,"数据来源","Title")
        if app.patch:
            self.label(head,f"补丁 {app.patch}","Badge")
        head.addStretch()
        if app.state.get("mayhem_variant") == "classic":
            self.note("检测到经典模式版。此页为普通海克斯大乱斗资料，本局自动提示已暂停。","Warn")
        elif not getattr(hub,"ready",True):
            self.note("等待同版词库和装备配方。同步前暂停相关建议，助手会自动重试。","Warn")
        else:
            basis = "本机客户端" if getattr(hub,"game_patch","") else "公开数据"
            self.note(f"按{basis}版本匹配普通海克斯大乱斗。每 30 分钟同步，换版时立即检查。","Sub")
        self.gap(16)
        group=self.group()
        for i,(src,name) in enumerate(LABELS.items()):
            if i:
                self.sep(group)
            row=self.box(group,pad=(0,13),space=12)
            data=hub.ranks.get(src,{})
            timestamp=data.get("fetched_at")
            stamp=time.strftime("%m-%d %H:%M",time.localtime(timestamp)) if timestamp else "等待同步"
            status=hub.status.get((src,0),"同步中")
            if data and version(data)!=app.patch:
                status+=" · 版本不同，未合并"
            section=self.box(row,True,space=5)
            row.setStretch(0,1)
            line=self.box(section)
            self.label(line,name,"Heading")
            self.label(line,status,"Good" if status=="在线" else "Warn" if "失败" in status or "不同" in status else "Hint")
            line.addStretch()
            if not self.small:
                self.label(line,stamp,"Hint",tip="本机最近更新时间")
            note=data.get("note","")
            if note.startswith("数据来源"):
                note=note.partition(" · ")[2] or note
            if self.small:
                note=stamp+"    "+note
            self.label(section,note or "暂时没有版本说明","Hint",wrap=True)
            actions=self.box(row, self.small,space=5)
            detail=hub.details.get(self.hero.get("id"),{}).get(src)
            if detail and detail.get("url"):
                b=self.button(actions,self.hero.get("name","英雄")+"详情",lambda u=detail["url"]:self.desk.open_url(u),"go")
                b.setToolTip(hub.status.get((src,self.hero["id"]),""))
            self.button(actions,"网站",lambda u=data.get("url") or HOME[src]:self.desk.open_url(u),"go")
        self.head("推荐依据")
        self.label(self.col,f"候选基础分按修正胜率 {WIN_WEIGHT:.0%}、选取率 {1-WIN_WEIGHT:.0%} 加权，再结合流派、阵容和装备调整。"
                   "英雄胜率取同版本各站中位数，不累加样本。已知不足 250 场的明细不参与推荐。","Sub",wrap=True)
        self.note("近玩来自最近 20 局里的海克斯场次。提前结束或不足 5 分钟的对局不增加偏好分。"
                  "英雄选取率来自 ARAMKit，强化的两个指标取自同一条英雄记录。OP.GG 提供名次及热门路线。")
        self.head("本地与隐私",space=16)
        self.label(self.col,"助手只读本机对局接口，画面识别在本机完成。联网请求公开统计、英雄原画和图标。","Sub",wrap=True)
        self.note("英雄原画来自 Riot Data Dragon。个人测试版，未经 Riot 或腾讯认证。")
        self.note("海斗助手 isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games and all associated properties are trademarks or registered trademarks of Riot Games, Inc.")
