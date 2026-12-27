"""Thread-safe primitives used to control download attempts."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from download_errors import (
    DownloadCancelled,
    DownloadFailure,
    classify_download_error,
    public_error,
)
from download_matches import ActiveDownload, media_key, same_output
from download_logging import (
    get_download_logger,
    log_download_event,
    redact_value,
)
from output_files import (
    _PreparedOutputDir,
    prepare_output_dir,
    prepared_output_dir,
)


from task_models import AttemptState, BatchState, ProgressSnapshot, TaskState, TerminalStatus
from subtitle_preferences import normalize_subtitle_options
from media_profile import normalize_output

MAX_PUBLIC_ATTEMPTS = 20


class CancellationToken:
    """A cooperative, one-way cancellation signal."""

    def __init__(self) -> None:
        self._event = threading.Event()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise DownloadCancelled()


@dataclass(frozen=True)
class TaskSeed:
    platform: str
    url: str
    title: str | None = None
    position: int | None = None
    carousel_index: int | None = None
    collection: str = ""
    local_options: dict | None = None


class TaskManager:
    """Own a process-wide executor and public task state transitions."""

    TERMINAL_STATES = {"completed", "failed", "cancelled"}
    ACTIVE_STATES = {"running", "running_uninterruptible"}

    def __init__(
        self,
        runner: Callable[..., dict[str, object] | None],
        max_workers: int = 3,
        max_bilibili: int = 2,
        max_batches: int = 100,
        logger=None,
        capability_aware_runner: bool = False,
        directory_preparer: Callable[
            [str | Path | None], _PreparedOutputDir
        ] = prepare_output_dir,
        history_store=None,
        max_instagram: int = 1,
    ) -> None:
        if max_workers < 1 or max_bilibili < 1 or max_instagram < 1 or max_batches < 1:
            raise ValueError("任务管理器容量必须大于零")
        if not isinstance(capability_aware_runner, bool):
            raise ValueError("能力感知下载器标记必须是布尔值")
        self._runner = runner
        self._capability_aware_runner = capability_aware_runner
        self._directory_preparer = directory_preparer
        self._max_batches = max_batches
        self._lock = threading.RLock()
        self._drained = threading.Condition(self._lock)
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="media-download",
        )
        # Keep waiting work here, not inside an executor, so reordering, pausing
        # or a saturated platform never ties up a global worker.
        self._max_workers = max_workers
        self._limits = {"bilibili": max_bilibili, "instagram": max_instagram}
        self._running = Counter()
        self._outcomes = Counter()
        self._pending: list[tuple[str, TaskState]] = []
        self._order = 0
        self._stopping = False
        self._batches: dict[str, BatchState] = {}
        self._tokens: dict[str, CancellationToken] = {}
        self._futures: dict[str, Future] = {}
        self._generations: dict[str, int] = {}
        self._version_reservations: dict[str, set[int]] = {}
        self._logger = logger if logger is not None else get_download_logger()
        self._history_store = history_store
        self._deferred_saves: set[str] | None = None
        if history_store is not None:
            self._restore_history_locked()

    def create_batch(
        self,
        entries: list[TaskSeed],
        media_type: str,
        audio_format: str,
        speed_mode: str,
        download_dir: str | None = None,
        subtitle_options: dict | None = None,
        *,
        guard_active: bool = False,
        output_options: dict | None = None,
    ) -> dict[str, object]:
        subtitle_options = normalize_subtitle_options(subtitle_options, media_type)
        output_options = normalize_output(output_options, media_type)
        if not isinstance(entries, list) or not entries:
            raise ValueError("下载批次不能为空")
        if len(entries) > 100:
            raise ValueError("一次最多创建 100 个下载任务")
        if not all(isinstance(entry, TaskSeed) for entry in entries):
            raise ValueError("下载任务格式无效")
        prepared_dir = (
            download_dir
            if isinstance(download_dir, _PreparedOutputDir)
            else self._directory_preparer(download_dir)
        )
        prepared_output_dir(prepared_dir)
        resolved_download_dir = str(prepared_dir)

        with self._lock:
            if self._stopping:
                raise ValueError("下载服务正在退出")
            if guard_active:
                active = self._matches_locked(media_type, audio_format, subtitle_options, output_options, active_only=True)
                if any(media_key(seed.platform, seed.url, seed.carousel_index) in active for seed in entries):
                    raise ActiveDownload("已有相同任务正在处理，请重新预览")
            batch_id = uuid.uuid4().hex
            tasks: list[TaskState] = []
            for index, entry in enumerate(entries, start=1):
                version_key = self._seed_version_key(
                    entry,
                    media_type,
                    audio_format,
                    resolved_download_dir,
                )
                # Explicit templates can distinguish otherwise identical titles.
                # Final naming still uses an atomic claim if different seeds collide.
                if output_options.get("template"):
                    version_key += "\x1f" + output_options["template"]
                    if "{id}" in output_options["template"]:
                        version_key += "\x1f" + str(media_key(entry.platform, entry.url, entry.carousel_index))
                    if "{index}" in output_options["template"]:
                        version_key += f"\x1f{entry.position or index}"
                    for key in ("quality", "codec"):
                        if "{" + key + "}" in output_options["template"]:
                            version_key += "\x1f" + output_options.get(key, "")
                if output_options.get("organize"):
                    version_key += "\x1f" + output_options["organize"] + "\x1f" + entry.collection
                for field in ("start", "end", "language", "secondary"):
                    if field in output_options:
                        version_key += "\x1f" + output_options[field]
                output_version = self._reserve_version_locked(version_key)
                tasks.append(
                    self._new_task(
                        entry,
                        index,
                        media_type,
                        audio_format,
                        speed_mode,
                        download_dir=resolved_download_dir,
                        prepared_output_dir=prepared_dir,
                        output_version=output_version,
                        version_key=version_key,
                        subtitle_options=subtitle_options,
                        output_options=output_options,
                    )
                )
            batch: BatchState = {
                "id": batch_id,
                "created_at": time.time(),
                "media_type": media_type,
                "audio_format": audio_format,
                "speed_mode": speed_mode,
                "download_dir": resolved_download_dir,
                "subtitle_options": deepcopy(subtitle_options),
                "tasks": tasks,
            }
            self._batches[batch_id] = batch
            log_download_event(
                self._logger,
                "batch_created",
                batch_id=batch_id,
                task_count=len(tasks),
                media_type=media_type,
                audio_format=audio_format,
                speed_mode=speed_mode,
            )
            self._persist_batch_locked(batch_id)
            for task in tasks:
                self._submit_locked(batch_id, task)
            self._prune_locked()
            return self._public_batch(batch)

    def _matches_locked(self, media_type, audio_format, subtitles, output_options=None, *, active_only=False):
        matches = {}
        for batch in self._batches.values():
            for task in batch["tasks"]:
                if task["platform"] == "local" or not same_output(task, media_type, audio_format, subtitles, output_options):
                    continue
                if task["status"] not in self.TERMINAL_STATES or self._recoverable(task):
                    path = None
                elif not active_only and task["status"] == "completed":
                    path = (task.get("result") or {}).get("filepath") or ""
                else:
                    continue
                key = media_key(task["platform"], task["url"], task.get("carousel_index"))
                matches.setdefault(key, []).append(path)
        return matches

    def download_matches(self, media_type, audio_format, subtitle_options, output_options=None):
        with self._lock:
            return self._matches_locked(media_type, audio_format, subtitle_options, output_options)

    def activity(self):
        """Small session counters for the tray, independent of history retention."""
        with self._lock:
            return dict(active=sum(self._running.values()), queued=len(self._pending),
                        completed=self._outcomes["completed"], failed=self._outcomes["failed"])

    def list_batches(self) -> list[dict[str, object]]:
        """Newest-first summaries without task payloads."""
        with self._lock:
            return [self._summary(batch) for batch in reversed(self._batches.values())]

    def cleanup_inputs(self, platform: str, cleanup: Callable) -> None:
        """Keep queued/running inputs protected while an input store expires files."""
        with self._lock:
            active = {str(task["url"]) for batch in self._batches.values()
                      for task in batch["tasks"] if task["platform"] == platform
                      and (task["status"] not in self.TERMINAL_STATES or self._recoverable(task))}
            cleanup(active)

    def snapshot(self, batch_id: str) -> dict[str, object]:
        with self._lock:
            batch = self._require_batch(batch_id)
            return self._public_batch(batch)

    @staticmethod
    def _recoverable(task):
        return task["status"] == "paused" or (
            task["status"] == "failed" and (task.get("error") or {}).get("error_code") == "INTERRUPTED"
        )

    def cancel(self, batch_id: str, task_id: str):
        return self._stop(batch_id, task_id, pause=False)

    def pause(self, batch_id: str, task_id: str):
        return self._stop(batch_id, task_id, pause=True)

    def _stop(self, batch_id, task_id, *, pause):
        with self._lock:
            task = self._require_task(batch_id, task_id)
            status = task["status"]
            if status == "running_uninterruptible":
                raise ValueError("aria2c 极速任务不可取消或暂停，请等待下载完成")
            if status not in ("running", "queued") and (pause or not self._recoverable(task)):
                raise ValueError("当前任务无法暂停或取消")
            if task.get("cancel_requested") or task.get("pause_requested"):
                raise ValueError("正在停止任务")
            token = self._tokens.get(task_id)
            if token:
                token.cancel()
            if status == "running":
                task["pause_requested" if pause else "cancel_requested"] = True
            else:
                self._pending = [pair for pair in self._pending if pair[1] is not task]
                if not self._pending:
                    self._drained.notify_all()
                task.update(status="paused" if pause else "cancelled", error=None)
                self._release_execution_handles_locked(task_id)
            log_download_event(self._logger, ("pause_requested" if pause else "cancel_requested")
                               if status == "running" else task["status"], batch_id=batch_id,
                               task_id=task_id, platform=task["platform"], attempt_number=task["attempt_count"])
            self._persist_batch_locked(batch_id)
            self._prune_locked()
            return self._public_task(task)

    def suspend(self) -> None:
        """Freeze dispatch first. Persist user intent even if a worker is killed before it exits."""
        with self._lock, self._group_history():
            if self._stopping:
                return
            self._stopping = True
            self._pending.clear()
            self._drained.notify_all()
            for batch_id, batch in self._batches.items():
                changed = False
                for task in batch["tasks"]:
                    if task["status"] == "queued":
                        task["status"] = "paused"
                    elif task["status"] in self.ACTIVE_STATES and not task.get("cancel_requested"):
                        task["pause_requested"] = True
                    else:
                        continue
                    changed = True
                    if token := self._tokens.get(task["id"]):
                        token.cancel()
                        if task["status"] == "paused":
                            self._release_execution_handles_locked(task["id"])
                if changed:
                    self._persist_batch_locked(batch_id)

    def move(self, batch_id, task_id, target_id, after=False):
        """Move relative to a still-waiting task, including across batches."""
        with self._lock:
            task = self._require_task(batch_id, task_id)
            paused = self._recoverable(task)
            items = self._pending
            if paused:
                items = sorted(((b, t) for b, batch in self._batches.items() for t in batch["tasks"]
                                if self._recoverable(t)), key=lambda pair: pair[1]["queue_order"])
            ids = [entry["id"] for _, entry in items]
            if (task_id not in ids or target_id not in ids or task_id == target_id
                    or type(after) is not bool):
                raise ValueError("排队顺序已变化，请刷新后重试")
            slots = [entry["queue_order"] for _, entry in items]
            item = items.pop(ids.index(task_id))
            ids.remove(task_id)
            items.insert(ids.index(target_id) + int(after), item)
            changed = set()
            for (key, entry), order in zip(items, slots):
                if entry["queue_order"] != order:
                    entry["queue_order"] = order
                    changed.add(key)
            self._persist_batch_locked(*changed)
            return self._public_task(task)

    def resume(self, batch_id: str, task_id: str):
        return self._requeue(batch_id, task_id, resume=True)

    def retry(self, batch_id: str, task_id: str):
        return self._requeue(batch_id, task_id, resume=False)

    def _requeue(self, batch_id, task_id, *, resume):
        with self._lock:
            task = self._require_task(batch_id, task_id)
            if self._stopping:
                raise ValueError("下载服务正在退出")
            if resume:
                if not self._recoverable(task):
                    raise ValueError("当前任务状态不可恢复")
            elif task["status"] not in {"failed", "cancelled"}:
                raise ValueError("当前任务状态不可重试")
            elif task["status"] == "failed" and task.get("error") and not task["error"].get("retryable"):
                raise ValueError("该错误不支持重试")
            if not self._recoverable(task):
                task["queue_order"] = self._next_order()
            self._prepare_restored_task_locked(task)
            task.update(status="queued", error=None, result=None, progress=None,
                        cancel_requested=False, pause_requested=False)
            self._clear_progress_fields(task)
            log_download_event(self._logger, "resume" if resume else "retry", batch_id=batch_id,
                               task_id=task_id, platform=task["platform"], attempt_number=task["attempt_count"] + 1)
            self._persist_batch_locked(batch_id)
            self._submit_locked(batch_id, task)
            return self._public_task(task)

    def batch_action(self, action, targets):
        operation = {"cancel": self.cancel, "retry": self.retry, "redownload": self.redownload,
                     "pause": self.pause, "resume": self.resume}[action]
        errors = []
        with self._lock, self._group_history():
            if action == "resume":
                orders = {t["id"]: t["queue_order"] for b in self._batches.values() for t in b["tasks"]}
                targets = sorted(targets, key=lambda pair: orders.get(pair[1], 0))
            for batch_id, task_id in targets:
                try:
                    operation(batch_id, task_id)
                except (ValueError, KeyError) as error:
                    errors.append(dict(batch_id=batch_id, task_id=task_id, message=str(error).strip("'")))
        return errors

    def retry_failed(self, batch_id: str) -> dict[str, object]:
        with self._lock, self._group_history():
            batch = self._require_batch(batch_id)
            task_ids = [
                task["id"]
                for task in batch["tasks"]
                if task["status"] == "failed"
                and not self._recoverable(task)
                and isinstance(task.get("error"), dict)
                and task["error"].get("retryable")
            ]
            for task_id in task_ids:
                self.retry(batch_id, task_id)
            return self._public_batch(batch)

    def redownload(self, batch_id: str, task_id: str) -> dict[str, object]:
        with self._lock:
            batch = self._require_batch(batch_id)
            if self._stopping:
                raise ValueError("下载服务正在退出")
            source = self._require_task(batch_id, task_id)
            if source["status"] != "completed":
                raise ValueError("仅已完成任务可以重新下载")
            result = source.get("result")
            filepath = result.get("filepath") if isinstance(result, dict) else None
            if not isinstance(filepath, str) or not filepath:
                raise ValueError("已完成任务缺少输出文件信息")

            self._prepare_restored_task_locked(source)
            reservation_key = str(source.get("version_key") or filepath)
            base_filepath = str(source.get("base_filepath") or filepath)
            version = self._reserve_version_locked(
                reservation_key,
                start=2,
                base_filepath=base_filepath,
            )

            seed = TaskSeed(
                str(source["platform"]),
                str(source["url"]),
                source.get("title"),
                source.get("position"),
                source.get("carousel_index"),
                source.get("collection", ""),
                source.get("local_options"),
            )
            task = self._new_task(
                seed,
                len(batch["tasks"]) + 1,
                str(source["media_type"]),
                str(source["audio_format"]),
                str(source["speed_mode"]),
                download_dir=source.get("download_dir"),
                prepared_output_dir=source.get("_prepared_output_dir"),
                output_version=version,
                version_key=reservation_key,
                subtitle_options=source.get("subtitle_options"),
                output_options=source.get("output_options"),
            )
            batch["tasks"].append(task)
            log_download_event(
                self._logger,
                "redownload",
                batch_id=batch_id,
                task_id=task["id"],
                source_task_id=task_id,
                platform=task["platform"],
                output_version=version,
            )
            self._persist_batch_locked(batch_id)
            self._submit_locked(batch_id, task)
            return self._public_task(task)

    def wait_for_idle(self, timeout: float = 5) -> bool:
        with self._drained:
            return self._drained.wait_for(lambda: not self._pending and not any(self._running.values()), timeout)

    def shutdown(self, wait: bool = True) -> None:
        if wait:
            with self._drained:
                self._drained.wait_for(lambda: not self._pending)
        else:
            self.suspend()
        self._executor.shutdown(wait=wait)

    def _next_order(self):
        self._order += 1
        return self._order

    def _new_task(
        self,
        seed: TaskSeed,
        index: int,
        media_type: str,
        audio_format: str,
        speed_mode: str,
        download_dir: str | None = None,
        prepared_output_dir: _PreparedOutputDir | None = None,
        output_version: int = 1,
        version_key: str | None = None,
        subtitle_options: dict | None = None,
        output_options: dict | None = None,
    ) -> TaskState:
        return {
            "id": uuid.uuid4().hex,
            "index": index,
            "queue_order": self._next_order(),
            "platform": seed.platform,
            "url": seed.url,
            "title": seed.title,
            **({"local_options": dict(seed.local_options)} if seed.platform == "local" and seed.local_options else {}),
            **({"collection": seed.collection} if seed.collection else {}),
            "position": seed.position or (index if (output_options or {}).get("template") else None),
            "carousel_index": seed.carousel_index,
            "media_type": media_type,
            "audio_format": audio_format,
            "speed_mode": speed_mode,
            "download_dir": download_dir,
            "_prepared_output_dir": prepared_output_dir,
            "subtitle_options": deepcopy(subtitle_options or {}),
            "output_options": deepcopy(output_options or {}),
            "speed_mode_used": None,
            "turbo_fallback": False,
            "output_version": output_version,
            "version_key": version_key,
            "base_filepath": None,
            "status": "queued",
            "attempt_count": 0,
            "attempts": [],
            "error": None,
            "result": None,
            "progress": None,
            "cancel_requested": False,
        }

    def _submit_locked(self, batch_id: str, task: TaskState):
        self._pending.append((batch_id, task))
        if len(self._pending) > 1 and task["queue_order"] < self._pending[-2][1]["queue_order"]:
            self._pending.sort(key=lambda pair: pair[1]["queue_order"])
        self._dispatch_locked()

    def _dispatch_locked(self):
        while self._pending and not self._stopping and sum(self._running.values()) < self._max_workers:
            for index, (batch_id, task) in enumerate(self._pending):
                platform = task["platform"]
                if self._running[platform] < self._limits.get(platform, self._max_workers):
                    break
            else:
                return
            self._pending.pop(index)
            self._running[platform] += 1
            task_id = task["id"]
            generation = self._generations.get(task_id, 0) + 1
            self._generations[task_id] = generation
            token = self._tokens[task_id] = CancellationToken()
            self._futures[task_id] = self._executor.submit(
                self._execute, platform, batch_id, task_id, generation, token,
            )
        if not self._pending:
            self._drained.notify_all()

    def _execute(self, platform, batch_id, task_id, generation, token):
        try:
            self._run_attempt(batch_id, task_id, generation, token)
        finally:
            with self._lock:
                self._running[platform] -= 1
                self._dispatch_locked()

    def _run_attempt(
        self,
        batch_id: str,
        task_id: str,
        generation: int,
        token: CancellationToken,
    ) -> None:
        with self._lock:
            if self._generations.get(task_id) != generation:
                return
            task = self._require_task(batch_id, task_id)
            if task["status"] != "queued" or token.cancelled:
                return
            task["status"] = "running"
            task["attempt_count"] += 1
            attempt_number = task["attempt_count"]
            attempt: AttemptState = {
                "number": attempt_number,
                "status": "running",
                "started_at": time.time(),
                "finished_at": None,
                "output_version": task["output_version"],
                "error": None,
            }
            task["attempts"].append(attempt)
            self._persist_batch_locked(batch_id)
            started_at = time.monotonic()
            runner_fields = {
                "platform": task["platform"],
                "media_type": task["media_type"],
                "audio_format": task["audio_format"],
                "speed_mode": task["speed_mode"],
                "output_version": task["output_version"],
            }
            url = str(task["url"])
            output_args = {}
            if task["platform"] == "local":
                output_args["local_options"] = dict(task.get("local_options", {}))
            elif task.get("output_options"):
                index = task.get("position") or task["index"]
                output_args = dict(output_options=deepcopy(task["output_options"]), index=index,
                                   total=max(index, len(self._require_batch(batch_id)["tasks"])))
                if task["output_options"].get("organize") == "collection" and task.get("collection"):
                    output_args["collection_title"] = task["collection"]
            log_download_event(
                self._logger,
                "attempt_started",
                batch_id=batch_id,
                task_id=task_id,
                attempt_number=attempt_number,
                **runner_fields,
            )

        def relay(event: str, data: dict[str, object]) -> None:
            with self._lock:
                if self._generations.get(task_id) != generation:
                    return
                current = self._require_task(batch_id, task_id)
                if current["status"] not in self.ACTIVE_STATES:
                    return
                if event == "mode":
                    self._apply_mode_event(current, data, token)
                    log_download_event(
                        self._logger,
                        "mode",
                        batch_id=batch_id,
                        task_id=task_id,
                        attempt_number=attempt_number,
                        speed_mode=data.get("speed_mode"),
                        turbo_fallback=bool(data.get("turbo_fallback")),
                    )
                    self._persist_batch_locked(batch_id)
                elif event in {"progress", "postprocessing"}:
                    self._apply_progress_event(current, event, data)

        try:
            result = self._runner(
                url,
                platform=runner_fields["platform"],
                progress_callback=relay,
                media_type=runner_fields["media_type"],
                audio_format=runner_fields["audio_format"],
                speed_mode=runner_fields["speed_mode"],
                cancel_token=token,
                output_version=runner_fields["output_version"],
                output_dir=(
                    task["_prepared_output_dir"]
                    if self._capability_aware_runner
                    else task["download_dir"]
                ),
                raise_errors=True,
                **({"subtitle_options": deepcopy(task["subtitle_options"])} if task.get("subtitle_options") else {}),
                **output_args,
            )
            if result is None:
                raise DownloadFailure(
                    classify_download_error(
                        RuntimeError("download returned no result"),
                        str(runner_fields["platform"]),
                    )
                )
            self._finish_attempt(
                batch_id,
                task_id,
                generation,
                "completed",
                started_at,
                result=result,
            )
        except DownloadCancelled as error:
            self._finish_attempt(
                batch_id,
                task_id,
                generation,
                "cancelled",
                started_at,
                error=error,
            )
        except DownloadFailure as error:
            self._finish_attempt(
                batch_id,
                task_id,
                generation,
                "failed",
                started_at,
                error=error,
            )
        except Exception as error:
            self._finish_attempt(
                batch_id,
                task_id,
                generation,
                "failed",
                started_at,
                error=DownloadFailure(
                    classify_download_error(
                        error,
                        str(runner_fields["platform"]),
                    )
                ),
            )

    def _finish_attempt(
        self,
        batch_id: str,
        task_id: str,
        generation: int,
        status: TerminalStatus,
        started_at: float,
        result: dict[str, object] | None = None,
        error: DownloadFailure | None = None,
    ) -> None:
        with self._lock:
            if self._generations.get(task_id) != generation:
                return
            task = self._require_task(batch_id, task_id)
            if task["status"] in self.TERMINAL_STATES:
                return
            if status != "completed" and task.pop("pause_requested", False):
                status = "paused"
            attempt = task["attempts"][-1]
            self._outcomes[status] += 1
            attempt["status"] = status
            attempt["finished_at"] = time.time()
            elapsed = round(time.monotonic() - started_at, 3)
            event_fields: dict[str, object] = {
                "batch_id": batch_id,
                "task_id": task_id,
                "platform": task["platform"],
                "media_type": task["media_type"],
                "audio_format": task["audio_format"],
                "speed_mode": task["speed_mode"],
                "attempt_number": task["attempt_count"],
                "elapsed_seconds": elapsed,
            }
            if status == "completed":
                task["result"] = deepcopy(result)
                task["error"] = None
                if isinstance(result, dict):
                    filepath = result.get("filepath")
                    if isinstance(filepath, str) and filepath:
                        output_version = int(task["output_version"])
                        actual_version = result.get("output_version_actual")
                        if (
                            isinstance(actual_version, int)
                            and not isinstance(actual_version, bool)
                            and actual_version >= output_version
                        ):
                            output_version = actual_version
                        elif task["media_type"] == "audio":
                            match = re.search(
                                r"\[[^\]]+\] \((\d+)\)$",
                                Path(filepath).stem,
                            )
                            if match:
                                output_version = max(
                                    output_version,
                                    int(match.group(1)),
                                )
                        task["output_version"] = output_version
                        attempt["output_version"] = output_version
                        key = task.get("version_key")
                        if isinstance(key, str):
                            self._version_reservations.setdefault(
                                key,
                                set(),
                            ).add(output_version)
                        task["base_filepath"] = self._base_version_path(
                            filepath,
                            output_version,
                        )
            elif status == "paused":
                task["error"] = None
            else:
                if error is None:
                    raise ValueError("终止失败任务时必须提供错误")
                safe_error = public_error(error)
                task["error"] = safe_error
                attempt["error"] = deepcopy(safe_error)
                event_fields.update(safe_error)
                event_fields["technical_detail"] = redact_value(
                    error.info.technical_detail
                )
            task["status"] = status
            task["cancel_requested"] = False
            task.pop("pause_requested", None)
            self._clear_progress_fields(task)
            log_download_event(self._logger, status, **event_fields)
            self._release_execution_handles_locked(task_id)
            self._persist_batch_locked(batch_id)
            self._prune_locked()

    def _summary(self, batch: BatchState) -> dict[str, object]:
        tasks = batch["tasks"]
        counts = Counter(task["status"] for task in tasks)
        return {
            "id": batch["id"],
            "created_at": batch["created_at"],
            "media_type": batch["media_type"],
            "audio_format": batch["audio_format"],
            "speed_mode": batch["speed_mode"],
            "download_dir": batch.get("download_dir"),
            "subtitle_options": deepcopy(batch.get("subtitle_options", {})),
            "total": len(tasks),
            "active": sum(counts[s] for s in self.ACTIVE_STATES),
            "recoverable": sum(self._recoverable(t) for t in tasks),
            **{key: counts[key] for key in ("queued", "paused", "completed", "failed", "cancelled")},
            "all_done": bool(tasks) and counts.keys() <= self.TERMINAL_STATES,
        }

    def _public_batch(self, batch: BatchState) -> dict[str, object]:
        return {**self._summary(batch), "tasks": [self._public_task(task) for task in batch["tasks"]]}

    def _public_task(self, task: TaskState) -> dict[str, object]:
        status = task["status"]
        public = {
            key: deepcopy(value)
            for key, value in task.items()
            if key not in {
                "attempts",
                "cancel_requested",
                "version_key",
                "base_filepath",
                "_prepared_output_dir",
            }
        }
        public["attempts"] = deepcopy(task["attempts"][-MAX_PUBLIC_ATTEMPTS:])
        public["can_resume"] = self._recoverable(task)
        public["can_pause"] = status in ("queued", "running") and not (
            task.get("cancel_requested") or task.get("pause_requested")
        )
        public["can_cancel"] = public["can_pause"] or public["can_resume"]
        public["can_move"] = public["can_resume"] or (status == "queued" and task["id"] not in self._tokens)
        error = task.get("error")
        public["can_retry"] = status == "cancelled" or (
            status == "failed"
            and isinstance(error, dict)
            and bool(error.get("retryable"))
        )
        public["can_redownload"] = status == "completed"
        return public

    def _require_batch(self, batch_id: str) -> BatchState:
        batch = self._batches.get(batch_id)
        if batch is None:
            raise KeyError("下载批次不存在")
        return batch

    def _require_task(
        self,
        batch_id: str,
        task_id: str,
    ) -> TaskState:
        batch = self._require_batch(batch_id)
        for task in batch["tasks"]:
            if task["id"] == task_id:
                return task
        raise KeyError("下载任务不存在")

    def _prune_locked(self) -> None:
        while len(self._batches) > self._max_batches:
            removable = next(
                (
                    batch_id
                    for batch_id, batch in self._batches.items()
                    if all(
                        task["status"] in self.TERMINAL_STATES and not self._recoverable(task)
                        for task in batch["tasks"]
                    )
                ),
                None,
            )
            if removable is None:
                return
            if self._history_store is not None:
                try:
                    self._history_store.delete_batch(removable)
                except (sqlite3.Error, OSError):
                    self._logger.warning("Could not prune local task history")
            batch = self._batches.pop(removable)
            for task in batch["tasks"]:
                task_id = str(task["id"])
                self._tokens.pop(task_id, None)
                self._futures.pop(task_id, None)
                self._generations.pop(task_id, None)
            self._rebuild_version_reservations_locked()

    @contextmanager
    def _group_history(self):
        """The manager lock keeps workers out until the bulk edit is committed."""
        self._deferred_saves = set()
        try:
            yield
        finally:
            changed, self._deferred_saves = self._deferred_saves, None
            self._persist_batch_locked(*changed)

    def _persist_batch_locked(self, *ids: str) -> None:
        if not self._history_store or not ids:
            return
        if self._deferred_saves is not None:
            self._deferred_saves.update(ids)
            return
        batches = [self._batches[key] for key in ids if key in self._batches]
        try:
            if len(batches) == 1:
                self._history_store.save_batch(batches[0])
            elif batches:
                self._history_store.save_batches(batches)
        except (sqlite3.Error, OSError):
            # A full or temporarily locked disk must not strand live tasks.
            self._logger.warning("Could not save local task history")

    def _prepare_restored_task_locked(self, task: TaskState) -> None:
        if task.get("_prepared_output_dir") is None:
            prepared = self._directory_preparer(task.get("download_dir"))
            prepared_output_dir(prepared)
            task["_prepared_output_dir"] = prepared
            task["download_dir"] = str(prepared)

    def _restore_history_locked(self) -> None:
        changes = []
        for batch in self._history_store.load_batches():
            changed = False
            for task in batch["tasks"]:
                task["_prepared_output_dir"] = None
                task["progress"] = None
                if "queue_order" not in task:
                    task["queue_order"] = self._next_order()
                    changed = True
                self._order = max(self._order, task["queue_order"])
                cancelled = task.pop("cancel_requested", False)
                paused = task.pop("pause_requested", False)
                if task["status"] in self.ACTIVE_STATES and (cancelled or paused):
                    changed = True
                    task["status"] = "cancelled" if cancelled else "paused"
                    for attempt in task["attempts"]:
                        if attempt["status"] in self.ACTIVE_STATES:
                            attempt.update(status=task["status"], finished_at=time.time())
                elif task["status"] in (*self.ACTIVE_STATES, "queued"):
                    changed = True
                    error = {
                        "error_code": "INTERRUPTED",
                        "message": "服务停止，任务已中断",
                        "suggestion": "可以点击重试重新加入队列",
                        "retryable": True,
                    }
                    task["status"] = "failed"
                    task["error"] = error
                    for attempt in task["attempts"]:
                        if attempt["status"] in self.ACTIVE_STATES:
                            attempt.update(status="failed", finished_at=time.time(), error=deepcopy(error))
            self._batches[batch["id"]] = batch
            if changed:
                changes.append(batch["id"])
        self._persist_batch_locked(*changes)
        self._rebuild_version_reservations_locked()
        self._prune_locked()

    def _release_execution_handles_locked(self, task_id: str) -> None:
        self._tokens.pop(task_id, None)
        self._futures.pop(task_id, None)

    @staticmethod
    def _apply_mode_event(task: TaskState, data: dict, token: CancellationToken) -> None:
        """Apply transfer capability changes inside the guarded event relay."""
        if data.get("speed_mode") == "turbo" and token.cancelled:
            raise DownloadCancelled()
        task["speed_mode_used"] = data.get("speed_mode")
        task["turbo_fallback"] = bool(data.get("turbo_fallback"))
        if data.get("speed_mode") == "turbo":
            task["status"] = "running_uninterruptible"

    @classmethod
    def _apply_progress_event(cls, task: TaskState, event: str, data: ProgressSnapshot) -> None:
        """Called only after the relay's lock, generation and terminal guards."""
        if event == "progress":
            task.pop("postprocessing", None)
            task["progress"] = deepcopy(data)
            for key in (
                "percent_text", "speed_mbps", "speed_text", "eta_text",
                "total_size_bytes", "total_size_text", "total_size_is_estimate",
            ):
                if key in data:
                    task[key] = data[key]
        else:
            task["progress"] = None
            cls._clear_progress_fields(task)
            task["postprocessing"] = deepcopy(data)

    @staticmethod
    def _clear_progress_fields(task: TaskState) -> None:
        for key in (
            "percent_text",
            "speed_mbps",
            "speed_text",
            "eta_text",
            "total_size_bytes",
            "total_size_text",
            "total_size_is_estimate",
            "postprocessing",
        ):
            task.pop(key, None)

    @staticmethod
    def _version_path_exists(filepath: str, version: int) -> bool:
        path = Path(filepath)
        candidate = path.with_name(f"{path.stem} ({version}){path.suffix}")
        return candidate.exists()

    @staticmethod
    def _seed_version_key(
        seed: TaskSeed,
        media_type: str,
        audio_format: str,
        download_dir: str | None = None,
    ) -> str:
        identity = (seed.title or seed.url).strip().casefold()
        location = str(download_dir or "").strip().casefold()
        return "\x1f".join(
            (seed.platform, media_type, audio_format, location, identity)
        )

    def _reserve_version_locked(
        self,
        reservation_key: str,
        start: int = 1,
        base_filepath: str | None = None,
    ) -> int:
        reserved = self._version_reservations.setdefault(reservation_key, set())
        version = start
        while version in reserved or (
            base_filepath is not None
            and self._version_path_exists(base_filepath, version)
        ):
            version += 1
        reserved.add(version)
        return version

    @staticmethod
    def _base_version_path(filepath: str, output_version: int) -> str:
        path = Path(filepath)
        suffix = "" if output_version == 1 else f" ({output_version})"
        stem = path.stem
        if suffix and stem.endswith(suffix):
            stem = stem[: -len(suffix)]
        return str(path.with_name(f"{stem}{path.suffix}"))

    def _rebuild_version_reservations_locked(self) -> None:
        reservations: dict[str, set[int]] = {}
        for batch in self._batches.values():
            for task in batch["tasks"]:
                key = task.get("version_key")
                version = task.get("output_version")
                if isinstance(key, str) and isinstance(version, int):
                    reservations.setdefault(key, set()).add(version)
        self._version_reservations = reservations
