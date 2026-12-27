"""Small SQLite repository for restart-safe local download history.

Only explicitly selected task metadata is stored: credentials, downloader
internals, progress events, and private error diagnostics never enter history.
Connections are short lived so the store works across executor threads.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
import sqlite3
from pathlib import Path

from output_files import format_filesize
from task_models import BatchState


_BATCH_FIELDS = ('id', 'created_at', 'media_type', 'audio_format', 'speed_mode', 'download_dir', 'subtitle_options')
_TASK_FIELDS = (
    'id', 'index', 'platform', 'url', 'title', 'collection', 'position', 'carousel_index', 'media_type',
    'audio_format', 'speed_mode', 'download_dir', 'speed_mode_used',
    'turbo_fallback', 'output_version', 'version_key', 'base_filepath',
    'status', 'attempt_count', 'subtitle_options', 'output_options', 'local_options', 'queue_order',
    'pause_requested', 'cancel_requested',
)
_RESULT_FIELDS = (
    'platform', 'title', 'filepath', 'filesize', 'media_type', 'uploader',
    'subtitle_status', 'subtitle_tracks', 'subtitle_languages', 'subtitle_warnings',
    'speed_mode_requested', 'speed_mode_used', 'turbo_fallback',
    'output_version_actual', 'cover_embedded', 'cover_source', 'fallback_cover',
    'format', 'acodec', 'audio_format_requested', 'audio_format_used',
    'audio_format_fallback', 'output_ext', 'source_acodec', 'source_abr_kbps',
    'resolution', 'fps', 'vcodec', 'local_extraction', 'audio_stream_index',
)
_ERROR_FIELDS = ('error_code', 'message', 'suggestion', 'retryable')
_ATTEMPT_FIELDS = ('number', 'status', 'started_at', 'finished_at', 'output_version')


def _select(value: dict, fields: tuple[str, ...]) -> dict:
    selected = {key: value[key] for key in fields if key in value
                and isinstance(value[key], (str, int, float, bool, type(None)))}
    if 'subtitle_options' in fields and isinstance(value.get('subtitle_options'), dict):
        selected['subtitle_options'] = {key: item for key, item in value['subtitle_options'].items()
                                        if key in ('subtitles', 'automatic', 'danmaku') and type(item) is bool}
    if 'local_options' in fields and value.get('platform') == 'local' and isinstance(value.get('local_options'), dict):
        selected['local_options'] = {k: v for k, v in value['local_options'].items()
                                     if k in ('start', 'end', 'track', 'crop', 'quality', 'height') and type(v) in (str, int)}
    if 'output_options' in fields and isinstance(value.get('output_options'), dict):
        selected['output_options'] = {key: item for key, item in value['output_options'].items()
                                      if key in ('quality', 'codec', 'template', 'organize', 'start', 'end', 'language', 'secondary') and isinstance(item, str)}
    if 'subtitle_warnings' in fields and isinstance(value.get('subtitle_warnings'), list):
        selected['subtitle_warnings'] = [item[:500] for item in value['subtitle_warnings'][:20] if isinstance(item, str)]
    return selected


def _safe_batch(batch: BatchState) -> dict:
    saved = _select(batch, _BATCH_FIELDS)
    saved['tasks'] = []
    for task in batch['tasks']:
        item = _select(task, _TASK_FIELDS)
        item['error'] = _select(task['error'], _ERROR_FIELDS) if isinstance(task.get('error'), dict) else None
        item['result'] = _select(task['result'], _RESULT_FIELDS) if isinstance(task.get('result'), dict) else None
        item['attempts'] = []
        for attempt in task.get('attempts', [])[-20:]:
            entry = _select(attempt, _ATTEMPT_FIELDS)
            entry['error'] = _select(attempt['error'], _ERROR_FIELDS) if isinstance(attempt.get('error'), dict) else None
            item['attempts'].append(entry)
        saved['tasks'].append(item)
    return saved


class TaskHistoryStore:
    """Commit a queue edit atomically, including moves between batches."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            connection.execute('CREATE TABLE IF NOT EXISTS task_batches ('
                               'id TEXT PRIMARY KEY, created_at REAL NOT NULL, payload TEXT NOT NULL)')

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def save_batch(self, batch: BatchState) -> None:
        self.save_batches([batch])

    def save_batches(self, batches: list[BatchState]) -> None:
        with self.connection() as connection:
            self._store(connection, [_safe_batch(batch) for batch in batches])

    def _store(self, connection, batches):
        rows = [(b['id'], b['created_at'], json.dumps(b, ensure_ascii=False, allow_nan=False))
                for b in batches]
        connection.executemany('INSERT INTO task_batches (id, created_at, payload) VALUES (?, ?, ?) '
                                   'ON CONFLICT(id) DO UPDATE SET payload = excluded.payload, created_at = excluded.created_at',
                                   rows)

    def load_batches(self) -> list[BatchState]:
        with self.connection() as connection:
            rows = connection.execute('SELECT payload FROM task_batches ORDER BY created_at, rowid').fetchall()
        batches = [json.loads(row[0]) for row in rows]
        for batch in batches:
            for task in batch["tasks"]:
                result = task.get("result") or {}
                if result.get("filesize") == "0.00 MB" and result.get("filepath"):
                    result["filesize"] = format_filesize(Path(result["filepath"]), {})
        return batches

    def delete_batch(self, batch_id: str) -> None:
        with self.connection() as connection:
            connection.execute('DELETE FROM task_batches WHERE id = ?', (batch_id,))
