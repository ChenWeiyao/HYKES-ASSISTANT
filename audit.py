"""Local acceptance evidence for one real Mayhem match at a time.

The JSONL trail stores changes and 15-second heartbeats. latest.json is an
atomic summary. Never serialize raw client objects, overlay text or OCR input.
"""
from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from guide import aug_key
from crit_plan import panel_crit
from league import MAYHEM_QUEUES


PLAY = {"ChampSelect", "GameStart", "InProgress", "Reconnect"}
ENDING = {"WaitingForStats", "PreEndOfGame", "EndOfGame"}
HEARTBEAT = 15
MAX_GAP = 3 * HEARTBEAT
PROMPTS = ("select", "level", "shop", "augment", "stats")
SHOP_TRIGGERS = ("ocr", "death", "opening", "purchase")


def _hidden_view():
    return {"kind": "other", "visible": False, "prompt": ""}


def _number(value, limit=1000000):
    if type(value) in (int, float) and 0 <= value <= limit:
        return int(value)
    return None


def _ids(seq, limit):
    return [n for x in seq if (n := _number(x, limit))] if isinstance(seq, (tuple, list)) else []


def _sources(sources):
    out = {}
    for key in ("aramkit", "opgg", "haidou", "hexdata", "dictionary"):
        if key in sources:
            label = str(sources[key])
            safe = re.fullmatch(r"(在线|缓存|快照|更新失败|无明细|加载中|同步中|等待|未加载|HTTP [1-5]\d\d)"
                                r"( · (缓存|快照))?", label)
            out[key] = label if safe else "未知"
    return out


def _overlay(view, choices):
    """Keep numeric evidence and card positions, not arbitrary strings."""
    # A recommendation can be ready in the background while the user has
    # muted the window or the prompt gate is still waiting for an event.
    prompt = view.get("prompt")
    kind = view.get("kind")
    if "prompt" in view or "visible" in view:
        if prompt not in PROMPTS or view.get("visible") is not True:
            return _hidden_view(), None
    elif kind not in ("live", "heroes"):
        return _hidden_view(), None
    out = {"kind": kind if kind in ("live", "heroes") else "other",
           "warn": bool(view.get("warn")), "choice": bool(view.get("choice"))}
    if prompt in PROMPTS:
        out.update(visible=True, prompt=prompt)
    if prompt == "augment" and view.get("reroll"):
        out["reroll"] = True
    if prompt == "augment" and view.get("variant_rows"):
        out["variant_pending"] = True
    if prompt == "shop":
        if view.get("component"):
            out["component"] = True
        if target := _number(view.get("target_id"), 999999):
            out["target_id"] = target
    if prompt == "select" and view.get("summoners"):
        out["summoners"] = True
    rows = []
    for row in view.get("rows") or ():
        if isinstance(row, dict) and (cid := _number(row.get("id"), 999)):
            rate = row.get("win")
            rows.append([cid, round(rate, 2) if _number(rate, 100) is not None else None])
    if rows:
        out["champions_win_pct"] = rows
    visible = []
    positions = {aug_key(name): idx for idx, name in enumerate(choices, 1)}
    for line in view.get("lines") or ():
        if not isinstance(line, (list, tuple)) or len(line) < 3:
            continue
        left, middle, right = map(str, line[:3])
        key = str(line[3]) if len(line) >= 4 else ""
        position = positions.get(aug_key(left))
        if prompt == "stats":
            visible.append(["stat", len(visible) + 1])
        elif prompt=="augment" and len(visible)==view.get("variant_slot"):
            visible.append(["variant",len(visible)+1])
        elif position:
            if view.get("variant_slot") in (0,1,2) and position>view["variant_slot"]:
                position += 1
            visible.append(["card", position])
        elif any(k in left for k in ("技能", "升级", "加点", "主升", "可加")):
            point = re.search("可加\\s*([QWER])", left)
            visible.append(["skill", "".join(re.findall("[QWER]", middle + right))[:8],
                            point[1] if point else ""])
        elif left in ("热门", "海克斯", "强化") or key in ("aug", "augments", "augment"):
            visible.append(["augment", bool(middle)])
        elif any(k in left for k in ("成装", "单件", "装备", "出装", "备选", "下一件", "路线", "首件")):
            visible.append(["item", bool(middle)])
        else:
            visible.append(["other", bool(middle)])
    if visible:
        out["rows"] = visible
    # Compare in RAM only. A clock in a title or footer must not force a write
    # every second. Personal tags in selection rows never enter the evidence.
    signature = re.sub(r"\b\d+:\d\d\b|\d+\s*金币", "", str([out, view.get("lines"), view.get("title"),
                                                            view.get("state"), view.get("footer")]))
    return out, signature


class Audit:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.active = False
        self.latest = {}
        self.error = False

    def _start(self, now, stamp):
        self.active = True
        self.path = self.root / stamp.strftime("%Y%m%d-%H%M%S-%f.jsonl")
        self.started = self.beat = now
        self.last_tick = self.first_tick = self.end_wait = None
        self.last = {}
        self.previous_view = self.previous_choices = None
        self.prompt = self.shop_trigger = ""
        self.tracks_prompts = False
        self.counts = Counter()
        self.warnings = []
        self.latest = {
            "schema": 1, "event_file": self.path.name, "started_at": stamp.isoformat(timespec="seconds"),
            "status": "recording", "complete": False, "selection": False, "end_of_game": False,
            "first_game_s": None, "last_game_s": None, "live_samples": 0,
            "live_wall_s": 0, "max_gap_s": 0, "counts": self.counts, "warnings": self.warnings,
            "scope": "complete 仅表示对局阶段覆盖。单项验收缺口见 feature_gaps。离线或回到大厅不能证明结算。未验证屏幕遮挡或建议效果。",
        }

    def _transition(self, state, view, sample, reasons):
        """Count visibility edges once, even if content refreshes every tick."""
        summary = sample.get("view", {})
        key = summary.get("prompt", "")
        if key != self.prompt:
            if self.prompt:
                reasons.append(f"prompt_{self.prompt}_hide")
            if key:
                reasons.append(f"prompt_{key}_show")
            if not key:
                sample["view"] = _hidden_view()
                self.previous_view = None
            reasons.append("prompt_switch" if key and self.prompt else "visibility_change")
        self.prompt = key

        trigger = ""
        if key == "shop":
            # Prefer the gate's actual reason, including extended purchase
            # windows. A raw OCR hit may arrive during an opening/death hint.
            trigger = view.get("shop_trigger")
            if trigger not in SHOP_TRIGGERS:
                trigger = ("ocr" if state.get("shop_open") is True else
                           "death" if state.get("dead") is True else
                           "opening" if _number(state.get("time"), 30) is not None else "unknown")
            summary["shop_trigger"] = trigger
            if trigger != self.shop_trigger:
                reasons.append("shop_" + trigger)
        self.shop_trigger = trigger

    def _save(self, now, stamp, reasons, sample, status):
        s = self.latest
        self.counts.update(reasons)
        missing = []
        if not s["selection"]:
            missing.append("未记录选人")
        if s["first_game_s"] is None:
            missing.append("未取得实时对局数据")
        elif s["first_game_s"] > 30:
            missing.append("未记录开局前 30 秒")
        if not self.counts["heartbeat_live"] or s["live_wall_s"] < HEARTBEAT or (
                s["last_game_s"] or 0) <= (s["first_game_s"] or 0):
            missing.append("缺少持续推进的局内心跳")
        if s["max_gap_s"] > MAX_GAP:
            missing.append("局内数据有超过 45 秒的缺口")
        if "write_failed" in self.warnings:
            missing.append("验收记录曾写入失败")
        if not s["end_of_game"]:
            missing.append("未记录 EndOfGame 结算")
        gaps = [label for key, label in (
            ("selection_view", "未记录选人浮窗"), ("level_up", "未观察到升级"),
            ("items", "未观察到装备变更"), ("skills", "未观察到技能变化"),
            ("skill_prompt", "未记录可加技能提示"), ("item_view", "未记录装备参考"),
            ("ocr", "未识别到海克斯卡片"), ("ocr_view", "未记录识别结果在浮窗中的匹配"),
            ("live_view_change", "未记录局内浮窗内容变化")) if not self.counts[key]]
        if self.tracks_prompts and not self.counts["shop_ocr"]:
            gaps.append("未记录商店文字识别触发的购物提示")
        at = stamp.isoformat(timespec="seconds")
        s.update(updated_at=at, status=status, complete=not missing, missing=missing,
                 feature_gaps=gaps, elapsed_s=int(now-self.started), last=sample)
        record = dict(at=at, elapsed_s=s["elapsed_s"], events=reasons, **sample)
        if status in ("ended", "incomplete"):
            record.update(status=status, complete=s["complete"], missing=missing, feature_gaps=gaps)
            self.active = False
        try:
            self.root.mkdir(exist_ok=True, parents=True)
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
            temp = self.root / "latest.tmp"
            temp.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(self.root / "latest.json")
            self.error = False
        except OSError:
            if not self.error:
                logging.warning("无法写入本机对局验收记录")
            if "write_failed" not in self.warnings:
                self.warnings.append("write_failed")
            self.error = True

    def update(self, state: dict, view: dict, sources: dict):
        if state.get("demo") or state.get("simulated") or state.get("replay"):
            return
        phase = state.get("phase")
        confirmed = state.get("mayhem") is True and phase in PLAY
        if not self.active and not confirmed:
            return
        now, stamp = time.monotonic(), datetime.now().astimezone()
        live = confirmed and state.get("live") is True
        clock = _number(state.get("time"), 86400) if live else None
        if self.active:
            last_game = self.latest["last_game_s"]
            restarted = (phase == "ChampSelect" and (last_game is not None or self.end_wait is not None))
            reset = clock is not None and last_game is not None and clock < last_game - 10
            if restarted or reset or (state.get("mayhem") is False and phase in PLAY):
                reasons = ["session_changed"]
                ending = self.last.copy()
                ending.pop("view", None)
                self._transition({}, {}, ending, reasons)
                self._save(now, stamp, reasons, ending, "incomplete")
                if not confirmed:
                    return
        if not self.active:
            self._start(now, stamp)
        s = self.latest
        reasons = []
        status = "recording"
        if phase not in PLAY | ENDING | {"Offline", "Lobby", "Matchmaking", "ReadyCheck"}:
            phase = "Other"
        sample = {"phase": phase, "live": live}
        self.tracks_prompts |= "prompt" in view or "visible" in view
        if self.last_tick is not None and self.last.get("phase") not in ENDING and not s.get("result_pending"):
            s["max_gap_s"] = max(s["max_gap_s"], round(now-self.last_tick, 1))
        if phase != self.last.get("phase"):
            reasons.append("phase")
        if confirmed:
            self.end_wait = None
            if state.get("queue") in MAYHEM_QUEUES:
                s["queue"] = state["queue"]
            if cid := _number(state.get("champion"), 999):
                s["champion"] = sample["champion"] = cid
                if self.last.get("champion") != cid:
                    reasons.append("champion")
            choices = tuple(x for x in state.get("choices") or [] if isinstance(x, str) and x)
            summary, signature = _overlay(view, choices)
            if live and summary.get("prompt") == "shop":
                crit = panel_crit(state)
                if crit is not None:
                    summary["crit_pct"] = crit
                    signature = (signature, crit)
            sample.update(view=summary, sources=_sources(sources))
            if not self.last or sample["sources"] != self.last.get("sources"):
                reasons.append("sources")
                if any(label.startswith(("HTTP", "更新失败")) for label in sample["sources"].values()):
                    reasons.append("source_error")
            if signature is not None and signature != self.previous_view:
                reasons.append("view")
                if live and self.last.get("live") and summary["kind"] == "live":
                    reasons.append("live_view_change")
                if phase == "ChampSelect" and summary.get("champions_win_pct"):
                    reasons.append("selection_view")
                if live:
                    rows = summary.get("rows", [])
                    for key in ("item", "skill", "augment"):
                        if any(row[0] == key and row[1] for row in rows):
                            reasons.append(key + "_view")
                    if any(row[0] == "skill" and row[2] for row in rows):
                        reasons.append("skill_prompt")
            self.previous_view = signature
            if phase == "ChampSelect":
                s["selection"] = True
                sample["candidates"] = _ids(state.get("candidates"), 999)
                if sample["candidates"] != self.last.get("candidates"):
                    reasons.append("candidates")
            if live and clock is not None:
                if self.first_tick is None:
                    self.first_tick = self.beat = self.last_tick = now
                    s["first_game_s"] = clock
                    reasons.append("live_start")
                if s["last_game_s"] is not None:
                    s["max_gap_s"] = max(s["max_gap_s"], clock-s["last_game_s"])
                if clock != s["last_game_s"]:
                    self.last_tick = now
                s["last_game_s"] = sample["game_s"] = clock
                s["live_wall_s"] = int(now-self.first_tick)
                s["live_samples"] += 1
                sample.update(level=_number(state.get("level"), 99), items=_ids(state.get("items"), 999999),
                              skills={k: _number(v, 20) for k, v in (state.get("skills") or {}).items()
                                      if k in ("Q", "W", "E", "R")}, dead=bool(state.get("dead")))
                if self.last.get("live"):
                    if (sample["level"] or 0) > (self.last.get("level") or 0):
                        reasons.append("level_up")
                    for key in ("items", "skills", "dead"):
                        if sample[key] != self.last.get(key):
                            reasons.append(key)
                if choices:
                    sample.update(choice_count=len(choices), ocr=bool(state.get("ocr")),
                                  manual=bool(state.get("manual")))
                    if choices != self.previous_choices or sample["ocr"] != self.last.get("ocr"):
                        reasons.append("ocr" if sample["ocr"] else "choices")
                    if sample["ocr"] and ("view" in reasons or "ocr" in reasons) and any(
                            row[0] == "card" for row in summary.get("rows", [])):
                        reasons.append("ocr_view")
                self.previous_choices = choices
            elif phase == "InProgress" and self.last.get("live"):
                reasons.append("live_lost")
        elif phase in ENDING:
            status = "waiting_for_result"
            s["result_pending"] = phase != "EndOfGame"
            if phase == "EndOfGame":
                s["end_of_game"] = True
                status = "ended"
                reasons.append("settlement")
        else:
            if self.end_wait is None:
                self.end_wait = now
                reasons.append("interruption")
            status = "interrupted" if now - self.end_wait < MAX_GAP else "incomplete"
            if status == "incomplete":
                reasons.append("no_settlement")
        self._transition(state, view, sample, reasons)
        if now - self.beat >= HEARTBEAT:
            self.beat = now
            reasons.append("heartbeat_live" if live and clock is not None else "heartbeat")
        if state.get("notice") and not self.last.get("notice"):
            reasons.append("client_notice")
        if state.get("notice"):
            sample["notice"] = True
        if state.get("scan_error") or state.get("ocr_error"):
            sample["ocr_error"] = True
            if not self.last.get("ocr_error"):
                reasons.append("ocr_error")
        for reason in ("client_notice", "live_lost", "interruption", "source_error", "ocr_error"):
            if reason in reasons and reason not in self.warnings:
                self.warnings.append(reason)
        self.last = sample
        if reasons:
            self._save(now, stamp, reasons, sample, status)
