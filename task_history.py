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

from task_models import BatchState


_BATCH_FIELDS = ('id', 'created_at', 'media_type', 'audio_format', 'speed_mode', 'download_dir', 'subtitle_options')
_TASK_FIELDS = (
    'id', 'index', 'platform', 'url', 'title', 'position', 'carousel_index', 'media_type',
    'audio_format', 'speed_mode', 'download_dir', 'speed_mode_used',
    'turbo_fallback', 'output_version', 'version_key', 'base_filepath',
    'status', 'attempt_count', 'subtitle_options', 'output_options', 'queue_order',
    'pause_requested', 'cancel_requested',
)
_RESULT_FIELDS = (
    'platform', 'title', 'filepath', 'filesize', 'media_type',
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
    if 'output_options' in fields and isinstance(value.get('output_options'), dict):
        selected['output_options'] = {key: item for key, item in value['output_options'].items()
                                      if key in ('quality', 'codec', 'template', 'start', 'end', 'language', 'secondary') and isinstance(item, str)}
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
        with self._connection() as connection:
            connection.execute('CREATE TABLE IF NOT EXISTS task_batches ('
                               'id TEXT PRIMARY KEY, created_at REAL NOT NULL, payload TEXT NOT NULL)')

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def save_batch(self, batch: BatchState) -> None:
        self.save_batches([batch])

    def save_batches(self, batches: list[BatchState]) -> None:
        rows = [(b['id'], b['created_at'], json.dumps(_safe_batch(b), ensure_ascii=False, allow_nan=False))
                for b in batches]
        with self._connection() as connection:
            connection.executemany('INSERT INTO task_batches (id, created_at, payload) VALUES (?, ?, ?) '
                                   'ON CONFLICT(id) DO UPDATE SET payload = excluded.payload, created_at = excluded.created_at',
                                   rows)

    def load_batches(self) -> list[BatchState]:
        with self._connection() as connection:
            rows = connection.execute('SELECT payload FROM task_batches ORDER BY created_at, rowid').fetchall()
        return [json.loads(row[0]) for row in rows]

    def delete_batch(self, batch_id: str) -> None:
        with self._connection() as connection:
            connection.execute('DELETE FROM task_batches WHERE id = ?', (batch_id,))
