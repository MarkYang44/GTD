"""The --local CLI uses the same validation and FFmpeg pipeline as the queue."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from download_errors import DownloadFailure, format_cli_error
from local_audio import UploadStore, extract_audio, probe
from local_media import HEIGHTS, PRESETS, plan
from output_files import prepare_output_dir
from task_control import CancellationToken


def export_local(argv):
    parser = argparse.ArgumentParser(prog="python main.py --local", description="本地视频处理 / Local video tools")
    parser.add_argument("file", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--info", action="store_true", help="Print metadata without exporting")
    mode.add_argument("--video", action="store_true", help="Compress video instead of extracting audio")
    mode.add_argument("--audio-format", choices=("source", "mp3"))
    parser.add_argument("--tracks", default="default", help="default, all, mute (video), or track numbers e.g. 1,3")
    parser.add_argument("--clip", nargs=2, metavar=("START", "END"), help="seconds or HH:MM:SS.mmm")
    parser.add_argument("--height", type=int, choices=HEIGHTS, help="Max video height, 0 keeps original")
    parser.add_argument("--crop", help="16:9, 9:16, 1:1, 4:3 or width:height:x:y")
    parser.add_argument("--quality", choices=PRESETS)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args(argv)
    token = CancellationToken()
    try:
        source = args.file.expanduser().resolve(strict=True)
        if not source.is_file():
            raise ValueError("请选择本地视频 / Choose a video file.")
        with TemporaryDirectory() as temp:
            store = UploadStore(temp, allow_references=True)
            key = store.reference(source)
            info = probe(source, token)
            if args.info:
                print(json.dumps(info, ensure_ascii=False, indent=2))
                return 0
            kind = "video" if args.video else "audio"
            options = {k: v for k, v in vars(args).items() if k in ("height", "quality", "crop") and v is not None}
            options["tracks"] = (args.tracks if args.tracks in ("default", "all", "mute")
                                 else [int(n) for n in args.tracks.split(",")])
            if args.clip:
                options["start"], options["end"] = args.clip
            jobs = plan(info, kind, options)
            directory = prepare_output_dir(args.output_dir.expanduser().resolve() if args.output_dir else None)
            failed = False
            for job in jobs:
                try:
                    result = extract_audio(key, store=store, audio_format=args.audio_format or "source",
                                           output_dir=directory, cancel_token=token, media_type=kind, local_options=job)
                    print(result["filepath"])
                except DownloadFailure as error:
                    print(format_cli_error(error), file=sys.stderr)
                    failed = True
            return int(failed)
    except (DownloadFailure, OSError, ValueError) as error:
        print(format_cli_error(error) if isinstance(error, DownloadFailure) else str(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
