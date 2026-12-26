"""ARAMKit 的公开版本数据与 OP.GG 海克斯大乱斗中文页。"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from functools import lru_cache

import requests

from sources_cn import get_page

ARAM = "https://aramkit.cn/zh-CN"
DATA = "https://data.aramkit.cn"
OPGG = "https://op.gg/zh-cn/lol/modes/aram-mayhem"
_RARITY = {"silver": "白银", "gold": "黄金", "prismatic": "棱彩"}
# Data Dragon 16.24.1 zh_CN/summoner.json 的 KIWI、KIWI_JADE 与同版 ARAMKit 一致。
SUMMONER_NAMES = {1: "净化", 4: "闪现", 6: "幽灵疾步", 7: "治疗术", 13: "清晰术",
                  14: "引燃", 21: "屏障", 32: "标记"}


def _read(url: str) -> str:
    response = requests.get(url, timeout=(3, 7), allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200 or len(response.content) > 4_000_000:
        raise ValueError("ARAMKit 数据响应异常")
    return response.content.decode("utf-8")


@dataclass(frozen=True)
class _Patch:
    version: str
    data: str
    resources: str
    date: str

    def metadata(self, url: str) -> dict:
        return dict(version=self.version, date=self.date, url=url, note=f"ARAMKit 全分段 · {self.date}")

    def stats(self, path: str) -> dict:
        return json.loads(_read(f"{DATA}/{self.data}/stats/all/{path}.json"))


def _parse_patch(html: str) -> _Patch:
    # 只从页面公开的 Nuxt 配置中取最新版本的路径，不执行脚本，也不从远端选择主机。
    latest = re.search(r'aramKitDataVersions:\{latest:"(\d+\.\d+)"', html)
    if latest:
        version = latest[1]
        record = re.search(r'\{version:"' + re.escape(version) + r'",([^{}]*)\}', html)
        if record:
            data = re.search(r'dataPath:"(data/[0-9a-z.-]+)"', record[1])
            resources = re.search(r'resourcePath:"(resources/[0-9a-z.-]+)"', record[1])
            date = re.search(r'dataDate:"(\d{4}-\d{2}-\d{2})"', record[1])
            if data and resources and date:
                return _Patch(version, data[1], resources[1], date[1])
    raise ValueError("未找到 ARAMKit 当前版本")


_patch_lock = threading.Lock()
_current: _Patch | None = None
_expires = 0.0


def _patch() -> _Patch:
    global _current, _expires
    with _patch_lock:
        if _current is None or time.monotonic() >= _expires:
            _current = _parse_patch(_read(ARAM))
            _expires = time.monotonic() + 600
        return _current


def invalidate_patch() -> None:
    """下次取数时重新读取版本清单，按内容哈希缓存的资源可以继续复用。"""
    global _current, _expires
    with _patch_lock:
        _current = None
        _expires = 0.0


@lru_cache(maxsize=6)
def _resource(path: str, name: str) -> dict[int, dict]:
    # 文件名包含版本和内容哈希。缓存只保留最近两个版本的三个字典。
    raw = json.loads(_read(f"{DATA}/{path}/zh-CN/resources/{name}.json"))
    return {int(k): v for k, v in raw.items()}


def _description(augment: dict) -> str:
    lines = []
    for block in augment.get("tooltip", {}).get("blocks", []):
        line = "".join(span.get("text", "") for span in block.get("spans", [])).strip()
        if line and "当前对局数值" not in line and "当前任务进度" not in line:
            lines.append(line)
        if len(lines) == 3:
            break
    return " ".join(lines)


def _catalog(path: str) -> dict[int, dict]:
    return {
        key: dict(id=key, name=aug["name"], description=_description(aug),
                  icon=(DATA + "/" + aug["icon"] if re.fullmatch(
                      r"assets/augment/[a-z0-9-]+\.webp", aug.get("icon") or "") else ""),
                  rarity=aug.get("rarity", ""), tier=_RARITY.get(aug.get("rarity"), ""))
        for key, aug in _resource(path, "augments").items()
    }


def get_augments() -> list[dict]:
    """用于本地识别的海克斯中文词典。"""
    return list(_catalog(_patch().resources).values())


def _item_names(entries: dict[int, dict]) -> dict[int, str]:
    return {k: entry["name"] for k, entry in entries.items() if k > 0}


def get_items() -> dict[int, str]:
    return _item_names(_resource(_patch().resources, "items"))


def get_item_icons() -> dict[str, str]:
    return _item_icons(_resource(_patch().resources, "items"))


def _item_icons(entries: dict[int, dict]) -> dict[str, str]:
    return {v["name"]: DATA + "/" + v["icon"]
            for v in entries.values()
            if v.get("name") and re.fullmatch(r"assets/item/[a-z0-9-]+\.webp", v.get("icon") or "")}


def _item_stats(entry):
    """仅取商城固定面板。被动、成长和强化效果由本局实际属性反映。"""
    blocks = (entry.get("tooltip") or {}).get("blocks") or []
    result = {}
    for block in blocks:
        spans = block.get("spans") or []
        if len(spans) < 2 or spans[0].get("type") != "icon" or spans[1].get("semantic") != "stat":
            continue
        label = spans[0].get("label")
        amount = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)%?", str(spans[1].get("text", "")).strip())
        if label and amount and label not in result:
            result[label] = float(amount[1])
    return result


def get_item_meta() -> dict[int, dict]:
    """同版本的物品获取方式和合成关系。原料 ID 有顺序且可以重复。"""
    return _item_meta(_resource(_patch().resources, "items"))


def _item_meta(entries: dict[int, dict]) -> dict[int, dict]:
    result = {}
    for iid, entry in entries.items():
        if iid <= 0:
            continue
        previous = str(entry.get("transformFrom") or "")
        stats = _item_stats(entry)
        categories = list(entry.get("categories") or [])
        crit = stats.get("暴击几率")
        if crit is None and stats and "CriticalStrike" not in categories:
            crit = 0
        result[iid] = {
            "name": entry["name"],
            "acquisition": entry.get("acquisition", ""),
            "isFinal": entry.get("isFinal") is True,
            "transformFrom": int(previous) if previous.isdecimal() and int(previous) > 0 else None,
            "from": [int(i) for i in entry.get("from") or [] if str(i).isdecimal() and int(i) > 0],
            "purchasable": entry.get("purchasable") is True,
            "priceTotal": entry.get("priceTotal"),
            "stats": stats, "critChance": crit, "categories": categories,
        }
    return result


def _active_ids(patch: _Patch, catalog: dict[int, dict]) -> list[int]:
    # 全阶段总表的场次是当前数据快照的实证。缺榜不能推断该强化已从游戏删除。
    try:
        raw = patch.stats("augment-rankings")
    except (requests.RequestException, ValueError):
        return []
    rows = raw.get("all") if isinstance(raw, dict) else None
    if not isinstance(rows, list):
        return []
    return sorted({r["id"] for r in rows if isinstance(r, dict)
                   and type(r.get("id")) is int and r["id"] > 0 and r["id"] in catalog
                   and type(r.get("sampleCount")) is int and r["sampleCount"] > 0})


def get_dictionary() -> dict:
    """在一次版本快照中取齐本地中文识别、合成配方和当前模式的统计名单。"""
    patch = _patch()
    catalog = _catalog(patch.resources)
    entries = _resource(patch.resources, "items")
    result = dict(version=patch.version, date=patch.date, resources=patch.resources,
                  mode="aram-mayhem", catalog=list(catalog.values()), meta=_item_meta(entries),
                  items=_item_names(entries), item_icons=_item_icons(entries))
    active = _active_ids(patch, catalog)
    if active:
        result["active_ids"] = active
    return result


def _percent(rate) -> float | None:
    return round(rate * 100, 4) if isinstance(rate, (int, float)) and 0 <= rate <= 1 else None


def _stats(entry: dict) -> dict:
    # 英雄详情的 winRate 对应该英雄与强化的组合，augmentWinRate 则跨所有英雄。
    return {"n": entry.get("sampleCount"), "pick": _percent(entry.get("pickRate")),
            "win": _percent(entry.get("winRate"))}


def _augment_rows(raw: dict, catalog: dict[int, dict]) -> list[dict]:
    stages = {
        key: {entry["id"]: _stats(entry) for entry in entries}
        for key, entries in raw.get("stages", {}).items()
    }
    rows = []
    for entry in raw.get("all", []):
        aid = entry["id"]
        if aid in catalog:
            by_stage = {key: values[aid] for key, values in stages.items() if aid in values}
            row = {**catalog[aid], **_stats(entry), "stages": by_stage}
            if isinstance(entry.get("availableStages"), list):
                row["available_stages"] = [n for n in entry["availableStages"] if type(n) is int and n > 0]
            rows.append(row)
    return sorted(rows, key=lambda row: row["n"] or 0, reverse=True)


def _equipment(parts: list, items: dict[int, dict]) -> dict | None:
    # 0 是「无鞋子」的统计占位。套装如有未知物品，不能将整套胜率归给其余部分。
    if not isinstance(parts, list) or not parts:
        return None
    ids = [part.get("id") if isinstance(part, dict) else None for part in parts]
    if not all(type(key) is int and key > 0 and items.get(key, {}).get("name") for key in ids):
        return None
    return dict(items=[items[key]["name"] for key in ids], ids=ids, item_ids=ids)


def _item_options(entries: list | None, items: dict[int, dict]) -> list[dict]:
    """出门装为整组，鞋子和后续成装为单件，英雄各位置统计直接提供 id。"""
    rows = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        parts = entry.get("items", [entry.get("item", entry)])
        equipment = _equipment(parts, items)
        if equipment:
            rows.append({**equipment, **_stats(entry)})
    return rows


def _augment_pairs(entries: list | None, catalog: dict[int, dict]) -> list[dict]:
    # 英雄整体的双强化组合，数据源没有再按出装流派细分。
    pairs = []
    for entry in entries or []:
        ids = entry.get("augmentIds") if isinstance(entry, dict) else None
        if (isinstance(ids, list) and len(ids) == 2 and ids[0] != ids[1]
                and all(type(key) is int and key in catalog for key in ids)):
            pairs.append(dict(ids=ids, names=[catalog[key]["name"] for key in ids], **_stats(entry)))
    return pairs


def _summoner_rows(entries: list | None) -> list[dict]:
    """保留该英雄的技能组合及原站排行。组合内排列不指定 D/F 键。"""
    rows = []
    for entry in entries or []:
        spells = entry.get("spells") if isinstance(entry, dict) else None
        if not isinstance(spells, list) or len(spells) != 2:
            continue
        ids = [spell.get("id") if isinstance(spell, dict) else None for spell in spells]
        if ids[0] != ids[1] and all(type(key) is int and key in SUMMONER_NAMES for key in ids):
            rows.append(dict(ids=ids, names=[SUMMONER_NAMES[key] for key in ids],
                             rank=entry.get("rank"), **_stats(entry)))
    return rows


def _build_rows(raw: dict, items: dict[int, dict]) -> list[dict]:
    rows = []
    for archetype in raw.get("archetypes", []):
        style = _stats(archetype)
        for profile in archetype.get("profiles", []):
            group = _stats(profile)
            for route in profile.get("routes", []):
                equipment = _equipment(route.get("purchaseOrder", []), items)
                if not equipment:
                    continue
                stats = _stats(route)
                # 分母依次为英雄全部出装、该流派、同一无序套装。保留旧 pick 的全局口径。
                total = raw.get("sampleCount")
                route_pick = stats["pick"]
                stats["pick"] = _percent(stats["n"] / total) if total and stats["n"] is not None else None
                rows.append({
                    **equipment, **stats, "archetype": archetype.get("key", ""),
                    "archetype_n": style["n"], "archetype_win": style["win"], "archetype_pick": style["pick"],
                    "profile_n": group["n"], "profile_win": group["win"], "profile_pick": group["pick"],
                    "route_pick": route_pick,
                    "starters": _item_options(route.get("starters"), items),
                    "boots": _item_options(route.get("boots"), items),
                    # 完成该顺序的三件套后出现过的单件，没有第四至六件的先后关系。
                    "later_items": _item_options(route.get("laterItems"), items),
                })
    return sorted(rows, key=lambda row: row["n"] or 0, reverse=True)


class AramKit:
    def ranking(self) -> dict:
        patch = _patch()
        heroes = _resource(patch.resources, "champions")
        rows = []
        for entry in patch.stats("champion-rankings")["rows"]:
            cid = entry["id"]
            if cid not in heroes:
                continue
            hero = heroes[cid]
            rows.append(dict(id=cid, name=hero["title"], title=hero["name"], slug=hero["riotId"],
                             roles=hero.get("roles", []), icon=DATA + "/" + hero["icon"],
                             tier=entry.get("tier", ""), rank=entry.get("rank"), **_stats(entry)))
        if len({row["id"] for row in rows if row["win"] is not None}) < 100:
            raise ValueError("ARAMKit 英雄榜不完整")
        return {**patch.metadata(ARAM + "/champions"), "rows": rows}

    def detail(self, cid: int, slug: str) -> dict:
        cid = int(cid)
        patch = _patch()
        hero = _resource(patch.resources, "champions")[cid]
        raw = patch.stats(f"champion-details/{cid}")
        if raw["champion"]["id"] != cid:
            raise ValueError("ARAMKit 英雄 ID 不一致")
        skills = []
        for entry in raw.get("skills", []):
            order = [key.strip() for key in entry["order"].split(">")]
            if order and all(key in {"Q", "W", "E", "R"} for key in order):
                skills.append({"order": order, **_stats(entry)})
        catalog = _catalog(patch.resources)
        items = _resource(patch.resources, "items")
        augments = _augment_rows(raw.get("augments", {}), catalog)
        pairs = _augment_pairs(raw.get("augmentCombinations"), catalog)
        summoners = _summoner_rows(raw.get("summoners"))
        builds = _build_rows(raw.get("builds", {}).get("unfiltered", {}), items)
        # 单件分位置表只按英雄统计，不能当成某一三件套的后续分支。
        slots = ((raw.get("items") or {}).get("unfiltered") or {}).get("slots") or {}
        slot_items = {str(i): _item_options(slots.get(str(i)), items) for i in range(1, 7)}
        if not (augments or builds or skills or summoners or any(slot_items.values())):
            raise ValueError("ARAMKit 缺少英雄数据")
        return {**patch.metadata(f"{ARAM}/champions/{hero['slug']}"),
                "augments": augments, "builds": builds, "skills": skills,
                "slot_items": slot_items, "augment_pairs": pairs, "summoners": summoners}


def _op_version(page) -> str:
    title = page.title.get_text() if page.title else ""
    match = re.search(r"(\d+\.\d+)\s*版本", title)
    if not match or "海克斯大乱斗" not in title:
        raise ValueError("OP.GG 未提供海克斯大乱斗版本")
    return match[1]


def _op_heroes(page) -> list[dict]:
    # Next.js 在页面中按块传输展示用 JSON。仅解码文本，不执行网页脚本。
    parts = []
    prefix = "self.__next_f.push("
    for script in page.find_all("script"):
        source = (script.string or "").strip()
        if not source.startswith(prefix + "[1,"):
            continue
        part, _ = json.JSONDecoder().raw_decode(source, len(prefix))
        if len(part) >= 2 and isinstance(part[1], str):
            parts.append(part[1])
    payload = "".join(parts)
    for match in re.finditer(r'"champions"\s*:\s*(?=\[)', payload):
        heroes, _ = json.JSONDecoder().raw_decode(payload, match.end())
        if not heroes or not isinstance(heroes[0], dict) or "champion_id" not in heroes[0]:
            continue
        rows = [dict(id=int(hero["champion_id"]), slug=hero["key"], name=hero["name"],
                     tier=str(hero["tier"]), rank=int(hero["rank"]), win=None, pick=None, n=None)
                for hero in heroes if hero.get("rank") and hero.get("champion_id")]
        if len({row["id"] for row in rows}) >= 100:
            return sorted(rows, key=lambda row: row["rank"])
    raise ValueError("OP.GG 英雄榜不完整")


def _op_standard_names(page) -> list[str]:
    # 普通模式榜单的图标没有 alt，名称是图标容器紧邻的 strong。只取同一卡内的名称。
    names = {}
    for image in page.select('img[src*="/aram-augment/"]'):
        label = image.parent.find_next_sibling()
        if label is not None and label.name == "strong":
            name = label.get_text(strip=True)
            if name:
                names[name] = None
    return list(names)


def _op_builds(page) -> dict:
    skills, builds, augments = [], [], []
    for table in page.find_all("table"):
        title = table.caption.get_text(strip=True) if table.caption else ""
        if title == "SkillOrder Table":
            for tr in table.select("tbody tr"):
                keys = [x.get_text(strip=True) for x in tr.select("strong")]
                if len(keys) >= 3 and set(keys) <= {"Q", "W", "E", "R"}:
                    skills.append(dict(order=keys[:3], sequence=keys[3:], win=None, pick=None, n=None))
        elif title == "Builds Table":
            for tr in table.select("tbody tr"):
                ids, names = [], []
                for image in tr.select("img[alt][src]"):
                    match = re.search(r"/item/(\d+)\.png", image["src"])
                    if match and image["alt"]:
                        ids.append(int(match[1]))
                        names.append(image["alt"])
                if len(ids) >= 3:
                    builds.append(dict(items=names, ids=ids, item_ids=ids, win=None, pick=None, n=None))
    seen = set()
    for image in page.select('img[src*="/aram-augment/"][alt]'):
        name = image["alt"].strip()
        if name and name not in seen:
            seen.add(name)
            augments.append(dict(name=name, rank=len(augments) + 1, pick=None, n=None))
    if not (skills or builds or augments):
        raise ValueError("OP.GG 未提供该英雄的出装数据")
    return dict(builds=builds, skills=skills, augments=augments)


class OpGG:
    def ranking(self) -> dict:
        page = get_page(OPGG)
        return dict(version=_op_version(page), url=OPGG, rows=_op_heroes(page), standard_names=_op_standard_names(page),
                    note="OP.GG 提供梯队与名次，未公开胜率。")

    def detail(self, cid: int, slug: str) -> dict:
        if int(cid) <= 0 or not re.fullmatch(r"[a-zA-Z0-9]{1,40}", slug):
            raise ValueError("无效英雄标识")
        url = f"{OPGG}/{slug.lower()}/build"
        page = get_page(url)
        if not any(hero["id"] == int(cid) and hero["slug"] == slug.lower() for hero in _op_heroes(page)):
            raise ValueError("OP.GG 英雄 ID 不一致")
        return dict(version=_op_version(page), url=url, note="OP.GG 推荐顺序，未公开胜率。", **_op_builds(page))


SOURCES = {"aramkit": AramKit(), "opgg": OpGG()}
