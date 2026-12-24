""""Sab tools check karo": one small read-only request to every provider that has a key.

Nothing is generated or published and no paid endpoint is called. It records whether the key works, how long
the service took, and the remaining free allowance when the service itself reports it.
Only status codes are stored for failures, never response text or URLs (some URLs carry the key).
"""
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from studio import toolhub


def _get(url, **kwargs):
    return requests.request(kwargs.pop("method", "GET"), url, timeout=20, allow_redirects=False, **kwargs)


def _first(value):
    values = value if isinstance(value, list) else [value]
    return next((str(v).strip() for v in values if str(v or "").strip()), "")


def _bearer(key):
    return {"Authorization": f"Bearer {key}"}


def _gemini(app, sections):
    return _get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
                headers={"x-goog-api-key": _first(app.get("gemini_api_key"))}), None


def _groq(app, sections):
    return _get("https://api.groq.com/openai/v1/models", headers=_bearer(_first(app.get("groq_api_key")))), None


def _openrouter(app, sections):
    resp = _get("https://openrouter.ai/api/v1/key", headers=_bearer(_first(app.get("openrouter_api_key"))))

    def left():
        value = (resp.json().get("data") or {}).get("limit_remaining")
        return None if value is None else f"{value} credits"

    return resp, left


def _cloudflare(app, sections):
    account = _first(app.get("cloudflare_account_id"))
    if not account.isalnum():
        raise ValueError("account id")
    return _get(f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/models/search?per_page=1",
                headers=_bearer(_first(app.get("cloudflare_api_key")))), None


def _azure(app, sections):
    azure = sections.get("azure") or {}
    region = _first(azure.get("speech_region"))
    if not region.replace("-", "").isalnum():
        raise ValueError("region")
    return _get(f"https://{region}.api.cognitive.microsoft.com/sts/v1.0/issueToken", method="POST",
                headers={"Ocp-Apim-Subscription-Key": _first(azure.get("speech_key"))}), None


def _elevenlabs(app, sections):
    resp = _get("https://api.elevenlabs.io/v1/user/subscription",
                headers={"xi-api-key": _first((sections.get("elevenlabs") or {}).get("api_key"))})

    def left():
        data = resp.json()
        return f"{int(data['character_limit']) - int(data['character_count'])} credits"

    return resp, left


def _pixabay(app, sections):
    resp = _get("https://pixabay.com/api/videos/",
                params={"key": _first(app.get("pixabay_api_keys")), "q": "nature", "per_page": 3})

    def left():
        value = resp.headers.get("X-RateLimit-Remaining")
        return None if value is None else f"{value} (abhi ke minute mein)"

    return resp, left


def _pexels(app, sections):
    resp = _get("https://api.pexels.com/v1/videos/search?query=nature&per_page=1",
                headers={"Authorization": _first(app.get("pexels_api_keys"))})

    def left():
        value = resp.headers.get("X-Ratelimit-Remaining")
        return None if value is None else f"{value} requests is mahine"

    return resp, left


def _coverr(app, sections):
    return _get("https://api.coverr.co/videos?page_size=1",
                headers=_bearer(_first(app.get("coverr_api_keys")))), None


def _upload_post(app, sections):
    resp = _get("https://api.upload-post.com/api/uploadposts/me",
                headers={"Authorization": f"Apikey {_first(app.get('upload_post_api_key'))}"})

    def left():
        usage = resp.json().get("api_usage") or {}
        if usage.get("unlimited"):
            return "unlimited"
        return None if usage.get("remaining") is None else f"{usage['remaining']} uploads"

    return resp, left


def _zernio(app, sections):
    return _get("https://zernio.com/api/v1/accounts", headers=_bearer(_first(app.get("zernio_api_key")))), None


def _postiz(app, sections):
    base = str(app.get("postiz_url") or "https://api.postiz.com/public/v1").rstrip("/")
    return _get(f"{base}/integrations", headers={"Authorization": _first(app.get("postiz_api_key"))}), None


def _youtube(app, sections):
    return _get("https://oauth2.googleapis.com/token", method="POST", data={
        "client_id": _first(app.get("youtube_client_id")),
        "client_secret": _first(app.get("youtube_client_secret")),
        "refresh_token": _first(app.get("youtube_refresh_token")), "grant_type": "refresh_token"}), None


# check name -> (function, the tool ids that share this key)
CHECKS = {
    "Gemini": (_gemini, ["llm:gemini-3.5-flash", "llm:gemini-3.1-flash-lite", "voice:gemini"]),
    "Groq": (_groq, ["llm:groq"]),
    "OpenRouter": (_openrouter, ["llm:openrouter"]),
    "Cloudflare": (_cloudflare, ["llm:cloudflare"]),
    "Azure Speech": (_azure, ["voice:azure"]),
    "ElevenLabs": (_elevenlabs, ["voice:elevenlabs"]),
    "Pixabay": (_pixabay, ["clips:pixabay"]),
    "Pexels": (_pexels, ["clips:pexels"]),
    "Coverr": (_coverr, ["clips:coverr"]),
    "Upload-Post": (_upload_post, ["upload:upload-post"]),
    "Zernio": (_zernio, ["upload:zernio"]),
    "Postiz": (_postiz, ["upload:postiz"]),
    "YouTube API": (_youtube, ["upload:youtube-api"]),
}


def _check(name, app, sections):
    function, pids = CHECKS[name]
    started = time.monotonic()
    ok, error, kind, remaining = False, "", "", None
    try:
        resp, left = function(app, sections)
        if resp.status_code < 300:
            ok = True
            try:
                remaining = left() if left else None
            except (ValueError, KeyError, TypeError, AttributeError):
                remaining = None
        else:
            status = resp.status_code
            found = toolhub.classify(resp.text[:500])
            kind = ("rate" if status == 429 else "quota" if found == "quota" else
                    "auth" if status in (400, 401, 403) else "busy" if status >= 500 else "other")
            error = f"Check: HTTP {status}"
    except Exception as exc:
        kind, error = "busy", f"Check: {type(exc).__name__}"
    ms = (time.monotonic() - started) * 1000
    return name, pids, ok, error, kind, remaining, ms


def run_checks(app, sections):
    names = [n for n, (_, pids) in CHECKS.items() if toolhub.configured(pids[0], app, sections)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda n: _check(n, app, sections), names))
    out = []
    for name, pids, ok, error, kind, remaining, ms in results:  # saved one by one, not from the threads
        for pid in pids:
            toolhub.record(pid, ok, error, ms=ms, remaining=remaining, kind=kind, count=False)
        out.append({"name": name, "ok": ok, "error": error, "ms": int(ms), "remaining": remaining or ""})
    return out


def check(data):
    from app.config import config

    results = run_checks(dict(config.app), {"azure": dict(config.azure), "elevenlabs": dict(config.elevenlabs)})
    return {"ok": True, "results": results}


POST = {"/api/tools/check": check}
