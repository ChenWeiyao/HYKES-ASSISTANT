"""Decide which single prompt is relevant to the current live game.

Call update on every UI tick, even when the client snapshot is unchanged.
Deadlines use monotonic wall time, not the (pausable) in-game clock.
"""
from collections import Counter
from skill_rules import spent_skill_points


class PromptGate:
    LEVEL_SECONDS = 8
    SHOP_SECONDS = 8
    PURCHASE_SECONDS = 5
    INTRO_SECONDS = 10
    OPENING_GAME_SECONDS = 30

    def __init__(self):
        self.reset()

    def reset(self):
        self._champion = None
        self._level_shown = 0
        self._level_left = 0.0
        self._level_since = None
        self._resume_level_after = 0.0
        self._opening_seen = False
        self._dead = False
        self._open = False
        self._shop_until = 0.0
        self._closed_until = 0.0
        self._reason = ""
        self._shown_trigger = ""
        self._inventory = None
        self._gold = None

    @property
    def shop_trigger(self) -> str:
        """Attribution for the last visible shop prompt, empty when hidden."""
        return self._shown_trigger

    def _track_shop(self, state, now):
        dead = bool(state.get("dead"))
        opened = state.get("shop_open") is True
        clock = state.get("time")
        inventory = Counter(state.get("items") or ())
        gold = state.get("gold")
        # A purchase must add an item AND spend gold. Reordering, automatic
        # upgrades, passive gold and sold items cannot keep the hint alive.
        purchase = (self._inventory is not None and gold is not None
                    and self._gold is not None and gold < self._gold
                    and bool(inventory - self._inventory))
        first = (not self._opening_seen and clock is not None
                 and clock >= self.INTRO_SECONDS and state.get("level", 0) > 0)
        if first:
            self._opening_seen = True
        if self._open and not opened:
            # A late inventory update can arrive after a confirmed close.
            self._closed_until = now + 2.0
        if opened or self._open or state.get("shop_confirmed_closed") or (self._dead and not dead):
            # An observed open shop replaces the fallback. Do not resurrect
            # the old fallback after the actual shop closed or after respawn.
            self._shop_until = 0.0
        elif dead and not self._dead:
            self._reason, self._shop_until = "death", now + self.SHOP_SECONDS
        elif first and 0 <= clock <= self.OPENING_GAME_SECONDS and not inventory:
            self._reason, self._shop_until = "opening", now + self.SHOP_SECONDS
        elif purchase and now >= self._closed_until and now + self.PURCHASE_SECONDS > self._shop_until:
            self._reason, self._shop_until = "purchase", now + self.PURCHASE_SECONDS
        self._inventory, self._gold = inventory, gold
        self._dead, self._open = dead, opened

    def _level_available(self, state, guide):
        skills = guide.get("skills") or []
        spent = spent_skill_points(state)
        if spent is None:
            return False
        if spent >= state["level"]:
            # Spending the last point closes this level's reminder immediately.
            self._level_left = 0.0
            return False
        return bool(skills and skills[0].get("next") in ("Q", "W", "E", "R"))

    def pause_level(self):
        """Do not count time spent hidden, including when the game loses focus."""
        self._level_since = None

    def update(self, state: dict, guide: dict, now: float) -> str:
        phase = state.get("phase")
        if state.get("mayhem") is not True or state.get("demo") or state.get("replay"):
            self.reset()
            return ""
        if phase != "InProgress" or not state.get("live") or not state.get("champion"):
            self.reset()
            if phase == "ChampSelect" and any(state.get("candidates") or ()):
                return "select"
            return ""
        if state["champion"] != self._champion:
            self.reset()
            self._champion = state["champion"]

        self._shown_trigger = ""
        if self._level_since is not None:
            self._level_left -= max(0, now - self._level_since)
            self.pause_level()
        can_level = self._level_available(state, guide)
        self._track_shop(state, now)
        if state.get("ocr_blocked"):
            self._shop_until = 0.0
            return ""
        can_shop = not guide.get("full") and any(guide.get(k) for k in ("paths", "singles", "quest"))
        if guide.get("full"):
            self._shop_until = 0.0

        # Only show actual offered cards or an explicit manual comparison.
        # The per-hero popularity list does not mean a choice is on screen.
        if state.get("choices"):
            self._resume_level_after = now + .55
            return "augment" if guide.get("augments") else ""
        if len(state.get("stat_cards") or ()) == 3 and len(guide.get("stat_cards") or ()) == 3:
            self._resume_level_after = now + .55
            return "stats"
        if self._open and can_shop:
            self._shown_trigger = "ocr"
            return "shop"
        if state.get("time") is not None and state["time"] < self.INTRO_SECONDS:
            return ""
        if can_level and now >= self._resume_level_after:
            # Delay first presentation while a shop or card is in front.
            # Repeated polls or partially spending points never renew the timer.
            if state["level"] > self._level_shown:
                self._level_shown = state["level"]
                self._level_left = self.LEVEL_SECONDS
            if state["level"] == self._level_shown and self._level_left > 0:
                self._level_since = now
                return "level"
        if can_shop and now < self._shop_until:
            self._shown_trigger = self._reason
            return "shop"
        return ""
