"""Desktop media index. Only successful GTD outputs, independent of batch retention."""
from __future__ import annotations

import json
import re
from pathlib import Path
import stat
from urllib.parse import parse_qs, urlencode, urlsplit

from media_sources import detect_platform
from task_history import TaskHistoryStore


def _source(platform, url):
    """Keep the shareable video URL, never copy signed arguments into the library."""
    if platform == "local" or not url or detect_platform(url, normalizer=lambda value: value) != platform:
        return None
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname or parts.username is not None:
        return None
    key = {"youtube": "v", "instagram": "img_index", "bilibili": "p"}[platform]
    value = parse_qs(parts.query).get(key, [""])[0]
    pattern = r"[\w-]{1,64}" if key == "v" else r"\d{1,10}"
    query = urlencode({key: value}) if re.fullmatch(pattern, value, re.ASCII) else ""
    return parts._replace(scheme="https", netloc=parts.hostname, fragment="", query=query).geturl()


class DesktopHistory(TaskHistoryStore):
    def __init__(self, path):
        super().__init__(path)
        with self.connection() as db:
            # Backfill earlier desktop releases once, before the manager prunes old batches.
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='library' AND type='table'").fetchone():
                db.execute("CREATE TABLE library (id TEXT PRIMARY KEY, created REAL NOT NULL, "
                           "payload TEXT, favorite INTEGER NOT NULL DEFAULT 0)")
                self._index(db, (json.loads(row[0]) for row in db.execute("SELECT payload FROM task_batches")))

    def _store(self, connection, batches):
        super()._store(connection, batches)
        self._index(connection, batches)

    @staticmethod
    def _index(db, batches):
        def rows():
            for batch in batches:
                for task in batch["tasks"]:
                    result = task.get("result") or {}
                    if task["status"] != "completed" or not result.get("filepath"):
                        continue
                    path = Path(result["filepath"])
                    if not path.is_absolute():
                        continue
                    attempts = task.get("attempts") or [{}]
                    created = attempts[-1].get("finished_at") or batch["created_at"]
                    item = dict(path=str(path), name=path.name, title=result.get("title") or task.get("title"),
                                platform=task["platform"], media_type=task["media_type"],
                                uploader=result.get("uploader"), collection=task.get("collection"),
                                resolution=result.get("resolution"), format=result.get("format"),
                                url=_source(task["platform"], task.get("url")))
                    yield task["id"], created, json.dumps(item, ensure_ascii=False)

        db.executemany("INSERT OR IGNORE INTO library(id, created, payload) VALUES (?, ?, ?)", rows())

    def library(self, change=None):
        """Never accept a path from the renderer, and never modify a user's media."""
        with self.connection() as db:
            if change is not None:
                if not isinstance(change, dict) or change.keys() != {"action", "id"} or not isinstance(change["id"], str):
                    raise ValueError("Invalid library request.")
                action = change["action"]
                if action not in ("favorite", "unfavorite", "forget"):
                    raise ValueError("Unknown library action.")
                # A tombstone prevents a later write of another task in this batch from re-adding it.
                if action == "forget":
                    db.execute("UPDATE library SET payload=NULL, favorite=0 WHERE id=?", (change["id"],))
                else:
                    db.execute("UPDATE library SET favorite=? WHERE id=?", (action == "favorite", change["id"]))
                return {"ok": True}
            rows = db.execute("SELECT id, created, favorite, payload FROM library "
                              "WHERE payload IS NOT NULL ORDER BY created DESC, rowid DESC").fetchall()
        # A detached drive must not hold a queue/database lock.
        items = []
        for key, created, favorite, payload in rows:
            item = json.loads(payload)
            try:
                info = Path(item["path"]).stat()
                size = info.st_size if stat.S_ISREG(info.st_mode) else None
            except (OSError, ValueError):
                size = None
            items.append(dict(item, id=key, created=created, favorite=bool(favorite), bytes=size))
        return {"items": items}
