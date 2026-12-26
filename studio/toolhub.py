"""Central tool manager: which provider is set up, how much it was used, and whether it is resting.

Nothing here invents numbers. "used" is counted on this install, "remaining" is only filled when the
service itself sent it, and limits are the published free-tier limits (they can change).
A provider that hit a limit or rejected a key rests for a while, so the next one is used first.
"""
import json
import os
import re
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_FILE = os.path.join(ROOT, "state", "toolhub.json")
# how long a provider rests after each kind of failure
REST_MINUTES = {"quota": 360, "rate": 10, "auth": 60, "busy": 3}

# (id, name, cost, config fields it needs, published free limit, period, note)
# cost: free = no key or no paid plan needed, free-tier = free up to a limit, local = runs on your machine,
#       paid = costs money and is therefore never chosen automatically.
CATEGORIES = [
    ("trends", "1. Trending topic research", "Trending page sab sources ko ek saath padhta hai; koi ek band ho to baaki chalte hain.", [
        ("trends:google-trends", "Google Trends RSS", "free", [], 0, "", ""),
        ("trends:google-news", "Google News RSS", "free", [], 0, "", ""),
        ("trends:hackernews", "Hacker News (Algolia API)", "free", [], 0, "", ""),
        ("trends:youtube", "YouTube Data API mostPopular", "free-tier", ["youtube_api_key"], 10000, "day", "units"),
        ("trends:own-list", "Aapki apni topic list", "free", [], 0, "", ""),
    ]),
    ("topics", "2. Topic selection", "Pehle aapki list; khali ho to Script AI ki chain se naye topics.", [
        ("topics:list", "topics.txt (agla topic)", "free", [], 0, "", ""),
        ("topics:ai", "Script AI chain (neeche wale 6)", "free-tier", [], 0, "", ""),
    ]),
    ("llm", "3. Script writing (AI)", "Upar se neeche: limit ya error par agla apne aap.", [
        ("llm:gemini-3.5-flash", "Gemini 3.5 Flash", "free-tier", ["gemini_api_key"], 0, "", ""),
        ("llm:gemini-3.1-flash-lite", "Gemini 3.1 Flash Lite", "free-tier", ["gemini_api_key"], 0, "", ""),
        ("llm:groq", "Groq", "free-tier", ["groq_api_key"], 0, "", ""),
        ("llm:openrouter", "OpenRouter (free models)", "free-tier", ["openrouter_api_key"], 50, "day", ""),
        ("llm:cloudflare", "Cloudflare Workers AI (sirf Shorts)", "free-tier",
         ["cloudflare_api_key", "cloudflare_account_id"], 10000, "day", "neurons"),
        ("llm:pollinations", "Pollinations AI", "free-tier", ["pollinations_api_key"], 0, "", ""),
    ]),
    ("voice", "4. AI voice", "Chuni hui awaaz pehle; fail hone par agli.", [
        ("voice:edge", "Edge TTS (Madhur / Swara)", "free", [], 0, "", ""),
        ("voice:gemini", "Gemini speech", "free-tier", ["gemini_api_key"], 0, "", ""),
        ("voice:azure", "Azure Speech", "free-tier", ["azure.speech_key", "azure.speech_region"], 500000, "month", "characters"),
        ("voice:elevenlabs", "ElevenLabs (free plan commercial use ke liye nahi)", "free-tier",
         ["elevenlabs.api_key", "auto_elevenlabs_voice_id"], 10000, "month", "credits"),
    ]),
    ("music", "5. Background music", "AI music APIs paid hain, isliye apne aap aapke gaane ya app ka apna music lagta hai.", [
        ("music:builtin", "App ka apna halka music", "local", [], 0, "", ""),
        ("music:own", "Aapke apne gaane (storage/bgm)", "local", [], 0, "", ""),
        ("music:none", "Bina music (aakhri backup)", "local", [], 0, "", ""),
        ("music:elevenlabs", "ElevenLabs Music", "paid", ["elevenlabs.api_key"], 0, "", ""),
        ("music:sonilo", "Sonilo", "paid", ["sonilo_api_key"], 0, "", ""),
    ]),
    ("videogen", "6. Video generation", "AI video banane wale APIs paid hain; free video stock clips se banti hai.", [
        ("videogen:stock", "Stock clips jod kar (free)", "local", [], 0, "", ""),
        ("videogen:picks", "Clip Finder ki chuni clips", "local", [], 0, "", ""),
        ("videogen:ofox", "OFox AI video", "paid", ["ofox_api_key"], 0, "", ""),
        ("videogen:muapi", "MuAPI AI video", "paid", ["muapi_api_key"], 0, "", ""),
        ("videogen:seedance", "Volcengine Seedance", "paid", ["volcengine_seedance_api_key"], 0, "", ""),
    ]),
    ("clips", "7. Stock footage", "Pehla source fail ho to agla.", [
        ("clips:pixabay", "Pixabay", "free-tier", ["pixabay_api_keys"], 0, "", ""),
        ("clips:pexels", "Pexels", "free-tier", ["pexels_api_keys"], 20000, "month", ""),
        ("clips:coverr", "Coverr", "free-tier", ["coverr_api_keys"], 0, "", ""),
        ("clips:picks", "Aapki apni / Clip Finder clips", "local", [], 0, "", ""),
    ]),
    ("images", "8. Image generation", "Abhi video banane mein AI images use nahi hoti, isliye koi jodi nahi gayi.", [
        ("images:frame", "Video ka frame (thumbnail ke liye)", "local", [], 0, "", ""),
    ]),
    ("editing", "9. Video editing", "Aapke computer / GitHub cloud par chalta hai, koi online limit nahi.", [
        ("editing:ffmpeg", "FFmpeg", "local", [], 0, "", ""),
        ("editing:moviepy", "MoviePy", "local", [], 0, "", ""),
        ("editing:studio", "Studio Editor (haath se)", "local", [], 0, "", ""),
    ]),
    ("subtitles", "10. Subtitles", "Voice ke timing se; captions na lag paye to bina captions video.", [
        ("subtitles:tts", "Voice ke timing (Edge)", "free", [], 0, "", ""),
        ("subtitles:whisper", "Whisper (local model, haath se chuno)", "local", [], 0, "", ""),
        ("subtitles:none", "Bina captions (aakhri backup)", "local", [], 0, "", ""),
    ]),
    ("thumbnail", "11. Thumbnail", "Fail ho to bhi video ruk-ti nahi.", [
        ("thumbnail:frame", "Frame + headline (1.5s)", "local", [], 0, "", ""),
        ("thumbnail:first", "Pehla frame + headline", "local", [], 0, "", ""),
        ("thumbnail:platform", "Platform ka apna thumbnail", "free", [], 0, "", ""),
    ]),
    ("render", "12. Rendering", "PC ya GitHub Actions cloud (PC band ho tab bhi).", [
        ("render:pc", "Aapka PC (FFmpeg)", "local", [], 0, "", ""),
        ("render:cloud", "GitHub Actions (phone se)", "free-tier", [], 0, "", ""),
    ]),
    ("upload", "13. Upload", "Ek method ki limit khatam ho to agla. Nateeja pata na ho to dobara nahi bhejta.", [
        ("upload:youtube-api", "YouTube Data API (sirf YouTube)", "free-tier",
         ["youtube_client_id", "youtube_client_secret", "youtube_refresh_token"], 100, "day",
         "Google audit ke bina sirf Private"),
        ("upload:zernio", "Zernio (YouTube + Instagram)", "free-tier", ["zernio_api_key"], 0, "", "2 accounts free"),
        ("upload:upload-post", "Upload-Post (YouTube + Instagram)", "free-tier",
         ["upload_post_api_key", "upload_post_username"], 10, "month", ""),
        ("upload:bundle-social", "bundle.social (YouTube + Instagram)", "free-tier", ["bundle_social_api_key"], 20,
         "month", ""),
        ("upload:postiz", "Postiz (YouTube; paid ya khud host)", "free-tier", ["postiz_api_key"], 0, "", ""),
        ("upload:manual-pack", "Haath se upload (video + title file)", "local", [], 0, "", ""),
    ]),
]
PROVIDERS = {row[0]: row for _, _, _, rows in CATEGORIES for row in rows}


def _now():
    return datetime.now()


def load():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(STATE_FILE + ".new", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(STATE_FILE + ".new", STATE_FILE)
    except OSError:
        pass  # status keeping must never stop a video


def clean(text):
    """This file is saved to the public bot-data branch by the cloud run: never keep anything key-like."""
    text = re.sub(r"((?:key|token|secret|password)[\"']?\s*[=:]\s*[\"']?)[^&\s'\",}]+", r"\1***", str(text), flags=re.I)
    text = re.sub(r"(Apikey |Bearer |AIza)[^\s'\"]+", r"\1***", text)
    text = re.sub(r"[A-Za-z0-9_\-]{32,}", "***", text)
    return " ".join(text.split())[:200]


def classify(text):
    """What kind of failure an error text is."""
    low = str(text).lower()
    if any(k in low for k in ("quota", "resource_exhausted", "limit reached", "uploadlimitexceeded",
                              "daily limit", "monthly limit", "upgrade your plan", "plan limit", "free limit")):
        return "quota"
    if any(k in low for k in ("429", "rate limit", "too many requests", "ratelimit")):
        return "rate"
    if any(k in low for k in ("401", "403", "invalid api key", "api key not valid", "api_key_invalid",
                              "invalid_grant", "unauthorized", "permission_denied", "invalid key")):
        return "auth"
    if any(k in low for k in ("500", "502", "503", "504", "timeout", "timed out", "unavailable", "overloaded",
                              "connection")):
        return "busy"
    return "other"


def record(pid, ok, error="", ms=None, remaining=None, kind="", count=True):
    """Note one call to a provider and, after a failure, let it rest. A key check is not counted as use."""
    if pid not in PROVIDERS:
        return
    data = load()
    row = data.get(pid) or {}
    now = _now()
    day, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
    if row.get("day") != day:
        row["day"], row["day_count"] = day, 0
    if row.get("month") != month:
        row["month"], row["month_count"] = month, 0
    stamp = now.strftime("%Y-%m-%d %H:%M:%S")
    if ms is not None:
        row["ms"] = int(ms)
    if remaining is not None:
        row["remaining"] = str(remaining)[:20]
    if ok:
        if count:
            row["day_count"] += 1
            row["month_count"] += 1
        row["last_ok"] = stamp
        row.pop("rest_until", None)
        row.pop("rest_kind", None)
    else:
        kind = kind or classify(error)
        row["last_error"] = clean(error)
        row["last_error_time"] = stamp
        minutes = REST_MINUTES.get(kind)
        if minutes:
            row["rest_until"] = (now + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")
            row["rest_kind"] = kind
    data[pid] = row
    save(data)


def resting(pid, data=None):
    """"" when the provider can be used now, else why it is resting."""
    row = (load() if data is None else data).get(pid) or {}
    until = row.get("rest_until", "")
    if until and until > _now().strftime("%Y-%m-%d %H:%M:%S"):
        return row.get("rest_kind", "busy")
    return ""


def clear(pids=None):
    """Forget the rest periods, e.g. after the user saved a new key."""
    data = load()
    for pid, row in data.items():
        if pids is None or pid in pids:
            row.pop("rest_until", None)
            row.pop("rest_kind", None)
    save(data)


def has_field(field, app, sections):
    """True when a config value exists. "azure.speech_key" reads the [azure] section."""
    if "." in field:
        section, name = field.split(".", 1)
        value = (sections.get(section) or {}).get(name)
    else:
        value = app.get(field)
    values = value if isinstance(value, list) else [value]
    return any(str(v or "").strip() for v in values)


def configured(pid, app, sections=None):
    return all(has_field(f, app, sections or {}) for f in PROVIDERS[pid][3])


def report(app, sections=None):
    """Everything the Tools page shows, per category."""
    data = load()
    words = {"quota": "Limit Reached", "rate": "Rate Limited", "auth": "Authentication Required",
             "busy": "Temporarily Unavailable"}
    costs = {"free": "Free", "free-tier": "Free limit", "local": "Free (local)", "paid": "Paid"}
    out = []
    for _, title, note, rows in CATEGORIES:
        items = []
        for pid, name, cost, _, limit, period, extra in rows:
            state = data.get(pid) or {}
            now = _now()
            used = state.get("day_count" if period == "day" else "month_count", 0)
            if state.get("day" if period == "day" else "month") != now.strftime(
                    "%Y-%m-%d" if period == "day" else "%Y-%m"):
                used = 0
            if not configured(pid, app, sections):
                status = "Key nahi hai"
            elif cost == "paid":
                status = "Paid: apne aap nahi"
            elif resting(pid, data):
                status = words[resting(pid, data)]
            elif state.get("last_ok") and state.get("last_ok", "") >= state.get("last_error_time", ""):
                status = "Active"
            else:
                status = "Available"
            quota = ""
            if limit:
                unit = extra if extra in ("units", "neurons", "characters", "credits") else "calls"
                quota = f"limit {limit} {unit}/{'din' if period == 'day' else 'mahina'}"
                if unit == "calls":
                    quota += f" · yahan se use: {used}"
            elif extra:
                quota = extra
            if state.get("remaining"):
                quota += f" · baaki (service ke mutabik): {state['remaining']}"
            items.append({"id": pid, "name": name, "cost": costs[cost], "status": status, "quota": quota,
                          "note": extra if limit and extra not in ("units", "neurons", "characters", "credits") else "",
                          "ms": state.get("ms"), "last_ok": state.get("last_ok", ""),
                          "last_error": state.get("last_error", "")[:160],
                          "last_error_time": state.get("last_error_time", ""),
                          "rest_until": state.get("rest_until", "") if resting(pid, data) else ""})
        out.append({"title": title, "note": note, "rows": items})
    return out
