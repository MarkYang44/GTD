"""HTTP adapter for local extraction; task lifecycle stays in TaskManager."""
from pathlib import Path

from flask import Blueprint, jsonify, render_template, request, send_file
from werkzeug.exceptions import RequestEntityTooLarge

from download_errors import DownloadFailure, public_error
from local_audio import MAX_FILE_BYTES, inspect_media, queue_media


def with_download_links(batch):
    for task in batch.get('tasks', []):
        if task.get('platform') == 'local' and task.get('status') == 'completed' and (task.get('result') or {}).get('local_extraction'):
            task['result']['download_url'] = f'/api/extract-audio/{batch["id"]}/{task["id"]}/file'
    return batch


def extraction_blueprint(manager, store, output_dir=None):
    bp = Blueprint('audio_extract', __name__)

    def cleanup():
        manager.cleanup_inputs('local', store.cleanup)

    @bp.get('/extract-audio')
    def page():
        return render_template('extract_audio.html')

    @bp.get('/shared/media-tools.js')
    @bp.get('/shared/media-tools.css')
    def editor():
        return send_file(Path(__file__).parent / 'desktop' / 'ui' / Path(request.path).name)

    @bp.post('/api/extract-audio/inspect', defaults={'inspect': True})
    @bp.post('/api/extract-audio', defaults={'inspect': False})
    def upload(inspect):
        request.max_content_length = 64 * 1024 if request.is_json else MAX_FILE_BYTES + 1024**2
        request.max_form_memory_size = 1024 * 1024
        request.max_form_parts = 8
        pending = None
        try:
            cleanup()
            if request.is_json:
                body = request.get_json(silent=True)
                fields = {'key', 'at'} if inspect else {'key', 'media_type', 'audio_format', 'options'}
                if not isinstance(body, dict) or body.keys() - fields:
                    return jsonify(error_code='INVALID_REQUEST', message='请求参数无效'), 400
                key = body.get('key')
            else:
                body = {'audio_format': request.form.get('audio_format', 'source')}
                files = request.files.getlist('video')
                if body['audio_format'] not in {'source', 'mp3'} or len(files) != 1 or len(request.files) != 1:
                    return jsonify(error_code='INVALID_UPLOAD', message='请选择一个视频和有效音频格式'), 400
                key = pending = store.save(files[0])
            if inspect:
                path, _ = store.resolve(key)
                info = inspect_media(path, body.get('at', 0))
                info.pop('stamp')
                pending = None
                return jsonify(key=key, **info)
            batch = queue_media(manager, store, key, output_dir, body.get('media_type', 'audio'),
                                body.get('audio_format', 'source'), body.get('options'))
            pending = None
            return jsonify(batch_id=batch['id'], task_count=batch['total']), 202
        except RequestEntityTooLarge:
            return jsonify(error_code='UPLOAD_TOO_LARGE', message='上传内容超过大小限制'), 413
        except DownloadFailure as error:
            status = {'UPLOAD_TOO_LARGE': 413, 'UPLOAD_STORAGE_FULL': 507}.get(error.info.error_code, 400)
            return jsonify(public_error(error)), status
        except ValueError as error:
            return jsonify(error_code='INVALID_MEDIA_OPTIONS', message=str(error)), 400
        except OSError:
            return jsonify(error_code='UPLOAD_STORAGE_FULL', message='无法保存视频或创建输出目录'), 507
        finally:
            if pending:
                store.remove(pending)

    @bp.get('/api/extract-audio/batches')
    def history():
        cleanup()
        batches = []
        for summary in manager.list_batches():
            try:
                snapshot = manager.snapshot(summary['id'])
            except KeyError:
                continue
            if snapshot['tasks'] and all(t['platform'] == 'local' for t in snapshot['tasks']):
                batches.append(summary)
        return jsonify(batches=batches)

    @bp.get('/api/extract-audio/<batch_id>/<task_id>/file')
    def output(batch_id, task_id):
        try:
            batch = manager.snapshot(batch_id)
            task = next(t for t in batch['tasks'] if t['id'] == task_id)
            result = task.get('result') or {}
            if task['platform'] != 'local' or task['status'] != 'completed' or not result.get('local_extraction'):
                raise ValueError('Not an extraction result')
            path = Path(result['filepath'])
            directory = Path(batch['download_dir']).resolve()
            if path.is_symlink() or path.resolve().parent != directory or not path.is_file():
                raise ValueError('Output unavailable')
            return send_file(path, as_attachment=True, conditional=True)
        except (KeyError, StopIteration, ValueError, OSError):
            return jsonify(error_code='OUTPUT_NOT_FOUND', message='输出文件不存在或已被移动'), 404

    return bp
