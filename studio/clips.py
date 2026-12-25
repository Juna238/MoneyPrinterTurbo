"""Clip Finder: search free stock clips (Pixabay), match them to script sentences, pick, preview.

Pixabay terms followed: results are cached for 24 hours, clips are stored on this PC (not hot-linked
for the video run), and the page says the clips come from Pixabay. Licence: Pixabay Content License.
"""
import hashlib
import json
import os
import re
import time
import urllib.parse

from . import common

API = "https://pixabay.com/api/videos/"
LICENSE = "Pixabay Content License (free, commercial use allowed, no credit needed)"
CACHE_HOURS = 24
STOP = set("a an the and or of to in on for with from by at is are was were be this that it as how why what "
           "your you my our their its into about video clip shot footage".split())


def keys():
    app, _ = common.app_config()
    raw = app.get("pixabay_api_keys") or []
    raw = raw if isinstance(raw, list) else [raw]
    return [str(k).strip() for k in raw if str(k or "").strip()]


def cache_file():
    os.makedirs(common.path("state"), exist_ok=True)
    return "state/clip_cache.json"


def tokens(text):
    return {w for w in re.findall(r"[a-z0-9]+", str(text).lower()) if w not in STOP and len(w) > 2}


def normalize(hit, query_tokens):
    vids = hit.get("videos") or {}
    tiny, small, medium, large = (vids.get(k) or {} for k in ("tiny", "small", "medium", "large"))
    best = medium if medium.get("url") else small if small.get("url") else tiny
    w, h = best.get("width") or 0, best.get("height") or 0
    tags = [t.strip() for t in str(hit.get("tags", "")).split(",") if t.strip()]
    overlap = len(query_tokens & tokens(" ".join(tags)))
    return {
        "id": hit.get("id"), "tags": tags, "duration": hit.get("duration") or 0, "user": hit.get("user", ""),
        "page": hit.get("pageURL", ""), "thumb": (small.get("thumbnail") or tiny.get("thumbnail") or ""),
        "preview": (small.get("url") or tiny.get("url") or best.get("url") or ""),
        "download": best.get("url", ""), "width": w, "height": h,
        "quality": ("Full HD" if w >= 1900 else "HD" if w >= 1200 else "SD") + f" {w}x{h}",
        "orientation": "vertical" if h > w else "landscape",
        "size_mb": round((best.get("size") or 0) / 1048576, 1),
        "license": LICENSE, "source": "Pixabay",
        "match": overlap, "match_total": len(query_tokens),
    }


def raw_search(query, page=1, per_page=12, api=API, extra=None):
    """One Pixabay search (videos, or photos with api=...), cached for 24 hours. Raises with a readable message."""
    ks = keys()
    if not ks:
        raise ValueError("Pixabay key Settings mein daalo (free hai).")
    cache = common.load_json(cache_file(), {})
    now = time.time()
    cache = {k: v for k, v in cache.items() if now - v["t"] < CACHE_HOURS * 3600}
    kind = {"video_type": "film"} if api == API else dict(extra or {})
    mark = "" if api == API else f"|{api}|{sorted(kind.items())}"
    ck = hashlib.sha1(f"{query}|{page}|{per_page}{mark}".encode()).hexdigest()
    if ck in cache:
        return cache[ck]["data"]
    last = None
    for key in ks:
        url = api + "?" + urllib.parse.urlencode({"key": key, "q": query[:100], "per_page": per_page, "page": page,
                                                  "safesearch": "true", **kind})
        try:
            data = json.loads(common.http_get(url, timeout=20))
            cache[ck] = {"t": now, "data": data}
            common.save_json(cache_file(), cache)
            return data
        except Exception as exc:
            last = exc
            if "429" in str(exc):
                raise ValueError("Pixabay ki limit (100 search/minute) poori ho gayi. Ek minute ruk kar try karo.")
            continue
    raise ValueError(f"Pixabay search nahi hui: {type(last).__name__}: {str(last)[:120]}")


def search(params):
    query = common.clean_line(params.get("q"), 100)
    if len(query) < 2:
        return {"ok": False, "error": "Kuch likho jo dhundna hai (English mein behtar milta hai)."}
    try:
        page = max(1, int(params.get("page") or 1))
        data = raw_search(query, page)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    qt = tokens(query)
    hits = [normalize(h, qt) for h in data.get("hits", [])]
    mark_quality(hits, picked_ids())
    return {"ok": True, "query": query, "total": data.get("totalHits", 0), "hits": hits, "page": page}


def mark_quality(hits, taken=()):
    """Flag clips that probably do not fit: no tag overlap, already picked, or a near-copy of another."""
    seen = []
    for h in hits:
        flags = []
        if h["match_total"] and h["match"] == 0:
            flags.append("Topic se match kam (tags mein query nahi)")
        if h["id"] in taken:
            flags.append("Pehle se chuni hui")
        tagset = set(h["tags"])
        for other in seen:
            union = tagset | other["tags"]
            if union and len(tagset & other["tags"]) / len(union) > 0.8 and abs(other["dur"] - h["duration"]) <= 2:
                flags.append("Doosri clip jaisi lagti hai (repeat)")
                break
        seen.append({"tags": tagset, "dur": h["duration"]})
        if h["duration"] and h["duration"] < 3:
            flags.append("Bahut chhoti clip")
        if h["orientation"] == "landscape":
            flags.append("Landscape: Shorts mein side se katti hai")
        h["flags"] = flags
        h["relevance"] = round(100 * h["match"] / h["match_total"]) if h["match_total"] else None


def sentences(script):
    parts = re.split(r"(?<=[।.!?])\s+|\n+", str(script).strip())
    return [p.strip() for p in parts if len(p.strip()) > 8][:10]


def english_terms(topic, parts):
    """Turn each sentence into a short English stock-video search phrase (needs the Gemini key).
    Without it, only English words already in the sentence are used."""
    app, _ = common.app_config()
    key = app.get("gemini_api_key")
    fallback = []
    for p in parts:
        words = [w for w in re.findall(r"[A-Za-z]{3,}", p) if w.lower() not in STOP]
        fallback.append(" ".join(words[:3]) or topic)
    if not key:
        return fallback, "Gemini key nahi: sirf sentence ke English shabd use hue."
    model = app.get("gemini_model_name") or "gemini-3.5-flash"
    prompt = ("For each numbered sentence of a short video script, give ONE short English search phrase (2-3 words) "
              "for stock footage that visually fits it. Output ONLY a JSON array of strings, same order.\n"
              f"Video topic: {topic}\n" + "\n".join(f"{i+1}. {p}" for i, p in enumerate(parts)))
    try:
        import urllib.request
        body = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                           "generationConfig": {"responseMimeType": "application/json"}}).encode()
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", data=body,
            headers={"Content-Type": "application/json", "x-goog-api-key": key, "User-Agent": common.UA})
        with urllib.request.urlopen(req, timeout=40) as resp:
            out = json.loads(resp.read())
        arr = json.loads(out["candidates"][0]["content"]["parts"][0]["text"])
        arr = [common.clean_line(x, 60) for x in arr][:len(parts)]
        while len(arr) < len(parts):
            arr.append(fallback[len(arr)])
        return arr, ""
    except Exception as exc:
        return fallback, f"AI se search words nahi bane ({type(exc).__name__}); sentence ke English shabd use hue."


def plan(data):
    """Match clips to each script sentence and pre-pick the best distinct one for each."""
    topic = common.clean_line(data.get("topic"), 120)
    script = str(data.get("script") or "")
    parts = sentences(script)
    if not parts:
        return {"ok": False, "error": "Script chahiye (kam se kam ek poora vakya)."}
    terms, note = english_terms(topic, parts)
    used, rows = set(picked_ids()), []
    for sentence, term in zip(parts, terms):
        try:
            res = raw_search(term, 1, 8)
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "rows": rows}
        qt = tokens(term)
        hits = [normalize(h, qt) for h in res.get("hits", [])]
        mark_quality(hits, used)
        pick = next((h for h in hits if not h["flags"] or h["flags"] == ["Landscape: Shorts mein side se katti hai"]
                     and h["id"] not in used), None) or next((h for h in hits if h["id"] not in used), None)
        if pick:
            used.add(pick["id"])
        rows.append({"sentence": sentence, "term": term, "hits": hits, "pick": pick["id"] if pick else None})
        time.sleep(0.15)
    return {"ok": True, "rows": rows, "note": note}


def picks_data():
    return common.load_json("clip_picks.json", {"files": [], "items": [], "mode": "once", "enabled": False})


def picked_ids():
    return [i.get("id") for i in picks_data().get("items", [])]


def download(data):
    """Save one clip to this PC (clips run from local files so they never vanish mid-video)."""
    url = str(data.get("url", ""))
    cid = re.sub(r"\D", "", str(data.get("id", "")))
    host = urllib.parse.urlparse(url)
    if host.scheme != "https" or host.hostname != "cdn.pixabay.com" or not cid:
        return {"ok": False, "error": "Sirf Pixabay ki clips download hoti hain."}
    folder = common.path("storage", "clips")
    os.makedirs(folder, exist_ok=True)
    file = os.path.join(folder, f"pixabay-{cid}.mp4")
    if not (os.path.isfile(file) and os.path.getsize(file) > 10_000):
        try:
            blob = common.http_get(url, timeout=90, max_bytes=120_000_000)
        except Exception as exc:
            return {"ok": False, "error": f"Clip download nahi hui: {type(exc).__name__}: {str(exc)[:100]}"}
        if len(blob) < 10_000:
            return {"ok": False, "error": "Clip file adhoori mili."}
        with open(file + ".part", "wb") as f:
            f.write(blob)
        os.replace(file + ".part", file)
    return {"ok": True, "file": file}


def save(data):
    """Store the chosen clips (in order) for the next video(s)."""
    items = []
    for it in data.get("items", [])[:20]:
        file = common.path("storage", "clips", f"pixabay-{re.sub(r'[^0-9]', '', str(it.get('id', '')))}.mp4")
        if os.path.isfile(file):
            items.append({"id": it.get("id"), "file": file, "tags": it.get("tags", [])[:6], "duration": it.get("duration"),
                          "page": it.get("page", ""), "user": it.get("user", ""), "license": LICENSE})
    mode = data.get("mode") if data.get("mode") in ("once", "always") else "once"
    store = {"items": items, "files": [i["file"] for i in items], "mode": mode, "enabled": bool(items and data.get("enabled", True))}
    common.save_json("clip_picks.json", store)
    app, config = common.app_config()
    if "match_script" in data:
        app["auto_match_script"] = bool(data["match_script"])
        config.save_config()
    return {"ok": True, "count": len(items)}


def current(_params):
    app, _ = common.app_config()
    d = picks_data()
    return {"items": d.get("items", []), "mode": d.get("mode", "once"), "enabled": d.get("enabled", False),
            "match_script": bool(app.get("auto_match_script")), "has_key": bool(keys()),
            "script": _latest_script(), "topic": _first_topic()}


def _latest_script():
    from . import voices
    return voices.latest_script()


def _first_topic():
    try:
        with open(common.path("topics.txt"), encoding="utf-8-sig") as f:
            for line in f:
                if line.strip():
                    return line.strip()
    except OSError:
        pass
    return ""


def clear(_data):
    common.save_json("clip_picks.json", {"items": [], "files": [], "mode": "once", "enabled": False})
    return {"ok": True}


GET = {"/api/clips/search": search, "/api/clips": current}
POST = {"/api/clips/plan": plan, "/api/clips/download": download, "/api/clips/save": save, "/api/clips/clear": clear}
