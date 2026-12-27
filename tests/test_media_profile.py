"""A format preview is a plan, not a stored stream URL or executable yt-dlp expression."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import yt_dlp

from media_profile import attach_selector, describe_formats, normalize_output, choose_variant
from file_naming import render_stem
from output_files import claim_final_output_with_version


def stream(name, height, codec, size, **fields):
    return dict(format_id=name, url="https://media.invalid/" + name, ext="mp4",
                protocol="https", height=height, width=int(height * 16 / 9) if height else None,
                fps=30, vcodec=codec, acodec="none", filesize=size) | fields


FORMATS = [
    stream("a", None, "none", 50, acodec="mp4a.40.2", ext="m4a"),
    stream("b", None, "none", 80, acodec="opus", ext="webm"),
    stream("low", 360, "avc1.42", 150, acodec="aac"),
    stream("hd", 720, "avc1.64", 450),
    stream("hd-vp", 720, "vp09.0", 400),
    stream("full", 1080, "vp9", 850),
    stream("high", 2160, "av01.0", 2400, fps=60),
]


class MediaProfileTests(TestCase):
    def select(self, options, formats=FORMATS):
        with yt_dlp.YoutubeDL({"quiet": True, "format": "bestvideo+bestaudio/best",
                              "merge_output_format": "mp4", "check_formats": False}) as ydl:
            attach_selector(ydl, options)
            result = list(ydl.format_selector({"formats": formats, "incomplete_formats": False,
                                                "has_merged_format": True}))
        return result[0]["format_id"] if result else None

    def test_codec_preference_and_caps_use_the_actual_yt_dlp_selector(self):
        for opts, expected in [
            ({}, "high+b"), ({"quality": "1080p"}, "full+b"),
            ({"quality": "720p"}, "hd-vp+b"), ({"quality": "480p"}, "low"),
            ({"codec": "h264"}, "hd+a"), ({"codec": "av1", "quality": "1440p"}, "full+b"),
            ({"codec": "hevc"}, "high+b"),
        ]:
            self.assertEqual(self.select(opts), expected, opts)

    def test_vertical_video_and_unknown_sizes(self):
        portrait = stream("portrait", 1280, "avc1", None, width=720, acodec="mp4a.40.2")
        self.assertEqual(self.select({"quality": "720p"}, [portrait]), "portrait")
        self.assertIsNone(self.select({"quality": "480p"}, [portrait]))
        formats = describe_formats({"formats": [portrait]})
        self.assertEqual(formats[0]["resolution"], "720×1280")
        self.assertIsNone(formats[0]["bytes"])
        self.assertEqual(formats[0]["quality"], "720p")

    def test_summary_counts_audio_once_excludes_private_stream_fields(self):
        rows = describe_formats({"formats": FORMATS + [dict(FORMATS[-1], has_drm=True, filesize=9999)]})
        self.assertNotIn("media.invalid", str(rows))
        self.assertEqual(len(rows), 5)
        self.assertEqual(choose_variant(rows, {})["bytes"], 2480)
        self.assertEqual(choose_variant(rows, {"codec": "h264"})["bytes"], 500)
        self.assertEqual(choose_variant(rows, {"quality": "480p"})["bytes"], 150)
        self.assertEqual(choose_variant(rows, {"quality": "720p"})["codec"], "vp9")
        self.assertIsNone(choose_variant(rows[:1], {"quality": "360p"}))
        self.assertEqual(describe_formats({"id": "flat entry"}), [])

    def test_partial_metadata_and_bitrate_estimates(self):
        self.assertEqual(describe_formats({"_type": "url", "height": 1080, "width": 1920}), [])
        self.assertEqual(describe_formats({"formats": [FORMATS[-1]]}), [])
        fmt = stream("ig", 1080, "hvc1", None, acodec="aac", tbr=500)
        row = describe_formats({"formats": [fmt], "duration": 8})[0]
        self.assertEqual(row["bytes"], 500000)
        self.assertEqual(row["codec"], "hevc")
        rows = describe_formats({"formats": [None, {}, dict(fmt, tbr=float("nan"), fps=float("inf"))]})
        self.assertIsNone(rows[0]["bytes"])
        self.assertIsNone(rows[0]["fps"])
        self.assertIsNone(describe_formats({"formats": [dict(FORMATS[1], filesize=None), FORMATS[-1]]})[0]["bytes"])

    def test_only_known_profile_values_are_accepted(self):
        self.assertEqual(normalize_output({"quality": "best", "codec": "auto", "template": ""}), {})
        self.assertEqual(normalize_output(None), {})
        for bad in ([], {"quality": False}, {"quality": "360p/best"}, {"codec": []},
                    {"codec": "other"}, {"format": "all"}, {"template": 123},
                    *({"template": name} for name in ("../{title}", "C:\\{id}", "{title!s}",
                        "{title.__class__}", "{a}", "{title}{", "{}", "foo", ".{id}", "{id}\nX", "{title}" * 30))):
            with self.assertRaises(ValueError, msg=str(bad)):
                normalize_output(bad)
        with self.assertRaises(ValueError):
            normalize_output({"quality": "720p"}, "audio")

    def test_template_never_controls_directories_or_reinterprets_metadata(self):
        info = dict(title="地平线/海:边 {id}", uploader="旅行者", id="ab123", upload_date="20261224",
                    width=1920, height=1080, vcodec="avc1.420")
        template = "{index} {date} {uploader} [{platform}] {title} - {quality} - {codec} ({id})"
        stem = render_stem(template, info, "youtube", 2)
        self.assertEqual(stem, "002 2026-12-24 旅行者 [YouTube] 地平线_海_边 {id} - 1080p - H.264 (ab123)")
        for title in ("CON", "aux.log", "nul", "..", "Lpt1", ".hidden", "a\u202eb", "x\\../:y", "海" * 250):
            stem = render_stem("{title}", {"title": title}, "youtube", 1)
            self.assertNotIn(stem.casefold(), ("con", "aux.log", "nul", "lpt1", ""))
            self.assertFalse(stem.startswith("."))
            self.assertLessEqual(len(stem.encode()), 180)
            self.assertNotRegex(stem, r'[\u202e/\\:]')

    def test_template_claim_preserves_existing_files(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            existing = root / "作者 - 标题.mp4"
            existing.write_bytes(b"old")
            source = root / "temp.mp4"
            source.write_bytes(b"new")
            name = render_stem("{uploader} - {title}", {"uploader": "作者", "title": "标题"}, "bilibili", 1)
            target, version = claim_final_output_with_version(source, name, 1)
            self.assertEqual((target.name, version), ("作者 - 标题 (2).mp4", 2))
            self.assertEqual(existing.read_bytes(), b"old")
