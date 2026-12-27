"""Portable clip boundaries and caption choices shared by previews and transfers."""
from __future__ import annotations

import re

from download_errors import DownloadErrorInfo, DownloadFailure

MAX_SECONDS = 7 * 24 * 3600
_LANGUAGE = re.compile(r"[a-zA-Z]{2,8}(?:[-_][a-zA-Z0-9]{1,12}){0,4}")


def seconds(value):
    """Canonical seconds, to the millisecond. Colon-separated fields are sexagesimal."""
    if type(value) not in (str, int, float):
        raise ValueError("片段时间无效 / Invalid time.")
    raw = str(value).strip()
    if re.fullmatch(r"[0-9]{1,6}(?::[0-5]?[0-9]){0,2}(?:\.[0-9]{1,3})?", raw):
        fields = raw.split(":")
        total = sum(float(field) * (60 ** i) for i, field in enumerate(reversed(fields)))
        if total <= MAX_SECONDS:
            return f"{total:.3f}".rstrip("0").rstrip(".")
    raise ValueError("请使用秒数或 时:分:秒 / Use seconds or HH:MM:SS.")


def normalize_section(value, media_type):
    choices = {}
    if "start" in value or "end" in value:
        start, end = seconds(value.get("start", 0)), seconds(value.get("end"))
        if float(end) <= float(start):
            raise ValueError("结束时间须晚于开始时间 / End must be after start.")
        choices.update(start=start, end=end)
    for key in ("language", "secondary"):
        if key not in value:
            continue
        lang = value[key]
        if (media_type != "subtitle" or not isinstance(lang, str)
                or len(lang) > 35 or not _LANGUAGE.fullmatch(lang)):
            raise ValueError("请选择有效的字幕语言 / Choose a valid subtitle language.")
        if key == "language" and lang.lower() == "auto":
            continue
        if key == "secondary" and (not choices.get("language") or lang.lower() in ("auto", choices["language"])):
            raise ValueError("双语字幕需要两种不同的语言 / Choose two different languages.")
        choices[key] = lang.lower()
    return choices


def duration(info):
    value = info.get("duration")
    if type(value) in (float, int) and 0 < value <= MAX_SECONDS:
        return round(value, 3)
    return None


def chapters(info):
    result = []
    rows = info.get("chapters")
    if not isinstance(rows, list):
        return result
    for chapter in rows[:500]:
        if not isinstance(chapter, dict):
            continue
        start, end = chapter.get("start_time"), chapter.get("end_time")
        if (type(start) not in (int, float) or type(end) not in (int, float)
                or not 0 <= start < end <= MAX_SECONDS or round(start, 3) >= round(end, 3)):
            continue
        result.append({"title": str(chapter.get("title") or "")[:160],
                       "start": round(start, 3), "end": round(end, 3)})
    return result


def clip_range(info, options):
    start, end = float(options["start"]), float(options["end"])
    length = duration(info)
    if info.get("is_live") or (length and end > length):
        raise DownloadFailure(DownloadErrorInfo(
            "CLIP_RANGE", "片段超出时长或来源为直播", "请按点播视频的时长调整起止时间", False))
    return {"start_time": start, "end_time": end}


def section_stem(stem, options, codes=(), suffix=""):
    """Keep the range and languages intact, leaving room for a version and extension."""
    def stamp(raw):
        whole, dot, fraction = raw.partition(".")
        n = int(whole)
        return f"{n // 3600:02}-{n // 60 % 60:02}-{n % 60:02}{dot}{fraction}"
    if options.get("end"):
        suffix += f" [{stamp(options['start'])}_{stamp(options['end'])}]"
    if codes:
        suffix += "." + ".".join(codes)
    budget = max(0, 230 - len(suffix.encode("utf-8")))
    return (stem.encode("utf-8")[:budget].decode("utf-8", "ignore").rstrip(" .") or "Untitled") + suffix


def caption_tracks(info):
    """Return one text format per language. Never return stream data to the UI."""
    result = {}
    for source in ("subtitles", "automatic_captions"):
        tracks = info.get(source)
        if not isinstance(tracks, dict):
            continue
        for code, formats in tracks.items():
            if (not isinstance(code, str) or len(code) > 35 or not _LANGUAGE.fullmatch(code)
                    or code in ("danmaku", "live_chat", "chat", "auto") or not isinstance(formats, list)):
                continue
            fmt = next((f for ext in ("srt", "vtt", "ass", "ttml")
                        for f in formats if isinstance(f, dict) and f.get("ext") == ext), None)
            if fmt:
                automatic = source == "automatic_captions" or code.startswith("ai-")
                # YouTube lists one translation per original track (e.g. zh-Hans-en).
                # Retain a single choice for each target language and prefer originals.
                code = code.lower()
                if source == "automatic_captions":
                    target, _, origin = code.rpartition("-")
                    if target and origin in result and not result[origin][1]:
                        code = target
                result.setdefault(code, (fmt, automatic))
    return result


def language_choices(info, tracks=None):
    if tracks is None:
        tracks = caption_tracks(info)
    original = str(info.get("language") or "").lower()
    def rank(code):
        return (tracks[code][1], not code.endswith("-orig"), code != original, code != "en",
                not code.startswith("zh"), code)
    return [{"code": code, "automatic": tracks[code][1]} for code in sorted(tracks, key=rank)[:300]]


def selected_languages(languages, options):
    codes = [row["code"] for row in languages]
    chosen = []
    for key in ("language", "secondary"):
        if key == "secondary" and not options.get(key):
            break
        lang = options.get(key)
        code = next((c for c in codes if not lang or c == lang), None)
        if not code and lang:
            # Also accept a source's generic language for a regional request.
            base = lang.split("-")[0]
            code = next((c for c in codes if c.removeprefix("ai-").removesuffix("-orig") in (lang, base)), None)
        if not code and lang:
            code = next((c for c in codes if c.removeprefix("ai-").split("-")[0] == lang), None)
        if not code or code in chosen:
            raise DownloadFailure(DownloadErrorInfo(
                "SUBTITLE_UNAVAILABLE", "未找到所选字幕", "请检查来源提供的语言或切换为单语字幕", False))
        chosen.append(code)
    return chosen
