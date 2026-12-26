"""模拟正式版元数据、跳转和流式下载，不联网或运行下载的文件。"""
import hashlib
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch

import requests

import app_release as updates


class DownloadTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        mock = patch("app_release.requests.Session")
        self.addCleanup(mock.stop)
        self.session = mock.start().return_value.__enter__.return_value
        self.cancel = Event()
        self.report = []
        self.version = "9.3.2"
        self.name = "Haido-Setup-9.3.2.exe"
        self.url = "https://github.com/ChenWeiyao/HYKES-ASSISTANT/releases/download/v9.3.2/"+self.name
        self.cdn = "https://release-assets.githubusercontent.com/pub/asset?example=1"
        self.sha = hashlib.sha256(b"abcdef").hexdigest()
        self.asset = dict(name=self.name, browser_download_url=self.url, state="uploaded",
                          size=6, digest="sha256:"+self.sha)
        self.release = dict(tag_name="v"+self.version, draft=False, prerelease=False,
                            assets=[self.asset])
        self.meta = Mock(status_code=200)
        self.meta.json.return_value = self.release
        self.redirect = Mock(status_code=302,headers={"Location":self.cdn})
        self.response = Mock(status_code=200)
        self.response.iter_content.return_value = [b"ab", b"c", b"def"]
        self.session.get.side_effect = [self.meta,self.redirect,self.response]

    def download(self):
        return updates.download_update(self.version,self.folder,self.report.append,self.cancel)

    def test_download_verifies_digest_before_reporting_completion(self):
        path,digest = self.download()
        self.assertEqual(path,self.folder/self.name)
        self.assertEqual(path.read_bytes(),b"abcdef")
        self.assertEqual(digest,self.sha)
        self.assertEqual(self.report,[0,33,50,99,100])
        self.assertEqual(list(self.folder.iterdir()),[path])
        self.assertFalse(self.session.trust_env)
        calls = self.session.get.call_args_list
        self.assertEqual([call.args[0] for call in calls],[updates._LATEST,self.url,self.cdn])
        self.assertTrue(all(call.kwargs["allow_redirects"] is False for call in calls))
        self.redirect.close.assert_called_once()
        self.response.close.assert_called_once()

    def test_wrong_release_and_downgrade_do_not_request_file(self):
        for tag in ("v1.0.1", "v"+updates.VERSION, "v8.2.1-beta", "v9.3.3"):
            self.release["tag_name"] = tag
            self.session.get.side_effect = [self.meta]
            self.version = tag[1:] if tag!="v9.3.3" else "9.3.2"
            with self.subTest(tag=tag),self.assertRaises(updates.UpdateError):
                self.download()
        self.assertFalse(list(self.folder.iterdir()))

    def test_bad_assets_are_never_fetched(self):
        for assets in (None, [], [self.asset]*2, [dict(self.asset,name="../a.exe")],
                       [dict(self.asset,digest=None)], [dict(self.asset,digest="sha256:123")],
                       [dict(self.asset,state="new")], [dict(self.asset,size=True)],
                       [dict(self.asset,size=0)], [dict(self.asset,size=updates._MAX_BYTES+1)],
                       [dict(self.asset,browser_download_url=self.url+"?extra")],
                       [dict(self.asset,browser_download_url=self.url.replace("ChenWeiyao","other"))]):
            self.release["assets"] = assets
            self.session.get.side_effect = [self.meta]
            with self.subTest(assets=assets),self.assertRaises(updates.UpdateError):
                self.download()
        self.assertFalse(list(self.folder.iterdir()))

    def test_unsafe_redirects_and_loops_stop_before_next_hop(self):
        host = "release-assets.githubusercontent.com"
        for url in ("", "http://"+host+"/a", "https://"+host+".other/a",
                    "https://"+host+"@other/a", "//"+host+"/a",
                    "https://github.com/other", "https://"+host+":8000/a"):
            self.redirect.headers["Location"] = url
            self.session.get.side_effect = [self.meta,self.redirect]
            with self.subTest(url=url),self.assertRaises(updates.UpdateError):
                self.download()
        self.redirect.headers["Location"] = self.cdn
        self.session.get.side_effect = [self.meta]+[self.redirect]*4
        with self.assertRaises(updates.UpdateError):
            self.download()
        self.assertFalse(list(self.folder.iterdir()))

    def test_failure_preserves_previous_file_and_removes_part(self):
        previous = self.folder/self.name
        previous.write_bytes(b"previous")
        for chunks in ([b"abcdefg"],[b"abc"],[b"123456"],requests.Timeout()):
            # 短读和网络超时会从其他线路重新下载。全部线路失败也要保留原文件。
            self.session.get.side_effect = [self.meta,self.response]+[requests.Timeout()]*len(updates._MIRRORS)
            self.response.iter_content.side_effect = lambda _: chunks
            if isinstance(chunks,Exception):
                self.response.iter_content.side_effect = chunks
            with self.subTest(chunks=chunks),self.assertRaises(updates.UpdateError):
                self.download()
            self.assertEqual(previous.read_bytes(),b"previous")
            self.assertEqual(list(self.folder.iterdir()),[previous])
            self.assertNotIn(100,self.report)

    def test_cancel_before_request_and_during_stream(self):
        self.cancel.set()
        with self.assertRaises(updates.UpdateCancelled):
            self.download()
        self.session.get.assert_not_called()
        self.cancel.clear()

        def chunks(size):
            yield b"abc"
            self.cancel.set()
            yield b"def"

        self.response.iter_content.side_effect = chunks
        with self.assertRaises(updates.UpdateCancelled):
            self.download()
        self.assertNotIn(100,self.report)
        self.assertFalse(list(self.folder.iterdir()))
        self.response.close.assert_called_once()
