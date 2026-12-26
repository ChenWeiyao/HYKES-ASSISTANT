"""海斗 • 本地缓存与后台更新。公开数据和玩家状态始终分开。"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import SimpleQueue
from urllib.parse import urlsplit

import requests

from guide import ranking, version
from patch_sync import MODE, mode_catalog, mode_details, standard

RESOURCES = Path(__file__).resolve().parent
# 安装包与源码入口共用用户数据。独立测试和工具默认留在工作区。
_entry = Path(getattr(sys.modules["__main__"], "__file__", "") or "").resolve()
ROOT = (Path(os.environ["LOCALAPPDATA"]) / "HaidoAssistantOpen"
        if getattr(sys, "frozen", False) or _entry == RESOURCES / "main.py" else RESOURCES)
CACHE = ROOT / ".cache"
LABELS = {"aramkit": "ARAMKit", "haidou": "海斗实验室", "hexdata": "Hexdata", "opgg": "OP.GG"}
HOME = dict(zip(LABELS, ("https://aramkit.cn/zh-CN", "https://www.haidoulab.cn/",
                        "https://hexdata.com.cn/", "https://op.gg/zh-cn/lol/modes/aram-mayhem")))
TTL = 1800
GRACE = 72 * 3600


def read(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f".{os.getpid()}.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temp.replace(path)


def needs_augment_refresh(source, data):
    """旧版清洗过的英雄缓存可先用，但要立即后台补齐新字段。"""
    if source == "aramkit" and data.get("builds") and not {"slot_items","summoners"} <= data.keys():
        return True
    if source in ("haidou","hexdata") and data.get("builds") and data.get("cn_detail_schema") != 2:
        return True
    if source == "aramkit" and any("stages" in row and "available_stages" not in row
                                  for row in data.get("augments", ())):
        return True
    return source in ("aramkit","haidou","hexdata") and any(
        "win" not in row for row in data.get("augments", ()))


def fetch(source, cid, slug):
    import sources_cn
    import sources_world
    if source == "dictionary":
        data = sources_world.get_dictionary()
        if (not version(data) or data.get("mode") != MODE or not data.get("items")
                or not data.get("meta") or not data.get("catalog")):
            raise ValueError("版本资源不完整")
        return data
    adapter = {**sources_world.SOURCES, **sources_cn.SOURCES}[source]
    result = adapter.detail(cid, slug) if cid else adapter.ranking()
    if not cid and len(result.get("rows", [])) < 100:
        raise ValueError("榜单不完整")
    if not standard(result, version(result)):
        raise ValueError("版本或游戏模式无法确认")
    result["mode"] = MODE
    return result


def portrait(cid, url):
    if urlsplit(url).hostname != "data.aramkit.cn" or not url.startswith("https://"):
        return
    try:
        resp = requests.get(url, timeout=(3, 5), allow_redirects=False)
        if resp.ok and resp.content.startswith(b"RIFF") and len(resp.content) < 250000:
            path = CACHE / f"face-{cid}.webp"
            path.write_bytes(resp.content)
            return path
    except (requests.RequestException, OSError):
        pass


class Hub:
    """只在 Qt 主线程改动索引，工作线程只交还完整响应。"""
    def __init__(self):
        CACHE.mkdir(parents=True,exist_ok=True)
        self.pool = ThreadPoolExecutor(5, "public")
        self.art = ThreadPoolExecutor(2, "portrait")
        self.results = SimpleQueue()
        self.status = {}
        self.ranks = {}
        self.details = {}
        self.game_patch = self.patch = ""
        self.bundle = {}
        self.catalog = {}
        self.heroes = {}
        self.ready = False
        self.source_changed = True
        self.reset_manifest = False
        self.items = {}
        self.meta = {}
        self.item_icons = {}
        self.until = {}
        self.busy = set()
        self.tried = set()
        self.portraits = {}
        self.revision = 0
        self.unsupported = set()
        self.next_ranks = 0

    def _install(self, key, data, label):
        source, cid = key
        if not cid:
            self.source_changed = True
        if source == "dictionary":
            if not version(data) or data.get("mode") != MODE:
                return
            self.bundle = data
        elif cid:
            self.details.setdefault(cid, {})[source] = data
        else:
            self.ranks[source] = data
        self.status[key] = label
        self.revision += 1

    def sync(self, local_patch):
        # 短暂失联时保留上次已确认的客户端版本，不退回到网站多数票。
        if local_patch and local_patch != self.game_patch:
            self.game_patch = local_patch
            self.source_changed = True
            self.until.clear()
            self.unsupported.clear()
            self.next_ranks = 0
            self.reset_manifest = True
        if not self.source_changed:
            return
        self.source_changed = False
        target = self.game_patch or version(self.bundle) or ranking(self.ranks)[0]
        if target != self.patch:
            self.until = {k:v for k,v in self.until.items() if not k[1]}
            self.unsupported.clear()
        self.patch = target
        same = {k:d for k,d in self.ranks.items() if standard(d, target)}
        self.heroes = ranking(same)[1]
        self.ready = standard(self.bundle, target) and self.bundle.get("mode") == MODE
        resource = self.bundle if self.ready else {}
        self.catalog = mode_catalog(resource, self.ranks, target)
        self.items = {int(k):v for k,v in resource.get("items", {}).items()}
        self.meta = {int(k):v for k,v in resource.get("meta", {}).items()}
        self.item_icons = resource.get("item_icons", {})
        self.revision += 1

    def for_hero(self, cid):
        return mode_details(self.details.get(cid, {}), self.patch, self.catalog, self.ready)

    def _fetch(self, key, slug, reset=False):
        try:
            if reset:
                # 版本清单有独立线程锁，永远不让 UI 线程等待网络。
                from sources_world import invalidate_patch
                invalidate_patch()
            data = fetch(*key, slug)
            if self.game_patch and not standard(data, self.game_patch):
                self.results.put((key, None, "等待同版"))
                return
            data["fetched_at"] = time.time()
            try:
                save(CACHE / ("%s-%d.json" % key), data)
            except OSError:
                logging.warning("无法写入缓存 %s", key)
            self.results.put((key, data, "在线"))
        except NotImplementedError:
            self.results.put((key, None, "无明细"))
        except Exception as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            msg = "HTTP " + str(code) if code else "更新失败"
            if "403" in str(exc):
                msg = "HTTP 403"
            logging.warning("数据源 %s %s %s", key, msg, type(exc).__name__)
            self.results.put((key, None, msg))

    def request(self, source, cid=0, slug="", force=False):
        key = source, cid
        now = time.time()
        if key in self.busy or key in self.unsupported or (not force and now < self.until.get(key, 0)):
            return
        path = CACHE / ("%s-%d.json" % key)
        if key not in self.status:
            data = read(path)
            if isinstance(data, dict) and 0 <= now - data.get("fetched_at", 0) <= GRACE:
                self._install(key, data, "缓存")
                if (not force and now - data["fetched_at"] < TTL and cid
                        and standard(data, self.patch) and not needs_augment_refresh(source, data)):
                    self.until[key] = data["fetched_at"] + TTL
                    return
            elif source == "opgg" and not cid:
                snapshot = read(RESOURCES / "data" / "opgg_snapshot.json")
                if snapshot:
                    self._install(key, snapshot, "快照")
        self.busy.add(key)
        reset = source == "dictionary" and self.reset_manifest
        if reset:
            self.reset_manifest = False
        self.pool.submit(self._fetch, key, slug, reset)

    def refresh(self, force=False):
        if force or time.time() >= self.next_ranks:
            self.next_ranks = time.time() + 30
            if force:
                self.reset_manifest = True
            for name in ("dictionary", *LABELS):
                self.request(name, force=force)

    def hero(self, cid, slug, force=False):
        if cid and slug:
            for source in LABELS:
                self.request(source, cid, slug, force)

    def face(self, row):
        cid, url = row["id"], row.get("icon")
        if not url or cid in self.tried:
            return
        self.tried.add(cid)
        path = CACHE / f"face-{cid}.webp"
        if path.exists():
            self.portraits[cid] = path
            self.revision += 1
        else:
            self.art.submit(lambda: self.results.put((("face", cid), portrait(cid, url), "")))

    def item_icon(self, name):
        url = self.item_icons.get(name)
        if url:
            self.face({"id": "item-"+Path(urlsplit(url).path).stem, "icon":url})

    def item_path(self, name):
        url = self.item_icons.get(name)
        if url:
            return self.portraits.get("item-"+Path(urlsplit(url).path).stem)

    def poll(self):
        while not self.results.empty():
            key, data, label = self.results.get()
            source, cid = key
            if source == "face":
                if data:
                    self.portraits[cid] = data
                    self.revision += 1
                continue
            self.busy.discard(key)
            if data is not None and self.game_patch and not standard(data,self.game_patch):
                data, label = None, "等待同版"
            if data is not None:
                self._install(key, data, label)
                self.until[key] = time.time() + TTL
            elif label == "无明细":
                self.unsupported.add(key)
                self.status[key] = label
            else:
                table = self.details.get(cid, {}) if cid else self.ranks
                old = self.bundle if source == "dictionary" else table.get(source)
                snapshot = source == "opgg" and not cid and not (CACHE / "opgg-0.json").exists()
                if old and not snapshot and time.time()-old.get("fetched_at", 0) > GRACE:
                    if source == "dictionary":
                        self.bundle = {}
                    else:
                        table.pop(source, None)
                    self.source_changed = True
                    old = None
                if self.game_patch and old and not standard(old, self.game_patch):
                    old = None
                suffix = (" · 快照" if snapshot else " · 缓存") if old else ""
                self.status[key] = label + suffix
                if label == "等待同版" and source == "dictionary":
                    self.reset_manifest = True
                self.until[key] = time.time() + (90 if label == "等待同版" else 600 if source == "opgg" else 180)
                self.revision += 1

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.art.shutdown(wait=False, cancel_futures=True)
