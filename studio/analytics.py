"""Channel analytics from the official Upload-Post analytics and history APIs.

Upload-Post reads the numbers from YouTube / Instagram / TikTok for the accounts you connected,
so no extra login is needed. Nothing is invented: a platform that does not answer is shown as
"not available" with the reason it gave.
"""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import common

BASE = "https://api.upload-post.com/api"
CACHE = {}
TTL = 60
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}")
NICE = {"followers": "Followers", "subscribers": "Subscribers", "views": "Views", "reach": "Reach",
        "impressions": "Impressions", "profileViews": "Profile views", "likes": "Likes", "comments": "Comments",
        "shares": "Shares", "saves": "Saves", "watch_time_minutes": "Watch time (minutes)",
        "average_view_duration_seconds": "Avg. view duration (sec)", "engagement": "Engagement"}


def creds():
    app, _ = common.app_config()
    return app.get("upload_post_api_key") or "", app.get("upload_post_username") or ""


def call(path, params=None):
    key, _ = creds()
    if not key:
        raise ValueError("Upload-Post API key Settings mein daalo.")
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    ck = url
    hit = CACHE.get(ck)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    req = urllib.request.Request(url, headers={"Authorization": f"Apikey {key}", "User-Agent": common.UA})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        body = exc.read()[:300].decode("utf-8", "replace")
        raise ValueError(f"HTTP {exc.code}: {body}")
    CACHE[ck] = (time.time(), data)
    return data


def flatten(obj):
    """Scalar numbers become tiles; *_timeseries lists become small charts; the rest is skipped."""
    tiles, series = [], []
    if not isinstance(obj, dict):
        return tiles, series
    for k, v in obj.items():
        if isinstance(v, bool) or v is None:
            continue
        if isinstance(v, (int, float)):
            tiles.append({"key": k, "label": NICE.get(k, k.replace("_", " ").capitalize()), "value": v})
        elif isinstance(v, list) and "series" in k.lower() and v:
            vals, dates = [], []
            for p in v:
                if isinstance(p, (int, float)):
                    vals.append(p)
                    dates.append("")
                elif isinstance(p, dict):
                    nums = [x for x in p.values() if isinstance(x, (int, float)) and not isinstance(x, bool)]
                    if nums:
                        vals.append(nums[-1])
                        day = p.get("date")
                        dates.append(day[:10] if isinstance(day, str) and DAY.match(day) else "")
            if len(vals) > 1:
                item = {"key": k, "label": k.replace("_", " ").capitalize(), "values": vals[-60:]}
                if all(dates):  # the chart only gets date labels when every point really has a date
                    item["dates"] = dates[-60:]
                series.append(item)
    return tiles, series


def overview(params):
    key, profile = creds()
    if not key or not profile:
        return {"ok": False, "error": "Settings mein Upload-Post API key aur profile naam daalo."}
    app, _ = common.app_config()
    wanted = params.get("platforms") or ",".join(app.get("auto_platforms") or ["youtube", "instagram"])
    out = []
    for platform in [p for p in wanted.split(",") if p]:
        try:
            data = call(f"/analytics/{urllib.parse.quote(profile)}", {"platforms": platform})
            block = data.get(platform, data) if isinstance(data, dict) else {}
            if isinstance(block, dict) and block.get("error"):
                out.append({"platform": platform, "ok": False, "error": str(block.get("error"))[:240]})
                continue
            tiles, series = flatten(block)
            metric = block.get("metric_type") if isinstance(block, dict) else ""  # "reach" or "views"
            out.append({"platform": platform, "ok": True, "tiles": tiles, "series": series,
                        "metric": str(metric or "")[:20], "empty": not tiles and not series})
        except ValueError as exc:
            out.append({"platform": platform, "ok": False, "error": str(exc)[:240]})
        except Exception as exc:
            out.append({"platform": platform, "ok": False, "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
    return {"ok": True, "profile": profile, "platforms": out, "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
            "note": "Numbers Upload-Post ke through YouTube/Instagram se aate hain. Platform kabhi kabhi der se update karte hain."}


def history(params):
    key, profile = creds()
    if not key:
        return {"ok": False, "error": "Upload-Post API key Settings mein daalo."}
    try:
        data = call("/uploadposts/history", {"limit": 20, "page": 1, **({"profile_username": profile} if profile else {})})
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    rows = []
    for it in data.get("history", []):
        rows.append({"time": str(it.get("upload_timestamp", ""))[:19].replace("T", " "), "platform": it.get("platform"),
                     "success": bool(it.get("success")), "url": it.get("post_url") or "",
                     "title": it.get("post_title") or it.get("post_caption") or "",
                     "error": str(it.get("error_message") or "")[:240], "request_id": it.get("request_id") or ""})
    return {"ok": True, "rows": rows, "in_progress": len(data.get("in_progress") or []), "total": data.get("total", len(rows))}


def post(params):
    rid = "".join(c for c in str(params.get("request_id", "")) if c.isalnum() or c in "-_")
    if not rid:
        return {"ok": False, "error": "request id nahi mili"}
    try:
        data = call(f"/uploadposts/post-analytics/{rid}", {"platform": params["platform"]} if params.get("platform") else None)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    tiles, _ = flatten(data if isinstance(data, dict) else {})
    if isinstance(data, dict):
        for v in data.values():
            if isinstance(v, dict):
                t, _ = flatten(v)
                tiles += [x for x in t if x["key"] not in {y["key"] for y in tiles}]
    return {"ok": True, "tiles": tiles}


GET = {"/api/analytics": overview, "/api/analytics/history": history, "/api/analytics/post": post}
POST = {}
