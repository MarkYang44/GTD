"""Exercise real video streams. The local editor must never overwrite its input."""
import contextlib
import io
import json
import threading
import time
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from download_errors import DownloadFailure
from local_audio import UploadStore, inspect_media, queue_media, extract_audio
from local_media import describe, plan, video_target
from local_cli import export_local
from output_files import prepare_output_dir
from task_control import CancellationToken, TaskManager
from task_history import TaskHistoryStore
from tests.media_fixture import sample


class MediaPlanTest(unittest.TestCase):
    def setUp(self):
        self.info = describe({"streams": [
            {"index": 0, "codec_type": "video", "disposition": {"attached_pic": 1}},
            {"index": 1, "codec_type": "video", "width": 1080, "height": 1920,
             "side_data_list": [{"rotation": -90}]},
            {"index": 3, "codec_type": "audio", "codec_name": "aac", "tags": {"language": "eng"}},
            {"index": 5, "codec_type": "audio", "codec_name": "opus", "disposition": {"default": 1}},
        ], "format": {"duration": "12.5", "filename": "/private/movie"}}, 8000000)

    def test_safe_fields_and_track_order(self):
        info = self.info
        self.assertEqual((info["width"], info["height"], info["index"]), (1920, 1080, 1))
        self.assertNotIn("/private/", str(info))
        self.assertEqual(info["tracks"][0]["language"], "eng")
        self.assertEqual(plan(info, "audio", {}), [{"track": 2}])
        self.assertEqual(plan(info, "audio", {"tracks": "all"}), [{"track": 1}, {"track": 2}])
        self.assertEqual(plan(info, "audio", {"tracks": [2, 1]})[0]["track"], 2)
        self.assertEqual(plan(info, "video", {"crop": "1:1", "start": "0:03.5", "end": "0:10"})[0],
                         dict(track=2, start="3.5", end="10", crop="1080:1080:420:0",
                              quality="balanced", height=1080))

    def test_malformed_selection_rejected_before_scheduling(self):
        for kind in ("audio", "video"):
            with self.assertRaises(ValueError):
                plan(dict(self.info, tracks=self.info["tracks"] * 51), kind, {"tracks": "all"})
        for value in [[], {"tracks": []}, {"tracks": [0]}, {"tracks": [True]}, {"tracks": [1, 1]},
                      {"tracks": [3]}, {"tracks": "mute"}, {"tracks": 1}, {"crop": "16:9"},
                      {"start": "2"}, {"end": "12.51"}, {"start": 2, "end": 1}, {"args": "-i"}]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                plan(self.info, "audio", value)
        for value in [{"height": True}, {"height": 90000}, {"quality": "test"},
                      {"crop": "240:100:0:1100"}, {"crop": "0:0:0:0"}, {"crop": "320:240:0:x"},
                      {"crop": "20:20:0:0,overlay"}, {"tracks": [1, 2]}]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                plan(self.info, "video", value)

    def test_compression_presets_bound_size_and_never_enlarge(self):
        info = dict(self.info, width=1919, height=1079)
        rates = []
        for quality in ("small", "balanced", "high"):
            job, = plan(info, "video", dict(quality=quality, height=720))
            width, height, kbps = video_target(info, job)
            self.assertEqual((width, height), (1280, 720))
            rates.append(kbps)
        self.assertTrue(rates[0] < rates[1] < rates[2])
        self.assertEqual(video_target(info, plan(info, "video", {})[0])[:2], (1918, 1078))

    def test_no_audio_is_valid_for_video(self):
        info = dict(self.info, tracks=[])
        self.assertEqual(plan(info, "video", {})[0]["track"], "mute")
        with self.assertRaises(DownloadFailure) as result:
            plan(info, "audio", {})
        self.assertEqual(result.exception.info.error_code, "NO_AUDIO")


def probe(path):
    return json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                              "-show_format", "-of", "json", path], timeout=15))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class LocalMediaTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "场景 One.mp4"
        sample(self.source)
        self.output = prepare_output_dir(self.root / "out")
        self.store = UploadStore(self.root / "data", allow_references=True)
        self.key = self.store.reference(self.source)
        self.history = TaskHistoryStore(self.root / "db")
        self.manager = TaskManager(lambda key, **kw: extract_audio(key, store=self.store, **kw),
                                   history_store=self.history, capability_aware_runner=True)
        self.addCleanup(self.manager.shutdown)

    def complete(self, kind, options, audio="source"):
        batch = queue_media(self.manager, self.store, self.key, self.output, kind, audio, options)
        self.assertTrue(self.manager.wait_for_idle(40))
        tasks = self.manager.snapshot(batch["id"])["tasks"]
        self.assertTrue(all(t["status"] == "completed" for t in tasks), tasks)
        return tasks

    def test_video_trim_crop_preview_and_history(self):
        original = self.source.read_bytes()
        info = inspect_media(self.source)
        self.assertEqual(info["bytes"], len(original))
        self.assertEqual([t["language"] for t in info["tracks"]], ["eng", "zho"])
        self.assertTrue(info["frame"].startswith("data:image/jpeg;base64,"))
        self.assertNotEqual(inspect_media(self.source, "1.24")["frame"], info["frame"])
        options = dict(tracks="all", start="0.4", end="1.6", crop="200:160:30:20", quality="small")
        task, = self.complete("video", options)
        out = Path(task["result"]["filepath"])
        result = probe(out)
        self.assertEqual([s["codec_type"] for s in result["streams"]], ["video", "audio", "audio"])
        self.assertEqual([t["tags"]["language"] for t in result["streams"][1:]], ["eng", "zho"])
        video = result["streams"][0]
        self.assertEqual((video["width"], video["height"]), (200, 160))
        self.assertIn(video["codec_name"], ("h264", "mpeg4"))
        self.assertAlmostEqual(float(result["format"]["duration"]), 1.2, delta=.11)
        self.assertLess(out.stat().st_size, len(original))
        self.assertEqual(self.source.read_bytes(), original)
        restored = self.history.load_batches()[0]["tasks"][0]
        self.assertEqual(restored["local_options"], task["local_options"])
        self.assertNotIn(str(self.source), str(restored))
        self.assertEqual(restored["result"]["vcodec"], video["codec_name"])

    def test_audio_batch_and_distinct_streams(self):
        tasks = self.complete("audio", dict(tracks="all", start=0, end="0:01.25"), "mp3")
        self.assertEqual([t["result"]["audio_stream_index"] for t in tasks], [1, 2])
        self.assertEqual(len({t["result"]["filepath"] for t in tasks}), 2)
        for task in tasks:
            info = probe(task["result"]["filepath"])
            self.assertEqual([s["codec_name"] for s in info["streams"]], ["mp3"])
            self.assertAlmostEqual(float(info["format"]["duration"]), 1.25, delta=.10)

    def test_original_audio_clip_drops_hidden_preroll_packets(self):
        task, = self.complete("audio", dict(tracks=[1], start="1.22", end="1.71"))
        path = task["result"]["filepath"]
        packets = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "packet=pts_time", "-of", "json", path], timeout=10))
        self.assertGreater(float(packets["packets"][0]["pts_time"]), -.05)
        self.assertAlmostEqual(float(probe(path)["format"]["duration"]), .49, delta=.05)

    def test_reference_is_private_and_checks_source_changes(self):
        self.assertFalse(list(self.store.root.glob("*.bin")))
        self.assertEqual(self.store.resolve(self.key)[0], self.source)
        with self.assertRaises(DownloadFailure):
            UploadStore(self.store.root).resolve(self.key)
        self.source.write_bytes(b"changed")
        with self.assertRaises(DownloadFailure) as changed:
            self.store.resolve(self.key)
        self.assertEqual(changed.exception.info.error_code, "INPUT_CHANGED")
        self.store.cleanup(now=10**12)
        self.assertEqual(self.source.read_bytes(), b"changed")

    def test_software_fallback_muted_video_and_no_partial_files(self):
        with patch("local_audio.video_encoders", return_value=["unavailable", "mpeg4"]):
            task, = self.complete("video", dict(tracks="mute", crop="1:1"))
        info = probe(task["result"]["filepath"])
        self.assertEqual([s["codec_name"] for s in info["streams"]], ["mpeg4"])
        self.assertEqual(info["streams"][0]["width"], 240)
        self.assertFalse(list((self.root / "out").glob(".extract-*")))

    def test_pause_reopen_resume_and_reexport_same_settings(self):
        started, finish = threading.Event(), threading.Event()

        def hold(token_path, **kwargs):
            started.set()
            finish.wait(5)
            kwargs["cancel_token"].raise_if_cancelled()

        first = TaskManager(hold, history_store=self.history, capability_aware_runner=True)
        try:
            opts = {"crop": "1:1", "tracks": [1], "start": .25, "end": 1.5}
            batch = queue_media(first, self.store, self.key, self.output, "video", "source", opts)
            self.assertTrue(started.wait(4))
            ids = batch["id"], first.snapshot(batch["id"])["tasks"][0]["id"]
            first.pause(*ids)
        finally:
            finish.set()
            first.shutdown()
        resumed = TaskManager(lambda key, **kw: extract_audio(key, store=self.store, **kw),
                              history_store=self.history, capability_aware_runner=True)
        self.addCleanup(resumed.shutdown)
        self.assertTrue(resumed.snapshot(ids[0])["tasks"][0]["can_resume"])
        resumed.cleanup_inputs("local", lambda active: self.store.cleanup(active, now=time.time() + 90000))
        resumed.resume(*ids)
        self.assertTrue(resumed.wait_for_idle(25))
        resumed.redownload(*ids)
        self.assertTrue(resumed.wait_for_idle(25))
        a, b = resumed.snapshot(ids[0])["tasks"]
        self.assertEqual(a["local_options"], b["local_options"])
        self.assertNotEqual(a["result"]["filepath"], b["result"]["filepath"])
        self.assertEqual(b["result"]["resolution"], "240×240")
        self.assertEqual(len(probe(b["result"]["filepath"])["streams"]), 2)

    def test_local_cli_info_tracks_and_clip(self):
        def run(*args):
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                status = export_local([str(self.source), "--output-dir", str(self.output), *args])
            return status, out.getvalue()
        self.assertEqual(len(json.loads(run("--info")[1])["tracks"]), 2)
        self.assertEqual(run("--video", "--crop", "16:9", "--tracks", "mute", "--clip", ".5", "1")[0], 1)
        self.assertEqual(run("--video", "--crop", "16:9", "--tracks", "mute", "--clip", "0.5", "1.5")[0], 0)
        self.assertEqual(run("--tracks", "1,2")[0], 0)
        self.assertEqual(len(list(Path(self.output).glob("*.m4a"))), 2)
        video = probe(next(Path(self.output).glob("*.mp4")))
        self.assertEqual(len(video["streams"]), 1)
        self.assertEqual(video["streams"][0]["height"], 180)

    def test_invalid_ranges_do_not_create_jobs(self):
        with self.assertRaises(ValueError):
            queue_media(self.manager, self.store, self.key, self.output, "video", "source", {"end": "3"})
        self.assertEqual(self.manager.list_batches(), [])
        self.assertEqual(list((self.root / "out").iterdir()), [])
