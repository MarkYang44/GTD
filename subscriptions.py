"""One desktop-only polling worker. Store public page URLs, never signed streams or cookies."""
from __future__ import annotations

from itertools import islice
import json
import logging
import re
import sqlite3
from threading import Condition, Thread
import time
from urllib.parse import parse_qs, quote, unquote, urlsplit
import uuid

import yt_dlp

from collection_resolver import _preview_options
from download_errors import classify_download_error
from download_matches import media_key
from download_requests import normalize_presets
from task_control import TaskSeed


CHANNEL_LIMIT = 50
LIST_LIMIT = 500
AUTO_LIMIT = 20


def source_url(value):
    """Build the exact URL we will request, never forward an arbitrary host or query."""
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 2048:
        raise ValueError("请输入频道链接 / Enter a channel URL.")
    url = value.strip()
    parts = urlsplit(url if "://" in url else "https://" + url)
    if re.search(r"%2f", parts.path, re.I):
        raise ValueError("频道链接无效 / Invalid channel URL.")
    path = unquote(parts.path).rstrip("/")
    host = parts.netloc.lower() if parts.scheme in ("https", "http") else ""
    if host in ("www.youtube.com", "youtube.com", "m.youtube.com", "music.youtube.com"):
        base = "https://www.youtube.com"
        playlist = parse_qs(parts.query).get("list", [""])[0]
        if path in ("/playlist", "/watch") and re.fullmatch(r"[\w-]{3,150}", playlist, re.ASCII):
            return f"{base}/playlist?list={playlist}"
        channel = re.fullmatch(r"/(@[\w.-]{1,100}|(?:channel|c|user)/[\w.-]{1,100})(?:/(videos|shorts))?", path)
        if channel and channel[1].split("/")[-1] not in (".", ".."):
            handle = channel[1].lower() if channel[1].startswith("@") else channel[1]
            return f"{base}/{quote(handle, safe='/@')}/{channel[2] or 'videos'}"
    if host == "space.bilibili.com":
        args = parse_qs(parts.query)
        legacy = re.fullmatch(r"/([0-9]{1,20})/channel/(collection|series)detail", path)
        series = args.get("type") == ["series"]
        if legacy:
            series = legacy[2] == "series"
            path = f"/{legacy[1]}/lists/" + args.get("sid", [""])[0]
        space = re.fullmatch(r"/([0-9]{1,20})(?:/(?:upload/)?video|/lists/([0-9]{1,20}))?", path)
        if space:
            target = "video" if not space[2] else "lists/" + space[2] + ("?type=series" if series else "")
            return f"https://{host}/{space[1]}/{target}"
    raise ValueError("请使用 YouTube 频道、播放列表或 Bilibili 空间、合集 / Use a YouTube channel or playlist, or a Bilibili space or collection.")


def _platform(url):
    return "bilibili" if url.startswith("https://space.bilibili.com/") else "youtube"


def _playlist(url):
    return "/playlist?" in url or "/lists/" in url


def read_channel(url, factory=yt_dlp.YoutubeDL):
    platform = _platform(url)
    limit = LIST_LIMIT if _playlist(url) else CHANNEL_LIMIT
    options = dict(_preview_options(platform), playlistend=limit + 1, socket_timeout=12,
                   extractor_retries=1, retries=1)
    entries = {}
    with factory(options) as ydl:
        info = ydl.extract_info(url, download=False) or {}
        for index, item in enumerate(islice(info.get("entries") or (), limit + 1)):
            if index == limit:
                if _playlist(url):
                    raise ValueError("FEED_LIMIT")
                break
            if not item or item.get("availability") in ("private", "premium_only", "subscriber_only"):
                continue
            if item.get("live_status") in ("is_live", "is_upcoming", "post_live"):
                continue
            video_id = str(item.get("bvid") or item.get("id") or "")
            if platform == "youtube" and re.fullmatch(r"[\w-]{11}", video_id, re.ASCII):
                link = "https://www.youtube.com/watch?v=" + video_id
            elif platform == "bilibili":
                raw = str(item.get("url") or "").split("?")[0].rstrip("/").split("/")[-1]
                code = next((s for s in (raw, video_id) if re.fullmatch(r"BV[a-zA-Z0-9]+|av[0-9]+", s)), None)
                if not code:
                    continue
                link = "https://www.bilibili.com/video/" + code
            else:
                continue
            entries.setdefault(link, {"url": link, "title": str(item.get("title") or video_id or link)[:300]})
    if not entries:
        raise ValueError("FEED_EMPTY")
    title = info.get("title") or info.get("channel") or info.get("uploader") or unquote(urlsplit(url).path).strip("/").split("/")[0]
    return str(title)[:180], list(entries.values())


class Subscriptions:
    def __init__(self, store, manager, fetch=read_channel):
        self.store, self.manager, self.fetch = store, manager, fetch
        self.condition = Condition()
        self.stopping = False
        self.checking = None
        self.updates = self.revision = 0
        with store.connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS subscriptions (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS feed_seen (id TEXT, url TEXT, PRIMARY KEY(id, url))")
            self.items = {key: json.loads(payload) for key, payload in db.execute("SELECT id, payload FROM subscriptions")}

    def progress(self):
        """Piggyback a badge and change number on the local queue poll."""
        with self.condition:
            if self.items:
                return dict(revision=self.revision, pending=sum(len(row["pending"]) for row in self.items.values()))

    def snapshot(self, queued=0):
        with self.condition:
            items = [dict(row, checking=key == self.checking, pending=row["pending"][:100],
                          pending_count=len(row["pending"])) for key, row in self.items.items()]
            return {"items": items, "queued": queued}

    def _save(self, item, seen=()):
        key = item["id"]
        with self.store.connection() as db:
            db.execute("INSERT OR REPLACE INTO subscriptions VALUES (?, ?)", (key, json.dumps(item, ensure_ascii=False)))
            db.executemany("INSERT OR IGNORE INTO feed_seen VALUES (?, ?)", ((key, url) for url in seen))
        self.items[key] = item
        self.revision += 1

    def change(self, body):
        if not isinstance(body, dict):
            raise ValueError("Expected a subscription action.")
        action, key = body.get("action"), body.get("id")
        with self.condition:
            queued = 0
            if action != "add" and (not isinstance(key, str) or key not in self.items):
                raise ValueError("找不到订阅 / Subscription not found.")
            if action in ("add", "edit"):
                field = "url" if action == "add" else "id"
                if (body.keys() != {"action", field, "profile", "interval", "auto"}
                        or type(body["interval"]) is not int or body["interval"] not in (15, 60, 360, 1440)
                        or type(body["auto"]) is not bool):
                    raise ValueError("订阅选项无效 / Invalid subscription settings.")
                profile, = normalize_presets([body["profile"]])
                if not profile["download_dir"]:
                    raise ValueError("请选择保存目录 / Choose a download folder.")
                if action == "add":
                    url = source_url(body["url"])
                    if any(row["url"] == url for row in self.items.values()):
                        raise ValueError("已订阅这个频道 / Already subscribed.")
                    if len(self.items) >= 50:
                        raise ValueError("最多订阅 50 个频道 / Limit of 50 subscriptions.")
                    item = dict(id=uuid.uuid4().hex, url=url, title=url, enabled=True, initialized=False,
                                pending=[], error="", checked=0, queued=0)
                else:
                    item = self.items[key]
                self._save(dict(item, interval=body["interval"], auto=body["auto"], profile=profile, due=0))
            elif action in ("check", "pause", "resume", "remove") and body.keys() == {"action", "id"}:
                if action == "remove":
                    with self.store.connection() as db:
                        db.execute("DELETE FROM feed_seen WHERE id=?", (key,))
                        db.execute("DELETE FROM subscriptions WHERE id=?", (key,))
                    del self.items[key]
                    self.revision += 1
                else:
                    row = self.items[key]
                    if action == "check" and (not row["enabled"] or self.checking == key):
                        return self.snapshot()
                    self._save(dict(row, enabled=action != "pause", due=0))
            elif action in ("download", "ignore") and body.keys() == {"action", "id", "urls"}:
                row, urls = self.items[key], body["urls"]
                if not isinstance(urls, list) or not 1 <= len(urls) <= 100 or not all(isinstance(u, str) for u in urls):
                    raise ValueError("请选择 1–100 项 / Choose 1–100 items.")
                chosen = set(urls)
                entries = [entry for entry in row["pending"] if entry["url"] in chosen]
                if len(entries) != len(urls):
                    raise ValueError("请刷新订阅 / Refresh this subscription.")
                if action == "download":
                    queued = self._submit(row, entries)
                self._save(dict(row, pending=[entry for entry in row["pending"] if entry["url"] not in chosen],
                                queued=queued, error="" if row["error"] == "FEED_QUEUE" else row["error"]))
            else:
                raise ValueError("未知订阅操作 / Unknown subscription action.")
            self.condition.notify()
            return self.snapshot(queued)

    def _submit(self, item, entries):
        profile = item["profile"]
        manager = self.manager()
        platform = _platform(item["url"])
        args = {k: profile[k] for k in ("media_type", "audio_format", "subtitle_options", "output_options")}
        existing = manager.download_matches(**args)
        seeds = [TaskSeed(platform, e["url"], e["title"], collection=item["title"]) for e in entries
                 if media_key(platform, e["url"]) not in existing]
        if seeds:
            manager.create_batch(seeds, **args, speed_mode=profile["speed_mode"],
                                 download_dir=profile["download_dir"], guard_active=True)
        return len(seeds)

    def _accept(self, item, name, entries):
        key = item["id"]
        urls = [entry["url"] for entry in entries]
        new = []
        auto = item["auto"]
        if item["initialized"]:
            # Only read IDs in this bounded window, even after years of polling.
            slots = ",".join("?" for _ in urls)
            with self.store.connection() as db:
                seen = {r[0] for r in db.execute(
                    f"SELECT url FROM feed_seen WHERE id=? AND url IN ({slots})", (key, *urls))}
            end = len(entries)
            if not _playlist(item["url"]):
                # Older uploads can slide in at the bottom. Without an anchor,
                # leave the entire new window for review instead of guessing.
                if seen:
                    end = max(i for i, url in enumerate(urls) if url in seen)
                else:
                    auto = False
            new = [entry for entry in entries[:end] if entry["url"] not in seen]
        previous = item["pending"]
        item.update(title=name, initialized=True, pending=new + previous)
        # Commit first so even a crash before enqueue leaves every item reviewable.
        self._save(item, urls)
        self.updates += len(new)
        if auto and 0 < len(new) <= AUTO_LIMIT:
            try:
                count = self._submit(item, new)
            except (ValueError, OSError):
                self._save(dict(item, error="FEED_QUEUE"))
            else:
                self._save(dict(item, queued=count, pending=previous))

    def check_due(self, now):
        with self.condition:
            if self.stopping or self.checking:
                return False
            due = (item for item in self.items.values() if item["enabled"] and item["due"] <= now)
            row = min(due, key=lambda item: item["due"], default=None)
            if not row:
                return False
            self.checking = row["id"]
            self.revision += 1
        try:
            error = ""
            try:
                name, entries = self.fetch(source_url(row["url"]))
            except Exception as exc:
                error = str(exc) if str(exc) in ("FEED_EMPTY", "FEED_LIMIT") else classify_download_error(
                    exc, _platform(row["url"]), stage="collection").error_code
            with self.condition:
                # Pause, edits and removal invalidate any in-flight fetch.
                if not self.stopping and self.items.get(row["id"]) is row:
                    item = dict(row, checked=now, due=now + row["interval"] * 60, error=error, queued=0)
                    if error:
                        self._save(item)
                    else:
                        self._accept(item, name, entries)
        finally:
            with self.condition:
                self.checking = None
                self.revision += 1
        return True

    def start(self):
        Thread(target=self._run, name="subscriptions", daemon=True).start()

    def stop(self):
        with self.condition:
            self.stopping = True
            self.condition.notify()

    def _run(self):
        while True:
            with self.condition:
                if self.stopping:
                    return
                next_check = min((row["due"] for row in self.items.values() if row["enabled"]), default=None)
                if next_check is None or next_check > time.time():
                    self.condition.wait(None if next_check is None else min(60, max(0, next_check - time.time())))
                    continue
            try:
                self.check_due(time.time())
            except (OSError, ValueError, sqlite3.Error):
                logging.warning("Subscription check could not be committed")
                with self.condition:
                    if not self.stopping:
                        self.condition.wait(60)
