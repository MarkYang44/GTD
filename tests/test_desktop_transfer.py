"""Offline end-to-end transfer. Replace only the remote site's metadata provider."""
import contextlib
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase, skipUnless
from unittest.mock import patch

from yt_dlp.extractor.bilibili import BiliBiliIE
from yt_dlp.extractor.instagram import InstagramIE
from yt_dlp.extractor.youtube import YoutubeIE

from desktop_backend import create_desktop_app
from web_runtime import get_runtime


@skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires media tools")
class DesktopTransferTests(TestCase):
    def test_real_http_transfer_duplicate_file_and_repair(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        path = Path(root.name)
        output = path / "本地 test"
        sample = path / "sample.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=s=64x64:r=8",
                        "-f", "lavfi", "-i", "anullsrc", "-t", "0.5", "-c:v", "mpeg4", "-c:a", "aac",
                        str(sample)], check=True, timeout=20)
        content = {"/sample.mp4": sample.read_bytes()}
        transfers = []

        class MediaHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                transfers.append(self.path)
                payload = content[self.path]
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), MediaHandler)
        self.addCleanup(server.server_close)
        service = Thread(target=server.serve_forever, daemon=True)
        service.start()
        self.addCleanup(service.join, 5)
        self.addCleanup(server.shutdown)
        info = dict(id="test0000001", title="测试 clip", ext="mp4", vcodec="mpeg4", acodec="aac",
                    url=f"http://127.0.0.1:{server.server_port}/sample.mp4")
        app = create_desktop_app(path / "state", output, "local")
        manager = get_runtime(app).task_manager
        self.addCleanup(manager.shutdown)
        client = app.test_client()

        def post(endpoint, **body):
            result = client.post("/api/" + endpoint, json=body,
                                 headers={"Authorization": "Bearer local", "Host": "127.0.0.1"})
            self.assertEqual(result.status_code, 200, result.json)
            return result.json

        canonical = "https://www.youtube.com/watch?v=test0000001"
        short = "https://youtu.be/test0000001"
        with patch.object(YoutubeIE, "_real_extract", lambda *_: info.copy()), \
             patch("collection_resolver.find_cookie_file", return_value=None), \
             patch("downloader.find_cookie_file", return_value=None), \
             contextlib.redirect_stdout(StringIO()):
            preview = post("preview", inputs=[short, "not a URL", canonical])
            self.assertEqual(preview["retry_input_indices"], [2])
            self.assertEqual(preview["entries"][2]["duplicate"], "repeated")
            for attempt in range(2):
                entry = preview["entries"][0]
                if attempt:
                    self.assertEqual(entry["duplicate"], "missing")
                added = post("download", preview_id=preview["preview_id"], selected_entry_ids=[entry["id"]])
                self.assertTrue(manager.wait_for_idle(timeout=30))
                task = manager.snapshot(added["batch_id"])["tasks"][0]
                self.assertEqual(task["status"], "completed", task.get("error"))
                file = Path(task["result"]["filepath"])
                self.assertEqual(file.parent.resolve(), output.resolve())
                streams = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
                                                   "-of", "csv=p=0", str(file)], timeout=20)
                self.assertIn(b"video", streams)
                self.assertIn(b"audio", streams)
                self.assertEqual(post("preview", inputs=[canonical])["entries"][0]["duplicate"], "saved")
                if not attempt:
                    file.unlink()
                    preview = post("preview", inputs=[canonical])
        self.assertGreaterEqual(len(transfers), 2)
        self.assertEqual(set(transfers), {"/sample.mp4"})

        # Exercise selection, not just the label. Only the smaller real MP4 may be fetched.
        formats = []
        for width, height in ((640, 360), (1280, 720)):
            source = path / f"{height}.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                            f"color=s={width}x{height}:r=8", "-f", "lavfi", "-i", "anullsrc",
                            "-t", "0.5", "-c:v", "mpeg4", "-c:a", "aac", str(source)],
                           check=True, timeout=20)
            content["/" + source.name] = source.read_bytes()
            formats.append(dict(format_id=str(height), ext="mp4", vcodec="mpeg4", acodec="aac",
                                width=width, height=height, filesize=source.stat().st_size,
                                url=f"http://127.0.0.1:{server.server_port}/{source.name}"))
        remote = dict(id="test0000001", title="风景", uploader="Studio/One", formats=formats)
        options = {"quality": "360p", "template": "{index} {uploader} - {title} {quality}"}
        with patch.object(YoutubeIE, "_real_extract", lambda *_: remote.copy()), \
             patch("collection_resolver.find_cookie_file", return_value=None), \
             patch("downloader.find_cookie_file", return_value=None), \
             contextlib.redirect_stdout(StringIO()):
            preview = post("preview", inputs=["invalid", short], output_options=options)
            row = preview["entries"][1]
            self.assertEqual(row["variant"]["bytes"], len(content["/360.mp4"]))
            self.assertEqual(row["filename"], "002 Studio_One - 风景 360p.mp4")
            existing = output / row["filename"]
            existing.write_bytes(b"keep")
            job = post("download", preview_id=preview["preview_id"], selected_entry_ids=[row["id"]],
                       output_options=options)
            self.assertTrue(manager.wait_for_idle(timeout=30))
            task = manager.snapshot(job["batch_id"])["tasks"][0]
            self.assertEqual(task["status"], "completed", task.get("error"))
            downloaded = Path(task["result"]["filepath"])
            self.assertEqual(downloaded.name, "002 Studio_One - 风景 360p (2).mp4")
            self.assertEqual(existing.read_bytes(), b"keep")
            height = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                              "-show_entries", "stream=height", "-of", "csv=p=0", str(downloaded)],
                                             timeout=20, text=True)
            self.assertEqual(height.strip(), "360")
            self.assertNotIn("/720.mp4", transfers)
            audio = dict(media_type="audio", audio_format="mp3", output_options={"template": "{title} {quality}"})
            job = post("download", urls=[short], **audio)
            self.assertTrue(manager.wait_for_idle(timeout=30))
            task = manager.snapshot(job["batch_id"])["tasks"][0]
            self.assertEqual(task["status"], "completed", task.get("error"))
            self.assertEqual(Path(task["result"]["filepath"]).name, "风景 MP3.mp3")

            # Only mock the channel listing. A new episode goes through the same
            # queue, network transfer, final naming and media index as a manual task.
            feeds = app.extensions["gtd.subscriptions"]
            profile = dict(name="Series", download_dir=str(output.resolve()),
                           output_options=dict(organize="collection",quality="720p"))
            post("desktop/subscriptions", action="add", url="https://youtube.com/@studio",
                 interval=15, auto=True, profile=profile)
            episodes = [dict(url=short, title="Existing")]
            feeds.fetch = lambda _: ("海岸/Studio", episodes)
            feeds.check_due(1)
            transfers.clear()
            episodes.insert(0, dict(url="https://www.youtube.com/watch?v=test0000002", title="New"))
            feeds.check_due(902)
            self.assertTrue(manager.wait_for_idle(timeout=30))
            self.assertEqual(feeds.snapshot()["items"][0]["queued"], 1)
            self.assertEqual(set(transfers), {"/720.mp4"})
            library = client.get("/api/desktop/library",
                                 headers={"Authorization":"Bearer local", "Host":"127.0.0.1"}).json["items"]
            saved, = [item for item in library if item["collection"] == "海岸/Studio"]
            path = Path(saved["path"])
            self.assertEqual(path.parent, output.resolve() / "海岸_Studio")
            self.assertEqual(saved["bytes"], path.stat().st_size)
            self.assertEqual(saved["uploader"], "Studio/One")
            self.assertEqual(saved["url"], episodes[0]["url"])

        # Bilibili prepares metadata separately before handing it to its CDN
        # recovery layer. Instagram uses a different MP4 selector and remux.
        for extractor, platform, url in (
            (BiliBiliIE, "Bilibili", "https://www.bilibili.com/video/BV1xx411c7mD"),
            (InstagramIE, "Instagram", "https://www.instagram.com/p/demo12345/"),
        ):
            with self.subTest(platform=platform), \
                 patch.object(extractor, "_real_extract", lambda *_: deepcopy(remote)), \
                 patch("collection_resolver.find_cookie_file", return_value=None), \
                 patch("downloader.find_cookie_file", return_value=None), \
                 contextlib.redirect_stdout(StringIO()):
                transfers.clear()
                settings = {"quality": "360p", "template": "{platform} {title} - {quality}", "organize":"author"}
                preview = post("preview", inputs=[url], output_options=settings)
                row = preview["entries"][0]
                self.assertEqual(row["filename"], f"Studio_One/{platform} 风景 - 360p.mp4")
                job = post("download", preview_id=preview["preview_id"], selected_entry_ids=[row["id"]],
                           output_options=settings)
                self.assertTrue(manager.wait_for_idle(timeout=30))
                task = manager.snapshot(job["batch_id"])["tasks"][0]
                self.assertEqual(task["status"], "completed", task.get("error"))
                self.assertEqual(Path(task["result"]["filepath"]), output.resolve() / row["filename"])
                self.assertEqual(set(transfers), {"/360.mp4"})
