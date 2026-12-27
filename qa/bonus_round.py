"""用 Windows 中文 OCR 离线复测 21 级三选一，不采集屏幕。"""
import base64
import os
from pathlib import Path
import subprocess

from card_sweep import QApplication, QFontDatabase, Fixture, _compile, title_strip
from ocr_4k import QBuffer, QIODevice, QImage, Qt
from stats import CACHE, read


TARGETS = ("鲨鱼诱饵", "鼓声暴起 低音轰鸣", "台风", "俯冲轰炸", "秘术冲拳",
           "超负荷", "一起抱抱", "珠光手镯", "回力OK镖", "面包和果酱")


def strip(labels, size, resolution):
    png = title_strip("card", size, labels)
    if resolution == 3840:
        return png
    width, height = {1920: (1598, 324), 2560: (2131, 432)}[resolution]
    image = QImage.fromData(base64.b64decode(png)).scaled(
        width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    image.save(buf, "PNG")
    return base64.b64encode(bytes(buf.data())) + b"\n"


def run():
    app = QApplication([])
    QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"])/"Fonts"/"msyhbd.ttc"))
    names = {r["name"]: r.get("description") or ""
             for r in read(CACHE/"dictionary-0.json")["catalog"]}
    failures = []
    with subprocess.Popen([str(_compile()), "--fixture-review"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        scanner = Fixture(proc)
        scanner.bonus_level = True
        try:
            for width in (2560, 3840):
                for size in (36, 40):
                    for slot in range(3):
                        for name in TARGETS:
                            labels = ["杀戮时间到了", "魔法飞弹"]
                            labels.insert(slot, name)
                            raw = scanner.exchange(strip(labels, size, width))
                            scanner._choices(raw, names)
                            if scanner.choice_slots != tuple(labels):
                                failures.append((width, size, slot, name, scanner.choice_slots))
        finally:
            proc.stdin.close()
    assert not failures, failures
    print(f"{12*len(TARGETS)} 组标题、顺序均正确")


if __name__ == "__main__":
    run()
