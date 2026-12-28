"""优先读取 GitHub 正式发布。直连失败时，备用线路只接受发布者签名的清单。"""
from collections.abc import Callable
from contextlib import closing
import hashlib
from pathlib import Path
import re
import tempfile
from threading import Event
import time

import requests
import update_manifest


VERSION = "1.0.10"
_RELEASES = "https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases"
RELEASE_URL = _RELEASES+"/latest"
_LATEST = "https://api.github.com/repos/ChenWeiyao/HYKES-ASSISTANT/releases/latest"
_TAG = re.compile(r"v?("+update_manifest.VERSION_RE.pattern+r")")
_CDN = re.compile(r"https://(?:release-assets|objects|github-releases)\.githubusercontent\.com/[^\s\\#]+")
_MAX_BYTES = update_manifest.MAX_SIZE
_MIRRORS = ("https://gh-proxy.org/", "https://ghproxy.net/", "https://gh-proxy.com/")
_MANIFEST_URL = f"{_RELEASES}/latest/download/{update_manifest.MANIFEST}"
_TAGGED_MANIFEST = re.compile(re.escape(_RELEASES)+r"/download/v"+update_manifest.VERSION_RE.pattern
                              +"/"+re.escape(update_manifest.MANIFEST))


class UpdateError(RuntimeError):
    """可向用户直接显示的更新错误。"""


class UpdateCancelled(UpdateError):
    """用户已取消下载。"""


class _Unavailable(UpdateError):
    """网络、限流或节点故障。只有这些错误允许在下载过程中切换线路。"""


def _route(session, url):
    # 保留 Windows 或环境变量的代理设置，但不要把 .netrc 登录信息发给发布站或 CDN。
    session.trust_env = False
    session.proxies = requests.utils.get_environ_proxies(url)


def _latest(session):
    _route(session, _LATEST)
    response = session.get(_LATEST, timeout=(3, 5), allow_redirects=False,
                           headers={"Accept": "application/vnd.github+json"})
    if response.status_code != 200:
        raise _Unavailable("无法读取发布信息，请稍后重试")
    release = response.json()
    if (not isinstance(release, dict) or release.get("draft") is not False
            or release.get("prerelease") is not False):
        raise UpdateError("未找到可用的正式版")
    tag = release.get("tag_name")
    match = _TAG.fullmatch(tag) if isinstance(tag, str) else None
    if not match:
        raise UpdateError("发布版本号无效")
    return release, match.group(1)


def _newer(version):
    return tuple(map(int, version.split("."))) > tuple(map(int, VERSION.split(".")))


def _resolve(session, check):
    check()
    try:
        release, version = _latest(session)
        return release, version, ""
    except (_Unavailable, OSError, ValueError):
        pass
    for mirror in _MIRRORS:
        check()
        try:
            data = bytearray()
            with closing(_stream(session, mirror+_MANIFEST_URL, check, mirror, manifest=True)) as chunks:
                for block in chunks:
                    check()
                    if len(data)+len(block)>4096:
                        raise ValueError("更新清单过大")
                    data.extend(block)
            info = update_manifest.verify(bytes(data))
            if info["version"] != VERSION and not _newer(info["version"]):
                continue  # 缓存的旧清单不能证明本机已是最新版。
            return info, info["version"], mirror
        except UpdateCancelled:
            raise
        except (UpdateError, OSError, ValueError, RecursionError):
            continue
    check()
    raise UpdateError("无法获取可信的更新信息，请稍后重试")


def check_latest() -> tuple[str, str]:
    """返回 current / new 与远端版本号，查询失败时返回 error 与空串。"""
    try:
        with requests.Session() as session:
            _, latest, _ = _resolve(session, lambda: None)
        return ("new" if _newer(latest) else "current"), latest
    except (UpdateError, OSError, ValueError):
        return "error", ""


def _asset(session, version, check=lambda: None):
    release, latest, mirror = _resolve(session, check)
    if version != latest or not _newer(latest):
        raise UpdateError("发布版本已变化，请重新检查更新")
    name = f"Haido-Setup-{latest}.exe"
    if mirror:
        url = f"{mirror}{_RELEASES}/download/v{latest}/{name}"
        return name, url, release["size"], release["sha256"]
    url = f"{_RELEASES}/download/{release['tag_name']}/{name}"
    assets = release.get("assets")
    matches = [a for a in assets if isinstance(a,dict) and a.get("name")==name] if isinstance(assets,list) else []
    if len(matches)!=1:
        raise UpdateError("未找到唯一匹配的安装包")
    asset = matches[0]
    size, digest = asset.get("size"), asset.get("digest")
    if (asset.get("state")!="uploaded" or asset.get("browser_download_url")!=url
            or type(size) is not int or not 0<size<=_MAX_BYTES
            or not isinstance(digest,str) or not re.fullmatch("sha256:[0-9a-f]{64}",digest)):
        raise UpdateError("安装包信息不完整或校验值无效")
    return name, url, size, digest[7:]


def _stream(session, url, check, mirror="", *, manifest=False):
    for _ in range(4):
        check()
        _route(session,url)
        with closing(session.get(url,stream=True,timeout=(3,6) if manifest else (5,15),allow_redirects=False,
                                 headers={"Accept-Encoding":"identity"})) as response:
            if response.status_code==200:
                if str(response.headers.get("Content-Type","")).lower().startswith("text/html"):
                    raise _Unavailable("下载线路暂不可用")
                yield from response.iter_content(4096 if manifest else 128*1024)
                return
            if response.status_code not in (301,302,303,307,308):
                raise _Unavailable("安装包暂时无法下载，请稍后重试")
            url = response.headers.get("Location","")
            if not isinstance(url,str):
                raise UpdateError("下载地址不受信任，已停止更新")
            if mirror and url.startswith("/https://"):
                url = mirror+url[1:]
            upstream = url[len(mirror):]
            if not url.startswith(mirror) or not (_CDN.fullmatch(upstream)
                    or (manifest and _TAGGED_MANIFEST.fullmatch(upstream))):
                raise UpdateError("下载地址不受信任，已停止更新")
    raise UpdateError("下载重定向次数过多")


def download_update(version: str, folder: Path, progress: Callable[[int],None],
                    cancel: Event) -> tuple[Path,str]:
    """只下载最新正式版。校验通过后才替换目标文件，供安装前再次核对。"""
    deadline = time.monotonic()+600
    temp = None

    def check():
        if cancel.is_set():
            raise UpdateCancelled("已取消下载")
        if time.monotonic()>=deadline:
            raise UpdateError("下载超时，请重试")

    check()
    progress(0)
    try:
        with requests.Session() as session:
            name,url,size,expected = _asset(session,version,check)
            check()
            folder.mkdir(parents=True,exist_ok=True)
            target = folder/name
            first = next((m for m in _MIRRORS if url.startswith(m)), "")
            origin = url[len(first):]
            routes = [first, *(m for m in _MIRRORS if m != first)]
            previous = 0
            with tempfile.NamedTemporaryFile(dir=folder,suffix=".part",delete=False) as file:
                temp = Path(file.name)
                for mirror in routes:
                    check()
                    # 线路切换不复用已写入的部分，也不向备用线路转发 GitHub 临时下载地址。
                    file.seek(0)
                    file.truncate()
                    digest = hashlib.sha256()
                    received = 0
                    try:
                        with closing(_stream(session,mirror+origin,check,mirror)) as chunks:
                            for chunk in chunks:
                                check()
                                received += len(chunk)
                                if received>size:
                                    raise UpdateError("下载大小与发布信息不符")
                                file.write(chunk)
                                digest.update(chunk)
                                percent = min(99,received*100//size)
                                if percent>previous:
                                    progress(percent)
                                    previous = percent
                        if received==size:
                            break
                    except (_Unavailable, requests.RequestException):
                        check()
                else:
                    raise UpdateError("下载失败，请检查网络后重试")
            check()
            if received!=size or digest.hexdigest()!=expected:
                raise UpdateError("安装包校验失败，已丢弃本次下载")
            temp.replace(target)
            temp = None
            progress(100)
            return target,expected
    except (requests.RequestException,ValueError) as exc:
        check()
        raise UpdateError("下载失败，请检查网络后重试") from exc
    except OSError as exc:
        raise UpdateError("无法保存更新，请检查磁盘空间和目录权限") from exc
    finally:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
