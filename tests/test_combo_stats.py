import unittest

from guide import augment_options
from stats import needs_augment_refresh


class ComboStats(unittest.TestCase):
    def select(self, **metrics):
        data={s:{"augments":[dict(name="魔法飞弹", **m)]} for s,m in metrics.items()}
        return augment_options(data,{},{"choices":["魔法飞弹"]},{},[],{})

    def test_cached_pick_only_requests_refresh(self):
        self.assertTrue(needs_augment_refresh("aramkit",{"augments":[dict(pick=10)]}))
        self.assertFalse(needs_augment_refresh("aramkit",{"augments":[dict(pick=10,win=None)]}))
        self.assertFalse(needs_augment_refresh("opgg",{"augments":[dict(rank=1)]}))

    def test_stats_never_blend_separate_sources(self):
        row,=self.select(aramkit=dict(pick=4.78,n=319732),haidou=dict(win=99))
        self.assertEqual(row["pick"],4.78)
        self.assertIsNone(row.get("win"))
        row,=self.select(aramkit=dict(pick=4.78,n=319732,win=45.66),haidou=dict(win=65))
        self.assertEqual((row["source"],row["pick"],row["win"],row["n"]),("aramkit",4.78,45.66,319732))

    def test_sample_threshold_and_unknown_pick(self):
        row,=self.select(aramkit=dict(pick=13,n=20,win=98),hexdata=dict(n=380,win=49))
        self.assertEqual(row["win"],49)
        self.assertIsNone(row.get("pick"))
        self.assertEqual(row["source"],"hexdata")
        self.assertFalse(self.select(hexdata=dict(n=123,win=71)))
