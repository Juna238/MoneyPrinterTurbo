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
import zlib
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
TOPICS = os.path.join(ROOT, "topics.txt")
HISTORY = os.path.join(ROOT, "history.txt")
ERROR_LOG = os.path.join(ROOT, "error.log")
# Fallback order. Optional keys go in config.toml (SETUP.bat asks for them).
# Gemini free-tier quota is per model, so a second Gemini model is tried first.
GEMINI_MODELS = ["gemini-3.5-flash", "gemini-3.1-flash-lite"]
LLM_FALLBACKS = ["groq", "openrouter", "cloudflare", "pollinations"]   # keys: <name>_api_key
CLOUDFLARE_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
VIDEO_SOURCES = ["pixabay", "pexels", "coverr"]    # keys: <name>_api_keys (lists)
STATE = {"video_source": "pixabay", "voice_index": 0}
SCENE_CLIP_SECONDS = 3  # Shorts change the picture this often, following the narration
FONTS = os.path.join(ROOT, "resource", "fonts")
VOICE = "hi-IN-MadhurNeural-Male"
MODEL = "gemini-3.5-flash"
SCRIPT_RULES_EN = (
    "Write the narration in simple, clear English for an Indian audience. 90 to 120 words. "
    "No emojis, no headings, no invented statistics, names, dates or news."
)
SCRIPT_RULES = (
    "Write the narration in Hindi using Devanagari script. Keep common technology and "
    "everyday English words (AI, smartphone, app, video, internet, data, business) in "
    "English with Latin letters, so the voice says them in English. 90 to 120 words. "
    "No emojis, no headings, no invented statistics, names, dates or news."
)


SCRIPT_RULES_LONG = (
    "Write a long YouTube narration in Hindi using Devanagari script. Keep common technology and "
    "everyday English words (AI, smartphone, app, video, internet, data, business) in English with "
    "Latin letters, so the voice says them in English. Total length: 900 to 1100 words (about 7 minutes "
    "when spoken), spread over all the paragraphs. The first paragraph is a strong hook of 2 to 3 "
    "sentences that says what the viewer will learn. Every middle paragraph explains one clear point "
    "with a simple everyday example. The last paragraph is a short summary and asks viewers to like "
    "and subscribe to TechSamjho. Use friendly spoken transitions between paragraphs. "
    "No emojis, no headings, no numbering, no invented statistics, names, dates or news."
)
SCRIPT_RULES_LONG_EN = (
    "Write a long YouTube narration in simple, clear English for an Indian audience. Total length: 900 to "
    "1100 words (about 7 minutes when spoken), spread over all the paragraphs. The first paragraph is a "
    "strong hook of 2 to 3 sentences that says what the viewer will learn. Every middle paragraph explains "
    "one clear point with a simple everyday example. The last paragraph is a short summary and asks viewers "
    "to like and subscribe to TechSamjho. Use friendly spoken transitions between paragraphs. "
    "No emojis, no headings, no numbering, no invented statistics, names, dates or news."
)

# Shorts (9:16, ~40 s, YouTube + Instagram) and long videos (16:9, ~7 min, YouTube only) share one engine.
# A profile only changes the values below; everything else is the same tested code.
PROFILES = {
    "short": {"name": "short", "aspect": "9:16", "size": (1080, 1920), "topics": "topics.txt",
              "history": "history.txt", "platforms": ["youtube", "instagram"], "platform_key": "auto_platforms",
              "job_source": "auto", "paragraphs": None, "clip_seconds": None,
              "caption_style": "13,20,60", "encode": ["-crf", "20", "-preset", "medium"], "thumb": (1080, 1920)},
    "long": {"name": "long", "aspect": "16:9", "size": (1920, 1080), "topics": "topics_long.txt",
             "history": "history_long.txt", "platforms": ["youtube"], "platform_key": "auto_long_platforms",
             "job_source": "long", "paragraphs": 7, "clip_seconds": 8,
             "caption_style": "14,70,22",
             # smaller file for a 7 minute upload, and a faster encode on the free cloud machine
             "encode": ["-crf", "23", "-preset", "veryfast", "-maxrate", "8M", "-bufsize", "16M"],
             "thumb": (1280, 720)},
}
PROFILE = dict(PROFILES["short"])


def is_long():
    return PROFILE["name"] == "long"


def apply_profile(name):
    """Switch every later step (topics file, history file, size, script length, upload) to long videos."""
    global TOPICS, HISTORY, PROFILE
    PROFILE = dict(PROFILES[name])
    TOPICS = os.path.join(ROOT, PROFILE["topics"])
    HISTORY = os.path.join(ROOT, PROFILE["history"])
    if name == "long":
        # A 1000 word Hindi script plus the model's hidden reasoning needs far more than the 8192 default.
        os.environ["MPT_MAX_OUTPUT_TOKENS"] = "32000"


def voice_choice():
    """Voice, speed and volume picked in Voice Studio (saved in config.toml)."""
    from app.config import config

    a = config.app
    try:
        return (a.get("auto_voice") or STATE.get("topic_voice") or VOICE, float(a.get("auto_voice_rate") or 1.0),
                float(a.get("auto_voice_volume") or 1.0))
    except (TypeError, ValueError):
        return VOICE, 1.0, 1.0


MUSIC_EXT = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")
MUSIC_DEFAULT_VOLUME = 0.15  # quiet enough that the voice stays clear


def music_files():
    """Songs that ship with the app (resource/songs) plus the user's own (storage/bgm)."""
    names = set()
    for folder in (os.path.join(ROOT, "resource", "songs"), os.path.join(ROOT, "storage", "bgm")):
        if os.path.isdir(folder):
            names.update(n for n in os.listdir(folder) if n.lower().endswith(MUSIC_EXT))
    return sorted(names)


def music_choice():
    """(mode, file, volume) picked in the app: mode is 'none', 'random' or 'file'.
    A bad or missing choice falls back to random music, a volume of 0 means no music."""
    from app.config import config

    a = config.app
    wanted = str(a.get("auto_music") or "random").strip()
    raw = a.get("auto_music_volume")
    try:
        volume = MUSIC_DEFAULT_VOLUME if raw in (None, "") else float(raw)
    except (TypeError, ValueError):
        volume = MUSIC_DEFAULT_VOLUME
    volume = min(1.0, max(0.0, volume))
    if wanted.lower() == "none" or volume == 0:
        return "none", "", 0.0
    if wanted.lower() == "random":
        return "random", "", volume
    if wanted in music_files():
        return "file", wanted, volume
    print(f"Chuna hua gaana '{wanted[:40]}' nahi mila, random music use hoga.", flush=True)
    return "random", "", volume


def music_args():
    mode, name, volume = music_choice()
    if mode == "none":
        return ["--bgm-type", "none"]
    if mode == "file":
        return ["--bgm-type", "custom", "--bgm-file", name, "--bgm-volume", str(volume)]
    return ["--bgm-type", "random", "--bgm-volume", str(volume)]


def voice_chain():
    """Chosen voice first, then another free voice of the same language, then Gemini speech,
    then Azure Speech and ElevenLabs when their keys are set."""
    from app.config import config

    first = voice_choice()[0]
    english = first.startswith("en-")
    alt = ["en-IN-NeerjaNeural-Female", "en-IN-PrabhatNeural-Male"] if english else \
        ["hi-IN-SwaraNeural-Female", "hi-IN-MadhurNeural-Male"]
    chain = [first] + [v for v in alt if v != first]
    if config.app.get("gemini_api_key") and not first.startswith("gemini:"):
        chain.append("gemini:Puck-Upbeat")
    azure = getattr(config, "azure", None) or {}
    if azure.get("speech_key") and azure.get("speech_region") and "-V2" not in first:
        chain.append("en-IN-NeerjaNeural-V2-Female" if english else "hi-IN-SwaraNeural-V2-Female")
    eleven = str(config.app.get("auto_elevenlabs_voice_id") or "").strip()
    if eleven and (getattr(config, "elevenlabs", None) or {}).get("api_key") and not first.startswith("elevenlabs:"):
        chain.append(f"elevenlabs:{eleven}:Backup")
    return chain


def current_voice():
    chain = voice_chain()
    return chain[min(STATE["voice_index"], len(chain) - 1)]


def script_rules(long=None):
    english = current_voice().startswith("en-")
    if is_long() if long is None else long:
        return SCRIPT_RULES_LONG_EN if english else SCRIPT_RULES_LONG
    return SCRIPT_RULES_EN if english else SCRIPT_RULES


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


# config key = the GitHub secret of the same name in capitals
CLOUD_KEYS = ["cloudflare_api_key", "cloudflare_account_id", "pollinations_api_key", "zernio_api_key",
              "bundle_social_api_key", "bundle_social_team_id", "postiz_api_key", "postiz_url",
              "youtube_client_id", "youtube_client_secret", "youtube_refresh_token", "auto_elevenlabs_voice_id"]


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
    app["pexels_api_keys"] = split("PEXELS_API_KEY")
    for name in CLOUD_KEYS:
        app[name] = os.environ.get(name.upper(), "").strip()
    for section, names in (("azure", ("speech_key", "speech_region")), ("elevenlabs", ("api_key",))):
        values = getattr(config, section, None)
        if values is not None:
            for name in names:
                values[name] = os.environ.get(f"{section}_{name}".upper(), "").strip()
    app["video_source"] = "pixabay"
    app["subtitle_provider"] = "edge"
    app["upload_post_api_key"] = os.environ.get("UPLOAD_POST_API_KEY", "").strip()
    app["upload_post_username"] = os.environ.get("UPLOAD_POST_USER", "").strip() or "default"
    app["upload_post_enabled"] = True
    app["upload_post_auto_upload"] = False
    app["auto_youtube_privacy"] = os.environ.get("YOUTUBE_PRIVACY", "private").strip() or "private"
    app["auto_platforms"] = split("PLATFORMS") or ["youtube", "instagram"]
    app["auto_thumbnail"] = os.environ.get("THUMBNAIL", "").strip().lower() in ("1", "true", "yes")
    app["youtube_api_audited"] = os.environ.get("YOUTUBE_API_AUDITED", "").strip().lower() in ("1", "true", "yes")
    # Choices made in the phone app (Voice page). Empty = keep the default.
    voice = os.environ.get("AUTO_VOICE", "").strip()
    if re.fullmatch(r"[A-Za-z0-9:_-]{3,60}", voice):
        app["auto_voice"] = voice
    try:
        rate = float(os.environ.get("AUTO_VOICE_RATE", "").strip() or 0)
        if 0.5 <= rate <= 2.0:
            app["auto_voice_rate"] = rate
    except ValueError:
        pass
    # Background music chosen in the phone app (Sound section): none, random, or a song file name.
    music = os.environ.get("AUTO_MUSIC", "").strip()
    if re.fullmatch(r"[A-Za-z0-9 ._-]{1,80}", music):
        app["auto_music"] = music
    try:
        level = os.environ.get("AUTO_MUSIC_VOLUME", "").strip()
        if level and 0 <= float(level) <= 1:
            app["auto_music_volume"] = float(level)
    except ValueError:
        pass
    config.save_config()
    print("Cloud settings taiyar (keys chhupi hui hain).")


def job_mod():
    try:
        from studio import jobs
        return jobs
    except Exception:
        return None  # job tracking is optional: the video work itself never depends on it


def jobs_event(job, stage, kind, message):
    mod = job_mod()
    if mod and job:
        try:
            mod.event(job, stage, kind, redact(str(message)))
        except Exception:
            pass


def jobs_update(job, **fields):
    mod = job_mod()
    if mod and job:
        try:
            mod.update(job, **fields)
        except Exception:
            pass


def clip_picks():
    """Clips picked in the Clip Finder: only files that still exist on disk."""
    try:
        with open(os.path.join(ROOT, "clip_picks.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return [], {}
    files = [x for x in data.get("files", []) if os.path.isfile(x)]
    return (files if data.get("enabled", True) else []), data


def summary_of(script, limit=700):
    """The start of the narration, cut at a sentence end, for the YouTube description."""
    text = " ".join(str(script).split())
    if len(text) <= limit:
        return text
    cut = max(text.rfind(mark, 0, limit) for mark in ("।", ". ", "? ", "! "))
    return (text[:cut + 1] if cut > limit // 2 else text[:limit].rsplit(" ", 1)[0] + "...").strip()


def texts(topic, script):
    """Title, Instagram caption and description: from the topic plan when there is one."""
    plan = saved_plan(topic) or {}
    head = plan.get("title") or topic
    about = f"{plan['description']}\n\n" if plan.get("description") else ""
    extra = "".join(" #" + t.replace(" ", "") for t in (plan.get("tags") or [])[:5])
    if is_long():
        return (head[:100], head,
                f"{head}\n\n{about}{summary_of(script)}\n\n#TechSamjho #Hindi #Tech{extra}")
    title = f"{head[:90]} #Shorts"
    # Upload-Post uses the main title as the Instagram caption.
    caption = f"{head}\n\n#Reels #Hindi #AI #TechTips #TechSamjho{extra}"
    return title, caption, f"{about}{script}\n\n#Shorts{extra}"


def write_pack(folder, topic, script):
    """Backup for uploading: everything needed to post the video by hand if the uploader is down."""
    title, caption, description = texts(topic, script)
    try:
        with open(os.path.join(folder, "upload_pack.txt"), "w", encoding="utf-8") as f:
            f.write(f"VIDEO FILE: upload.mp4 (is folder mein)\n\nYOUTUBE TITLE:\n{title}\n\n"
                    f"YOUTUBE DESCRIPTION:\n{description}\n\nINSTAGRAM CAPTION:\n{caption}\n")
    except OSError:
        pass


EVENTS = os.path.join(ROOT, "tool_events.jsonl")
UPLOADS = os.path.join(ROOT, "uploads.jsonl")
LINK_RE = re.compile(r"https?://(?:www\.|m\.)?(youtube\.com|youtu\.be|instagram\.com)[^\s\"'<>)]*", re.I)


def hub():
    """The central tool manager. Optional: the video work never depends on it."""
    try:
        from studio import toolhub
        return toolhub
    except Exception:
        return None


def hub_id(tool):
    if tool.startswith("voice:"):
        name = tool[6:]
        kind = ("gemini" if name.startswith("gemini:") else "elevenlabs" if name.startswith("elevenlabs:")
                else "azure" if "-V2" in name else "edge")
        return "voice:" + kind
    return tool


def resting(pid):
    manager = hub()
    try:
        return bool(manager and manager.resting(hub_id(pid)))
    except Exception:
        return False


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
    manager = hub()
    if manager and status in ("ok", "error") and not tool.startswith("upload:"):
        try:
            manager.record(hub_id(tool), status == "ok", redact(detail))
        except Exception:
            pass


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


def llm_text(prompt):
    """One answer from the script AI, moving to the next model or provider when one is out of quota."""
    from app.services.llm import _generate_response

    reply = _generate_response(prompt)
    for _ in range(4):
        if isinstance(reply, str) and not reply.startswith("Error:"):
            break
        if not switch_to_fallback(reply):
            break
        reply = _generate_response(prompt)
    if not isinstance(reply, str) or reply.startswith("Error:"):
        raise RuntimeError(f"AI se jawab nahi mila: {reply}")
    return reply


def llm_configured():
    from app.config import config

    app = config.app
    return bool(app.get("gemini_api_key")) or any(llm_ready(p, app) for p in LLM_FALLBACKS)


def plan_mod():
    """Topic plans and scene footage are optional: an older install without them works as before."""
    try:
        from studio import footage, topicplan
        return topicplan, footage
    except Exception:
        return None, None


def topic_plan(topic, long=None, force=False):
    """The saved script and scene plan of a topic, written by the AI when there is none yet."""
    plans, _ = plan_mod()
    if not plans:
        raise RuntimeError("Topic plan wali file nahi mili: app update karo")
    long = is_long() if long is None else long
    english = current_voice().startswith("en-")
    plan = plans.get(topic, long)
    if plan and not force and plan.get("english") == english:
        return plan
    if not llm_configured():
        raise RuntimeError("AI key nahi hai: Settings mein Gemini key daalo")
    before = os.environ.get("MPT_MAX_OUTPUT_TOKENS")
    if long:
        os.environ["MPT_MAX_OUTPUT_TOKENS"] = "32000"
    try:
        return plans.make(topic, long, llm_text, script_rules(long), english)
    finally:
        if before is None:
            os.environ.pop("MPT_MAX_OUTPUT_TOKENS", None)
        else:
            os.environ["MPT_MAX_OUTPUT_TOKENS"] = before


def saved_plan(topic):
    plans, _ = plan_mod()
    try:
        return plans.get(topic, is_long()) if plans else None
    except Exception:
        return None


def prepare_next_plan():
    """Write the script of the next topic ahead of time, so it can be read before its video is made."""
    topics = read_lines(TOPICS)
    if not topics or not plan_mod()[0] or not llm_configured():
        return
    try:
        topic_plan(topics[0])
        print(f"Agle topic ki script taiyar hai (Topics page par dekho): {topics[0]}")
    except Exception as exc:
        print("Agle topic ki script abhi nahi bani:", redact(str(exc))[:200])


def scene_footage(topic, script, srt, duration):
    """Footage picked scene by scene, never repeating earlier videos. [] = use the old way."""
    from app.config import config

    plans, footage = plan_mod()
    if not plans or config.app.get("auto_scene_footage") is False or not os.path.isfile(srt):
        return []
    try:
        plan = saved_plan(topic)
        same = plan and " ".join(plan["script"].split()) == " ".join(script.split())
        if same:
            scenes = plan["scenes"]
        else:  # a script without a plan: one scene per sentence, search words from the AI
            from studio import clips

            parts = [p.strip() for p in re.split(r"(?<=[।.!?])\s+|\n+", script) if p.strip()]
            terms, _ = clips.english_terms(topic, parts[:60])
            scenes = [{"line": p, "search": [terms[i]] if i < len(terms) else []} for i, p in enumerate(parts)]
        general = []
        for scene in scenes:
            for term in scene.get("search", [])[:1]:
                if term not in general:
                    general.append(term)
        general = general[:5] or ["technology"]
        return footage.collect(scenes, general, footage.subtitle_rows(srt), duration,
                               PROFILE["aspect"] == "9:16", log=lambda text: print(text, flush=True))
    except Exception as exc:
        print("Scene wali footage nahi mili, purana tareeka:", redact(str(exc))[:200], flush=True)
        tool_event("clips:scene", "error", str(exc))
        return []


def refill_topics(count=30):
    """Ask Gemini for new evergreen topics, skipping ones already used."""
    used = used_topics()
    kind = ("long YouTube videos of about 7 minutes (a full explanation, a step by step guide, a "
            "comparison of free tools, or common mistakes and how to avoid them)" if is_long()
            else "YouTube Shorts")
    prompt = (
        f"Give {count} new {kind} topics in Hindi (Devanagari), keeping common "
        "tech words in English. Subjects: technology, AI, smartphone tips, online safety, "
        "study and daily-life knowledge. Evergreen only: no news, people, politics, "
        "medical or money advice. One topic per line, nothing else.\n"
        "Do not repeat these:\n" + "\n".join(used[-300:])
    )
    try:
        reply = llm_text(prompt)
    except RuntimeError as exc:
        raise RuntimeError(f"Naye topics nahi bane: {exc}") from exc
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
    (("edge_tts", "edge-tts", "tts", "voice", "audio file", "no audio"),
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
         "Upload service ki free limit khatam. Settings mein dusra upload method (Zernio, bundle.social, "
         "YouTube API) jodo, wo apne aap use hoga."),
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


def llm_ready(provider, app):
    """A backup script AI can be used when its key (and account id) is set."""
    if not _clean_list(app.get(f"{provider}_api_key")):
        return False
    if provider == "cloudflare":
        # Its default output is short, so long scripts are not sent there.
        return bool(_clean_list(app.get("cloudflare_account_id"))) and not is_long()
    return True


def use_llm(provider, app):
    app["llm_provider"] = provider
    if provider == "cloudflare" and not app.get("cloudflare_model_name"):
        app["cloudflare_model_name"] = CLOUDFLARE_MODEL


def reset_to_primary():
    """Every run starts again from the main providers, so quotas that reset are used.
    A provider that just hit its limit is skipped while another one is ready."""
    from app.config import config

    app = config.app
    app["llm_provider"] = "gemini"
    app["gemini_model_name"] = GEMINI_MODELS[0]
    if not app.get("gemini_api_key") or resting("llm:" + GEMINI_MODELS[0]):
        if app.get("gemini_api_key") and not resting("llm:" + GEMINI_MODELS[1]):
            app["gemini_model_name"] = GEMINI_MODELS[1]
        else:
            ready = [p for p in LLM_FALLBACKS if llm_ready(p, app)]
            fresh = [p for p in ready if not resting("llm:" + p)]
            if fresh or (ready and not app.get("gemini_api_key")):
                use_llm((fresh or ready)[0], app)
    sources = [v for v in VIDEO_SOURCES if _clean_list(app.get(f"{v}_api_keys"))]
    fresh = [v for v in sources if not resting("clips:" + v)]
    STATE["video_source"] = (fresh or sources or VIDEO_SOURCES)[0]
    STATE["voice_index"] = 0
    config.save_config()


def switch_to_fallback(error_text):
    """Move to the next provider after a quota or key failure. Returns a message or ""."""
    from app.config import config

    low = str(error_text).lower()
    app = config.app
    if any(k in low for k in ("edge_tts", "edge-tts", "tts", "voice", "audio file", "no audio")) and not any(
            k in low for k in ("pixabay", "pexels", "coverr", "gemini api", "resource_exhausted")):
        chain = voice_chain()
        if STATE["voice_index"] + 1 < len(chain):
            STATE["voice_index"] += 1
            return f"Voice badal kar {chain[STATE['voice_index']]} ki."
        return ""
    if any(k in low for k in ("pixabay", "pexels", "coverr", "material", "no videos")):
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
        if llm_ready(provider, app):
            use_llm(provider, app)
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
    if any(k in low for k in ("pixabay", "pexels", "coverr", "no videos", "material")):
        return "clips:" + STATE["video_source"]
    if any(k in low for k in ("edge_tts", "edge-tts", "tts", "audio", "voice")):
        return "voice:" + current_voice()
    return "llm:" + current_llm()


def with_retries(topic, attempts=3, job=None, script=None):
    """Run make_video; retry only for errors that can fix themselves."""
    import time

    last = None
    daily_stop = False
    for number in range(1, attempts + 3):
        try:
            made = make_video(topic, job=job, script=script)
            tool_event("llm:" + current_llm(), "ok", "script written")
            tool_event("clips:" + STATE["video_source"], "ok", "clips downloaded")
            tool_event("voice:" + current_voice(), "ok", "voice generated")
            return made
        except Exception as exc:
            last = exc
            retryable, advice = diagnose(exc)
            print(f"\n[Try {number}/{attempts}] {exc}\n-> {advice}")
            tool_event(error_tool(exc), "error", f"{exc}")
            if job:
                jobs_event(job, "", "error", f"Try {number}: {exc}")
            if "no space" in str(exc).lower():
                free_disk_space()
            switched = ""
            if any(k in str(exc).lower() for k in
                   ("429", "quota", "resource_exhausted", "rate limit", "api key", "api_key",
                    "permission_denied", "unavailable", "high demand", "pixabay", "pexels", "coverr", "no videos", "materials",
                    "edge_tts", "edge-tts", "tts", "voice", "audio")):
                switched = switch_to_fallback(exc)
                if switched:
                    print("->", switched)
                    tool_event(error_tool(exc), "switched", switched)
                    if job:
                        jobs_event(job, "", "switched", switched)
            if "[daily limit]" in str(exc).lower() and not switched:
                # Waiting a minute cannot bring back a quota that resets tomorrow.
                daily_stop = True
                break
            if (not retryable and not switched) or number == attempts + 2:
                break
            if switched:
                continue
            wait = 60 * number
            print(f"{wait} second ruk kar dobara try...")
            time.sleep(wait)
    if daily_stop:
        raise RuntimeError(f"{last} | KYA KARNA HAI: Gemini ka roz ka free limit khatam ho gaya aur koi backup nahi mila. "
                           "Backup ke liye free GROQ_API_KEY (console.groq.com/keys) GitHub Secret ya SETUP.bat mein "
                           "daalo, ya limit reset hone (roughly dopahar 1:30 baje India time) ke baad dobara chalao.")
    raise RuntimeError(f"{last} | KYA KARNA HAI: {diagnose(last)[1]}")


REASON_HINTS = ("resource_exhausted", "quota", "unavailable", "high demand", "rate limit", "api key not valid",
                "api_key_invalid", "permission_denied")


def failure_reason(lines):
    """The most useful error line of a failed run.

    The pipeline's last ERROR line is only a summary ("failed to generate video script"). The real cause
    (quota, busy server, bad key) is an earlier line, so that one is preferred: the fallback logic needs
    to see it to switch the model or provider. A per-day quota is marked so nobody retries it in vain."""
    errors = [x.strip() for x in lines if "ERROR" in x or "Error" in x]
    for line in reversed(errors):
        if any(h in line.lower() for h in REASON_HINTS):
            daily = " [DAILY LIMIT]" if re.search(r"per ?day|per_day", line, re.I) else ""
            return line[:240] + daily
    return errors[-1] if errors else (lines[-1].strip() if lines else "no output")


def run_cli(task_id, extra):
    voice, rate, volume = current_voice(), voice_choice()[1], voice_choice()[2]
    language = "en-US" if voice.startswith("en-") else "hi-IN"
    command = [sys.executable, os.path.join(ROOT, "cli.py"), "--task-id", task_id,
               "--voice-name", voice, "--voice-rate", str(rate), "--voice-volume", str(volume),
               "--video-language", language] + extra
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
        reason = failure_reason(lines)
        reason = re.sub(r"((?:key|token|api_key|apikey)=)[^&\s'\"]+", r"\1***", reason)
        raise RuntimeError(f"Video step fail: {reason[:300]} (poora error: error.log)")


def task_path(task_id, name=""):
    return os.path.join(ROOT, "storage", "tasks", task_id, name)


def burn_captions(folder, video_name, srt_name, out_name, captions=True):
    """Draw captions with ffmpeg/libass, which shapes Hindi matras correctly."""
    import imageio_ffmpeg

    ffmpeg = os.environ.get("IMAGEIO_FFMPEG_EXE") or imageio_ffmpeg.get_ffmpeg_exe()
    width, height = PROFILE["size"]
    base_filter = (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                   f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    encode = ["-c:v", "libx264"] + PROFILE["encode"] + ["-pix_fmt", "yuv420p"]
    if not captions:  # backup path: same size, loudness and AAC audio, but no captions
        subprocess.run(
            [ffmpeg, "-y", "-loglevel", "error", "-i", video_name, "-vf", base_filter,
             "-af", "loudnorm=I=-16:TP=-1.5:LRA=11"] + encode +
            ["-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-movflags", "+faststart", out_name],
            cwd=folder, check=True)
        return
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
    size, side, bottom = PROFILE["caption_style"].split(",")
    style = (f"Style: Default,Noto Sans Devanagari,{size},&Hffffff,&Hffffff,&H0,&H0,"
             f"-1,0,0,0,100,100,0,0,1,1,0,2,{side},{side},{bottom},1")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(style if line.startswith("Style:") else line for line in lines) + "\n")
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", video_name,
         "-vf", base_filter + ",ass=captions.ass:fontsdir=fonts:shaping=complex",
         "-af", "loudnorm=I=-16:TP=-1.5:LRA=11"] + encode +
        ["-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-movflags", "+faststart", out_name],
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
        tw, th = PROFILE["thumb"]
        wide = tw > th  # long videos: 1280x720 cover with a smaller headline
        head, brand, margin, brand_v = (92, 44, 80, 40) if wide else (118, 58, 90, 150)
        band_y, band_h = ("0.18", "0.64") if wide else ("0.30", "0.40")
        ass = (
            f"[Script Info]\nScriptType: v4.00+\nPlayResX: {tw}\nPlayResY: {th}\nWrapStyle: 0\n"
            "ScaledBorderAndShadow: yes\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, "
            "SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
            "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Head,Noto Sans Devanagari,{head},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,9,2,5,{margin},{margin},0,1\n"
            f"Style: Brand,Noto Sans Devanagari,{brand},&H00EED322,&H00EED322,&H00000000,&H00000000,-1,0,0,0,100,100,2,0,1,4,0,2,60,60,{brand_v},1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            f"Dialogue: 0,0:00:00.00,0:00:05.00,Head,,0,0,0,,{headline}\n"
            "Dialogue: 0,0:00:00.00,0:00:05.00,Brand,,0,0,0,,TECHSAMJHO\n")
        with open(os.path.join(folder, "thumb.ass"), "w", encoding="utf-8") as f:
            f.write(ass)
        for start in ("1.5", "0"):
            done = subprocess.run(
                [ffmpeg, "-y", "-loglevel", "error", "-ss", start, "-i", video_name, "-frames:v", "1",
                 "-vf", f"scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},"
                        "eq=brightness=-0.22:saturation=1.25,"
                        f"drawbox=x=0:y=ih*{band_y}:w=iw:h=ih*{band_h}:color=black@0.5:t=fill,"
                        "ass=thumb.ass:fontsdir=fonts:shaping=complex",
                 "-q:v", "3", "thumbnail.jpg"], cwd=folder, capture_output=True)
            if done.returncode == 0 and os.path.isfile(os.path.join(folder, "thumbnail.jpg")):
                return os.path.join(folder, "thumbnail.jpg")
    except Exception as exc:
        print("Thumbnail nahi bana (video par koi asar nahi):", exc)
    return None


def valid_draft(draft):
    try:
        with open(task_path(draft, "script.json"), encoding="utf-8") as f:
            script = json.load(f)["script"]
    except (OSError, ValueError, KeyError):
        return ""
    srt = task_path(draft, "subtitle.srt")
    return script if script.strip() and os.path.isfile(srt) and os.path.getsize(srt) > 0 else ""


def studio_part(name):
    """A studio module, or None on an older install that does not have the file."""
    try:
        import importlib

        return importlib.import_module("studio." + name)
    except Exception:
        return None


def pick_voice(topic):
    """Male or female by topic, so videos do not all sound the same. A voice saved in Voice Studio wins,
    and the same topic always gets the same voice (a resumed video keeps its narration)."""
    STATE["topic_voice"] = [VOICE, "hi-IN-SwaraNeural-Female"][zlib.crc32(topic.encode("utf-8")) % 2]


def add_sound(folder, video_name, topic, picks, clip_seconds):
    """Music and scene sounds under the voice. Returns (file for captions, ok, label of the music)."""
    audio, qc = studio_part("audio"), studio_part("qc")
    if not audio or not qc:
        return video_name, True, ""
    from app.config import config

    mode, name, volume = music_choice()
    try:
        import imageio_ffmpeg

        ffmpeg = os.environ.get("IMAGEIO_FFMPEG_EXE") or imageio_ffmpeg.get_ffmpeg_exe()
        seconds = qc.probe(ffmpeg, os.path.join(folder, video_name))[2]
        path, label = audio.choose_music(folder, mode, name, zlib.crc32(topic.encode("utf-8")))
        times = audio.scene_changes(picks, clip_seconds) if config.app.get("auto_sfx", True) else []
        effects = audio.make_whooshes(os.path.join(folder, "effects.wav"), times, seconds) if times else ""
        if not path and not effects:
            return video_name, True, ""
        audio.mix(ffmpeg, folder, video_name, "mixed.mp4", seconds, path, volume, effects)
        if label:
            audio.remember(label)
            print(f"Music: {label} (awaaz ke time apne aap dheema)", flush=True)
        return "mixed.mp4", True, label
    except Exception as exc:
        print("Music mix nahi hua:", type(exc).__name__, redact(str(exc))[:200], flush=True)
        tool_event("audio:music-mix", "error", str(exc))
        return video_name, mode == "none", ""


def quality_check(folder, source_name, srt, script, picks, captions_ok, music_ok):
    """Check upload.mp4 and save qc.json. Returns the report (ok=True on an install without the module)."""
    qc = studio_part("qc")
    if not qc:
        return {"ok": True, "problems": [], "warnings": []}
    try:
        import imageio_ffmpeg

        ffmpeg = os.environ.get("IMAGEIO_FFMPEG_EXE") or imageio_ffmpeg.get_ffmpeg_exe()
        report = qc.check(ffmpeg, os.path.join(folder, "upload.mp4"), os.path.join(folder, source_name), srt,
                          script, PROFILE["size"], picks, captions_ok, music_ok)
    except Exception as exc:
        # A check that could not run must not pass the video.
        report = {"ok": False, "problems": [f"Quality check chal nahi paya: {type(exc).__name__}"], "warnings": []}
    qc.save(folder, report)
    return report


def qc_problems(video_path):
    qc = studio_part("qc")
    return qc.failed(os.path.dirname(video_path)) if qc and video_path else []


def make_video(topic, job=None, script=None, fixing=False):
    """Script -> voice -> clips -> captions. With a job, finished steps are reused after a restart."""
    mod = job_mod() if job else None
    rec = (mod.get(job) if mod else None) or {}
    pick_voice(topic)
    voice = current_voice()
    # Step 1: script, voice and caption timing.
    draft, script_text, fresh = rec.get("draft_id") or "", "", False
    if script is None and draft and rec.get("voice") == voice:
        script_text = valid_draft(draft)
    if script_text:
        print("##STEP script", flush=True)
        print("Pichla script aur voice mil gaye, wahi use ho rahe hain.", flush=True)
        jobs_event(job, "script", "reused", "Pichla script/voice dobara use hua")
    else:
        fresh = True
        draft = str(uuid.uuid4())
        known = script or rec.get("script") or ""
        if not known.strip() and plan_mod()[0] and llm_configured():
            try:
                known = topic_plan(topic)["script"]
                print("Is topic ki script aur scene plan taiyar hai (Topics page par dekh sakte ho).", flush=True)
            except Exception as exc:
                print("Scene plan nahi bana, sirf script banegi:", redact(str(exc))[:200], flush=True)
        jobs_update(job, draft_id=draft, final_id="", voice=voice, stage="script")
        print("##STEP script", flush=True)
        if known.strip():
            args = ["--video-subject", topic, "--video-script", known, "--subtitle-enabled", "--stop-at", "subtitle"]
        else:
            args = ["--video-subject", topic, "--video-script-prompt", script_rules(),
                    "--subtitle-enabled", "--stop-at", "subtitle"]
            if PROFILE["paragraphs"]:
                args += ["--paragraph-number", str(PROFILE["paragraphs"])]
        run_cli(draft, args)
        script_text = valid_draft(draft)
        if not script_text:
            raise RuntimeError("Script ya captions nahi bane")
        jobs_update(job, script=script_text)
        jobs_event(job, "script", "done", f"Script taiyar ({voice})")
    srt = task_path(draft, "subtitle.srt")
    # Step 2: same script and voice, video without the app's captions.
    final = "" if fresh else (rec.get("final_id") or "")
    if final and qc_problems(task_path(final, "upload.mp4")):
        final = ""  # it did not pass last time: make it again instead of reusing it
    videos = glob.glob(task_path(final, "final-*.mp4")) if final else []
    # Clip Finder picks are made for Shorts (portrait), so long videos always choose their own clips.
    picks, pick_data = ([], {}) if is_long() else clip_picks()
    print("##STEP video", flush=True)
    scene_picks, seconds = [], PROFILE["clip_seconds"] or SCENE_CLIP_SECONDS
    if videos:
        print("Pichli video clips mil gayi, wahi use ho rahi hain.", flush=True)
        jobs_event(job, "video", "reused", "Pichli video use hui")
    else:
        final = str(uuid.uuid4())
        jobs_update(job, final_id=final, stage="video")
        args = ["--video-subject", topic, "--video-script", script_text, "--video-aspect", PROFILE["aspect"],
                "--no-subtitle-enabled"]
        # Music is mixed afterwards (ducked under the voice). Older installs let the video engine do it.
        args += ["--bgm-type", "none"] if studio_part("audio") else music_args()
        if PROFILE["clip_seconds"]:
            args += ["--video-clip-duration", str(PROFILE["clip_seconds"])]
        if not picks:
            scene_picks = scene_footage(topic, script_text, srt, seconds)
        if picks:
            print(f"Clip Finder ki {len(picks)} chuni hui clips use ho rahi hain.", flush=True)
            if pick_data.get("mode") == "always":
                print("Dhyan: Clip Finder 'har video' par laga hai, isliye yahi clips dobara aayengi.", flush=True)
            args += ["--video-source", "local", "--video-materials", ",".join(picks),
                     "--video-concat-mode", "sequential"]
        elif scene_picks:
            print(f"Scene ke hisaab se {len(scene_picks)} alag clips chuni gayi.", flush=True)
            if not PROFILE["clip_seconds"]:
                args += ["--video-clip-duration", str(SCENE_CLIP_SECONDS)]
            args += ["--video-source", "local", "--video-materials", ",".join(p["file"] for p in scene_picks),
                     "--video-concat-mode", "sequential"]
        else:
            args += ["--video-source", STATE["video_source"]]
            from app.config import config
            if config.app.get("auto_match_script"):
                args += ["--match-materials-to-script"]
        from app.config import config as _cfg
        mode = _cfg.app.get("auto_transition") or "none"
        if mode != "none":
            args += ["--video-transition-mode", mode]
        run_cli(final, args)
        videos = glob.glob(task_path(final, "final-*.mp4"))
        if not videos:
            raise RuntimeError("Video nahi bani")
        jobs_event(job, "video", "done", "Clips jud gayi")
        try:
            with open(task_path(final, "scenes.json"), "w", encoding="utf-8") as f:
                json.dump(scene_picks, f, ensure_ascii=False)
        except OSError:
            pass
        if scene_picks:
            try:
                plan_mod()[1].mark_used(scene_picks, topic)
            except Exception as exc:
                print("Used clips ka record save nahi hua:", type(exc).__name__, flush=True)
        if picks and pick_data.get("mode", "once") == "once":
            try:
                with open(os.path.join(ROOT, "clip_picks.json"), "w", encoding="utf-8") as f:
                    json.dump({**pick_data, "files": [], "enabled": False}, f, ensure_ascii=False)
            except OSError:
                pass
    folder = task_path(final)
    final_file = os.path.join(folder, "upload.mp4")
    print("##STEP captions", flush=True)
    if os.path.isfile(final_file) and not fresh and rec.get("stage") in ("upload",):
        print("Captions wali video pehle se taiyar hai.", flush=True)
    else:
        shutil.copy(srt, os.path.join(folder, "captions.srt"))
        if not scene_picks:
            try:
                with open(os.path.join(folder, "scenes.json"), encoding="utf-8") as f:
                    scene_picks = json.load(f)
            except (OSError, ValueError):
                pass
        source = os.path.basename(videos[0])
        sounded, music_ok, _ = add_sound(folder, source, topic, scene_picks, seconds)
        captions_ok = True
        try:
            burn_captions(folder, sounded, "captions.srt", "upload.mp4")
        except Exception as exc:
            # Backup: a video without captions can still be posted by hand.
            print(f"Captions nahi lag paye ({type(exc).__name__}). Backup: bina captions ki video banti hai.", flush=True)
            tool_event("captions:ffmpeg-ass", "error", str(exc))
            burn_captions(folder, sounded, "captions.srt", "upload.mp4", captions=False)
            tool_event("captions:no-captions-backup", "switched", "captions ke bina video banai")
            jobs_event(job, "captions", "switched", "Captions nahi lage, bina captions ki video")
            captions_ok = False
        else:
            tool_event("captions:ffmpeg-ass", "ok", "captions lage")
        print("##STEP check", flush=True)
        report = quality_check(folder, source, srt, script_text, scene_picks, captions_ok, music_ok)
        if not report["ok"]:
            found = "; ".join(report["problems"])
            jobs_event(job, "captions", "error", f"Quality check fail: {found}")
            if not fixing:
                print(f"Quality check fail: {found}. Ek baar dobara bana rahe hain...", flush=True)
                jobs_update(job, final_id="", draft_id="", stage="script")
                return make_video(topic, job=job, script=script_text, fixing=True)
            print(f"Quality check phir fail: {found}. Ye video upload NAHI hogi.", flush=True)
        else:
            print("Quality check pass.", flush=True)
    # Long videos take the cover frame from the clip without captions, so no caption text shows in it.
    make_thumbnail(folder, os.path.basename(videos[0]) if is_long() else "upload.mp4", topic)
    write_pack(folder, topic, script_text)
    jobs_update(job, video=final_file, stage="upload")
    jobs_event(job, "captions", "done", "Video upload ke liye taiyar")
    return final_file, script_text


def upload(video, topic, script, only_platforms=None):
    """Send the video with the first upload method that works (see studio/uploaders.py)."""
    from app.config import config

    title, caption, description = texts(topic, script)
    platforms = only_platforms or config.app.get(PROFILE["platform_key"], PROFILE["platforms"])
    thumb = os.path.join(os.path.dirname(video), "thumbnail.jpg")
    thumb = thumb if config.app.get("auto_thumbnail") and os.path.isfile(thumb) else ""
    tags = ["Hindi", "TechSamjho", "Tech"] if is_long() else ["Shorts", "Hindi", "TechSamjho"]
    tags = list(dict.fromkeys(tags + ((saved_plan(topic) or {}).get("tags") or [])))[:12]
    privacy = config.app.get("auto_youtube_privacy", "private")
    try:
        from studio import uploaders
    except Exception:
        uploaders = None
    if uploaders is None:  # an older install without the new file: Upload-Post only, as before
        from app.services.upload_post import upload_post_service

        return upload_post_service.upload_video(
            video, caption, platforms=platforms,
            youtube_extra={**({"thumbnail_path": thumb} if thumb else {}), "youtube_title": title,
                           "youtube_description": description, "privacyStatus": privacy, "tags": tags})
    meta = {"title": title, "caption": caption, "description": description, "privacy": privacy,
            "tags": tags, "thumbnail": thumb, "long": is_long()}
    return uploaders.run(config.app, video, meta, platforms, log=tool_event)


def failed_platforms(text):
    found = re.search(r"failed or skipped platforms: ([^|]+)", str(text))
    if not found:
        return None
    only = [re.sub(r"\s*\(.*?\)", "", x).strip().lower() for x in found.group(1).split(",")]
    return [x for x in only if x in ("youtube", "instagram")] or None


def retry_platforms(text):
    """Platforms still missing after a partial upload: failed ones plus unclear ones. Only call this once
    nothing is pending (an unclear upload must first be confirmed on the Jobs page)."""
    found = re.search(r"(?:^|\| )unclear: ([^|]+)", str(text))
    unclear = [x.strip().lower() for x in found.group(1).split(",")] if found else []
    only = (failed_platforms(text) or []) + [x for x in unclear if x in ("youtube", "instagram")]
    return list(dict.fromkeys(only)) or None


def guarded_upload(job, video, topic, script, only=None):
    """Upload once. The intent is written down BEFORE sending, so a crash in between is never
    repeated automatically (that could post the same video twice)."""
    problems = qc_problems(video)
    if problems:
        error = "Quality check fail, upload nahi kiya: " + "; ".join(problems)
        jobs_update(job, status="failed", error=error[:300])
        jobs_event(job, "upload", "error", error)
        return {"success": False, "error": error, "done": [], "links": {}}
    mod = job_mod() if job else None
    if mod:
        rec = mod.get(job) or {}
        if rec.get("upload_state") == "success":
            return {"success": True, "note": "already uploaded"}
        if rec.get("upload_state") == "started":
            return {"success": False, "unclear": True,
                    "error": "Pichla upload beech mein ruka tha, nateeja pata nahi. Double post na ho isliye "
                             "dobara nahi bheja. YouTube/Instagram dekho, phir Jobs page par batao."}
        jobs_update(job, upload_state="started", stage="upload", status="running")
        jobs_event(job, "upload", "start", "Upload shuru")
    try:
        result = upload(video, topic, script, only)
    except Exception as exc:
        jobs_event(job, "upload", "unclear", f"Upload ke dauran error: {exc}")
        jobs_update(job, status="needs_check", upload_note=redact(str(exc))[:300])
        return {"success": False, "unclear": True, "error": f"{exc} | KYA KARNA HAI: {diagnose(exc)[1]}"}
    if result.get("success"):
        jobs_update(job, upload_state="success", status="uploaded", error="")
        jobs_event(job, "upload", "done", "Upload ho gaya")
    elif result.get("unclear") or "unconfirmed" in str(result.get("error", "")).lower():
        # It may be online already: stays "started" until the user confirms on the Jobs page.
        result["unclear"] = True
        jobs_update(job, status="needs_check", upload_note=redact(str(result.get("error")))[:600],
                    error=redact(str(result.get("error")))[:300])
        jobs_event(job, "upload", "unclear", result.get("error"))
    else:
        jobs_update(job, upload_state="failed", status="failed", upload_note=redact(str(result.get("error")))[:600],
                    error=redact(str(result.get("error")))[:300])
        jobs_event(job, "upload", "error", result.get("error"))
    return result


def finish_upload(job, video, topic, result):
    """History, links and tool status after an upload attempt (shared by every path)."""
    status = "UPLOADED" if result.get("success") else f"UPLOAD_FAILED: {result.get('error')}"
    if "done" not in result:  # plain Upload-Post answer (the upload chain records its own events)
        tool_event("upload:upload-post", "ok" if result.get("success") else "error",
                   "uploaded" if result.get("success") else str(result.get("error")))
        links = find_links(result) if result.get("success") else {}
    else:
        links = result.get("links") or {}
    if links:
        with open(UPLOADS, "a", encoding="utf-8") as f:
            f.write(json.dumps({"video": video, "topic": topic, "links": links, "kind": PROFILE["name"]},
                               ensure_ascii=False) + "\n")
        print("Links:", ", ".join(f"{k}: {v}" for k, v in links.items()))
    log_history(topic, status, video)
    if not result.get("success"):
        print("Upload fail:", explain_upload_error(result.get("error")))
        pack = os.path.join(os.path.dirname(video), "upload_pack.txt")
        if os.path.isfile(pack):
            print("Backup: video aur upload_pack.txt (title/caption) is folder mein hain, haath se bhi upload kar sakte ho:",
                  os.path.dirname(video))
    print(status)
    return status


def history_rows():
    return [line.split("\t") for line in read_lines(HISTORY)]


def revoice(task_id):
    """Same topic and script, new voice: a fresh video is made. Nothing is uploaded."""
    mod = job_mod()
    row = mod.by_final(task_id) if mod else None
    script, topic = (row or {}).get("script") or "", (row or {}).get("topic") or ""
    if not script:
        try:
            with open(task_path(task_id, "script.json"), encoding="utf-8") as f:
                script = json.load(f).get("script", "")
        except (OSError, ValueError):
            script = ""
    if not topic:
        topic = next((r[-1] for r in reversed(history_rows()) if len(r) >= 4 and task_id in r[2]), "")
    if not script.strip() or not topic:
        print("Is video ka script/topic record nahi mila (ye video job-record shuru hone se pehle ki hai). "
              "Voice Studio se voice badlo aur naya video banao.")
        return 1
    if not preflight():
        return 1
    reset_to_primary()
    print("##STEP topic")
    print(f"Topic: {topic} | Nayi voice: {current_voice()}", flush=True)
    job = mod.create(topic, source="revoice", voice=current_voice()) if mod else None
    try:
        video, script = with_retries(topic, job=job, script=script)
    except Exception as exc:
        jobs_update(job, status="failed", error=redact(str(exc))[:300])
        print(f"Video nahi bani: {exc}")
        return 1
    jobs_update(job, status="ready")
    log_history(topic, "VIDEO_READY", video)
    print("Nayi voice wali video taiyar hai (upload nahi hui). Videos page se dekho aur upload karo.")
    print("Video file:", video)
    return 0


def upload_existing(task_id):
    """Upload one finished video chosen in the Videos page (never one that is already online)."""
    video = task_path(task_id, "upload.mp4")
    if not os.path.isfile(video):
        print("Video file nahi mili.")
        return 1
    rows = history_rows()
    if any(len(r) >= 4 and r[1] == "UPLOADED" and task_id in r[2] for r in rows):
        print("Ye video pehle hi upload ho chuki hai. Dobara bhejne se double post ho jati.")
        return 1
    mod = job_mod()
    row = mod.by_final(task_id) if mod else None
    topic = (row or {}).get("topic") or next((r[-1] for r in reversed(rows) if len(r) >= 4 and task_id in r[2]), "")
    script = (row or {}).get("script") or topic
    if not topic:
        print("Is video ka topic record nahi mila, isliye upload nahi kar raha.")
        return 1
    if not preflight():
        return 1
    last = next((r[1] for r in reversed(rows) if len(r) >= 4 and task_id in r[2] and r[1].startswith("UPLOAD")), "")
    if row and row.get("upload_state") == "started" or not row and ("unclear:" in last or "unconfirmed" in last):
        print("Pichle upload ka nateeja pata nahi. Pehle YouTube/Instagram check karo, phir Jobs page par batao.")
        return 1
    only = retry_platforms(last)
    job = row["id"] if row else None
    if job and row.get("upload_state") == "failed":
        jobs_update(job, upload_state="none")  # the earlier attempt definitely failed
    print("##STEP upload", flush=True)
    result = guarded_upload(job, video, topic, script, only)
    status = finish_upload(job, video, topic, result)
    return 0 if status == "UPLOADED" else 1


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
    mod = job_mod()
    row = mod.by_video(video) if mod else None
    job = row["id"] if row else None
    error = rows[-1][1]
    if row and row.get("upload_state") == "started" or not row and ("unclear:" in error or "unconfirmed" in error):
        print("Pichle upload ka nateeja pata nahi (video online ho sakti hai). Double post na ho isliye pehle "
              "YouTube/Instagram check karo, phir Jobs page par batao.")
        return 1
    # If only some platforms failed, retry just those so nothing is posted twice.
    only = retry_platforms(error)
    if only:
        print("Sirf ye platform dobara try honge:", ", ".join(only))
    if job:
        jobs_update(job, upload_state="none")  # that attempt is settled: failed, or confirmed not online
    result = guarded_upload(job, video, topic, (row or {}).get("script") or topic, only)
    status = finish_upload(job, video, topic, result)
    return 0 if status == "UPLOADED" else 1


def preflight():
    """Stop early with a clear message when a key is missing."""
    from app.config import config

    app = config.app
    missing = []
    if not app.get("gemini_api_key") and not any(llm_ready(p, app) for p in LLM_FALLBACKS):
        missing.append("Gemini key (ya koi backup AI key)")
    if not any(_clean_list(app.get(f"{v}_api_keys")) for v in VIDEO_SOURCES):
        missing.append("Pixabay key (ya Pexels/Coverr)")
    try:
        from studio import uploaders
        ready = bool(uploaders.configured_methods(app))
    except Exception:
        ready = bool(app.get("upload_post_api_key") and app.get("upload_post_username"))
    if not ready:
        missing.append("Upload method (Zernio, Upload-Post, bundle.social, Postiz ya YouTube API)")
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
    prepare_next_plan()
    return 0


def trending_topic(mod):
    """When switched on, put a fresh trending topic first. Never pushes aside an unfinished video."""
    from app.config import config

    if is_long() or not config.app.get("auto_trending"):
        return
    trending = studio_part("trending")
    queued = read_lines(TOPICS)
    if not trending or (mod and queued and mod.find_resumable(queued[0], source=PROFILE["job_source"])):
        return
    try:
        found = trending.pick_best()
    except Exception as exc:
        found = {"ok": False, "error": type(exc).__name__}
    print("Trending se topic chuna: " + found["topic"] if found.get("ok")
          else f"Trending topic nahi chuna ({found.get('error')}), list wala use hoga.", flush=True)


def main():
    os.chdir(ROOT)
    if sys.stdout is None or sys.stderr is None:
        # Started without a console (scheduled task): keep messages in a file instead.
        sys.stdout = sys.stderr = open(os.path.join(ROOT, "auto_run.log"), "a", encoding="utf-8")
    if "--long" in sys.argv:
        apply_profile("long")
    if "--refill" in sys.argv:
        return refill_command()
    if "--reupload" in sys.argv:
        return reupload()
    if "--revoice" in sys.argv:
        return revoice(sys.argv[sys.argv.index("--revoice") + 1])
    if "--upload-video" in sys.argv:
        return upload_existing(sys.argv[sys.argv.index("--upload-video") + 1])
    if "--setup" in sys.argv:
        setup()
        return 0
    if "--setup-env" in sys.argv:
        setup_from_env()
        return 0
    if not preflight():
        return 1
    reset_to_primary()
    mod = job_mod()
    if mod:
        try:
            for _ in mod.recover():
                print("Pichla run beech mein ruk gaya tha: wahi kaam aage se chalega.")
            for row in mod.unclear_uploads():
                print(f"DHYAN: '{row['topic']}' ka upload ruka tha aur nateeja pata nahi. Pehle YouTube/Instagram "
                      "check karo, phir Jobs page par batao. Ye dobara apne aap nahi bheja jayega.")
        except Exception:
            mod = None
    if "--resume" not in sys.argv:
        trending_topic(mod)
    topics = read_lines(TOPICS)
    rec = None
    if "--resume" in sys.argv:
        rec = mod.find_resumable(None, source=PROFILE["job_source"]) if mod else None
        if not rec:
            print("Aisa koi adhura kaam nahi mila jo aage chalaya ja sake.")
            return 0
        topic = rec["topic"]
    else:
        if not topics:
            try:
                topics = refill_topics()
            except Exception as exc:
                log_history("-", f"TOPICS_FAILED: {exc} | {diagnose(exc)[1]}")
                print(exc, "->", diagnose(exc)[1])
                return 1
        topic = topics[0]
        rec = mod.find_resumable(topic, source=PROFILE["job_source"]) if mod else None
    job = None
    if mod:
        try:
            if rec:
                job = rec["id"]
                mod.update(job, status="running", error="")
                mod.bump_attempt(job)
                mod.event(job, rec.get("stage") or "", "resume", "Adhura kaam aage se shuru")
                print(f"Adhura kaam mila ({rec.get('stage')} step se): pehle ka kaam dobara nahi hoga.")
            else:
                job = mod.create(topic, source=PROFILE["job_source"], voice=current_voice())
        except Exception:
            job = None
    print("##STEP topic", flush=True)
    print("Topic:", topic, flush=True)
    try:
        free_disk_space()
    except Exception:
        pass
    try:
        video, script = with_retries(topic, job=job)
    except Exception as exc:
        jobs_update(job, status="failed", error=redact(str(exc))[:300])
        log_history(topic, f"VIDEO_FAILED: {exc}")
        print(f"Video fail hui, topic list mein hi hai: {exc}")
        return 1
    # Drop the topic before uploading: an unclear upload result must never post twice.
    write_lines(TOPICS, [t for t in read_lines(TOPICS) if t != topic])
    print("##STEP upload", flush=True)
    only = retry_platforms(rec.get("upload_note")) if rec and rec.get("upload_state") == "failed" else None
    result = guarded_upload(job, video, topic, script, only)
    if not result.get("success"):
        # Unclear upload results are never retried automatically: that could post twice.
        print("Upload fail. Video file safe hai, dobara upload ke liye UPLOAD_AGAIN ya Studio ka button dabao.")
    status = finish_upload(job, video, topic, result)
    print("Video file:", video)
    prepare_next_plan()
    return 0 if status == "UPLOADED" else 1


if __name__ == "__main__":
    sys.exit(main())
