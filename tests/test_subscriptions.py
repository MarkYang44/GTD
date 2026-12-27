"""Network-free channel scheduling, first-run, restart and concurrency checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import Mock

from desktop_library import DesktopHistory
from subscriptions import Subscriptions, source_url, read_channel
from task_control import TaskManager, TaskSeed


URL = "https://www.youtube.com/@fieldnotes/videos"
BILI = "https://space.bilibili.com/1234"
VIDEO = "https://www.youtube.com/watch?v="
OLD, NEW, MORE = ({"url": VIDEO + c * 11, "title": c} for c in "abc")


class FeedTests(unittest.TestCase):
    def test_canonical_sources_and_restricted_hosts(self):
        self.assertEqual(source_url("youtube.com/@FieldNotes?si=tracking"), URL)
        self.assertEqual(source_url("https://m.youtube.com/@fieldnotes/shorts"), URL[:-6] + "shorts")
        self.assertEqual(source_url("https://youtube.com/watch?v=old&list=PL_a&token=X"),
                         "https://www.youtube.com/playlist?list=PL_a")
        self.assertEqual(source_url(BILI + "/upload/video/?from=home"), BILI + "/video")
        self.assertEqual(source_url(BILI + "/lists/2?type=season"), BILI + "/lists/2")
        self.assertEqual(source_url(BILI + "/lists/2?type=series&from=test"), BILI + "/lists/2?type=series")
        self.assertEqual(source_url(BILI + "/channel/seriesdetail?sid=2"), BILI + "/lists/2?type=series")
        self.assertEqual(source_url(BILI + "/channel/collectiondetail?sid=2"), BILI + "/lists/2")
        for value in (None, 1, "", URL + "/../watch", "https://user:pwd@youtube.com/@name",
                      "http://127.0.0.1/feed", "https://www.youtube.com.evil/@name", NEW["url"],
                      "file:///etc/passwd", "youtube.com/@user%2Fvideos", "https://instagram.com/example/"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                source_url(value)

    def test_flat_results_only_yield_safe_media_links(self):
        factory = Mock()
        factory.return_value.__enter__ = Mock(return_value=factory.return_value)
        factory.return_value.__exit__ = Mock(return_value=False)
        fetch = factory.return_value.extract_info
        fetch.return_value = {"title": "Demo", "entries": iter([
            {"id": "a" * 11, "title": "a", "url": "https://remote.invalid/?signed=secret"},
            {"id": "a" * 11, "title": "duplicate"},
            {"id": "b" * 11, "live_status": "is_upcoming"},
            {"id": "c" * 11, "availability": "private"},
            {"id": "z&list=evil"}, None,
        ])}
        self.assertEqual(read_channel(URL, factory), ("Demo", [OLD]))
        self.assertFalse(fetch.call_args.kwargs["download"])
        self.assertLessEqual(factory.call_args.args[0]["playlistend"], 51)
        fetch.return_value = {"entries": [{"url": "https://www.bilibili.com/video/BV1abcd?share=test"}]}
        self.assertEqual(read_channel(BILI + "/video", factory)[1][0]["url"],
                         "https://www.bilibili.com/video/BV1abcd")

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = DesktopHistory(self.root / "history.sqlite3")
        self.calls = []
        self.fetch = Mock(return_value=("Field Notes", [OLD]))
        self.manager = TaskManager(self.runner, history_store=self.db)
        self.addCleanup(self.manager.shutdown)
        self.service = self.make_service()

    def runner(self, url, **kwargs):
        self.calls.append((url, kwargs))
        path = self.root / (url[-1] + ".mp4")
        path.write_bytes(b"video")
        return {"filepath":str(path), "title":"Test"}

    def make_service(self):
        return Subscriptions(self.db, lambda: self.manager, self.fetch)

    def add(self, auto=True, **kwargs):
        body = dict(action="add", url=URL, interval=60, auto=auto,
                    profile=dict(name="Sky", download_dir=str(self.root), output_options={"organize":"collection"}))
        return self.service.change({**body, **kwargs})["items"][0]["id"]

    def row(self):
        return self.service.snapshot()["items"][0]

    def test_no_backfill_only_new_preset_and_restart(self):
        key = self.add()
        self.service.check_due(100)
        self.assertTrue(self.row()["initialized"])
        self.assertFalse(self.calls)
        self.fetch.return_value = ("Field Notes", [NEW, OLD])
        self.service = self.make_service()
        self.service.check_due(3699)
        self.assertEqual(self.fetch.call_count, 1)
        self.service.check_due(3700)
        self.assertTrue(self.manager.wait_for_idle())
        self.assertEqual([call[0] for call in self.calls], [NEW["url"]])
        self.assertEqual(self.calls[0][1]["collection_title"], "Field Notes")
        self.assertEqual(self.row()["queued"], 1)
        self.service.change(dict(action="check", id=key))
        self.service.check_due(3701)
        self.assertEqual(self.row()["queued"], 0)
        self.assertFalse(self.row()["pending"])
        self.assertEqual(len(self.manager.list_batches()), 1)

    def test_reviews_survive_restart_and_precise_selection(self):
        key = self.add(auto=False)
        self.service.check_due(1)
        self.fetch.return_value = ("Channel", [MORE, NEW, OLD])
        self.service.check_due(5000)
        self.service = self.make_service()
        self.assertEqual(self.row()["pending"], [MORE, NEW])
        with self.assertRaises(ValueError):
            self.service.change(dict(action="download", id=key, urls=["https://other.invalid/"]))
        self.service.change(dict(action="ignore", id=key, urls=[NEW["url"]]))
        self.service.change(dict(action="download", id=key, urls=[MORE["url"]]))
        self.assertTrue(self.manager.wait_for_idle())
        self.service.check_due(10000)
        self.assertEqual([c[0] for c in self.calls], [MORE["url"]])
        self.assertEqual(self.row()["pending"], [])

    def test_failure_does_not_advance_cursor_or_leak_private_details(self):
        key = self.add()
        self.service.check_due(1)
        self.fetch.side_effect = TimeoutError("secret?token=example")
        self.service.check_due(4000)
        self.assertTrue(self.row()["error"])
        self.assertNotIn("secret", str(self.row()))
        self.fetch.side_effect = None
        self.fetch.return_value = ("Channel", [NEW, OLD])
        self.service.change(dict(action="check", id=key))
        self.service.check_due(4001)
        self.assertTrue(self.manager.wait_for_idle())
        self.assertFalse(self.row()["error"])
        self.assertEqual(len(self.calls), 1)

    def test_duplicates_and_pause_during_fetch(self):
        key = self.add()
        with self.assertRaises(ValueError):
            self.add(url=URL + "?track=123")
        self.service.check_due(10)
        entered, release = Event(), Event()
        def fetch(_):
            entered.set()
            release.wait(5)
            return "Field Notes", [NEW, OLD]
        self.fetch.side_effect = fetch
        worker = Thread(target=self.service.check_due, args=(4000,))
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertTrue(self.row()["checking"])
            self.service.change(dict(action="pause", id=key))
        finally:
            release.set()
            worker.join(5)
        self.assertFalse(self.calls)
        self.service.check_due(5000)
        self.assertFalse(self.row()["enabled"])
        self.service.change(dict(action="resume", id=key))
        self.service.check_due(5001)
        self.assertTrue(self.manager.wait_for_idle())
        self.assertEqual(len(self.calls), 1)
        self.service.change(dict(action="remove", id=key))
        self.assertFalse(self.make_service().snapshot()["items"])
        self.assertTrue((self.root / "b.mp4").is_file())

    def test_saved_tasks_are_skipped_and_different_output_is_eligible(self):
        self.add()
        self.service.check_due(1)
        self.manager.create_batch([TaskSeed("youtube", NEW["url"])], "video", "mp3", "standard", self.root)
        self.assertTrue(self.manager.wait_for_idle())
        self.fetch.return_value = ("Channel", [MORE, NEW, OLD])
        self.service.check_due(4000)
        self.assertTrue(self.manager.wait_for_idle())
        self.assertEqual([c[0] for c in self.calls], [NEW["url"], MORE["url"]])

    def test_newest_window_does_not_download_old_or_ambiguous_content(self):
        self.add()
        self.service.check_due(1)
        self.fetch.return_value = ("Channel", [NEW, OLD, MORE])
        self.service.check_due(4000)
        self.assertTrue(self.manager.wait_for_idle())
        self.assertEqual([c[0] for c in self.calls], [NEW["url"]])
        # A completely changed channel window is not reliable evidence for auto-download.
        other = {"url": VIDEO + "x" * 11, "title":"unknown"}
        self.fetch.return_value = ("Channel", [other])
        self.service.check_due(8000)
        self.assertEqual(self.row()["pending"], [other])
        self.assertEqual(self.service.updates, 2)

    def test_review_window_and_lightweight_badge(self):
        key = self.add(auto=False, url="https://www.youtube.com/playlist?list=PLTest")
        self.service.check_due(10)
        entries = [dict(url=VIDEO + f"{i:011}", title=str(i)) for i in range(120)]
        self.fetch.return_value = ("Set", [OLD, *entries])
        self.service.check_due(4010)
        badge = self.service.progress()
        self.assertEqual(badge["pending"], 120)
        self.assertEqual(self.row()["pending"], entries[:100])
        self.assertEqual(self.row()["pending_count"], 120)
        self.service.change(dict(action="ignore", id=key, urls=[entry["url"] for entry in self.row()["pending"]]))
        self.assertGreater(self.service.progress()["revision"], badge["revision"])
        self.assertEqual(self.row()["pending"], entries[100:])

    def test_large_drop_stays_for_review_after_selecting_one_and_restarting(self):
        key = self.add(url="https://www.youtube.com/playlist?list=PLTest")
        self.service.check_due(10)
        added = [dict(url=VIDEO + f"{i:011}", title=str(i)) for i in range(21)]
        self.fetch.return_value = ("Set", [OLD, *added])
        self.service.check_due(4000)
        self.assertEqual(self.row()["pending"], added)
        self.service.change(dict(action="ignore", id=key, urls=[added[0]["url"]]))
        self.service = self.make_service()
        self.service.check_due(8000)
        self.assertEqual(self.row()["pending"], added[1:])
        self.assertEqual(self.manager.list_batches(), [])
        self.fetch.return_value = ("Set", [OLD, *added, NEW])
        self.service.check_due(12000)
        self.assertTrue(self.manager.wait_for_idle())
        self.assertEqual([c[0] for c in self.calls], [NEW["url"]])
        self.assertEqual(self.row()["pending"], added[1:])

    def test_directory_error_does_not_lose_pending_and_stop_blocks_polling(self):
        bad = self.root / "file"
        bad.write_bytes(b"existing")
        key = self.add(profile={"name":"Review", "download_dir":str(bad)})
        self.service.check_due(1)
        self.fetch.return_value = ("Channel", [NEW, OLD])
        self.service.check_due(4000)
        self.assertEqual(self.row()["error"], "FEED_QUEUE")
        self.assertEqual(self.row()["pending"], [NEW])
        self.assertFalse(self.calls)
        self.service.change(dict(action="edit", id=key, interval=15, auto=False,
                                 profile={"name":"Review", "download_dir":str(self.root)}))
        self.service.change(dict(action="download", id=key, urls=[NEW["url"]]))
        self.assertTrue(self.manager.wait_for_idle())
        self.assertEqual(len(self.calls), 1)
        self.service.stop()
        self.assertFalse(self.service.check_due(10000))

    def test_invalid_inputs_are_rejected(self):
        for changes in ({"interval":1}, {"interval":True}, {"auto":1}, {"profile":{}},
                        {"url":NEW["url"]}, {"extra":"unknown"}, {"profile":{"name":"Bad", "download_dir":"../bad"}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.add(**changes)
        self.assertFalse(self.service.snapshot()["items"])
