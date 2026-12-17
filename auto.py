"""TechSamjho automation: topic -> Hinglish script -> video -> Hindi captions -> YouTube + Instagram.

Setup (once):  python auto.py --setup
Make one:      python auto.py
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import uuid
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
TOPICS = os.path.join(ROOT, "topics.txt")
HISTORY = os.path.join(ROOT, "history.txt")
ERROR_LOG = os.path.join(ROOT, "error.log")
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


def log_history(topic, status):
    with open(HISTORY, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M}\t{status}\t{topic}\n")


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
    app["pixabay_api_keys"] = [ask("Pixabay API key", keys[0])]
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
            f.write("".join(lines[-200:]))
        errors = [x.strip() for x in lines if "ERROR" in x or "Error" in x]
        reason = errors[-1] if errors else (lines[-1].strip() if lines else "no output")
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
         "-vf", "ass=captions.ass:fontsdir=fonts:shaping=complex",
         "-c:v", "libx264", "-crf", "20", "-preset", "medium", "-c:a", "copy", out_name],
        cwd=folder, check=True,
    )


def make_video(topic):
    draft, final = str(uuid.uuid4()), str(uuid.uuid4())
    # Step 1: script, voice and caption timing.
    run_cli(draft, ["--video-subject", topic, "--video-script-prompt", SCRIPT_RULES,
                    "--subtitle-enabled", "--stop-at", "subtitle"])
    with open(task_path(draft, "script.json"), encoding="utf-8") as f:
        script = json.load(f)["script"]
    srt = task_path(draft, "subtitle.srt")
    if not script.strip() or not os.path.isfile(srt) or os.path.getsize(srt) == 0:
        raise RuntimeError("Script ya captions nahi bane")
    # Step 2: same script and voice, video without the app's captions.
    run_cli(final, ["--video-subject", topic, "--video-script", script,
                    "--video-source", "pixabay", "--video-aspect", "9:16",
                    "--bgm-type", "none", "--no-subtitle-enabled"])
    videos = glob.glob(task_path(final, "final-*.mp4"))
    if not videos:
        raise RuntimeError("Video nahi bani")
    folder = task_path(final)
    shutil.copy(srt, os.path.join(folder, "captions.srt"))
    burn_captions(folder, os.path.basename(videos[0]), "captions.srt", "upload.mp4")
    return os.path.join(folder, "upload.mp4"), script


def upload(video, topic, script):
    from app.config import config
    from app.services.upload_post import upload_post_service

    title = f"{topic[:90]} #Shorts"
    # Upload-Post uses the main title as the Instagram caption.
    caption = f"{topic}\n\n#Reels #Hindi #AI #TechTips #TechSamjho"
    platforms = config.app.get("auto_platforms", ["youtube", "instagram"])
    return upload_post_service.upload_video(
        video, caption, platforms=platforms,
        youtube_extra={
            "youtube_title": title,
            "youtube_description": f"{script}\n\n#Shorts",
            "privacyStatus": config.app.get("auto_youtube_privacy", "private"),
            "tags": ["Shorts", "Hindi", "TechSamjho"],
        },
    )


def main():
    os.chdir(ROOT)
    if "--setup" in sys.argv:
        setup()
        return 0
    topics = read_lines(TOPICS)
    if not topics:
        try:
            topics = refill_topics()
        except Exception as exc:
            log_history("-", f"TOPICS_FAILED: {exc}")
            print(exc)
            return 1
    topic = topics[0]
    try:
        video, script = make_video(topic)
    except Exception as exc:
        log_history(topic, f"VIDEO_FAILED: {exc}")
        print(f"Video fail hui, topic list mein hi hai: {exc}")
        return 1
    # Drop the topic before uploading: an unclear upload result must never post twice.
    write_lines(TOPICS, topics[1:])
    result = upload(video, topic, script)
    status = "UPLOADED" if result.get("success") else f"UPLOAD_FAILED: {result.get('error')}"
    log_history(topic, f"{status}\t{video}")
    print(status)
    print("Video file:", video)
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
