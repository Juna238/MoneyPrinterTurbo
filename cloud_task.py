"""Small jobs for the phone app, run by GitHub Actions (studio-task.yml and make-video.yml).

The phone app cannot reach Edge TTS, Google feeds or Pixabay from the browser, so it asks the cloud:
the app starts a run, the run writes its answer as a small JSON/MP3 file on the branch `phone-data`,
and the app reads that file with the user's token.

IMPORTANT: this repository is public, so everything on `phone-data` is public. Only public-safe data
goes there (trending topics, clip search results, a voice sample, upload links, topic queue).
Never keys, tokens, channel statistics or videos that are not published.

Commands:
  python3 cloud_task.py task <trending|clips|voice|history>   (reads TASK_ARG, TASK_ARG2, TASK_ARG3, TASK_REQ)
  python3 cloud_task.py prepare-make                          (reads PHONE_TOPIC, PHONE_CLIPS)
  python3 cloud_task.py history                               (publishes history.json + topics.json)
Environment for pushing: GITHUB_TOKEN + GITHUB_REPOSITORY, or STATE_REMOTE (a git URL, for tests).
"""
import asyncio
import glob
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
BRANCH = "phone-data"
MAX_CLIP_FILES = 60
MAX_VOICE_FILES = 20
CACHE_HOURS = 24  # Pixabay asks apps to cache searches for 24 hours; the stored result is that cache.


# ---------------------------------------------------------------- publishing

def remote():
    url = os.environ.get("STATE_REMOTE")
    if url:
        return url
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        raise SystemExit("GITHUB_TOKEN / GITHUB_REPOSITORY missing: cannot publish.")
    return f"https://x-access-token:{token}@github.com/{repo}.git"


def git(args, cwd, check=True):
    return subprocess.run(["git"] + args, cwd=cwd, check=check, capture_output=True, text=True)


def fetch_existing(tmp):
    """Copy the files that are already on phone-data into tmp. Returns the commit it saw ('' if no branch yet)."""
    git(["init", "-q", "-b", "main"], tmp)
    got = git(["fetch", "-q", "--depth", "1", remote(), BRANCH], tmp, check=False)
    if got.returncode != 0:
        return ""
    sha = git(["rev-parse", "FETCH_HEAD"], tmp).stdout.strip()
    git(["checkout", "-q", "-f", "FETCH_HEAD"], tmp)
    shutil.rmtree(os.path.join(tmp, ".git"), ignore_errors=True)
    return sha


def prune(tmp):
    for pattern, keep in (("clips/*.json", MAX_CLIP_FILES), ("voice/*.mp3", MAX_VOICE_FILES)):
        files = sorted(glob.glob(os.path.join(tmp, pattern)), key=os.path.getmtime)
        for old in files[:-keep]:
            os.remove(old)


def publish(files, message="phone data"):
    """files: {relative path: bytes}. Existing files stay; one commit replaces the branch (no history growth).
    If another run changed the branch in the meantime the push is refused and the whole step is repeated."""
    last = ""
    for attempt in range(8):
        tmp = tempfile.mkdtemp()
        try:
            seen = fetch_existing(tmp)
            for rel, blob in files.items():
                target = os.path.join(tmp, rel)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "wb") as f:
                    f.write(blob)
            prune(tmp)
            git(["init", "-q", "-b", "main"], tmp)
            git(["config", "user.name", "github-actions"], tmp)
            git(["config", "user.email", "actions@users.noreply.github.com"], tmp)
            git(["add", "-A"], tmp)
            git(["commit", "-q", "-m", message], tmp)
            pushed = git(["push", "-q", f"--force-with-lease=refs/heads/{BRANCH}:{seen}", remote(),
                          f"HEAD:refs/heads/{BRANCH}"], tmp, check=False)
            if pushed.returncode == 0:
                print(f"phone-data update ho gaya ({len(files)} file).")
                return
            last = (pushed.stderr or "").replace(os.environ.get("GITHUB_TOKEN", "x" * 40), "***")[-300:]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        time.sleep(1 + attempt + random.random() * 3)
    raise SystemExit("Publish nahi hua: " + last)


def jbytes(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def redact(text):
    text = re.sub(r"((?:key|token|api_key|apikey)=)[^&\s'\"]+", r"\1***", str(text), flags=re.I)
    text = re.sub(r"(Apikey |Bearer )[^\s'\"]+", r"\1***", text, flags=re.I)
    return " ".join(text.split())


# ---------------------------------------------------------------- tasks

def pixabay_keys():
    return [k.strip() for k in os.environ.get("PIXABAY_API_KEY", "").split(",") if k.strip()]


def task_trending(req):
    from studio import common, trending
    common.app_config = lambda: ({}, None)  # no config.toml in a light cloud task: the optional YouTube source is skipped
    data = trending.get_trending({"refresh": "1"})
    data = dict(data)
    data["req"] = req
    data["fetched"] = now()
    data["items"] = data.get("items", [])[:30]
    return {"out/trending.json": jbytes(data)}


def task_clips(req, arg):
    """arg = one or more searches separated by '|' (a keyword, or the lines of a script)."""
    from studio import clips
    clips.keys = pixabay_keys  # in the cloud the keys come from secrets, not from config.toml
    queries = [q.strip() for q in str(arg).split("|") if q.strip()][:6]
    if not queries:
        raise SystemExit("Kuch likho jo dhundna hai.")
    results, files = [], {}
    existing = tempfile.mkdtemp()
    try:
        fetch_existing(existing)  # one download of phone-data; its saved searches are the 24 h cache
    except (OSError, subprocess.SubprocessError):
        pass
    for q in queries:
        rel = "clips/" + hashlib.sha1(q.lower().encode("utf-8")).hexdigest()[:16] + ".json"
        cached = None
        try:
            with open(os.path.join(existing, rel), encoding="utf-8") as f:
                cached = json.load(f)
            if time.time() - cached.get("t", 0) > CACHE_HOURS * 3600:
                cached = None
        except (OSError, ValueError):
            cached = None
        if cached:
            results.append(cached["result"])
            continue
        res = clips.search({"q": q})
        slim = {"query": q, "ok": res.get("ok", False), "error": res.get("error", ""), "total": res.get("total", 0),
                "hits": [{k: h.get(k) for k in ("id", "tags", "duration", "user", "page", "thumb", "preview", "width",
                                                "height", "quality", "orientation", "license", "match", "flags")}
                         for h in (res.get("hits") or [])[:8]]}
        results.append(slim)
        if slim["ok"]:
            files[rel] = jbytes({"t": time.time(), "result": slim})
    shutil.rmtree(existing, ignore_errors=True)
    files["out/clips.json"] = jbytes({"req": req, "fetched": now(), "results": results})
    return files


def edge_rate(rate):
    try:
        r = min(2.0, max(0.5, float(rate or 1.0)))
    except ValueError:
        r = 1.0
    return f"{round((r - 1) * 100):+d}%"


def task_voice(req, voice, text, rate):
    from studio import voices
    ids = {v["id"] for v in voices.catalog()}
    if voice not in ids:
        raise SystemExit("Ye voice list mein nahi hai.")
    if voice.startswith("gemini:"):
        raise SystemExit("Gemini voice ka sample phone par abhi nahi bana sakte. Video mein ye voice chalegi.")
    text = re.sub(r"\s+", " ", text or "").strip()[:400] or voices.SAMPLE[voices.language_of(voice)]
    name = voice.replace("-Female", "").replace("-Male", "")
    key = hashlib.sha1(f"{voice}|{rate}|{text}".encode("utf-8")).hexdigest()[:16]
    rel = f"voice/{key}.mp3"
    out = os.path.join(tempfile.mkdtemp(), "v.mp3")
    import edge_tts

    async def go():
        await edge_tts.Communicate(text, name, rate=edge_rate(rate)).save(out)

    asyncio.run(go())
    if not (os.path.isfile(out) and os.path.getsize(out) > 1000):
        raise SystemExit("Voice sample nahi bana.")
    with open(out, "rb") as f:
        blob = f.read()
    meta = {"req": req, "voice": voice, "file": rel, "text": text, "rate": rate, "fetched": now()}
    return {rel: blob, "out/voice.json": jbytes(meta)}


def read_lines(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return [x.rstrip("\n") for x in f if x.strip()]
    except OSError:
        return []


def build_history():
    links_by_topic = {}
    for line in read_lines(os.path.join(ROOT, "uploads.jsonl")):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        links_by_topic[rec.get("topic", "")] = rec.get("links", {})
    rows = []
    for kind, name in (("short", "history.txt"), ("long", "history_long.txt")):
        for line in read_lines(os.path.join(ROOT, name))[-40:]:
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            status, topic = parts[1], parts[-1]
            ok = status.startswith("UPLOADED")
            error = redact(status.split(":", 1)[1])[:160] if (":" in status and not ok) else ""
            rows.append({"time": parts[0], "status": status.split(":", 1)[0], "topic": topic[:120], "error": error,
                         "links": links_by_topic.get(topic, {}) if ok else {}, "kind": kind})
    rows.sort(key=lambda r: r["time"], reverse=True)
    topics = read_lines(os.path.join(ROOT, "topics.txt"))
    long_topics = read_lines(os.path.join(ROOT, "topics_long.txt"))
    return {"fetched": now(), "rows": rows[:60]}, {"fetched": now(), "count": len(topics),
                                                   "next": [t[:120] for t in topics[:25]],
                                                   "long_count": len(long_topics),
                                                   "long_next": [t[:120] for t in long_topics[:25]]}


def task_history(req=""):
    hist, topics = build_history()
    hist["req"] = req
    return {"out/history.json": jbytes(hist), "out/topics.json": jbytes(topics)}


# ---------------------------------------------------------------- before a video is made

def prepare_make():
    topic = re.sub(r"\s+", " ", os.environ.get("PHONE_TOPIC", "")).strip()[:120]
    long_video = os.environ.get("PHONE_LONG") == "1"  # long videos have their own topic list
    if topic:
        file = os.path.join(ROOT, "topics_long.txt" if long_video else "topics.txt")
        lines = [t for t in read_lines(file) if t.strip() != topic]
        with open(file, "w", encoding="utf-8") as f:
            f.write("\n".join([topic] + lines) + "\n")
        print(f"Topic sabse upar rakha gaya: {topic}")
    ids = [re.sub(r"\D", "", x) for x in os.environ.get("PHONE_CLIPS", "").split(",")]
    ids = [i for i in ids if i][:12]
    if not ids or long_video:  # picked clips are portrait Shorts clips; long videos choose their own
        return 0
    from studio import clips
    clips.keys = pixabay_keys
    import urllib.parse
    from studio import common
    items = []
    for cid in ids:
        data = None
        for key in pixabay_keys():
            url = clips.API + "?" + urllib.parse.urlencode({"key": key, "id": cid})
            try:
                data = json.loads(common.http_get(url, timeout=20))
                break
            except Exception as exc:
                print("Pixabay id lookup fail:", type(exc).__name__)
        hits = (data or {}).get("hits") or []
        if not hits:
            print(f"Clip {cid} nahi mili, chhod di.")
            continue
        hit = clips.normalize(hits[0], set())
        got = clips.download({"id": cid, "url": hit["download"]})
        if got.get("ok"):
            items.append({"id": hit["id"], "tags": hit["tags"], "duration": hit["duration"], "page": hit["page"],
                          "user": hit["user"]})
        else:
            print(f"Clip {cid}: {got.get('error')}")
    if items:
        print(clips.save({"items": items, "mode": "once", "enabled": True}))
    print(f"{len(items)} clips use hongi.")
    return 0


# ---------------------------------------------------------------- entry

def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "prepare-make":
        return prepare_make()
    if cmd == "history":
        publish(task_history(), "history")
        return 0
    if cmd == "task":
        name = argv[2] if len(argv) > 2 else ""
        req = os.environ.get("TASK_REQ", "")[:40]
        a1, a2, a3 = (os.environ.get(k, "") for k in ("TASK_ARG", "TASK_ARG2", "TASK_ARG3"))
        if name == "trending":
            files = task_trending(req)
        elif name == "clips":
            files = task_clips(req, a1)
        elif name == "voice":
            files = task_voice(req, a1, a2, a3)
        elif name == "history":
            files = task_history(req)
        else:
            raise SystemExit("Unknown task")
        publish(files, name)
        return 0
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
