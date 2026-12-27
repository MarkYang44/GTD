"""Clips and independent captions, including the real yt-dlp > FFmpeg > disk path."""
import contextlib
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
from unittest import TestCase, skipUnless
from unittest.mock import patch

from yt_dlp.extractor.bilibili import BiliBiliIE
from yt_dlp.extractor.youtube import YoutubeIE

from desktop_backend import create_desktop_app
from download_errors import DownloadFailure
from download_matches import same_output
from media_profile import normalize_output
from media_sections import chapters, language_choices, section_stem, selected_languages
from subtitle_export import render_srt
from web_runtime import get_runtime


class SectionTests(TestCase):
    def test_ranges_languages_and_duplicates(self):
        section = normalize_output({"start": "01:02.090", "end": "1:00:03.2"})
        self.assertEqual(section, {"start": "62.09", "end": "3603.2"})
        self.assertEqual(normalize_output({"end": 90}, "audio"), {"start": "0", "end": "90"})
        for start, end in (("1:60", 200), (4, 4), ("00:10", 3), (-5, 1), ("0x20", 5),
                           (1, None), ("NaN", "Inf"), (True, 9), (0, "1.1234"), (0, 99999999)):
            with self.assertRaises(ValueError):
                normalize_output(dict(start=start, end=end))
        for args in (dict(language="../../en"), dict(language="zh", secondary="ZH"),
                     dict(secondary="en"), dict(language=1)):
            with self.assertRaises(ValueError):
                normalize_output(args, "subtitle")
        for media in ("video", "audio", "subtitle"):
            task = dict(media_type=media, audio_format="mp3", output_options=section)
            self.assertFalse(same_output(task, media, "mp3", {}))
            self.assertTrue(same_output(task, media, "mp3", {}, section))
        self.assertFalse(same_output(dict(media_type="subtitle", output_options={"language": "en"}),
                                     "subtitle", "mp3", {}, {"language": "ja"}))

    def test_metadata_is_bounded_and_auto_favors_manual(self):
        self.assertEqual(chapters({"chapters": {"invalid": "object"}}), [])
        self.assertEqual(language_choices({"subtitles": True}), [])
        info = dict(chapters=[None, {"start_time": 10, "end_time": 1},
                              {"start_time": 1.333333, "end_time": 4, "title": "开场", "url": "secret"}],
                    subtitles={"en": [{"ext": "srt", "url": "secret"}], "danmaku": [{"ext": "xml"}]},
                    automatic_captions={"ja-orig": [{"ext": "vtt"}], "en": [{"ext": "vtt"}]})
        self.assertEqual(chapters(info), [{"start": 1.333, "end": 4, "title": "开场"}])
        languages = language_choices(info)
        self.assertEqual(languages, [dict(code="en", automatic=False), dict(code="ja-orig", automatic=True)])
        self.assertEqual(selected_languages(languages, {}), ["en"])
        self.assertEqual(selected_languages(languages, dict(language="ja")), ["ja-orig"])
        with self.assertRaises(DownloadFailure):
            selected_languages(languages, dict(language="ja", secondary="ja-orig"))

    def test_language_aliases_and_long_multibyte_names(self):
        languages = [{"code": "ai-zh"}, {"code": "en"}]
        self.assertEqual(selected_languages(languages, dict(language="zh-hans", secondary="en-US")), ["ai-zh", "en"])
        codes = ["en-" + "test-" * 5 + "one", "ja-" + "test-" * 5 + "two"]
        stem = section_stem("标题" * 30, dict(start="1.123", end="60121.123"), codes)
        self.assertLessEqual(len(stem.encode()), 230)
        self.assertTrue(stem.endswith("[00-00-01.123_16-42-01.123]." + ".".join(codes)))

    def test_cli_options_and_incompatible_fields(self):
        from main import parse_command_line, split_output_flags
        link = "https://youtu.be/gtd04000001"
        args, options, inspect = split_output_flags(
            ["--subtitle-only", "--clip", "00:20", "00:39.2", "--language", "EN", "--secondary-language", "zh-Hans", link])
        self.assertFalse(inspect)
        self.assertEqual(parse_command_line(args)[0], "subtitle")
        self.assertEqual(normalize_output(options, "subtitle"),
                         dict(start="20", end="39.2", language="en", secondary="zh-hans"))
        with self.assertRaises(ValueError):
            normalize_output(options, "video")
        with self.assertRaises(ValueError):
            split_output_flags(["--clip", "1", "4", "--end", "3"])

    def test_srt_intersections_are_rebased_and_empty_ranges_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = [Path(tmp, f"{lang}.srt") for lang in ("en", "zh")]
            a.write_text("1\n00:00:00,500 --> 00:00:04,000\nHello\n", encoding="utf-8")
            b.write_text("2\n00:00:02,000 --> 00:00:06,000\n你好\n", encoding="utf-8")
            self.assertEqual(render_srt([a, b], {"start": "1.5", "end": "5"}),
                             "1\n00:00:00,000 --> 00:00:00,500\nHello\n\n"
                             "2\n00:00:00,500 --> 00:00:02,500\nHello\n你好\n\n"
                             "3\n00:00:02,500 --> 00:00:03,500\n你好\n\n")
            with self.assertRaises(DownloadFailure):
                render_srt([a, b], {"start": "5", "end": "8"})


@skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires media tools")
class SectionTransfers(TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        sample = cls.root / "test.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=192x108:r=10",
                        "-f", "lavfi", "-i", "anullsrc", "-t", "9", "-g", "10", "-c:v", "mpeg4",
                        "-c:a", "aac", "-movflags", "+faststart", str(sample)], check=True, timeout=20)
        cls.requests = []
        cls.files = {"/sample.mp4": sample.read_bytes(),
                     "/en.vtt": b"WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nHello\n\n"}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                cls.requests.append(self.path)
                body = cls.files[self.path]
                region = self.headers.get("Range")
                self.send_response(206 if region else 200)
                if region:
                    start, finish = region[6:].split("-")
                    start, finish = int(start), min(int(finish or len(body)), len(body) - 1)
                    self.send_header("Content-Range", f"bytes {start}-{finish}/{len(body)}")
                    body = body[start:finish + 1]
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                with contextlib.suppress(OSError):
                    self.wfile.write(body)

            def log_message(self, *args):
                pass

        service = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.addClassCleanup(service.server_close)
        thread = threading.Thread(target=service.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 4)
        cls.addClassCleanup(service.shutdown)
        base = f"http://127.0.0.1:{service.server_port}"
        cls.fixture = dict(id="gtd04000001", title="测试 片段", duration=9, width=192, height=108,
                           url=base + "/sample.mp4", ext="mp4", acodec="aac", vcodec="mpeg4",
                           chapters=[dict(title="讲解", start_time=2, end_time=5)],
                           subtitles={"en": [dict(ext="vtt", url=base + "/en.vtt")],
                                      "zh-Hans": [dict(ext="srt", data="1\n00:00:03,000 --> 00:00:06,000\n你好\n")]})

    def setUp(self):
        self.requests.clear()
        self.output = self.root / self._testMethodName / "带空格 GTD"
        app = create_desktop_app(self.output.parent / "state", self.output, "key")
        self.manager = get_runtime(app).task_manager
        self.addCleanup(self.manager.shutdown)
        self.client = app.test_client()
        for mock in (patch.object(YoutubeIE, "_real_extract", lambda *_: deepcopy(self.fixture)),
                     patch.object(BiliBiliIE, "_real_extract", lambda *_: deepcopy(self.fixture)),
                     patch("collection_resolver.find_cookie_file", return_value=None),
                     patch("downloader.find_cookie_file", return_value=None)):
            mock.start()
            self.addCleanup(mock.stop)

    def post(self, api, **kwargs):
        with contextlib.redirect_stdout(StringIO()):
            result = self.client.post("/api/" + api, json=kwargs,
                                      headers={"Authorization": "Bearer key", "Host": "127.0.0.1"})
        self.assertEqual(result.status_code, 200, result.json)
        self.assertNotIn(b"/en.vtt", result.data)
        return result.json

    def transfer(self, kind, link="https://youtu.be/gtd04000001", embed=False, **options):
        body = dict(media_type=kind, output_options={"start": "0:02", "end": 5, **options})
        if embed:
            body["subtitle_options"] = {"subtitles": True}
        preview = self.post("preview", inputs=[link], **body)
        entry = preview["entries"][0]
        self.assertTrue(entry["selectable"], entry)
        pick = dict(preview_id=preview["preview_id"], entry_id=entry["id"])
        plan = self.post("output-plan", **pick, **body)
        self.assertTrue(any(c["title"] == "讲解" for c in plan["chapters"]))
        with contextlib.redirect_stdout(StringIO()):
            job = self.post("download", **body, preview_id=preview["preview_id"], selected_entry_ids=[entry["id"]])
            self.assertTrue(self.manager.wait_for_idle(45))
        row = self.manager.snapshot(job["batch_id"])["tasks"][0]
        self.assertEqual(row["status"], "completed", row["error"])
        if kind == "subtitle":
            self.assertTrue(row["result"]["subtitle_languages"])
        result = Path(row["result"]["filepath"])
        self.assertEqual(result.name, plan["filename"])
        self.assertEqual(result.parent.resolve(), self.output)
        self.assertFalse(any(f.is_file() and ".__mvd_" in f.name for f in self.output.rglob("*")))
        return result

    def test_standalone_subtitles_never_request_media(self):
        result = self.transfer("subtitle", language="EN", secondary="zh-Hans")
        self.assertEqual(self.requests, ["/en.vtt"])
        self.assertTrue(result.name.endswith(".en.zh-hans.srt"))
        self.assertIn("00:00:01,000 --> 00:00:02,000\nHello\n你好", result.read_text(encoding="utf-8"))
        single = self.transfer("subtitle", language="zh")
        self.assertIn("你好", single.read_text(encoding="utf-8"))
        self.assertEqual(self.requests, ["/en.vtt"])

    def test_bad_ranges_and_missing_tracks_are_flagged_before_transfer(self):
        for kind, options, code in [("video", dict(end="10"), "CLIP_RANGE"),
                                    ("subtitle", dict(language="ja"), "SUBTITLE_UNAVAILABLE")]:
            p = self.post("preview", inputs=["https://youtu.be/gtd04000001"], media_type=kind, output_options=options)
            self.assertEqual(p["entries"][0]["error_code"], code)
            self.assertFalse(p["entries"][0]["selectable"])
        self.assertFalse(self.requests)

    def test_mixed_caption_availability_and_replanning_without_media_fetches(self):
        links = ["https://youtu.be/gtd04000001", "https://youtu.be/gtd04000002"]

        def info(_, url):
            entry = deepcopy(self.fixture)
            if "gtd04000002" in url:
                entry.update(id="gtd04000002", title="Second", subtitles={})
            return entry

        with patch.object(YoutubeIE, "_real_extract", info):
            preview = self.post("preview", inputs=links, media_type="subtitle", output_options={"language":"en"})
            available, missing = preview["entries"]
            self.assertEqual([available["selectable"], missing["selectable"]], [True, False])
            self.assertEqual(preview["retry_input_indices"], [2])
            self.assertEqual(missing["error_code"], "SUBTITLE_UNAVAILABLE")
            preview2 = self.post("preview", inputs=links, media_type="video", reuse_preview_id=preview["preview_id"])
            self.assertEqual(preview["preview_id"], preview2["preview_id"])
            self.assertTrue(all(e["selectable"] for e in preview2["entries"]))
            self.assertFalse(self.requests)
            with contextlib.redirect_stdout(StringIO()):
                batch = self.post("download", preview_id=preview["preview_id"], media_type="subtitle",
                                  selected_entry_ids=[available["id"]], output_options={"language":"en"})
                self.assertTrue(self.manager.wait_for_idle(30))
        self.assertEqual(self.manager.snapshot(batch["batch_id"])["completed"], 1)
        self.assertEqual(self.requests, ["/en.vtt"])

    def test_audio_seek_discards_webm_cluster_preroll(self):
        audio = self.root / "preroll.webm"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc", "-t", "9",
                        "-c:a", "vorbis", "-strict", "-2", "-cluster_time_limit", "9000", str(audio)],
                       check=True, timeout=20)
        self.files["/preroll.webm"] = audio.read_bytes()
        info = dict(self.fixture, url=self.fixture["url"].replace("sample.mp4", "preroll.webm"),
                    vcodec="none", acodec="vorbis", ext="webm")
        with patch.object(self, "fixture", info):
            file = self.transfer("audio", start="4.2", end="7.5", template="audio {title}")
        probe = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                         "-of", "csv=p=0", str(file)], text=True, timeout=15)
        self.assertAlmostEqual(float(probe), 3.3, delta=0.15)

    def test_clip_real_duration_and_decoding(self):
        for kind, url, embed in (("video", "https://youtu.be/gtd04000001", True),
                                 ("audio", "https://youtu.be/gtd04000001", False),
                                 ("video", "https://www.bilibili.com/video/BV1xx411c7mD", False)):
            with self.subTest(kind=kind, url=url):
                file = self.transfer(kind, url, embed)
                probe = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                                 "-of", "csv=p=0", str(file)], text=True, timeout=15)
                self.assertAlmostEqual(float(probe), 3.0, delta=0.22)
                subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(file), "-f", "null", "-"],
                               check=True, timeout=20)
                if embed:
                    captions = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(file),
                                                        "-map", "0:s:0", "-f", "srt", "-"], timeout=15)
                    self.assertIn(b"Hello", captions)
                    self.assertIn(b"00:00:00,", captions)
