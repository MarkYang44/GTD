"""Read-only preview expansion for playlists, collections, and multipart media."""

from __future__ import annotations

import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field, fields, replace
from hashlib import sha256
from functools import partial
from itertools import islice
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import yt_dlp
import network_settings  # Apply direct networking to this process and helpers.

from download_errors import DownloadErrorInfo, DownloadFailure, classify_download_error
from download_matches import media_key
from output_planning import summarize_source
import media_sources
from media_sources import (
    BILIBILI,
    INSTAGRAM,
    YOUTUBE,
    detect_collection_platform,
    detect_platform,
    find_cookie_file,
    normalize_url,
    platform_http_headers,
)

MAX_PREVIEW_ENTRIES = 1000
MAX_PREVIEW_INPUTS = 20


class CollectionResolveError(DownloadFailure):
    """A collection could not be safely expanded into a public preview."""


@dataclass(frozen=True)
class CollectionEntry:
    id: str
    title: str
    platform: str
    url: str | None
    position: int
    thumbnail: str | None
    selectable: bool
    unavailable_reason: str | None
    title_is_generated: bool = False
    input_index: int = 1
    error_code: str | None = None
    carousel_index: int | None = None
    source: dict | None = field(default=None, repr=False, compare=False)
    collection: str = ""


@dataclass(frozen=True)
class CollectionPreview:
    id: str
    title: str
    platform: str
    entries: tuple[CollectionEntry, ...]
    is_single: bool
    requires_selection: bool = False
    truncated: bool = False
    title_is_generated: bool = False
    captions: bool = False
    input_key: bytes = field(default=b"", repr=False, compare=False)

    def to_dict(self) -> dict[str, object]:
        return {
            "preview_id": self.id,
            "title": self.title,
            "title_is_generated": self.title_is_generated,
            "platform": self.platform,
            "is_single": self.is_single,
            "requires_selection": self.requires_selection,
            "truncated": self.truncated,
            "entries": [{f.name: getattr(entry, f.name) for f in fields(entry) if f.name not in ("source", "collection")}
                        for entry in self.entries],
        }


def select_preview_entries(
    preview: CollectionPreview,
    entry_ids: list[str],
    limit: int = 100,
) -> list[CollectionEntry]:
    if not isinstance(entry_ids, list) or not all(
        isinstance(value, str) for value in entry_ids
    ):
        raise ValueError("条目选择格式无效")
    if not entry_ids:
        raise ValueError("请至少选择一个条目")
    if len(entry_ids) > limit:
        raise ValueError(f"一次最多选择 {limit} 个条目")
    if len(set(entry_ids)) != len(entry_ids):
        raise ValueError("不能重复选择同一条目")

    by_id = {entry.id: entry for entry in preview.entries}
    if any(entry_id not in by_id for entry_id in entry_ids):
        raise ValueError("所选条目不存在或预览已变化")
    selected = [by_id[entry_id] for entry_id in entry_ids]
    if any(not entry.selectable or not entry.url for entry in selected):
        raise ValueError("所选条目中包含不可下载内容")
    return selected


def _preview_options(platform: str) -> dict[str, object]:
    options: dict[str, object] = {
        "proxy": "",
        "extract_flat": "in_playlist",
        "skip_download": True,
        "lazy_playlist": True,
        "noplaylist": False,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 30,
        "extractor_retries": 3,
    }
    headers = platform_http_headers(platform)
    if headers:
        options["http_headers"] = headers
    cookie_file = find_cookie_file(platform)
    if cookie_file:
        options["cookiefile"] = media_sources.cookie_input(cookie_file)
    if platform == YOUTUBE:
        options.update(media_sources.youtube_js_options(shutil.which("node")))
    return options


def _entry_url(
    entry: dict,
    platform: str,
    source_url: str,
    position: int,
    multipart: bool,
) -> str | None:
    raw_url = (
        entry.get("webpage_url")
        or entry.get("original_url")
        or entry.get("url")
    )
    if isinstance(raw_url, str) and raw_url.startswith(("http://", "https://")):
        resolved = raw_url
    elif platform == YOUTUBE and entry.get("id"):
        resolved = f"https://www.youtube.com/watch?v={entry['id']}"
    elif platform == BILIBILI and entry.get("bvid"):
        resolved = f"https://www.bilibili.com/video/{entry['bvid']}"
    elif multipart:
        resolved = source_url
    else:
        return None

    if platform == BILIBILI and multipart:
        parts = urlsplit(resolved)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        query["p"] = str(position)
        resolved = urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
        )
    return normalize_url(resolved)


def _unavailable_reason(entry: dict, resolved_url: str | None) -> str | None:
    availability = str(entry.get("availability") or "").lower()
    if availability in {"private", "premium_only", "subscriber_only"}:
        return "内容不可访问"
    if resolved_url is None:
        return "源站未提供可下载链接"
    return None


def _platform_for_url(normalized: str) -> str | None:
    return detect_collection_platform(normalized) or detect_platform(normalized)


def resolve_collection(
    text: str,
    ydl_factory=yt_dlp.YoutubeDL,
    *,
    batch: bool = False,
    captions: bool = False,
) -> CollectionPreview:
    normalized = normalize_url(text)
    platform = _platform_for_url(normalized)
    if platform not in {YOUTUBE, INSTAGRAM, BILIBILI}:
        raise CollectionResolveError(
            DownloadErrorInfo("UNSUPPORTED_PLATFORM", "无法识别这个链接",
                              "请粘贴 YouTube、Instagram 或 Bilibili 链接", False)
        )

    try:
        options = _preview_options(platform)
        if captions:
            options.update(writesubtitles=True, writeautomaticsub=True, ignore_no_formats_error=True)
        if batch:
            # One unreachable host should not consume the whole batch's time budget.
            options.update(socket_timeout=10, extractor_retries=0)
        with ydl_factory(options) as ydl:
            info = ydl.extract_info(normalized, download=False)
            # Lazy playlists may make more requests when iterated. Keep these inside
            # the extractor lifetime and the per-input error boundary.
            return _expand_info(info, platform, normalized)
    except CollectionResolveError:
        raise
    except Exception as error:
        raise CollectionResolveError(
            classify_download_error(error, platform, stage="collection")
        ) from error


def _expand_info(info, platform, normalized):
    if not isinstance(info, dict):
        raise CollectionResolveError(
            classify_download_error(
                ValueError("extractor returned no metadata"),
                platform,
                stage="collection",
            )
        )

    raw_entries = info.get("entries")
    is_expanded = isinstance(raw_entries, (list, tuple)) or (
        raw_entries is not None and info.get("_type") in {"playlist", "multi_video"}
    )
    if is_expanded:
        entries_data = list(
            islice(iter(raw_entries or ()), MAX_PREVIEW_ENTRIES + 1)
        )
        truncated = len(entries_data) > MAX_PREVIEW_ENTRIES
        if truncated:
            entries_data = entries_data[:MAX_PREVIEW_ENTRIES]
    else:
        entries_data = [info]
        truncated = False
    multipart = platform == BILIBILI and info.get("_type") == "multi_video"

    entries: list[CollectionEntry] = []
    for position, raw_entry in enumerate(entries_data, start=1):
        entry = raw_entry if isinstance(raw_entry, dict) else {}
        url = _entry_url(entry, platform, normalized, position, multipart)
        unavailable_reason = _unavailable_reason(entry, url)
        selectable = bool(url) and unavailable_reason is None
        extractor_id = entry.get("id") or entry.get("display_id") or position
        entries.append(
            CollectionEntry(
                id=f"{position}:{extractor_id}",
                title=str(entry.get("title") or f"第 {position} 项"),
                platform=platform,
                url=url,
                position=position,
                thumbnail=(
                    str(entry["thumbnail"])
                    if entry.get("thumbnail")
                    else None
                ),
                selectable=selectable,
                unavailable_reason=unavailable_reason,
                title_is_generated=not bool(entry.get("title")),
                carousel_index=position if is_expanded and platform == INSTAGRAM else None,
                source=summarize_source(entry, platform) if selectable else None,
                collection=str(info.get("title") or "")[:180] if is_expanded else "",
            )
        )

    is_single = not is_expanded and len(entries) == 1
    title = info.get("title")
    title_is_generated = False
    if not title:
        title = entries[0].title if entries else "未命名合集"
        title_is_generated = entries[0].title_is_generated if entries else True
    return CollectionPreview(
        id=uuid.uuid4().hex,
        title=str(title),
        platform=platform,
        entries=tuple(entries),
        is_single=is_single,
        requires_selection=(not is_single or any(not entry.selectable for entry in entries)),
        truncated=truncated,
        title_is_generated=title_is_generated,
    )


def _failed_preview(text: str, position: int, error: DownloadFailure) -> CollectionPreview:
    """Keep a stable slot for the failed source without exposing extractor details."""
    entry = CollectionEntry(
        id="error", title=f"输入 {position}",
        platform=_platform_for_url(normalize_url(text)) or "unknown", url=None,
        position=1, thumbnail=None, selectable=False, input_index=position,
        unavailable_reason=error.info.message, error_code=error.info.error_code,
        title_is_generated=True,
    )
    return CollectionPreview(uuid.uuid4().hex, entry.title, entry.platform,
                             (entry,), False, title_is_generated=True)


def _input_key(text):
    url = normalize_url(text)
    # A watch link with list= can expand into a different playlist from its single video.
    if detect_platform(url) == YOUTUBE and "list" not in dict(parse_qsl(urlsplit(url).query)):
        return media_key(YOUTUBE, url)
    return url


def input_previews(inputs, resolve):
    """Share extraction within this submission only, preserving each original input slot."""
    cached = {}
    for position, text in enumerate(inputs, 1):
        key = _input_key(text)
        if key not in cached:
            try:
                preview = resolve(text, batch=len(inputs) > 1)
                if not preview.entries:
                    raise CollectionResolveError(classify_download_error(
                        ValueError("empty collection"), stage="collection"))
                cached[key] = preview
            except DownloadFailure as error:
                if len(inputs) == 1:
                    raise
                # Cache the public classification, not an exception traceback with extractor state.
                cached[key] = replace(error.info, technical_detail="")
        item = cached[key]
        if isinstance(item, DownloadErrorInfo):
            error = CollectionResolveError(item)
            yield position, _failed_preview(text, position, error), error
        else:
            yield position, item, None


def preview_input_key(inputs):
    """Bind explicit preview reuse to the original ordered inputs without retaining pasted text."""
    return sha256(repr(tuple(inputs)).encode("utf-8")).digest()


def resolve_inputs(
    inputs: list[str],
    ydl_factory=yt_dlp.YoutubeDL,
    *, captions: bool = False,
) -> CollectionPreview:
    if not isinstance(inputs, list) or not inputs or not all(
        isinstance(value, str) and value.strip() for value in inputs
    ):
        raise ValueError("请输入至少一个有效链接")
    if len(inputs) > MAX_PREVIEW_INPUTS:
        raise ValueError(f"一次最多解析 {MAX_PREVIEW_INPUTS} 行输入")

    merged_entries: list[CollectionEntry] = []
    previews: list[CollectionPreview] = []
    truncated = False
    resolve = partial(resolve_collection, ydl_factory=ydl_factory, **({"captions": True} if captions else {}))
    for input_position, preview, _ in input_previews(inputs, resolve):
        previews.append(preview)
        remaining = MAX_PREVIEW_ENTRIES - len(merged_entries)
        retained_entries = preview.entries[:remaining]
        if preview.truncated or len(retained_entries) < len(preview.entries):
            truncated = True
        for entry in retained_entries:
            merged_entries.append(
                replace(
                    entry,
                    id=f"{input_position}:{entry.id}",
                    position=len(merged_entries) + 1,
                    input_index=input_position,
                )
            )
        if len(merged_entries) >= MAX_PREVIEW_ENTRIES and input_position < len(inputs):
            truncated = True
            break

    platforms = {entry.platform for entry in merged_entries}
    platform = next(iter(platforms)) if len(platforms) == 1 else "mixed"
    is_single = (
        len(inputs) == 1
        and len(previews) == 1
        and previews[0].is_single
        and len(merged_entries) == 1
    )
    requires_selection = (
        not is_single
        or any(preview.requires_selection for preview in previews)
        or any(not entry.selectable for entry in merged_entries)
    )
    return CollectionPreview(
        id=uuid.uuid4().hex,
        title=(previews[0].title if is_single else f"下载预览（{len(merged_entries)} 项）"),
        title_is_generated=(previews[0].title_is_generated if is_single else True),
        input_key=preview_input_key(inputs),
        captions=captions,
        platform=platform,
        entries=tuple(merged_entries),
        is_single=is_single,
        requires_selection=requires_selection,
        truncated=truncated,
    )


class PreviewStore:
    def __init__(self, ttl_seconds: int = 1800, max_items: int = 100):
        if (
            not isinstance(max_items, int)
            or isinstance(max_items, bool)
            or max_items < 1
        ):
            raise ValueError("预览存储容量必须大于零")
        self.ttl_seconds = ttl_seconds
        self.max_items = max_items
        self._lock = threading.Lock()
        self._items: dict[str, tuple[float, CollectionPreview]] = {}

    def put(self, preview: CollectionPreview) -> str:
        with self._lock:
            now = time.monotonic()
            self._prune_locked(now)
            self._items[preview.id] = (
                now + self.ttl_seconds,
                preview,
            )
            while len(self._items) > self.max_items:
                oldest = min(self._items, key=lambda key: self._items[key][0])
                self._items.pop(oldest, None)
        return preview.id

    def get(self, preview_id: str) -> CollectionPreview | None:
        with self._lock:
            self._prune_locked(time.monotonic())
            item = self._items.get(preview_id)
            return item[1] if item else None

    def prune(self) -> None:
        with self._lock:
            self._prune_locked(time.monotonic())

    def _prune_locked(self, now: float) -> None:
        expired = [
            key
            for key, (deadline, _) in self._items.items()
            if deadline <= now
        ]
        for key in expired:
            self._items.pop(key, None)
