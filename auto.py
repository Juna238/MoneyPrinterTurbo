"""TechSamjho automation: topic -> Hinglish script -> video -> Hindi captions -> YouTube + Instagram.

Setup (once):  python auto.py --setup
Make one:      python auto.py
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
TOPICS = os.path.join(ROOT, "topics.txt")
HISTORY = os.path.join(ROOT, "history.txt")
ERROR_LOG = os.path.join(ROOT, "error.log")
# Fallback order. Optional keys go in config.toml (SETUP.bat asks for them).
# Gemini free-tier quota is per model, so a second Gemini model is tried first.
GEMINI_MODELS = ["gemini-3.5-flash", "gemini-3.1-flash-lite"]
LLM_FALLBACKS = ["groq", "openrouter"]   # keys: groq_api_key, openrouter_api_key
VIDEO_SOURCES = ["pixabay", "coverr"]    # keys: pixabay_api_keys (many), coverr_api_keys
STATE = {"video_source": "pixabay"}
FONTS = os.path.join(ROOT, "resource", "fonts")
VOICE = "hi-IN-MadhurNeural-Male"
MODEL = "gemini-3.5-flash"
SCRIPT_RULES = (
    "Write the narration in Hindi using Devanagari script. Keep common technology and "
    "everyday English words (AI, smartphone, app, video, internet, data, business) in "
    "English with Latin letters, so the voice says them in English. 90 to 120 words. "
    "No emojis, no headings, no invented statistics, names, dates or news."
)


def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as f:
        return [line.strip() for line in f if line.strip()]


def write_lines(path, lines):
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(line + "\n" for line in lines))


def redact(text):
    """One line, and no secret keys (error texts can contain URLs like ...?key=SECRET)."""
    text = re.sub(r"((?:key|token|api_key|apikey)=)[^&\s'\"]+", r"\1***", str(text), flags=re.I)
    text = re.sub(r"(Apikey |Bearer )[^\s'\"]+", r"\1***", text, flags=re.I)
    return " ".join(text.split())


def log_history(topic, status, video=None):
    """One line per run: time, status, [video path], topic. Tabs only between fields."""
    fields = [datetime.now().strftime("%Y-%m-%d %H:%M"), redact(status)]
    if video:
        fields.append(str(video).replace("\t", " "))
    fields.append(redact(topic))
    with open(HISTORY, "a", encoding="utf-8") as f:
        f.write("\t".join(fields) + "\n")


def setup():
    from app.config import config

    def ask(label, current):
        value = input(f"{label}{' [Enter = purani rakho]' if current else ''}: ").strip()
        return value or current

    app = config.app
    app["llm_provider"] = "gemini"
    app["gemini_model_name"] = MODEL
    app["gemini_api_key"] = ask("Gemini API key", app.get("gemini_api_key", ""))
    keys = app.get("pixabay_api_keys") or [""]
    typed = ask("Pixabay API key (kai ho to comma se alag karo)", ",".join(keys))
    app["pixabay_api_keys"] = [k.strip() for k in typed.split(",") if k.strip()]
    print("Neeche ke 3 optional hain (backup ke liye). Nahi hai to bas Enter dabao.")
    app["groq_api_key"] = ask("Groq API key (backup script AI, free)", app.get("groq_api_key", ""))
    app["openrouter_api_key"] = ask("OpenRouter API key (2nd backup, free models)", app.get("openrouter_api_key", ""))
    coverr = ask("Coverr API key (backup clips, free)", ",".join(app.get("coverr_api_keys") or []))
    app["coverr_api_keys"] = [k.strip() for k in coverr.split(",") if k.strip()]
    app["video_source"] = "pixabay"
    app["subtitle_provider"] = "edge"
    app["upload_post_api_key"] = ask("Upload-Post API key", app.get("upload_post_api_key", ""))
    app["upload_post_username"] = ask("Upload-Post profile name", app.get("upload_post_username", ""))
    app["upload_post_enabled"] = True
    # auto.py uploads only after captions are added, so the built-in upload stays off.
    app["upload_post_auto_upload"] = False
    app.setdefault("auto_youtube_privacy", "private")
    app.setdefault("auto_platforms", ["youtube", "instagram"])
    config.save_config()
    print("Setup save ho gaya.")


def setup_from_env():
    """Cloud mode (GitHub Actions): build the settings from secret environment variables."""
    from app.config import config

    def split(name):
        return [x.strip() for x in os.environ.get(name, "").split(",") if x.strip()]

    app = config.app
    app["llm_provider"] = "gemini"
    app["gemini_model_name"] = MODEL
    app["gemini_api_key"] = os.environ.get("GEMINI_API_KEY", "").strip()
    app["pixabay_api_keys"] = split("PIXABAY_API_KEY")
    app["groq_api_key"] = os.environ.get("GROQ_API_KEY", "").strip()
    app["openrouter_api_key"] = os.environ.get("OPENROUTER_API_KEY", "").strip()
    app["coverr_api_keys"] = split("COVERR_API_KEY")
    app["video_source"] = "pixabay"
    app["subtitle_provider"] = "edge"
    app["upload_post_api_key"] = os.environ.get("UPLOAD_POST_API_KEY", "").strip()
    app["upload_post_username"] = os.environ.get("UPLOAD_POST_USER", "").strip() or "default"
    app["upload_post_enabled"] = True
    app["upload_post_auto_upload"] = False
    app["auto_youtube_privacy"] = os.environ.get("YOUTUBE_PRIVACY", "private").strip() or "private"
    app["auto_platforms"] = split("PLATFORMS") or ["youtube", "instagram"]
    app["auto_thumbnail"] = os.environ.get("THUMBNAIL", "").strip().lower() in ("1", "true", "yes")
    config.save_config()
    print("Cloud settings taiyar (keys chhupi hui hain).")


EVENTS = os.path.join(ROOT, "tool_events.jsonl")
UPLOADS = os.path.join(ROOT, "uploads.jsonl")
LINK_RE = re.compile(r"https?://(?:www\.|m\.)?(youtube\.com|youtu\.be|instagram\.com)[^\s\"'<>)]*", re.I)


def tool_event(tool, status, detail=""):
    """Record what each provider did (ok / error / switched) for the panel's Tools page."""
    try:
        line = json.dumps({"t": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "tool": tool,
                           "status": status, "detail": redact(detail)[:300]}, ensure_ascii=False)
        lines = read_lines(EVENTS)[-299:] if os.path.isfile(EVENTS) else []
        with open(EVENTS, "w", encoding="utf-8") as f:
            f.write("\n".join(lines + [line]) + "\n")
    except Exception:
        pass  # status keeping must never stop a video


def find_links(obj, found=None):
    """Collect real YouTube / Instagram links from the upload answer, if it contains any."""
    found = {} if found is None else found
    if isinstance(obj, dict):
        for value in obj.values():
            find_links(value, found)
    elif isinstance(obj, list):
        for value in obj:
            find_links(value, found)
    elif isinstance(obj, str):
        for match in LINK_RE.finditer(obj):
            site = "instagram" if "instagram" in match.group(1).lower() else "youtube"
            found.setdefault(site, match.group(0))
    return found


def used_topics():
    return [line.split("\t")[-1] for line in read_lines(HISTORY) if "\t" in line]


def refill_topics(count=30):
    """Ask Gemini for new evergreen topics, skipping ones already used."""
    from app.services.llm import _generate_response

    used = used_topics()
    prompt = (
        f"Give {count} new YouTube Shorts topics in Hindi (Devanagari), keeping common "
        "tech words in English. Subjects: technology, AI, smartphone tips, online safety, "
        "study and daily-life knowledge. Evergreen only: no news, people, politics, "
        "medical or money advice. One topic per line, nothing else.\n"
        "Do not repeat these:\n" + "\n".join(used[-300:])
    )
    reply = _generate_response(prompt)
    for _ in range(4):
        if isinstance(reply, str) and not reply.startswith("Error:"):
            break
        if not switch_to_fallback(reply):
            break
        reply = _generate_response(prompt)
    if not isinstance(reply, str) or reply.startswith("Error:"):
        raise RuntimeError(f"Naye topics nahi bane: {reply}")
    topics = []
    for line in reply.splitlines():
        topic = line.strip().lstrip("0123456789.)-*• ").strip()
        # Require Hindi text so headings or chatter from the model are dropped.
        hindi = any("\u0900" <= ch <= "\u097f" for ch in topic)
        if hindi and len(topic) <= 90 and topic not in used and topic not in topics:
            topics.append(topic)
    if not topics:
        raise RuntimeError("Naye topics nahi bane")
    write_lines(TOPICS, topics)
    return topics


# ---- Error diagnosis: (pattern, retryable, Hindi advice) -------------------
# Patterns are matched case-insensitively against the error text, first match wins.
KNOWN_ERRORS = [
    (("api key not valid", "api_key_invalid", "invalid api key", "permission_denied", "unauthenticated"),
     False, "API key galat ya expire hai. SETUP.bat dobara chalao aur sahi key paste karo."),
    (("429", "resource_exhausted", "quota", "rate limit", "too many requests"),
     True, "Free limit ya speed limit lagi hai. Thodi der ruk kar khud retry hoga; roz ki limit ho to kal chalao."),
    (("503", "overloaded", "unavailable", "deadline", "timed out", "timeout"),
     True, "Server busy ya slow hai. Khud dobara try hoga."),
    (("connection", "getaddrinfo", "name resolution", "network is unreachable", "ssl", "max retries"),
     True, "Internet ya VPN ki dikkat. Net check karo; khud dobara try hoga."),
    (("pixabay",),
     False, "Pixabay se clips nahi mile. Pixabay key check karo (SETUP.bat). Topic English keywords mein alag ho to chalao."),
    (("no videos found", "failed to download", "no valid material", "materials"),
     True, "Topic ke liye clips nahi mile. Khud naye keywords se dobara try hoga."),
    (("edge", "tts", "voice", "audio file", "no audio"),
     True, "Awaaz banane mein dikkat (Edge TTS). Internet check karo; khud dobara try hoga."),
    (("ffmpeg", "imageio"),
     False, "ffmpeg nahi mila. SETUP.bat dobara chalao taaki packages dobara install ho."),
    (("no space left", "disk full"),
     True, "Disk bhar gayi thi. Purane temporary folders khud saaf karke dobara try hoga; phir bhi na chale to disk khali karo."),
    (("permission denied", "access is denied", "being used by another process", "winerror 32"),
     True, "File kisi aur program mein khuli hai. Video player band karo; khud dobara try hoga."),
    (("script", "empty"),
     True, "Script khali aayi. Khud dobara likhwayega."),
]


def explain_upload_error(text):
    """Turn Upload-Post's 'server said' reason into a plain action."""
    low = str(text).lower()
    hints = [
        (("not connected", "no account", "no linked", "connect"),
         "YouTube/Instagram us profile se connect nahi hai. Upload-Post > profile > Connect karo."),
        (("profile", "user not found", "no such user"),
         "Profile name galat hai. Upload-Post par jo profile naam hai wahi SETUP.bat mein likho (capital letters bhi)."),
        (("instagram", "business", "creator", "professional"),
         "Instagram account Creator ya Business hona chahiye. Settings > Account type se badlo."),
        (("limit", "quota", "plan", "upgrade"),
         "Upload-Post ki free limit khatam. Agle mahine tak ruko ya plan dekho."),
        (("title", "too long", "caption"),
         "Title ya caption mein dikkat. Chhota topic rakho."),
        (("unauthorized", "invalid api", "apikey", "api key"),
         "Upload-Post API key galat hai. SETUP.bat se dobara daalo."),
    ]
    for patterns, advice in hints:
        if any(p in low for p in patterns):
            return advice
    return "Server ka jawab upar 'server said' ke baad likha hai. Wo bhej do."


def diagnose(text):
    """Return (retryable, advice) for an error text."""
    low = str(text).lower()
    for patterns, retryable, advice in KNOWN_ERRORS:
        if any(p in low for p in patterns):
            return retryable, advice
    return False, "Anjaan error. error.log ka text bhejo, main theek kar dunga."


def free_disk_space():
    """Remove task folders older than 3 days; the topic's final video is already uploaded."""
    import time

    base = os.path.join(ROOT, "storage", "tasks")
    for name in glob.glob(os.path.join(base, "*")):
        if time.time() - os.path.getmtime(name) > 3 * 86400:
            shutil.rmtree(name, ignore_errors=True)


def _clean_list(value):
    items = value if isinstance(value, list) else [value]
    return [str(x).strip() for x in items if str(x or "").strip()]


def reset_to_primary():
    """Every run starts again from the main providers, so quotas that reset are used."""
    from app.config import config

    config.app["llm_provider"] = "gemini"
    config.app["gemini_model_name"] = GEMINI_MODELS[0]
    STATE["video_source"] = VIDEO_SOURCES[0]
    config.save_config()


def switch_to_fallback(error_text):
    """Move to the next provider after a quota or key failure. Returns a message or ""."""
    from app.config import config

    low = str(error_text).lower()
    app = config.app
    if "pixabay" in low or "coverr" in low or "material" in low or "no videos" in low:
        for source in VIDEO_SOURCES[VIDEO_SOURCES.index(STATE["video_source"]) + 1:]:
            if _clean_list(app.get(f"{source}_api_keys")):
                STATE["video_source"] = source
                return f"Clips ka source badal kar {source} kiya."
        return ""
    # Otherwise treat it as a text-model problem.
    current = app.get("llm_provider", "gemini")
    if current == "gemini":
        later = GEMINI_MODELS[GEMINI_MODELS.index(app.get("gemini_model_name", GEMINI_MODELS[0])) + 1:]
        if later:
            app["gemini_model_name"] = later[0]
            config.save_config()
            return f"Gemini ka dusra model {later[0]} try kiya."
        order = LLM_FALLBACKS
    else:
        order = LLM_FALLBACKS[LLM_FALLBACKS.index(current) + 1:] if current in LLM_FALLBACKS else []
    for provider in order:
        if _clean_list(app.get(f"{provider}_api_key")):
            app["llm_provider"] = provider
            config.save_config()
            return f"Script ke liye {provider} par switch kiya."
    return ""


def current_llm():
    from app.config import config

    provider = config.app.get("llm_provider", "gemini")
    return config.app.get("gemini_model_name", MODEL) if provider == "gemini" else provider


def error_tool(exc):
    """Which provider an error belongs to: the clips source, the voice, or the script AI."""
    low = str(exc).lower()
    if any(k in low for k in ("pixabay", "coverr", "no videos", "material")):
        return "clips:" + STATE["video_source"]
    if any(k in low for k in ("edge", "tts", "audio")):
        return "voice:edge-tts"
    return "llm:" + current_llm()


def with_retries(topic, attempts=3):
    """Run make_video; retry only for errors that can fix themselves."""
    import time

    last = None
    for number in range(1, attempts + 3):
        try:
            made = make_video(topic)
            tool_event("llm:" + current_llm(), "ok", "script written")
            tool_event("clips:" + STATE["video_source"], "ok", "clips downloaded")
            tool_event("voice:edge-tts", "ok", "voice generated")
            return made
        except Exception as exc:
            last = exc
            retryable, advice = diagnose(exc)
            print(f"\n[Try {number}/{attempts}] {exc}\n-> {advice}")
            tool_event(error_tool(exc), "error", f"{exc}")
            if "no space" in str(exc).lower():
                free_disk_space()
            switched = ""
            if any(k in str(exc).lower() for k in
                   ("429", "quota", "resource_exhausted", "rate limit", "api key", "api_key",
                    "permission_denied", "pixabay", "no videos", "materials")):
                switched = switch_to_fallback(exc)
                if switched:
                    print("->", switched)
                    tool_event(error_tool(exc), "switched", switched)
            if (not retryable and not switched) or number == attempts + 2:
                break
            if switched:
                continue
            wait = 60 * number
            print(f"{wait} second ruk kar dobara try...")
            time.sleep(wait)
    raise RuntimeError(f"{last} | KYA KARNA HAI: {diagnose(last)[1]}")


def run_cli(task_id, extra):
    command = [sys.executable, os.path.join(ROOT, "cli.py"), "--task-id", task_id,
               "--voice-name", VOICE, "--video-language", "hi-IN"] + extra
    # Show the output live and keep it, so a failure can report its real reason.
    lines = []
    with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env={**os.environ, "PYTHONUTF8": "1"},
                          encoding="utf-8", errors="replace") as process:
        for line in process.stdout:
            print(line, end="", flush=True)
            lines.append(line)
    if process.returncode:
        with open(ERROR_LOG, "w", encoding="utf-8") as f:
            f.write(re.sub(r"((?:key|token|api_key|apikey)=)[^&\s'\"]+", r"\1***",
                           "".join(lines[-200:]), flags=re.I))
        errors = [x.strip() for x in lines if "ERROR" in x or "Error" in x]
        reason = errors[-1] if errors else (lines[-1].strip() if lines else "no output")
        reason = re.sub(r"((?:key|token|api_key|apikey)=)[^&\s'\"]+", r"\1***", reason)
        raise RuntimeError(f"Video step fail: {reason[:300]} (poora error: error.log)")


def task_path(task_id, name=""):
    return os.path.join(ROOT, "storage", "tasks", task_id, name)


def burn_captions(folder, video_name, srt_name, out_name):
    """Draw captions with ffmpeg/libass, which shapes Hindi matras correctly."""
    import imageio_ffmpeg

    ffmpeg = os.environ.get("IMAGEIO_FFMPEG_EXE") or imageio_ffmpeg.get_ffmpeg_exe()
    fonts = os.path.join(folder, "fonts")
    os.makedirs(fonts, exist_ok=True)
    shutil.copy(os.path.join(FONTS, "NotoSansDevanagari-Regular.ttf"), fonts)
    # Convert to .ass first: only the ass filter can turn on complex (HarfBuzz)
    # shaping, without which the Hindi "i" matra lands on the wrong letter.
    # Relative names with cwd=folder avoid Windows drive-letter escaping in filters.
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", srt_name, "captions.ass"],
                   cwd=folder, check=True)
    path = os.path.join(folder, "captions.ass")
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    style = ("Style: Default,Noto Sans Devanagari,13,&Hffffff,&Hffffff,&H0,&H0,"
             "-1,0,0,0,100,100,0,0,1,1,0,2,20,20,60,1")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(style if line.startswith("Style:") else line for line in lines) + "\n")
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", video_name,
         "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,"
                "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,"
                "ass=captions.ass:fontsdir=fonts:shaping=complex",
         "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
         "-c:v", "libx264", "-crf", "20", "-preset", "medium", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-movflags", "+faststart", out_name],
        cwd=folder, check=True,
    )


def make_thumbnail(folder, video_name, topic):
    """Cover image: a frame from the video, darkened, with the topic as a big headline.
    The text is drawn by libass so Hindi letters are shaped correctly. Never blocks a video."""
    try:
        import imageio_ffmpeg

        ffmpeg = os.environ.get("IMAGEIO_FFMPEG_EXE") or imageio_ffmpeg.get_ffmpeg_exe()
        fonts = os.path.join(folder, "fonts")
        os.makedirs(fonts, exist_ok=True)
        shutil.copy(os.path.join(FONTS, "NotoSansDevanagari-Regular.ttf"), fonts)
        headline = topic.strip()
        if len(headline) > 60:
            headline = headline[:60].rsplit(" ", 1)[0] + "..."
        headline = headline.replace("\\", "").replace("{", "(").replace("}", ")")
        ass = (
            "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n"
            "ScaledBorderAndShadow: yes\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, "
            "SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
            "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Head,Noto Sans Devanagari,118,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,9,2,5,90,90,0,1\n"
            "Style: Brand,Noto Sans Devanagari,58,&H00EED322,&H00EED322,&H00000000,&H00000000,-1,0,0,0,100,100,2,0,1,4,0,2,60,60,150,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            f"Dialogue: 0,0:00:00.00,0:00:05.00,Head,,0,0,0,,{headline}\n"
            "Dialogue: 0,0:00:00.00,0:00:05.00,Brand,,0,0,0,,TECHSAMJHO\n")
        with open(os.path.join(folder, "thumb.ass"), "w", encoding="utf-8") as f:
            f.write(ass)
        for start in ("1.5", "0"):
            done = subprocess.run(
                [ffmpeg, "-y", "-loglevel", "error", "-ss", start, "-i", video_name, "-frames:v", "1",
                 "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                        "eq=brightness=-0.22:saturation=1.25,"
                        "drawbox=x=0:y=ih*0.30:w=iw:h=ih*0.40:color=black@0.5:t=fill,"
                        "ass=thumb.ass:fontsdir=fonts:shaping=complex",
                 "-q:v", "3", "thumbnail.jpg"], cwd=folder, capture_output=True)
            if done.returncode == 0 and os.path.isfile(os.path.join(folder, "thumbnail.jpg")):
                return os.path.join(folder, "thumbnail.jpg")
    except Exception as exc:
        print("Thumbnail nahi bana (video par koi asar nahi):", exc)
    return None


def make_video(topic):
    draft, final = str(uuid.uuid4()), str(uuid.uuid4())
    # Step 1: script, voice and caption timing.
    print("##STEP script", flush=True)
    run_cli(draft, ["--video-subject", topic, "--video-script-prompt", SCRIPT_RULES,
                    "--subtitle-enabled", "--stop-at", "subtitle"])
    with open(task_path(draft, "script.json"), encoding="utf-8") as f:
        script = json.load(f)["script"]
    srt = task_path(draft, "subtitle.srt")
    if not script.strip() or not os.path.isfile(srt) or os.path.getsize(srt) == 0:
        raise RuntimeError("Script ya captions nahi bane")
    # Step 2: same script and voice, video without the app's captions.
    print("##STEP video", flush=True)
    run_cli(final, ["--video-subject", topic, "--video-script", script,
                    "--video-source", STATE["video_source"], "--video-aspect", "9:16",
                    "--bgm-type", "none", "--no-subtitle-enabled"])
    videos = glob.glob(task_path(final, "final-*.mp4"))
    if not videos:
        raise RuntimeError("Video nahi bani")
    print("##STEP captions", flush=True)
    folder = task_path(final)
    shutil.copy(srt, os.path.join(folder, "captions.srt"))
    burn_captions(folder, os.path.basename(videos[0]), "captions.srt", "upload.mp4")
    make_thumbnail(folder, "upload.mp4", topic)
    return os.path.join(folder, "upload.mp4"), script


def upload(video, topic, script, only_platforms=None):
    from app.config import config
    from app.services.upload_post import upload_post_service

    title = f"{topic[:90]} #Shorts"
    # Upload-Post uses the main title as the Instagram caption.
    caption = f"{topic}\n\n#Reels #Hindi #AI #TechTips #TechSamjho"
    platforms = only_platforms or config.app.get("auto_platforms", ["youtube", "instagram"])
    thumb = os.path.join(os.path.dirname(video), "thumbnail.jpg")
    extra_thumb = {"thumbnail_path": thumb} if config.app.get("auto_thumbnail") and os.path.isfile(thumb) else {}
    return upload_post_service.upload_video(
        video, caption, platforms=platforms,
        youtube_extra={
            **extra_thumb,
            "youtube_title": title,
            "youtube_description": f"{script}\n\n#Shorts",
            "privacyStatus": config.app.get("auto_youtube_privacy", "private"),
            "tags": ["Shorts", "Hindi", "TechSamjho"],
        },
    )


def reupload():
    """Upload the last video again, but only if its upload is recorded as failed."""
    rows = [line.split("\t") for line in read_lines(HISTORY)]
    if not rows or not rows[-1][1].startswith("UPLOAD_FAILED") or len(rows[-1]) < 4:
        print("Dobara upload ki zaroorat nahi: pichli video ka upload fail record nahi hai.")
        return 1
    video, topic = rows[-1][2], rows[-1][-1]
    if not os.path.isfile(video):
        print("Video file nahi mili:", video)
        return 1
    # If only some platforms failed, retry just those so nothing is posted twice.
    only = None
    found = re.search(r"failed or skipped platforms: ([^|]+)", rows[-1][1])
    if found:
        only = [re.sub(r"\s*\(.*?\)", "", x).strip().lower() for x in found.group(1).split(",")]
        only = [x for x in only if x] or None
        if only:
            print("Sirf ye platform dobara try honge:", ", ".join(only))
    try:
        result = upload(video, topic, topic, only)
    except Exception as exc:
        result = {"success": False, "error": f"{exc} | KYA KARNA HAI: {diagnose(exc)[1]}"}
    status = "UPLOADED" if result.get("success") else f"UPLOAD_FAILED: {result.get('error')}"
    tool_event("upload:upload-post", "ok" if result.get("success") else "error",
               "uploaded" if result.get("success") else str(result.get("error")))
    links = find_links(result) if result.get("success") else {}
    if links:
        with open(UPLOADS, "a", encoding="utf-8") as f:
            f.write(json.dumps({"video": video, "topic": topic, "links": links}, ensure_ascii=False) + "\n")
        print("Links:", ", ".join(f"{k}: {v}" for k, v in links.items()))
    log_history(topic, status, video)
    print(status)
    return 0 if result.get("success") else 1


def preflight():
    """Stop early with a clear message when a key is missing."""
    from app.config import config

    app = config.app
    missing = []
    if not app.get("gemini_api_key"):
        missing.append("Gemini key")
    if not any(app.get("pixabay_api_keys") or []):
        missing.append("Pixabay key")
    if not app.get("upload_post_api_key") or not app.get("upload_post_username"):
        missing.append("Upload-Post key/profile name")
    if missing:
        print("Ye cheezein khali hain:", ", ".join(missing), "-> Studio ke Settings mein bharo (ya SETUP.bat chalao).")
        return False
    return True


def refill_command():
    """Add about 30 fresh topics to the end of topics.txt (panel button)."""
    if not preflight():
        return 1
    reset_to_primary()
    existing = read_lines(TOPICS)
    try:
        fresh = [t for t in refill_topics() if t not in existing]
    except Exception as exc:
        write_lines(TOPICS, existing)
        print("Naye topics nahi bane:", exc, "->", diagnose(exc)[1])
        return 1
    write_lines(TOPICS, existing + fresh)
    print(f"{len(fresh)} naye topics jud gaye. Total ab {len(existing) + len(fresh)}.")
    return 0


def main():
    os.chdir(ROOT)
    if sys.stdout is None or sys.stderr is None:
        # Started without a console (scheduled task): keep messages in a file instead.
        sys.stdout = sys.stderr = open(os.path.join(ROOT, "auto_run.log"), "a", encoding="utf-8")
    if "--refill" in sys.argv:
        return refill_command()
    if "--reupload" in sys.argv:
        return reupload()
    if "--setup" in sys.argv:
        setup()
        return 0
    if "--setup-env" in sys.argv:
        setup_from_env()
        return 0
    if not preflight():
        return 1
    reset_to_primary()
    topics = read_lines(TOPICS)
    if not topics:
        try:
            topics = refill_topics()
        except Exception as exc:
            log_history("-", f"TOPICS_FAILED: {exc} | {diagnose(exc)[1]}")
            print(exc, "->", diagnose(exc)[1])
            return 1
    topic = topics[0]
    print("##STEP topic", flush=True)
    print("Topic:", topic, flush=True)
    try:
        free_disk_space()
    except Exception:
        pass
    try:
        video, script = with_retries(topic)
    except Exception as exc:
        log_history(topic, f"VIDEO_FAILED: {exc}")
        print(f"Video fail hui, topic list mein hi hai: {exc}")
        return 1
    # Drop the topic before uploading: an unclear upload result must never post twice.
    write_lines(TOPICS, topics[1:])
    print("##STEP upload", flush=True)
    try:
        result = upload(video, topic, script)
    except Exception as exc:
        result = {"success": False, "error": f"{exc} | KYA KARNA HAI: {diagnose(exc)[1]}"}
    if not result.get("success"):
        # Unclear upload results are never retried automatically: that could post twice.
        print("Upload fail:", explain_upload_error(result.get("error")))
        print("Upload fail. Video file safe hai, dobara upload ke liye UPLOAD_AGAIN.bat chalao.")
    status = "UPLOADED" if result.get("success") else f"UPLOAD_FAILED: {result.get('error')}"
    log_history(topic, status, video)
    print(status)
    print("Video file:", video)
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
