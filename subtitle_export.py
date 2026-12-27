"""Bounded SRT export. Both languages come from the source, never a translation service."""
from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess

from download_errors import DownloadErrorInfo, DownloadFailure

MAX_BYTES = 16 * 1024 * 1024
_TIME = r"([0-9]{1,4}):([0-5][0-9]):([0-5][0-9])[,.]([0-9]{1,3})"
_TIMING = re.compile(_TIME + r"\s*-->\s*" + _TIME)


def _millis(hour, minute, second, fraction):
    return ((int(hour) * 60 + int(minute)) * 60 + int(second)) * 1000 + int(fraction.ljust(3, "0"))


def _stamp(value):
    seconds, millis = divmod(value, 1000)
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02},{millis:03}"


def _read_srt(path: Path):
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("Subtitle too large")
    if path.suffix == ".srt":
        return path.read_text(encoding="utf-8-sig")
    if path.suffix == ".ttml":
        from yt_dlp.utils import dfxp2srt
        data = path.read_bytes()
        if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)", data, re.I):
            raise ValueError("Unexpected XML declaration")
        return dfxp2srt(data)
    # Force a text demuxer. Never interpret a subtitle as a playlist or another URL.
    fmt = {".vtt": "webvtt", ".ass": "ass"}[path.suffix]
    result = subprocess.run([
        shutil.which("ffmpeg") or "ffmpeg", "-nostdin", "-loglevel", "error",
        "-protocol_whitelist", "pipe", "-f", fmt, "-i", "pipe:0", "-c:s", "srt", "-f", "srt", "pipe:1"
    ], input=path.read_bytes(), capture_output=True, check=True, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return result.stdout.decode("utf-8-sig")


def render_srt(paths, options, cancel_token=None):
    """Sweep cue boundaries so unequal timings retain both lines without guessed alignment."""
    lower = round(float(options.get("start", 0)) * 1000)
    upper = round(float(options.get("end", 10**8)) * 1000)
    events = []
    for track, path in enumerate(paths):
        if cancel_token:
            cancel_token.raise_if_cancelled()
        count = len(events)
        text = _read_srt(path).replace("\r\n", "\n").replace("\r", "\n")
        for index, block in enumerate(re.split(r"\n[ \t]*\n+", text.strip())):
            lines = block.splitlines()
            if lines and lines[0].strip().isdigit():
                lines.pop(0)
            timing = _TIMING.match(lines[0].strip()) if lines else None
            content = "\n".join(lines[1:]).strip()
            if not timing or not content:
                continue
            start = max(lower, _millis(*timing.groups()[:4]))
            end = min(upper, _millis(*timing.groups()[4:]))
            if start < end:
                if len(events) >= 200000 or len(content) > 16384:
                    raise ValueError("Excessive caption data")
                events.extend(((start, track, index, content), (end, track, index, "")))
        if len(events) == count:
            raise DownloadFailure(DownloadErrorInfo(
                "SUBTITLE_EMPTY", "所选范围内没有可导出的字幕", "请更换语言或调整时间范围", False))

    output, active, size = [], {}, 0
    previous = lower
    for moment, track, index, content in sorted(events):
        if moment > previous and active:
            lines = dict.fromkeys(active[key] for key in sorted(active))
            block = (f"{len(output) + 1}\n{_stamp(previous - lower)} --> {_stamp(moment - lower)}\n"
                     + "\n".join(lines) + "\n\n")
            size += len(block.encode("utf-8"))
            if size > MAX_BYTES:
                raise ValueError("Subtitle export too large")
            output.append(block)
        previous = moment
        if content:
            active[track, index] = content
            if len(active) > 64:
                raise ValueError("Too many overlapping cues")
        else:
            active.pop((track, index), None)
    return "".join(output)
