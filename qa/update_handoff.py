"""在临时目录和独立的 HKCU 键中验证 Windows 更新器，不接触用户的安装或游戏。"""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from threading import Event
from uuid import uuid4
import winreg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import update_install


# 用小型测试程序分别模拟旧助手、离线安装包和启动回执。
STUB = r'''
using System;
using System.IO;
using System.Reflection;
using System.Threading;
[assembly: AssemblyFileVersion("VERSION")]
[assembly: AssemblyInformationalVersion("VERSION")]
class Fixture {
    static int Main(string[] args) {
        if (args.Length == 0) {
            for (int i=0; i<600; i++) {
                if (File.Exists("quit")) return 0;
                Thread.Sleep(100);
            }
            return 1;
        }
        if (args[0]=="--updated") {
            File.WriteAllText(Path.Combine(args[1], "started"), "ok");
            Thread.Sleep(1200);
            return 0;
        }
        if (args.Length!=2 || args[0]!="/S" || args[1]!="/STAGE") return 2;
        Directory.CreateDirectory(@"payload\_internal");
        File.Copy(Assembly.GetExecutingAssembly().Location, @"payload\HaidoOpen.exe");
        File.WriteAllText(@"payload\Uninstall.exe", "new");
        File.WriteAllText(@"payload\_internal\HaidoUpdate.exe", "new");
        return 0;
    }
}
'''


def build(path, source):
    cs = path.with_suffix(".cs")
    cs.write_text(source, encoding="utf-8-sig")
    compiler = Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([compiler, "/nologo", "/target:winexe", "/platform:x64", "/out:"+str(path), cs],
                   check=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)


def run(root, name, key):
    winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(root))
    winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, "1.0.8")
    parent = root/"HaidoOpen.exe"
    build(parent, STUB.replace("VERSION", "1.0.8"))
    (root/"Uninstall.exe").write_bytes(b"old")
    helper = root/"_internal/HaidoUpdate.exe"
    helper.parent.mkdir()
    source = (ROOT/"packaging/windows/HaidoUpdate.cs").read_text(encoding="utf8")
    assert source.count(update_install._KEY) == 1
    build(helper, source.replace(update_install._KEY, name))
    work = root/(".haido-update-"+uuid4().hex)
    work.mkdir()
    (work/"owner").write_text(str(os.getpid()))
    setup = work/"Haido-Setup-1.0.9.exe"
    build(setup, STUB.replace("VERSION", "1.0.9"))
    package = update_install.Package(setup, "1.0.9", hashlib.sha256(setup.read_bytes()).hexdigest())
    with subprocess.Popen([parent], cwd=root, creationflags=subprocess.CREATE_NO_WINDOW) as old:
        try:
            ticket = update_install._stage(package, Event(), root, helper, old.pid)
            assert old.poll() is None and not (work/"go").exists()
            ticket.authorize()
            (root/"quit").touch()
            assert ticket.process.wait(15) == 0
            assert (work/"complete").read_text() == "1.0.9"
            assert (root/"Uninstall.exe").read_bytes() == b"new"
            assert (work/"previous/Uninstall.exe").read_bytes() == b"old"
            assert winreg.QueryValueEx(key, "DisplayVersion")[0] == "1.0.9"
            time.sleep(1.3)  # 等待写回执的测试子进程退出
        finally:
            (root/"quit").touch()


if __name__ == "__main__":
    name = "Software\\HaidoUpdateQA-" + uuid4().hex
    with tempfile.TemporaryDirectory() as tmp:
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, name) as key:
                run(Path(tmp), name, key)
        finally:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, name)
    print("已验证原生更新器的准备、交接、文件替换和启动回执")
