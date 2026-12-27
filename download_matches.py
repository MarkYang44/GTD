"""Match media by content and requested output, independent of titles or destination."""
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


class ActiveDownload(ValueError):
    """A task started after the user opened the selection dialog."""


def media_key(platform, url, carousel_index=None):
    """Prefer stable IDs. Never strip arbitrary parameters on unknown URLs."""
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        parts = parsed.path.strip("/").split("/")
        params = parse_qs(parsed.query)
    except (TypeError, ValueError):
        return platform, url, carousel_index
    if platform == "youtube":
        video = ""
        if host in ("youtu.be", "www.youtu.be"):
            video = parts[0]
        elif host == "youtube.com" or host.endswith(".youtube.com"):
            if parts[0] == "watch":
                video = params.get("v", [""])[0]
            elif len(parts) > 1 and parts[0] in {"shorts", "embed", "live"}:
                video = parts[1]
        if video:
            return platform, video
    elif platform == "bilibili" and host in ("bilibili.com", "www.bilibili.com", "m.bilibili.com") and len(parts) > 1 and parts[0] == "video":
        return platform, parts[1], params.get("p", ["1"])[0]
    elif platform == "instagram" and host in ("instagram.com", "www.instagram.com", "m.instagram.com") and len(parts) > 1 and parts[0] in {"reel", "reels", "p", "tv"}:
        index = str(carousel_index) if carousel_index else params.get("img_index", [None])[0]
        return platform, parts[1], index
    return platform, url, carousel_index


def same_output(task, media_type, audio_format, subtitles, output_options=None):
    if task["media_type"] != media_type:
        return False
    # A different name or directory still leaves the same media on disk.
    previous, current = task.get("output_options") or {}, output_options or {}
    if media_type == "audio" and task.get("audio_format") != audio_format:
        return False
    return ((task.get("subtitle_options") or {}) == (subtitles or {})
            and all(previous.get(key) == current.get(key) for key in
                    ("quality", "codec", "start", "end", "language", "secondary")))


def mark_matches(payload, history, input_count):
    """Decorate a response only. Check files outside the queue lock, once per match."""
    seen = set()
    # Keep failed sources and links beyond the preview limit in the composer.
    retry = set(range(1, input_count + 1))
    for entry in payload["entries"]:
        if not entry.get("selectable") or not entry.get("url"):
            continue
        retry.discard(entry.get("input_index", 1))
        key = media_key(entry["platform"], entry["url"], entry.get("carousel_index"))
        matches = history.get(key, ())
        if None in matches:  # A queued/running task has no final file yet.
            entry["duplicate"] = "active"
            entry["selectable"] = False
        elif key in seen:
            entry["duplicate"] = "repeated"
        elif matches:
            entry["duplicate"] = "saved" if any(_exists(path) for path in matches) else "missing"
        seen.add(key)
        if entry.get("duplicate"):
            payload["requires_selection"] = True
    payload["retry_input_indices"] = sorted(retry)
    return payload


def _exists(path):
    try:
        return bool(path) and Path(path).is_file()
    except (OSError, ValueError):
        return False
