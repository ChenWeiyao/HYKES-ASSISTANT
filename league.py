"""Read-only bridge between the local League clients and the overlay.

No remote hosts, replay files or persistent account data. Call poll() from one
worker thread. The LCU is an unsupported API, so treat every field as optional.
"""

from __future__ import annotations

import base64
import ctypes as ct
import http.client
import json
import os
import re
import ssl
import time
from collections import Counter
from pathlib import Path

import psutil


# CN /lol-game-queues/v1/queues lists the classic variant separately as KIWI_JADE.
STANDARD_QUEUES = frozenset({2400, 2401, 2410, 3240, 3270})
CLASSIC_QUEUES = frozenset({2450, 3280})
MAYHEM_QUEUES = STANDARD_QUEUES | CLASSIC_QUEUES
LIVE_PHASES = {"InProgress", "GameStart", "Reconnect", "WaitingForStats"}
_PLAYING = LIVE_PHASES - {"WaitingForStats"}
_CONTINUITY_TIMEOUT = 45  # Match the audit interruption window, not total time spent without LCU.
PHASE = "/lol-gameflow/v1/gameflow-phase"
GAME_VERSION = "/lol-patch/v1/game-version"
SESSION = "/lol-gameflow/v1/session"
LOBBY = "/lol-lobby/v2/lobby"
SELECT = "/lol-champ-select/v1/session"
CARDS = "/lol-lobby-team-builder/champ-select/v1/subset-champion-list"
GRID = "/lol-champ-select/v1/all-grid-champions"
PICKABLE = "/lol-champ-select/v1/pickable-champion-ids"
MASTERY = "/lol-champion-mastery/v1/local-player/champion-mastery"
HISTORY = "/lol-match-history/v1/products/lol/current-summoner/matches?begIndex=0&endIndex=19"
CHAMPIONS = "/lol-game-data/assets/v1/champion-summary.json"
AUGMENTS = "/lol-game-data/assets/v1/cherry-augments.json"
LIVE = "/liveclientdata/allgamedata"


def _patch(value):
    """Normalize numeric Windows product versions and the LCU's build+branch string."""
    if not isinstance(value, str):
        return ""
    found = re.fullmatch(r"([1-9][0-9]?)\.([0-9]{1,2})(?:\.[0-9]{1,10}){0,2}"
                         r"(?:[+-][A-Za-z0-9._-]+)?", value.strip())
    return f"{found[1]}.{int(found[2])}" if found else ""


def _product_patch(path):
    """Read VS_FIXEDFILEINFO.dwProductVersionMS from a local game executable."""
    if os.name != "nt":
        return ""
    from ctypes.wintypes import BOOL, DWORD, LPCWSTR, UINT

    try:
        lib = ct.WinDLL("version")
        lib.GetFileVersionInfoSizeW.argtypes = [LPCWSTR, ct.POINTER(DWORD)]
        lib.GetFileVersionInfoSizeW.restype = DWORD
        lib.GetFileVersionInfoW.argtypes = [LPCWSTR, DWORD, DWORD, ct.c_void_p]
        lib.GetFileVersionInfoW.restype = BOOL
        lib.VerQueryValueW.argtypes = [ct.c_void_p, LPCWSTR, ct.POINTER(ct.c_void_p), ct.POINTER(UINT)]
        lib.VerQueryValueW.restype = BOOL
        size = lib.GetFileVersionInfoSizeW(str(path), None)
        if not 0 < size <= 4 * 1024 * 1024:
            return ""
        info = ct.create_string_buffer(size)
        pointer, length = ct.c_void_p(), UINT()
        if (not lib.GetFileVersionInfoW(str(path), 0, size, info)
                or not lib.VerQueryValueW(info, "\\", ct.byref(pointer), ct.byref(length))
                or not pointer.value or length.value < 13 * ct.sizeof(DWORD)):
            return ""
        fields = ct.cast(pointer, ct.POINTER(DWORD))
        if fields[0] == 0xFEEF04BD:
            version = fields[4]
            return _patch(f"{version >> 16}.{version & 0xffff}")
    except (OSError, ValueError):
        pass
    return ""


def _command_line(pid):
    """Query OS command-line metadata only, including for elevated WeGame.

    Request PROCESS_QUERY_LIMITED_INFORMATION, never a PROCESS_VM_READ handle.
    """
    from ctypes.wintypes import BOOL, DWORD, HANDLE, WORD

    class UnicodeString(ct.Structure):
        _fields_ = [("length", WORD), ("capacity", WORD), ("buffer", ct.c_void_p)]

    kernel = ct.WinDLL("kernel32")
    kernel.OpenProcess.argtypes = [DWORD, BOOL, DWORD]
    kernel.OpenProcess.restype = HANDLE
    kernel.CloseHandle.argtypes = [HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    try:
        query = ct.WinDLL("ntdll").NtQueryInformationProcess
        query.argtypes = [HANDLE, DWORD, ct.c_void_p, DWORD, ct.POINTER(DWORD)]
        query.restype = ct.c_long
        size = DWORD()
        query(handle, 60, None, 0, ct.byref(size))  # ProcessCommandLineInformation
        if not (ct.sizeof(UnicodeString) < size.value <= 131072):
            return ""
        buf = ct.create_string_buffer(size.value)
        if query(handle, 60, buf, len(buf), ct.byref(size)):
            return ""
        value = UnicodeString.from_buffer(buf)
        if value.buffer and ct.addressof(buf) <= value.buffer <= ct.addressof(buf) + len(buf) - value.length:
            return ct.wstring_at(value.buffer, value.length // 2)
        return ""
    finally:
        kernel.CloseHandle(handle)


def _discover():
    if os.name != "nt":
        return None
    for proc in psutil.process_iter(["name"]):
        if (proc.info.get("name") or "").lower() != "leagueclientux.exe":
            continue
        try:
            cmd = _command_line(proc.pid)
            port = re.search(r'--app-port=(\d+)\b', cmd)
            key = re.search(r'--remoting-auth-token=([^"\s]+)', cmd)
            try:
                directory = Path(proc.exe()).parent
            except (psutil.Error, OSError):
                directory = None
            if port and key and 0 < int(port[1]) <= 65535:
                return _LocalAPI(int(port[1]), key[1], directory)
            # Some distributions only publish this in the client's lockfile.
            if not directory:
                continue
            path = directory / "lockfile"
            parts = path.read_text(encoding="utf-8").strip().split(":")
            if len(parts) == 5 and parts[4] == "https" and parts[3] and 0 < int(parts[2]) <= 65535:
                return _LocalAPI(int(parts[2]), parts[3], directory)
        except (psutil.Error, OSError, ValueError):
            continue
    return None


class _LocalAPI:
    """Loopback-only HTTPS. Riot uses a self-signed certificate.

    http.client ignores system proxies and does not follow redirects. Separate
    connections ensure the LCU credential never goes to the game API.
    """
    def __init__(self, port, key=None, directory=None):
        self.directory = directory
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        self.conn = http.client.HTTPSConnection("127.0.0.1", port, context=context)
        self.headers = {}
        if key:
            encoded = base64.b64encode(f"riot:{key}".encode()).decode("ascii")
            self.headers["Authorization"] = "Basic " + encoded

    def get(self, path, timeout=0.55):
        try:
            self.conn.timeout = timeout
            if self.conn.sock is not None:
                self.conn.sock.settimeout(timeout)
            self.conn.request("GET", path, headers=self.headers)
            response = self.conn.getresponse()
            data = response.read(4 * 1024 * 1024 + 1)
            if len(data) > 4 * 1024 * 1024:
                self.close()
            elif response.status == 200:
                return json.loads(data)
        except (http.client.HTTPException, OSError, ValueError):
            self.close()
        return None

    def close(self):
        self.conn.close()

    def installed_patch(self):
        if self.directory:
            # CN stores LeagueClientUx in a subdirectory. Other clients use the root.
            for root in (self.directory, self.directory.parent):
                patch = _product_patch(root / "Game" / "League of Legends.exe")
                if patch:
                    return patch
        elif not self.headers and os.name == "nt":
            # Game-only cold start, without a usable LCU.
            for proc in psutil.process_iter(["name"]):
                if (proc.info.get("name") or "").casefold() == "league of legends.exe":
                    try:
                        return _product_patch(proc.exe())
                    except (OSError, psutil.Error):
                        continue
        return ""


def _num(value):
    try:
        return max(int(value), 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def _id(value):
    key = _num(value)
    return key - 60000 if 60000 < key < 61000 else key  # KIWI_JADE


def _mayhem_variant(queue, mode):
    # A generic ARAM value in Live Client Data must not override an explicit queue.
    mode = str(mode).upper()
    if queue in CLASSIC_QUEUES or mode == "KIWI_JADE":
        return "classic"
    if queue in STANDARD_QUEUES or mode in ("KIWI", "ARAM_MAYHEM"):
        return "standard"
    return ""


def _match_mode(previous, current):
    # The live feed can omit the variant suffix reported at champion selection.
    if str(previous).upper() == "KIWI_JADE" and str(current).upper() in ("KIWI", "ARAM", "ARAM_MAYHEM"):
        return previous
    return current or previous


def _mayhem(queue, mode):
    if _mayhem_variant(queue, mode):
        return True
    return False if queue or mode else None


def _rows(rows):
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _dict(value):
    return value if isinstance(value, dict) else {}


def _games(data):
    """Completed Mayhem games in the account's 20 latest matches, newest first."""
    games = _dict(data).get("games")
    if isinstance(games, dict):
        games = games.get("games")
    for game in sorted(_rows(games)[:20], key=lambda g: _num(g.get("gameCreation")), reverse=True):
        if not _mayhem(_num(game.get("queueId")), game.get("gameMode")):
            continue
        if game.get("endOfGameResult") not in (None, "", "GameComplete"):
            continue
        players = _rows(game.get("participants"))
        # The current-summoner endpoint normally returns just the user.
        # Never assign an arbitrary teammate's match to the local player.
        if len(players) == 1 and _id(players[0].get("championId")):
            yield game, players[0]


def _game_variant(game):
    return _mayhem_variant(_num(game.get("queueId")), game.get("gameMode"))


def _recent(data, variant="standard"):
    return dict(Counter(_id(me["championId"]) for game, me in _games(data)
                        if _game_variant(game) == variant))


def _recent_full(data, variant="standard"):
    """短局计入原始场次，但不参与偏好排序。"""
    return dict(Counter(_id(me["championId"]) for game, me in _games(data)
                        if _game_variant(game) == variant and _num(game.get("gameDuration")) >= 300
                        and not _dict(me.get("stats")).get("gameEndedInEarlySurrender")))


def _last_snapshot(summary, me, detail, names):
    """Construct only the whitelisted gameplay fields, never return raw records."""
    def inventory(row):
        stats = _dict(row.get("stats"))
        return [key for i in range(6) if (key := _num(stats.get(f"item{i}")))]

    stats = _dict(me.get("stats"))
    augments = [names[aug] for i in range(1, 7)
                if (aug := _num(stats.get(f"playerAugment{i}"))) in names]
    allies, enemies, enemy_items = [], [], []
    for p in _rows(_dict(detail).get("participants")):
        if not p.get("teamId") or not me.get("teamId") or p.get("participantId") == me.get("participantId"):
            continue
        if hero := _id(p.get("championId")):
            if p["teamId"] == me["teamId"]:
                allies.append(hero)
            else:
                enemies.append(hero)
                enemy_items.extend(inventory(p))
    return {
        "champion": _id(me["championId"]), "level": _num(stats.get("champLevel")),
        "time": _num(summary.get("gameDuration")), "items": inventory(me),
        "allies": allies, "enemies": enemies, "enemy_items": enemy_items, "augments": augments,
    }


def _champion_access(api):
    """Keep only per-champion eligibility. Never merge normal and KIWI_JADE grants."""
    pickable = api.get(PICKABLE, timeout=.25)
    access = {key: True for value in pickable if (key := _num(value))} if isinstance(pickable, list) else {}
    # Pickable can be empty after the initial pick. Missing from that list alone
    # doesn't establish whether the player may still swap with the ARAM bench.
    for row in _rows(api.get(GRID, timeout=.25)):
        key = _num(row.get("id"))
        if not key:
            continue
        if row.get("disabled") is True or _dict(row.get("selectionStatus")).get("isBanned") is True:
            access[key] = False
        elif any(row.get(k) is True for k in ("owned", "freeToPlay", "freeToPlayForQueue",
                                               "rented", "loyaltyReward", "xboxGPReward")):
            access[key] = True
        elif row.get("owned") is False and row.get("freeToPlay") is False:
            access.setdefault(key, False)
    return access


def _selection(session, api, access=None):
    cell = session.get("localPlayerCellId")
    team = _rows(session.get("myTeam"))
    mine = next((p for p in team if cell is not None and p.get("cellId") == cell), {})
    current = _id(mine.get("championId"))
    allies = [_id(p.get("championId")) for p in team if p is not mine]
    bench = [] if session.get("benchEnabled") is False else _rows(session.get("benchChampions"))
    cards = []
    # Cards can stay cached after selection. Ignore them once a pick exists.
    if not current and session.get("allowSubsetChampionPicks"):
        subset = api.get(CARDS)
        if isinstance(subset, list):
            cards = subset
    if access is None:
        access = _champion_access(api)
    candidates = {current: True} if current else {}
    for option in cards or bench:
        row = _dict(option)
        raw = _num(row.get("championId", row.get("id")) if row else option)
        cid = _id(raw)
        if not cid or cid in allies or cid == current:
            continue
        if row.get("disabled") is True or row.get("isPickable") is False or row.get("isAvailable") is False:
            continue
        allowed = access.get(raw)
        if allowed is not False:
            candidates[cid] = candidates.get(cid) or allowed or row.get("isPickable") is True
    return {
        "champion": current,
        "spells": [spell for k in ("spell1Id","spell2Id") if (spell := _num(mine.get(k)))],
        "candidates": [cid for cid, verified in candidates.items() if verified],
        "unverified_candidates": [cid for cid, verified in candidates.items() if not verified],
        "allies": [c for c in allies if c],
    }


def _aliases(rows):
    names = {}
    for row in _rows(rows):
        if key := _id(row.get("id")):
            for field in ("name", "description", "alias"):
                if row.get(field):
                    names[str(row[field]).casefold()] = key
    return names


def _champion(player, aliases):
    if key := _id(player.get("championId")):
        return key
    raw = str(player.get("rawChampionName") or "").removeprefix("game_character_displayname_")
    name = str(player.get("championName") or "")
    return aliases.get(raw.casefold()) or aliases.get(name.casefold()) or raw or name or 0


def _items(row):
    return [key for v in _rows(row.get("items"))
            if _num(v.get("slot")) < 6 and (key := _num(v.get("itemID") or v.get("itemId")))
            and key != 220013]


def _names(entries, lookup):
    # Some feeds only provide numeric IDs or no augments at all. Don't
    # reinterpret runes, inventory slots or skill IDs as known augments.
    result = []
    if isinstance(entries, list):
        for value in entries:
            if isinstance(value, dict):
                value = value.get("displayName") or value.get("name") or value.get("id") or value.get("augmentId")
            if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
                value = lookup.get(_num(value))
            if isinstance(value, str) and value.strip() and not value.isdigit():
                result.append(value.strip())
    return result


def _in_game(data, aliases, picked=0, augments=None):
    active = _dict(data.get("activePlayer"))
    players = _rows(data.get("allPlayers"))
    me = {}
    for field in ("riotId", "summonerName", "riotIdGameName"):
        matches = [p for p in players if active.get(field) and p.get(field) == active[field]]
        if len(matches) == 1:
            me = matches[0]
            break
    if not me and picked and active.get("level"):
        matches = [p for p in players if _champion(p, aliases) == picked]
        if len(matches) == 1:
            me = matches[0]
    game = _dict(data.get("gameData"))
    allies, enemies, enemy_items = [], [], []
    for p in players:
        if p is me or not me.get("team") or not p.get("team"):
            continue
        hero = _champion(p, aliases)
        if p.get("team") == me["team"]:
            if hero:
                allies.append(hero)
        else:
            if hero:
                enemies.append(hero)
            enemy_items.extend(_items(p))
    skills = _dict(active.get("abilities"))
    stats = _dict(active.get("championStats"))
    return {
        "phase": "InProgress", "live": True,
        "champion": _champion(me, aliases) or _champion(active, aliases) or picked,
        "allies": allies, "enemies": enemies, "enemy_items": enemy_items,
        "items": _items(me), "dead": bool(me.get("isDead")),
        "level": _num(active.get("level") or me.get("level")),
        "gold": _num(active.get("currentGold")), "time": _num(game.get("gameTime")),
        "combat": {k: round(stats[k], 3) for k in ("abilityPower", "attackDamage", "attackSpeed",
                   "critChance", "abilityHaste", "armor", "magicResist", "maxHealth")
                   if type(stats.get(k)) in (int, float) and 0 <= stats[k] <= 1000000},
        "skills": {k: _dict(skills[k])["abilityLevel"] for k in "QWER"
                   if type(_dict(skills.get(k)).get("abilityLevel")) is int
                   and skills[k]["abilityLevel"] >= 0},
        "augments": _names(active.get("augments") or me.get("augments"), augments or {}),
        "choices": _names(active.get("augmentChoices") or active.get("availableAugments"), augments or {}),
    }


class LeagueClient:
    """Poll a stable, de-identified snapshot from a single worker thread."""

    def __init__(self):
        self._lcu = None
        self._live = _LocalAPI(2999)
        self._discover_after = self._profile_after = self._live_after = self._assets_after = 0
        self._game_patch, self._patch_after = "", 0
        self._mastery, self._recent, self._aliases = {}, {}, {}
        self._recent_full = {}
        self._classic_recent, self._classic_full = {}, {}
        self._augments = {}
        self._phase, self._picked = "Offline", 0
        self._queue, self._mode = None, None
        self._access, self._access_after = {}, 0
        self._last_live = None
        self._cold_start = True

    def close(self):
        self._live.close()
        if self._lcu:
            self._lcu.close()
            self._lcu = None

    def augment_names(self):
        """Return the local Chinese names of known augments, including Arena."""
        if not self._lcu:
            self._lcu = _discover()
        if self._lcu and not self._augments:
            rows = _rows(self._lcu.get(AUGMENTS))
            self._augments = {_num(p["id"]): p["nameTRA"].strip() for p in rows
                              if _num(p.get("id")) and isinstance(p.get("nameTRA"), str) and p["nameTRA"].strip()}
        return self._augments.copy()

    def last_game(self):
        """Return the last available Mayhem result for an explicitly labelled demo."""
        if not self._lcu:
            self._lcu = _discover()
        if self._lcu:
            history = self._lcu.get(HISTORY, timeout=3)
            for game, me in _games(history):
                match = _num(game.get("gameId"))
                detail = self._lcu.get(f"/lol-match-history/v1/games/{match}", timeout=3) if match else {}
                return _last_snapshot(game, me, detail, self.augment_names())
        return {}

    def _phase_now(self, now):
        if not self._lcu and now >= self._discover_after:
            self._lcu = _discover()
            self._discover_after = now + 3
        if self._lcu:
            phase = self._lcu.get(PHASE)
            if isinstance(phase, str) and phase:
                return phase
            self._lcu.close()
            self._lcu = None
            self._mastery, self._recent = {}, {}
            self._recent_full = {}
            self._classic_recent, self._classic_full = {}, {}
            self._patch_after = 0
            # Static game assets keep hero IDs stable during a client restart.
            if not self._last_live:
                self._aliases, self._augments = {}, {}
                self._game_patch = ""
            self._profile_after = self._assets_after = 0
        return "Offline"

    def _refresh_patch(self, now, force=False):
        if now < self._patch_after and not force:
            return
        source = self._lcu or self._live
        reader = getattr(source, "installed_patch", None)
        patch = _patch(reader()) if reader else ""
        if not patch and self._lcu:
            patch = _patch(self._lcu.get(GAME_VERSION, timeout=.25))
        self._patch_after = now + (60 if patch else 10)
        if patch and patch != self._game_patch:
            self._game_patch = patch
            self._aliases, self._augments, self._access = {}, {}, {}
            self._assets_after = self._access_after = 0

    def _profile(self, now):
        mastery = self._lcu.get(MASTERY)
        recent = self._lcu.get(HISTORY, timeout=2.5 if self._phase in ("None", "Lobby") else 0.6)
        if isinstance(mastery, list):
            self._mastery = {_id(p["championId"]): _num(p.get("championPoints"))
                             for p in _rows(mastery) if _id(p.get("championId"))}
        if isinstance(recent, dict):
            self._recent = _recent(recent)
            self._recent_full = _recent_full(recent)
            self._classic_recent = _recent(recent, "classic")
            self._classic_full = _recent_full(recent, "classic")
        self._profile_after = now + (300 if mastery and recent else 30)

    def _continued_game(self, now):
        """Only bridge a missing gameflow phase for an already identified match."""
        mode, champion, clock, seen, queue, match_mode = self._last_live
        if now - seen >= _CONTINUITY_TIMEOUT:
            self._last_live = None
            return None
        live = _dict(self._live.get(LIVE, timeout=0.3))
        game = _dict(live.get("gameData"))
        if not game or not live.get("activePlayer"):
            return None  # Retry brief transport failures without extending the deadline.
        # Neither the previous queue nor the selected champion proves continuity.
        state = _in_game(live, self._aliases, 0, self._augments)
        tick = game.get("gameTime")
        if (game.get("gameMode") != mode or state["champion"] != champion
                or type(tick) not in (int, float) or not clock <= tick <= clock + now - seen + 5):
            self._last_live = None
            return None
        if tick > clock:
            self._last_live = mode, champion, tick, now, queue, match_mode
        self._queue, self._mode = queue, match_mode
        return state

    def poll(self):
        now = time.monotonic()
        phase = self._phase_now(now)
        continued = None
        if phase != "Offline":
            self._cold_start = False
        if phase in ("None", "Lobby", "Offline") and self._last_live:
            continued = self._continued_game(now)
            if continued:
                phase = "InProgress"
        elif phase not in _PLAYING:
            self._last_live = None
        changed = self._phase != phase
        if changed and self._phase == "ChampSelect":
            self._access, self._access_after = {}, 0
        if phase not in _PLAYING and phase != "ChampSelect":
            self._picked = 0
            self._queue, self._mode = None, None
        if changed and self._phase in LIVE_PHASES:
            self._profile_after = 0
        self._phase = phase
        result = {"phase": "Lobby" if phase == "None" else phase, "live": False}
        if self._lcu and not continued:
            self._refresh_patch(now, changed and phase in ("ChampSelect", "GameStart", "InProgress"))
            if now >= self._assets_after and (not self._aliases or not self._augments):
                if not self._aliases:
                    self._aliases = _aliases(self._lcu.get(CHAMPIONS))
                if not self._augments:
                    self.augment_names()
                self._assets_after = now + 30
            if phase not in ("None", "WaitingForStats", "EndOfGame", "PreEndOfGame") and (not self._queue or changed):
                session = _dict(self._lcu.get(SESSION))
                game = _dict(session.get("gameData"))
                queue = _dict(game.get("queue"))
                if not queue and phase in ("Lobby", "Matchmaking", "ReadyCheck"):
                    queue = _dict(_dict(self._lcu.get(LOBBY)).get("gameConfig"))
                queue_id = _num(queue.get("id") or queue.get("queueId") or game.get("queueId"))
                mode = queue.get("gameMode") or game.get("gameMode")
                if queue_id and queue_id != self._queue:
                    self._queue, self._mode = queue_id, mode
                else:
                    self._mode = _match_mode(self._mode, mode)
            if phase == "ChampSelect":
                select = _dict(self._lcu.get(SELECT))
                selected_queue = _num(select.get("queueId"))
                if selected_queue and selected_queue != self._queue:
                    self._queue, self._mode = selected_queue, None
                    self._access, self._access_after = {}, 0
                self._mode = _match_mode(self._mode, select.get("gameMode"))
                if _mayhem(self._queue, self._mode) is True:
                    if select and now >= self._access_after:
                        access = _champion_access(self._lcu)
                        # A partial refresh (e.g. only the pickable list) must
                        # not bring greyed-out bench champions back into view.
                        self._access.update(access)
                        self._access_after = now + (15 if access else 5)
                    result.update(_selection(select, self._lcu, self._access))
                    if result["unverified_candidates"]:
                        self._access_after = min(self._access_after, now + 5)
                    self._picked = result["champion"]
                else:
                    self._picked = 0
            # Keep slow history requests away from live play and initial cards.
            profile_phase = phase in {"None", "Lobby", "Matchmaking", "ReadyCheck"}
            if now >= self._profile_after and (profile_phase or (phase == "ChampSelect" and not changed)):
                self._profile(now)
        if continued:
            result.update(continued)
        elif phase in _PLAYING or (phase == "Offline" and self._cold_start and now >= self._live_after):
            live = _dict(self._live.get(LIVE, timeout=0.3))
            if live.get("activePlayer") and live.get("gameData"):
                if not self._lcu:
                    self._refresh_patch(now)
                game = _dict(live.get("gameData"))
                mode, tick = game.get("gameMode"), game.get("gameTime")
                self._mode = _match_mode(self._mode, mode)
                self._last_live = None
                if _mayhem(self._queue, self._mode) is True:
                    state = _in_game(live, self._aliases, 0, self._augments)
                    if (_mayhem(None, mode) and state["champion"]
                            and type(tick) in (int, float) and 0 <= tick <= 86400):
                        self._last_live = mode, state["champion"], tick, now, self._queue, self._mode
                        self._cold_start = False
                    if not state["champion"] and self._picked:
                        state = _in_game(live, self._aliases, self._picked, self._augments)
                    result.update(state)
                else:
                    result.update(phase="InProgress", live=False)
                self._live_after = 0
            elif phase == "Offline":
                self._queue, self._mode, self._picked = None, None, 0
                self._live_after = now + 3
            else:
                result.update(champion=self._picked, notice="等待对局数据")
        variant = _mayhem_variant(self._queue, self._mode)
        recent, full = ((self._classic_recent, self._classic_full) if variant == "classic"
                        else (self._recent, self._recent_full))
        result.update(queue=self._queue, mayhem=_mayhem(self._queue, self._mode),
                      mayhem_variant=variant, game_patch=self._game_patch,
                      mastery=self._mastery.copy(), recent=recent.copy(), recent_full=full.copy())
        return result
