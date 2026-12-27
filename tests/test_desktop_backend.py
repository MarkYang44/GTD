"""Desktop API contracts without an external network or native window."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from desktop_backend import create_desktop_app
from media_sources import cookie_input
from web_runtime import get_runtime
from yt_dlp import YoutubeDL


class DesktopBackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.data = self.root / "GTD 桌面 data"
        self.downloads = self.root / "My Downloads 下载" / "GTD"
        self.app = create_desktop_app(self.data, self.downloads, "secret")
        self.client = self.app.test_client()
        self.auth = {"Host": "127.0.0.1:51234", "Authorization": "Bearer secret"}
        self.addCleanup(get_runtime(self.app).task_manager.shutdown)

    def test_backend_auth_and_allowed_routes(self):
        self.assertEqual(self.client.get("/api/batches").status_code, 403)
        self.assertEqual(self.client.get("/api/batches", headers={
            **self.auth, "Origin": "https://example.org",
        }).status_code, 403)
        self.assertEqual(self.client.get("/api/batches", headers={
            **self.auth, "Host": "example.org",
        }).status_code, 403)
        self.assertEqual(self.client.get("/api/batches", headers=self.auth).json, {"batches": []})
        self.assertEqual(self.client.get("/", headers=self.auth).status_code, 404)
        self.assertEqual(self.client.post("/api/select-directory", headers=self.auth).status_code, 404)

    def test_private_library_subscriptions_session_and_settings(self):
        activity, library, subs = ("/api/desktop/" + path for path in ("activity", "library", "subscriptions"))
        for path in (activity, library, subs):
            self.assertEqual(self.client.get(path).status_code, 403)
            self.assertEqual(self.client.get(path, headers={**self.auth,"Origin":"null"}).status_code, 403)
        self.assertEqual(self.client.get(activity, headers=self.auth).json,
                         dict(active=0, queued=0, failed=0, completed=0, updates=0))
        self.assertEqual(self.client.get(library, headers=self.auth).json, {"items":[]})
        for path in (library, subs):
            self.assertEqual(self.client.post(path, headers=self.auth, json=[]).status_code, 400)
        settings = "/api/desktop/settings"
        self.assertFalse(self.client.get(settings, headers=self.auth).json["background"])
        self.assertEqual(self.client.post(settings, headers=self.auth, json={"background":"yes"}).status_code, 400)
        enabled = self.client.post(settings, headers=self.auth, json={"background":True,"notifications":True})
        self.assertTrue(enabled.json["notifications"])
        body = dict(action="add", url="https://youtube.com/@PublicChannel", auto=False, interval=60,
                    profile=dict(name="Source", download_dir=str(self.downloads), media_type="audio", audio_format="source"))
        saved = self.client.post(subs, headers=self.auth, json=body)
        self.assertEqual(saved.status_code, 200)
        row, = saved.json["items"]
        self.assertFalse(row["initialized"])
        self.assertEqual(self.client.post(subs, headers=self.auth, json=body).status_code, 400)
        self.assertEqual(self.client.get("/api/batches", headers=self.auth).json["feeds"]["pending"], 0)
        other = create_desktop_app(self.data, self.downloads, "secret")
        self.addCleanup(get_runtime(other).task_manager.shutdown)
        client = other.test_client()
        self.assertTrue(client.get(settings, headers=self.auth).json["background"])
        self.assertEqual(client.get(subs, headers=self.auth).json["items"], [row])
        self.assertFalse(client.post(subs, headers=self.auth, json=dict(action="remove",id=row["id"])).json["items"])

    def test_settings_save_atomically_and_validate_directory(self):
        path = "/api/desktop/settings"
        response = self.client.get(path, headers=self.auth)
        self.assertEqual(response.json["default_download_dir"], str(self.downloads))
        self.assertEqual(response.json["data_dir"], str(self.data))
        invalid = self.root / "file"
        invalid.touch()
        response = self.client.post(path, headers=self.auth, json={
            "theme": "light", "download_dir": str(invalid),
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(path, headers=self.auth).json["theme"], "system")
        target = self.root / "Custom 下载"
        response = self.client.post(path, headers=self.auth, json={
            "theme": "light", "language": "zh", "download_dir": str(target),
        })
        self.assertEqual(response.status_code, 200)
        recreated = create_desktop_app(self.data, self.downloads, "secret")
        self.assertEqual(recreated.test_client().get(path, headers=self.auth).json["download_dir"], str(target))
        self.assertEqual(response.json["theme"], "light")

    def test_cookie_check_is_private_and_only_accepts_links_or_known_platforms(self):
        path = "/api/desktop/cookie-check"
        self.assertEqual(self.client.post(path, json={"platforms": ["youtube"]}).status_code, 403)
        for data in (None, {}, {"inputs": [None]}, {"inputs": ["a"] * 21}, {"platforms": []},
                     {"platforms": ["https://example.org/"]}, {"inputs": ["a"], "platforms": ["youtube"]}):
            self.assertEqual(self.client.post(path, headers=self.auth, json=data).status_code, 400)

    @patch("desktop_cookie_check.requests.get")
    def test_cookie_check_filters_domains_paths_and_duplicate_platforms(self, get):
        cookies = self.data / "cookies"
        (cookies / "youtube_cookies.txt").write_text(
            "# Netscape HTTP Cookie File\n"
            "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tactive\n"
            ".youtube.com\tTRUE\t/private\tTRUE\t0\tSID\twrong-path\n"
            ".youtube.com\tTRUE\t/\tTRUE\t1\tSAPISID\told\n"
            ".youtube.com.evil.org\tTRUE\t/\tTRUE\t0\tSID\twrong-site\n"
            ".youtube.com\tTRUE\t/\tTRUE\t0\tSSID\tbad;other=1\n"
            ".youtube.com\tTRUE\t/\tTRUE\t0\tother\tunrelated\n")
        (cookies / "instagram_cookies.txt").write_text(
            "# HTTP Cookie File\n.instagram.com\tTRUE\t/\tTRUE\t1\tsessionid\told\n")
        get.return_value.status_code = 200
        get.return_value.content = b'{"LOGGED_IN":true}'
        response = self.client.post("/api/desktop/cookie-check", headers=self.auth, json={"inputs": [
            "Watch https://youtu.be/abcdefghijk", "https://www.youtube.com/playlist?list=demo",
            "https://instagram.com/reel/demo", "https://b23.tv/demo", "https://example.org",
        ]})
        self.assertEqual(response.json, {"checks": [
            {"platform": "youtube", "status": "valid"}, {"platform": "instagram", "status": "expired"},
            {"platform": "bilibili", "status": "missing"},
        ]})
        get.assert_called_once_with("https://www.youtube.com/", headers={}, cookies={"SID": "active"},
                                    allow_redirects=False, timeout=4)

    @patch("desktop_cookie_check.requests.get")
    def test_cookie_check_distinguishes_signed_out_from_inconclusive(self, get):
        from desktop_cookie_check import requests
        path = "/api/desktop/cookie-check"
        for service, key in [("bilibili", "SESSDATA"), ("instagram", "sessionid"), ("youtube", "SID")]:
            (self.data / "cookies" / f"{service}_cookies.txt").write_text(
                f"# Netscape HTTP Cookie File\n.{service}.com\tTRUE\t/\tTRUE\t\t{key}\tlocal\n")
        for name, code, data, expected in [
            ("bilibili", 200, {"code": 0, "data": {"isLogin": True}}, "valid"),
            ("bilibili", 200, {"code": -101}, "signed_out"),
            ("bilibili", 200, {"code": -412}, "unknown"),
            ("instagram", 200, {"user": {"pk": 12}, "status": "ok"}, "valid"),
            ("instagram", 302, {"location": "https://www.instagram.com/accounts/login/?next=/"}, "signed_out"),
            ("instagram", 302, {"location": "https://other.test/accounts/login/"}, "unknown"),
            ("instagram", 403, {"message": "login_required"}, "signed_out"),
            ("instagram", 403, {"message": "challenge_required"}, "unknown"),
            ("youtube", 200, b'{"LOGGED_IN": false}', "signed_out"),
            ("youtube", 200, b'consent', "unknown"),
            ("youtube", 429, b'{"LOGGED_IN":false}', "unknown"),
        ]:
            with self.subTest(name=name, code=code, data=data):
                get.return_value.status_code = code
                get.return_value.content = get.return_value.headers = get.return_value.json.return_value = data
                self.assertEqual(self.client.post(path, headers=self.auth, json={"platforms": [name]}).json,
                                 {"checks": [{"platform": name, "status": expected}]})
        get.side_effect = requests.RequestsError("never expose this")
        self.assertEqual(self.client.post(path, headers=self.auth, json={"platforms": ["youtube"]}).json,
                         {"checks": [{"platform": "youtube", "status": "unknown"}]})

    @patch("desktop_cookie_check.requests.get")
    def test_validated_import_preserves_previous_file_until_confirmed(self, get):
        target = self.data / "cookies" / "youtube_cookies.txt"
        target.write_text("original")
        candidate = self.root / "校验.txt"
        body = {"platform": "youtube", "path": str(candidate)}
        def submit():
            return self.client.post("/api/desktop/cookies", headers=self.auth, json=body).json
        candidate.write_text("# HTTP Cookie File\n.bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\tother\n")
        self.assertEqual(submit(), {"rejected": "invalid"})
        get.assert_not_called()
        body["validate"] = False
        candidate.write_text("# HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t1\tSID\texpired\n")
        self.assertEqual(submit(), {"rejected": "expired"})
        get.assert_not_called()
        candidate.write_text("# HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tnew\n")
        get.return_value.status_code = 429
        self.assertEqual(submit(), {"rejected": "unknown"})
        body["validate"] = True
        get.return_value.status_code = 200
        get.return_value.content = b'{"LOGGED_IN":false}'
        self.assertEqual(submit(), {"rejected": "signed_out"})
        self.assertEqual(self.client.post("/api/desktop/cookies", headers=self.auth,
                                          json={"platform": "youtube"}).status_code, 400)
        self.assertEqual(target.read_text(), "original")
        get.return_value.content = b'{"LOGGED_IN":true}'
        self.assertTrue(submit()["cookies"]["youtube"])
        self.assertEqual(target.read_text(), candidate.read_text())

    @patch("desktop_cookie_check.requests.get")
    def test_cookie_import_validates_and_keeps_private_copy(self, get):
        get.return_value.status_code = 200
        get.return_value.content = b'{"LOGGED_IN":true}'
        path = "/api/desktop/cookies"
        cookie = self.root / "导出 cookies.txt"
        cookie.write_text("test", encoding="utf-8")
        self.assertEqual(self.client.post(path, headers=self.auth, json={
            "platform": "youtube", "path": str(cookie),
        }).status_code, 400)
        cookie.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tvalue\n",
                          encoding="utf-8")
        imported = self.client.post(path, headers=self.auth, json={"platform": "youtube", "path": str(cookie)})
        self.assertTrue(imported.json["cookies"]["youtube"])
        self.assertNotIn("value", imported.get_data(as_text=True))
        copy = self.data / "cookies" / "youtube_cookies.txt"
        self.assertEqual(copy.read_bytes(), cookie.read_bytes())
        if os.name != "nt":
            self.assertEqual(copy.stat().st_mode & 0o077, 0)
        with patch.dict(os.environ, {"GTD_COOKIE_DIR": str(copy.parent)}):
            snapshot = cookie_input(copy)
            with YoutubeDL({"cookiefile": snapshot, "quiet": True}) as downloader:
                self.assertEqual(downloader.cookiejar.get_cookie_header("https://www.youtube.com"), "SID=value")
                removed = self.client.post(path, headers=self.auth, json={"platform": "youtube", "path": None})
                self.assertFalse(removed.json["cookies"]["youtube"])
        self.assertFalse(copy.exists())
        self.assertTrue(cookie.exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg tools")
    def test_native_file_extraction_and_restart_history(self):
        source = self.root / "本地 clip.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64:r=10",
                        "-f", "lavfi", "-i", "sine=frequency=440", "-t", "0.5",
                        "-c:v", "mpeg4", "-c:a", "aac", str(source)], check=True)
        result = self.client.post("/api/desktop/extract", headers=self.auth, json={
            "path": str(source), "audio_format": "mp3",
        })
        self.assertEqual(result.status_code, 202, result.get_data(as_text=True))
        batch_id = result.json["batch_id"]
        self.assertTrue(get_runtime(self.app).task_manager.wait_for_idle(20))
        path = f"/api/batch/{batch_id}"
        batch = self.client.get(path, headers=self.auth).json
        task = batch["tasks"][0]
        self.assertEqual(task["status"], "completed", task)
        output = Path(task["result"]["filepath"])
        self.assertEqual(output.parent, self.downloads)
        self.assertEqual(output.suffix, ".mp3")
        self.assertTrue(output.is_file())
        self.assertTrue(source.is_file())
        recreated = create_desktop_app(self.data, self.downloads, "secret")
        self.addCleanup(get_runtime(recreated).task_manager.shutdown)
        self.assertTrue(recreated.test_client().get(path, headers=self.auth).json["tasks"][0]["result"]["local_extraction"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg tools")
    def test_private_media_inspection_and_reference(self):
        from tests.media_fixture import sample
        path = self.root / "文件 one.mp4"
        sample(path)
        inspect, export = "/api/desktop/media", "/api/desktop/extract"
        body = {"path": str(path)}
        self.assertEqual(self.client.post(inspect, json=body).status_code, 403)
        self.assertEqual(self.client.post("/api/extract-audio/inspect", headers=self.auth, json=body).status_code, 404)
        info = self.client.post(inspect, json=body, headers=self.auth).json
        self.assertEqual(len(info["tracks"]), 2)
        self.assertTrue(info["frame"])
        body.update(stamp=info["stamp"], media_type="video", options={"crop": "1:1", "tracks": "mute"})
        result = self.client.post(export, headers=self.auth, json=body)
        self.assertEqual(result.status_code, 202, result.json)
        runtime = get_runtime(self.app)
        self.assertTrue(runtime.task_manager.wait_for_idle(25))
        self.assertFalse(list(runtime.upload_store.root.glob("*.bin")))
        item, = self.client.get("/api/desktop/library", headers=self.auth).json["items"]
        self.assertTrue(Path(item["path"]).is_file())
        self.assertEqual(item["media_type"], "video")
        path.write_bytes(b"changed")
        self.assertEqual(self.client.post(export, headers=self.auth, json=body).json["error_code"], "INPUT_CHANGED")
        self.assertEqual(len(list(runtime.upload_store.root.glob("*.json"))), 1)

    def test_bulk_conflicts_are_reported_individually(self):
        result = self.client.post("/api/desktop/batch-action", headers=self.auth, json={
            "action": "cancel", "tasks": [{"batch_id": "missing", "task_id": "task"}],
        })
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["succeeded"], 0)
        self.assertEqual(result.json["errors"][0]["task_id"], "task")

    def test_sidecar_exits_when_parent_closes_stdin(self):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", 0))
            except PermissionError:
                self.skipTest("environment does not allow loopback listeners")
        script = Path(__file__).resolve().parent.parent / "desktop_backend.py"
        startup = """
import faulthandler
import runpy
import socket
import sys

def unexpected_dns_lookup(*args):
    raise AssertionError("Starting a loopback listener must not require reverse DNS")

faulthandler.dump_traceback_later(8)
socket.getfqdn = unexpected_dns_lookup
runpy.run_path(sys.argv.pop(1), run_name="__main__")
"""
        with subprocess.Popen([sys.executable, "-c", startup, str(script), "--data-dir", str(self.data),
                               "--download-dir", str(self.downloads)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as child:
            try:
                # The token and EOF use the same pipe even during startup.
                stdout, stderr = child.communicate(b"test-token\n", timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                stdout, stderr = child.communicate()
                self.fail(f"Sidecar did not exit after EOF. stdout={stdout!r} stderr={stderr!r}")
            self.assertEqual(child.returncode, 0, stderr.decode("utf-8", errors="replace"))
            self.assertRegex(stdout, rb"^GTD_READY [0-9]+\r?\n$")
