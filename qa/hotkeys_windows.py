"""用另一个 Windows 线程模拟热键占用，不发送按键或读取用户设置。"""
from concurrent.futures import ThreadPoolExecutor
import ctypes
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hotkey_runtime import Hotkeys


def run():
    if sys.platform != "win32":
        raise SystemExit("此检查需要 Windows。")
    probe = ctypes.WinDLL("user32", use_last_error=True)
    actions = ("panel", "visible", "lock", "style", "compare", "quest")
    keys = {f"Ctrl+Alt+Shift+F{i}": 0x70 + i - 1 for i in range(6, 12)}
    raw = {name: {"key": key, "enabled": False} for name, key in zip(actions, keys)}

    def config(panel="", quest=""):
        result = raw.copy()
        for name, key in (("panel", panel), ("quest", quest)):
            if key:
                result[name] = {"key": key, "enabled": True}
        return result

    def register(key, hold=False):
        # 注册和释放在同一探测线程执行，失败时绝不注销已有热键。
        if not probe.RegisterHotKey(None, keys[key], 0x4007, keys[key]):
            error = ctypes.get_last_error()
            if error != 1409:  # ERROR_HOTKEY_ALREADY_REGISTERED
                raise ctypes.WinError(error)
            return False
        if not hold:
            release(key)
        return True

    def release(key):
        if not probe.UnregisterHotKey(None, keys[key]):
            raise ctypes.WinError(ctypes.get_last_error())

    with ThreadPoolExecutor(max_workers=1) as worker:
        def free(key):
            return worker.submit(register, key).result()

        available = [key for key in keys if free(key)]
        if len(available) < 3:
            raise SystemExit("可用测试组合键不足三个，已跳过，未修改任何现有注册。")
        old, new, quest = available[:3]
        calls = []
        manager = Hotkeys(ctypes.windll.user32, raw, calls.append)
        try:
            assert not any(manager.active(name) for name in actions)
            manager.apply(config(old))
            assert manager.active("panel") == old and not free(old)
            if not worker.submit(register, new, True).result():
                raise RuntimeError("探测键刚被其他程序占用，停止检查。")
            try:
                try:
                    manager.apply(config(new))
                except ValueError:
                    pass
                else:
                    raise AssertionError("未拒绝系统已占用的快捷键")
                assert manager.active("panel") == old and not free(old)
            finally:
                worker.submit(release, new).result()
            manager.apply(config(new))
            assert manager.active("panel") == new and free(old) and not free(new)
            manager.apply(config())
            assert not manager.active("panel") and free(new)
            manager.apply(config(old, quest))
            assert not manager.active("quest") and free(quest)
            assert manager.set_quest(True) and not free(quest)
            assert not manager.set_quest(False) and free(quest)
            assert manager.set_quest(True) and not free(old)
        finally:
            manager.close()
        assert free(old) and free(new) and free(quest) and not calls
        print("通过 Windows 热键占用、冲突回退、改键、停用、临时确认和退出释放检查。")


if __name__ == "__main__":
    run()
