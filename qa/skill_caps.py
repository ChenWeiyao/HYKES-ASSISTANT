"""手动核对 Riot 版本数据，并在本机模拟逐级加点。正常运行助手不会请求此资源。"""
import argparse
import json
from pathlib import Path
import re
import sys

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from guide import skill_options
from prompts import PromptGate
from skill_rules import SPECIAL_CAPS, STANDARD_CAPS

# 独立给定开局技能，避免把待测规则的输出当成测试输入。
INITIAL = {350:"W", 43:"R", 60:"R", 76:"R", 126:"R", 221:"Q"}


def verify(cid, caps):
    state = dict(phase="InProgress", champion=cid, mayhem=True, live=True, time=200,
                 skills={key:int(INITIAL.get(cid) == key) for key in "QWER"})
    if cid == 523:
        state["skills"].update(Q=1, W=1, E=1)
    order = "RWE" if cid == 77 else "QWE"
    details = {"aramkit":{"skills":[{"order":list(order)}]}}
    gate = PromptGate()
    def tick(t):
        options = skill_options(details, {}, state)
        return gate.update(state, {"skills":options}, t), options[0]["next"]
    for level in range(1, 19):
        state["level"] = level
        if cid == 523:
            state["skills"]["R"] = sum(level >= n for n in (6, 11, 16))
        prompt, key = tick(level * 20)
        if cid == 523 or (cid == 221 and level == 1):
            assert (prompt, key) == ("", ""), (cid, level, prompt, key)
            continue
        assert prompt == "level" and key, (cid, level, state)
        state["skills"][key] += 1
        assert state["skills"][key] <= caps["QWER".index(key)], (cid, level, key)
        assert tick(level * 20 + 1) == ("", ""), (cid, level, state)
    if cid not in (77, 523):
        assert tuple(state["skills"].values()) == caps, (cid, state)


def check(version):
    if not version:
        versions = requests.get("https://ddragon.leagueoflegends.com/api/versions.json", timeout=10)
        versions.raise_for_status()
        version = versions.json()[0]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("无效的 Data Dragon 版本号")
    url = f"https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/championFull.json"
    response = requests.get(url, timeout=20)
    response.raise_for_status()
    data = response.json()
    assert data["version"] == version
    ranks = {int(row["key"]): tuple(s["maxrank"] for s in row["spells"]) for row in data["data"].values()}
    assert len(ranks) > 150
    exceptions = {cid:caps for cid,caps in ranks.items() if caps != STANDARD_CAPS}
    assert exceptions == SPECIAL_CAPS, ("请复核特殊英雄", exceptions)
    for cid, caps in ranks.items():
        verify(cid, caps)
    return dict(version=version, source=url, heroes=len(ranks), rank_exceptions=exceptions,
                simulated_levels=len(ranks)*18, status="passed",
                scope="只核对四个技能的等级上限，按预设开局、模拟点法逐级检查提示和收起。未实测各英雄局内接口。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = json.dumps(check(args.version), indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(result+"\n", encoding="utf8")
    print(result)
