"""为每个决策时刻单独组织内容。返回空字典时不占用桌面。"""
from guide import aug_key, highlight, percent, prefer_routes
from stats import LABELS
from playstyle import label as style_label


def select_view(rows):
    if not rows:
        return {}
    options = []
    for h in highlight(rows, 5):
        if h["current"]:
            tag = "当前 · 常玩" if h["familiar"] else "当前英雄"
        else:
            tag = h["mark"] or h["fit"] or " / ".join(h["roles"][:2])
        options.append(dict(h, tag=tag))
    rank_only = not any(h["win"] is not None for h in options)
    return dict(kind="heroes", prompt="select", rows=options,
                label=f"可选英雄  {len(rows)}", rank_only=rank_only,
                metric="OP.GG 名次" if rank_only else "胜率")


def shop_view(state, guide):
    if guide.get("full"):
        return {}
    if plan := guide.get("quest_plan"):
        gold = state.get("gold")
        kind = plan["kind"]
        label = f"{gold:,} 金币  ·  {kind}" if type(gold) is int else kind
        lines = [("成装", " → ".join(plan["remaining"][:2]), f'{plan["due"]:,}', "build"),
                 ("理由", plan["reason"], "", "build")]
        return dict(kind="live", prompt="shop", label=label, metric="合成价",
                    lines=lines, first_items=plan["remaining"][:1], target_id=plan["target_id"],
                    component=guide.get("component"), quest_plan=plan)
    routes = guide.get("paths") or []
    singles = guide.get("singles") or []
    # 散件仅能指向单件参考时，不强行切回一套无关的三件出装。
    paths = prefer_routes(routes, singles)
    builds = routes if paths else singles
    style = guide.get("style") or {}
    limit = 1 if style.get("locked") or (builds and builds[0].get("started")) else 2
    if paths and style and limit==2:
        builds = [builds[0]]+sorted(builds[1:],key=lambda b:b.get("archetype")==style["key"])
    chosen = []
    first_items = []
    for build in builds:
        todo = build["remaining"]
        if todo and todo[0] not in first_items:
            first_items.append(todo[0])
            chosen.append(build)
            if len(chosen) == limit:
                break
    lines = []
    for i, build in enumerate(chosen):
        kind = ("成装" if paths else "单件") if i==0 else "备选"
        desc = " → ".join(build["remaining"][:3 if style and i==0 else 2])
        if i and style and build.get("archetype") and build["archetype"]!=style["key"]:
            desc = style_label(state.get("champion"),build["archetype"])+" · "+build["remaining"][0]
        lines.append((kind, desc, percent(build.get("win")), "build"))
    quest = guide.get("quest")
    if not lines and not quest:
        return {}
    if quest:
        lines.append(("任务",quest,"","aug"))
    gold = state.get("gold")
    left = f"{gold:,} 金币" if gold else "出装参考"
    reason = chosen[0].get("reason") if chosen else ""
    if not reason and guide.get("counters"):
        reason=guide["counters"][0]
    if style:
        left += "  ·  "+style["label"]
    elif reason:
        left += f"  ·  {reason}"
    part = guide.get("component")
    if part and (not first_items or part.get("target") != first_items[0]):
        part = None
    metric = ("整套胜率" if paths else "单件胜率") if chosen else ""
    return dict(kind="live", prompt="shop", lines=lines, label=left, component=part,
                first_items=first_items, target_id=chosen[0].get("target_id") if chosen else None,
                crit=guide.get("crit"), metric=metric)


def _stat_value(card):
    amount = card.get("value")
    if amount is None:
        return "—"
    return f"{amount:+g}" + ("%" if card.get("percent") else "")


def stat_view(cards):
    if len(cards) != 3:
        return {}
    lines = []
    for card in cards:
        name, detail = card["name"], card["reason"]
        parts = card.get("components") or []
        if parts:
            name = {"力量":"攻击力 / 法强", "迅捷":"攻速 / 急速", "坚不可摧":"护甲 / 魔抗",
                    "生命值与体型":"生命 / 体型", "移动速度":"移速 / 体型"}.get(name, name)
        value = " / ".join(_stat_value(p) for p in parts) if parts else _stat_value(card)
        lines.append((name, detail, value, "stat"))
    best = max(range(len(cards)), key=lambda i: cards[i]["score"])
    return dict(kind="live", prompt="stats", label="属性加成", metric="提升值",
                lines=lines, best=best, choice=True)


def make_view(state, rows, guide, prompt):
    if prompt == "select":
        v = select_view(rows)
        pair = guide.get("summoners")
        if v and pair and pair["champion"] == state.get("champion"):
            v["summoners"] = pair
    elif prompt == "stats":
        v = stat_view(guide.get("stat_cards") or [])
    elif prompt == "augment":
        count = 4 if len(state.get("choice_slots") or state.get("choices") or ())==4 else 3
        ranked = guide.get("augments",[])[:count]
        # 根据游戏画面的次序展示，评分只控制强调色。
        offered = list(dict.fromkeys(aug_key(s) for s in state.get("choices",[])))
        keyed = {aug_key(r["name"]):r for r in ranked}
        aligned = bool((state.get("ocr") or state.get("demo")) and len(offered)==len(keyed)==count
                       and set(offered)==set(keyed))
        # 即使只有两张标题可读，也保留它们的相对次序。
        ordered = ([keyed[k] for k in offered if k in keyed]
                   if len(keyed)==len(ranked) and keyed.keys() <= set(offered) else ranked)
        lines = []
        for row in ordered:
            data,reason = row,row["reason"]
            if row.get("high_win") and not state.get("manual"):
                data = row["high_win"]
                reason = "样本少" if data["n"]<1000 else "高胜率"
            if row.get("condition"):
                flag = reason+" · " if reason in ("高胜率","样本少") else ""
                reason = flag+"有前置条件"
            lines.append((row["name"],reason,percent(data.get("pick")),"aug",percent(data.get("win"))))
        if not lines:
            return {}
        title = "海克斯"
        if state.get("ocr") and len(lines)<count:
            title = f"海克斯  ·  识别到 {len(lines)} 项"
        if state.get("manual"):
            title = "海克斯  ·  手动对比"
        v = dict(kind="live",prompt=prompt,choice=True,lines=lines,label=title,metric="选取率",
                 win_metric="胜率", aligned=aligned, best=ordered.index(ranked[0]))
        # 条件按卡名绑定，避免局内排序或同名消歧引起错位。
        conditions = {r["name"]:r["condition"] for r in ordered if r.get("condition")}
        if conditions:
            v["conditions"] = conditions
        variants = guide.get("variants")
        if variants and len(lines)==count-1 and state.get("ocr") and variants["slot"] in range(count):
            pending = [(row["name"], tag, percent(row.get("pick")),"aug",percent(row.get("win")))
                       for row,tag in zip(variants["rows"],("击杀加速","驾驶飞弹"))]
            lines.insert(variants["slot"],pending[0])
            v.update(variant_slot=variants["slot"],variant_rows=pending,label="海克斯  ·  核对效果",best=-1)
        elif len(lines)==count and guide.get("reroll") and not state.get("manual"):
            v["reroll"] = guide["reroll"]
        if count==4:
            v["four_cards"] = True
    elif prompt == "level":
        skills = guide.get("skills")
        if not skills:
            return {}
        skill = skills[0]
        key = skill.get("next") or ""
        order = " → ".join(skill["order"])
        caption = "可加 "+key if key else "主升"
        v = dict(kind="live",prompt=prompt,skill=key,order=order,
                 lines=[(caption,order,percent(skill.get("win")),"build")])
    elif prompt == "shop":
        v = shop_view(state,guide)
    elif prompt == "result":
        v = history_view(state,guide,{})
        v.update(label="体验  ·  "+state.get("demo","终局复盘"),metric="",footer="")
    else:
        return {}
    style = guide.get("style") or {}
    if v and style and prompt in ("augment","level","shop","stats"):
        v["style"] = style["label"]
        if prompt=="augment" and len(v["lines"])==count and not v.get("variant_rows") and not state.get("manual"):
            v["label"] = "海克斯  ·  "+style["label"]
        if prompt=="stats":
            budget = guide.get("crit")
            v["label"] = "属性加成  ·  "+(f'暴击 {budget["current"]:g}%' if budget else style["label"])
    if v and prompt in ("shop","augment") and state.get("quest_pending"):
        v["quest_pending"] = state["quest_pending"]
    if v and state.get("dead"):
        v["dead"] = True
    if v and state.get("demo"):
        v["demo"] = True
        v["warn"] = True
        if prompt != "result":
            v["label"] = "体验  ·  "+v.get("label","技能加点")
    return v


def history_view(state, guide, items):
    if not state.get("champion"):
        return dict(prompt="history",note=state.get("notice","等待上局数据"))
    final = state["phase"]=="EndOfGame"
    lines=[]
    if "kills" in state:
        lines.append(("战绩", " / ".join(str(state.get(k,"—")) for k in ("kills","deaths","assists")),
                      f'等级 {state["level"]}',"board"))
    if "total_gold" in state:
        lines.append(("经济",f'{state["total_gold"]:,} 金币',f'{state.get("cs","—")} 刀',"board"))
    if final:
        if "win" in state:
            lines[0:1] = [("胜利" if state["win"] else "失败",*lines[0][1:])] if lines else []
        lines.append(("出装"," / ".join(items.get(i,str(i)) for i in state["items"][:2]),
                      str(len(state["items"]))+" 件","build"))
    elif not state.get("demo") and guide.get("skills"):
        route=guide["skills"][0]
        lines.append(("主升"," → ".join(route["order"]),percent(route.get("win")),"build"))
    elif state.get("demo"):
        lines.append(("出装","六件成装" if guide.get("full") else f'{len(state.get("items",[]))} 件装备',
                      f'等级 {state.get("level","—")}',"build"))
    if state.get("augments"):
        lines.append(("已选"," / ".join(state["augments"][:2]),f'{len(state["augments"])} 项',"aug"))
    foot = ""
    if not final and not state.get("demo") and guide.get("skills"):
        src = LABELS.get(guide["skills"][0]["source"])
        foot = f"主升胜率来自 {src}  {guide.get('patch','')}" if src else "按流派推荐主升"
    return dict(kind="live",prompt="history",label="对局复盘",metric="结算" if final else "暂停",
                lines=lines,footer=foot)
