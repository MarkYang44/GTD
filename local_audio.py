"""Local files, bounded Web uploads and cancellable FFmpeg exports."""
from __future__ import annotations

from base64 import b64encode
from functools import lru_cache
import json
import sys
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import uuid

from audio_output import MP3, SOURCE
from download_errors import DownloadFailure
from download_progress import format_eta
from file_naming import safe_component
from local_media import bitrate_limits, describe, failure, plan, video_target
from media_sections import seconds, section_stem
from output_files import format_filesize, prepared_output_dir, claim_final_output_with_version

MAX_FILE_BYTES = 2 * 1024**3
INPUT_TTL = 24 * 3600
# Exclude playlists, concat and image-sequence demuxers that can reference other inputs.
INPUT_FORMATS = 'mov,matroska,webm,avi,mpegts,mpeg,flv,asf,ogg'


INPUT_OPTIONS = ["-protocol_whitelist", "file,pipe", "-format_whitelist", INPUT_FORMATS]


def fingerprint(path):
    info = path.stat()
    return f"{info.st_dev}.{info.st_ino}.{info.st_size}.{info.st_mtime_ns}"


class UploadStore:
    def __init__(self, root, max_file_bytes=MAX_FILE_BYTES, max_total_bytes=8 * 1024**3, *, allow_references=False):
        self.root = Path(root)
        self.allow_references = allow_references
        self.max_file_bytes = max_file_bytes
        self.max_total_bytes = max_total_bytes
        self.lock = threading.RLock()

    def reference(self, path, stamp=None):
        """Native files stay in place. Only the private reference expires, never the original."""
        if not self.allow_references or not path.is_absolute() or not path.is_file():
            raise failure("INVALID_UPLOAD", "找不到本地文件")
        current = fingerprint(path)
        if stamp is not None and stamp != current:
            raise failure("INPUT_CHANGED", "源文件已更改", "请重新选择文件")
        key = uuid.uuid4().hex
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (self.root / (key + ".json")).open("x", encoding="utf-8") as handle:
            json.dump(dict(path=str(path), stamp=current, name=path.name), handle)
        return key

    def resolve(self, key):
        if not isinstance(key, str) or not re.fullmatch(r'[a-f0-9]{32}', key):
            raise failure('INPUT_EXPIRED', '源视频不存在或已过期')
        path = self.root / (key + '.bin')
        meta = self.root / (key + '.json')
        try:
            if path.is_symlink() or meta.is_symlink():
                raise OSError('Missing input')
            try:
                metadata = meta.read_text(encoding='utf-8')
            except UnicodeDecodeError:
                metadata = meta.read_text()  # Older Windows Web uploads used the system encoding.
            data = json.loads(metadata)
            if self.allow_references and "path" in data:
                path = Path(data["path"])
                if not path.is_absolute() or fingerprint(path) != data["stamp"]:
                    raise failure("INPUT_CHANGED", "源文件已更改", "请重新选择文件")
            if not path.is_file() or path.is_symlink():
                raise OSError("Missing input")
            name = data['name']
            if not isinstance(name, str):
                raise ValueError('Invalid name')
            return path, name
        except (OSError, ValueError, KeyError, TypeError):
            raise failure('INPUT_EXPIRED', '源视频不存在或已过期') from None

    def remove(self, key):
        if re.fullmatch(r'[a-f0-9]{32}', key):
            for suffix in ('.bin', '.json', '.part'):
                (self.root / (key + suffix)).unlink(missing_ok=True)

    def cleanup(self, active=(), now=None):
        with self.lock:
            now = time.time() if now is None else now
            for path in self.root.glob('*'):
                if (re.fullmatch(r'[a-f0-9]{32}\.(bin|json|part)', path.name)
                        and path.stem not in active and not path.is_symlink() and path.exists()
                        and now - path.stat().st_mtime > INPUT_TTL):
                    self.remove(path.stem)

    def save(self, upload):
        with self.lock:
            self.root.mkdir(parents=True, exist_ok=True)
            if not upload or not upload.filename:
                raise failure('INVALID_UPLOAD', '请选择一个视频文件')
            name = upload.filename.replace('\\', '/').split('/')[-1]
            name = ''.join(c for c in name if ord(c) >= 32)[:200] or 'video'
            key = uuid.uuid4().hex
            retained = [p for p in self.root.glob('*') if p.suffix in {'.bin', '.part'} and not p.is_symlink()]
            used = sum(p.stat().st_size for p in retained)
            if len(retained) >= 256:
                raise failure('UPLOAD_STORAGE_FULL', '临时视频数量已达上限', '请等待过期视频自动清理后再试')
            size = 0
            try:
                with (self.root / (key + '.part')).open('xb') as target:
                    while chunk := upload.stream.read(1024 * 1024):
                        size += len(chunk)
                        if size > self.max_file_bytes:
                            raise failure('UPLOAD_TOO_LARGE', '视频文件不能超过 2 GiB')
                        if used + size > self.max_total_bytes:
                            raise failure('UPLOAD_STORAGE_FULL', '临时视频存储空间已满', '请等待过期视频自动清理后再试')
                        target.write(chunk)
                if size == 0:
                    raise failure('INVALID_UPLOAD', '视频文件为空')
                (self.root / (key + '.json')).write_text(json.dumps({'name': name}, ensure_ascii=False), encoding='utf-8')
                (self.root / (key + '.part')).rename(self.root / (key + '.bin'))
                return key
            except BaseException:
                self.remove(key)
                raise


def run_process(command, token, progress=None, timeout=21600):
    """Drain both pipes with bounded buffers; terminate promptly on cancellation."""
    token.raise_if_cancelled()
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    buffers = [bytearray(), bytearray()]
    def drain(pipe, index):
        pending = b''
        while chunk := pipe.read1(4096):
            buffers[index].extend(chunk)
            del buffers[index][:-1024 * 1024]
            if index == 0 and progress:
                pending += chunk
                lines = pending.split(b'\n')
                pending = lines.pop()[-4096:]
                for line in lines:
                    if line.startswith(b'out_time_us='):
                        try:
                            progress(int(line.split(b'=', 1)[1]) / 1_000_000)
                        except (ValueError, TypeError):
                            pass
    threads = [threading.Thread(target=drain, args=(pipe, i), daemon=True)
               for i, pipe in enumerate((process.stdout, process.stderr))]
    for thread in threads:
        thread.start()
    started = time.monotonic()
    try:
        while process.poll() is None:
            token.raise_if_cancelled()
            if time.monotonic() - started > timeout:
                raise failure('EXTRACTION_FAILED', '媒体处理超时', retryable=True)
            time.sleep(.05)
        token.raise_if_cancelled()
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait()
        for thread in threads:
            thread.join()
        process.stdout.close(); process.stderr.close()
    if process.returncode:
        raise failure('EXTRACTION_FAILED', '无法处理该视频或音轨', '请确认视频完整且格式受支持')
    return bytes(buffers[0])


def probe(path, token):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise failure("FFMPEG_MISSING", "未找到 FFmpeg 或 ffprobe", "请安装 FFmpeg 后重试", True)
    fields = ("stream=index,codec_name,codec_type,width,height,channels,avg_frame_rate,bit_rate,duration:"
              "stream_tags=language,title:stream_disposition=default,attached_pic:stream_side_data=rotation:format=duration")
    try:
        raw = run_process(["ffprobe", "-v", "error", *INPUT_OPTIONS, "-show_entries", fields,
                           "-of", "json", str(path)], token, timeout=30)
        return describe(json.loads(raw), path.stat().st_size)
    except (ValueError, KeyError, TypeError):
        raise failure("INVALID_MEDIA", "无法识别视频文件") from None


def inspect_media(path, at=0, expected=None):
    """Send one bounded preview frame. Failed thumbnails do not block an otherwise valid file."""
    from task_control import CancellationToken
    token = CancellationToken()
    position = seconds(at)
    stamp = fingerprint(path)
    if expected is not None and stamp != expected:
        raise failure("INPUT_CHANGED", "源文件已更改", "请重新选择文件")
    info = probe(path, token)
    if info["duration"] and float(position) >= info["duration"]:
        raise ValueError("预览位置超出时长 / Preview time is out of range.")
    try:
        data = run_process(["ffmpeg", "-nostdin", "-v", "error", *INPUT_OPTIONS, "-ss", position,
                            "-i", str(path), "-map", f'0:{info["index"]}', "-frames:v", "1",
                            "-vf", "scale=640:400:force_original_aspect_ratio=decrease",
                            "-c:v", "mjpeg", "-q:v", "5", "-f", "image2pipe", "pipe:1"], token, timeout=15)
    except DownloadFailure:
        data = b""
    preview = "data:image/jpeg;base64," + b64encode(data).decode("ascii") if data.startswith(b"\xff\xd8") else ""
    if stamp != fingerprint(path):
        raise failure("INPUT_CHANGED", "源文件已更改", "请重新选择文件")
    return dict(info, frame=preview, stamp=stamp, rates=bitrate_limits(info))


def queue_media(manager, store, key, directory, kind="audio", audio="source", options=None):
    from task_control import CancellationToken, TaskSeed
    if kind not in ("video", "audio") or audio not in (SOURCE, MP3):
        raise ValueError("导出选项无效 / Invalid output options.")
    path, name = store.resolve(key)
    if options is None and kind == "audio":
        # Preserve the original one-click API, including asynchronous validation.
        entries = [TaskSeed("local", key, name)]
    else:
        info = probe(path, CancellationToken())
        jobs = plan(info, kind, options)
        entries = [TaskSeed("local", key, name + _suffix(info, kind, job), local_options=job) for job in jobs]
    return manager.create_batch(entries, kind, audio, "standard", directory)


def _suffix(info, kind, job):
    if kind == "video":
        w, h, _ = video_target(info, job)
        return f" [{w}×{h}]"
    track = job["track"]
    language = info["tracks"][track - 1]["language"]
    return f" [{track:02d} {language}]" if language and language != "und" else f" [{track:02d}]"


@lru_cache(maxsize=1)
def video_encoders():
    """Prefer native codecs in releases. Fall back if the system cannot open an encoder."""
    available = subprocess.check_output(["ffmpeg", "-hide_banner", "-encoders"], timeout=10,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    native = "h264_videotoolbox" if sys.platform == "darwin" else "h264_mf"
    return [name for name in (native, "libx264") if name.encode() in available.split()] + ["mpeg4"]


def _audio_map(track, output_index=0):
    args = ["-map", f"0:{track['index']}"]
    # Keep track languages but never copy private file-level metadata.
    if re.fullmatch(r"[A-Za-z]{3}", track["language"]):
        args += [f"-metadata:s:a:{output_index}", f"language={track['language'].lower()}"]
    return args


def _video_args(info, job, encoder):
    w, h, kbps = video_target(info, job)
    filters = [f"crop={job['crop']}"] if job.get("crop") else []
    filters.append(f"scale={w}:{h}")
    pix = "nv12" if encoder == "h264_mf" else "yuv420p"
    args = ["-map", f"0:{info['index']}", "-vf", ",".join(filters), "-pix_fmt", pix, "-c:v", encoder,
            "-b:v", f"{kbps}k", "-movflags", "+faststart"]
    if encoder == "h264_videotoolbox":
        args += ["-allow_sw", "1"]
    if encoder == "mpeg4":
        args += ["-threads:v", "3"]
    selected = job["track"]
    for n, track in enumerate(info["tracks"], 1):
        if selected == "all" or n == selected:
            args += _audio_map(track, n - 1 if selected == "all" else 0)
    if selected != "mute":
        args += ["-c:a", "aac", "-b:a", "128k", "-ac", "2"]
    return args


def extract_audio(key, *, store, audio_format, output_dir, cancel_token, media_type="audio",
                  local_options=None, progress_callback=None, output_version=1, **_kwargs):
    """Run one audio or video export. Only publish the fully written file."""
    if audio_format not in (SOURCE, MP3):
        raise failure("INVALID_UPLOAD", "不支持的音频格式")
    path, name = store.resolve(key)
    info = probe(path, cancel_token)
    options = dict(local_options or {})
    selection = options.pop("track", "default")
    options["tracks"] = [selection] if type(selection) is int else selection
    job, = plan(info, media_type, options)
    video = media_type == "video"
    if video:
        ext = "mp4"
        encoders = video_encoders()
    else:
        track = info["tracks"][job["track"] - 1]
        codec = track["codec"]
        ext = "mp3" if audio_format == MP3 else {
            "aac": "m4a", "alac": "m4a", "mp3": "mp3", "opus": "opus",
            "vorbis": "ogg", "flac": "flac", "ac3": "ac3", "eac3": "eac3",
        }.get(codec, "mka")
        encoders = ["libmp3lame" if audio_format == MP3 else "copy"]
    private = prepared_output_dir(output_dir) / (".extract-" + uuid.uuid4().hex + "." + ext)
    suffix = _suffix(info, media_type, job) if video or local_options else f" [local-{key[:12]}]"
    stem = section_stem(safe_component(Path(name).stem, 155), job, suffix=" " + safe_component(suffix, 65))
    duration = info["duration"]
    command = ["ffmpeg", "-hide_banner", "-v", "error", "-nostdin", "-abort_on", "empty_output+empty_output_stream", *INPUT_OPTIONS]
    if job.get("end"):
        command += ["-ss", job["start"]]
        duration = float(job["end"]) - float(job["start"])
    command += ["-i", str(path)]
    if job.get("end"):
        # Fast input seeking may land on the previous video keyframe. Drop
        # preroll packets rather than hiding them inside an M4A edit list.
        if not video and audio_format == SOURCE and float(job["start"]) > 0:
            command += ["-ss", "0"]
        command += ["-t", f"{duration:.3f}"]
    command += ["-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1"]
    stage = "正在导出视频" if video else "正在提取音频"

    def progress(elapsed):
        if progress_callback:
            percent = f"{min(99, max(0, elapsed / duration * 100)):.1f}%" if duration else ""
            snapshot = {"percent_text": percent, "stage_text": stage}
            wall = time.monotonic() - started
            if elapsed > 0 and wall >= .25:
                rate = elapsed / wall
                snapshot["speed_text"] = f"{rate:.1f}×"
                if duration:
                    snapshot["eta_text"] = format_eta(max(0, duration - elapsed) / rate)
            progress_callback("progress", snapshot)

    try:
        if progress_callback:
            progress_callback("postprocessing", {"stage_text": stage})
        for encoder in encoders:
            started = time.monotonic()
            if video:
                args = _video_args(info, job, encoder)
            else:
                args = [*_audio_map(track), "-vn", "-c:a", encoder]
                if audio_format == MP3:
                    args += ["-q:a", "0"]
                    if track["channels"] > 2:
                        args += ["-ac", "2"]
            try:
                run_process([*command, *args, "-progress", "pipe:1", "-nostats", "-n", str(private)],
                            cancel_token, progress)
                break
            except DownloadFailure as exc:
                if exc.info.error_code != "EXTRACTION_FAILED" or encoder == encoders[-1]:
                    raise
                private.unlink(missing_ok=True)
        cancel_token.raise_if_cancelled()
        store.resolve(key)  # The desktop source might have changed during a long export.
        final, version = claim_final_output_with_version(private, stem, output_version)
    finally:
        private.unlink(missing_ok=True)
    result = dict(title=name + suffix if local_options else name, filepath=str(final), format=ext.upper(),
                  filesize=format_filesize(final, {}), output_version_actual=version, local_extraction=True)
    if video:
        w, h, _ = video_target(info, job)
        return dict(result, resolution=f"{w}×{h}", vcodec="mpeg4" if encoder == "mpeg4" else "h264",
                    acodec=None if job["track"] == "mute" else "aac")
    return dict(result, acodec="mp3" if audio_format == MP3 else codec, source_acodec=codec,
                audio_format_used=audio_format, audio_stream_index=track["index"])
