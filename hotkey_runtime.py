"""在 Qt 主线程更新 Windows 全局热键。先试注册新组合，再保存并释放旧组合。"""
from hotkey_config import DEFAULTS, TITLES, normalize, parse


class Hotkeys:
    def __init__(self, user32, raw, dispatch):
        self.user = user32
        self.dispatch = dispatch
        self.config = normalize(raw)
        self._registered = {}
        self._next_id = 3651
        self._quest = False
        self.blocked = set()
        for name, item in self.config.items():
            if name!="quest" and item["enabled"]:
                try:
                    self._register(item["key"])
                except ValueError:
                    self.blocked.add(name)

    def _register(self, key):
        if key in self._registered:
            return
        mods, vk = parse(key)
        code = self._next_id
        self._next_id = code+1 if code < 0xbfff else 3651
        while self._next_id in self._registered.values():
            self._next_id += 1
        if not self.user.RegisterHotKey(None,code,mods|0x4000,vk):
            raise ValueError(f"{key} 已被占用或系统不支持，请换一个组合")
        self._registered[key] = code

    def _keep(self, keys):
        for key in self._registered.keys()-set(keys):
            self.user.UnregisterHotKey(None,self._registered.pop(key))

    def apply(self, config, persist=None):
        updated = normalize(config)
        before = set(self._registered)
        retained = set()
        pending = set()
        try:
            for name, item in updated.items():
                if not item["enabled"]:
                    if config.get(name,{}).get("enabled") is True:
                        raise ValueError(f"「{TITLES[name]}」与其他快捷键重复")
                    continue
                key = item["key"]
                unchanged = self.config[name]==item
                if name=="quest" and not self._quest:
                    # 修改确认键时提前查冲突，平时不占用。
                    if not unchanged:
                        self._register(key)
                    continue
                if unchanged and name in self.blocked and updated!=self.config and key not in before:
                    pending.add(name)
                    continue
                self._register(key)
                retained.add(key)
            if persist:
                persist(updated)
        except Exception:
            self._keep(before)
            raise
        self.config = updated
        self.blocked = pending
        self._keep(retained)

    def active(self, action):
        item = self.config[action]
        return item["key"] if item["enabled"] and item["key"] in self._registered else ""

    def set_quest(self, active):
        active = bool(active)
        item = self.config["quest"]
        if active!=self._quest:
            self._quest = active
            if active and item["enabled"]:
                try:
                    self._register(item["key"])
                    self.blocked.discard("quest")
                except ValueError:
                    self.blocked.add("quest")
            elif self.active("quest"):
                self._keep(self._registered.keys()-{item["key"]})
        return bool(self.active("quest"))

    def action_for(self, code, lparam):
        for action in DEFAULTS:
            key = self.active(action)
            if key and self._registered[key]==code:
                mods, vk = parse(key)
                if (lparam & 0xf)==mods and (lparam>>16 & 0xffff)==vk:
                    return action
        return None

    def deliver(self, code, lparam):
        # 消息排队时可能刚好修改了键位或退出了确认阶段。
        action = self.action_for(code,lparam)
        if action:
            self.dispatch(action)

    def close(self):
        self._keep(())
