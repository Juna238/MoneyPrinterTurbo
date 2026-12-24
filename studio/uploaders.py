"""Upload methods with a safe automatic fallback. Only official, documented APIs and the user's own accounts.

The one rule that prevents double posts: the next method is tried for a platform only when the current one
definitely did not publish it. If a request may have reached the service and the answer is missing
(timeout, server error, unreadable reply), that platform is "unclear" and nothing is sent again.

API references used:
  YouTube  https://developers.google.com/youtube/v3/docs/videos/insert
  Zernio   https://docs.zernio.com/guides/media-uploads and /products/posting
  bundle   https://info.bundle.social/api-reference/platforms/youtube
  Postiz   https://docs.postiz.com/public-api
"""
import json
import mimetypes
import os
import re
import time
from datetime import datetime, timezone

import requests

from studio import toolhub

ORDER = ["youtube-api", "zernio", "upload-post", "bundle-social", "postiz"]
PLATFORMS = {"youtube-api": ["youtube"], "zernio": ["youtube", "instagram"],
             "upload-post": ["youtube", "instagram"], "bundle-social": ["youtube", "instagram"],
             "postiz": ["youtube"]}
RETRY_WAITS = [5, 20]  # seconds, only for failures where nothing was sent
POLL_SECONDS = 15
POLL_LIMIT = 30 * 60


class NotSent(Exception):
    """Nothing was published: another attempt or method is safe."""

    def __init__(self, message, kind=""):
        super().__init__(message)
        self.kind = kind or toolhub.classify(message)


class Unclear(Exception):
    """The request may have gone through: never send it again automatically."""


def _short(resp):
    try:
        body = " ".join((resp.text or "").split())[:200]
    except Exception:
        body = ""
    return f"HTTP {resp.status_code} {body}".strip()


def _kind(status, text):
    if status == 429:
        return "rate"
    if status == 401:
        return "auth"
    found = toolhub.classify(text)
    if status == 403:
        return "quota" if found == "quota" else "auth"
    if status >= 500:
        return "busy"
    return found if found in ("quota", "rate") else "other"


def _prepare(method, url, service, **kwargs):
    """A step before anything is published (login, file transfer). Every failure is "not sent"."""
    kwargs.setdefault("timeout", 600)
    try:
        resp = requests.request(method, url, allow_redirects=False, **kwargs)
    except requests.RequestException as exc:
        raise NotSent(f"{service}: network error ({type(exc).__name__})", "busy") from None
    if resp.status_code >= 300:
        raise NotSent(f"{service}: {_short(resp)}", _kind(resp.status_code, resp.text))
    return resp


def _publish(url, service, **kwargs):
    """The request that creates the post."""
    kwargs.setdefault("timeout", 600)
    try:
        resp = requests.post(url, allow_redirects=False, **kwargs)
    except requests.ConnectTimeout:
        raise NotSent(f"{service}: connect nahi ho paya", "busy") from None
    except requests.RequestException as exc:
        raise Unclear(f"{service}: jawab nahi mila ({type(exc).__name__})") from None
    if 400 <= resp.status_code < 500 and resp.status_code not in (408, 409):
        raise NotSent(f"{service}: {_short(resp)}", _kind(resp.status_code, resp.text))
    if resp.status_code >= 300:
        raise Unclear(f"{service}: {_short(resp)}")
    return resp


def _json(resp, error):
    try:
        data = resp.json()
    except ValueError:
        raise error("jawab samajh nahi aaya") from None
    return data


def _mime(path):
    return mimetypes.guess_type(path)[0] or "video/mp4"


# ---- YouTube Data API (official, resumable upload) --------------------------

def youtube_blocker(app, meta):
    """Uploads from a Google Cloud project that has not passed Google's audit are locked to private
    for good, so it is not used when the user asked for a public or unlisted video."""
    if meta["privacy"] != "private" and not app.get("youtube_api_audited"):
        return ("Google audit nahi hua: is raaste se video hamesha Private lock ho jati. "
                "Public/Unlisted ke liye dusra method use hoga")
    return ""


def youtube_token(app):
    resp = _prepare("POST", "https://oauth2.googleapis.com/token", "YouTube login", timeout=60, data={
        "client_id": app.get("youtube_client_id"), "client_secret": app.get("youtube_client_secret"),
        "refresh_token": app.get("youtube_refresh_token"), "grant_type": "refresh_token"})
    token = _json(resp, lambda m: NotSent("YouTube login: " + m, "busy")).get("access_token")
    if not token:
        raise NotSent("YouTube login: token nahi mila", "auth")
    return token


def youtube_api(app, video, meta, targets):
    token = youtube_token(app)
    size = os.path.getsize(video)

    def clean(value, limit):  # YouTube rejects angle brackets
        return str(value).replace("<", "(").replace(">", ")")[:limit]

    body = {"snippet": {"title": clean(meta["title"], 100), "description": clean(meta["description"], 4900),
                        "tags": meta.get("tags", []), "categoryId": "27"},
            "status": {"privacyStatus": meta["privacy"], "selfDeclaredMadeForKids": False,
                       "containsSyntheticMedia": True}}
    auth = {"Authorization": f"Bearer {token}"}
    start = _prepare("POST", "https://www.googleapis.com/upload/youtube/v3/videos", "YouTube API",
                     params={"uploadType": "resumable", "part": "snippet,status"}, data=json.dumps(body),
                     headers={**auth, "Content-Type": "application/json; charset=UTF-8",
                              "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": _mime(video)},
                     timeout=60)
    session = start.headers.get("Location")
    if not session:
        raise NotSent("YouTube API: upload session nahi mila", "busy")
    offset, result = 0, None
    for attempt in range(4):
        try:
            with open(video, "rb") as f:
                f.seek(offset)
                headers = {**auth, "Content-Type": _mime(video), "Content-Length": str(size - offset)}
                if offset:
                    headers["Content-Range"] = f"bytes {offset}-{size - 1}/{size}"
                resp = requests.put(session, data=f, headers=headers, timeout=1800, allow_redirects=False)
        except requests.RequestException:
            resp = None
        if resp is not None and resp.status_code in (200, 201):
            result = resp
            break
        if resp is not None and 400 <= resp.status_code < 500:
            raise NotSent(f"YouTube API: {_short(resp)}", _kind(resp.status_code, resp.text))
        # Ask Google how much arrived, then continue the same session (never a second video).
        time.sleep(RETRY_WAITS[min(attempt, len(RETRY_WAITS) - 1)])
        try:
            check = requests.put(session, headers={**auth, "Content-Length": "0",
                                                   "Content-Range": f"bytes */{size}"},
                                 timeout=60, allow_redirects=False)
        except requests.RequestException:
            continue
        if check.status_code in (200, 201):
            result = check
            break
        if check.status_code == 308:
            got = re.search(r"-(\d+)$", check.headers.get("Range", ""))
            offset = int(got.group(1)) + 1 if got else 0
    if result is None:
        raise Unclear("YouTube API: upload adhura raha aur status pata nahi")
    video_id = _json(result, lambda m: Unclear("YouTube API: " + m)).get("id")
    if not video_id:
        raise Unclear("YouTube API: video id nahi mili")
    thumb = meta.get("thumbnail")
    if thumb:
        try:  # needs a verified channel; a missing cover never fails the upload
            with open(thumb, "rb") as f:
                requests.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
                              params={"videoId": video_id}, data=f.read(),
                              headers={**auth, "Content-Type": "image/jpeg"}, timeout=120)
        except (OSError, requests.RequestException):
            pass
    return {"youtube": ("done", f"https://youtu.be/{video_id}")}


# ---- Zernio ------------------------------------------------------------------

ZERNIO = "https://zernio.com/api/v1"


def _zernio_accounts(app, headers, targets):
    resp = _prepare("GET", f"{ZERNIO}/accounts", "Zernio", headers=headers, timeout=60)
    data = _json(resp, lambda m: NotSent("Zernio: " + m, "busy"))
    found = {}
    for platform in targets:
        wanted = str(app.get(f"zernio_{platform}_account") or "").strip()
        ids = [a.get("_id") for a in data.get("accounts", [])
               if a.get("platform") == platform and a.get("isActive", True) and a.get("enabled") is not False
               and not a.get("needsReconnection") and (not wanted or a.get("_id") == wanted)]
        if len(ids) == 1:
            found[platform] = ids[0]
    return found


def zernio(app, video, meta, targets):
    headers = {"Authorization": f"Bearer {app.get('zernio_api_key')}"}
    accounts = _zernio_accounts(app, headers, targets)
    if not accounts:
        raise NotSent("Zernio: YouTube/Instagram account connected nahi (ya ek se zyada hain)", "auth")
    resp = _prepare("POST", f"{ZERNIO}/media/presign", "Zernio", headers=headers, timeout=60,
                    json={"filename": os.path.basename(video), "contentType": _mime(video)})
    link = _json(resp, lambda m: NotSent("Zernio: " + m, "busy"))
    if not link.get("uploadUrl") or not link.get("publicUrl"):
        raise NotSent("Zernio: upload link nahi mila", "busy")
    with open(video, "rb") as f:
        _prepare("PUT", link["uploadUrl"], "Zernio file", data=f, headers={"Content-Type": _mime(video)},
                 timeout=1800)
    platforms = []
    for name, account in accounts.items():
        entry = {"platform": name, "accountId": account}
        if name == "youtube":
            entry["platformSpecificData"] = {"title": meta["title"][:100], "visibility": meta["privacy"],
                                             "categoryId": "27", "madeForKids": False}
            entry["customContent"] = meta["description"]
        platforms.append(entry)
    resp = _publish(f"{ZERNIO}/posts", "Zernio", headers=headers,
                    json={"content": meta["caption"], "platforms": platforms, "publishNow": True,
                          "mediaItems": [{"type": "video", "url": link["publicUrl"]}]})
    post = (_json(resp, lambda m: Unclear("Zernio: " + m)) or {}).get("post") or {}
    out = {}
    for item in post.get("platforms", []):
        name, status = item.get("platform"), str(item.get("status", "")).lower()
        if name not in accounts:
            continue
        if status == "published":
            out[name] = ("done", item.get("platformPostUrl") or "")
        elif status == "failed":
            out[name] = ("failed", str(item.get("errorMessage") or "Zernio ne fail bataya"))
        else:
            out[name] = ("unclear", f"Zernio status: {status or 'pata nahi'}")
    for name in accounts:
        out.setdefault(name, ("unclear", "Zernio ne is platform ka nateeja nahi bataya"))
    return out


# ---- bundle.social -----------------------------------------------------------

BUNDLE = "https://api.bundle.social/api/v1"


def bundle_social(app, video, meta, targets):
    headers = {"x-api-key": str(app.get("bundle_social_api_key"))}
    team = str(app.get("bundle_social_team_id") or "").strip()
    if not team:
        resp = _prepare("GET", f"{BUNDLE}/team", "bundle.social", headers=headers, timeout=60)
        data = _json(resp, lambda m: NotSent("bundle.social: " + m, "busy"))
        items = data.get("items", []) if isinstance(data, dict) else data
        if len(items) != 1:
            raise NotSent("bundle.social: BUNDLE team id Settings mein bharo", "auth")
        team = items[0].get("id")
    with open(video, "rb") as f:
        resp = _prepare("POST", f"{BUNDLE}/upload/", "bundle.social file", headers=headers,
                        files={"file": (os.path.basename(video), f, _mime(video))}, data={"teamId": team},
                        timeout=1800)
    upload_id = _json(resp, lambda m: NotSent("bundle.social: " + m, "busy")).get("id")
    if not upload_id:
        raise NotSent("bundle.social: upload id nahi mili", "busy")
    out, posts = {}, {}
    # One post per platform, so each has its own clear result.
    for name in targets:
        key = name.upper()
        if name == "youtube":
            data = {"type": "VIDEO" if meta["long"] else "SHORT", "uploadIds": [upload_id],
                    "text": meta["title"][:100], "description": meta["description"][:5000],
                    "privacy": meta["privacy"].upper(), "madeForKids": False}
        else:
            data = {"type": "REEL", "uploadIds": [upload_id], "text": meta["caption"][:2200]}
        try:
            resp = _publish(f"{BUNDLE}/post/", "bundle.social", headers=headers, json={
                "teamId": team, "title": meta["title"][:80], "status": "SCHEDULED",
                "postDate": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "socialAccountTypes": [key], "data": {key: data}})
            post_id = _json(resp, lambda m: Unclear("bundle.social: " + m)).get("id")
            if not post_id:
                raise Unclear("bundle.social: post id nahi mili")
            posts[name] = post_id
        except NotSent as exc:
            out[name] = ("failed", str(exc))
        except Unclear as exc:
            out[name] = ("unclear", str(exc))
    deadline = time.monotonic() + POLL_LIMIT
    while posts and time.monotonic() < deadline:
        for name, post_id in list(posts.items()):
            try:
                data = requests.get(f"{BUNDLE}/post/{post_id}", headers=headers, timeout=60).json()
            except (requests.RequestException, ValueError):
                continue
            status = str(data.get("status", "")).upper()
            if status == "POSTED":
                found = re.search(r"https://(?:www\.)?(?:youtube\.com|youtu\.be|instagram\.com)/[^\"\\ ]+",
                                  json.dumps(data))
                out[name] = ("done", found.group(0) if found else "")
                del posts[name]
            elif status == "ERROR":
                out[name] = ("failed", f"bundle.social: {json.dumps(data.get('errors') or data.get('error'))[:200]}")
                del posts[name]
        if posts:
            time.sleep(POLL_SECONDS)
    for name in posts:
        out[name] = ("unclear", "bundle.social abhi bhi process kar raha hai")
    return out


# ---- Postiz ------------------------------------------------------------------

def postiz(app, video, meta, targets):
    base = str(app.get("postiz_url") or "https://api.postiz.com/public/v1").rstrip("/")
    headers = {"Authorization": str(app.get("postiz_api_key"))}
    resp = _prepare("GET", f"{base}/integrations", "Postiz", headers=headers, timeout=60)
    items = _json(resp, lambda m: NotSent("Postiz: " + m, "busy"))
    wanted = str(app.get("postiz_youtube_account") or "").strip()
    ids = [i.get("id") for i in items if isinstance(i, dict) and i.get("identifier") == "youtube"
           and not i.get("disabled") and (not wanted or i.get("id") == wanted)]
    if len(ids) != 1:
        raise NotSent("Postiz: YouTube channel connected nahi (ya ek se zyada hain)", "auth")
    with open(video, "rb") as f:
        resp = _prepare("POST", f"{base}/upload", "Postiz file", headers=headers,
                        files={"file": (os.path.basename(video), f, _mime(video))}, timeout=1800)
    media = _json(resp, lambda m: NotSent("Postiz: " + m, "busy"))
    if not media.get("id") or not media.get("path"):
        raise NotSent("Postiz: file id nahi mili", "busy")
    _publish(f"{base}/posts", "Postiz", headers=headers, json={
        "type": "now", "date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "shortLink": False, "tags": [],
        "posts": [{"integration": {"id": ids[0]},
                   "value": [{"content": meta["description"], "image": [{"id": media["id"], "path": media["path"]}]}],
                   "settings": {"__type": "youtube", "title": meta["title"][:100], "type": meta["privacy"],
                                "selfDeclaredMadeForKids": "no", "tags": []}}]})
    # Postiz publishes in its own queue; accepted means it must not be sent anywhere else.
    return {"youtube": ("done", "")}


# ---- Upload-Post (the app's existing service) --------------------------------

def upload_post(app, video, meta, targets):
    from app.services.upload_post import upload_post_service

    extra = {"youtube_title": meta["title"], "youtube_description": meta["description"],
             "privacyStatus": meta["privacy"], "tags": meta.get("tags", [])}
    if meta.get("thumbnail"):
        extra["thumbnail_path"] = meta["thumbnail"]
    result = upload_post_service.upload_video(video, meta["caption"], platforms=list(targets),
                                              youtube_extra=extra)
    error = str(result.get("error") or result.get("message") or "")
    entries = result.get("results")
    if isinstance(entries, dict):
        entries = list(entries.items())
    elif isinstance(entries, list):
        entries = [(e.get("platform"), e) for e in entries if isinstance(e, dict)]
    else:
        entries = []
    out = {}
    for name, entry in entries:
        if name in targets and isinstance(entry, dict):
            if entry.get("success") is True and not entry.get("skipped"):
                out[name] = ("done", str(entry.get("url") or entry.get("post_url") or ""))
            else:
                out[name] = ("failed", str(entry.get("error") or entry.get("message") or "Upload-Post fail"))
    if result.get("success"):
        for name in targets:
            out.setdefault(name, ("done", ""))
        return out
    unconfirmed = any(k in error.lower() for k in ("unconfirmed", "could not be confirmed", "did not complete",
                                                     "without platform results",
                                                     "invalid platform results", "missing result",
                                                     "no platform results"))
    missing = [n for n in targets if n not in out]
    if unconfirmed or (entries and missing):
        for name in missing:
            out[name] = ("unclear", error or "Upload-Post ne nateeja nahi bataya")
        return out
    if out:
        return out
    raise NotSent(f"Upload-Post: {error or 'fail'}")


METHODS = {"youtube-api": youtube_api, "zernio": zernio, "upload-post": upload_post,
           "bundle-social": bundle_social, "postiz": postiz}


def configured_methods(app):
    order = [m for m in (app.get("auto_upload_order") or []) if m in METHODS]
    order += [m for m in ORDER if m not in order]
    return [m for m in order if toolhub.configured(f"upload:{m}", app)]


def run(app, video, meta, platforms, log=lambda tool, status, detail: None):
    """Publish to every platform using the first method that can, without ever posting one twice."""
    remaining = list(dict.fromkeys(platforms))
    done, unclear, reasons, links = [], [], {}, {}
    methods = configured_methods(app)
    # Resting methods (limit hit, bad key) go last instead of being dropped.
    methods.sort(key=lambda m: bool(toolhub.resting(f"upload:{m}")))
    if not methods:
        reasons = {p: "koi upload method set nahi hai (Settings mein key bharo)" for p in remaining}
    for method in methods:
        targets = [p for p in remaining if p in PLATFORMS[method]]
        if not targets:
            continue
        pid = f"upload:{method}"
        blocker = youtube_blocker(app, meta) if method == "youtube-api" else ""
        if blocker:
            log(pid, "skipped", blocker)
            for p in targets:
                reasons.setdefault(p, blocker)
            continue
        started = time.monotonic()
        outcome = {}
        for attempt in range(len(RETRY_WAITS) + 1):
            try:
                outcome = METHODS[method](app, video, meta, targets)
                break
            except NotSent as exc:
                outcome = {p: ("failed", str(exc)) for p in targets}
                if exc.kind in ("busy", "rate") and attempt < len(RETRY_WAITS):
                    log(pid, "retry", f"{exc} - {RETRY_WAITS[attempt]} second baad dobara")
                    time.sleep(RETRY_WAITS[attempt])
                    continue
                break
            except Unclear as exc:
                outcome = {p: ("unclear", str(exc)) for p in targets}
                break
            except Exception as exc:  # unknown crash: we cannot know what was sent
                outcome = {p: ("unclear", f"{method}: {type(exc).__name__}: {exc}") for p in targets}
                break
        ms = (time.monotonic() - started) * 1000
        published, problems = False, []
        for platform, (state, detail) in outcome.items():
            if platform not in remaining:
                continue
            if state == "done":
                done.append(platform)
                remaining.remove(platform)
                reasons.pop(platform, None)
                if detail:
                    links[platform] = detail
                log(pid, "ok", f"{platform} par upload ho gaya")
                published = True
            elif state == "unclear":
                unclear.append(platform)
                remaining.remove(platform)
                reasons[platform] = detail
                log(pid, "error", f"{platform}: {detail} (nateeja pata nahi, dobara nahi bheja)")
                problems.append((detail, "other"))  # an unclear answer does not make the method rest
            else:
                reasons[platform] = detail
                log(pid, "error", f"{platform}: {detail}")
                problems.append((detail, ""))
        if published:  # one upload request counts once, however many platforms it covered
            toolhub.record(pid, True, ms=ms)
        for detail, kind in problems[:1]:
            toolhub.record(pid, False, detail, ms=ms, kind=kind)
        if not remaining:
            break
    why = " | ".join(f"{p} reason: {reasons[p][:200]}" for p in remaining + unclear if p in reasons)
    result = {"success": not remaining and not unclear, "unclear": bool(unclear), "done": done, "links": links}
    if not result["success"]:
        parts = []
        if remaining:
            parts.append("Upload failed or skipped platforms: " + ", ".join(remaining))
        if unclear:
            parts.append("unclear: " + ", ".join(unclear))
        result["error"] = " | ".join(parts + [why])
    return result
