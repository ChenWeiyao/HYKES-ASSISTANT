"""非 21 级时复测纯粹主义者的不同字距、横线和称呼，使用本机同版词库。"""
import os
from pathlib import Path
import subprocess

from bonus_round import strip
from card_sweep import QApplication, QFontDatabase, Fixture, _compile
from patch_sync import mode_catalog
from stats import CACHE, read


def run():
    app = QApplication([])
    QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"])/"Fonts"/"msyhbd.ttc"))
    bundle = read(CACHE/"dictionary-0.json")
    ranks = {site:read(CACHE/f"{site}-0.json") for site in ("haidou", "opgg")}
    catalog = mode_catalog(bundle, ranks, bundle["version"])
    names = {r["name"]: r.get("description") or "" for r in catalog.values()}
    target = "纯粹主义者 - 术师"
    variants = (target, "纯粹主义者 — 术师", "纯粹主义者  -  术师",
                "纯粹主义者-术士", "纯粹主义者 - 术士")
    assert target in names
    failures = []
    with subprocess.Popen([str(_compile()), "--fixture-review"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        scanner = Fixture(proc)
        try:
            for width in (1920, 2560, 3840):
                for size in (32, 36, 40, 44):
                    for slot in range(3):
                        for word in variants:
                            labels = ["缩小射线", "魔法飞弹"]
                            labels.insert(slot, word)
                            raw = scanner.exchange(strip(labels, size, width))
                            scanner._choices(raw, names)
                            labels[slot] = target
                            if scanner.choice_slots != tuple(labels):
                                failures.append((width, size, slot, word, scanner.choice_slots))
        finally:
            proc.stdin.close()
    assert not failures, failures
    print(f"{36*len(variants)} 组纯粹主义者标题、顺序均正确")


if __name__ == "__main__":
    run()
