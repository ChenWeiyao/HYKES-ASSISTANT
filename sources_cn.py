"""海斗实验室和 Hexdata 公开表格及详情。只取榜单与当前英雄，缓存由调用方维护。"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import requests
from bs4 import BeautifulSoup

DETAIL_SCHEMA = 2


def _fetch(url: str) -> bytes:
    # 本机 Python 的代理对海斗实验室会断开连接，系统 curl 可正常校验证书。
    curl = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
    if os.name == "nt" and curl.is_file():
        result = subprocess.run(
            [str(curl), "-q", "--fail", "--silent", "--show-error", "--compressed",
             "--connect-timeout", "3", "--max-time", "7", "--max-filesize", "4000000", url],
            capture_output=True, timeout=9, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return result.stdout
    response = requests.get(url, timeout=(3, 7), allow_redirects=False)
    response.raise_for_status()
    return response.content


def get_page(url: str) -> BeautifulSoup:
    soup = BeautifulSoup(_fetch(url).decode("utf-8"), "lxml")
    canonical = soup.select_one("link[rel=canonical]")
    if not canonical or canonical.get("href", "").rstrip("/") != url:
        raise ValueError("来源没有返回所请求的页面")
    return soup


def _metadata(soup, url, credit):
    text = soup.get_text(" ", strip=True)
    patch = re.search(r"\bpatch\s*(\d+\.\d+)", text, re.I)
    date = re.search(r"数据日期[：:\s]*(\d{4}-\d{2}-\d{2})", text)
    build = soup.select_one('meta[name="hexdata-build-id"]')
    if not patch or not date:
        raise ValueError("来源未标明版本或数据日期")
    version = patch[1]
    note = f"数据来源：{credit} · Patch {version} · 数据日期 {date[1]}"
    if build and build.get("content"):
        note += " · " + build["content"]
    return {"url": url, "version": version, "date": date[1], "note": note}


def _percent(value: str) -> float | None:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*%", value)
    if match and 0 <= (result := float(match[1])) <= 100:
        return result
    return None


def _count(value: str) -> int | None:
    digits = value.replace(",", "")
    return int(digits) if digits.isdecimal() else None


def _heroes(soup, hexdata):
    rows = []
    for tr in soup.select("tbody tr"):
        link = tr.select_one('a[href^="/hero/"]')
        if not link:
            continue
        match = re.fullmatch(r"/hero/(\d+)-([a-z0-9]+)", link["href"])
        if not match:
            continue
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        hero = {"id": int(match[1]), "slug": match[2], "pick": None}
        if hexdata:
            stats = re.search(r"胜率\s*([\d.]+%)\s*·\s*样本\s*([\d,]+)", cells[1])
            if not stats:
                continue
            # 某些新英雄只有昵称，没显示“称号（昵称）”。
            name = link.get_text(strip=True)
            hero.update(name=name.split("（")[-1].rstrip("）"),
                        win=_percent(stats[1]), n=_count(stats[2]))
        else:
            if len(cells) < 7 or not link.b:
                continue
            hero.update(name=link.b.get_text(strip=True), tier=cells[2],
                        roles=[role.strip() for role in cells[3].split("/")],
                        win=_percent(cells[4]), pick=_percent(cells[5]), n=_count(cells[6]))
        if hero["name"] and hero["win"] is not None:
            rows.append(hero)
    # 避免空壳页面、热门英雄预览或字段改版覆盖上次完整榜单。
    if len({r["id"] for r in rows}) < 100:
        raise ValueError("英雄榜不完整")
    return rows


def _catalog(soup):
    catalog = []
    for tr in soup.select("tbody tr"):
        link = tr.select_one(".aug-name b a")
        if not link or not (match := re.match(r"/augment/(\d+)", link.get("href", ""))):
            continue
        tier = tr.select_one(".rarity")
        description = tr.select_one(".aug-name .sub")
        catalog.append({
            "id": int(match[1]), "name": link.get_text(strip=True),
            "tier": tier.get_text(strip=True) if tier else "",
            "description": description.get_text(" ", strip=True) if description else "",
        })
    if not catalog:
        raise ValueError("海克斯图鉴不可用")
    return catalog


def _choices(soup):
    augments, builds = [], []
    for table in soup.select("table"):
        headers = [th.get_text(strip=True) for th in table.select("thead th")]
        if "胜率" not in headers:
            continue
        for tr in table.select("tbody tr"):
            link = tr.select_one("a[href]")
            if not link or not (match := re.match(r"/(augment|item)/(\d+)", link["href"])):
                continue
            cols = dict(zip(headers, (td.get_text(" ", strip=True) for td in tr.find_all("td"))))
            name = link.get_text(" ", strip=True)
            entry_id = int(match[2])
            stats = {"n": _count(cols.get("样本", "")), "pick": None, "win": _percent(cols.get("胜率", ""))}
            if match[1] == "augment":
                augments.append({"name": name, "id": entry_id, "tier": cols.get("稀有度", ""), **stats})
            else:
                # 单件关联数据，不表示成装先后。金币不是场次，— 也不等于 0%。
                builds.append({"items": [name], "item_ids": [entry_id], **stats})
    if not augments and not builds:
        raise ValueError("该英雄的推荐表不可用")
    return {"augments": augments, "builds": builds, "skills": []}


def _haidou_detail(data, payload, cid, slug):
    """只能合并同英雄、同版本、同日期的明细。保留网页预览顺序和未补全的行。"""
    hero = payload.get("hero") if isinstance(payload, dict) else None
    if (not isinstance(hero, dict) or str(hero.get("id")) != str(cid)
            or hero.get("slug") != f"{cid}-{slug}"
            or hero.get("winRatePatch") != data["version"] or hero.get("winRateDate") != data["date"]):
        raise ValueError("海斗详情和页面不是同一批数据")
    # core 是站点标注的几个单件，没有三件同买的场次或出装次序。
    build = payload.get("build")
    core = build.get("core") if isinstance(build, dict) else None
    core_ids = {str(i.get("id")) for i in core if isinstance(i, dict)} if isinstance(core, list) else set()
    items = {i["item_ids"][0]: i for i in data["builds"]}
    augments = {a["id"]: a for a in data["augments"]}
    updated = False
    for key, target in (("items", items), ("augments", augments)):
        rows = payload.get(key)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            raw_id = str(row.get("id"))
            if not re.fullmatch(r"[1-9][0-9]{0,9}", raw_id):
                continue
            entry_id = int(raw_id)
            name, n, win = row.get("name"), row.get("winRateGames"), row.get("winRate")
            if (not isinstance(name, str) or not name.strip()
                    or type(n) is not int or n <= 0 or type(win) not in (int, float) or not 0 <= win <= 1):
                continue
            old = target.get(entry_id)
            if old:
                if (old["items"][0] if key == "items" else old["name"]) != name:
                    continue
                if old.get("win") is not None and abs(old["win"] - win * 100) > .00501:
                    continue
            # pickRatePct 跨英雄重复，不能冒充该英雄的选取率。
            stats = dict(n=n, win=round(win * 100, 2), pick=None)
            if key == "items":
                tags = row.get("tags")
                if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
                    continue
                boots = "Boots" in tags
                if row.get("completed") is not True and not boots:
                    continue
                target[entry_id] = dict(items=[name], item_ids=[entry_id], tags=tags, boots=boots,
                                        core=raw_id in core_ids, **stats)
            else:
                tier = row.get("rarity")
                if not isinstance(tier, str):
                    continue
                target[entry_id] = dict(name=name, id=entry_id, tier=tier, **stats)
            updated = True
    if not updated:
        raise ValueError("海斗详情没有有效样本")
    data.update(builds=list(items.values()), augments=list(augments.values()))


@dataclass(frozen=True)
class PublicTables:
    host: str
    credit: str
    hexdata: bool = False

    def ranking(self) -> dict:
        url = self.host + "/heroes"
        page = get_page(url)
        data = _metadata(page, url, self.credit)
        data["rows"] = _heroes(page, self.hexdata)
        if not self.hexdata:
            catalog_url = self.host + "/augments"
            try:
                catalog = get_page(catalog_url)
                if _metadata(catalog, catalog_url, self.credit)["version"] != data["version"]:
                    raise ValueError("图鉴版本不一致")
                data.update(catalog=_catalog(catalog), catalog_url=catalog_url)
            except (OSError, ValueError, subprocess.SubprocessError, requests.RequestException):
                data["note"] += " · 图鉴暂不可用，保留英雄榜"
        return data

    def detail(self, cid: int, slug: str) -> dict:
        if int(cid) <= 0 or not re.fullmatch(r"[a-zA-Z0-9]{1,40}", slug):
            raise ValueError("无效英雄标识")
        url = f"{self.host}/hero/{int(cid)}-{slug.lower()}"
        page = get_page(url)
        data = {**_metadata(page, url, self.credit), **_choices(page), "cn_detail_schema": DETAIL_SCHEMA}
        if not self.hexdata and page.select_one('script[type=module][src^="/assets/app.js"]'):
            # 与海斗页面自身相同的公开详情，无法核对时仍使用网页内的表格。
            detail_url = f"{self.host}/data/heroes/{int(cid)}.json"
            try:
                _haidou_detail(data, json.loads(_fetch(detail_url)), int(cid), slug.lower())
                data["detail_url"] = detail_url
            except (OSError, ValueError, subprocess.SubprocessError, requests.RequestException):
                data["note"] += " · 扩展详情暂不可用，保留网页数据"
        return data


SOURCES = {
    "haidou": PublicTables("https://www.haidoulab.cn", "海斗实验室（www.haidoulab.cn）"),
    "hexdata": PublicTables("https://hexdata.com.cn", "Hexdata（hexdata.com.cn）", hexdata=True),
}
