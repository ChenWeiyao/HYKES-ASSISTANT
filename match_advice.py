"""用结算快照做复盘。物品栏没有购买顺序，敌方扁平列表也不能反推每件装备的主人。"""
from __future__ import annotations

import re

from crit_plan import mayhem_conversion
from gear_rules import REWARDS, canonical
from gear_synergy import gear_bonus
from guide import UNIQUE_GROUPS, _recipe_progress, aug_key, compatible, item_base
import playstyle


def _style(state, details, meta):
    # classify 在局内可给初始推荐。复盘必须另有背包证据，不能把热门流派当成玩家选择。
    route = playstyle.classify(state, details, meta, item_base, _recipe_progress)
    owned = {item_base(k, meta) for k in state.get("items", ())}
    if route and route["locked"]:
        for row in route["families"][route["key"]]:
            if len(owned.intersection(item_base(i, meta) for i in row["ids"])) >= 2:
                return route["key"]
    stats = [meta.get(k, {}).get("stats") or {} for k in owned if meta.get(k, {}).get("isFinal")]
    if sum(bool(r.get("护甲") or r.get("魔法抗性")) for r in stats) >= 2 and sum(
            bool(r.get("生命值")) for r in stats) >= 3:
        return "tank"
    for attr, style in (("治疗与护盾强度", "utility"), ("暴击几率", "crit"),
                        ("法术强度", "ap"), ("攻击力", "ad")):
        if sum(bool(r.get(attr)) for r in stats) >= 2:
            return style
    return ""


def _formation(state, heroes, style):
    def names(side, role=None, primary=False):
        result = []
        for cid in state.get(side, ()):
            hero = heroes.get(cid, {})
            roles = hero.get("roles") or []
            if hero.get("name") and (not role or role in (roles[:1] if primary else roles)):
                result.append(hero["name"])
        return result

    me = heroes.get(state.get("champion"), {})
    allies, enemies = names("allies"), names("enemies")
    if not allies or not enemies or not me.get("name"):
        return
    shooters = names("allies", "射手", True)
    divers = names("enemies", "刺客", True) or names("enemies", "刺客")
    threats = "、".join(divers[:2])
    tanks = names("allies", "坦克")
    back = "、".join((shooters or names("allies", "法师") or allies)[:2])
    if style == "tank" or (not style and "坦克" in (me.get("roles") or [])[:1]):
        if divers:
            return ("开团时给后排留一手保护",
                    f"对方有{threats}。用{me['name']}开团前先看{back}能否跟上，等对手切入时回身拦截，别追进对方后排。")
        return ("让后排跟上再开团",
                f"用{me['name']}上前时先看{back}的位置。若他们还够不到对面，就在兵线附近等一轮，别独自追进塔下。")
    if style == "utility":
        return ("给队友留好保护技能",
                f"让{back}保持在技能范围内，等{threats or enemies[0]}靠近再交保护，避免消耗阶段就把技能用完。")
    if divers:
        return ("等切入英雄露头再前压",
                f"对方有{threats}。用{me['name']}时先靠近{(tanks or allies)[0]}，等对方交掉突进，再向前补伤害。")
    if tanks:
        return ("跟住前排的进场节奏",
                f"先让{tanks[0]}争取空间，再用{me['name']}跟进。对面{enemies[0]}还在队友射程外时，优先打能安全碰到的目标。")
    return ("和队友集中火力",
            f"用{me['name']}和{back}站在能互相支援的距离。先一起处理走近的敌人，再向对方后排推进。")


def _equipment(state, heroes, style, items, meta, selected):
    bag = state.get("items", ())
    if not bag or not all(items.get(k) for k in bag):
        return
    own = {items[k] for k in bag}
    bases = {item_base(k, meta) for k in bag}
    shop = {name for k, name in items.items() if (r := meta.get(k)) and r.get("isFinal")
            and r.get("purchasable") and r.get("acquisition") == "shop" and k not in bases
            and not any(k in group and group & bases for group in UNIQUE_GROUPS)}
    builds = state.get("enemy_builds") or []
    enemy = state.get("enemy_items") or [k for b in builds for k in b["items"]]
    total = state.get("totalDamageTaken") or 0

    def pressure(key, label):
        value = state.get(key) or 0
        return f"你承受的伤害中有 {value / total:.0%} 是{label}伤害。" if 0 < value <= total else ""

    def stat(k, attr):
        return (meta.get(k, {}).get("stats") or {}).get(attr, 0)

    def pair(keys):
        return "、".join(dict.fromkeys(items[k] for k in keys if items.get(k)))

    if style == "tank":
        # 按人核对，避免把混合出装的单件暴击装当成暴击流，或把同一人的装备算给多人。
        crit = [h["name"] for b in builds if (h := heroes.get(b["champion"])) and h.get("name")
                and sum(bool(meta.get(i, {}).get("isFinal") and stat(i,"暴击几率")) for i in b["items"]) >= 2]
        if len(crit) >= 2 and "兰顿之兆" in shop:
            prefix = pressure("physicalDamageTaken", "物理")
            # 只有输出装仅占一格、无绑定和任务时，才点名下次可以调整的装备。
            offense = [k for k in bag if (stat(k, "法术强度") or stat(k, "攻击力"))
                       and not stat(k, "护甲") and not stat(k, "魔法抗性")
                       and meta[k].get("acquisition") == "shop" and meta[k].get("isFinal")]
            slot = "为兰顿之兆留一个位置"
            if len(offense) == 1 and "命运之武器" not in selected and not any(
                    r.get("gear_rule") for n, r in selected.items() if n != "钢化你心"):
                slot = f"把{items[offense[0]]}换成兰顿之兆，牺牲部分输出换减伤"
            return ("暴击压力大时考虑兰顿之兆",
                    f"{prefix}{'、'.join(crit[:2])}各有至少两件暴击装。若团战常被暴击压低血线，下次可{slot}。")
        for key, kind, stat_name, target in (
                ("magicalDamageTaken", "魔法", "魔法抗性", "自然之力"),
                ("physicalDamageTaken", "物理", "护甲", "兰顿之兆")):
            if total and total * .55 <= (state.get(key) or 0) <= total and target in shop:
                covered = [k for k in bag if stat(k, stat_name)]
                if len(covered) <= 1:
                    status = f"装备中只有{items[covered[0]]}提供" if covered else "装备面板上未见"
                    return (f"针对{kind}伤害补{stat_name}",
                            f"{pressure(key, kind)}{status}{stat_name}。下次遇到类似压力，可优先考虑{target}。")
    if "穿针引线" in selected and "护甲穿透" in (selected["穿针引线"].get("description") or ""):
        for key in bag:
            if key in {3033,3036,6694} and style in {"ad","crit","lethality","bruiser","ad_hit"}:
                return ("看对手护甲决定穿甲装的优先级",
                        f"「穿针引线」已经提供护甲穿透，这局又出了{items[key]}。若优先打的目标还没堆护甲，可先补保命装。若必须先打重装前排，再优先合成穿甲装。")
    for styles, attr, label, target in (
            ({"ap"}, "魔法抗性", "法穿", "虚空之杖"),
            ({"crit", "ad", "lethality", "ad_hit"}, "护甲", "穿甲", "多米尼克领主的致意")):
        armor = [k for k in enemy if stat(k, attr) >= 30 and items.get(k)]
        if style in styles and len(armor) >= 2 and target in shop and "穿针引线" not in selected:
            return (f"对手堆{attr}时补{label}",
                    f"对方有{pair(armor[:2])}等 {len(armor)} 件{attr}装。若团战先打前排，可在核心装后优先考虑{target}。")
    role = playstyle.label(state.get("champion"), style) if style else ""
    if role:
        focus = {"tank": "先看哪种伤害占比高，再决定下一件补护甲还是魔抗",
                 "utility": "下一件优先看能否让队友扛过第一轮爆发",
                 "ap": "对方开始补魔抗时，先比较法穿收益再继续堆法强",
                 "crit": "每次合成前先看面板暴击率，把强化和锻体给的暴击也算进去"}
        gear = [k for k in bag if meta.get(k, {}).get("isFinal") and "Boots" not in meta[k].get("categories", ())]
        if len(gear) >= 2:
            tip = focus.get(style, "被突进逼得无法持续输出时，给保命装留一格")
            return (f"出装偏向 {role}", f"这套装备里有{pair(gear[:2])}。下次走同一路线，{tip}。")


# 只匹配本版的触发条件。每项包含玩家能重复验证的动作，避免直接照抄词条说明。
_TRIGGERS = (
    (r"重生时.{0,15}变大.{0,30}变小.{0,20}移动速度", "每次重生后重新判断打法",
     "每次重生的效果可能不同。变大时利用额外生命和适应之力换血，变小时用移速拉开距离，多打一轮技能。"),
    (r"由你.{0,12}生成的地形会每秒", "把地形放在对方必经的位置",
     "能让技能生成的地形持续造成伤害。把它放在狭窄路口或对方撤退路线上，压缩走位空间。"),
    (r"施放你的终极技能时.{0,25}护盾", "把开大的护盾用在交火时",
     "在开大时提供护盾。等对手准备交伤害再开大，避免只为消耗就提前用掉这次保护。"),
    (r"命中时.{0,22}施加层数.{0,22}满层", "盯住同一目标打满层数",
     "命中后叠层。选一个队友也能跟上的目标，尽量在换目标前先打出一次满层效果。"),
    (r"冲刺、闪烁或传送.{0,24}移动速度", "留好进场后的退路",
     "能在位移后短暂提速。进场前选好退回队伍的方向，用加速躲开反手控制。"),
    (r"施放技能后.{0,14}下一次(?:普攻|普通攻击)", "技能之间穿插普攻",
     "可以强化施法后的普攻。对手在攻击范围内时，先接一次普攻，再交下一个技能。"),
    (r"施加.{0,10}攻击特效|小蜜蜂附带.{0,6}攻击特效", "把攻击特效算进出装",
     "能额外触发攻击特效。下次在两件装备之间犹豫时，优先比较能反复触发的特效，再看面板伤害。"),
    (r"技能.{0,6}可产生暴击", "先确认技能能否暴击",
     "能让对应技能暴击。先看面板暴击率，稳定触发后再考虑提高暴击伤害。"),
    (r"技能.{0,12}叠加的灼烧", "持续命中同一目标",
     "靠技能叠加灼烧。对面前排挡路时，连续命中同一目标比频繁切换目标更容易叠高灼烧。"),
    (r"狙击.{0,30}返还", "从远处先打一轮",
     "在远距离命中时返还冷却。先在远处消耗，确认技能转好再往前跟。"),
    (r"你的终极技能已被封印", "围绕基础技能打第二轮",
     "封印了大招。下次选择前想一下，单靠基础技能能否完成这局需要的开团或收割。"),
    (r"终极技能急速|返还你终极技能", "围绕大招安排下一波",
     "能缩短大招冷却。大招提前转好时先示意队友，等人齐再交第一手技能。"),
    (r"不再受益于技能急速", "把伤害和技能冷却分开算",
     "让所选技能改为从急速获得伤害。购买急速装备前，先确认其他技能是否也需要缩短冷却。"),
    (r"^获得.{0,10}技能急速[。.]$", "给第二轮技能留出空间",
     "已经提供技能急速。若团战总在技能再次转好前结束，下一格装备优先看能否保命。"),
    (r"^获得.{0,18}全能吸血", "用持续输出换回复",
     "需要打出伤害才能回血。被集中攻击时先拉开距离，再从最近的安全目标身上回复。"),
    (r"治疗和护盾强度|提供治疗和护盾|为友方英雄提供治疗或护盾", "把保护留给承伤的队友",
     "依赖治疗或护盾。进场前跟上准备接战的队友，在对手集中火力时给出保护。"),
    (r"每.{0,2}次攻击|获得\d+%攻击速度", "留出持续普攻的时间",
     "适合连续普攻。先攻击能安全碰到的敌人，等对手交掉威胁技能再前压。"),
    (r"你现在是近战状态", "改为近战前先看进场条件",
     "会牺牲射程。若队里缺人帮你进场，优先考虑保留远程输出空间。"),
    (r"获得[\d /]+(?:额外)?攻击距离", "用射程优势换安全距离",
     "提供额外攻击距离。生效时尽量从攻击范围边缘开火，避免主动走进对方控制范围。"),
    (r"雪球获得", "把雪球命中和进场分开判断",
     "会强化雪球。命中后先看队友能否跟上，再决定是否飞过去。"),
    (r"每当你定身|定身或缚地|在你定身", "留一个稳定的控制技能",
     "依赖定身。让对手先交位移，再用最稳的控制触发强化。"),
    (r"施放.{0,6}终极技能后|使用.{0,6}终极技能后", "把开大时机和队友对齐",
     "在开大后生效。先确认队友能接上伤害，再用大招启动这轮强化。"),
    (r"用【所选技能】技能命中敌方英雄", "在消耗阶段推进任务",
     "按强化技能命中敌方英雄的次数推进任务。对线期选容易命中的英雄积累进度，避免只打小兵。"),
    (r"【所选技能】技能获得.{0,4}技能急速", "给强化技能留第二次出手机会",
     "缩短了指定技能的冷却。第一轮命中后先拉开距离，等它再次转好再上前。"),
    (r"攻击造成额外.{0,8}最大生命值", "让生命装也参与输出",
     "让攻击从最大生命值获益。走前排路线时，近身后记得穿插普攻，别只交技能。"),
    (r"^获得\d+个随机.{0,6}强化符文|将你的所有强化符文变为随机", "转随机强化前先核对依赖",
     "的结果有随机性。下次若出装依赖某一件指定装备，优先保留能稳定配合它的强化。"),
)


def _fallback(selected, style, cid):
    """小众强化只有在词条说明和这局出装都可核实时，才比较适配性。"""
    if not style:
        return
    label = playstyle.label(cid, style)
    for name, row in selected.items():
        text = row.get("description", "")
        if not text:
            continue
        score, reason = playstyle.style_effect(style, cid, name + " " + text, None)
        if score > 0 and reason:
            yield name, (f"「{name}」与{label}有配合",
                         f"这项强化能提供{reason}。下次遇到相似选择时，先确定还走{label}，再把这项收益算进去。")
        elif score < 0 and style == "ap" and re.search("攻击特效|攻击速度", text):
            yield name, ("先看普攻能否跟上技能",
                         f"这套装备偏{label}，「{name}」有普攻收益。若大多数时间都在远处放技能，下一局可优先找技能命中就能生效的强化。")
        elif score < 0 and "法术强度" in text and "魔法转物理" not in selected:
            yield name, ("核对强化提供的法强收益",
                         f"这套装备偏{label}，「{name}」提供法强相关收益。下次先看主力伤害技能的法强加成，再决定是否值得拿。")


def _prompt(selected, style, cid):
    """没有可判定的联动时只列出核对点，不对选择下结论。"""
    for name, row in selected.items():
        first = (row.get("description") or "").partition("。")[0].strip()
        if not 6 <= len(first) <= 42 or re.search(r"[+（(：:；;]|所选技能|^-", first):
            continue
        check = {"tank": "能否多扛一轮伤害，给后排留出输出时间",
                 "utility": "能否让正在被集火的队友撑过第一轮爆发",
                 "ap": "能否在主力技能命中时生效，或让你安全地打出第二轮技能",
                 "crit": "能否延长安全普攻的时间，或提高每次暴击的收益",
                 "on_hit": "能否让你在安全距离内多打出几次攻击特效"}
        tip = check.get(style, "能否在对方第一轮爆发前生效，还是必须等到收割阶段")
        return (f"回看「{name}」的作用", f"{first}。下次选择前先看它{tip}。")


def _links(selected, state, items, meta):
    """目标均取自当前模式的已验证词条，缺失目标只说明结算时的状态。"""
    bag = state.get("items", ())
    own = {items.get(k) for k in bag}
    for name, row in selected.items():
        rule = row.get("gear_rule") or {}
        reward = REWARDS[name][0] if name in REWARDS else ""
        if reward and rule.get("parts") and reward in own:
            parts = "、".join(rule["parts"])
            yield name, (f"围绕{reward}安排后续出装",
                         f"「{name}」配套的{reward}已在结算栏。下次再拿到时，先检查散件能否合入{parts}，完成任务后再按对手的伤害类型补装。")
        if reward and rule.get("parts") and bag and all(own) and reward not in own:
            missing = [n for n in rule["parts"] if n not in own]
            if missing:
                yield name, (f"给「{name}」留出合成位置",
                             f"结算时没看到{reward}，任务材料里还缺{'、'.join(missing)}。下次选择前先看已有散件能否合入任务装，再决定是否转线。")
        targets = rule.get("targets") or []
        if targets and bag and all(own) and not own.intersection(targets):
            if any(r in own and set(parts).intersection(targets) for r, parts in REWARDS.values()):
                continue
            yield name, (f"核对「{name}」的装备条件",
                         f"结算栏未见配套装备。下次准备做{'或'.join(targets[:2])}时再优先考虑这个强化，避免占用一个难触发的选择。")
        elif name == "钢化你心" and "心之钢" in own and rule.get("progress"):
            yield name, ("钢化你心和心之钢可以配合",
                         f"{rule['progress']}。优先在靠近你的敌人身上叠层，别为一次普攻追进后排。结算无法确认实际层数。")
        elif targets and name.startswith("升级：") and own.intersection(targets):
            target = next(n for n in targets if n in own)
            yield name, (f"保留{target}的强化收益",
                         f"结算时有{target}，与「{name}」配套。下次要换这件装备，先比较新装备的收益能否抵消失去的升级效果。")
        if name == "命运之武器" and rule.get("first"):
            yield name, ("先想好要留到终局的装备",
                         "「命运之武器」会锁住首件传说装。下次先做整套打法都要用的核心装，针对单个对手的过渡装留到后面。")

    for name, row in selected.items():
        text = row.get("description") or ""
        if name=="灵魂虹吸" and "作用于暴击" in text and (gain := re.search(r"获得(\d{1,3})%暴击几率",text)):
            fixed = [k for k in bag if k not in (3032,3039,123430) and meta.get(k,{}).get("critChance")]
            points = sum(meta[k]["critChance"] for k in fixed)
            if points and points+int(gain[1])>=100:
                yield name, ("把暴击和续航一起算",
                             f"装备提供 {points:g}% 固定暴击，「灵魂虹吸」另给 {gain[1]}%，暴击还能回血。若面板已满暴，下一件先看能否扛过突进，再考虑继续堆暴击。")
        if mayhem_conversion(state) and (gain := re.search(r"获得(\d{1,3})%暴击几率", text)):
            # 只加本条明确的固定值。排除成长暴击，不推测面板、锻体或其他来源。
            points = sum(meta.get(k, {}).get("critChance") or 0 for k in bag if k not in {3032, 3039})
            if points and points + int(gain[1]) >= 100:
                yield name, ("把强化提供的暴击算进去",
                             f"固定装备暴击合计 {points:g}%，「{name}」另给 {gain[1]}%。下次面板满暴后，优先比较穿透和保命收益。")
        if name == "深红钴蓝闪光" and "标记" in text and "冷却" in text:
            yield name, ("命中标记后接一次普攻",
                         "「深红钴蓝闪光」需要攻击被标记的目标。强化技能命中后，在安全距离内补一次普攻，既补伤害也能缩短技能冷却。")
        if name == "逃跑计划" and "最大生命值" in text and "护盾" in text:
            hp = [items[k] for k in bag if items.get(k) and (meta.get(k, {}).get("stats") or {}).get("生命值")]
            if hp:
                yield name, ("把逃跑计划留作撤退保障",
                             f"{'、'.join(hp[:2])}提供的生命值会放大「逃跑计划」的护盾。低血量触发后趁护盾还在撤回队友身边，等下一轮技能。")
        if name == "超负荷" and "重置" in text:
            yield name, ("把重置穿插在连招里",
                         "「超负荷」靠其他技能重置强化技能。先用强化技能，再穿插一个不同技能，接着再用强化技能，避免浪费重置。")
        if name == "秘术冲拳" and "攻击特效" in text:
            yield name, ("在技能之间穿插普攻",
                         "「秘术冲拳」靠攻击特效缩短技能冷却。下次先交能命中的技能，再持续攻击安全范围内的目标，让下一轮技能更早转好。")
        if name == "俯冲轰炸" and "阵亡" in text:
            yield name, ("只在无法撤退时利用爆炸",
                         "「俯冲轰炸」在阵亡时影响附近敌人。还能撤走时优先保命，确定走不掉再贴近聚集的对手。")
        if loss := re.search(r"阵亡时损失(\d+%)层数", text):
            deaths = state.get("deaths")
            prefix = f"本局阵亡 {deaths} 次。" if deaths else ""
            yield name, ("叠层后减少一换一",
                         f"{prefix}「{name}」阵亡会损失 {loss[1]} 层数。下次已叠起层数时，优先安全参与击杀，别追残血换人头。")

    for name in selected:
        for key in bag:
            base = item_base(key, meta)
            _, reason = gear_bonus({"augments": [name]}, base, meta)
            if reason and reason != gear_bonus({"augments": list(selected)}, base, meta)[1]:
                continue  # 不拆开解释互相冲突的转换效果。
            if reason and items.get(key):
                tip = {"装备急速": "下一波团战前先确认装备效果是否已经转好",
                       "攻击特效": "用能触发特效的攻击或技能反复命中安全范围内的目标",
                       "追加特效": "保持普攻节奏，别急着换到够不到的目标",
                       "装备增伤": "留意装备伤害的触发条件，尽量在集火时打出来"}
                yield name, (f"「{name}」和{items[key]}有联动",
                             f"这组搭配能获得{reason}收益。{tip.get(reason, '下次换装前，别只比较新装备的面板属性，也要算上会失去的强化收益')}。")
                break

    for name, row in selected.items():
        text = row.get("description") or ""
        for condition, title, tip in _TRIGGERS:
            if re.search(condition, text):
                yield name, (title, f"「{name}」{tip}")
                break


def advice(state, heroes, details, catalog, items, meta) -> list[tuple[str, str]]:
    """最多四条独立建议。没有同版数据时保留有阵容依据的建议。"""
    if not state.get("champion") or state.get("phase") not in (None, "EndOfGame"):
        return []
    rows = compatible(details, state.get("patch"))
    if state.get("variant", state.get("mayhem_variant")) == "classic" or (details and not rows):
        rows, catalog, meta = {}, {}, {}
    selected = {row.get("name") or name: row for n in state.get("augments", ()) if (name := canonical(n))
                and (row := catalog.get(aug_key(name)))}
    style = _style(state, rows, meta)
    result = [r for r in (_formation(state, heroes, style),
                          _equipment(state, heroes, style, items, meta, selected)) if r]
    seen = set()
    for name, entry in _links(selected, state, items, meta):
        if name not in seen and not any(title == entry[0] for title, _ in result):
            seen.add(name)
            result.append(entry)
        if len(result) >= 4:
            return result
    if not seen:
        fallback = next(_fallback(selected,style,state["champion"]),None)
        if fallback:
            result.append(fallback[1])
        elif prompt := _prompt(selected,style,state["champion"]):
            result.append(prompt)
    return result
