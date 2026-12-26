"""Synthetic offline fixtures for the local match timeline reader."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import history
import league
from audit import Audit


def fixture():
    players = [dict(championId=n, teamId=100 if n <= 5 else 200, participantId=n,
                    stats={"item0": 3000 + n}) for n in range(1, 11)]
    me = players[2]
    me["stats"].update(kills=1, deaths=1, assists=1, win=False, playerAugment1=2120)
    game = dict(gameId=123456789, queueId=2400, gameType="MATCHED_GAME", endOfGameResult="GameComplete",
                gameDuration=99, gameVersion="16.24.123.456", participants=[me])
    detail = dict(game, participants=players, participantIdentities=[
        {"player": {"puuid": f"PRIVATE-{n}"}} for n in range(10)])
    events = [
        [],
        [dict(timestamp=53010, type="CHAMPION_KILL", killerId=3, victimId=6)],
        [dict(timestamp=60100, type="CHAMPION_KILL", killerId=7, victimId=3),
         dict(timestamp=80000, type="CHAMPION_KILL", killerId=4, victimId=7, assistingParticipantIds=[3]),
         dict(timestamp=85100, type="BUILDING_KILL", teamId=100)],
    ]
    timeline = {"frames": [dict(timestamp=ms,
                                participantFrames={"3": dict(level=level, participantId=3,
                                                              totalGold=3456, currentGold=1234, minionsKilled=11)},
                                events=ev)
                           for ms, level, ev in zip((0, 60000, 99512), (1, 3, 5), events)]}
    return game, me, detail, timeline, {2120: "测试强化"}


def review_replies(api):
    game, me, detail, timeline, _ = fixture()
    game["gameCreation"] = 1797648609187
    me["stats"].update(champLevel=5, physicalDamageTaken=1000, magicalDamageTaken=32,
                       magicDamageDealtToChampions=400, goldEarned=3555, totalMinionsKilled=12)
    replies = {league.PHASE: "Lobby", league.HISTORY: {"games": {"games": [game]}},
               "/lol-match-history/v1/games/123456789": detail,
               "/lol-match-history/v1/game-timelines/123456789": timeline,
               league.AUGMENTS: [{"id": 2120, "nameTRA": "测试强化"}]}
    api.get.side_effect = lambda path, **kwargs: replies[path]
    return replies


class HistoryTest(unittest.TestCase):
    @patch("history.league._discover")
    def test_review_opens_on_the_same_match_result_without_identifiers(self, discover):
        api = discover.return_value
        review_replies(api)
        review = history.load_review()
        state = review["state"]
        self.assertEqual(review["error"], "")
        self.assertEqual(review["matches"], [dict(started_at=1797648609, champion=3, win=False, time=99)])
        self.assertEqual(state["started_at"], 1797648609)
        self.assertEqual(state["phase"], "EndOfGame")
        self.assertEqual(state["patch"], "16.24")
        self.assertEqual(state["variant"], "standard")
        self.assertEqual(state["champion"], 3)
        self.assertEqual(state["allies"], [1, 2, 4, 5])
        self.assertEqual(state["ally_builds"][0], {"champion": 1, "items": [3001]})
        self.assertEqual(state["enemy_builds"][0], {"champion": 6, "items": [3006]})
        self.assertEqual(state["enemy_items"], [3006, 3007, 3008, 3009, 3010])
        self.assertEqual(state["physicalDamageTaken"], 1000)
        self.assertEqual(state["magicDamageDealtToChampions"], 400)
        self.assertEqual(state["total_gold"], 3555)
        self.assertEqual(state["cs"], 12)
        self.assertEqual(len(review["frames"]), 3)
        self.assertEqual(review["frames"][-1]["total_gold"], 3456)
        self.assertNotIn("enemy_builds", review["frames"][0])
        for private in ("participantId", "puuid", "PRIVATE", "123456789", "killerId", "victimId"):
            self.assertNotIn(private, json.dumps(review))
        api.close.assert_called_once()

    @patch("history.league._discover")
    def test_review_no_timeline_or_wrong_timeline_keeps_verified_result(self, discover):
        replies = review_replies(discover.return_value)
        timeline = replies["/lol-match-history/v1/game-timelines/123456789"]
        for data in (None, {"frames": timeline["frames"][:-1]}, dict(timeline, gameId=999)):
            replies["/lol-match-history/v1/game-timelines/123456789"] = data
            review = history.load_review()
            state = review["state"]
            self.assertEqual(review["error"], "")
            self.assertEqual(review["frames"], [])
            self.assertEqual(state["level"], 5)
            self.assertEqual(state["duration"], 99)
            self.assertEqual(state["kills"], 1)
            self.assertFalse(state["win"])
            self.assertEqual(state["augments"], ["测试强化"])
            self.assertEqual(state["enemies"], [6, 7, 8, 9, 10])
            self.assertEqual(state["missing"], ["skills", "choices"])

    @patch("history.league._discover")
    def test_review_missing_or_wrong_roster_keeps_only_personal_summary(self, discover):
        replies = review_replies(discover.return_value)
        detail = replies["/lol-match-history/v1/games/123456789"]
        wrong = [dict(p, championId=99) for p in detail["participants"]]
        replies[league.AUGMENTS] = None
        for data in (None, dict(detail, gameId=456), dict(detail, participants=wrong)):
            replies["/lol-match-history/v1/games/123456789"] = data
            review = history.load_review()
            self.assertEqual(review["error"], "")
            self.assertEqual(review["frames"], [])
            self.assertEqual(review["state"]["items"], [3003])
            self.assertEqual(review["state"]["enemy_items"], [])
            self.assertEqual(review["state"]["enemy_builds"], [])
            self.assertEqual(review["state"]["allies"], [])
            self.assertEqual(review["state"]["augments"], [])
            self.assertIn("augments", review["state"]["missing"])

    @patch("history.league._discover")
    def test_review_timeout_on_secondary_data_does_not_drop_summary(self, discover):
        api = discover.return_value
        replies = review_replies(api)

        def respond(path, **kwargs):
            if path in (league.PHASE, league.HISTORY):
                return replies[path]
            raise TimeoutError()

        api.get.side_effect = respond
        review = history.load_review()
        self.assertEqual(review["error"], "")
        self.assertEqual(review["frames"], [])
        self.assertEqual(review["state"]["champion"], 3)
        self.assertEqual(review["state"]["items"], [3003])
        self.assertFalse(review["state"]["win"])
        api.close.assert_called_once()

    @patch("history.league._discover")
    def test_review_switches_by_absolute_start_and_never_substitutes_another_match(self, discover):
        api = discover.return_value
        replies = review_replies(api)
        games = replies[league.HISTORY]["games"]["games"]
        game = games[0]
        newer = dict(game, gameId=42, gameCreation=1797650609, queueId=2450,
                     participants=[dict(game["participants"][0], championId=60041)])
        games.extend([newer, dict(newer, gameType="CUSTOM_GAME"), dict(newer, queueId=450)])
        replies["/lol-match-history/v1/games/42"] = None
        default = history.load_review()
        self.assertEqual([m["champion"] for m in default["matches"]], [41, 3])
        self.assertEqual(default["state"]["variant"], "classic")
        self.assertEqual(default["state"]["champion"], 41)
        self.assertEqual(default["frames"], [])
        selected = history.load_review(started_at=1797648609)
        self.assertEqual(selected["state"]["champion"], 3)
        self.assertEqual(len(selected["frames"]), 3)
        games.remove(game)
        missing = history.load_review(1797648609)
        self.assertTrue(missing["error"])
        self.assertEqual(missing["frames"], [])
        self.assertEqual(missing["state"], {})
        self.assertEqual(len(missing["matches"]), 1)
        games.extend([dict(newer, gameId=43), dict(game, gameCreation=0)])
        ambiguous = history.load_review(1797650609)
        self.assertTrue(ambiguous["error"])
        self.assertEqual(ambiguous["matches"], [])

    @patch("history.league._discover")
    def test_review_explains_unavailable_history_and_never_reads_during_play(self, discover):
        api = discover.return_value
        replies = review_replies(api)
        replies[league.PHASE] = "ChampSelect"
        self.assertIn("大厅", history.load_review()["error"])
        api.get.assert_called_once_with(league.PHASE)
        replies[league.PHASE] = "None"
        replies[league.HISTORY] = None
        self.assertIn("重试", history.load_review()["error"])
        replies[league.HISTORY] = {"games": {"games": []}}
        self.assertIn("没有", history.load_review()["error"])
        self.assertEqual(api.close.call_count, 3)
        discover.return_value = None
        empty = history.load_review()
        self.assertIn("登录", empty["error"])
        self.assertEqual(empty["state"], {})
        self.assertEqual(empty["matches"], [])

    @patch("history.league._discover")
    def test_records_use_summary_only_and_exclude_nonmatches(self, discover):
        game, me, *_ = fixture()
        me.update(puuid="PRIVATE", spell1Id=4)
        me["stats"].update(item1=0, item2=3002, item5=3002, item6=220013, champLevel=16,
                           playerAugment2=9999, playerAugment3=37)
        older = dict(game, gameCreation=15)
        newer = dict(game, gameCreation=20, participants=[
            dict(me, championId=41, stats=dict(me["stats"], gameEndedInEarlySurrender=True))])
        matches = [older, dict(game, queueId=450), dict(game, gameType="CUSTOM_GAME"),
                   dict(game, endOfGameResult="Abort"), dict(game, participants=[me, me]), newer]
        replies = {league.PHASE: "Lobby", league.HISTORY: {"games": {"games": matches}},
                   league.AUGMENTS: [{"id": 2120, "nameTRA": "测试强化"}, {"id": 37, "nameTRA": "另一强化"}]}
        api = discover.return_value
        api.get.side_effect = lambda path, **kwargs: replies[path]
        records = history.load_records()
        self.assertEqual([r["champion"] for r in records], [41, 3])
        self.assertIs(records[0]["early_surrender"], True)
        self.assertEqual(records[1], dict(champion=3, items=[3003, 3002, 3002],
                                          augments=["测试强化", "另一强化"], level=16, duration=99,
                                          win=False, early_surrender=False, kills=1, deaths=1, assists=1, patch="16.24"))
        self.assertEqual([call.args[0] for call in api.get.call_args_list],
                         [league.PHASE, league.HISTORY, league.AUGMENTS])
        api.close.assert_called_once()

    @patch("history.league._discover")
    def test_records_window_stops_at_twenty_and_excludes_active_games(self, discover):
        game, *_ = fixture()
        api = discover.return_value
        replies = {league.PHASE: "InProgress", league.HISTORY: {"games": {"games": [game] * 25}},
                   league.AUGMENTS: None}
        api.get.side_effect = lambda path, **kwargs: replies[path]
        self.assertEqual(history.load_records(), [])
        api.get.assert_called_once_with(league.PHASE)
        replies[league.PHASE] = "None"
        records = history.load_records()
        self.assertEqual(len(records), 20)
        self.assertEqual(records[0]["augments"], [])
        self.assertIsNone(records[0]["level"])
        self.assertEqual(api.close.call_count, 2)

    def test_replay_uses_result_only_at_end_and_is_never_audited(self):
        frames = history._timeline(*fixture())
        self.assertEqual([f["time"] for f in frames], [0, 60, 99])
        self.assertEqual([f["level"] for f in frames], [1, 3, 5])
        self.assertEqual([f["kills"] for f in frames], [0, 1, 1])
        self.assertEqual([f["assists"] for f in frames], [0, 0, 1])
        self.assertEqual([f["deaths"] for f in frames], [0, 0, 1])
        self.assertTrue(all(f["replay"] and not f["live"] for f in frames))
        self.assertEqual(frames[1]["items"], [])
        self.assertIn("items", frames[1]["missing"])
        self.assertEqual(frames[1]["augments"], [])
        self.assertNotIn("win", frames[1])
        self.assertEqual(frames[-1]["phase"], "EndOfGame")
        self.assertFalse(frames[-1]["win"])
        self.assertEqual(frames[-1]["items"], [3003])
        self.assertEqual(frames[-1]["augments"], ["测试强化"])
        self.assertEqual(frames[-1]["missing"], ["skills", "choices"])
        self.assertEqual(frames[-1]["timestamp_ms"], 99512)
        serialized = json.dumps(frames)
        for private in ("participantId", "puuid", "PRIVATE", "123456789", "killerId", "victimId"):
            self.assertNotIn(private, serialized)
        with tempfile.TemporaryDirectory() as temp:
            audit = Audit(Path(temp))
            for frame in frames:
                audit.update(frame, {}, {})
            self.assertFalse(list(Path(temp).iterdir()))

    def test_disagreement_uses_actual_end_stats_and_preserves_frames(self):
        objects = fixture()
        objects[1]["stats"]["kills"] = 3
        frames = history._timeline(*objects)
        self.assertEqual(len(frames), 3)
        self.assertNotIn("kills", frames[1])
        self.assertEqual(frames[-1]["kills"], 3)
        self.assertEqual(frames[1]["gold"], 1234)
        self.assertEqual(frames[1]["total_gold"], 3456)
        self.assertEqual(frames[1]["cs"], 11)

    def test_partial_or_unmatched_frames_are_rejected(self):
        objects = fixture()
        objects[3]["frames"].pop()
        self.assertEqual(history._timeline(*objects), [])
        objects = fixture()
        objects[2]["gameId"] = 0
        self.assertEqual(history._timeline(*objects), [])
        objects = fixture()
        objects[2]["participantIdentities"].pop()
        self.assertEqual(history._timeline(*objects), [])

    @patch("history.league._discover")
    def test_loader_reads_only_after_client_idle(self, discover):
        game, _, detail, timeline, _ = fixture()
        api = Mock()
        discover.return_value = api
        replies = {league.PHASE: "InProgress", league.HISTORY: {"games": {"games": [game]}},
                   "/lol-match-history/v1/games/123456789": detail,
                   "/lol-match-history/v1/game-timelines/123456789": timeline,
                   league.AUGMENTS: [{"id": 2120, "nameTRA": "测试强化"}]}
        api.get.side_effect = lambda path, **kwargs: replies[path]
        self.assertEqual(history.load_timeline(), [])
        api.get.assert_called_once_with(league.PHASE)
        replies[league.PHASE] = "Lobby"
        self.assertEqual(len(history.load_timeline()), 3)
        self.assertEqual(api.close.call_count, 2)


if __name__ == "__main__":
    unittest.main()
