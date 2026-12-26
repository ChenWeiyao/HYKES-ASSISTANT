"""Synthetic version, queue and match-history responses. No live client access."""

import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

import league as api


class Fixture(dict):
    def __init__(self, values):
        super().__init__(values)
        self.calls = []
        self.installed_patch = Mock(return_value="")

    def get(self, path, timeout=None):
        self.calls.append(path)
        return super().get(path)

    def close(self):
        pass


class PatchTest(unittest.TestCase):
    def setUp(self):
        self.lcu = Fixture({
            api.PHASE: "Lobby",
            api.CHAMPIONS: [{"id": 14, "alias": "Sion"}],
            api.AUGMENTS: [{"id": 7, "nameTRA": "豪猪"}],
            api.GAME_VERSION: "16.24.8485056+branch.releases-16-24.content",
        })
        self.now = Mock(return_value=100)
        for mock in (patch.object(api, "_discover", return_value=self.lcu),
                     patch.object(api.time, "monotonic", self.now)):
            mock.start()
            self.addCleanup(mock.stop)
        self.client = api.LeagueClient()
        self.client._live = Fixture({api.LIVE: None})
        self.addCleanup(self.client.close)

    def test_numeric_versions_only(self):
        self.assertEqual(api._patch("16.24.848.5056"), "16.24")
        self.assertEqual(api._patch(" 17.01.123+release.7 "), "17.1")
        self.assertEqual(api._patch("16.24"), "16.24")
        for value in (None, [], 16.24, {}, "", "2026.12.26", "branch.16.24", "16.24.x", "v16.24"):
            with self.subTest(value=value):
                self.assertEqual(api._patch(value), "")

    @patch.object(api, "_product_patch", side_effect=["", "16.24"])
    def test_client_subdirectory(self, read):
        root = Path("fixture")
        client = api._LocalAPI(12345, "example", root / "client")
        self.addCleanup(client.close)
        self.assertEqual(client.installed_patch(), "16.24")
        self.assertEqual(read.call_args_list, [
            call(root / "client" / "Game" / "League of Legends.exe"),
            call(root / "Game" / "League of Legends.exe"),
        ])

    def test_game_product_preferred_and_checked_at_selection(self):
        self.lcu.installed_patch.return_value = "16.23"
        self.assertEqual(self.client.poll()["game_patch"], "16.23")
        self.lcu.installed_patch.return_value = "16.24"
        self.assertEqual(self.client.poll()["game_patch"], "16.23")
        self.lcu[api.PHASE] = "ChampSelect"
        self.assertEqual(self.client.poll()["game_patch"], "16.24")
        self.assertNotIn(api.GAME_VERSION, self.lcu.calls)
        self.assertEqual(self.lcu.installed_patch.call_count, 2)

    def test_patch_change_reloads_assets_and_drops_old_eligibility(self):
        self.lcu[api.PHASE] = "ChampSelect"
        self.lcu[api.SELECT] = {"queueId": 2400, "benchChampions": [{"championId": 14}]}
        self.lcu[api.PICKABLE] = [14]
        first = self.client.poll()
        self.assertEqual((first["game_patch"], first["candidates"]), ("16.24", [14]))
        self.lcu[api.GAME_VERSION] = "16.24.9999999"
        self.now.return_value += 60
        self.client.poll()
        self.assertEqual(self.lcu.calls.count(api.CHAMPIONS), 1)
        self.lcu[api.GAME_VERSION] = "17.1.12345"
        self.lcu[api.CHAMPIONS] = [{"id": 62, "alias": "MonkeyKing"}]
        self.lcu[api.AUGMENTS] = [{"id": 8, "nameTRA": "新词条"}]
        self.lcu[api.PICKABLE] = []
        self.now.return_value += 60
        second = self.client.poll()
        self.assertEqual((second["game_patch"], second["candidates"]), ("17.1", []))
        self.assertEqual(self.client._aliases, {"monkeyking": 62})
        self.assertEqual(self.client.augment_names(), {8: "新词条"})
        self.assertEqual([self.lcu.calls.count(k) for k in (api.CHAMPIONS, api.AUGMENTS)], [2, 2])

    def test_missing_version_retried_and_disconnect_forgets_old_patch(self):
        self.lcu[api.GAME_VERSION] = None
        self.assertEqual(self.client.poll()["game_patch"], "")
        self.lcu[api.GAME_VERSION] = "16.24.8485056"
        self.now.return_value += 10
        self.assertEqual(self.client.poll()["game_patch"], "16.24")
        self.lcu[api.GAME_VERSION] = {}
        self.now.return_value += 60
        self.assertEqual(self.client.poll()["game_patch"], "16.24")
        self.lcu[api.PHASE] = None
        self.assertEqual(self.client.poll()["game_patch"], "")

    def test_game_without_lcu(self):
        self.lcu[api.PHASE] = None
        self.client._live.installed_patch.return_value = "16.24"
        self.client._live[api.LIVE] = {
            "gameData": {"gameMode": "KIWI", "gameTime": 30},
            "activePlayer": {"championId": 14, "level": 4},
        }
        state = self.client.poll()
        self.assertEqual((state["game_patch"], state["mayhem_variant"]), ("16.24", "standard"))
        self.assertEqual(self.client._live.calls, [api.LIVE])

    def test_queue_and_mode_identification(self):
        for queue in (2400, 2401, 2410, 3240, 3270):
            self.assertEqual(api._mayhem_variant(queue, "ARAM"), "standard")
        for queue in (2450, 3280):
            self.assertEqual(api._mayhem_variant(queue, "KIWI"), "classic")
        self.assertEqual(api._mayhem_variant(None, "KIWI_JADE"), "classic")
        self.assertEqual(api._mayhem_variant(2400, "KIWI_JADE"), "classic")
        self.assertEqual(api._mayhem_variant(420, "CLASSIC"), "")
        self.assertEqual(api._mayhem_variant(450, "ARAM"), "")

    def test_classic_mode_survives_generic_live_mode_and_lcu_gap(self):
        self.lcu[api.PHASE] = "ChampSelect"
        self.lcu[api.SESSION] = {"gameData": {"gameMode": "KIWI_JADE"}}
        self.lcu[api.SELECT] = {"gameMode": "KIWI"}
        self.assertEqual(self.client.poll()["mayhem_variant"], "classic")
        self.lcu[api.PHASE] = "InProgress"
        self.lcu[api.SESSION] = {"gameData": {"gameMode": "KIWI"}}
        self.client._live[api.LIVE] = {
            "gameData": {"gameMode": "KIWI", "gameTime": 27},
            "activePlayer": {"championId": 60062, "level": 4},
        }
        self.assertEqual(self.client.poll()["mayhem_variant"], "classic")
        self.lcu[api.PHASE] = None
        state = self.client.poll()
        self.assertEqual((state["mayhem_variant"], state["game_patch"]), ("classic", "16.24"))

    def test_variants_have_independent_recent_champions(self):
        self.lcu[api.HISTORY] = {"games": [
            {"queueId": queue, "gameDuration": 700, "participants": [{"championId": hero}]}
            for queue, hero in ((2400, 14), (3270, 14), (2450, 60062), (450, 1))
        ]}
        self.lcu[api.SESSION] = {"gameData": {"queue": {"id": 2400}}}
        first = self.client.poll()
        self.assertEqual((first["mayhem_variant"], first["recent"]), ("standard", {14: 2}))
        self.lcu[api.PHASE] = "ChampSelect"
        self.lcu[api.SELECT] = {"queueId": 2450}
        second = self.client.poll()
        self.assertEqual((second["mayhem_variant"], second["recent"]), ("classic", {62: 1}))
        self.lcu[api.PHASE] = "InProgress"
        self.lcu[api.SESSION] = {"gameData": {"queue": {"id": 2450}}}
        self.client._live[api.LIVE] = {
            "gameData": {"gameMode": "ARAM", "gameTime": 30},
            "activePlayer": {"championId": 60062, "level": 4},
        }
        live = self.client.poll()
        self.assertEqual((live["mayhem_variant"], live["recent_full"]), ("classic", {62: 1}))
        self.assertEqual(self.lcu.calls.count(api.HISTORY), 1)
