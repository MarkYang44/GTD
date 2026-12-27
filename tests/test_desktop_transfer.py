"""Offline end-to-end transfer. Replace only the remote site's metadata provider."""
import contextlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase, skipUnless
from unittest.mock import patch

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
        content = sample.read_bytes()
        transfers = []

        class MediaHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                transfers.append(self.path)
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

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
