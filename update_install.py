"""安装版更新交接。下载、检测客户端和准备安装均在工作线程中进行。"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from uuid import uuid4

import psutil

import app_release
from app_release import UpdateCancelled, UpdateError
import league


_SAFE = ("None", "Lobby", "EndOfGame")
_WORK = re.compile(r"\.haido-update-[0-9a-f]{32}")
_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\HaidoAssistantOpen"
_HELPER = "HaidoUpdate.exe"


def idle(app):
    phase = getattr(app.monitor, "latest", {}).get("phase", "Offline")
    return not app.playing and (phase == "Offline" or phase in _SAFE)


def safe_to_restart():
    """监视器离线时仍需区分未开客户端和暂时无法读取对局。"""
    try:
        names = {(p.info["name"] or "").lower() for p in psutil.process_iter(["name"])}
        if "league of legends.exe" in names:
            return False
        if names.isdisjoint({"leagueclient.exe", "leagueclientux.exe"}):
            return True
        api = league._discover()
        if not api:
            return False
        try:
            return api.get(league.PHASE) in _SAFE
        finally:
            api.close()
    except (OSError, ValueError, psutil.Error):
        return False


def _plain(path):
    return not path.is_symlink() and not path.is_junction()


def _installation():
    exe = Path(sys.executable)
    root = exe.parent
    if not getattr(sys, "frozen", False) or exe.name.lower() != "haidoopen.exe":
        raise UpdateError("源码运行时请通过 Git 更新")
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _KEY, 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            location = Path(winreg.QueryValueEx(key, "InstallLocation")[0])
            version = winreg.QueryValueEx(key, "DisplayVersion")[0]
        if (location == root and version == app_release.VERSION and _plain(root)
                and (root / "_internal" / _HELPER).is_file()):
            return root
    except (OSError, TypeError):
        pass
    raise UpdateError("安装信息不完整，请用安装包修复")


def _owned(root, path):
    return (path.parent == root and _WORK.fullmatch(path.name) and _plain(path)
            and (path / "owner").is_file())


def cleanup():
    """只清理本应用创建且已结束的工作目录。未确认启动的备份永久保留。"""
    try:
        root = _installation()
        for folder in root.glob(".haido-update-*"):
            if not _owned(root, folder):
                continue
            if not (folder / "complete").exists():
                if (folder / "previous").exists() or (folder / "go").exists():
                    continue
                if (folder / "owner").read_text() == str(os.getpid()):
                    continue
                if time.time() - folder.stat().st_mtime < 300:
                    continue
            shutil.rmtree(folder, ignore_errors=True)
    except (UpdateError, OSError, UnicodeError):
        pass


def started(name):
    """只有取得单实例锁且进入 Qt 事件循环的新进程可以确认启动。"""
    if not _WORK.fullmatch(name):
        return False
    try:
        root = _installation()
        work = root / name
        if _owned(root, work) and (work / "go").is_file() and (work / "previous").is_dir():
            (work / "started").touch(exist_ok=False)
            return True
    except (UpdateError, OSError):
        pass
    return False


@dataclass(frozen=True)
class Package:
    file: Path
    version: str
    digest: str


def download(version, progress, cancel):
    root = _installation()
    work = root / (".haido-update-" + uuid4().hex)
    created = False
    try:
        if shutil.disk_usage(root).free < 384 * 1024 * 1024:
            raise UpdateError("磁盘空间不足，请至少预留 384 MB")
        work.mkdir()
        created = True
        (work / "owner").write_text(str(os.getpid()))
        path, digest = app_release.download_update(version, work, progress, cancel)
        return Package(path, version, digest)
    except (OSError, UpdateError) as error:
        if created and _plain(work):
            shutil.rmtree(work, ignore_errors=True)
        if isinstance(error, UpdateError):
            raise
        raise UpdateError("无法创建更新目录，请检查磁盘权限") from error


@dataclass
class Ticket:
    work: Path
    process: subprocess.Popen

    def cancel(self):
        try:
            (self.work / "cancel").touch()
        except OSError:
            pass

    def authorize(self):
        if self.process.poll() is not None or (self.work / "cancel").exists():
            raise UpdateError("安装准备已失效，请重新检查")
        try:
            (self.work / "go").touch(exist_ok=False)
        except OSError as error:
            raise UpdateError("无法启动安装，请重试") from error


def prepare(package, cancel):
    root = _installation()
    return _stage(package, cancel, root, root / "_internal" / _HELPER, os.getpid())


def _stage(package, cancel, root, helper, pid):
    work = package.file.parent
    if not _owned(root, work) or not _plain(helper):
        raise UpdateError("更新目录无效，请重新检查")
    ticket = None

    def check():
        if cancel.is_set():
            raise UpdateCancelled("已取消安装")
        if not safe_to_restart():
            raise UpdateError("请在对局结束、客户端空闲时重试")

    try:
        check()
        target = work / _HELPER
        with helper.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        # The replacement at the same path must start with its own PyInstaller runtime.
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
        process = subprocess.Popen([str(target), str(pid), package.version, package.digest],
                                   cwd=work, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
        ticket = Ticket(work, process)
        deadline = time.monotonic() + 135
        while not (work / "ready").is_file():
            if process.poll() is not None or time.monotonic() > deadline:
                raise UpdateError("更新准备失败，请重新下载")
            if cancel.wait(.1):
                raise UpdateCancelled("已取消安装")
        check()
        return ticket
    except (OSError, UpdateError) as error:
        if ticket:
            ticket.cancel()
        if isinstance(error, UpdateError):
            raise
        raise UpdateError("无法启动更新程序，请稍后重试") from error
