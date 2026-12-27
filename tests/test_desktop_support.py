"""Desktop support tools must stay useful offline and never forward task data."""
from pathlib import Path
import json
import os
from subprocess import TimeoutExpired, CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError, URLError

from desktop_backend import create_desktop_app
import desktop_support as support
from web_runtime import get_runtime


class DesktopSupportTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.dir = Path(root.name) / "private-name 输出"
        self.dir.mkdir()
        self.app = create_desktop_app(Path(root.name) / "data", self.dir, "test")
        self.manager = get_runtime(self.app).task_manager
        self.addCleanup(self.manager.shutdown)
        self.client = self.app.test_client()
        self.auth = {"Authorization": "Bearer test", "Host": "127.0.0.1"}
        env = patch.dict(os.environ, GTD_DESKTOP_VERSION="0.2.7")
        env.start()
        self.addCleanup(env.stop)

    def test_support_endpoints_require_local_token_and_never_accept_a_target(self):
        for name in ("diagnostics", "updates"):
            url = "/api/desktop/" + name
            self.assertEqual(self.client.post(url, json={}).status_code, 403)
            self.assertEqual(self.client.post(url, json={}, headers={**self.auth, "Origin": "null"}).status_code, 403)
            for bad in ({"url": "https://example.org"}, {"path": str(self.dir)}, ["invalid"]):
                self.assertEqual(self.client.post(url, json=bad, headers=self.auth).status_code, 400)

    def test_local_probe_isolated_failures_without_raw_output(self):
        with patch.object(support, "_fetch_tag", side_effect=AssertionError("unexpected network")), \
             patch.object(support, "_executable", return_value="tool"), \
             patch("desktop_support.subprocess.run", side_effect=[
                CompletedProcess([], 0, b"ffmpeg version 7.1.2-custom private-name\n"),
                TimeoutExpired(["tool"], 3), OSError("private-name"),
                CompletedProcess([], 1, b"aria2 version 9.99.1"),
             ]):
            response = self.client.post("/api/desktop/diagnostics", json={}, headers=self.auth)
        self.assertEqual(response.status_code, 200)
        data = response.json
        self.assertEqual(data["current"], "0.2.7")
        self.assertEqual(data["tools"], {"ffmpeg": "7.1.2", "ffprobe": None, "node": None, "aria2c": None})
        self.assertTrue(data["engine"])
        self.assertEqual(data["folder"]["status"], "writable")
        self.assertNotIn("private-name", response.get_data(as_text=True))
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_failed_task_includes_only_public_fields_and_its_folder(self):
        batch = {"download_dir": str(self.dir), "tasks": [{
            "id": "b"*32, "platform": "youtube", "media_type": "video",
            "error": {"error_code": "MEDIA_FORBIDDEN", "message": "Cookie: private-name"},
            "attempts": [{"error": {"technical_detail": "private-name"}}],
            "title": "private-name", "url": "https://example.org/?token=secret",
        }]}
        body = {"batch_id": "a"*32, "task_id": "b"*32}
        with patch.object(self.manager, "snapshot", return_value=batch), \
             patch("desktop_support._probe_tool", return_value="1.0"), \
             patch("desktop_support.NamedTemporaryFile", side_effect=PermissionError("private-name")):
            response = self.client.post("/api/desktop/diagnostics", json=body, headers=self.auth)
        self.assertEqual(response.json["task"], {"platform": "youtube", "media_type": "video",
                         "error_code": "MEDIA_FORBIDDEN", "attempts": 1})
        self.assertEqual(response.json["folder"]["status"], "blocked")
        for word in ("private-name", "token", "example.org", "Cookie:", *body.values()):
            self.assertNotIn(word, response.get_data(as_text=True))
        self.assertEqual(self.client.post("/api/desktop/diagnostics", json=body, headers=self.auth).status_code, 404)

    def test_updates_are_explicit_independent_and_numeric(self):
        def fetch(repo):
            return {"MarkYang44/GTD": "v0.2.10", "yt-dlp/yt-dlp": "2026.09.29"}[repo]
        with patch.object(support, "_fetch_tag", side_effect=fetch) as req, \
             patch.object(support, "ENGINE", "2026.9.29"):
            self.client.get("/api/desktop/settings", headers=self.auth)
            self.assertFalse(req.called)
            result = self.client.post("/api/desktop/updates", json={}, headers=self.auth).json
        self.assertEqual(result["app"], {"current": "0.2.7", "latest": "v0.2.10", "status": "available"})
        self.assertEqual(result["engine"]["status"], "current")
        self.assertEqual(req.call_count, 2)

    def test_offline_rate_limit_invalid_and_newer_local(self):
        for failure, status in [
                (URLError("private-name"), "offline"),
                (HTTPError("secret", 429, "private-name", {}, None), "limited"),
                (HTTPError("secret", 404, "private-name", {}, None), "unavailable"),
                (ValueError("private-name"), "invalid"),
        ]:
            with patch.object(support, "_fetch_tag", side_effect=["v0.2.6", failure]):
                data = support.check_updates()
            self.assertEqual(data["app"]["status"], "current")
            self.assertEqual(data["engine"]["status"], status)
            self.assertNotIn("private-name", json.dumps(data))

    def test_github_response_is_bounded_and_untrusted_release_data_is_rejected(self):
        response = MagicMock()
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response
        with patch("desktop_support.build_opener", return_value=opener):
            for bad in ({"tag_name": "v0.2.9", "draft": True}, {"tag_name": "v0.2.9", "prerelease": True},
                        {"tag_name": "v0.2.10/../../private"}, {"tag_name": "v0.2.8-rc.1"}, [], {}):
                response.read.return_value = json.dumps(bad).encode()
                self.assertEqual(support.check_updates()["app"]["status"], "invalid")
            response.read.return_value = json.dumps({"tag_name": "v0.2.10", "draft": False, "prerelease": False,
                                                     "html_url": "https://example.org"}).encode()
            result = support.check_updates()
            self.assertEqual(result["app"]["status"], "available")
            self.assertNotIn("example.org", json.dumps(result))
            self.assertTrue(response.read.call_args.args[0] <= 2 * 1024**2)
            call = opener.open.call_args
            self.assertLessEqual(call.kwargs["timeout"], 8)
            self.assertEqual(call.args[0].full_url, "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest")
            self.assertNotIn("Authorization", call.args[0].headers)
            self.assertNotIn("Cookie", call.args[0].headers)
