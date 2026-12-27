"""An upgrade can index a download without changing the file or its queue entry."""
from pathlib import Path
import tempfile
import unittest

from desktop_library import DesktopHistory
from file_naming import archive_folder
from media_profile import normalize_output
from output_files import claim_final_output_with_version, format_filesize
from task_history import TaskHistoryStore


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.path = self.root / "短字幕.srt"
        self.path.write_bytes(b"x" * 1207)
        self.old = TaskHistoryStore(self.root / "history.sqlite3")
        self.source = "https://www.youtube.com/watch?v=aaaaaaaaaaa"
        self.batch = dict(id="batch", created_at=1, tasks=[dict(
            id="subtitle", platform="youtube", url=self.source + "&token=secret#private", media_type="subtitle",
            status="completed", title="First day", collection="Archive",
            result=dict(filesize="0.00 MB", filepath=str(self.path), uploader="Studio"),
            attempts=[dict(finished_at=2)],
        )])
        self.old.save_batch(self.batch)

    def test_upgrade_retention_refresh_and_removal(self):
        db = DesktopHistory(self.old.path)
        item, = db.library()["items"]
        self.assertEqual(item["bytes"], 1207)
        self.assertEqual(item["url"], self.source)
        self.assertEqual(item["uploader"], "Studio")
        self.assertEqual(item["collection"], "Archive")
        self.assertEqual(item["created"], 2)
        self.assertEqual(db.load_batches()[0]["tasks"][0]["result"]["filesize"], "1.18 KiB")
        self.assertNotIn("secret", str(item))
        db.library(dict(action="favorite", id="subtitle"))
        db.delete_batch("batch")
        db = DesktopHistory(self.old.path)
        self.assertTrue(db.library()["items"][0]["favorite"])
        moved = self.path.rename(self.path.with_suffix(".new"))
        self.assertIsNone(db.library()["items"][0]["bytes"])
        moved.rename(self.path)
        db.library(dict(action="unfavorite", id="subtitle"))
        self.assertFalse(db.library()["items"][0]["favorite"])
        db.library(dict(action="forget", id="subtitle"))
        db.save_batch(self.batch)
        self.assertEqual(DesktopHistory(self.old.path).library()["items"], [])
        self.assertEqual(self.path.read_bytes(), b"x" * 1207)

    def test_only_completed_files_and_safe_public_links(self):
        db = DesktopHistory(self.old.path)
        task, = self.batch["tasks"]
        self.batch["tasks"] = [
            dict(task, id="skip", status="failed"), dict(task, id="local", platform="local"),
            dict(task, id="foreign", url="https://example.org/private"),
            dict(task, id="ig", platform="instagram", url="https://instagram.com/p/abc/?img_index=2&session=secret"),
            dict(task, id="bili", platform="bilibili", url="https://www.bilibili.com/video/BV111?p=2&from=secret"),
        ]
        db.save_batch(self.batch)
        links = {item["id"]:item["url"] for item in db.library()["items"]}
        self.assertEqual(links, dict(subtitle=self.source, local=None, foreign=None,
                                     ig="https://instagram.com/p/abc/?img_index=2",
                                     bili="https://www.bilibili.com/video/BV111?p=2"))
        for change in ([], {"action":"forget","id":"subtitle","path":str(self.path)},
                       {"action":"delete","id":"subtitle"}, {"action":"favorite","id":1}):
            with self.assertRaises(ValueError):
                db.library(change)
        self.assertTrue(self.path.exists())

    def test_zero_unknown_and_estimated_sizes(self):
        self.path.write_bytes(b"")
        self.assertEqual(format_filesize(self.path, {"filesize": 1024}), "0 B")
        self.path.unlink()
        self.assertEqual(format_filesize(self.path, {"filesize": 701}), "701 B")
        self.assertEqual(format_filesize(self.path, {"filesize_approx": 1024}), "1.00 KiB")
        self.assertIn("未知", format_filesize(self.path, {}))
        self.assertIn("未知", format_filesize(self.root, {}))

    def test_safe_archives_collisions_and_no_overwrite(self):
        fields = {"platform":"YouTube", "uploader":".. / Studio: One"}
        layout = normalize_output({"organize":"collection"})
        self.assertEqual(archive_folder(layout, fields), "_ Studio_ One")
        self.assertEqual(archive_folder(layout, fields, "CON"), "_CON")
        self.assertEqual(archive_folder(dict(organize="platform"), fields), "YouTube")
        folder = archive_folder(layout, fields, "资料" * 100)
        self.assertLessEqual(len(folder.encode()), 80)
        with self.assertRaises(ValueError):
            normalize_output({"organize":"../escape"})
        directory = self.root / folder
        directory.mkdir()
        old = directory / "Clip.srt"
        old.write_bytes(b"old")
        new, version = claim_final_output_with_version(self.path, "Clip", 1, folder=folder)
        self.assertEqual((new, version), (directory / "Clip (2).srt", 2))
        self.assertEqual(old.read_bytes(), b"old")
        self.assertEqual(len(new.read_bytes()), 1207)

    def test_rejects_links_and_parent_paths(self):
        for folder in (".", "..", "../bad", "/bad"):
            with self.subTest(folder=folder), self.assertRaises(ValueError):
                claim_final_output_with_version(self.path, "Clip", 1, folder=folder)
        link = self.root / "redirect"
        try:
            link.symlink_to(self.root.parent, target_is_directory=True)
        except OSError:
            self.skipTest("Symlinks unavailable")
        with self.assertRaises(ValueError):
            claim_final_output_with_version(self.path, "Clip", 1, folder="redirect")
        self.assertTrue(self.path.is_file())
