"""Local-only estimates based on allowlisted metadata from the normal preview."""
from __future__ import annotations

import re

from download_errors import DownloadFailure
from media_sections import chapters, clip_range, duration, language_choices, section_stem, selected_languages
from audio_output import audio_output_profile, audio_quality_label
from file_naming import archive_folder, format_stem, name_fields
from media_profile import CODECS, choose_variant, describe_formats


def summarize_source(info, platform):
    """Do not keep signed URLs, headers or the extractor result in the preview store."""
    formats = info.get("formats")
    candidates = [f for f in formats if isinstance(f, dict) and f.get("vcodec") == "none"
                  and f.get("acodec") not in (None, "none") and not f.get("has_drm")] if isinstance(formats, list) else []
    audio = candidates[-1] if candidates else info
    lossless = next((f for f in reversed(candidates) if str(f.get("acodec")).startswith("flac")), audio)

    def audio_fields(stream):
        fields = {}
        for key, pattern in (("ext", r"[A-Za-z0-9]{1,10}"), ("acodec", r"[\w.-]{1,40}")):
            value = stream.get(key)
            if isinstance(value, str) and re.fullmatch(pattern, value):
                fields[key] = value
        bitrate = stream.get("abr")
        if type(bitrate) in (int, float) and 0 < bitrate < 10**6:
            fields["abr"] = bitrate
        return fields

    return {"fields": name_fields(info, platform), "variants": describe_formats(info),
            "duration": duration(info), "chapters": chapters(info), "is_live": bool(info.get("is_live")),
            "languages": None if info.get("_type") in ("url", "url_transparent") else language_choices(info),
            "audio": audio_fields(audio), "lossless": audio_fields(lossless)}


_SAMPLE = summarize_source({
    "title": "Ocean Light", "id": "GTD01", "uploader": "Studio", "upload_date": "20261201",
    "ext": "m4a", "acodec": "mp4a.40.2", "abr": 128,
}, "youtube")


def output_plan(entry, preferences, subtitles):
    """Recalculate without resolving a link. A flat playlist may not know its formats yet."""
    source = entry.source if entry and entry.source else _SAMPLE
    fields = source["fields"]
    options = preferences.output_options
    video = preferences.media_type == "video"
    captions = preferences.media_type == "subtitle"
    languages = source.get("languages") if entry else None
    error = None
    codes = [options[k] for k in ("language", "secondary") if k in options]
    try:
        if entry and options.get("end"):
            clip_range(source, options)
        if captions and languages is not None:
            codes = selected_languages(languages, options)
    except DownloadFailure as exc:
        error = exc.info
    rows = source["variants"] if video else []
    if options.get("end") and source.get("duration") and not error:
        fraction = (float(options["end"]) - float(options["start"])) / source["duration"]
        rows = [dict(row, bytes=int(row["bytes"] * fraction) if row["bytes"] else None) for row in rows]
    variant = choose_variant(rows, options)
    quality = codec = None
    suffix = ""
    if video:
        extension = "mkv" if subtitles else "mp4"
        if variant:
            quality, codec = variant["quality"], CODECS.get(variant["codec"])
        elif not entry:
            quality = options.get("quality", "1080p")
            codec = CODECS.get(options.get("codec", "h264"))
    elif captions:
        extension = "srt"
        quality = codec = "SRT"
    else:
        fmt = preferences.audio_format
        profile = audio_output_profile(source["lossless" if fmt == "flac" else "audio"], fmt)
        extension = profile.output_ext
        quality = profile.used.upper()
        codec = profile.source_acodec if profile.used == "source" else quality
        suffix = f" [{audio_quality_label(profile)}]"
    template = options.get("template")
    if not template:
        template = "{title}" if fields["platform"] == "YouTube" else "{title} [{id}]"
    else:
        suffix = ""
    stem = format_stem(template, fields, entry.position if entry else 1, quality, codec)
    stem = section_stem(stem, options, codes, suffix)
    folder = archive_folder(options, fields, entry.collection if entry else "")
    if folder:
        stem = f"{folder}/{stem}"
    return {
        "chapters": source.get("chapters", []), "duration": source.get("duration"),
        "languages": languages, "error_code": error.error_code if error else None,
        "reason": error.message if error else None,
        "sample": not entry, "filename": f"{stem}.{extension}",
        "variants": rows, "variant": variant,
        "unavailable": bool(error or (rows and not variant)),
        "codec_fallback": bool(options.get("codec") and variant and options["codec"] != variant["codec"]),
    }


def decorate_preview(preview, preferences, subtitles):
    payload = preview.to_dict()
    for item, entry in zip(payload["entries"], preview.entries):
        if not entry.selectable or not entry.source:
            continue
        plan = output_plan(entry, preferences, subtitles)
        if plan["variant"]:
            item["variant"] = plan["variant"]
        if preferences.media_type == "subtitle" or any(k in preferences.output_options for k in ("template", "end", "organize")):
            item["filename"] = plan["filename"]
        if plan["codec_fallback"]:
            item["codec_fallback"] = True
            payload["requires_selection"] = True
        if plan["unavailable"]:
            item.update(selectable=False, error_code=plan["error_code"] or "FORMAT_UNAVAILABLE",
                        unavailable_reason=plan["reason"] or "没有符合画质上限的格式，请提高上限或选择原画")
            payload["requires_selection"] = True
    return payload
