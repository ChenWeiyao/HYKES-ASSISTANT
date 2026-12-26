"""用户手动检查海斗助手正式版，不读取游戏补丁或下载安装包。"""
import re

import requests


VERSION = "1.0.1"
RELEASE_URL = "https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/latest"
_LATEST = "https://api.github.com/repos/ChenWeiyao/HYKES-ASSISTANT/releases/latest"
_TAG = re.compile(r"v?((?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))")


def check_latest() -> tuple[str, str]:
    """返回 current / new 与远端版本号，查询失败时返回 error 与空串。"""
    try:
        with requests.Session() as session:
            session.trust_env = False  # 不读取本机 .netrc 或代理凭据
            response = session.get(_LATEST, timeout=(3, 5), allow_redirects=False,
                                   headers={"Accept": "application/vnd.github+json"})
            if response.status_code != 200:
                return "error", ""
            release = response.json()
        if (not isinstance(release, dict) or release.get("draft") is not False
                or release.get("prerelease") is not False):
            return "error", ""
        tag = release.get("tag_name")
        match = _TAG.fullmatch(tag) if isinstance(tag, str) else None
        if not match:
            return "error", ""
        latest = match.group(1)
        newer = tuple(map(int, latest.split("."))) > tuple(map(int, VERSION.split(".")))
        return ("new" if newer else "current"), latest
    except (requests.RequestException, ValueError):
        return "error", ""
