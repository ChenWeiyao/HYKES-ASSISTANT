"""Windows 中文 OCR 贴纸遮挡回归。仅处理合成图，无需游戏或网络。

python -B -Xutf8 qa/ocr_sticker.py [--strict] [--samples]
完整画面通过 C# 取样、Windows OCR、同帧复读和 Python 卡位匹配。
合成的几何贴纸不代表实战特效、字体或所有遮挡形状。
"""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

from ocr_resolution import Fixture, NAMES, ROOT, Scene, _compile, encoded


OUT = ROOT / "scratch" / "ocr-sticker"
SIZES = ((3840, 2160), (1920, 1080))
OFFSETS = (-736, 0, 736)
TARGET = "俯冲轰炸"
OTHERS = ("缩小射线", "魔法飞弹")
BODY = {
    TARGET: ("在你阵亡时爆炸，对附近的敌人们造成", "目标20%最大生命值的真实伤害。"),
    OTHERS[0]: ("你的攻击会对敌人造成持续3秒的", "15%伤害削减效果。"),
    OTHERS[1]: ("造成技能伤害会对命中的每个敌人", "发射3个飞弹，基于飞行距离，每个", "造成至多1%最大生命值的真实伤害。"),
}
CASES = ("清晰", "紧邻", "遮一字", "只留正文", "无证据")


def vocabulary(path):
    # 可选用当版完整词库以检验正文撞词。合成标题与正文固定，便于跨补丁复现。
    names = dict.fromkeys(NAMES, "")
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        catalog = data["catalog"]
        if data.get("version") and data.get("mode") == "aram-mayhem":
            from patch_sync import mode_catalog
            ranks = {}
            for source in ("opgg", "haidou"):
                sibling = path.with_name(source+"-0.json")
                if sibling.is_file():
                    ranks[source] = json.loads(sibling.read_text(encoding="utf-8-sig"))
            catalog = mode_catalog(data, ranks, data["version"]).values()
        names.update((a["name"], a.get("description") or "") for a in catalog)
    for name, lines in BODY.items():
        if not names.get(name):
            names[name] = "".join(lines)
    names.setdefault("最终都市列车", "在你阵亡时，朝击杀你的敌人发动一辆列车。")
    return names


def scene_image(scene, words, slot, case):
    image = Image.new("RGB", scene.size, "#05161c")
    draw = ImageDraw.Draw(image)
    scale = scene.basis / 2160

    def at(x, y):
        return round(scene.center + x * scale), scene.top + round(y * scale)

    font = ImageFont.truetype(str(Path(os.environ["WINDIR"]) / "Fonts/msyh.ttc"), round(26*scale))
    scene.text(image, words, OFFSETS, 888/2160, 40)
    for i, (dx, name) in enumerate(zip(OFFSETS, words)):
        if i == slot and case == "无证据":
            continue
        for line, text in enumerate(BODY[name]):
            draw.text(at(dx, 1026 + line*38), text, font=font, anchor="mm", fill="#d8d7d3")

    if case != "清晰":
        # 以 40px 标题最右端为锚点，遮挡最后一字或整个标题。
        right = OFFSETS[slot] + 20*len(words[slot])
        left = {"紧邻": right+8, "遮一字": right-40}.get(case, right-40*len(words[slot])-8)
        end = max(left+80, right+8)
        draw.rounded_rectangle([at(left, 844), at(end, 932)], radius=round(9*scale),
                               fill="#314469", outline="#ebb04b", width=round(4*scale))
        x = (left + end)/2
        draw.polygon([at(x, 857), at(x+23, 888), at(x, 919), at(x-23, 888)], fill="#63daec")
    return image


def measure(reader, names, size, case, slot, samples):
    words = list(OTHERS)
    words.insert(slot, TARGET)
    image = scene_image(Scene(*size), words, slot, case)
    if samples:
        image.save(OUT / f"{size[1]}p-{case}-{slot+1}.png", compress_level=1)
    if case == "无证据":
        words[slot] = ""
    raw = reader.send(encoded(image))
    reader._choices(raw, names)
    got = reader.choice_slots
    assert len(got) == len(words)
    missed = sum(bool(a) and not b for a,b in zip(words, got))
    wrong = sum(bool(b) and a != b for a,b in zip(words, got))
    return dict(size=size, case=case, slot=slot+1, expected=words, detected=got, missed=missed,
                wrong=wrong, correct=sum(bool(a) and a==b for a,b in zip(words, got)),
                blank_fill=case=="无证据" and bool(got[slot]), raw=raw)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=ROOT / ".cache" / "dictionary-0.json")
    parser.add_argument("--samples", action="store_true", help="在 scratch 下保留合成样本")
    parser.add_argument("--strict", action="store_true", help="任一卡位漏读也返回失败")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("需要 Windows 和中文识别语言包")
    OUT.mkdir(exist_ok=True, parents=True)
    names = vocabulary(args.catalog)
    rows = []
    with patch("stats.CACHE", OUT):
        exe = _compile()
    with ExitStack() as stack:
        reader = Fixture(stack, exe, "--fixture-screen-review")
        for size in SIZES:
            for case in CASES:
                group = [measure(reader, names, size, case, i, args.samples) for i in range(3)]
                rows.extend(group)
                count = sum(not (r["missed"] or r["wrong"]) for r in group)
                print(f"{size[1]}p {case} 全部符合 {count}/3", flush=True)
                for r in group:
                    if r["missed"] or r["wrong"]:
                        print(f"  卡位{r['slot']} {r['detected']} 漏读 {r['missed']} 错词 {r['wrong']}")
    summary = {key:sum(r[key] for r in rows) for key in ("correct", "missed", "wrong", "blank_fill")}
    report = dict(synthetic=True, vocabulary_size=len(names), bridge=exe.name, results=rows, summary=summary)
    target = OUT / "results.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(target, summary)
    return int(summary["wrong"] > 0 or (args.strict and summary["missed"] > 0))


if __name__ == "__main__":
    raise SystemExit(run())
