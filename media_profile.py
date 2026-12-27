"""Validated, portable download choices. No raw format expressions or stream URLs."""
from __future__ import annotations

import math
import re

from media_sections import normalize_section

QUALITIES = ("best", "4320p", "2160p", "1440p", "1080p", "720p", "480p", "360p", "240p", "144p")
CODECS = {"h264": "H.264", "hevc": "HEVC", "vp9": "VP9", "av1": "AV1"}
TOKEN = re.compile(r"\{(title|id|uploader|platform|date|index|quality|codec)\}")
INVALID_NAME = re.compile(r'[\x00-\x1f\x7f-\x9f<>:"/\\|?*\u202a-\u202e\u2066-\u2069\ud800-\udfff]')


def normalize_output(value=None, media_type="video"):
    """Omit default choices so old history and default submissions still compare equal."""
    if value is None:
        return {}
    if not isinstance(value, dict) or value.keys() - {"quality", "codec", "template", "organize", "start", "end", "language", "secondary"}:
        raise ValueError("下载选项无效 / Invalid output options.")
    quality, codec = value.get("quality", "best"), value.get("codec", "auto")
    if quality not in QUALITIES or not isinstance(codec, str) or codec not in ("auto", *CODECS):
        raise ValueError("请选择有效的画质和编码 / Choose a valid quality and codec.")
    result = {}
    if quality != "best":
        result["quality"] = quality
    if codec != "auto":
        result["codec"] = codec
    if result and media_type != "video":
        raise ValueError("画质和视频编码仅适用于视频 / Quality and codec require video.")
    result.update(normalize_section(value, media_type))
    organize = value.get("organize", "")
    if organize not in ("", "author", "collection", "platform"):
        raise ValueError("请选择归档方式 / Choose a valid folder layout.")
    if organize:
        result["organize"] = organize
    template = value.get("template", "")
    if not isinstance(template, str) or len(template) > 120 or INVALID_NAME.search(template):
        raise ValueError("命名模板不能含路径或非法字符，最多 120 字符 / Use a filename of up to 120 characters without paths.")
    template = template.strip()
    if template:
        literal = TOKEN.sub("", template)
        if template.startswith(".") or literal == template or "{" in literal or "}" in literal:
            raise ValueError("请使用支持的命名字段，如 {title} / Use a supported field such as {title}.")
        result["template"] = template
    return result


def codec_key(value):
    raw = str(value or "").lower()
    for key, prefixes in (("h264", ("avc", "h264", "h.264")), ("hevc", ("hvc", "hev", "h265", "h.265")),
                          ("vp9", ("vp9", "vp09")), ("av1", ("av01", "av1"))):
        if raw.startswith(prefixes):
            return key
    return "other"


def _number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < 2**53 and math.isfinite(value):
        return value
    return None


def short_edge(fmt):
    # Vertical 720×1280 and horizontal 1280×720 share the same limit.
    width, height = (_number(fmt.get(key)) for key in ("width", "height"))
    return int(min(width, height) if width and height else height or 0)


def _aac(fmt):
    return str(fmt.get("acodec", "")).lower().startswith(("aac", "mp4a"))


def _allowed(fmt, limit):
    return not fmt.get("has_drm") and (not limit or 0 < short_edge(fmt) <= limit)


def attach_selector(ydl, options):
    """Constrain the native yt-dlp selector, preserving its stream probes and merging."""
    if not options or not (options.get("quality") or options.get("codec")):
        return
    codec = options.get("codec")
    limit = int(options.get("quality", "0p")[:-1])
    select = ydl.format_selector

    def select_video(ctx):
        formats = ctx["formats"]
        audio = [f for f in formats if f.get("vcodec") == "none" and not f.get("has_drm")]
        videos = [f for f in formats if f.get("vcodec") != "none" and _allowed(f, limit)]
        # Preference may fall back to another codec, but never exceed the user's cap.
        preferred = [f for f in videos if codec_key(f.get("vcodec")) == codec]
        for group in (preferred, videos):
            if not group:
                continue
            sound = sorted(audio, key=_aac) if codec == "h264" and group is preferred else audio
            chosen = next(iter(select({**ctx, "formats": sound + group})), None)
            if chosen is not None:
                yield chosen
                return
            if preferred == videos:
                return

    ydl.format_selector = select_video


def _size(stream, duration):
    size = _number(stream.get("filesize")) or _number(stream.get("filesize_approx"))
    if size:
        return int(size)
    kbps = _number(stream.get("tbr")) or _number(stream.get("abr")) or _number(stream.get("vbr"))
    return int(kbps * 125 * duration) if kbps and duration else None


def describe_formats(info):
    """Collapse extractor formats into bounded, display-only rows, best first."""
    source = info.get("formats")
    if not source and info.get("_type") in ("url", "url_transparent"):
        # A flat playlist item may have a poster dimension but no media formats.
        return []
    formats = [f for f in (source if isinstance(source, (tuple, list)) else [info])
               if isinstance(f, dict) and not f.get("has_drm")]
    duration = _number(info.get("duration"))
    audio = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
    aac = next((f for f in reversed(audio) if _aac(f)), None)
    rows = {}
    # yt-dlp supplies formats from least to most preferred. As in bv+ba/b,
    # prefer separate tracks when available, otherwise use a combined file.
    for f in sorted(formats, key=lambda item: item.get("acodec") == "none" and bool(audio)):
        edge = short_edge(f)
        if not edge or f.get("vcodec") == "none":
            continue
        if f.get("acodec") == "none" and not audio:
            # The native bv+ba/b selector cannot produce a silent separate stream.
            continue
        codec = codec_key(f.get("vcodec"))
        width, height = _number(f.get("width")), _number(f.get("height"))
        quality = f"{edge}p"
        size = _size(f, duration)
        if f.get("acodec") == "none" and audio:
            sound = aac if codec == "h264" and aac else audio[-1]
            audio_size = _size(sound, duration)
            size = size + audio_size if size and audio_size else None
        rows.pop((edge, codec), None)
        rows[edge, codec] = {
            "quality": quality, "codec": codec, "fps": _number(f.get("fps")), "bytes": size,
            "resolution": f"{int(width)}×{int(height)}" if width and height else quality,
        }
    return list(reversed(rows.values()))[:48]


def choose_variant(rows, options):
    limit = int(options.get("quality", "0p")[:-1])
    allowed = [row for row in rows if not limit or int(row["quality"][:-1]) <= limit]
    return next((row for row in allowed if row["codec"] == options.get("codec")),
                allowed[0] if allowed else None)
