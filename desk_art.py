"""桌面详情页图片。工作线程只处理文件和 QImage，Qt 主线程持有 QPixmap。"""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import monotonic

import requests
from PyQt5.QtCore import QEvent, QObject, QTimer, pyqtSignal
from PyQt5.QtGui import QImage, QImageReader, QPixmap

from guide import aug_key
import stats


_SPLASH = "https://ddragon.leagueoflegends.com/cdn/img/champion/splash/"
_MAX_JPEG = 2_000_000


def _decode(path: Path, large: bool) -> QImage:
    """显式指定解码器，在分配像素前检查尺寸。避免 Qt 自动把文件放进全局像素缓存。"""
    reader = QImageReader(str(path), b"jpeg" if large else b"webp")
    reader.setAutoDetectImageFormat(False)
    size = reader.size()
    if size.isEmpty() or size.width() > (2048 if large else 128) or size.height() > (1200 if large else 128):
        return QImage()
    return reader.read()


def _download_splash(path, url):
    temp = None
    try:
        with requests.get(url, timeout=(3, 6), stream=True, allow_redirects=False) as response:
            if (response.status_code != 200 or response.url != url
                    or response.headers.get("Content-Type", "").split(";")[0].lower() != "image/jpeg"):
                return QImage()
            with NamedTemporaryFile(dir=path.parent, delete=False) as out:
                temp = Path(out.name)
                for chunk in response.iter_content(65536):
                    if out.tell() + len(chunk) > _MAX_JPEG:
                        return QImage()
                    out.write(chunk)
        image = _decode(temp, True)
        if not image.isNull():
            temp.replace(path)
        return image
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def _load(path, url):
    large = path.suffix == ".jpg"
    try:
        if path.is_file():
            image = _decode(path, large)
            if not image.isNull():
                return image
        path.parent.mkdir(exist_ok=True)
        if large:
            return _download_splash(path, url)
        if stats.portrait(path.stem.removeprefix("face-"), url):
            return _decode(path, False)
    except (OSError, requests.RequestException):
        pass
    return QImage()


class Artwork(QObject):
    changed = pyqtSignal()

    def __init__(self, hub, parent=None):
        super().__init__(parent)
        self.hub = hub
        self._icons = OrderedDict()
        self._splashes = OrderedDict()
        self._catalog = None
        self._augments = {}
        self._pending = OrderedDict()
        self._running = {}
        self._failed = OrderedDict()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._hidden = False
        if parent is not None:
            parent.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Hide, QEvent.Close):
            self._hidden = True
            self._timer.stop()
            self._pending.clear()
            for future, _, _ in self._running.values():
                future.cancel()
            self._running.clear()
            self._icons.clear()
            self._splashes.clear()
        elif event.type() == QEvent.Show:
            self._hidden = False
        return False

    def hero(self, row):
        if not isinstance(row, dict) or not re.fullmatch(r"[1-9][0-9]{0,6}", str(row.get("id"))):
            return QPixmap()
        return self._face(row["id"], "champion", row.get("icon"))

    def item(self, name):
        url = getattr(self.hub, "item_icons", {}).get(name)
        return self._face(None, "item", url)

    def augment(self, row):
        # 旧版缓存没有图标 URL。只要 ID 已知，仍然可以直接读取预置图。
        catalog = getattr(self.hub, "catalog", None)
        if catalog is not self._catalog:
            self._catalog = catalog
            self._augments.clear()
            for entry in (catalog.values() if isinstance(catalog,dict) else catalog or ()):
                self._augments[str(entry.get("id"))] = entry
                self._augments[aug_key(entry.get("name", ""))] = entry
        if isinstance(row, str):
            row = {"name": row}
        if not isinstance(row, dict):
            return QPixmap()
        key = str(row.get("id") or "")
        entry = self._augments.get(key) or self._augments.get(aug_key(row.get("name", "")), {})
        key = str(entry.get("id") or key)
        if not re.fullmatch(r"[1-9][0-9]{0,6}", key):
            return QPixmap()
        return self._face("augment-" + key, "augment", entry.get("icon") or row.get("icon"))

    def splash(self, hero):
        slug = hero.get("slug") if isinstance(hero, dict) else hero
        if not isinstance(slug, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,39}", slug):
            return QPixmap()
        return self._get(stats.CACHE / f"splash-{slug}.jpg", _SPLASH + slug + "_0.jpg")

    def _face(self, key, category, url):
        match = re.fullmatch(rf"https://data\.aramkit\.cn/assets/{category}/([a-z0-9-]+)\.webp", str(url))
        if key is None:
            if not match:
                return QPixmap()
            key = "item-" + match[1]
        return self._get(stats.CACHE / f"face-{key}.webp", url if match else None)

    def _store(self, path, image):
        large = path.suffix == ".jpg"
        cache = self._splashes if large else self._icons
        pixmap = QPixmap.fromImage(image)
        cache[path] = pixmap
        if len(cache) > (2 if large else 384):
            cache.popitem(last=False)
        return pixmap

    def _get(self, path, url):
        if self._hidden:
            return QPixmap()
        large = path.suffix == ".jpg"
        cache = self._splashes if large else self._icons
        if path in cache:
            cache.move_to_end(path)
            return cache[path]
        if path in self._running or path in self._pending or self._failed.get(path, 0) > monotonic():
            return QPixmap()
        pool = getattr(self.hub, "art", None)
        if (not large or pool is None) and path.is_file():
            image = _decode(path, large)
            if not image.isNull():
                return self._store(path, image)
        if pool is not None and url:
            if len(self._pending) >= 256:
                self._pending.popitem(last=False)
            self._pending[path] = (url, 0)
            if large:
                self._pending.move_to_end(path, last=False)
            self._pump()
        return QPixmap()

    def _pump(self):
        # 避免一口气把整张榜单交给与浮窗共用的线程池。失败后只自动重试一次。
        for path in list(self._pending):
            if len(self._running) >= 2:
                break
            url, retry_at = self._pending[path]
            if retry_at > monotonic():
                continue
            del self._pending[path]
            try:
                future = self.hub.art.submit(_load, path, url)
            except RuntimeError:  # 程序正在退出，线程池已经关闭。
                self._pending.clear()
                break
            self._running[path] = future, url, retry_at
        if self._running or self._pending:
            if not self._timer.isActive():
                self._timer.start(50)
        else:
            self._timer.stop()

    def _poll(self):
        ready = False
        for path, (future, url, retry_at) in list(self._running.items()):
            if not future.done():
                continue
            del self._running[path]
            if future.cancelled():
                continue
            image = future.result() if future.exception() is None else QImage()
            if not image.isNull():
                self._store(path, image)
                self._failed.pop(path, None)
                ready = True
            elif not retry_at:
                self._pending[path] = (url, monotonic() + 2)
            else:
                self._failed[path] = monotonic() + 60
                if len(self._failed) > 256:
                    self._failed.popitem(last=False)
        self._pump()
        if ready:
            self.changed.emit()
