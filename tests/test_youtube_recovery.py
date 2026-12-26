"""Exercise GTD's selectors with yt-dlp and deterministic media responses."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yt_dlp

import collection_resolver
import downloader
from download_errors import classify_download_error


class YouTubeRecoveryTests(unittest.TestCase):
    def select(self, unavailable, media_type="video"):
        tested = []

        def probe(filename, info, test=False):
            self.assertTrue(test)
            tested.append(info["format_id"])
            if info["format_id"] in unavailable:
                raise yt_dlp.utils.DownloadError("HTTP Error 403: Forbidden")
            return True, False

        formats = [
            dict(format_id="137", ext="mp4", height=1080, vcodec="avc1", acodec="none"),
            dict(format_id="251", ext="webm", abr=160, vcodec="none", acodec="opus"),
            dict(format_id="139", ext="m4a", abr=48, vcodec="none", acodec="mp4a.40.5"),
            dict(format_id="18", ext="mp4", height=360, vcodec="avc1", acodec="mp4a.40.2"),
        ]
        for fmt in formats:
            fmt["url"] = "https://example.invalid/" + fmt["format_id"]

        with tempfile.TemporaryDirectory() as folder, patch("downloader._find_cookie_file", return_value=None):
            options = downloader._build_ydl_options(
                "youtube", Path(folder), 1, 1, media_type=media_type,
                audio_format="source", attempt_workspace=Path(folder),
            )
            with yt_dlp.YoutubeDL(options) as ydl, patch.object(ydl, "dl", side_effect=probe):
                info = ydl.process_ie_result({
                    "id": "example", "title": "sample", "formats": formats,
                    "extractor": "youtube", "extractor_key": "Youtube",
                    "webpage_url": "https://example.invalid/watch",
                }, download=False)
        return info["format_id"], tested

    def test_rejected_audio_keeps_best_working_video(self):
        self.assertEqual(self.select({"251"})[0], "137+139")

    def test_audio_only_skips_rejected_stream(self):
        self.assertEqual(self.select({"251"}, "audio")[0], "139")

    def test_falls_back_to_combined_stream(self):
        self.assertEqual(self.select({"251", "139"})[0], "18")

    def test_working_top_formats_stop_probing(self):
        selected, tested = self.select(set())
        self.assertEqual(selected, "137+251")
        self.assertCountEqual(tested, ["137", "251"])

    def test_preview_and_other_platforms_do_not_probe(self):
        with patch("collection_resolver.find_cookie_file", return_value=None):
            self.assertNotIn("check_formats", collection_resolver._preview_options("youtube"))
        for platform in ("bilibili", "instagram"):
            self.assertNotIn("check_formats", downloader._build_ydl_options(platform, Path("."), 1, 1))

    def test_media_forbidden_is_distinct_from_login_required(self):
        error = Exception("ERROR: unable to download video data: HTTP Error 403: Forbidden")
        self.assertEqual(classify_download_error(error, "youtube").error_code, "MEDIA_FORBIDDEN")
        self.assertEqual(classify_download_error(error, "instagram").error_code, "AUTH_REQUIRED")
        login = Exception("Private video. Sign in to confirm your access.")
        self.assertEqual(classify_download_error(login, "youtube").error_code, "AUTH_REQUIRED")
