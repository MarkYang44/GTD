"""One-pass, single-component filenames for preview and atomic output claiming."""
from __future__ import annotations

import re
import unicodedata

from media_profile import CODECS, INVALID_NAME, TOKEN, codec_key, short_edge
from media_sources import PLATFORM_NAMES
from audio_output import display_audio_codec

_RESERVED = re.compile(r"^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]) *(?:\.|$)", re.I)


def name_fields(info, platform):
    date = str(info.get("upload_date") or info.get("release_date") or "")
    return {
        "title": str(info.get("title") or "Untitled")[:512],
        "id": str(info.get("id") or info.get("display_id") or "NA")[:128],
        "platform": PLATFORM_NAMES.get(platform, "GTD"),
        "uploader": str(info.get("uploader") or info.get("channel") or info.get("creator") or "Unknown")[:180],
        "date": f"{date[:4]}-{date[4:6]}-{date[6:]}" if re.fullmatch(r"\d{8}", date) else "NA",
    }


def format_stem(template, fields, index, quality, codec):
    fields = dict(fields, index=f"{index:03}", quality=quality or "NA", codec=codec or "NA")
    # Never pass a pattern or source metadata back through a second template engine.
    name = TOKEN.sub(lambda token: fields[token.group(1)], template)
    return safe_component(name, 180)


def archive_folder(options, fields, collection=""):
    mode = (options or {}).get("organize")
    if not mode:
        return ""
    if mode == "platform":
        return fields["platform"]
    name = collection if mode == "collection" and collection else fields["uploader"]
    return safe_component(name, 80)


def safe_component(name, limit):
    name = INVALID_NAME.sub("_", unicodedata.normalize("NFC", name)).strip(" .")
    if _RESERVED.match(name):
        name = "_" + name
    return name.encode("utf-8")[:limit].decode("utf-8", "ignore").rstrip(" .") or "Untitled"


def render_stem(template, info, platform, index, audio_format=None):
    if audio_format:
        quality = audio_format.upper()
        codec = display_audio_codec(info.get("acodec")) if audio_format == "source" else quality
    else:
        edge = short_edge(info)
        quality = f"{edge}p" if edge else None
        codec = CODECS.get(codec_key(info.get("vcodec")))
    return format_stem(template, name_fields(info, platform), index, quality, codec)
