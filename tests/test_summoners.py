"""只用合成的选人会话和英雄数据，覆盖召唤师技能提示及其可见性记录。"""

import json
import unittest

import audit
import guide
import hud_view
import league
from prompts import PromptGate


HEROES = {
    14: dict(id=14, name="英雄甲", roles=["坦克"], win=49.0),
    22: dict(id=22, name="英雄乙", roles=["射手"], win=52.5),
}
SNOWBALL = dict(ids=[4, 32], names=["闪现", "标记"], rank=1, n=1200, win=52.35, pick=62.0)
GHOST = dict(ids=[4, 6], names=["闪现", "幽灵疾步"], rank=2, n=800, win=54.1, pick=27.0)


def selection(champion=14, spells=(4, 32)):
    mine = dict(cellId=0, championId=champion, spell1Id=spells[0], spell2Id=spells[1])
    ally = dict(cellId=1, championId=8, spell1Id=7, spell2Id=14, summonerName="private")
    session = dict(localPlayerCellId=0, myTeam=[ally, mine],
                   benchChampions=[{"championId": 22}, {"championId": 14}])
    # 显式传入本地可用列表，无需建立任何客户端连接。
    data = league._selection(session, api=None, access={14: True, 22: True})
    state = dict(data, phase="ChampSelect", mayhem=True, live=False)
    return guide.normalize_state(state, HEROES)


def source(*pairs, version="16.24"):
    return {"aramkit": {"version": version, "summoners": list(pairs)}}


class SummonersTest(unittest.TestCase):
    def setUp(self):
        self.gate = PromptGate()

    def render(self, state, sources):
        pair = guide.summoner_pair(state, guide.compatible(sources, "16.24"))
        data = {"summoners": pair}
        rows = guide.hero_rows(HEROES, state, state["candidates"])
        prompt = self.gate.update(state, data, 10.0)
        view = hud_view.make_view(state, rows, data, prompt)
        summary, _ = audit._overlay(dict(view, visible=bool(view)), [])
        return view, summary

    def test_local_spells_ignore_df_order_and_other_players(self):
        for spells, expected in [((4, 32), True), (("32", "4"), True), ((32, 6), False),
                                 ((0, 32), False), ((None, None), False)]:
            with self.subTest(spells=spells):
                state = selection(60014, spells)
                self.assertEqual(state["spells"], [int(s) for s in spells if s])
                self.assertNotIn("private", str(state))
                view, summary = self.render(state, source(GHOST, SNOWBALL))
                self.assertEqual(view["rows"][0]["id"], 22)
                self.assertEqual(view["summoners"], dict(SNOWBALL, champion=14, equipped=expected))
                self.assertIs(summary["summoners"], True)
                self.assertNotIn("闪现", json.dumps(summary, ensure_ascii=False))
                hidden, _ = audit._overlay(dict(view, visible=False), [])
                self.assertNotIn("summoners", hidden)

    def test_swap_drops_old_pair_before_new_detail_arrives(self):
        details = {14: source(SNOWBALL)}
        old = selection(14)
        previous, _ = self.render(old, details[old["champion"]])
        new = selection(22, (6, 4))
        loading, summary = self.render(new, details.get(new["champion"], {}))
        self.assertEqual(loading["prompt"], "select")
        self.assertNotIn("summoners", loading)
        self.assertNotIn("summoners", summary)
        stale = hud_view.make_view(new, loading["rows"], {"summoners": previous["summoners"]}, "select")
        self.assertNotIn("summoners", stale)
        details[22] = source(GHOST)
        ready, summary = self.render(new, details[22])
        self.assertEqual(ready["summoners"], dict(GHOST, equipped=True, champion=22))
        self.assertIs(summary["summoners"], True)

    def test_low_sample_and_missing_stats_never_replace_a_valid_pair(self):
        invalid = [dict(SNOWBALL, n=249, win=100), dict(SNOWBALL, n=None),
                   dict(SNOWBALL, win=None), dict(SNOWBALL, win=101), dict(SNOWBALL, ids=[4, 4]),
                   dict(SNOWBALL, names=["闪现", ""])]
        state = selection()
        view, summary = self.render(state, source(*invalid))
        self.assertNotIn("summoners", view)
        self.assertNotIn("summoners", summary)
        view, _ = self.render(state, source(*invalid, dict(GHOST, n=250)))
        self.assertEqual(view["summoners"]["ids"], [4, 6])
        self.assertFalse(view["summoners"]["equipped"])

    def test_unselected_unknown_or_different_patch_leaves_hero_rows_only(self):
        for state, details in [(selection(0), source(SNOWBALL)), (selection(), {}),
                               (selection(), {"aramkit": {"version": "16.24"}}),
                               (selection(), {"opgg": {"version": "16.24", "summoners": [SNOWBALL]}}),
                               (selection(), source(SNOWBALL, version="16.23"))]:
            with self.subTest(champion=state["champion"], details=details):
                view, summary = self.render(state, details)
                self.assertTrue(view["rows"])
                self.assertNotIn("summoners", view)
                self.assertNotIn("summoners", summary)

    def test_no_summoner_prompt_outside_confirmed_mayhem_selection(self):
        data = source(SNOWBALL)
        chosen = selection()
        self.assertIn("summoners", self.render(chosen, data)[0])
        for phase in ("Lobby", "GameStart", "InProgress", "WaitingForStats", "EndOfGame", "Offline"):
            state = dict(chosen, phase=phase)
            self.assertIsNone(guide.summoner_pair(state, data))
            view, summary = self.render(state, data)
            self.assertNotIn("summoners", view)
            self.assertNotIn("summoners", summary)
        for mayhem in (None, False):
            view, summary = self.render(dict(chosen, mayhem=mayhem), data)
            self.assertNotIn("summoners", view)
            self.assertNotIn("summoners", summary)


if __name__ == "__main__":
    unittest.main()
