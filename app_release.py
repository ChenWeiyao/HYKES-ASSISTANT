"""从公开的 GitHub 正式发布页检查版本，按需下载并核对安装包。"""
from collections.abc import Callable
from contextlib import closing
import hashlib
from pathlib import Path
import re
import tempfile
from threading import Event
import time

import requests


VERSION = "1.0.2"
_RELEASES = "https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases"
RELEASE_URL = _RELEASES+"/latest"
_LATEST = "https://api.github.com/repos/ChenWeiyao/HYKES-ASSISTANT/releases/latest"
_TAG = re.compile(r"v?((?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2})")
_CDN = re.compile(r"https://(?:release-assets|objects|github-releases)\.githubusercontent\.com/[^\s\\#]+")
_MAX_BYTES = 256 * 1024 * 1024


class UpdateError(RuntimeError):
    """可向用户直接显示的更新错误。"""


class UpdateCancelled(UpdateError):
    """用户已取消下载。"""


def _route(session, url):
    # 保留 Windows 或环境变量的代理设置，但不要把 .netrc 登录信息发给发布站或 CDN。
    session.trust_env = False
    session.proxies = requests.utils.get_environ_proxies(url)


def _latest(session):
    _route(session, _LATEST)
    response = session.get(_LATEST, timeout=(3, 5), allow_redirects=False,
                           headers={"Accept": "application/vnd.github+json"})
    if response.status_code != 200:
        raise UpdateError("无法读取发布信息，请稍后重试")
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


def check_latest() -> tuple[str, str]:
    """返回 current / new 与远端版本号，查询失败时返回 error 与空串。"""
    try:
        with requests.Session() as session:
            _, latest = _latest(session)
        return ("new" if _newer(latest) else "current"), latest
    except (UpdateError, OSError, ValueError):
        return "error", ""


def _asset(session, version):
    release, latest = _latest(session)
    if version != latest or not _newer(latest):
        raise UpdateError("发布版本已变化，请重新检查更新")
    name = f"Haido-Setup-{latest}.exe"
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


def _stream(session, url, check):
    for _ in range(4):
        check()
        _route(session,url)
        with closing(session.get(url,stream=True,timeout=(5,15),allow_redirects=False,
                                 headers={"Accept-Encoding":"identity"})) as response:
            if response.status_code==200:
                yield from response.iter_content(128*1024)
                return
            if response.status_code not in (301,302,303,307,308):
                raise UpdateError("安装包暂时无法下载，请稍后重试")
            url = response.headers.get("Location","")
            if not isinstance(url,str) or not _CDN.fullmatch(url):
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
            name,url,size,expected = _asset(session,version)
            check()
            folder.mkdir(parents=True,exist_ok=True)
            target = folder/name
            digest = hashlib.sha256()
            received = previous = 0
            with tempfile.NamedTemporaryFile(dir=folder,suffix=".part",delete=False) as file:
                temp = Path(file.name)
                with closing(_stream(session,url,check)) as chunks:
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
