"""模拟换版中不同步、迟到的旧请求、同补丁不同模式和后续版本改配方。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

import stats
from guide import analyze
from patch_sync import match_state, mode_catalog
from gear_rules import version_rule


def bundle(version, **fields):
    return dict(dict(fetched_at=time.time(), version=version, mode="aram-mayhem", items={"1":"心之钢"},
                     meta={"1":dict(acquisition="shop", isFinal=True, purchasable=True, priceTotal=3000)},
                     catalog=[dict(id=1152,name="钢化你心",description="任务：持有心之钢且层数在375层或以上。"),
                              dict(id=102,name="未统计"),dict(id=103,name="补充验证")],
                     active_ids=[1152]), **fields)


def rank(version, **extra):
    return dict(version=version,rows=[dict(name="塔姆",slug="TahmKench",id=223,win=51,n=1200)], **extra)


class PatchSyncTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        local = patch.object(stats,"CACHE",Path(tmp.name))
        local.start()
        self.addCleanup(local.stop)
        self.h = stats.Hub()
        self.addCleanup(self.h.close)

    def install(self, patch_name):
        self.h._install(("dictionary",0),bundle(patch_name),"在线")
        self.h._install(("aramkit",0),rank(patch_name),"在线")
        self.h._install(("aramkit",223),dict(fetched_at=time.time(),version=patch_name,skills=[{"order":["W","Q","E"]}],
                         builds=[dict(items=["心之钢"])],augments=[dict(name="黑切联盟"),dict(name="钢化你心")]),"在线")
        self.h.sync(None)

    def test_wait_for_client_patch_and_discard_late_response(self):
        self.install("16.24")
        h=self.h
        self.assertTrue(h.ready)
        h.until["aramkit",223]=1e20
        h.sync("17.1")
        self.assertFalse(h.ready or h.heroes or h.catalog or h.meta or h.items or h.for_hero(223))
        self.assertFalse(h.until)
        self.install("17.1")
        self.assertTrue(h.ready)
        h.results.put((("dictionary",0),bundle("16.24"),"在线"))
        h.results.put((("aramkit",223),dict(version="16.24"),"在线"))
        h.poll()
        h.sync(None)
        self.assertEqual(h.patch, "17.1")
        self.assertEqual(h.bundle["version"],"17.1")
        self.assertEqual(h.for_hero(223)["aramkit"]["version"],"17.1")
        self.assertIn("等待同版",h.status["dictionary",0])
        self.assertTrue(h.reset_manifest)

    def test_old_unversioned_cache_and_mismatched_dictionary(self):
        h=self.h
        h.sync("17.1")
        h._install(("dictionary",0),dict(items={"1":"测试"}),"缓存")
        h.sync(None)
        self.assertFalse(h.items)
        self.install("17.1")
        h._install(("dictionary",0),bundle("16.24"),"缓存")
        h.sync(None)
        self.assertFalse(h.ready or h.items or h.catalog)
        self.assertTrue(h.for_hero(223)["aramkit"]["skills"])
        self.assertNotIn("builds",h.for_hero(223)["aramkit"])

    def test_client_beats_majority_and_different_modes(self):
        h=self.h
        self.install("17.1")
        h._install(("haidou",0),rank("16.24"),"在线")
        h._install(("hexdata",0),rank("16.24"),"在线")
        h._install(("opgg",0),rank("17.1",url="https://op.gg/zh-cn/lol/modes/aram-mayhem-classic"),"在线")
        h.sync("17.1")
        self.assertEqual(list(h.heroes[223]["records"]),["aramkit"])
        self.assertEqual(h.for_hero(223)["aramkit"]["augments"],[dict(name="钢化你心")])
        self.assertEqual(match_state(dict(augments=["任务：钢化你心","黑切联盟"]),h.catalog)["augments"],["钢化你心"])
        self.assertFalse(match_state(dict(choices=["钢化你心"],mayhem=True,mayhem_variant="classic"),h.catalog)["mayhem"])

    def test_only_verified_standard_names_added(self):
        ranks=dict(haidou=rank("16.24",catalog=[dict(name=n) for n in ("黑切联盟","真正的永恒","当前特殊卡")]),
                   opgg=rank("16.24",standard_names=["补充验证","当前特殊卡"]))
        catalog=mode_catalog(bundle("16.24"),ranks,"16.24")
        self.assertEqual(set(catalog),{"钢化你心","补充验证","当前特殊卡"})
        ranks["opgg"]["version"]="16.23"
        self.assertEqual(set(mode_catalog(bundle("16.24"),ranks,"16.24")),{"钢化你心"})
        self.assertFalse(mode_catalog(bundle("16.24",mode="classic"),ranks,"16.24"))

    def test_updated_threshold_unknown_mechanic_and_new_item_upgrade(self):
        self.install("17.1")
        h=self.h
        guide=analyze(dict(items=[1],augments=["钢化你心"]),{},{},h.catalog,h.items,h.meta)
        self.assertIn("375",guide["quest"])
        self.assertFalse(version_rule(dict(name="艾卡西亚的陷落",description="参与击杀"),{}))
        self.assertEqual(version_rule(dict(name="升级：新装备",description="提升新装备的效果"),
                                      {"新装备":[]})["targets"],["新装备"])
        self.assertEqual(version_rule(dict(name="升级：新装备",description="效果已调整"),
                                      {"新装备":[]})["targets"],[])
        self.assertEqual(version_rule(dict(name="艾卡西亚的陷落",description="任务：持有甲和乙。奖励：获得虚空献祭。"),
                                      {"甲":[], "乙":[]})["parts"],["甲","乙"])

    def test_old_dictionary_cannot_overwrite_current_cache(self):
        self.h.sync("17.1")
        with patch.object(stats,"fetch",return_value=bundle("16.24")):
            self.h._fetch(("dictionary",0),"")
        self.h.poll()
        self.assertFalse((stats.CACHE/"dictionary-0.json").exists())
        self.assertFalse(self.h.ready)

if __name__ == "__main__":
    unittest.main()
