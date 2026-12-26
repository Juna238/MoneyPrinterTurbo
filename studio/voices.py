"""Voice Studio: pick a voice, listen to a sample or to your own script, save the choice."""
import glob
import hashlib
import json
import os

from . import common

DEFAULT_VOICE = "hi-IN-MadhurNeural-Male"
# id, label, language, gender, style tags (from Microsoft's voice descriptions; approximate)
EDGE = [
    ("hi-IN-MadhurNeural-Male", "Madhur", "Hindi", "Male", "Friendly, clear"),
    ("hi-IN-SwaraNeural-Female", "Swara", "Hindi", "Female", "Friendly, clear"),
    ("en-IN-PrabhatNeural-Male", "Prabhat", "Indian English", "Male", "Friendly, clear"),
    ("en-IN-NeerjaNeural-Female", "Neerja", "Indian English", "Female", "Friendly, clear"),
    ("en-US-GuyNeural-Male", "Guy", "English (US)", "Male", "News anchor"),
    ("en-US-AriaNeural-Female", "Aria", "English (US)", "Female", "News anchor"),
    ("en-US-ChristopherNeural-Male", "Christopher", "English (US)", "Male", "Professional, authoritative"),
    ("en-US-AndrewNeural-Male", "Andrew", "English (US)", "Male", "Natural, conversational"),
    ("en-US-EmmaNeural-Female", "Emma", "English (US)", "Female", "Natural, conversational"),
    ("en-US-JennyNeural-Female", "Jenny", "English (US)", "Female", "Energetic, friendly"),
    ("en-GB-RyanNeural-Male", "Ryan", "English (UK)", "Male", "Professional"),
    ("en-GB-SoniaNeural-Female", "Sonia", "English (UK)", "Female", "Professional"),
]
GEMINI = [("Zephyr", "Bright"), ("Puck", "Upbeat"), ("Charon", "Informative"), ("Kore", "Firm"),
          ("Fenrir", "Excitable"), ("Aoede", "Breezy"), ("Achird", "Friendly"), ("Sulafat", "Warm")]
SAMPLE = {
    "hi": "नमस्ते! यह आपके वीडियो की आवाज़ का एक छोटा सा नमूना है। सुनिए, क्या यह आवाज़ आपको पसंद आई?",
    "en": "Hello! This is a short sample of the voice for your video. Listen and see if you like it.",
}


def catalog():
    out = [{"id": v, "label": n, "lang": lang, "gender": g, "style": s, "provider": "Microsoft Edge (free)"}
           for v, n, lang, g, s in EDGE]
    out += [{"id": f"gemini:{n}-{s}", "label": n, "lang": "Hindi + English", "gender": "-", "style": s,
             "provider": "Google Gemini (free tier, needs Gemini key)"} for n, s in GEMINI]
    return out


def language_of(voice):
    return "hi" if voice.startswith("hi-IN") or voice.startswith("gemini:") else "en"


def current():
    app, _ = common.app_config()
    return {"voice": app.get("auto_voice") or DEFAULT_VOICE,
            "rate": float(app.get("auto_voice_rate") or 1.0),
            "volume": float(app.get("auto_voice_volume") or 1.0)}


def latest_script():
    files = glob.glob(common.path("storage", "tasks", "*", "script.json"))
    files.sort(key=os.path.getmtime, reverse=True)
    for file in files:
        try:
            with open(file, encoding="utf-8") as f:
                text = json.load(f).get("script", "").strip()
            if text:
                return text
        except (OSError, ValueError):
            continue
    return ""


def listing(_params):
    return {"voices": catalog(), "current": current(), "has_script": bool(latest_script())}


def preview(params):
    from app.services import voice as tts

    voice = params.get("voice") or current()["voice"]
    if voice not in {v["id"] for v in catalog()}:
        return {"error": "Ye voice list mein nahi hai."}
    try:
        rate = min(2.0, max(0.5, float(params.get("rate") or 1.0)))
        volume = min(2.0, max(0.2, float(params.get("volume") or 1.0)))
    except ValueError:
        return {"error": "Speed ya volume sahi nahi hai."}
    if params.get("source") == "text":
        text = common.clean_line(params.get("text"), 400)
        if len(text) < 3:
            return {"error": "Pehle box mein koi line likho."}
    elif params.get("source") == "script":
        text = latest_script()[:360]
        if not text:
            return {"error": "Abhi koi script nahi bani. Pehle ek video banao, ya 'Sample' chuno."}
    else:
        text = SAMPLE[language_of(voice)]
    key = hashlib.sha1(f"{voice}|{rate}|{volume}|{text}".encode("utf-8")).hexdigest()[:16]
    folder = common.path("storage", "voice_previews")
    os.makedirs(folder, exist_ok=True)
    file = os.path.join(folder, key + ".mp3")
    if not (os.path.isfile(file) and os.path.getsize(file) > 1000):
        try:
            tts.tts(text=text, voice_name=voice, voice_rate=rate, voice_file=file, voice_volume=volume)
        except Exception as exc:
            return {"error": f"Voice sample nahi bana: {type(exc).__name__}: {str(exc)[:160]}"}
    if not (os.path.isfile(file) and os.path.getsize(file) > 1000):
        return {"error": "Voice sample nahi bana. Internet check karo; ya doosri voice try karo."}
    olds = sorted(glob.glob(os.path.join(folder, "*.mp3")), key=os.path.getmtime)[:-30]
    for old in olds:
        try:
            os.remove(old)
        except OSError:
            pass
    with open(file, "rb") as f:
        return (f.read(), "audio/mpeg")


def save(data):
    app, config = common.app_config()
    voice = str(data.get("voice", ""))
    if voice not in {v["id"] for v in catalog()}:
        return {"ok": False, "error": "Ye voice list mein nahi hai."}
    try:
        rate = min(1.5, max(0.7, float(data.get("rate", 1.0))))
        volume = min(1.5, max(0.5, float(data.get("volume", 1.0))))
    except (TypeError, ValueError):
        return {"ok": False, "error": "Speed ya volume sahi nahi hai."}
    app["auto_voice"], app["auto_voice_rate"], app["auto_voice_volume"] = voice, rate, volume
    config.save_config()
    return {"ok": True, "language": language_of(voice)}


# ---- Background music (same choice the phone app makes) ----
MUSIC_EXT = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")
MUSIC_DEFAULT_VOLUME = 0.15


def songs():
    """Songs that ship with the app (resource/songs) plus the user's own (storage/bgm)."""
    found = {}
    for folder in (common.path("storage", "bgm"), common.path("resource", "songs")):
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                if name.lower().endswith(MUSIC_EXT):
                    found[name] = os.path.join(folder, name)
    return found


def music_current():
    app, _ = common.app_config()
    raw = app.get("auto_music_volume")
    try:
        volume = MUSIC_DEFAULT_VOLUME if raw in (None, "") else float(raw)
    except (TypeError, ValueError):
        volume = MUSIC_DEFAULT_VOLUME
    return {"music": str(app.get("auto_music") or "random"), "volume": min(1.0, max(0.0, volume)),
            "sfx": bool(app.get("auto_sfx", True))}


def music_listing(_params):
    return {"songs": sorted(songs()), "current": music_current()}


def music_file(params):
    path = songs().get(str(params.get("name", "")))
    if not path:
        return {"error": "Ye gaana list mein nahi hai."}
    with open(path, "rb") as f:
        return (f.read(), "audio/mpeg" if path.lower().endswith(".mp3") else "application/octet-stream")


def music_save(data):
    app, config = common.app_config()
    music = str(data.get("music", ""))
    if music not in ("none", "random") and music not in songs():
        return {"ok": False, "error": "Ye gaana list mein nahi hai."}
    try:
        volume = min(1.0, max(0.0, float(data.get("volume", MUSIC_DEFAULT_VOLUME))))
    except (TypeError, ValueError):
        return {"ok": False, "error": "Music ki awaaz sahi nahi hai."}
    app["auto_music"], app["auto_music_volume"] = music, volume
    if "sfx" in data:
        app["auto_sfx"] = bool(data.get("sfx"))
    config.save_config()
    return {"ok": True}


GET = {"/api/voices": listing, "/api/voice/preview": preview, "/api/music": music_listing,
       "/api/music/file": music_file}
POST = {"/api/voice/save": save, "/api/music/save": music_save}
