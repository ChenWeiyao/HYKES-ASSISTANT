"""全局快捷键的配置与校验，不依赖 Qt 或当前机器的注册状态。"""

DEFAULTS = {
    "panel": "Ctrl+Alt+D",
    "visible": "Ctrl+Alt+H",
    "lock": "Ctrl+Alt+J",
    "style": "Ctrl+Alt+B",
    "compare": "Ctrl+Alt+K",
    "quest": "Ctrl+Alt+Y",
}
TITLES = {
    "panel": "打开或收起主窗口",
    "visible": "暂停或恢复提示",
    "lock": "切换鼠标穿透",
    "style": "切换出装流派",
    "compare": "比较海克斯",
    "quest": "确认已选强化",
}

# Win32 MOD_CONTROL、MOD_ALT、MOD_SHIFT。按显示顺序排列。
_MODIFIERS = {"Ctrl": 0x0002, "Alt": 0x0001, "Shift": 0x0004}
_KEYS = {ch: ord(ch) for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"}
_KEYS.update({f"F{i}": 0x70+i-1 for i in range(1,12)})


def canonical(text: str) -> str:
    """单个组合键，修饰键可以乱序，主键放在末尾。"""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("请按下快捷键")
    if not text.isascii():
        raise ValueError("仅支持英文字母、数字或 F1 至 F11")
    *parts, key = [s.strip().upper() for s in text.split("+")]
    if "WIN" in parts or key=="WIN":
        raise ValueError("请勿使用 Windows 键")
    if key=="F12":
        raise ValueError("F12 为系统保留键")
    if key not in _KEYS:
        raise ValueError("主键请使用字母、数字或 F1 至 F11")
    mods = {part.title() for part in parts}
    if len(mods)!=len(parts) or not mods.issubset(_MODIFIERS):
        raise ValueError("仅可组合 Ctrl、Alt 和 Shift，每种一次")
    if len(key)==1 and not mods.intersection(("Ctrl","Alt")):
        raise ValueError("字母或数字需搭配 Ctrl 或 Alt")
    combo = "+".join([m for m in _MODIFIERS if m in mods]+[key])
    if combo=="Alt+F4":
        raise ValueError("Alt+F4 用于关闭窗口")
    if mods=={"Ctrl"} and key in ("F","1","2","3","4"):
        raise ValueError("此组合键已用于主窗口搜索或切换页面")
    if mods=={"Ctrl"} and key in ("A","C","V","X","Y","Z","S"):
        raise ValueError("请避开常用编辑快捷键")
    return combo


def parse(text: str) -> tuple[int, int]:
    parts = canonical(text).split("+")
    return sum(_MODIFIERS[p] for p in parts[:-1]), _KEYS[parts[-1]]


def normalize(raw) -> dict[str, dict]:
    """独立复制六个动作。损坏的键名回退为默认值，重复项保留键名并暂停启用。"""
    raw = raw if isinstance(raw, dict) else {}
    result = {}
    occupied = set()
    for action, default in DEFAULTS.items():
        entry = raw.get(action)
        entry = entry if isinstance(entry, dict) else {}
        enabled = entry.get("enabled", True)
        if not isinstance(enabled, bool):
            enabled = False
        try:
            key = canonical(entry.get("key", default))
        except ValueError:
            key = default
        enabled = enabled and key not in occupied
        if enabled:
            occupied.add(key)
        result[action] = {"enabled": enabled, "key": key}
    return result


def candidate(config, action: str, *, key=None, enabled=None) -> dict[str, dict]:
    """检查一次修改，仅在新组合键启用时检查动作间冲突。"""
    if not isinstance(action, str) or action not in DEFAULTS:
        raise ValueError("未知快捷键操作")
    if enabled is not None and not isinstance(enabled, bool):
        raise ValueError("快捷键开关状态无效")
    updated = normalize(config)
    entry = updated[action]
    if key is not None:
        entry["key"] = canonical(key)
    if enabled is not None:
        entry["enabled"] = enabled
    if entry["enabled"]:
        for other, value in updated.items():
            if other!=action and value["enabled"] and value["key"]==entry["key"]:
                raise ValueError(f"此快捷键已用于「{TITLES[other]}」")
    return updated
