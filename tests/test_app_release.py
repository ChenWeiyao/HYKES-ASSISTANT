"""用模拟 GitHub 响应验证手动检查更新。"""
import unittest
from unittest.mock import patch

import requests

import app_release


class ReleaseCheckTest(unittest.TestCase):
    def setUp(self):
        mock = patch("app_release.requests.Session")
        self.addCleanup(mock.stop)
        self.session = mock.start().return_value.__enter__.return_value
        self.response = self.session.get.return_value
        self.response.status_code = 200
        self.release = dict(tag_name="v1.0.0", draft=False, prerelease=False)
        self.response.json.return_value = self.release

    def test_reads_only_the_public_latest_endpoint(self):
        app_release.check_latest()
        self.assertIs(self.session.trust_env, False)
        self.session.get.assert_called_once_with(
            "https://api.github.com/repos/ChenWeiyao/HYKES-ASSISTANT/releases/latest",
            timeout=(3, 5), allow_redirects=False, headers={"Accept": "application/vnd.github+json"})

    @patch.object(app_release, "VERSION", "1.9.11")
    def test_numeric_comparison(self):
        for tag, expected in (("v1.9.11", "current"), ("v1.9.9", "current"),
                              ("v1.10.0", "new"), ("2.0.0", "new"), ("v1.9.12", "new")):
            with self.subTest(tag=tag):
                self.release["tag_name"] = tag
                self.assertEqual(app_release.check_latest(), (expected, tag.removeprefix("v")))

    def test_ignores_drafts_prereleases_and_malformed_responses(self):
        for body in (None, [], {}, {"tag_name": "v3.0.0"}, dict(self.release, draft=True),
                     dict(self.release, prerelease=True)):
            self.response.json.return_value = body
            self.assertEqual(app_release.check_latest(), ("error", ""))
        self.response.json.return_value = self.release
        for tag in (None, 1, "", "v1.2", "v01.2.3", "v1.0.0-beta.1", "v1.2.3\n", "https://example.org"):
            self.release["tag_name"] = tag
            self.assertEqual(app_release.check_latest(), ("error", ""))

    def test_http_errors_and_redirects(self):
        for status in (301, 403, 404, 429, 503):
            self.response.status_code = status
            self.assertEqual(app_release.check_latest(), ("error", ""))
        self.response.json.assert_not_called()

    def test_offline_and_invalid_json(self):
        self.response.json.side_effect = ValueError("invalid JSON")
        self.assertEqual(app_release.check_latest(), ("error", ""))
        for exc in (requests.Timeout(), requests.ConnectionError()):
            self.session.get.side_effect = exc
            self.assertEqual(app_release.check_latest(), ("error", ""))
