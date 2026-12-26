"""离线验证备用线路。只使用临时密钥、虚构域名与模拟安装包。"""
import base64
import hashlib
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch

import requests
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import app_release as updates
import update_manifest as manifest


FIRST = "https://relay.example/"
SECOND = "https://other.example/"
LATEST = updates._RELEASES + "/latest/download/Haido-Update.json"
CDN = "https://release-assets.githubusercontent.com/pub/asset?example=1"


def response(data=b"", status=200, location=None):
    r = Mock(status_code=status, headers={"Location": location} if location else {})
    r.iter_content.return_value = [data[:4], data[4:]]
    return r


class BackupUpdateTests(unittest.TestCase):
    def setUp(self):
        self.version = "1.0.7"
        self.name = "Haido-Setup-1.0.7.exe"
        self.url = updates._RELEASES + "/download/v1.0.7/" + self.name
        self.body = b"mock installer"
        self.sha = hashlib.sha256(self.body).hexdigest()
        self.key = Ed25519PrivateKey.generate()
        self.enterContext(patch.object(manifest, "PUBLIC_KEY", self.key.public_key().public_bytes_raw().hex()))
        self.enterContext(patch.object(updates, "VERSION", "1.0.6"))
        self.enterContext(patch.object(updates, "_MIRRORS", (FIRST, SECOND)))
        self.enterContext(patch("requests.utils.get_environ_proxies", return_value={}))
        sessions = self.enterContext(patch("app_release.requests.Session"))
        self.session = sessions.return_value.__enter__.return_value
        self.session.get.side_effect = self.get
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cancel = Event()
        self.progress = []
        self.calls = []
        self.routes = {updates._LATEST: requests.Timeout(), self.url: requests.ConnectionError()}

    def get(self, url, **kwargs):
        self.assertIs(kwargs.get("allow_redirects"), False)
        self.assertIs(self.session.trust_env, False)
        self.calls.append(url)
        self.assertIn(url, self.routes, "请求了未授权的地址")
        reply = self.routes[url]
        if isinstance(reply, Exception):
            raise reply
        return reply

    def signed(self, version=None):
        doc = dict(version=version or self.version, size=len(self.body), sha256=self.sha)
        signature = self.key.sign(manifest.message(**doc))
        return dict(doc, signature=base64.b64encode(signature).decode("ascii"))

    def metadata(self, version=None):
        return response(json.dumps(self.signed(version)).encode())

    def download(self):
        return updates.download_update(self.version, self.folder, self.progress.append, self.cancel)

    def test_github_unreachable_check_and_download_via_signed_release(self):
        self.routes[FIRST+LATEST] = response(status=302, location=FIRST+CDN)
        self.routes[FIRST+CDN] = self.metadata()
        self.routes[FIRST+self.url] = response(self.body)
        self.assertEqual(updates.check_latest(), ("new", self.version))
        path, digest = self.download()
        self.assertEqual((path, path.read_bytes(), digest), (self.folder/self.name, self.body, self.sha))
        self.assertIn(FIRST+self.url, self.calls)
        self.assertEqual(self.progress[-1], 100)
        self.assertEqual(list(self.folder.iterdir()), [path])

    def test_rate_limited_api_first_relay_down_second_reports_current(self):
        self.routes[updates._LATEST] = response(status=403)
        self.routes[FIRST+LATEST] = requests.ConnectionError()
        self.routes[SECOND+LATEST] = self.metadata(updates.VERSION)
        self.assertEqual(updates.check_latest(), ("current", updates.VERSION))
        self.assertEqual(self.calls, [updates._LATEST, FIRST+LATEST, SECOND+LATEST])

    def test_stale_relay_then_relative_redirect_to_tagged_manifest(self):
        tagged = updates._RELEASES + "/download/v1.0.7/Haido-Update.json"
        self.routes[FIRST+LATEST] = self.metadata("1.0.5")
        self.routes[SECOND+LATEST] = response(status=302, location="/"+tagged)
        self.routes[SECOND+tagged] = self.metadata()
        self.assertEqual(updates.check_latest(), ("new", self.version))
        self.assertEqual(self.calls[-2:], [SECOND+LATEST, SECOND+tagged])

    def test_oversized_but_correctly_signed_manifest_is_rejected(self):
        raw = json.dumps(self.signed()).encode() + b" "*4096
        for prefix in (FIRST, SECOND):
            self.routes[prefix+LATEST] = response(raw)
        self.assertEqual(updates.check_latest(), ("error", ""))

    def test_direct_metadata_cdn_timeout_restarts_file_with_original_digest(self):
        meta = response()
        asset = dict(name=self.name, state="uploaded", browser_download_url=self.url,
                     digest="sha256:"+self.sha, size=len(self.body))
        meta.json.return_value = dict(tag_name="v"+self.version, draft=False,
                                      prerelease=False, assets=[asset])
        self.routes[updates._LATEST] = meta
        self.routes[self.url] = response(status=302, location=CDN)

        def interrupted(*args, **kwargs):
            yield self.body[:4]
            raise requests.Timeout()

        self.routes[CDN] = response()
        self.routes[CDN].iter_content.side_effect = interrupted
        self.routes[FIRST+self.url] = response(self.body)
        path, digest = self.download()
        self.assertEqual(path.read_bytes(), self.body)
        self.assertEqual(digest, self.sha)
        self.assertEqual(self.calls, [updates._LATEST, self.url, CDN, FIRST+self.url])
        self.assertEqual(self.progress.count(100), 1)
        self.assertEqual(list(self.folder.iterdir()), [path])

    def test_invalid_signatures_and_untrusted_fields_never_trigger_download(self):
        doc = self.signed()
        for changes in (dict(signature=""), dict(signature="!"), dict(version="1.0.8"),
                        dict(size=1), dict(sha256="a"*64), dict(url="https://invalid.example/")):
            with self.subTest(changes=changes):
                bad = json.dumps(dict(doc, **changes)).encode()
                for prefix in (FIRST, SECOND):
                    self.routes[prefix+LATEST] = response(bad)
                self.assertEqual(updates.check_latest(), ("error", ""))
                with self.assertRaises(updates.UpdateError):
                    self.download()
        self.assertFalse(set(self.calls) - {updates._LATEST, FIRST+LATEST, SECOND+LATEST})
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_manifest_redirect_cannot_leave_its_relay_or_change_repository(self):
        for location in (SECOND+CDN, "https://relay.example.invalid/"+CDN, FIRST+"https://invalid.example/",
                         FIRST+"https://github.com/other/project/releases/download/v1.0.7/Haido-Update.json"):
            with self.subTest(location=location):
                self.routes[FIRST+LATEST] = response(status=302, location=location)
                self.routes[SECOND+LATEST] = requests.Timeout()
                self.assertEqual(updates.check_latest(), ("error", ""))
                self.assertNotIn(location, self.calls)

    def test_setup_redirect_never_forwards_to_another_domain(self):
        self.routes[FIRST+LATEST] = self.metadata()
        for prefix in (FIRST, SECOND):
            self.routes[prefix+self.url] = response(status=302, location="https://invalid.example/evil.exe")
        with self.assertRaises(updates.UpdateError):
            self.download()
        self.assertNotIn("https://invalid.example/evil.exe", self.calls)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_signed_old_or_changed_version_does_not_authorize_a_download(self):
        for version in ("1.0.5", "1.0.6", "1.0.8"):
            with self.subTest(version=version):
                for prefix in (FIRST, SECOND):
                    self.routes[prefix+LATEST] = self.metadata(version)
                with self.assertRaises(updates.UpdateError):
                    updates.download_update("1.0.7" if version=="1.0.8" else version,
                                            self.folder, self.progress.append, self.cancel)
        self.assertFalse(set(self.calls) - {updates._LATEST, FIRST+LATEST, SECOND+LATEST})

    def test_corrupt_relay_preserves_existing_file_and_removes_part(self):
        old = self.folder/self.name
        old.write_bytes(b"previous")
        for body in (self.body[:-1], self.body+b"x", b"x"*len(self.body)):
            with self.subTest(length=len(body)):
                for prefix in (FIRST, SECOND):
                    self.routes[prefix+LATEST] = self.metadata()
                    self.routes[prefix+self.url] = response(body)
                with self.assertRaises(updates.UpdateError):
                    self.download()
                self.assertEqual(old.read_bytes(), b"previous")
                self.assertEqual(list(self.folder.iterdir()), [old])
                self.assertNotIn(100, self.progress)

    def test_cancel_mid_relay_does_not_try_another_route(self):
        def interrupted(*args, **kwargs):
            yield self.body[:4]
            self.cancel.set()
            yield self.body[4:]

        self.routes[FIRST+LATEST] = self.metadata()
        self.routes[FIRST+self.url] = response()
        self.routes[FIRST+self.url].iter_content.side_effect = interrupted
        with self.assertRaises(updates.UpdateCancelled):
            self.download()
        self.assertEqual(self.calls[-1], FIRST+self.url)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertNotIn(100, self.progress)

    def test_cancel_during_manifest_stops_before_installers(self):
        def interrupted(*args, **kwargs):
            self.cancel.set()
            yield b"{}"

        self.routes[FIRST+LATEST] = response()
        self.routes[FIRST+LATEST].iter_content.side_effect = interrupted
        with self.assertRaises(updates.UpdateCancelled):
            self.download()
        self.assertEqual(self.calls, [updates._LATEST, FIRST+LATEST])
        self.assertEqual(list(self.folder.iterdir()), [])
