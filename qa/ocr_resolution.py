"""在 Windows 用完整的合成 PNG 测试取样框、小字标题和商店识别。

运行 python -X utf8 qa/ocr_resolution.py。无需客户端、录像和个人缓存。
竖屏按 LayoutHeight 的居中假设作图。测试没有调用前台判定或截屏接口，
也不能验证真实游戏布局、字体、遮挡、动画及跨屏 DPI 的差异。
"""
import base64
from contextlib import ExitStack
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ocr import Scanner, _compile, _shop_buttons, _shop_header


SIZES = (
    (640, 360), (800, 540), (800, 600), (1024, 768), (1280, 720), (1366, 768),
    (1600, 900), (1920, 1080), (1920, 1200), (2560, 1440), (3440, 1440),
    (3840, 2160), (5120, 1440), (1080, 1920),
)
GROUPS = (
    ("杀戮时间到了", "缩小射线", "魔法飞弹"),
    ("秘术冲拳", "超负荷", "台风"),
    ("泰坦的坚决", "尖端发明家", "回归基本功"),
)
NAMES = [name for group in GROUPS for name in group]
MODES = ("--fixture-screen-review", "--fixture-screen-shop",
         "--fixture-screen-buttons", "--fixture-shop-fast")


def encoded(image):
    data = BytesIO()
    image.save(data, "PNG", compress_level=1)
    return base64.b64encode(data.getvalue())


class Fixture(Scanner):
    """只向桥传整幅图及同帧复读请求，禁止进入 Scanner 的原生采集模式。"""

    def __init__(self, stack, exe, mode):
        super().__init__()
        if mode not in MODES:
            raise ValueError(mode)
        self.child = stack.enter_context(subprocess.Popen(
            [str(exe), mode], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ))
        stack.callback(self.child.stdin.close)

    def send(self, data):
        self.child.stdin.write(data + b"\n")
        self.child.stdin.flush()
        line = self.child.stdout.readline()
        if not line:
            raise RuntimeError("离线 OCR 进程提前退出")
        result = line.decode("utf-8").rstrip("\r\n")
        if result.startswith("!"):
            raise RuntimeError(result)
        return result

    def _read(self, command):
        if command != b"done" and not command.startswith((b"retry ", b"titles ", b"four")):
            raise ValueError("仅允许同帧复读")
        return self.send(command)


class Scene:
    def __init__(self, width, height):
        self.size = width, height
        self.basis = min(height, width * 100 // 118)
        self.top = (height - self.basis) // 2
        self.center = width / 2

    def text(self, image, words, offsets, y, reference_px):
        font_path = Path(os.environ["WINDIR"]) / "Fonts" / "msyhbd.ttc"
        font_px = round(reference_px * self.basis / 2160)
        font = ImageFont.truetype(str(font_path), font_px)
        draw = ImageDraw.Draw(image)
        for name, dx in zip(words, offsets):
            pos = round(self.center + dx * self.basis / 2160), self.top + round(y * self.basis)
            draw.text(pos, name, font=font, anchor="mm", fill="#efe5cd")
        return font_px

    def cards(self, reader):
        cases = []
        for ref in (36, 40):
            for words in GROUPS:
                image = Image.new("RGB", self.size, "#05161c")
                size = self.text(image, words, (-736, 0, 736), .414, ref)
                reader._choices(reader.send(encoded(image)), NAMES)
                slots = reader.choice_slots
                correct = sum(hit == expected for hit, expected in zip(slots, words))
                missed = slots.count("")
                cases.append(dict(font_px=size, expected=words, detected=slots, matched=correct,
                                  missed=missed, wrong=len(words)-correct-missed))
        return cases

    def shop(self, opened):
        image = Image.new("RGB", self.size, "#4e5764")
        draw = ImageDraw.Draw(image)

        def band(x1, x2, y1, y2, color):
            draw.rectangle((round(self.center + x1*self.basis), self.top + round(y1*self.basis),
                            round(self.center + x2*self.basis), self.top + round(y2*self.basis)), fill=color)

        band(-.58, .58, .25, .39, "#87919e")
        if opened:
            band(-.575, .575, .162, .82, "#071c2a")
            band(-.575, .575, .162, .164, "#987439")
            band(-.34, -.19, .209, .211, "#19bacc")
            band(-.48, .05, .226, .228, "#806f55")
            self.text(image, ("推荐", "所有物品", "配装方案", "可合成为"),
                      (-944, -569, -213, 601), .187, 34)
            self.text(image, ("出售", "撤销", "购买"), (-790, -430, 620), .77, 34)
        return encoded(image)

    def measure(self, reader, shop, buttons, fast):
        cases = self.cards(reader)
        opened = self.shop(True)
        states = [fast.send(opened), fast.send(self.shop(False)),
                  fast.send(encoded(Image.new("RGB", self.size, "black")))]
        header, check_bottom = _shop_header(shop.send(opened))
        bottom = _shop_buttons(buttons.send(opened))
        return dict(
            size=self.size, layout_height=self.basis, cases=cases,
            exact_groups=sum(c["matched"] == 3 for c in cases),
            matched=sum(c["matched"] for c in cases), missed=sum(c["missed"] for c in cases),
            wrong=sum(c["wrong"] for c in cases), shop_open_closed_black=states,
            shop_fast_ok=states == ["1", "0", "-"], shop_header=header, shop_buttons=bottom,
            shop_ocr_open=header or (check_bottom and bottom),
        )


def run():
    if os.name != "nt":
        raise SystemExit("仅支持带中文识别语言包的 Windows")
    exe = _compile()
    results = []
    with ExitStack() as stack:
        readers = [Fixture(stack, exe, mode) for mode in MODES]
        for w, h in SIZES:
            row = Scene(w, h).measure(*readers)
            results.append(row)
            print(f"{w}×{h}  三项齐全 {row['exact_groups']}/6  正确 {row['matched']}/18  "
                  f"漏读 {row['missed']}  错词 {row['wrong']}  "
                  f"框线 {row['shop_fast_ok']}  页签 {row['shop_header']}  按钮 {row['shop_buttons']}",
                  flush=True)
    counts = {k: sum(row[k] for row in results) for k in
              ("matched", "missed", "wrong", "exact_groups", "shop_fast_ok", "shop_ocr_open")}
    report = dict(synthetic=True, full_frame=True, bridge=exe.name, modes=MODES,
                  scope=__doc__, names=NAMES, summary=counts, results=results)
    target = ROOT / "previews" / "ocr-resolution.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(target, counts)
    # 低分辨率的漏读单独计数。错词或框线误判视为回归。
    return int(counts["wrong"] != 0 or counts["shop_fast_ok"] != len(results))


if __name__ == "__main__":
    raise SystemExit(run())
