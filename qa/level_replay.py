"""回放脱敏对局日志中的等级与技能变化，只使用本地缓存，不连接游戏。"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from guide import compatible, ranking, skill_options
from hud_view import make_view
from prompts import PromptGate
from skill_rules import spent_skill_points
from stats import CACHE, LABELS, read


def replay(path):
    rows = [json.loads(row) for row in path.read_text(encoding="utf8").splitlines() if row.strip()]
    patch, heroes = ranking({key: read(CACHE / f"{key}-0.json", {}) for key in LABELS})
    cid = next(row["champion"] for row in rows if row.get("live") and row.get("champion"))
    details = compatible({key: read(CACHE / f"{key}-{cid}.json", {}) for key in LABELS}, patch)
    if not details:
        raise ValueError(f"本地没有 {patch} 版英雄 {cid} 的统计")
    gate = PromptGate()
    levels, recorded, simulated, spent = [], [], {}, []
    for row in rows:
        if not row.get("live") or row.get("champion") != cid or not row.get("skills"):
            continue
        level, ranks = row.get("level"), row["skills"]
        if not level or set(ranks) != set("QWER"):
            continue
        if "level_up" in row["events"]:
            levels.append(level)
        if "prompt_level_show" in row["events"]:
            recorded.append(level)
        # 日志仅保存已识别卡片的数量与商店提示来源。用占位对象还原遮挡优先级。
        state = dict(phase="InProgress", mayhem=True, live=True, champion=cid,
                     skills=ranks, level=level, time=row["game_s"],
                     items=row.get("items", []), dead=row.get("dead", False),
                     choices=bool(row.get("choice_count")),
                     shop_open=row.get("view", {}).get("shop_trigger") == "ocr")
        guide = dict(skills=skill_options(details, heroes[cid], state), paths=[{}], augments=[{}])
        prompt = gate.update(state, guide, row["elapsed_s"])
        if prompt == "level":
            view = make_view(state, [], guide, prompt)
            simulated.setdefault(level, dict(time=row["game_s"], key=view["skill"]))
        if "skills" in row["events"] and spent_skill_points(state) == level:
            assert prompt != "level", (level, ranks)
            spent.append(level)
    return dict(event_file=path.name, patch=patch, champion=cid, level_changes=levels,
                original_level_events=recorded, simulated_first_prompt=simulated,
                fully_spent_and_hidden=spent,
                scope="离线复算已记录帧，仅重放已知技能、卡片和商店事件，无法验证前台、实际延迟或未记录的短暂状态。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = json.dumps(replay(args.log), indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(result+"\n", encoding="utf8")
    print(result)
