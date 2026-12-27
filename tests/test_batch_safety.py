"""Real preview and queue boundaries with synthetic metadata, no accounts or network."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import MagicMock, patch

import collection_resolver as resolver
from desktop_backend import create_desktop_app
from web_runtime import get_runtime


LINK = "https://youtu.be/abc00000001"
ALIAS = "https://www.youtube.com/watch?v=abc00000001&si=share"
BAD = "https://youtu.be/timeout0002"


class BatchSafetyTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / "输出" / "Demo.mp4"
        self.output.parent.mkdir()
        self.output.write_bytes(b"media")
        self.calls = []
        self.start_app()
        for name, value in (
            ("collection_resolver.find_cookie_file", None),
            ("app.resolve_inputs", self.resolve),
        ):
            mock = patch(name, side_effect=value) if value else patch(name, return_value=None)
            mock.start()
            self.addCleanup(mock.stop)

    def start_app(self):
        app = create_desktop_app(self.root / "data", self.output.parent, "local")
        self.client = app.test_client()
        self.manager = get_runtime(app).task_manager
        self.manager._runner = lambda url, **kwargs: {"filepath": str(self.output), "title": "Demo"}
        self.addCleanup(self.manager.shutdown)

    def resolve(self, inputs):
        factory = MagicMock()
        factory.return_value.__enter__.return_value.extract_info.side_effect = self.extract
        return resolver.resolve_inputs(inputs, ydl_factory=factory)

    def extract(self, url, download):
        self.assertFalse(download)
        self.calls.append(url)
        if url == BAD:
            raise TimeoutError("timed out: secret=should-not-escape")
        if "removed" in url:
            raise RuntimeError("This video is unavailable. secret=should-not-escape")
        if "list=broken" in url:
            def broken():
                raise RuntimeError("secret=should-not-escape")
                yield
            return {"_type": "playlist", "entries": broken()}
        if "instagram.com" in url:
            return {"_type": "playlist", "entries": [
                {"id": tag, "title": "Demo", "webpage_url": url} for tag in ("photo", "video")
            ]}
        return {"id": "demo", "title": "Demo", "webpage_url": url}

    def post(self, route, **body):
        return self.client.post("/api/" + route, json=body, headers={
            "Host": "127.0.0.1:51234", "Authorization": "Bearer local",
        })

    def preview(self, *links, **settings):
        result = self.post("preview", inputs=list(links), **settings)
        self.assertEqual(result.status_code, 200, result.get_data(as_text=True))
        self.assertNotIn("should-not-escape", result.get_data(as_text=True))
        return result.json

    def submit(self, preview, index=0, **settings):
        return self.post("download", preview_id=preview["preview_id"],
                         selected_entry_ids=[preview["entries"][index]["id"]], **settings)

    def test_inputs_continue_after_failure_and_keep_their_indices(self):
        links = [f"https://youtu.be/abc{i:08}" for i in range(20)]
        links[1] = BAD
        result = self.preview(*links)
        self.assertEqual(self.calls, links)
        entries = result["entries"]
        self.assertEqual(sum(item["selectable"] for item in entries), 19)
        self.assertEqual(entries[1]["input_index"], 2)
        self.assertEqual(result["retry_input_indices"], [2])
        self.assertEqual(entries[1]["error_code"], "NETWORK_TIMEOUT")
        self.assertEqual(entries[-1]["url"], links[-1])
        self.assertEqual(self.submit(result, 1).status_code, 400)
        self.assertEqual(self.submit(result, 19).status_code, 200)

    def test_invalid_and_lazy_errors_are_isolated_and_single_errors_stay_structured(self):
        result = self.preview("invalid", "https://youtube.com/playlist?list=broken", LINK)
        self.assertEqual([e["selectable"] for e in result["entries"]], [False, False, True])
        result = self.preview(BAD, BAD)
        self.assertFalse(any(e["selectable"] for e in result["entries"]))
        self.assertEqual(result["retry_input_indices"], [1, 2])
        response = self.post("preview", inputs=[BAD])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json["error_code"], "NETWORK_TIMEOUT")
        self.assertEqual(self.post("preview", inputs=[LINK] * 21).status_code, 400)

    def test_aliases_but_not_same_titles_or_different_parts_are_duplicates(self):
        bili = "https://www.bilibili.com/video/BV123"
        result = self.preview(LINK, ALIAS, "https://youtu.be/abc00000002",
                              bili, bili + "?p=2", bili + "?p=1&share=1")
        self.assertEqual([e.get("duplicate") for e in result["entries"]],
                         [None, "repeated", None, None, None, "repeated"])
        self.assertTrue(result["entries"][1]["selectable"])
        self.assertNotIn(ALIAS, self.calls)

    def test_reused_metadata_is_scoped_to_batch_and_does_not_merge_playlists(self):
        playlist = ALIAS + "&list=demo"
        result = self.preview(LINK, ALIAS, playlist, BAD, BAD)
        self.assertEqual(self.calls, [LINK, playlist, BAD])
        self.assertEqual(result["retry_input_indices"], [4, 5])
        self.assertEqual(len({item["id"] for item in result["entries"]}), 5)
        self.preview(ALIAS)
        self.assertEqual(self.calls[-1], ALIAS)

    def test_removed_source_is_not_a_cookie_error_and_limit_keeps_unprocessed_links(self):
        result = self.preview(LINK, "https://youtu.be/removed")
        self.assertEqual(result["entries"][1]["error_code"], "SOURCE_UNAVAILABLE")
        self.assertNotIn("Cookie", result["entries"][1]["unavailable_reason"])
        with patch.object(resolver, "MAX_PREVIEW_ENTRIES", 2):
            overflow = self.preview(LINK, BAD, ALIAS)
        self.assertTrue(overflow["truncated"])
        self.assertEqual(overflow["retry_input_indices"], [2, 3])

    def test_audio_format_is_part_of_the_output_and_failed_history_is_not_a_copy(self):
        audio = {"media_type": "audio", "audio_format": "mp3"}
        self.assertEqual(self.submit(self.preview(LINK, **audio), **audio).status_code, 200)
        self.assertTrue(self.manager.wait_for_idle())
        self.assertEqual(self.preview(ALIAS, **audio)["entries"][0]["duplicate"], "saved")
        for fmt in ("flac", "wav", "source"):
            self.assertFalse(self.preview(ALIAS, media_type="audio", audio_format=fmt)["requires_selection"])
        self.manager._runner = MagicMock(side_effect=RuntimeError("network timeout"))
        self.assertEqual(self.submit(self.preview(LINK)).status_code, 200)
        self.assertTrue(self.manager.wait_for_idle())
        self.assertFalse(self.preview(LINK)["requires_selection"])

    def test_carousel_items_remain_distinct_across_restart(self):
        url = "https://www.instagram.com/p/post/"
        preview = self.preview(url)
        self.assertEqual([e.get("duplicate") for e in preview["entries"]], [None, None])
        self.assertEqual(self.submit(preview, 1).status_code, 200)
        self.assertTrue(self.manager.wait_for_idle())
        self.start_app()
        self.assertEqual([e.get("duplicate") for e in self.preview(url)["entries"]], [None, "saved"])

    def test_saved_missing_and_different_output_intent(self):
        self.assertEqual(self.submit(self.preview(LINK)).status_code, 200)
        self.assertTrue(self.manager.wait_for_idle())
        self.start_app()
        saved = self.preview(ALIAS)
        self.assertTrue(saved["requires_selection"])
        self.assertEqual(saved["entries"][0]["duplicate"], "saved")
        self.assertTrue(saved["entries"][0]["selectable"])
        self.assertFalse(self.preview(LINK, media_type="audio")["requires_selection"])
        self.assertFalse(self.preview(LINK, subtitle_options={"subtitles": True})["requires_selection"])
        self.output.unlink()
        lost = self.preview(ALIAS)
        self.assertEqual(lost["entries"][0]["duplicate"], "missing")
        self.assertTrue(lost["entries"][0]["selectable"])
        self.assertTrue(lost["requires_selection"])

    def test_running_task_cannot_sneak_in_through_an_older_preview(self):
        gate = Event()
        self.addCleanup(gate.set)
        def runner(url, **kwargs):
            gate.wait(10)
            return {"filepath": str(self.output)}
        self.manager._runner = runner
        stale = self.preview(ALIAS)
        self.assertEqual(self.submit(self.preview(LINK)).status_code, 200)
        current = self.preview(ALIAS)
        self.assertEqual(current["entries"][0]["duplicate"], "active")
        self.assertFalse(current["entries"][0]["selectable"])
        self.assertEqual(self.submit(stale).status_code, 409)
        self.assertEqual(len(self.manager.list_batches()), 1)
        gate.set()
        self.assertTrue(self.manager.wait_for_idle())
        self.assertEqual(self.submit(self.preview(ALIAS)).status_code, 200)
