"""Local-only health checks and an independent, explicit GitHub release check."""

from __future__ import annotations

from http.client import HTTPException
import json
import os
from pathlib import Path
import platform
import re
import shutil
import ssl
import subprocess
import sys
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

import certifi
from yt_dlp.version import __version__ as ENGINE

try:
    from yt_dlp_ejs import version as EJS
except ImportError:  # Optional in Python 3.10 development environments.
    EJS = None


APP_REPO = "MarkYang44/GTD"
ENGINE_REPO = "yt-dlp/yt-dlp"
TOOLS = ("ffmpeg", "ffprobe", "node", "aria2c")
RELEASE_LIMIT = 1024 * 1024
VERSION = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){2,3}")
TASK_CODES = {
    "AUTH_REQUIRED", "MEMBERSHIP_REQUIRED", "GEO_RESTRICTED", "NETWORK_TIMEOUT",
    "NETWORK_CONNECTION_RESET", "MEDIA_FORBIDDEN", "RATE_LIMITED", "FORMAT_UNAVAILABLE",
    "ARIA2_FAILED", "STORAGE_ERROR", "POSTPROCESS_FAILED", "COLLECTION_EXTRACT_FAILED",
    "METADATA_FAILED", "SOURCE_UNAVAILABLE", "DOWNLOAD_FAILED", "INTERRUPTED", "CANCELLED",
}


def app_version():
    value = os.environ.get("GTD_DESKTOP_VERSION", "")
    return value if VERSION.fullmatch(value) else None


def _executable(name):
    if getattr(sys, "frozen", False):
        suffix = ".exe" if os.name == "nt" else ""
        tool = Path(sys.executable).parent.parent / "bin" / (name + suffix)
        return str(tool) if tool.is_file() else None
    return shutil.which(name)


def _probe_tool(name):
    """Only retain the numeric version, never diagnostic output or executable paths."""
    try:
        tool = _executable(name)
        if not tool:
            return None
        flag = "-version" if name in ("ffmpeg", "ffprobe") else "--version"
        proc = subprocess.run(
            [tool, flag], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=3, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode:
            return None
        line = proc.stdout[:160].partition(b"\n")[0]
        match = re.match(rb"(?:(?:ffmpeg|ffprobe|aria2) version )?[vn]?([0-9]+(?:\.[0-9]+){1,3})", line)
        return match.group(1).decode("ascii") if match else None
    except (OSError, subprocess.SubprocessError):
        return None


def _probe_folder(folder):
    # Do not recreate a missing/ejected destination just to diagnose it.
    status = "blocked"
    free = None
    try:
        target = Path(folder)
        if not target.is_absolute():
            return {"status": status, "free_mib": free}
        existing = target if target.exists() else next(p for p in target.parents if p.exists())
        if existing.is_dir():
            free = shutil.disk_usage(existing).free // 2**20
            with NamedTemporaryFile(dir=existing, prefix=".gtd-probe-") as probe:
                probe.write(b"GTD")
                probe.flush()
            status = "writable" if existing == target else "parent_writable"
    except (OSError, ValueError, StopIteration):
        pass
    return {"status": status, "free_mib": free}


def diagnostics(folder, task=None):
    """Use an allowlist rather than scrubbing a dump of application state or logs."""
    report = {
        "current": app_version(), "engine": ENGINE, "ejs": EJS,
        "system": platform.system(), "release": platform.mac_ver()[0] if sys.platform == "darwin" else platform.release(),
        "machine": platform.machine(), "python": platform.python_version(),
        "tools": {tool: _probe_tool(tool) for tool in TOOLS},
        "folder": _probe_folder(folder),
    }
    if task:
        error = task.get("error")
        code = error.get("error_code") if isinstance(error, dict) else None
        report["task"] = {
            "platform": task["platform"] if task["platform"] in ("youtube", "instagram", "bilibili", "local") else "unknown",
            "media_type": "audio" if task["media_type"] == "audio" else "video",
            "error_code": code if code in TASK_CODES else "DOWNLOAD_FAILED",
            "attempts": task.get("attempt_count") or len(task.get("attempts", [])),
        }
    return report


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _fetch_tag(repo):
    # No shared sessions, authentication, cookies, custom URLs or automatic redirects.
    context = ssl.create_default_context(cafile=certifi.where())
    opener = build_opener(ProxyHandler({}), _NoRedirect(), HTTPSHandler(context=context))
    request = Request(f"https://api.github.com/repos/{repo}/releases/latest", headers={
        "User-Agent": "GTD-Desktop", "Accept": "application/vnd.github+json",
    })
    with opener.open(request, timeout=6) as response:
        raw = response.read(RELEASE_LIMIT + 1)
    if len(raw) > RELEASE_LIMIT:
        raise ValueError
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("draft") is not False or data.get("prerelease") is not False:
        raise ValueError
    return data.get("tag_name")


def _check(repo, current):
    result = {"current": current, "latest": None}
    try:
        tag = _fetch_tag(repo)
        if not isinstance(tag, str) or (repo == APP_REPO and not tag.startswith("v")):
            raise ValueError
        latest = tag.removeprefix("v")
        if not VERSION.fullmatch(latest) or not current or not VERSION.fullmatch(current):
            raise ValueError
        result["latest"] = tag

        def parts(version):
            return tuple(int(p) for p in version.split(".")) + (0,) * (3 - version.count("."))

        result["status"] = "available" if parts(latest) > parts(current) else "current"
    except HTTPError as error:
        result["status"] = "limited" if error.code in (403, 429) else "unavailable"
        error.close()
    except (OSError, HTTPException):
        result["status"] = "offline"
    except (ValueError, RecursionError):
        result["status"] = "invalid"
    return result


def check_updates():
    # Do not fail the second check when GitHub is unreachable for the first.
    return {"app": _check(APP_REPO, app_version()), "engine": _check(ENGINE_REPO, ENGINE)}
