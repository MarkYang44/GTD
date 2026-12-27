"""Local-only estimates based on allowlisted metadata from the normal preview."""
from __future__ import annotations

import re

from audio_output import audio_output_profile, audio_quality_label
from file_naming import format_stem, name_fields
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
    rows = source["variants"] if video else []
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
    return {
        "sample": not entry, "filename": f"{stem}{suffix}.{extension}",
        "variants": rows, "variant": variant,
        "unavailable": bool(rows and not variant),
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
        if preferences.output_options.get("template"):
            item["filename"] = plan["filename"]
        if plan["codec_fallback"]:
            item["codec_fallback"] = True
            payload["requires_selection"] = True
        if plan["unavailable"]:
            item.update(selectable=False, error_code="FORMAT_UNAVAILABLE",
                        unavailable_reason="没有符合画质上限的格式，请提高上限或选择原画")
            payload["requires_selection"] = True
    return payload
