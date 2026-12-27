"""Validate an end-to-end plan, saved settings, and the queue with no platform credentials."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch

from collection_resolver import resolve_inputs
from desktop_backend import create_desktop_app
from web_runtime import get_runtime


LINK = "https://youtu.be/abc00000001"
OPTIONS = {"quality": "1080p", "codec": "h264", "template": "{index} {uploader} - {title} ({quality})"}


class WorkflowTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "内容"
        self.output.mkdir()
        self.file = self.output / "done.mp4"
        self.file.write_bytes(b"sample")
        self.runs = []
        self.start()
        self.factory = MagicMock()
        self.extract = self.factory.return_value.__enter__.return_value.extract_info
        self.extract.return_value = {
            "id": "abc00000001", "webpage_url": LINK, "uploader": "A/B", "title": "海浪",
            "formats": [
                {"width": 1280, "height": 720, "vcodec": "avc1.64", "acodec": "aac",
                 "filesize": 24000, "url": "https://private.invalid/token"},
                {"width": 3840, "height": 2160, "vcodec": "av01", "acodec": "aac", "filesize": 42000},
            ],
        }
        resolver = patch("app.resolve_inputs", side_effect=lambda inputs: resolve_inputs(inputs, self.factory))
        resolver.start()
        self.addCleanup(resolver.stop)

    def start(self):
        app = create_desktop_app(self.root / "data", self.output, "key")
        self.client = app.test_client()
        self.manager = get_runtime(app).task_manager
        self.manager._runner = self.record
        self.addCleanup(self.manager.shutdown)

    def record(self, url, **kwargs):
        self.runs.append(kwargs)
        return {"title": "海浪", "filepath": str(self.file)}

    def post(self, path, status=200, **kw):
        resp = self.client.post("/api/" + path, json=kw, headers={"Host": "127.0.0.1", "Authorization": "Bearer key"})
        self.assertEqual(resp.status_code, status, resp.json)
        self.assertNotIn(b"private.invalid", resp.data)
        return resp.json

    def test_preview_replans_without_refetch_and_binds_inputs(self):
        example = self.post("output-plan", output_options=OPTIONS)
        self.assertTrue(example["sample"])
        self.extract.assert_not_called()
        preview = self.post("preview", inputs=["invalid", LINK])
        entry = preview["entries"][1]
        args = dict(preview_id=preview["preview_id"], entry_id=entry["id"])
        result = self.post("output-plan", **args, output_options=OPTIONS)
        self.assertFalse(result["sample"])
        self.assertEqual(result["filename"], "002 A_B - 海浪 (720p).mp4")
        self.assertEqual(result["variant"]["bytes"], 24000)
        self.assertEqual(len(result["variants"]), 2)
        self.post("output-plan", preview_id="expired", entry_id="unknown", status=404)
        self.post("output-plan", output_options={"template": "../{title}"}, status=400)
        res = self.post("preview", inputs=["invalid", LINK], reuse_preview_id=preview["preview_id"], output_options=OPTIONS)
        self.assertEqual(res["entries"][1]["variant"]["quality"], "720p")
        self.assertEqual(res["retry_input_indices"], [1])
        self.extract.assert_called_once()
        new = self.post("preview", inputs=[LINK], reuse_preview_id=preview["preview_id"])
        self.assertNotEqual(new["preview_id"], preview["preview_id"])
        self.assertEqual(self.extract.call_count, 2)

    def test_limits_and_codec_fallback_are_visible(self):
        p = self.post("preview", inputs=[LINK], output_options={"quality": "360p"})
        self.assertFalse(p["entries"][0]["selectable"])
        self.assertEqual(p["retry_input_indices"], [1])
        self.assertEqual(p["entries"][0]["error_code"], "FORMAT_UNAVAILABLE")
        q = self.post("preview", inputs=[LINK], output_options={"quality": "1080p", "codec": "av1"})
        self.assertEqual(q["entries"][0]["variant"]["codec"], "h264")
        self.assertTrue(q["entries"][0]["codec_fallback"])
        self.post("download", urls=[LINK], output_options={"quality": "bad"}, status=400)

    def test_restart_and_redownload_keep_output_options_and_original_index(self):
        p = self.post("preview", inputs=["unsupported", LINK], output_options=OPTIONS)
        task = self.post("download", preview_id=p["preview_id"], output_options=OPTIONS,
                         selected_entry_ids=[p["entries"][1]["id"]])
        self.assertTrue(self.manager.wait_for_idle())
        self.assertEqual(self.runs[0]["output_options"], OPTIONS)
        self.assertEqual(self.runs[0]["index"], 2)
        self.start()
        saved = self.post("preview", inputs=[LINK], output_options=OPTIONS)
        self.assertEqual(saved["entries"][0]["duplicate"], "saved")
        for options in ({}, {"quality": "1080p"}, dict(OPTIONS, quality="720p")):
            self.assertNotIn("duplicate", self.post("preview", inputs=[LINK], output_options=options)["entries"][0])
        batch_id = task["batch_id"]
        old = self.manager.snapshot(batch_id)["tasks"][0]
        self.assertEqual(old["output_options"], OPTIONS)
        self.manager.redownload(batch_id, old["id"])
        self.assertTrue(self.manager.wait_for_idle())
        self.assertEqual(self.runs[1]["output_options"], OPTIONS)
        self.assertEqual(self.runs[1]["index"], 2)

    def test_audio_plan_ignores_malformed_metadata_and_handles_flac_fallback(self):
        self.extract.return_value.update(acodec="https://private.invalid", ext="../bad")
        item = self.post("preview", inputs=[LINK])
        request = dict(preview_id=item["preview_id"], entry_id=item["entries"][0]["id"],
                       media_type="audio", output_options={"template": "{title} {codec}"})
        audio = self.post("output-plan", **request, audio_format="source")
        self.assertEqual(audio["filename"], "海浪 NA.mka")
        self.assertFalse(audio["variants"])
        fallback = self.post("output-plan", **request, audio_format="flac")
        self.assertEqual(fallback["filename"], "海浪 MP3.mp3")

    def test_presets_persist_without_changing_default_or_storing_extra_data(self):
        directory = self.root / "暂未连接的设备"
        preset = {"name": "剪辑", "media_type": "video", "output_options": OPTIONS,
                  "audio_format": "mp3", "speed_mode": "turbo", "download_dir": str(directory),
                  "subtitle_options": {"subtitles": True, "automatic": False, "danmaku": True}}
        response = self.post("desktop/settings", presets=[preset])
        self.assertEqual(response["download_dir"], "")
        self.assertFalse(directory.exists())
        self.start()
        self.assertEqual(self.post("desktop/settings", theme="dark")["presets"], [preset])
        for bad in ([preset, preset], [dict(preset, url=LINK)], [dict(preset, name=" ")],
                    [dict(preset, download_dir="../bad")], [dict(preset, media_type="audio")],
                    [dict(preset, output_options={"template": "../{id}"})], {}, [None]):
            self.post("desktop/settings", presets=bad, status=400)
        self.assertEqual(self.post("desktop/settings", theme="system")["presets"], [preset])
        self.assertEqual(self.post("desktop/settings", presets=[])["presets"], [])
