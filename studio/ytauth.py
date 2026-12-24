"""Connect the user's own YouTube channel to the official YouTube Data API (OAuth for desktop apps, with PKCE).

Docs: https://developers.google.com/identity/protocols/oauth2/native-app
The refresh token is only written to this computer's config.toml. It is never shown in the panel or logged.
"""
import base64
import hashlib
import html
import secrets
import threading
import time
import webbrowser
from urllib.parse import urlencode

import requests

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/youtube.upload"
REDIRECT = "http://127.0.0.1:8765/oauth/youtube/callback"
_LIFE = 15 * 60
_LOCK = threading.Lock()
_PENDING = {}  # state -> (code_verifier, started)


def _config():
    from app.config import config

    return config


def _page(title, text):
    body = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title>"
            "<body style='font:17px sans-serif;background:#111;color:#eee;padding:40px;max-width:560px;margin:auto'>"
            f"<h2>{html.escape(title)}</h2><p>{html.escape(text)}</p>")
    return body.encode("utf-8"), "text/html; charset=utf-8"


def connect(data):
    app = _config().app
    client_id = str(app.get("youtube_client_id") or "").strip()
    if not client_id or not str(app.get("youtube_client_secret") or "").strip():
        return {"ok": False, "error": "Pehle YouTube Client ID aur Client Secret bhar kar Settings save karo"}
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    with _LOCK:
        now = time.time()
        for old in [s for s, (_, started) in _PENDING.items() if now - started > _LIFE]:
            del _PENDING[old]
        _PENDING[state] = (verifier, now)
    url = AUTH_URL + "?" + urlencode({
        "client_id": client_id, "redirect_uri": REDIRECT, "response_type": "code", "scope": SCOPE,
        "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})
    try:
        opened = bool(webbrowser.open(url))
    except Exception:
        opened = False
    return {"ok": True, "url": url, "opened": opened}


def callback(params):
    with _LOCK:
        pending = _PENDING.pop(params.get("state", ""), None)
    if not pending or time.time() - pending[1] > _LIFE:
        return _page("Link purana ho gaya", "App ke Settings mein 'YouTube connect karo' dobara dabao.")
    if params.get("error") or not params.get("code"):
        return _page("Permission nahi mili", "Google ne ijazat nahi di. App ke Settings se dobara try karo.")
    config = _config()
    try:
        resp = requests.post(TOKEN_URL, timeout=60, data={
            "client_id": str(config.app.get("youtube_client_id") or "").strip(),
            "client_secret": str(config.app.get("youtube_client_secret") or "").strip(),
            "code": params["code"], "code_verifier": pending[0], "grant_type": "authorization_code",
            "redirect_uri": REDIRECT})
        token = resp.json() if resp.status_code == 200 else {}
    except (requests.RequestException, ValueError):
        token = {}
    if not token.get("refresh_token"):
        return _page("Connect nahi hua", "Google se token nahi mila. Client ID / Secret (Desktop app wale) check karo "
                     "aur dobara try karo.")
    config.app["youtube_refresh_token"] = token["refresh_token"]
    config.save_config()
    try:
        from studio import toolhub

        toolhub.clear(["upload:youtube-api"])
    except Exception:
        pass
    return _page("YouTube connect ho gaya", "Ab ye tab band karke app par wapas jao.")


def disconnect(data):
    config = _config()
    config.app["youtube_refresh_token"] = ""
    config.save_config()
    return {"ok": True}


GET = {"/oauth/youtube/callback": callback}
POST = {"/api/youtube/connect": connect, "/api/youtube/disconnect": disconnect}
