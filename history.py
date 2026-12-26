"""De-identified, read-only LCU match history. Never a live acceptance run.

The CN timeline's per-minute frames contain level, gold and creep score. Its
kill/building events do not identify purchases, skill points or augment offers.
Empty containers listed in "missing" mean unavailable, never "not purchased".
Only the last snapshot may use equipment and augments from the result screen.
"""
from __future__ import annotations

import re
from collections import Counter

import league


def _matched(history):
    for game, me in league._games(history):
        if game.get("gameType") == "MATCHED_GAME" and game.get("endOfGameResult") == "GameComplete":
            yield game, me


def _optional(api, path, timeout):
    """A timeout on enrichment must not discard the matched summary."""
    try:
        return api.get(path, timeout=timeout)
    except OSError:
        return None


def _augment_names(api):
    return {league._num(row.get("id")): row["nameTRA"].strip()
            for row in league._rows(_optional(api, league.AUGMENTS, 1))
            if league._num(row.get("id")) and isinstance(row.get("nameTRA"), str) and row["nameTRA"].strip()}


def load_records() -> list[dict]:
    """The user's completed Mayhem matches among the last 20, newest first.

    Uses only the local summary and name dictionary. The summary contains final
    inventory and selected augments, but no skill ranks or purchase sequence.
    """
    api = league._discover()
    if not api:
        return []
    try:
        if api.get(league.PHASE) not in ("None", "Lobby", "EndOfGame"):
            return []
        matches = list(_matched(api.get(league.HISTORY, timeout=3)))
        names = _augment_names(api) if matches else {}
        records = []
        for game, me in matches:
            stats = league._dict(me.get("stats"))
            if type(stats.get("win")) is not bool:
                continue
            final = league._last_snapshot(game, me, {}, names)
            version = re.match(r"\d+\.\d+", str(game.get("gameVersion") or ""))
            records.append({
                "champion": final["champion"], "items": final["items"], "augments": final["augments"],
                "win": stats["win"], "level": final["level"] or None, "duration": final["time"] or None,
                "early_surrender": stats.get("gameEndedInEarlySurrender") is True,
                **{k: stats[k] if type(stats.get(k)) is int else None for k in ("kills", "deaths", "assists")},
                "patch": version[0] if version else "",
            })
        return records
    finally:
        api.close()


def _events(frame, me, team):
    """Keep event times and involvement, without participant identifiers."""
    out = []
    for event in league._rows(frame.get("events")):
        kind = event.get("type")
        if kind not in ("CHAMPION_KILL", "BUILDING_KILL") or type(event.get("timestamp")) is not int:
            continue
        safe = {"timestamp_ms": event["timestamp"], "type": kind}
        if kind == "CHAMPION_KILL":
            if event.get("killerId") == me:
                safe["action"] = "kill"
            elif event.get("victimId") == me:
                safe["action"] = "death"
            elif isinstance(event.get("assistingParticipantIds"), list) and me in event["assistingParticipantIds"]:
                safe["action"] = "assist"
        elif event.get("teamId") in (100, 200):
            safe["building_side"] = "ally" if event["teamId"] == team else "enemy"
        out.append(safe)
    return out


def _same_match(game, me, detail):
    """Never attach a different match's teams or items to the summary."""
    if (not league._num(game.get("gameId")) or detail.get("gameId") != game.get("gameId")
            or detail.get("endOfGameResult") != "GameComplete"):
        return False
    players = league._rows(detail.get("participants"))
    ids = {league._num(p.get("participantId")) for p in players}
    if len(players) != 10 or len(ids) != 10 or not all(ids):
        return False
    if sum(p.get("teamId") == 100 for p in players) != 5 or sum(p.get("teamId") == 200 for p in players) != 5:
        return False
    return any(p.get("participantId") == me.get("participantId") and p.get("teamId") == me.get("teamId")
               and p.get("championId") == me.get("championId") for p in players)


def _timeline(game, me, detail, history, names):
    """Reject incomplete timelines and sessions without the local player."""
    duration = league._num(game.get("gameDuration"))
    pid, team = me.get("participantId"), me.get("teamId")
    if not duration or not pid or team not in (100, 200) or not _same_match(game, me, detail):
        return []
    if history.get("gameId", game["gameId"]) != game["gameId"]:
        return []
    roster = league._rows(detail.get("participantIdentities"))
    accounts = [league._dict(p.get("player")).get("puuid") for p in roster]
    # A matched lobby with ten distinct accounts can be checked locally.
    # It cannot establish who actually controlled those accounts.
    if len(accounts) != 10 or not all(isinstance(a, str) and a for a in accounts) or len(set(accounts)) != 10:
        return []
    final = league._last_snapshot(game, me, detail, names)
    if len(final["allies"]) != 4 or len(final["enemies"]) != 5:
        return []
    stats = league._dict(me.get("stats"))
    version = re.match(r"\d+\.\d+", str(game.get("gameVersion") or ""))
    frames = league._rows(history.get("frames"))
    if len(frames) < 2 or frames[0].get("timestamp") != 0:
        return []
    result = []
    for frame in frames:
        ms = frame.get("timestamp")
        if type(ms) is not int or (result and not 0 < ms - result[-1]["timestamp_ms"] <= 65000):
            return []
        group = frame.get("participantFrames")
        rows = list(group.values()) if isinstance(group, dict) else group
        row = next((p for p in league._rows(rows) if p.get("participantId") == pid), {})
        if not league._num(row.get("level")):
            return []
        state = {
            "replay": True, "live": False, "phase": "InProgress", "mayhem": True,
            "source": "LCU_HISTORY", "queue": league._num(game.get("queueId")),
            "champion": final["champion"], "allies": final["allies"].copy(),
            "enemies": final["enemies"].copy(), "level": row["level"],
            "time": ms // 1000, "timestamp_ms": ms, "duration": duration,
            "items": [], "enemy_items": [], "skills": {}, "augments": [], "choices": [],
            "missing": ["items", "enemy_items", "skills", "augments", "choices"],
            "events": _events(frame, pid, team),
        }
        if version:
            state["patch"] = version[0]
        for field, key in (("currentGold", "gold"), ("totalGold", "total_gold"), ("minionsKilled", "cs")):
            if type(row.get(field)) is int:
                state[key] = row[field]
        result.append(state)
    end = result[-1]
    if abs(end["timestamp_ms"] - duration * 1000) > 1000:
        return []
    # Only expose intermediate KDA when the event stream independently sums
    # to all three official result counters. Missing events are not zeroes.
    kda = {"kill": "kills", "death": "deaths", "assist": "assists"}
    total = Counter(e.get("action") for frame in result for e in frame["events"])
    if all(total[kind] == stats.get(field) for kind, field in kda.items()):
        running = Counter()
        for frame in result:
            running.update(e.get("action") for e in frame["events"])
            frame.update({field: running[kind] for kind, field in kda.items()})
    _finish(end, final, stats)
    return result


def _finish(end, final, stats):
    end.update(phase="EndOfGame", result="GameComplete")
    for field in ("items", "enemy_items", "augments"):
        if final[field]:
            end[field] = final[field]
            end["missing"].remove(field)
    if isinstance(stats.get("win"), bool):
        end["win"] = stats["win"]
    for key in ("kills", "deaths", "assists", "totalDamageDealtToChampions", "totalDamageTaken"):
        if type(stats.get(key)) is int:
            end[key] = stats[key]


def _started_at(game):
    created = league._num(game.get("gameCreation"))
    seconds = created // 1000 if created >= 10**12 else created
    return seconds if seconds < 10**10 else 0


def _review_state(game, me, detail, names, frames):
    """A single settled match. Never interpolate a purchase or unselected card."""
    stats = league._dict(me.get("stats"))
    if frames:
        state = dict(frames[-1])
    else:
        final = league._last_snapshot(game, me, detail, names)
        state = dict(final, replay=True, live=False, mayhem=True, source="LCU_HISTORY",
                     queue=league._num(game.get("queueId")), duration=final["time"],
                     skills={}, choices=[], events=[],
                     missing=["items", "enemy_items", "skills", "augments", "choices"])
        _finish(state, final, stats)
    state["started_at"] = _started_at(game) or _started_at(detail)
    state["time"] = state["duration"]
    state["variant"] = league._game_variant(game)
    state["patch"] = league._patch(game.get("gameVersion")) or league._patch(detail.get("gameVersion"))
    for key in ("physicalDamageTaken", "magicalDamageTaken", "trueDamageTaken",
                "physicalDamageDealtToChampions", "magicDamageDealtToChampions", "trueDamageDealtToChampions"):
        if type(stats.get(key)) is int:
            state[key] = stats[key]
    for field, key in (("goldEarned", "total_gold"), ("totalMinionsKilled", "cs")):
        if type(stats.get(field)) is int:
            state[key] = stats[field]
    state["ally_builds"], state["enemy_builds"] = [], []
    for player in league._rows(detail.get("participants")):
        if player["participantId"] == me["participantId"] or not league._id(player.get("championId")):
            continue
        build = league._last_snapshot(game, player, {}, {})
        side = "ally_builds" if player["teamId"] == me["teamId"] else "enemy_builds"
        state[side].append({"champion": build["champion"], "items": build["items"]})
    return state


def load_review(started_at: int = 0) -> dict:
    """Review one completed Mayhem match. Only zero selects the newest by default.

    Use absolute start seconds instead of list indices: newly finished games can
    move every row between requests. A missing or ambiguous selection must fail.
    """
    matches = []

    def unavailable(reason):
        return {"state": {}, "frames": [], "matches": matches, "error": reason}

    api = league._discover()
    if not api:
        return unavailable("请先打开英雄联盟客户端并登录，再试一次。")
    try:
        phase = api.get(league.PHASE)
        if not phase:
            return unavailable("暂时无法连接英雄联盟客户端，请稍后重试。")
        if phase not in ("None", "Lobby", "EndOfGame"):
            return unavailable("请在对局结束并返回大厅后查看复盘。")
        history = api.get(league.HISTORY, timeout=3)
        rows = league._dict(history).get("games")
        if not isinstance(rows.get("games") if isinstance(rows, dict) else rows, list):
            return unavailable("暂时读不到对局记录，请等客户端战绩加载后重试。")
        records = sorted(_matched(history), key=lambda row: _started_at(row[0]), reverse=True)
        if not records:
            return unavailable("最近 20 场战绩中没有已完成的海克斯大乱斗匹配对局。")
        counts = Counter(_started_at(game) for game, _ in records)
        selectable = {}
        for game, me in records:
            when = _started_at(game)
            if not when or counts[when] != 1:
                continue
            selectable[when] = (game, me)
            win = league._dict(me.get("stats")).get("win")
            matches.append({"started_at": when, "champion": league._id(me["championId"]),
                            "win": win if type(win) is bool else None, "time": league._num(game.get("gameDuration"))})
        if type(started_at) is not int or (started_at and started_at not in selectable):
            return unavailable("无法在最近 20 场战绩中定位这局，请重新选择。")
        game, me = selectable[started_at] if started_at else records[0]
        key = league._num(game.get("gameId"))
        detail, timeline = {}, {}
        if key:
            data = league._dict(_optional(api, f"/lol-match-history/v1/games/{key}", 3))
            if _same_match(game, me, data):
                detail = data
                timeline = league._dict(_optional(api, f"/lol-match-history/v1/game-timelines/{key}", 2))
        names = _augment_names(api)
        frames = _timeline(game, me, detail, timeline, names) if timeline else []
        state = _review_state(game, me, detail, names, frames)
        return {"state": state, "frames": frames, "matches": matches, "error": ""}
    except OSError:
        return unavailable("读取战绩时连接中断，请稍后重试。")
    finally:
        api.close()


def load_timeline() -> list[dict]:
    """Most recent completed matchmade Mayhem game, or [] when not available.

    This function reads only the local API. It never starts the game, creates
    replay metadata, downloads video, or writes to the live report directory.
    """
    return load_review()["frames"]
