"""Synthetic responses only. The tests never contact the user's game client."""

import json
import unittest
from unittest.mock import Mock, patch

import league as api


class LocalFixture(dict):
    def __init__(self, responses):
        super().__init__(responses)
        self.calls = []
        self.closed = False

    def get(self, path, timeout=None):
        self.calls.append(path)
        return super().get(path)

    def close(self):
        self.closed = True


def past(champion=14, queue=2400, game=25):
    return {
        "queueId": queue, "gameId": game, "gameCreation": game * 1000, "gameDuration": 724,
        "endOfGameResult": "GameComplete",
        "participants": [{
            "championId": champion, "teamId": 100, "participantId": 1, "puuid": "private",
            "stats": {"champLevel": 16, "item0": 3003, "item6": 220013, "playerAugment1": 7},
        }],
    }


def live(mode="KIWI"):
    return {
        "gameData": {"gameMode": mode, "gameTime": 123.8},
        "activePlayer": {
            "riotId": "private#2", "summonerName": "shared", "level": 7, "currentGold": 450.2,
            "abilities": {
                "Q": {"abilityLevel": 4}, "W": {"abilityLevel": 1}, "E": {"abilityLevel": 1},
                "R": {"abilityLevel": 1}, "Passive": {"abilityLevel": 1},
            },
            "augments": [7, 8888], "augmentChoices": [{"displayName": "万用瞄准镜"}],
        },
        "allPlayers": [
            {"riotId": "private#1", "summonerName": "shared", "team": "CHAOS",
             "championName": "黑暗之女", "items": [{"itemID": 3123}]},
            {"riotId": "private#2", "summonerName": "shared", "team": "ORDER", "isDead": True,
             "rawChampionName": "game_character_displayname_Sion", "items": [{"itemID": 3001}]},
            {"team": "ORDER", "championId": 20, "items": [{"itemID": 3002}]},
        ],
    }


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.lcu = LocalFixture({
            api.PHASE: "None",
            api.CHAMPIONS: [{"id": 14, "alias": "Sion", "description": "塞恩"}, {"id": 1, "name": "黑暗之女"}],
            api.AUGMENTS: [{"id": 7, "nameTRA": "豪猪"}],
            api.MASTERY: [{"championId": 14, "championPoints": 2024, "puuid": "private"}],
            api.HISTORY: {"games": {"games": [
                past(queue=450), past(), past(), past(champion=33, game=20),
                dict(past(), endOfGameResult="Abort"), dict(past(), participants=[{}, {}]),
            ]}},
        })
        self.find = patch.object(api, "_discover", return_value=self.lcu)
        self.find.start()
        self.addCleanup(self.find.stop)
        self.client = api.LeagueClient()
        self.client._live = LocalFixture({api.LIVE: None})
        self.addCleanup(self.client.close)

    def test_missing_or_invalid_ability_is_not_an_unlearned_skill(self):
        for rank in (None, -1, True, "unknown"):
            data = live()
            data["activePlayer"]["abilities"]["R"] = {"abilityLevel": rank}
            self.assertEqual(api._in_game(data, {})["skills"], {"Q":4, "W":1, "E":1})

    def test_lobby_count_cache_and_disconnect(self):
        state = self.client.poll()
        self.assertEqual(state["phase"], "Lobby")
        self.assertEqual(state["mastery"], {14: 2024})
        self.assertEqual(state["recent"], {14: 2, 33: 1})
        self.assertNotIn("private", json.dumps(state))
        state["mastery"].clear()
        self.assertEqual(self.client.poll()["mastery"], {14: 2024})
        self.assertEqual(self.lcu.calls.count(api.HISTORY), 1)
        self.assertFalse(self.client._live.calls)
        self.lcu[api.PHASE] = None
        state = self.client.poll()
        self.assertEqual(state["phase"], "Offline")
        self.assertFalse(state["mastery"])
        self.assertTrue(self.lcu.closed)

    def test_cards_and_bench_are_not_teammates(self):
        self.lcu[api.PHASE] = "ChampSelect"
        self.lcu[api.SESSION] = {"gameData": {"queue": {"id": 2400}}}
        self.lcu[api.SELECT] = {
            "localPlayerCellId": 0, "allowSubsetChampionPicks": True,
            "myTeam": [{"cellId": 1, "championId": 19}, {"cellId": 0, "championId": 0}],
            "benchChampions": [{"championId": 22}, {"championId": 19}, {"championId": 22}],
        }
        self.lcu[api.CARDS] = [14, 5, 5, 0]
        self.lcu[api.PICKABLE] = [14, 5, 19, 22]
        cards = self.client.poll()
        self.assertTrue(cards["mayhem"])
        self.assertEqual(cards["candidates"], [14, 5])
        self.assertEqual(cards["unverified_candidates"], [])
        self.assertEqual(cards["allies"], [19])
        self.lcu[api.SELECT]["myTeam"][1]["championId"] = 14
        picks = self.client.poll()
        self.assertEqual(picks["champion"], 14)
        self.assertEqual(picks["candidates"], [14, 22])
        self.assertEqual(picks["unverified_candidates"], [])
        self.assertEqual(self.lcu.calls.count(api.CARDS), 1)
        self.lcu[api.PHASE] = "GameStart"
        self.assertEqual(self.client.poll()["champion"], 14)
        self.lcu[api.PHASE] = "None"
        lobby = self.client.poll()
        self.assertIsNone(lobby["queue"])
        self.assertNotIn("candidates", lobby)

    def test_unowned_bench_rotation_and_swaps(self):
        self.lcu[api.PHASE] = "ChampSelect"
        self.lcu[api.SELECT] = session = {
            "queueId": 2400, "localPlayerCellId": 0,
            "myTeam": [{"cellId": 0, "championId": 14}, {"cellId": 1, "championId": 22}],
            "benchChampions": [{"championId": i} for i in [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 22]],
        }
        base = dict(owned=False, freeToPlay=False, freeToPlayForQueue=False)
        self.lcu[api.GRID] = [
            dict(base, id=1), dict(base, id=2, owned=True), dict(base, id=3, freeToPlay=True),
            dict(base, id=4, freeToPlayForQueue=True), dict(base, id=5, rented=True),
            dict(base, id=6, loyaltyReward=True), dict(base, id=7, xboxGPReward=True),
            dict(base, id=8, owned=True, disabled=True), dict(base, id=9, selectionStatus={"isBanned": True}),
            dict(base, id=10), {"id": 11}, dict(base, id=14), dict(base, id=22, owned=True),
        ]
        self.lcu[api.PICKABLE] = [8, 9, 10]
        state = self.client.poll()
        self.assertEqual(state["candidates"], [14, 2, 3, 4, 5, 6, 7, 10])
        self.assertEqual(state["unverified_candidates"], [11])
        session["myTeam"][0]["championId"] = 3
        session["myTeam"][1]["championId"] = 2
        session["benchChampions"] = [{"championId": i} for i in [14, 2, 22, 1]]
        self.assertEqual(self.client.poll()["candidates"], [3, 22])
        session["benchEnabled"] = False
        self.assertEqual(self.client.poll()["candidates"], [3])

    def test_selection_cards_respect_raw_variant_and_explicit_disable(self):
        self.lcu[api.PHASE] = "ChampSelect"
        self.lcu[api.SELECT] = {
            "queueId": 2450, "allowSubsetChampionPicks": True,
            "benchChampions": [{"championId": 22}],
        }
        self.lcu[api.GRID] = [
            {"id": 60062, "owned": False, "freeToPlay": False},
            {"id": 62, "owned": True}, {"id": 60014, "owned": True},
            {"id": 14, "owned": False, "freeToPlay": False},
        ]
        self.lcu[api.PICKABLE] = []
        self.lcu[api.CARDS] = [60062, 60014, {"championId": 11, "isPickable": False},
                               {"id": 22, "isAvailable": False}, 60014, 0]
        state = self.client.poll()
        self.assertEqual(state["candidates"], [14])
        self.assertEqual(state["unverified_candidates"], [])
        self.lcu[api.CARDS] = [60062]
        self.assertEqual(self.client.poll()["candidates"], [])

    @patch.object(api.time, "monotonic", return_value=100)
    def test_access_read_only_in_mayhem_selection_and_cached_per_session(self, now):
        self.client.poll()
        self.lcu[api.PHASE] = "ChampSelect"
        self.lcu[api.SELECT] = select = {"queueId": 450, "benchChampions": [{"championId": 1}]}
        self.client.poll()
        self.assertNotIn(api.GRID, self.lcu.calls)
        self.assertNotIn(api.PICKABLE, self.lcu.calls)
        select["queueId"] = 2400
        self.lcu[api.GRID] = [{"id": 1, "owned": False, "freeToPlay": False}]
        for _ in range(5):
            self.assertEqual(self.client.poll()["candidates"], [])
        self.assertEqual(self.lcu.calls.count(api.GRID), 1)
        self.assertEqual(self.lcu.calls.count(api.PICKABLE), 1)
        now.return_value += 16
        self.lcu[api.GRID] = None
        self.lcu[api.PICKABLE] = [22]
        self.assertEqual(self.client.poll()["candidates"], [])
        self.lcu[api.PHASE] = "Lobby"
        self.client.poll()
        self.lcu[api.PHASE] = "ChampSelect"
        self.lcu[api.PICKABLE] = None
        pending = self.client.poll()
        self.assertEqual(pending["candidates"], [])
        self.assertEqual(pending["unverified_candidates"], [1])
        self.lcu[api.GRID] = [{"id": 1, "freeToPlayForQueue": True}]
        now.return_value += 6
        refreshed = self.client.poll()
        self.assertEqual(refreshed["unverified_candidates"], [])
        self.assertEqual(refreshed["candidates"], [1])
        self.assertEqual(self.lcu.calls.count(api.GRID), 4)

    @patch.object(api.time, "monotonic", return_value=100)
    def test_unknown_cards_and_bench_hidden_until_partial_catalog_recovers(self, now):
        self.lcu[api.PHASE] = "ChampSelect"
        self.lcu[api.SELECT] = session = {
            "queueId": 2400, "localPlayerCellId": 0, "allowSubsetChampionPicks": True,
            "myTeam": [{"cellId": 0, "championId": 0}], "benchChampions": [{"championId": 1}],
        }
        self.lcu[api.CARDS] = [14, 5]
        self.lcu[api.GRID] = [{"id": 22, "owned": True}]
        state = self.client.poll()
        self.assertEqual(state["candidates"], [])
        self.assertEqual(state["unverified_candidates"], [14, 5])
        session["myTeam"][0]["championId"] = 14
        self.assertEqual(self.client.poll()["candidates"], [14])
        self.lcu[api.GRID].append({"id": 1, "owned": True})
        now.return_value += 5
        self.assertEqual(self.client.poll()["candidates"], [14, 1])
        self.assertEqual(self.lcu.calls.count(api.GRID), 2)

    def test_live_player_and_inventory(self):
        self.lcu[api.PHASE] = "InProgress"
        self.client._live[api.LIVE] = live()
        p = self.client.poll()
        self.assertTrue(p["live"] and p["mayhem"] and p["dead"])
        self.assertEqual((p["champion"], p["time"], p["gold"], p["level"]), (14, 123, 450, 7))
        self.assertEqual(p["skills"], {"Q": 4, "W": 1, "E": 1, "R": 1})
        self.assertEqual(p["items"], [3001])
        self.assertEqual(p["enemy_items"], [3123])
        self.assertEqual(p["allies"], [20])
        self.assertEqual(p["enemies"], [1])
        self.assertEqual(p["choices"], ["万用瞄准镜"])
        self.assertEqual(p["augments"], ["豪猪"])
        self.assertNotIn("private", json.dumps(p))
        self.assertNotIn(api.HISTORY, self.lcu.calls)

    def test_non_mayhem_and_missing_lcu(self):
        self.lcu[api.PHASE] = None
        self.client._live[api.LIVE] = live("ARAM")
        p = self.client.poll()
        self.assertEqual(p["phase"], "InProgress")
        self.assertFalse(p["mayhem"])
        self.assertFalse(p["live"])
        self.assertNotIn("champion", p)
        self.client._live[api.LIVE] = live("KIWI")
        p = self.client.poll()
        self.assertTrue(p["live"] and p["mayhem"])
        self.assertEqual(p["champion"], "Sion")
        self.assertTrue(api._mayhem(2450, None))
        self.assertIsNone(api._mayhem(None, None))
        self.assertEqual(api._id(60062), 62)

    def test_champion_select_modes_are_explicitly_gated(self):
        self.lcu[api.PHASE] = "ChampSelect"
        for queue in (2400, 2401, 2410, 2450, 3240, 3270, 3280, 450, 420, 2499):
            with self.subTest(queue=queue):
                self.lcu[api.SELECT] = {
                    "queueId": queue, "localPlayerCellId": 0,
                    "myTeam": [{"cellId": 0, "championId": 60062 if queue == 2450 else 62}],
                }
                result = self.client.poll()
                self.assertEqual(result["queue"], queue)
                if queue in (450, 420, 2499):
                    self.assertFalse(result["mayhem"])
                    self.assertNotIn("champion", result)
                else:
                    self.assertTrue(result["mayhem"])
                    self.assertEqual(result["champion"], 62)

    def test_live_mode_from_queue_when_game_api_says_aram(self):
        self.lcu[api.PHASE] = "InProgress"
        self.lcu[api.SESSION] = {"gameData": {"queue": {"id": 2400}}}
        self.client._live[api.LIVE] = live("ARAM")
        result = self.client.poll()
        self.assertTrue(result["live"] and result["mayhem"])
        self.assertEqual(result["champion"], 14)
        self.lcu[api.PHASE] = "None"
        self.assertFalse(self.client.poll()["live"])
        self.assertEqual(self.client._live.calls, [api.LIVE])

    def _begin_match(self):
        self.lcu[api.PHASE] = "InProgress"
        self.lcu[api.SESSION] = {"gameData": {"queue": {"id": 2400}}}
        self.client._live[api.LIVE] = data = live()
        self.assertTrue(self.client.poll()["live"])
        return data

    @patch.object(api.time, "monotonic", return_value=100)
    def test_continuity_across_lcu_gap_and_settlement_priority(self, now):
        data = self._begin_match()
        for elapsed, phase in ((1, "None"), (12, "Lobby"), (30, None), (50, "None"), (78, "None")):
            now.return_value = 100 + elapsed
            self.lcu[api.PHASE] = phase
            data["gameData"]["gameTime"] = 123.8 + elapsed
            result = self.client.poll()
            self.assertEqual((result["phase"], result["time"], result["champion"], result["queue"]),
                             ("InProgress", 123 + elapsed, 14, 2400))
            self.assertTrue(result["live"] and result["mayhem"])
            self.assertNotIn("private", json.dumps(result))
        self.assertNotIn(api.HISTORY, self.lcu.calls)
        self.assertEqual(self.client._live.calls, [api.LIVE] * 6)
        for phase in ("WaitingForStats", "PreEndOfGame", "EndOfGame", "None", "Lobby", None):
            self.lcu[api.PHASE] = phase
            result = self.client.poll()
            self.assertEqual(result["phase"], {None: "Offline", "None": "Lobby"}.get(phase, phase))
            self.assertFalse(result["live"])
        self.assertEqual(self.client._live.calls, [api.LIVE] * 6)

    @patch.object(api.time, "monotonic", return_value=100)
    def test_transient_game_transport_failure_and_frozen_clock(self, now):
        data = self._begin_match()
        self.lcu[api.PHASE] = "None"
        self.client._live[api.LIVE] = None
        now.return_value = 102
        self.assertFalse(self.client.poll()["live"])
        self.client._live[api.LIVE] = data
        data["gameData"]["gameTime"] = 128.8
        now.return_value = 105
        state = self.client.poll()
        self.assertTrue(state["live"])
        self.assertEqual(state["queue"], 2400)
        now.return_value = 130
        self.client.poll()  # Repeated clock values cannot renew the continuation.
        now.return_value = 150
        self.assertFalse(self.client.poll()["live"])
        self.assertEqual(self.client._live.calls, [api.LIVE] * 4)
        self.lcu[api.PHASE] = None
        data["gameData"]["gameTime"] = 174
        self.assertFalse(self.client.poll()["live"])
        self.assertEqual(self.client._live.calls, [api.LIVE] * 4)

    def test_unrelated_game_never_inherits_mayhem_queue_or_champion(self):
        for change in ("mode", "variant", "champion", "ambiguous", "rewind", "jump", "missing"):
            with self.subTest(change=change):
                data = self._begin_match()
                self.client._picked = 14
                self.lcu[api.PHASE] = "None"
                if change == "mode":
                    data["gameData"]["gameMode"] = "ARAM"
                if change == "variant":
                    data["gameData"]["gameMode"] = "KIWI_JADE"
                if change == "champion":
                    data["allPlayers"][1]["championId"] = 1
                if change == "ambiguous":
                    data["activePlayer"].pop("riotId")
                if change in ("rewind", "jump", "missing"):
                    data["gameData"]["gameTime"] = {"rewind": 0, "jump": 999, "missing": None}[change]
                rejected = self.client.poll()
                self.assertFalse(rejected["live"])
                self.assertNotIn("champion", rejected)
                self.assertIsNone(rejected["queue"])
                calls = len(self.client._live.calls)
                self.client._live[api.LIVE] = live()
                self.assertFalse(self.client.poll()["live"])
                self.assertEqual(len(self.client._live.calls), calls)

    def test_new_selection_or_unverified_player_does_not_arm_continuation(self):
        self._begin_match()
        self.lcu[api.PHASE] = "ChampSelect"
        self.client.poll()
        self.lcu[api.PHASE] = "None"
        self.assertFalse(self.client.poll()["live"])
        self.assertEqual(self.client._live.calls, [api.LIVE])
        self.lcu[api.PHASE] = "InProgress"
        self.client._picked = 14
        self.client._live[api.LIVE]["activePlayer"].pop("riotId")
        self.assertEqual(self.client.poll()["champion"], 14)
        self.lcu[api.PHASE] = "None"
        self.assertFalse(self.client.poll()["live"])
        self.assertEqual(self.client._live.calls, [api.LIVE] * 2)

    def test_no_guessing_ambiguous_player(self):
        data = live()
        data["activePlayer"].pop("riotId")
        p = api._in_game(data, {})
        self.assertEqual(p["champion"], 0)
        self.assertEqual(p["enemy_items"], [])
        self.assertEqual(p["items"], [])
        self.assertEqual(api._in_game({"activePlayer": []}, {})["choices"], [])

    def test_last_game_whitelist_and_unavailable_detail(self):
        self.lcu["/lol-match-history/v1/games/25"] = {"participants": [
            past()["participants"][0],
            {"participantId": 2, "teamId": 100, "championId": 20},
            {"participantId": 3, "teamId": 200, "championId": 22, "stats": {"item1": 2003}},
        ]}
        self.assertEqual(self.client.last_game(), {
            "champion": 14, "level": 16, "time": 724, "items": [3003], "augments": ["豪猪"],
            "allies": [20], "enemies": [22], "enemy_items": [2003],
        })
        self.lcu["/lol-match-history/v1/games/25"] = None
        self.assertEqual(self.client.last_game()["enemies"], [])
        self.lcu[api.HISTORY] = {"games": {"games": [past(queue=450)]}}
        self.assertEqual(self.client.last_game(), {})

    def test_https_is_local_read_only_and_does_not_redirect(self):
        lcu = api._LocalAPI(12345, "example")
        game = api._LocalAPI(2999)
        self.assertEqual((lcu.conn.host, game.conn.host), ("127.0.0.1", "127.0.0.1"))
        self.assertFalse(game.headers)
        lcu.conn = Mock()
        response = lcu.conn.getresponse.return_value
        response.status, response.read.return_value = 302, b'{}'
        self.assertIsNone(lcu.get(api.PHASE))
        lcu.conn.request.assert_called_once_with("GET", api.PHASE, headers=lcu.headers)
        response.status, response.read.return_value = 200, b'["A"]'
        self.assertEqual(lcu.get(api.PHASE), ["A"])
        response.read.return_value = b'not JSON'
        self.assertIsNone(lcu.get(api.PHASE))
        lcu.conn.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
