"""Read-only checks of imported desktop sessions. Never send a download URL or follow redirects."""
import re
import time
from urllib.parse import urlsplit

from curl_cffi import requests

from media_sources import BILIBILI, INSTAGRAM, YOUTUBE, platform_http_headers

_ENDPOINTS = {
    BILIBILI: "https://api.bilibili.com/x/web-interface/nav",
    INSTAGRAM: "https://www.instagram.com/api/v1/accounts/current_user/?edit=true",
    YOUTUBE: "https://www.youtube.com/",
}
_LOGIN_KEYS = {
    BILIBILI: {"SESSDATA"},
    INSTAGRAM: {"sessionid"},
    YOUTUBE: {"SID", "SAPISID", "__Secure-1PSID", "__Secure-3PSID",
              "__Secure-1PAPISID", "__Secure-3PAPISID"},
}
_EXTRA_KEYS = {
    YOUTUBE: {"HSID", "SSID", "APISID", "SIDCC", "__Secure-1PSIDTS", "__Secure-3PSIDTS",
              "__Secure-1PSIDCC", "__Secure-3PSIDCC", "CONSENT", "SOCS"},
    INSTAGRAM: {"ds_user_id", "csrftoken", "mid", "ig_did"},
}


def _session(platform, text):
    """Filter validated Netscape data to credentials applicable to this exact HTTPS request."""
    target = urlsplit(_ENDPOINTS[platform])
    host = target.hostname
    keys = _LOGIN_KEYS[platform]
    allowed = keys | _EXTRA_KEYS.get(platform, set())
    now = time.time()
    cookies = {}
    expired = False
    for line in text.splitlines()[1:]:
        line = line.removeprefix("#HttpOnly_")
        if not line.strip() or line.startswith("#"):
            continue
        domain, _, path, _, expiry, key, value = line.split("\t")
        if domain.lower() not in {host, "." + host, "." + host.split(".", 1)[1]}:
            continue
        if not path.startswith("/") or not (target.path == path or target.path.startswith(path.rstrip("/") + "/")):
            continue
        if key not in allowed or not re.fullmatch(r"[!-~]+", value) or ";" in value:
            continue
        expires = float(expiry or 0)
        if 0 < expires <= now:
            expired |= key in keys
        else:
            cookies[key] = value
    if keys.isdisjoint(cookies):
        return "expired" if expired else "invalid", {}
    return None, cookies


def _interpret(platform, response):
    if response.status_code != 200:
        if platform == INSTAGRAM and response.status_code in (301, 302, 303, 307, 308):
            location = urlsplit(response.headers.get("location", ""))
            if location.hostname in (None, "www.instagram.com") and location.path.rstrip("/") == "/accounts/login":
                return "signed_out"
        if platform == INSTAGRAM and response.status_code in (401, 403):
            if response.json().get("message") == "login_required":
                return "signed_out"
        return "unknown"
    if platform == YOUTUBE:
        flags = set(re.findall(rb'"LOGGED_IN"\s*:\s*(true|false)\b', response.content))
        return "valid" if flags == {b"true"} else "signed_out" if flags == {b"false"} else "unknown"

    data = response.json()
    if platform == BILIBILI:
        if data.get("code") == -101:
            return "signed_out"
        if data.get("code") == 0:
            login = data.get("data", {}).get("isLogin")
            if isinstance(login, bool):
                return "valid" if login else "signed_out"
    elif data.get("message") == "login_required":
        return "signed_out"
    elif data.get("status") == "ok" and data.get("user", {}).get("pk"):
        return "valid"
    return "unknown"


def check_session(platform, text):
    problem, cookies = _session(platform, text)
    if problem:
        return problem
    try:
        response = requests.get(
            _ENDPOINTS[platform], headers=platform_http_headers(platform), cookies=cookies,
            allow_redirects=False, timeout=4,
        )
        return _interpret(platform, response)
    except (requests.RequestsError, ValueError, TypeError, AttributeError):
        # Network errors, challenges and schema changes say nothing about credential validity.
        return "unknown"
