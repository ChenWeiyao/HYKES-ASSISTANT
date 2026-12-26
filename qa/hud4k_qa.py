"""Render a tagged 4K UI test from the local cache, without a desktop or game."""
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "0"
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QPoint, QRect, Qt
from PyQt5.QtGui import QColor, QFontDatabase, QImage, QPainter
from qt_runtime import QApplication

from guide import analyze, catalog_of, compatible, hero_rows, ranking, summoner_pair
from hud_view import make_view
from island import Island, font
from prompts import PromptGate
from stats import CACHE, LABELS, read

OUT = ROOT / "录像" / "4K-界面测试.mp4"
TITLE = "4K 界面测试 · 非实战录像"
CARDS = ["杀戮时间到了", "缩小射线", "魔法飞弹"]
WIDTH, HEIGHT, FPS = 3840, 2160, 30
# This computer's 4K primary display runs at 150% Windows scaling.
DPI = 144
GAP = round(14*DPI/96)
FRAME = QRect(0, 0, WIDTH, HEIGHT)
FLAGS = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS


def scenarios():
    selection = dict(phase="ChampSelect", mayhem=True, live=False, champion=145,
                     candidates=[145, 99, 14, 103, 22], recent={145: 5, 103: 2})
    start = dict(phase="InProgress", mayhem=True, live=True, champion=145,
                 time=0, level=3, skills=dict(Q=0, W=0, E=0, R=0), items=[],
                 allies=[16, 64, 89, 81], enemies=[1, 202, 14, 104, 201])
    cards = dict(start, time=14, choices=CARDS, ocr=True, items=[1052],
                 skills=dict(Q=1, W=1, E=1, R=0))
    upgrade = dict(cards, time=106, level=4, choices=[], ocr=False, augments=[CARDS[2]])
    spent = dict(upgrade, time=110, skills=dict(Q=1, W=2, E=1, R=0))
    shop = dict(spent, time=114, gold=2530, shop_open=True)
    closed = dict(shop, time=118, shop_open=False)
    combat = dict(closed, time=132, gold=2650)
    dead = dict(combat, time=168, gold=3110, dead=True)
    stats = dict(dead, time=950, level=18, shop_open=True,
                 items=[3031, 3036, 6672, 3153, 3085, 3094],
                 skills=dict(Q=5,W=5,E=5,R=3), combat=dict(attackDamage=370,critChance=100),
                 stat_cards=[dict(name="暴击几率", value=8, percent=True),
                             dict(name="攻击力", value=11), dict(name="技能急速", value=11)])
    # The third field is an assertion. Only PromptGate determines visibility.
    return [
        (2, "大厅 · 浮窗隐藏", "", dict(phase="Lobby")),
        (4, "选人 · 查看候选英雄", "select", selection),
        (2, "开局 · 浮窗隐藏", "", start),
        (5, "卡莎 · 海克斯三选一", "augment", cards),
        (3, "升级 · 出现加点提示", "level", upgrade),
        (2, "完成加点 · 浮窗隐藏", "", spent),
        (4, "打开商店 · 查看出装", "shop", shop),
        (2, "关闭商店 · 浮窗隐藏", "", closed),
        (2, "普通战斗 · 浮窗隐藏", "", combat),
        (4, "阵亡 · 避开伤害回放和控制条", "shop", dead),
        (4, "商店 · 满装备属性三选一", "stats", stats),
        (2, "选完属性并关店 · 浮窗隐藏", "", dict(stats, time=955, stat_cards=[], shop_open=False, dead=False)),
        (2, "对局结束 · 浮窗隐藏", "", dict(phase="EndOfGame", mayhem=True)),
    ]


def load_data():
    ranks = {s: read(CACHE / f"{s}-0.json", {}) for s in LABELS}
    patch, heroes = ranking(ranks)
    details = compatible({s: read(CACHE / f"{s}-145.json", {}) for s in LABELS}, patch)
    dictionary = read(CACHE / "dictionary-0.json")
    catalog = catalog_of(ranks["haidou"].get("catalog", []), dictionary["catalog"])
    items, meta = ({int(k): v for k, v in dictionary[key].items()} for key in ("items", "meta"))
    print(f"本机缓存 {patch}，{len(heroes)} 名英雄。", flush=True)
    return heroes, details, catalog, items, meta


def offscreen_island():
    assert QApplication.platformName() == "offscreen"
    fonts = Path(os.environ["WINDIR"]) / "Fonts"
    for name in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf", "seguisb.ttf"):
        if QFontDatabase.addApplicationFont(str(fonts / name)) < 0:
            raise RuntimeError(f"字体不可用 {name}")
    # Use the real widget's no-image fallback. No portraits or game art are drawn.
    hub = SimpleNamespace(portraits={}, item_path=lambda _: None)
    widget = Island(SimpleNamespace(theme="dark", settings={"opacity": 65, "zoom": 100}, hub=hub))
    widget.setAttribute(Qt.WA_DontShowOnScreen)
    # Qt's offscreen desktop is 800×600. Pass the test geometry through the
    # widget's regular fallback screen so Island.follow does all positioning.
    assert QApplication.screenAt(FRAME.center()) is None
    widget.locate(SimpleNamespace(geometry=lambda: FRAME, availableGeometry=lambda: FRAME,
                                  logicalDotsPerInch=lambda: DPI, name=lambda: "4K QA"))
    return widget


def scene_image(widget, view, index, count, label):
    frame = QImage(WIDTH, HEIGHT, QImage.Format_RGB32)
    frame.fill(QColor("#24394a"))
    painter = QPainter(frame)
    try:
        if view:
            widget.render_view(view)
            assert widget.follow(FRAME)
            rect = widget.geometry()
            assert FRAME.contains(rect) and widget.isHidden()
            dead = view.get("dead")
            kind = view["prompt"]
            if kind == "select":
                assert rect.topLeft() == QPoint(GAP, GAP)
            else:
                target = QRect(0, 0, round(HEIGHT * (.53 if dead else .32)), round(HEIGHT * .16))
                control = QRect(WIDTH//2-round(HEIGHT*.105), 0, 2*round(HEIGHT*.105), round(HEIGHT*.08))
                assert not rect.intersects(target) and not rect.intersects(control), (label, rect)
                if dead or kind in ("shop", "stats"):
                    assert rect.top() == GAP and target.right() < rect.left() < control.left(), (label, rect)
                else:
                    assert rect.left() == GAP and rect.top() > target.bottom(), (label, rect)
            if dead:
                # 实机录像中的阵亡回放、目标信息、控制条和打开的商店。
                for r in (QRect(0,0,480,680), QRect(480,0,620,220),
                          QRect(1700,0,440,160), QRect(330,480,2480,1500)):
                    assert not widget.geometry().intersects(r)
            widget.render(painter, QPoint(widget.x(), widget.y()))
        # The bottom strip is part of the test harness, outside the widget.
        painter.setRenderHint(QPainter.TextAntialiasing)
        painter.fillRect(120, 1932, 3600, 2, QColor("#496071"))
        painter.setFont(font(48, True))
        painter.setPen(QColor("#e7f8fb"))
        painter.drawText(QRect(120, 1960, 1540, 108), Qt.AlignLeft | Qt.AlignVCenter, TITLE)
        painter.setPen(QColor("#b2e2de"))
        painter.setFont(font(46))
        painter.drawText(QRect(1710, 1960, 2010, 108), Qt.AlignRight | Qt.AlignVCenter,
                         f"{index:02}/{count}     {label}")
    finally:
        painter.end()
    return frame


def encode(widget, scenes):
    heroes, details, catalog, items, meta = load_data()
    gate = PromptGate()
    OUT.parent.mkdir(exist_ok=True)
    # Each scenario is static. Feed one native 4K frame per second, then
    # duplicate frames in FFmpeg for 30 fps playback without resizing the UI.
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
           "-pixel_format", "bgra", "-video_size", f"{WIDTH}x{HEIGHT}", "-framerate", "1",
           "-i", "pipe:0", "-an", "-filter_threads", "2",
           "-vf", f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,fps={FPS}",
           "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "13", "-threads", "4",
           "-g", str(FPS*2), "-metadata", f"title={TITLE}", "-movflags", "+faststart", str(OUT)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, creationflags=FLAGS) as video:
        for i, (seconds, label, expected, state) in enumerate(scenes, 1):
            rows = hero_rows(heroes, state, state.get("candidates", []))
            guide = analyze(state, heroes, details, catalog, items, meta) if state.get("live") else {}
            if expected=="select":
                guide["summoners"]=summoner_pair(state,details,heroes.get(state.get("champion")))
            base = 100 + state.get("time", 0) if state.get("live") else i * 40
            for tick in range(seconds * 4):
                snapshot = dict(state, time=state["time"] + tick/4) if state.get("live") else state
                prompt = gate.update(snapshot, guide, base + tick/4)
                assert prompt == expected, (label, tick, prompt, expected)
                if prompt == "shop":
                    assert gate.shop_trigger == ("death" if state.get("dead") else "ocr")
            view = make_view(state, rows, guide, prompt)
            assert view.get("prompt", "") == expected
            if prompt=="select":
                assert view["summoners"]["champion"]==state["champion"]
            if prompt == "augment":
                assert view["aligned"] and [line[0] for line in view["lines"]] == CARDS
                assert all(line[2].endswith("%") and line[4].endswith("%") for line in view["lines"])
            if prompt == "level":
                assert view["skill"] == "W"
            if prompt == "stats":
                assert view["best"] == 1 and len(view["lines"]) == 3
                assert view["lines"][0][1] == "暴击已满"
                assert "胜率" not in str(view)
            frame = scene_image(widget, view, i, len(scenes), label)
            print(f"{i:02}  {label}    {widget.geometry().getRect() if view else 'hidden'}", flush=True)
            data = frame.constBits().asstring(frame.sizeInBytes())
            for _ in range(seconds):
                video.stdin.write(data)
        video.stdin.close()
        if video.wait():
            raise RuntimeError("FFmpeg 编码失败")


def verify(scenes):
    probe = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "stream=width,height,codec_name,"
         "r_frame_rate,nb_frames,duration:format_tags=title", "-of", "json", str(OUT)],
        creationflags=FLAGS)
    info = json.loads(probe)
    print(info, flush=True)
    stream, = info["streams"]
    assert (stream["width"], stream["height"]) == (WIDTH, HEIGHT)
    assert stream["codec_name"] == "h264" and stream["r_frame_rate"] == f"{FPS}/1"
    assert int(stream["nb_frames"]) == FPS * sum(s[0] for s in scenes)
    assert info["format"]["tags"]["title"] == TITLE
    # Decode the middle frame of each stage and inspect all four HUD positions.
    # The flat background is uniform enough for this to catch stale overlays.
    offset, samples = 0, []
    for duration, *_ in scenes:
        samples.append(f"eq(n,{(offset + duration / 2) * FPS:.0f})")
        offset += duration
    filters = f"select='{'+'.join(samples)}',scale=960:540:flags=area,format=gray"
    raw = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-threads", "3", "-i", str(OUT), "-vf", filters,
         "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1"], creationflags=FLAGS)
    assert len(raw) == len(scenes) * 960 * 540
    for i, (_, label, expected, state) in enumerate(scenes):
        sample = raw[i*960*540:(i+1)*960*540]
        check_frame(sample, label, expected, state)
    print(f"抽帧通过，共 {len(scenes)} 个场景。{OUT}", flush=True)


def check_frame(sample, label, expected, state):
    """Inspect a 960×540 grayscale frame, with coordinates at a quarter of 4K."""
    def contrast(x, y, w, h):
        area = b"".join(sample[r*960+x:r*960+x+w] for r in range(y, y+h))
        return max(area) - min(area)
    dead = bool(state.get("dead"))
    if expected == "select":
        assert contrast(0, 0, 135, 85) > 80, label
    else:
        assert contrast(0, 0, 286 if dead else 172, 86) < 30, (label, "目标栏")
        if dead:
            assert contrast(0, 0, 121, 170) < 30, (label, "阵亡回放")
        below = contrast(0, 88, 135, 65) > 80
        assert below == (not dead and expected in ("level", "augment")), label
    shopping = contrast(177, 0, 105, 84) > 80
    beside = contrast(291, 0, 123, 84) > 80
    assert shopping == (not dead and expected in ("shop", "stats")), label
    assert beside == bool(expected and dead), label
    assert contrast(424, 0, 112, 43) < 30, (label, "控制条")
    assert contrast(25, 487, 380, 36) > 120, "测试标识缺失"


if __name__ == "__main__":
    app = QApplication(["hud4k_qa"])
    cases = scenarios()
    encode(offscreen_island(), cases)
    verify(cases)
