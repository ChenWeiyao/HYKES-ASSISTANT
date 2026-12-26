"""离线核对 ARAMKit 资源快照、模式统计名单和主动刷新。"""
from concurrent.futures import ThreadPoolExecutor
import json
import unittest
from unittest.mock import call, patch

import requests
from bs4 import BeautifulSoup
import sources_world as world


def manifest(version):
    return ('aramKitDataVersions:{latest:"VER",versions:[{version:"VER",dataPath:"data/VER-abc",'
            'resourcePath:"resources/VER-def",dataDate:"2026-12-25"}]}').replace("VER", version)


PATCH = world._parse_patch(manifest("16.24"))


def resources(path, name):
    if path != PATCH.resources:
        raise AssertionError(f"读取了其他快照 {path}")
    if name == "augments":
        return {1: {"name": "甲", "rarity": "gold"}, 2: {"name": "乙"}, 3: {"name": "丙"}}
    if name == "items":
        return {0: {"name": "无鞋子"}, 20: {"name": "装备", "from": ["2", "2"],
                                          "categories": ["OnHit"], "icon": "assets/item/20-ab.webp"}}
    raise AssertionError(name)


class TestPatchSources(unittest.TestCase):
    @patch("sources_world._op_heroes", return_value=[{"id": 11}])
    @patch("sources_world.get_page")
    def test_standard_names_from_opgg_sibling_only(self, get, heroes):
        title = "<title>海克斯大乱斗 16.24 版本梯队</title>"
        card = '<div><div><img src="/aram-augment/1.png" alt=""><svg></svg></div><strong>钢化你心</strong></div>'
        page = title + card*2 + card.replace("钢化你心", " 尖端发明家 ") + """
            <div><div><img src="/item/1.png"></div><strong>心之钢</strong></div>
            <div><div><img src="/aram-augment/2.png" alt="忽略"></div><span>说明</span><strong>别处</strong></div>"""
        get.return_value = BeautifulSoup(page, "lxml")
        result = world.OpGG().ranking()
        self.assertEqual(result["standard_names"], ["钢化你心", "尖端发明家"])
        self.assertEqual(result["rows"], [{"id": 11}])
        self.assertEqual(result["version"], "16.24")
        get.return_value = BeautifulSoup(title, "lxml")
        self.assertEqual(world.OpGG().ranking()["standard_names"], [])

    @patch("sources_world._read")
    @patch("sources_world._resource", side_effect=resources)
    @patch("sources_world._patch", return_value=PATCH)
    def test_one_snapshot_for_dictionary_and_rankings(self, current, resource, read):
        read.return_value = json.dumps({"all": [{"id": 2, "sampleCount": 12}]})
        actual = world.get_dictionary()
        current.assert_called_once_with()
        self.assertEqual(resource.call_args_list, [call(PATCH.resources, "augments"), call(PATCH.resources, "items")])
        read.assert_called_once_with(f"{world.DATA}/{PATCH.data}/stats/all/augment-rankings.json")
        self.assertEqual(actual, dict(version=PATCH.version, date=PATCH.date, resources=PATCH.resources,
                                     mode="aram-mayhem", catalog=world.get_augments(), items=world.get_items(),
                                     meta=world.get_item_meta(), item_icons=world.get_item_icons(), active_ids=[2]))
        self.assertEqual(len(actual["catalog"]), 3)
        self.assertEqual(actual["meta"][20]["from"], [2, 2])

    @patch("sources_world._resource", side_effect=resources)
    @patch("sources_world._patch", return_value=PATCH)
    def test_only_valid_all_stage_samples(self, current, resource):
        rows = [{"id": 3, "sampleCount": 40}, {"id": 2, "sampleCount": 100}, {"id": 3, "sampleCount": 1},
                {"id": 4, "sampleCount": 30}, {"id": 1, "sampleCount": 0}, {"id": 1, "sampleCount": -1},
                {"id": 1, "sampleCount": True}, {"id": 1, "sampleCount": "20"}, {"id": 1},
                {"id": True, "sampleCount": 1}, {"id": "1", "sampleCount": 100}, {}, None]
        stats = {"all": rows, "stages": {"2": [{"id": 1, "sampleCount": 100}]}}
        with patch.object(world._Patch, "stats", return_value=stats):
            self.assertEqual(world.get_dictionary()["active_ids"], [2, 3])

    @patch("sources_world._resource", side_effect=resources)
    @patch("sources_world._patch", return_value=PATCH)
    def test_missing_rankings_preserve_dictionary_without_inferring_activity(self, current, resource):
        for response in (requests.Timeout(), ValueError(), {}, {"all": []}, {"all": 1}, None, []):
            with self.subTest(response=response), patch.object(world._Patch, "stats", side_effect=[response]):
                result = world.get_dictionary()
                self.assertNotIn("active_ids", result)
                self.assertEqual(len(result["catalog"]), 3)
                self.assertEqual(result["items"], {20: "装备"})

    @patch("sources_world._read", side_effect=[manifest("16.24"), manifest("16.25")])
    def test_invalidate_during_dictionary_read(self, read):
        with patch.object(world, "_current", None), patch.object(world, "_expires", 0):
            def changing_resource(path, name):
                if name == "augments":
                    world.invalidate_patch()
                return resources(path, name)
            with patch.object(world, "_resource", side_effect=changing_resource), \
                 patch.object(world._Patch, "stats", return_value={"all": []}):
                self.assertEqual(world.get_dictionary()["version"], "16.24")
                read.assert_called_once_with(world.ARAM)
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(world._patch) for _ in range(10)]
                self.assertEqual([f.result().version for f in futures], ["16.25"]*10)
            self.assertEqual(read.call_args_list, [call(world.ARAM)]*2)

    @patch("sources_world._read", side_effect=[requests.Timeout(), manifest("16.25")])
    def test_failure_after_invalidation_does_not_restore_stale_version(self, read):
        with patch.object(world, "_current", PATCH), patch.object(world, "_expires", float("inf")):
            self.assertEqual(world._patch(), PATCH)
            world.invalidate_patch()
            with self.assertRaises(requests.Timeout):
                world._patch()
            self.assertEqual(world._patch().version, "16.25")
            self.assertEqual(read.call_count, 2)


if __name__ == "__main__":
    unittest.main()
