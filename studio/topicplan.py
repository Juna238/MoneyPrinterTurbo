"""Topic package: the full script and everything about a video, written when its topic is picked.

One entry per topic (Shorts and long videos separately) in state/topic_plans.json. The video is made
from exactly this script, and each scene carries the English words used to find its footage.
"""
import json
import os
import re
from datetime import datetime

from . import common

FILE = "state/topic_plans.json"
MAX_PLANS = 200
MAX_WORDS = {False: 220, True: 1800}
SYMBOLS = re.compile("[#*_\U0001F000-\U0001FAFF\u2600-\u27BF]+")  # never read these aloud
WORDS_PER_SECOND = 2.4  # only for the "about N seconds" estimate shown before the video exists
TEXT_FIELDS = {"title": 100, "description": 600, "audience": 160, "category": 60,
               "voice_style": 160, "music": 160}


def _key(topic, long):
    return ("long:" if long else "short:") + common.clean_line(topic, 200)


def _all():
    data = common.load_json(FILE, {})
    return data if isinstance(data, dict) else {}


def get(topic, long=False):
    return _all().get(_key(topic, long))


def save(plan):
    os.makedirs(common.path("state"), exist_ok=True)
    data = _all()  # read again just before writing: a video run and the panel both write here
    key = _key(plan["topic"], plan["long"])
    data.pop(key, None)
    data[key] = plan
    for old in list(data)[:-MAX_PLANS]:
        del data[old]
    common.save_json(FILE, data)
    return plan


def prompt(topic, long, rules, english):
    language = "English" if english else "Hindi (Devanagari script, common tech words kept in English)"
    scenes = "25 to 40 scenes" if long else "6 to 10 scenes"
    return (
        f"Plan one {'long YouTube video (about 7 minutes)' if long else 'vertical Short (about 40 seconds)'} "
        f"on this topic: {topic}\n"
        f"Narration rules: {rules}\n\n"
        "Return ONLY one JSON object, no markdown, with these keys:\n"
        f'"title": catchy video title in {language}, under 90 characters, no hashtags\n'
        f'"description": 2 to 3 sentence video description in {language}\n'
        '"audience": who the video is for, in simple Hinglish\n'
        '"category": one or two words\n'
        '"tags": 5 to 8 short search tags, without the # sign\n'
        '"voice_style": how the voice should sound, in simple Hinglish\n'
        '"music": background music mood, in simple Hinglish\n'
        f'"scenes": {scenes} in order. Each is an object with:\n'
        f'   "line": the exact narration spoken in this scene, in {language}\n'
        '   "visual": what is seen on screen, in simple Hinglish\n'
        '   "search": a list of 2 different English stock-video search phrases (1 to 3 words each) that show '
        "exactly what this line talks about, using concrete things a camera can film\n"
        "The narration of all scenes joined together must be the complete script and follow the narration rules."
    )


def parse(reply):
    """The JSON object in a model reply, or ValueError."""
    text = str(reply or "")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("AI ne plan sahi format mein nahi diya")
    data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("AI ne plan sahi format mein nahi diya")
    return data


def _terms(value):
    items = value if isinstance(value, list) else [value]
    out = []
    for item in items:
        term = " ".join(re.findall(r"[A-Za-z0-9]+", str(item or "")))[:60]
        if term and term not in out:
            out.append(term)
    return out[:3]


def build(topic, long, data, english=False):
    """Check the model's answer and turn it into a plan. Raises ValueError when it is not usable."""
    scenes, seen = [], set()
    for item in data.get("scenes") or []:
        if not isinstance(item, dict):
            continue
        line = common.clean_line(SYMBOLS.sub(" ", str(item.get("line") or "")), 900)
        if not line or line in seen:  # a repeated line makes the video say the same thing twice
            continue
        scenes.append({"line": line, "visual": common.clean_line(item.get("visual"), 200),
                       "search": _terms(item.get("search"))})
        seen.add(line)
    words = sum(len(s["line"].split()) for s in scenes)
    if len(scenes) < (8 if long else 3) or words < (500 if long else 50):
        raise ValueError("AI ki script adhoori hai")
    if words > MAX_WORDS[bool(long)]:
        raise ValueError("AI ki script bahut lambi hai")
    if not english and not any("\u0900" <= ch <= "\u097f" for s in scenes for ch in s["line"]):
        raise ValueError("Script Hindi mein nahi aayi")
    plan = {"topic": common.clean_line(topic, 200), "long": bool(long), "english": bool(english),
            "created": datetime.now().strftime("%Y-%m-%d %H:%M")}
    for name, limit in TEXT_FIELDS.items():
        plan[name] = common.clean_line(data.get(name), limit)
    plan["title"] = plan["title"].replace("<", "").replace(">", "").split(" #")[0] or plan["topic"][:100]
    tags = data.get("tags") if isinstance(data.get("tags"), list) else []
    tags = [" ".join(re.findall(r"[\w\u0900-\u097f]+", str(t)))[:30] for t in tags]
    plan["tags"] = list(dict.fromkeys(t for t in tags if t))[:8]
    plan.update(scenes=scenes, words=words, seconds=round(words / WORDS_PER_SECOND),
                script=("\n" if long else " ").join(s["line"] for s in scenes))
    return plan


def make(topic, long, generate, rules, english):
    """Ask the AI (generate: prompt -> text), check the answer and save it. One retry for a bad answer."""
    request = prompt(topic, long, rules, english)
    for attempt in (1, 2):
        try:
            return save(build(topic, long, parse(generate(request)), english))
        except ValueError:
            if attempt == 2:
                raise


# ---- panel -------------------------------------------------------------------------------------
def _queue(name):
    try:
        with open(common.path(name), encoding="utf-8-sig") as f:
            return [x.strip() for x in f if x.strip()][:30]
    except OSError:
        return []


def view(params):
    """The next topics and, when asked for one, its saved plan. Never calls the AI."""
    topic = common.clean_line(params.get("topic"), 200)
    long = str(params.get("long") or "") in ("1", "true")
    return {"ok": True, "short": _queue("topics.txt"), "long": _queue("topics_long.txt"),
            "plan": get(topic, long) if topic else None}


def make_for_panel(data):
    topic = common.clean_line(data.get("topic"), 200)
    if not topic:
        return {"ok": False, "error": "Pehle topic chuno"}
    long = bool(data.get("long"))
    if not data.get("force") and get(topic, long):
        return {"ok": True, "plan": get(topic, long)}
    try:
        import auto

        return {"ok": True, "plan": auto.topic_plan(topic, long=long, force=True)}
    except Exception as exc:
        try:
            import auto

            reason = auto.diagnose(exc)[1] if "AI" not in str(exc) else str(exc)
        except Exception:
            reason = type(exc).__name__
        return {"ok": False, "error": f"Script nahi bani: {reason}"}


GET = {"/api/plan": view}
POST = {"/api/plan/make": make_for_panel}
