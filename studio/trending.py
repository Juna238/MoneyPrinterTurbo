"""Live trending topics from real public feeds, with source checks and honest scores.

Nothing here is invented: every number comes from a feed that answered just now. A source
that fails is shown as failed, and its topics are simply missing.
"""
import json
import math
import re
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from . import common

NEWS = "https://news.google.com/rss"
SOURCES = [
    ("trends_in", "Google Trends (India)", "India", "search", "https://trends.google.com/trending/rss?geo=IN"),
    ("trends_us", "Google Trends (USA)", "World", "search", "https://trends.google.com/trending/rss?geo=US"),
    ("news_hi", "Google News India (Hindi)", "India", "news", NEWS + "?hl=hi&gl=IN&ceid=IN:hi"),
    ("news_en", "Google News India (English)", "India", "news", NEWS + "?hl=en-IN&gl=IN&ceid=IN:en"),
    ("news_tech", "Google News Technology", "Tech", "news", NEWS + "/headlines/section/topic/TECHNOLOGY?hl=en-IN&gl=IN&ceid=IN:en"),
    ("news_world", "Google News World", "World", "news", NEWS + "/headlines/section/topic/WORLD?hl=en-IN&gl=IN&ceid=IN:en"),
    ("hn", "Hacker News front page", "Tech", "hn", "https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=25"),
]
SENSITIVE = re.compile(
    r"\b(murder|killed|dead|death|dies|rape|suicide|terror|attack|blast|shooting|massacre|riot|communal|"
    r"casualt|accident|crash|porn|nude)\b|हत्या|मौत|मर गया|रेप|बलात्कार|आत्महत्या|आतंक|हमला|धमाका|दंगा|सांप्रदायिक|हादसा",
    re.I)
RUMOUR = re.compile(r"\b(viral claim|rumou?r|fake|hoax|whatsapp forward|unverified|allegedly)\b|अफवाह|फर्जी|वायरल दावा", re.I)
CACHE = {"t": 0, "data": None}
VERIFY_CACHE = {}
LOCK = threading.Lock()
TTL = 300


def local(tag):
    return tag.split("}")[-1]


def parse_traffic(text):
    m = re.match(r"\s*([\d.,]+)\s*([KkMm]?)", text or "")
    if not m:
        return None
    try:
        n = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return int(n * {"": 1, "k": 1_000, "m": 1_000_000}[m.group(2).lower()])


def parse_date(text):
    try:
        d = parsedate_to_datetime(text)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def parse_rss(xml_bytes):
    """Return a list of dicts with title, link, pubDate, source, traffic and related news."""
    root = ET.fromstring(xml_bytes)
    out = []
    for item in root.iter("item"):
        rec = {"title": "", "link": "", "date": None, "source": "", "traffic": None, "news": []}
        for child in item:
            name = local(child.tag)
            text = (child.text or "").strip()
            if name == "title":
                rec["title"] = text
            elif name == "link":
                rec["link"] = text
            elif name == "pubDate":
                rec["date"] = parse_date(text)
            elif name == "source":
                rec["source"] = text
            elif name == "approx_traffic":
                rec["traffic"] = parse_traffic(text)
            elif name == "news_item":
                n = {local(c.tag): (c.text or "").strip() for c in child}
                if n.get("news_item_title"):
                    rec["news"].append({"title": n.get("news_item_title", ""), "url": n.get("news_item_url", ""),
                                        "source": n.get("news_item_source", "")})
        if rec["title"]:
            out.append(rec)
    return out


def split_headline(title):
    """Google News titles look like 'Headline - Publisher'."""
    if " - " in title:
        head, _, pub = title.rpartition(" - ")
        return head.strip(), pub.strip()
    return title.strip(), ""


def norm_tokens(text):
    words = re.findall(r"[\w\u0900-\u097F]{3,}", text.lower())
    return {re.sub(r"(ing|ed|es|s)$", "", w) if w.isascii() and len(w) > 4 else w for w in words}


def similar(a, b):
    """Same story? Either high word overlap, or a short title fully contained in a longer one."""
    ta, tb = norm_tokens(a), norm_tokens(b)
    if not ta or not tb:
        return False
    shared = len(ta & tb)
    return shared / len(ta | tb) >= 0.5 or (shared >= 2 and shared / min(len(ta), len(tb)) >= 0.8)


def fetch_source(src):
    key, label, region, kind, url = src
    try:
        headers = {}
        data = common.http_get(url, headers=headers, timeout=15)
        items = []
        if kind == "hn":
            for hit in json.loads(data).get("hits", []):
                if hit.get("title"):
                    items.append({"title": hit["title"], "link": hit.get("url") or
                                  f"https://news.ycombinator.com/item?id={hit.get('objectID')}",
                                  "date": parse_date(hit.get("created_at") and
                                                     datetime.fromisoformat(hit["created_at"].replace("Z", "+00:00"))
                                                     .strftime("%a, %d %b %Y %H:%M:%S +0000")),
                                  "source": "Hacker News", "traffic": None, "news": [],
                                  "points": hit.get("points") or 0, "comments": hit.get("num_comments") or 0})
        else:
            for rec in parse_rss(data)[:20]:
                if kind == "news":
                    rec["title"], pub = split_headline(rec["title"])
                    rec["source"] = rec["source"] or pub
                items.append(rec)
        return {"key": key, "label": label, "region": region, "kind": kind, "ok": True, "items": items, "error": ""}
    except Exception as exc:
        return {"key": key, "label": label, "region": region, "kind": kind, "ok": False, "items": [],
                "error": f"{type(exc).__name__}: {str(exc)[:120]}"}


def youtube_source():
    app, _ = common.app_config()
    key = app.get("youtube_api_key")
    if not key:
        return None
    base = {"key": "youtube", "label": "YouTube Most Popular (India)", "region": "India", "kind": "youtube"}
    try:
        url = ("https://www.googleapis.com/youtube/v3/videos?part=snippet,statistics&chart=mostPopular"
               "&regionCode=IN&maxResults=15")
        data = json.loads(common.http_get(url, headers={"x-goog-api-key": key}, timeout=15))
        items = []
        for v in data.get("items", []):
            st = v.get("statistics", {})
            items.append({"title": v["snippet"]["title"], "link": "https://www.youtube.com/watch?v=" + v["id"],
                          "date": None, "source": v["snippet"].get("channelTitle", "YouTube"), "traffic": None,
                          "news": [], "views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0))})
        return {**base, "ok": True, "items": items, "error": ""}
    except Exception as exc:
        return {**base, "ok": False, "items": [], "error": f"{type(exc).__name__}: {str(exc)[:120]}"}


def hours_old(date):
    if not date:
        return None
    return max(0.0, (datetime.now(timezone.utc) - date).total_seconds() / 3600)


def merge(results):
    """Group the same story from different feeds. Seeing it in several feeds is a real signal."""
    groups = []
    for res in results:
        for it in res["items"]:
            it = dict(it, feed=res["label"], region=res["region"], kind=res["kind"])
            for g in groups:
                if similar(g["title"], it["title"]):
                    g["feeds"].add(res["label"])
                    g["regions"].add(res["region"])
                    g["traffic"] = max(g["traffic"] or 0, it.get("traffic") or 0) or None
                    g["points"] = max(g.get("points", 0), it.get("points", 0))
                    g["comments"] = max(g.get("comments", 0), it.get("comments", 0))
                    g["views"] = max(g.get("views", 0), it.get("views", 0))
                    g["news"] += it["news"]
                    if it.get("link") and not g["link"]:
                        g["link"] = it["link"]
                    if it.get("source"):
                        g["publishers"].add(it["source"])
                    if it.get("date") and (not g["date"] or it["date"] > g["date"]):
                        g["date"] = it["date"]
                    break
            else:
                groups.append({"title": it["title"], "link": it.get("link", ""), "date": it.get("date"),
                               "traffic": it.get("traffic"), "points": it.get("points", 0),
                               "comments": it.get("comments", 0), "views": it.get("views", 0),
                               "feeds": {res["label"]}, "regions": {res["region"]}, "kinds": {res["kind"]},
                               "publishers": {it["source"]} if it.get("source") else set(),
                               "news": list(it["news"]), "language": "hi" if re.search(r"[\u0900-\u097F]", it["title"]) else "en"})
    for g in groups:
        g.setdefault("kinds", set())
        for n in g["news"]:
            if n.get("source"):
                g["publishers"].add(n["source"])
    return groups


def score(g, checked=None):
    """Scores from visible signals only. Each part is shown so nothing is hidden."""
    parts = {}
    # Popularity: search traffic, Hacker News points, YouTube views, or how many feeds carry it.
    if g.get("traffic"):
        pop = min(100, max(10, (math.log10(g["traffic"]) - 2) * 25))
        parts["popularity_basis"] = f"about {g['traffic']:,}+ searches (Google Trends)"
    elif g.get("views"):
        pop = min(100, max(10, (math.log10(g["views"]) - 3) * 22))
        parts["popularity_basis"] = f"{g['views']:,} YouTube views"
    elif g.get("points"):
        pop = min(100, 20 + math.log10(g["points"] + 1) * 30)
        parts["popularity_basis"] = f"{g['points']} points, {g['comments']} comments (Hacker News)"
    else:
        pop = 25 + 20 * (len(g["feeds"]) - 1)
        parts["popularity_basis"] = f"seen in {len(g['feeds'])} feed(s)"
    publishers = checked["publishers"] if checked else len(g["publishers"])
    cover = min(100, publishers * 20) if (checked or g["publishers"]) else 0
    hrs = hours_old(g["date"])
    fresh = 40 if hrs is None else 100 if hrs < 6 else 80 if hrs < 24 else 50 if hrs < 48 else 20
    sensitive = bool(SENSITIVE.search(g["title"]))
    suit = 20 if sensitive else 90
    total = round(0.35 * pop + 0.30 * cover + 0.20 * fresh + 0.15 * suit)
    growth = "Rising: in several feeds" if len(g["feeds"]) >= 3 else None
    risk = ("Higher" if (RUMOUR.search(g["title"]) or publishers <= 1) and not g["traffic"] else
            "Medium" if publishers <= 2 else "Lower")
    return {"total": total, "popularity": round(pop), "coverage": round(cover), "freshness": round(fresh),
            "suitability": suit, "sensitive": sensitive, "growth": growth, "misinfo_risk": risk,
            "basis": parts["popularity_basis"], "publishers": publishers}


def to_json(g, checked=None):
    s = score(g, checked)
    return {"title": g["title"], "link": g["link"], "language": g["language"],
            "published": g["date"].astimezone().strftime("%Y-%m-%d %H:%M") if g["date"] else "",
            "hours_old": None if hours_old(g["date"]) is None else round(hours_old(g["date"]), 1),
            "traffic": g["traffic"], "points": g.get("points", 0), "comments": g.get("comments", 0),
            "views": g.get("views", 0),
            "feeds": sorted(g["feeds"]), "regions": sorted(g["regions"]),
            "publishers": sorted(g["publishers"])[:8], "news": g["news"][:4], "score": s,
            "checked": checked}


def verify_topic(title, lang="en"):
    """Search Google News for the topic and count how many different publishers cover it."""
    key = (title, lang)
    with LOCK:
        hit = VERIFY_CACHE.get(key)
        if hit and time.time() - hit["t"] < 900:
            return hit["data"]
    hl, ceid = ("hi", "IN:hi") if lang == "hi" else ("en-IN", "IN:en")
    url = f"{NEWS}/search?q={urllib.parse.quote(title)}&hl={hl}&gl=IN&ceid={ceid}"
    try:
        recs = parse_rss(common.http_get(url, timeout=15))[:12]
        pubs, headlines = set(), []
        for r in recs:
            head, pub = split_headline(r["title"])
            pub = r["source"] or pub
            if pub:
                pubs.add(pub)
            headlines.append({"title": head, "source": pub, "url": r["link"],
                              "published": r["date"].astimezone().strftime("%Y-%m-%d %H:%M") if r["date"] else ""})
        data = {"ok": True, "publishers": len(pubs), "headlines": headlines[:8], "error": ""}
    except Exception as exc:
        data = {"ok": False, "publishers": 0, "headlines": [], "error": f"{type(exc).__name__}: {str(exc)[:120]}"}
    with LOCK:
        VERIFY_CACHE[(title, lang)] = {"t": time.time(), "data": data}
    return data


def get_trending(params):
    force = params.get("refresh") == "1"
    with LOCK:
        if not force and CACHE["data"] and time.time() - CACHE["t"] < TTL:
            return CACHE["data"]
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(fetch_source, s) for s in SOURCES]
        yt = pool.submit(youtube_source)
        results = [f.result() for f in futures]
        ytr = yt.result()
    if ytr:
        results.append(ytr)
    groups = merge([r for r in results if r["ok"]])
    groups.sort(key=lambda g: score(g)["total"], reverse=True)
    top = groups[:40]
    # Check the best candidates against Google News search (real publisher counts).
    with ThreadPoolExecutor(max_workers=6) as pool:
        checks = list(pool.map(lambda g: verify_topic(g["title"], g["language"]), top[:10]))
    items = [to_json(g, checks[i] if i < len(checks) and checks[i]["ok"] else None) for i, g in enumerate(top)]
    items.sort(key=lambda x: x["score"]["total"], reverse=True)
    data = {"updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "items": items,
            "sources": [{"label": r["label"], "ok": r["ok"], "count": len(r["items"]), "error": r["error"]} for r in results],
            "note": ("Scores are estimates built from the live signals listed on each topic. "
                     "They are not predictions. Check facts before you publish."),
            "youtube_key": bool(ytr)}
    with LOCK:
        CACHE.update(t=time.time(), data=data)
    return data


def verify(params):
    title = common.clean_line(params.get("q"), 160)
    if not title:
        return {"ok": False, "error": "Topic khali hai."}
    return verify_topic(title, "hi" if re.search(r"[\u0900-\u097F]", title) else "en")


def use_topic(data):
    title = common.clean_line(data.get("title"), 90)
    if len(title) < 3:
        return {"ok": False, "error": "Topic bahut chhota hai."}
    file = common.path("topics.txt")
    try:
        with open(file, encoding="utf-8-sig") as f:
            lines = [t.strip() for t in f.read().splitlines() if t.strip()]
    except OSError:
        lines = []
    lines = [title] + [t for t in lines if t != title]
    with open(file, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return {"ok": True, "count": len(lines)}


def pick_best(_data=None):
    """Let the script AI choose one safe trend and turn it into a lasting (not news) topic, then put it first."""
    import auto

    items = [i for i in get_trending({})["items"]
             if not i["score"]["sensitive"] and i["score"]["misinfo_risk"] != "Higher"]
    items.sort(key=lambda i: (i["score"]["suitability"], i["score"]["total"]), reverse=True)
    if not items:
        return {"ok": False, "error": "Abhi koi surakshit trending topic nahi mila."}
    listed = "\n".join(f"{n}. {i['title']}" for n, i in enumerate(items[:15], 1))
    used = "\n".join(auto.used_topics()[-30:]) or "-"
    prompt = (
        "You pick topics for a Hindi YouTube Shorts channel about technology and useful knowledge. From the "
        "trending headlines below choose the ONE that can become an educational video that stays true over time. "
        "Skip politics, crime, deaths, religion, celebrities and unconfirmed claims. Do not state any news fact.\n"
        f"Headlines:\n{listed}\n\nAlready used topics:\n{used}\n\n"
        'Reply with only JSON: {"index": headline number, "topic": "the video topic in Hindi, under 80 characters"} '
        'or {"index": 0} if none is suitable.')
    try:
        reply = auto.llm_text(prompt)
        data = json.loads(reply[reply.find("{"):reply.rfind("}") + 1])
        number = int(data.get("index", 0))
        topic = common.clean_line(data.get("topic"), 80)
    except Exception as exc:
        return {"ok": False, "error": f"AI se topic nahi chun paya ({type(exc).__name__}). Gemini key aur internet check karo."}
    if not 1 <= number <= len(items[:15]) or len(topic) < 8 or SENSITIVE.search(topic) or topic in auto.used_topics():
        return {"ok": False, "error": "Is waqt koi trend video ke layak nahi mila."}
    use_topic({"title": topic})
    return {"ok": True, "topic": topic, "trend": items[number - 1]["title"]}


def auto_setting(data):
    app, config = common.app_config()
    if "on" in data:
        app["auto_trending"] = bool(data.get("on"))
        config.save_config()
    return {"ok": True, "on": bool(app.get("auto_trending"))}


def brief(data):
    """Short research note from the real headlines only (needs the Gemini key)."""
    app, _ = common.app_config()
    key = app.get("gemini_api_key")
    if not key:
        return {"ok": False, "error": "Gemini key Settings mein daalo."}
    title = common.clean_line(data.get("title"), 160)
    heads = [common.clean_line(h, 200) for h in (data.get("headlines") or [])[:8]]
    if not heads:
        return {"ok": False, "error": "Pehle 'Sources check karo' dabao, taaki asli headlines mil sakein."}
    model = app.get("gemini_model_name") or "gemini-3.5-flash"
    prompt = (
        "You help a Hindi YouTube Shorts creator. Use ONLY the headlines below. Do not add any fact, number, "
        "date, name or quote that is not in them. If the headlines disagree or are thin, say so.\n"
        f"Topic: {title}\nHeadlines:\n" + "\n".join(f"- {h}" for h in heads) +
        "\n\nAnswer in simple Hinglish with exactly these parts:\n"
        "1) Kya hua (2 lines, only from headlines)\n2) Video angle (1 line)\n"
        "3) Hindi video title (max 70 characters)\n4) Savdhani (risk or doubt, 1 line)")
    try:
        body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
        import urllib.request
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", data=body,
            headers={"Content-Type": "application/json", "x-goog-api-key": key, "User-Agent": common.UA})
        with urllib.request.urlopen(req, timeout=40) as resp:
            out = json.loads(resp.read())
        text = out["candidates"][0]["content"]["parts"][0]["text"]
        return {"ok": True, "text": text.strip()[:1500]}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}


GET = {"/api/trending": get_trending, "/api/trending/verify": verify,
       "/api/trending/setting": lambda _params: auto_setting({})}
POST = {"/api/trending/use": use_topic, "/api/trending/brief": brief, "/api/trending/auto": pick_best,
        "/api/trending/setting": auto_setting}
