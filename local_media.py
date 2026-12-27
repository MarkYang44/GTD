"""Local media metadata and deterministic, serializable export plans."""
from __future__ import annotations

from fractions import Fraction
import math
import re

from download_errors import DownloadErrorInfo, DownloadFailure
from media_sections import normalize_section

HEIGHTS = (0, 480, 720, 1080, 1440, 2160)
# Relative to the source bitrate, with a ceiling for uncompressed input.
PRESETS = {"small": (.32, .045), "balanced": (.56, .08), "high": (.82, .14)}


def failure(code, message, suggestion="请检查文件后重新选择", retryable=False):
    return DownloadFailure(DownloadErrorInfo(code, message, suggestion, retryable))


def _number(value):
    try:
        number = float(value)
        return number if 0 < number < math.inf else 0
    except (TypeError, ValueError):
        return 0


def describe(raw, size):
    """Return only public fields. Track numbers are one-based, stream indices are absolute."""
    streams = raw.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise failure("INVALID_MEDIA", "输入文件不包含视频画面")
    width, height = video.get("width", 0), video.get("height", 0)
    if any(int(x.get("rotation", 0)) % 180 == 90 for x in video.get("side_data_list", [])):
        width, height = height, width
    duration = round(_number(raw.get("format", {}).get("duration")) or _number(video.get("duration")), 3)
    tracks = []
    for stream in streams:
        if stream.get("codec_type") != "audio":
            continue
        tags = stream.get("tags", {})
        tracks.append(dict(number=len(tracks) + 1, index=stream["index"], codec=stream.get("codec_name", ""),
                           channels=stream.get("channels", 0), language=tags.get("language", "")[:24],
                           title=tags.get("title", "")[:120], default=bool(stream.get("disposition", {}).get("default"))))
    try:
        fps = float(Fraction(video.get("avg_frame_rate", "0")))
    except (ValueError, ZeroDivisionError):
        fps = 0
    rate = _number(video.get("bit_rate")) or (size * 8 / duration if duration else 0)
    return dict(width=width, height=height, index=video["index"], codec=video.get("codec_name", ""),
                fps=round(fps, 3), duration=duration, bytes=size, kbps=round(rate / 1000), tracks=tracks)


def _crop(value, width, height):
    if isinstance(value, str) and value in ("1:1", "16:9", "9:16", "4:3"):
        a, b = map(int, value.split(":"))
        w, h = min(width, height * a // b), min(height, width * b // a)
        w, h = w & ~1, h & ~1
        x, y = (width - w) // 2 & ~1, (height - h) // 2 & ~1
    elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}(?::[0-9]{1,5}){3}", value):
        w, h, x, y = map(int, value.split(":"))
    else:
        raise ValueError("裁切参数无效 / Invalid crop.")
    if min(w, h) < 16 or x + w > width or y + h > height or (w | h | x | y) & 1:
        raise ValueError("请在画面内使用偶数像素裁切 / Use even pixels within the frame.")
    return f"{w}:{h}:{x}:{y}"


def plan(info, kind, options):
    """Split audio into independent tasks, keeping video and all its selected tracks together."""
    keys = {"start", "end", "tracks"}
    if kind == "video":
        keys.update(("crop", "quality", "height"))
    if kind not in ("video", "audio") or not isinstance(options, dict) or options.keys() - keys:
        raise ValueError("本地媒体选项无效 / Invalid local media options.")
    job = normalize_section(options, kind)
    if job and (not info["duration"] or float(job["end"]) > info["duration"]):
        raise ValueError("片段超出视频时长 / Range exceeds video duration.")
    tracks = info["tracks"]
    selection = options.get("tracks", "default")
    if not tracks and kind == "audio":
        raise failure("NO_AUDIO", "该视频没有音轨")
    if selection == "default":
        default = next((i for i, row in enumerate(tracks, 1) if row["default"]), 1)
        selection = [default] if tracks else "mute"
    if selection == "all":
        if len(tracks) > 100:
            raise ValueError("最多选择 100 条音轨 / Select up to 100 tracks.")
        selection = list(range(1, len(tracks) + 1)) if kind == "audio" else ("all" if tracks else "mute")
    if isinstance(selection, list):
        if (not 1 <= len(selection) <= 100 or not all(type(n) is int and 1 <= n <= len(tracks) for n in selection)
                or len(set(selection)) != len(selection) or (kind == "video" and len(selection) != 1)):
            raise ValueError("音轨选择无效 / Invalid track selection.")
        if kind == "audio":
            return [dict(job, track=n) for n in selection]
        selection = selection[0]
    elif kind != "video" or selection not in ("all", "mute"):
        raise ValueError("音轨选择无效 / Invalid track selection.")
    quality, height = options.get("quality", "balanced"), options.get("height", 1080)
    if not isinstance(quality, str) or quality not in PRESETS or type(height) is not int or height not in HEIGHTS:
        raise ValueError("压缩设置无效 / Invalid compression settings.")
    if "crop" in options:
        job["crop"] = _crop(options["crop"], info["width"], info["height"])
    return [dict(job, quality=quality, height=height, track=selection)]


def bitrate_limits(info):
    """Source and pixel caps for the encoder and the editor's size estimate, in kbit/s."""
    return {key: (info["kbps"] * ratio, min(60, info["fps"] or 30) * bpp / 1000)
            for key, (ratio, bpp) in PRESETS.items()}


def video_target(info, job):
    width, height = info["width"], info["height"]
    if job.get("crop"):
        width, height = map(int, job["crop"].split(":")[:2])
    if min(width, height) < 2:
        raise failure("INVALID_MEDIA", "无效的视频尺寸")
    factor = min(1, (job["height"] or height) / height)
    w, h = (min(n & ~1, max(2, int(n * factor / 2 + .5) * 2)) for n in (width, height))
    source, pixels = bitrate_limits(info)[job["quality"]]
    limit = w * h * pixels
    kbps = max(100, round(min(limit, source or limit)))
    return w, h, kbps
