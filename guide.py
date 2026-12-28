"""独立于界面和网络的决策参考。胜率均为历史原始百分比，不预测个人本局胜负。"""
from __future__ import annotations
import re
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from statistics import median
from skill_rules import available_skills, recommended_key
from stat_advice import stat_options
from component_plan import recommend_component
from quest_plan import plan_quest, quest_status
from gear_rules import REWARDS, canonical, task_condition
from gear_synergy import gear_bonus
from reroll import estimate_reroll, high_win
from crit_plan import overflow_cost, panel_crit, plan_crit, retained_value
from scoring import hero_baseline, sample_ok, valid_rate, weighted_score
import playstyle

ROLES = {"Mage": "法师", "Support": "辅助", "Tank": "坦克", "Fighter": "战士",
         "Assassin": "刺客", "Marksman": "射手"}


def version(x):
    m = re.search(r"(\d+)\.(\d+)", str(x.get("version", "")))
    return ".".join(m.groups()) if m else ""


def compatible(sources, patch):
    return {s: d for s, d in sources.items() if not patch or version(d) == patch}


def norm(s):
    return re.sub(r"[\s·，。！!：:、‘’'\-]+", "", str(s)).casefold()


def aug_key(s):
    # 1322 与 3004 共享前四字，只有后者的正式名称有叹号。
    key = norm(s)
    return key+"!" if key=="罪恶快感" and str(s).rstrip().endswith(("!","！")) else key


def percent(n):
    if n is None:
        return "—"
    value = Decimal(str(n))
    if 0 < value < Decimal("0.01"):
        return "<0.01%"
    precision = Decimal("0.01") if 0 < value < Decimal("0.1") else Decimal("0.1")
    return f"{value.quantize(precision, rounding=ROUND_HALF_UP)}%"


def count(n):
    if n is None:
        return "样本未标"
    return (f"{n / 10000:.1f} 万" if n >= 10000 else f"{n:,} ") + "场"


def ranking(sources):
    # 多站可能复用同一批对局。一个来源一个数值，不把它们当独立样本累加。
    patches = Counter(version(d) for d in sources.values() if version(d)
                      and any(a.get("win") is not None for a in d.get("rows", [])))
    patch = max(patches, key=lambda k: (patches[k], tuple(map(int, k.split(".")))),
                default=version(sources.get("opgg", {})))
    heroes = {}
    for src in ("opgg", "hexdata", "haidou", "aramkit"):
        d = compatible(sources, patch).get(src, {})
        for r in d.get("rows", []):
            cid = int(r["id"])
            h = heroes.setdefault(cid, dict(id=cid, name="", slug="", roles=[], rates={}, records={}))
            for k in ("name", "slug", "title", "icon"):
                if r.get(k):
                    h[k] = r[k]
            if r.get("roles"):
                h["roles"] = [ROLES.get(role, role) for role in r["roles"]]
            h["records"][src] = r
            if valid_rate(r.get("win")) and sample_ok(r):
                h["rates"][src] = r["win"]
    for h in heroes.values():
        h["win"] = median(h["rates"].values()) if h["rates"] else None
        # 每站独立算分，避免用甲站的胜率乘上乙站的选取率或样本量。
        rows = [h["records"][s] for s in h["rates"]]
        pairs = [r for r in rows if valid_rate(r.get("pick"))]
        if rows:
            h["selection_score"] = median(weighted_score(r) for r in pairs or rows)
        h["name"] = h["name"] or h["slug"] or f"#{h['id']}"
    return patch, heroes


def normalize_state(state, heroes):
    aliases = {norm(h[k]): cid for cid, h in heroes.items() for k in ("name", "title", "slug")
               if h.get(k)}

    def lookup(key):
        if str(key).isdigit():
            return int(key)
        return aliases.get(norm(key), 0)

    out = dict(state)
    out["champion"] = lookup(state.get("champion", 0))
    for k in ("enemies", "allies", "candidates"):
        out[k] = list(dict.fromkeys(cid for x in state.get(k, []) if (cid := lookup(x))))
    return out


def hero_rows(heroes, state, candidates=None):
    recent = state.get("recent", {})
    mastery = state.get("mastery", {})
    best = sorted((cid for cid in mastery if mastery[cid] > 0), key=mastery.get, reverse=True)[:10]
    allies = [heroes[c] for c in state.get("allies", []) if c in heroes]
    lacks_front = len(allies) >= 3 and not any("坦克" in a["roles"] for a in allies)
    result = []
    for cid in heroes if candidates is None else candidates:
        h = heroes.get(cid)
        if not h:
            continue
        played, points = recent.get(cid, 0), mastery.get(cid, 0)
        valid = state.get("recent_full", recent).get(cid, 0)
        familiar = valid >= 2 or cid in best
        mark = f"近玩 {played} 局" if played else ("熟练前十" if cid in best else "")
        if valid>=2:
            mark = f"常玩 · {valid} 局"
        elif cid in best:
            mark = "熟练前十"
        elif played and not valid:
            mark = "仅短局"
        fit = "补前排" if lacks_front and "坦克" in h["roles"] else ""
        # 总榜按胜率查阅。只有选人候选会叠加熟悉度与队伍补位。
        score = h["win"] if h["win"] is not None else -1
        if candidates is not None:
            score = h.get("selection_score")
            if score is None:
                score = weighted_score(h)
            score += min(2, valid * .65) + .8 * (cid in best) + 1.2 * bool(fit)
        result.append(dict(h, score=score, familiar=familiar, mark=mark, fit=fit,
                           played=played, points=points, current=cid == state.get("champion")))
    return sorted(result, key=lambda r: (-r["score"], r.get("records", {}).get("opgg", {}).get("rank") or 999))


def highlight(rows, slots):
    chosen = rows[:slots]
    for key in (("familiar", "current") if slots > 1 else ()):
        extra = next((r for r in rows if r[key]), None)
        if extra and extra not in chosen and chosen:
            idx = next((i for i in reversed(range(1, len(chosen))) if not chosen[i]["familiar"]), -1)
            chosen[idx] = extra
    return sorted(chosen, key=lambda r: -r["score"])


def context(state, heroes, item_names):
    enemy = [heroes[i] for i in state.get("enemies", []) if i in heroes]
    tags = Counter(x for h in enemy for x in h["roles"])
    counters = []
    buys = [item_names.get(i, "") for i in state.get("enemy_items", [])]
    if tags["坦克"] >= 2 or sum(n in ("心之钢", "狂徒铠甲", "无终恨意") for n in buys) >= 2:
        counters.append(("多前排", "穿透|穿甲|最大生命值的|百分比|破败|多米尼克|虚空之杖|兰德里|黑色切割|凡性的提醒|巨人杀手|赛瑞尔达|穿针引线"))
    if tags["法师"] >= 3:
        counters.append(("法师多", "魔法抗性|魔抗|败魔|自然之力|振奋|女妖|饮魔|玛莫提乌斯|智慧末刃|水银"))
    if tags["射手"] >= 2:
        counters.append(("射手多", "护甲(?!穿透)|兰顿|冰霜之心|荆棘|死亡之舞|铁板靴|中娅"))
    if tags["刺客"] >= 2:
        counters.append(("防突进", "护盾|金身|中娅|盾弓|斯特拉克|复活|守护天使|死亡之舞"))
    healing = {8, 16, 19, 36, 50, 266, 350, 420, 517}
    if len(healing.intersection(state.get("enemies", []))) >= 2 or sum(
            n in ("饮血剑", "贪欲九头蛇", "振奋盔甲") for n in buys) >= 2:
        counters.append(("回复多", "重伤|莫雷洛|凡性的提醒|荆棘|链锯剑"))
    return counters


def summoner_pair(state, details, hero=None):
    """选人面板只读英雄对应的海克斯大乱斗技能对，忽略 D/F 顺序。"""
    if state.get("phase") != "ChampSelect" or not state.get("champion"):
        return None
    from sources_world import SUMMONER_NAMES
    pairs = [x for x in details.get("aramkit", {}).get("summoners") or ()
             if isinstance(x,dict) and isinstance(x.get("ids"),list) and len(x["ids"])==2
             and all(type(k) is int and k in SUMMONER_NAMES for k in x["ids"]) and len(set(x["ids"]))==2
             and isinstance(x.get("names"),list) and len(x["names"])==2 and all(x["names"])
             and type(x.get("n")) is int and x["n"]>=250 and type(x.get("win")) in (float,int)
             and 0<=x["win"]<=100]
    if not pairs:
        return None
    base = hero_baseline(hero or {}, "aramkit")
    selected = max(pairs, key=lambda x: (weighted_score(x, base), x["n"], -(x.get("rank") or 99)))
    return dict(selected, equipped=set(state.get("spells") or ()) == set(selected["ids"]),
                champion=state["champion"])


TRANSFORM = {3040:3003,3042:3004,3121:3119,2530:2526}
UNIQUE_GROUPS = ({3033,3036,6694},{6673,3156,3053},{3135,3137})


def item_base(i, meta):
    return meta.get(i,{}).get("transformFrom") or TRANSFORM.get(i,i)


def _boot(i, meta):
    return i == 1001 or 1001 in (meta.get(i, {}).get("from") or ())


def _recipe_progress(target, inventory, meta):
    """计算下一件成装能消化的散件。已合成的中间件与其原料不能重复计入。"""
    if not target or _boot(target, meta):
        return 0, 0
    available = inventory.copy()
    used = []

    def visit(key, ancestors):
        if key in ancestors or _boot(key, meta):
            return
        if available[key] > 0:
            available[key] -= 1
            used.append(key)
            return
        for child in meta.get(key, {}).get("from") or ():
            visit(child, ancestors | {key})

    for part in meta.get(target, {}).get("from") or ():
        visit(part, {target})
    return sum(meta.get(i, {}).get("priceTotal") or 0 for i in used), len(used)


def routes(details, state, hero, item_names, counters, meta=None, style=None):
    meta = meta or {}
    inventory = state.get("items", [])
    finished = sum(bool(meta.get(i,{}).get("isFinal")) for i in inventory)
    if finished >= 6:
        return [], []
    stock = Counter(item_base(i,meta) for i in inventory)
    bought = set(stock)
    core = sum(bool(meta.get(i,{}).get("isFinal")) and not _boot(item_base(i,meta),meta)
               for i in inventory)
    progress = {}
    loss = overflow_cost(state, meta)
    value = {}
    gear_scores = {}
    equipped = {item_names[i] for i in bought.union(inventory) if i in item_names}
    if "时光发条：心之钢" in (state.get("augments") or ()):
        # 任务会发放心之钢，不能把未入包的成装算成真实的已购证据。
        reward_names_pending = {"心之钢"}
    else:
        reward_names_pending = set()
    reward_names = {reward for reward, _ in REWARDS.values()}
    known = {name:key for key,name in item_names.items()}
    for task,(reward, components) in REWARDS.items():
        if reward in equipped:
            equipped.update(state.get("gear_rules",{}).get(task,{}).get("parts",components))
    result = []
    for source, d in details.items():
        base = hero_baseline(hero, source)
        records = d.get("builds", [])
        if style and source=="aramkit":
            records = records+playstyle.extra_builds(style, state, details, stock, core, item_base, meta)
        for x in records:
            items = x.get("items") or []
            if not items or not sample_ok(x):
                continue
            ids = x.get("ids") or x.get("item_ids") or []
            keys = [item_base(ids[j] if j < len(ids) else known.get(n),meta)
                    for j,n in enumerate(items)]
            if style:
                if len(keys)>1:
                    # 未知流派的跨站路线只留在缺少分流数据时使用。
                    if not x.get("archetype") or (style["locked"] and x["archetype"]!=style["key"]):
                        continue
                elif (not meta.get(keys[0],{}).get("isFinal",True)
                      or _boot(keys[0],meta) or not playstyle.compatible_item(
                          style["key"], keys[0], meta, state.get("champion"))):
                    continue
            if (any(k in {223069,226668,228002,994403} or meta.get(k,{}).get("acquisition")=="conditional"
                    for k in keys) or any(name in reward_names for name in items)):
                continue
            names = [item_names.get(key, n) for key,n in zip(keys,items)]
            missing = [(k,n) for k,n in zip(keys,names) if n not in equipped and k not in bought and n not in reward_names_pending]
            if not missing:
                continue
            # 同组穿透及护盾装互斥。避免已经购买一件后仍建议同组的其他装备。
            if any(bought & group and any(k in group for k,_ in missing)
                   for group in UNIQUE_GROUPS):
                continue
            unowned = [n for k,n in missing]
            matched = sum(not _boot(k,meta) and (n in equipped or k in bought)
                          for k,n in zip(keys,names))
            reason = next((tag for tag, pattern in counters if re.search(pattern, unowned[0])), "")
            if core>=3 and len(items)>1:
                continue
            target = missing[0][0]
            # 先按满暴后的实际净增量修正，再加阵容收益。共享的十字镐不会锁死盾弓。
            if loss and target not in value:
                value[target] = retained_value(target, inventory, meta, loss)
            score = weighted_score(x, base) * value.get(target, 1.) + 4*bool(reason)
            if target not in gear_scores:
                gear_scores[target] = gear_bonus(state, target, meta)
            bonus, gear_reason = gear_scores[target]
            if not (loss and meta.get(target, {}).get("critChance")):
                score += bonus
            else:
                gear_reason = ""
            if target not in progress:
                progress[target] = _recipe_progress(target, stock, meta)
            spent, parts = progress[target]
            if parts:
                reason = reason or "已有散件"
            result.append(dict(x, items=names, score=score, remaining=unowned, target_id=target, source=source,
                               reason=reason, gear_reason=gear_reason, matched=matched, parts=parts, spent=spent,
                               started=bool(core or matched or parts)))
    seen, paths, singles = set(), [], []
    # 先尊重已买的成装，再比较下一件可用的散件价值与数量，最后才比较统计分。
    for x in sorted(result, key=lambda r: playstyle.order_key(r,style), reverse=True):
        key = tuple(sorted(x["remaining"])), len(x["items"]) > 1
        if key not in seen:
            (paths if key[1] else singles).append(x)
            seen.add(key)
    # 单件只作备选，不能作为第几件成装的证据。
    return paths, singles


APHELIOS_STATS = {"Q": "Q攻击力", "W": "W攻速", "E": "E穿甲"}


def skill_options(details, hero, state):
    cid = hero.get("id") or state.get("champion")
    rows = [dict(x, source=s) for s,d in details.items() for x in d.get("skills", [])
            if x.get("order") and sample_ok(x) and set(x["order"]) <= set("QWER")]
    rows.sort(key=lambda x: weighted_score(x, hero_baseline(hero, x["source"])), reverse=True)
    preferred = playstyle.priority(state)
    if preferred:
        order = list(preferred)
        if not any(x["order"]==order for x in rows):
            rows.append(dict(order=order,source="rules",win=None,n=None,pick=None))
        rows.sort(key=lambda x:x["order"]!=order)
    available = available_skills(state, cid)
    options = []
    for x in rows:
        if cid == 523:
            # 厄斐琉斯的 abilityLevel 表示当前武器技能，无法反映已分配属性点。
            # R 在 6、11、16 级自动提升。只保留完整的属性优先级，舍弃逐级按键。
            keys = list(x["order"])
            if len(keys) != 3 or set(keys) != APHELIOS_STATS.keys():
                continue
            x["keys"] = keys
            x["order"] = [APHELIOS_STATS[k] for k in keys]
            x.pop("sequence", None)
        if any(x["order"] == r["order"] for r in options):
            continue
        x["next"] = recommended_key(state, cid, x["order"], available)
        options.append(x)
    return options


def catalog_of(*lists):
    result = {}
    for rows in lists:
        for a in rows:
            name = aug_key(a.get("name", ""))
            if name:
                entry = result.setdefault(name, {})
                entry.update({k: a[k] for k in ("id", "name", "description", "tier", "icon") if a.get(k)})
    return result


def augment_options(details, catalog, state, hero, counters, item_names):
    by_name = {}
    quality = {}
    for source in ("aramkit", "opgg", "haidou", "hexdata"):
        for a in details.get(source, {}).get("augments", []):
            if not sample_ok(a):
                continue
            key = aug_key(a["name"])
            rec = by_name.setdefault(key, dict(catalog.get(key, {}), sources=[]))
            rec["sources"].append(source)
            # 两个指标始终整行选自同一英雄的同一来源，不拼接分母。
            # 优先双指标和明确样本量，等质时按上面的来源顺序。
            metrics = {k:a[k] for k in ("pick","win") if valid_rate(a.get(k))}
            confidence = (len(metrics), bool(a.get("n")))
            if metrics and confidence>quality.get(key,(0,False)):
                quality[key] = confidence
                rec.pop("win",None)
                rec.pop("pick",None)
                rec.update(metrics, n=a.get("n"), source=source)
            for field in ("name", "description", "tier"):
                if a.get(field) and not rec.get(field):
                    rec[field] = a[field]
    selected = {aug_key(s) for s in state.get("augments", [])}
    linked = {}
    if selected:
        for pair in details.get("aramkit",{}).get("augment_pairs",[]):
            duo = {aug_key(s) for s in pair.get("names",[])}
            if len(duo)==2 and len(duo & selected)==1 and (pair.get("n") or 0)>=1000:
                linked[next(iter(duo-selected))] = pair
    choices = list(dict.fromkeys(aug_key(s) for s in state.get("choices", []) if aug_key(s)))
    # 高胜率标记独立于三选一评分。小样本只标注并保留原有的评分保护。
    featured = {aug_key(a["name"]):a for a in details.get("aramkit",{}).get("augments",[])
                if a.get("name") and high_win(a)} if choices else {}
    result = []
    owned = [item_names.get(i, "") for i in state.get("items", [])]
    # 特殊暴击换算英雄不推算出装缺口，但仍要尊重面板已满的事实。
    measured = panel_crit(state)
    crit = measured if measured is not None and measured >= 100 else state.get("crit_current")
    for key in choices or list(by_name):
        if key in selected and not choices:
            continue
        rec = by_name.get(key, catalog.get(key))
        if not rec and key in featured:
            rec = {"name":featured[key]["name"]}
        if not rec:
            continue
        text = rec["name"] + " " + rec.get("description", "")
        tags = [tag for tag, pattern in counters if re.search(pattern, text)]
        if any(n and n in text.split("奖励")[0] for n in owned):
            tags.insert(0, "已有装备")
        roles = hero.get("roles", [])
        for role, pattern, why in (
            ("法师", "法术强度|技能急速|魔法飞弹", "技能输出"),
            ("射手", "暴击|攻击速度|普攻|攻击距离", "普攻收益"),
            ("坦克", "额外生命值|双抗|护盾|护甲和魔|获得\\d+%生命值|承受来自英雄的伤害", "前排承伤"),
            ("辅助", "治疗和护盾|为友军|为队友", "保护队友"),
            ("战士", "全能吸血|持续战斗|坚韧|生命偷取", "持续作战"),
            ("刺客", "穿甲|突进|暴击", "切入爆发")):
            if role in roles and re.search(pattern, text):
                tags.append(why)
        score = weighted_score(rec, hero_baseline(hero, rec.get("source")))
        score = score * state.get("augment_relevance", 1.) + 2*bool(tags)
        change, reason = playstyle.style_effect(state.get("style_key"),state.get("champion"),text,crit)
        score += change
        if reason:
            tags.insert(0,reason)
        if change<0:
            tags = [s for s in tags if s not in ("普攻收益","技能输出")]
        if (key in linked and rec.get("source") == "aramkit" and valid_rate(rec.get("win"))
                and (linked[key].get("win") or 0) > rec["win"] + 3):
            score += 5
            tags.insert(0,"已选联动")
        if "任务" in text and "已有装备" not in tags:
            score -= 1.2
        if "雪球" in text:
            tags.append("雪球联动")
        # 只显示具体协同或效果。来源数量不影响得分。
        effect = next((label for pattern,label in (
            (r"施放.{0,5}终极技能后.{0,32}引爆", "大招引爆"),
            (r"你的攻击.{0,26}(伤害削减|伤害.{0,6}削减)", "普攻减伤"),
            (r"施放.{0,5}终极技能后", "大招触发"),
            (r"造成技能伤害.{0,6}(发射|对)", "技能触发"),
            (r"攻击特效|普攻命中", "攻击特效"),
            (r"暴击几率|暴击伤害", "暴击收益"),
            (r"移动速度", "移速收益"),
            (r"技能急速", "技能急速"),
            (r"真实伤害", "真实伤害"),
            (r"护盾", "护盾"),
        ) if re.search(pattern,text)), "")
        why = tags[0] if tags else effect if change>=0 else ""
        if key in ("罪恶快感","罪恶快感!"):
            why = "驾驶飞弹" if key.endswith("!") else "击杀加速"
        option = dict(rec, score=score, reason=why)
        if "任务" in text:
            condition = task_condition(rec, owned)
            if condition:
                option.update(condition=condition, reason=condition)
        if key in featured:
            option["high_win"] = featured[key]
        result.append(option)
    return sorted(result, key=lambda x: -x["score"])


def prefer_routes(paths, singles):
    """散件与浮窗共用同一个目标，不能拿另一条备选路线的合成树。"""
    return bool(paths) and not (singles and singles[0].get("parts") and
                                not paths[0].get("parts") and not paths[0].get("matched"))


def _crit_followup(budget, build, state, meta, counters, base):
    """单列核心三件后的备选，不把第四件计入三件套胜率或已获属性。"""
    need = budget["remaining"]
    if budget["source"]!="panel" or need<=10 or not build.get("later_items"):
        return
    planned = set(state.get("items", [])).union(build.get("ids", []))
    if sum(bool(meta.get(k,{}).get("isFinal")) for k in planned)>=6:
        return
    options = []
    for record in build["later_items"]:
        if len(record.get("ids",[]))!=1 or (record.get("n") or 0)<1000 or record.get("win") is None:
            continue
        key = record["ids"][0]
        row = meta.get(key, {})
        if (key in planned or not row.get("isFinal") or not row.get("purchasable")
                or row.get("critChance")!=need or row.get("acquisition")!="shop"
                or any(key in g and planned & g for g in UNIQUE_GROUPS)
                or not playstyle.compatible_item("crit",key,meta,state.get("champion"))):
            continue
        name = record["items"][0]
        adjust = 4 if any(re.search(pattern,name) for tag,pattern in counters) else 0
        options.append((weighted_score(record,base)+adjust,name))
    if options:
        budget["followup"] = max(options)[1]


def analyze(state, heroes, details, catalog, items, meta=None):
    if state.get("augments"):
        selected = list(dict.fromkeys(map(canonical, state["augments"])))
        rules = {n:catalog[aug_key(n)]["gear_rule"] for n in selected
                 if "gear_rule" in catalog.get(aug_key(n), {})}
        state = dict(state, augments=selected, gear_rules=rules)
    hero = heroes.get(state.get("champion"), {})
    counters = context(state, heroes, items)
    base = hero_baseline(hero, "aramkit")
    style = playstyle.classify(state, details, meta or {}, item_base, _recipe_progress, base)
    if style:
        state = dict(state, style_key=style["key"])
    paths, singles = routes(details, state, hero, items, counters, meta, style)
    if style:
        builds = style.pop("families")[style["key"]]
        # 强化统计覆盖该英雄的全部流派。已确定小众打法时，降低整体数据对搭配判断的影响。
        share = builds[0].get("archetype_pick") if builds else None
        relevance = 1.
        if style["locked"]:
            relevance = max(.25, share/100) if valid_rate(share) else .25
        state = dict(state,augment_relevance=relevance)
    # 备选流派不进入当前路线的暴击计算。
    primary = [x for x in paths if x.get("archetype")==style.get("key")] if style else paths
    other = [x for x in paths if x.get("archetype")!=style.get("key")] if style else []
    paths, singles, budget = plan_crit(state,items,meta,primary,singles,style.get("key")=="crit")
    if paths and not style.get("locked"):
        paths.extend(other)
    for route in paths + singles:
        if route.get("gear_reason") and not route.get("reason"):
            route["reason"] = route["gear_reason"]
    if budget and (budget["source"] == "panel" or budget["current"] >= 100):
        state = dict(state,crit_current=budget["current"])
    builds = paths if prefer_routes(paths, singles) else singles
    if builds and budget:
        _crit_followup(budget,builds[0],state,meta or {},counters,base)
    full = sum(bool((meta or {}).get(i,{}).get("isFinal")) for i in state.get("items",[]))>=6
    plan = None if full else plan_quest(state,items,meta or {},builds,hero,[c[0] for c in counters])
    primary_buy = plan or (builds[0] if builds else None)
    component = recommend_component(primary_buy, state, items, meta) if primary_buy else None
    if plan:
        # 暂停原路线的后续暴击预测，避免把未购买的装备计入新目标。
        budget = None
    uncertain = state.get("ambiguous_slot")
    variants = None
    if uncertain and uncertain[1]=="罪恶快感" and len(state.get("choices",())) in (2,3):
        candidate = dict(state,choices=["罪恶快感","罪恶快感！"])
        options = augment_options(details,catalog,candidate,hero,counters,items)
        if len(options)==2:
            variants = dict(slot=uncertain[0], rows=sorted(options,key=lambda a:len(a["name"])))
    return dict(hero=hero, counters=[c[0] for c in counters], paths=paths, singles=singles,
                style=style, crit=budget, variants=variants,
                full=full, component=component, quest_plan=plan,
                quest=plan["reason"] if plan else quest_status(state, items) if not full else "",
                skills=skill_options(details, hero, state),
                stat_cards=stat_options(state, hero, [c[0] for c in counters]),
                reroll=estimate_reroll(state, hero, details, catalog, aug_key),
                augments=augment_options(details, catalog, state, hero, counters, items))
