"""TechSamjho Shorts Studio: desktop control panel (runs only on this PC, 127.0.0.1).

Start it with APP.bat or the desktop shortcut. It opens its own app window; closing the
window stops the panel (a running video job is left to finish first).
"""
import base64
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from urllib.parse import parse_qsl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_VERSION = "2.1"
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
if sys.stdout is None or sys.stderr is None:  # started without a console (shortcut)
    sys.stdout = sys.stderr = open(os.path.join(ROOT, "panel.log"), "a", encoding="utf-8")
PORT = 8765
URL = f"http://127.0.0.1:{PORT}/"
RAW = "https://raw.githubusercontent.com/Juna238/MoneyPrinterTurbo/auto-upload/"
STUDIO_FILES = ["studio/__init__.py", "studio/common.py", "studio/branding.py", "studio/voices.py",
                "studio/trending.py", "studio/clips.py", "studio/analytics.py", "studio/jobs.py",
                "studio/editor.py", "studio/longvideo.py", "studio/toolhub.py", "studio/uploaders.py",
                "studio/ytauth.py", "studio/health.py", "studio/topicplan.py", "studio/footage.py",
                "studio/audio.py", "studio/qc.py", "studio/dashboard.py", "studio/ui/dashboard.html", "studio/ui/dashboard.js",
                "studio/ui/long.html", "studio/ui/long.js",
                "studio/ui/branding.html", "studio/ui/branding.js",
                "studio/ui/voice.html", "studio/ui/voice.js", "studio/ui/trending.html", "studio/ui/trending.js",
                "studio/ui/clips.html", "studio/ui/clips.js", "studio/ui/analytics.html", "studio/ui/analytics.js",
                "studio/ui/editor.html", "studio/ui/editor.js", "studio/ui/jobs.html", "studio/ui/jobs.js"]
UPDATE_FILES = ["auto.py", "panel.py", "app/services/upload_post.py", "UPDATE.bat"] + STUDIO_FILES
OPTIONAL_FILES = set(STUDIO_FILES) | {"UPDATE.bat"}  # a missing optional file only switches that feature off
SEED_FILES = ["topics_long.txt", "LONG_VIDEO.bat"]  # downloaded only when missing, never overwritten (user edits them)
TASK_NAME = "TechSamjho Daily"
MEDIA_HOSTS = "https://cdn.pixabay.com https://i.vimeocdn.com https://player.vimeo.com https://static.pexels.com https://yt3.ggpht.com https://i.ytimg.com"
RUN = {"proc": None, "log": [], "kind": "", "step": "", "code": None, "started": 0, "stopped": False}
LIVE = {"clients": 0, "ever": False, "zero_since": time.time()}
LOCK = threading.Lock()
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
TASK_ID = re.compile(r"^[0-9a-fA-F-]{36}$")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def read(path):
    try:
        with open(os.path.join(ROOT, path), encoding="utf-8-sig") as f:
            return f.read()
    except OSError:
        return ""


def explain(status):
    """Plain-language advice for a failed history status (uses auto.py's tables)."""
    try:
        import auto
        if status.startswith("UPLOAD_FAILED"):
            return auto.explain_upload_error(status)
        return auto.diagnose(status)[1]
    except Exception:
        return ""


def history_all():
    rows = []
    links = upload_links()
    for line in read("history.txt").splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status = parts[1]
        kind = "ok" if status == "UPLOADED" else "fail" if "FAILED" in status else "info"
        rows.append({
            "time": parts[0], "status": status.split(":")[0].strip(), "kind": kind,
            "reason": status.partition(":")[2].strip()[:400] if kind == "fail" else "",
            "video": parts[2] if len(parts) >= 4 else "", "topic": parts[-1] if len(parts) > 2 else "",
        })
        rows[-1]["links"] = links.get(rows[-1]["video"], {}) if kind == "ok" else {}
    return rows


def upload_links():
    out = {}
    for line in read("uploads.jsonl").splitlines():
        try:
            item = json.loads(line)
            out.setdefault(item["video"], {}).update(item.get("links") or {})
        except (ValueError, KeyError):
            continue
    return out


def tool_manager():
    """studio/toolhub.py, or None on a half-updated install (the panel must still open)."""
    try:
        from studio import toolhub
        return toolhub
    except Exception:
        return None


def tools_info():
    from app.config import config

    events = []
    for line in read("tool_events.jsonl").splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    changes = [e for e in events if e.get("status") in ("switched", "error", "retry", "skipped")][-25:][::-1]
    hub = tool_manager()
    if not hub:
        return {"chains": [], "changes": changes,
                "error": "Tool manager file nahi mili. Settings mein 'Naya version download karo' dabao."}
    chains = hub.report(config.app, {"azure": config.azure, "elevenlabs": config.elevenlabs})
    voice = config.app.get("auto_voice") or "hi-IN-MadhurNeural-Male"
    for chain in chains:
        if chain["rows"] and chain["rows"][0]["id"].startswith("voice:"):
            chain["note"] = f"Voice Studio mein chuni hui: {voice}. Wo fail ho to agli awaaz."
    return {"chains": chains, "changes": changes}


def videos_list(history):
    base = os.path.join(ROOT, "storage", "tasks")
    files = glob.glob(os.path.join(base, "*", "upload.mp4"))
    files.sort(key=os.path.getmtime, reverse=True)
    out = []
    links = upload_links()
    for path in files[:24]:
        task = os.path.basename(os.path.dirname(path))
        topic = next((r["topic"] for r in reversed(history) if task in r["video"]), "")
        status = next((r["status"] for r in reversed(history) if task in r["video"]), "")
        out.append({"id": task, "topic": topic, "status": status,
                    "time": datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M"),
                    "mb": round(os.path.getsize(path) / 1048576, 1),
                    "thumb": os.path.isfile(os.path.join(os.path.dirname(path), "thumbnail.jpg")),
                    "links": links.get(path, {})})
    return out


# Settings field -> the key name it has in config.toml
APP_KEYS = {"gemini_api_key": "gemini_api_key", "upload_post_api_key": "upload_post_api_key",
            "groq_api_key": "groq_api_key", "openrouter_api_key": "openrouter_api_key",
            "cloudflare_api_key": "cloudflare_api_key", "cloudflare_account_id": "cloudflare_account_id",
            "pollinations_api_key": "pollinations_api_key", "youtube_api_key": "youtube_api_key",
            "auto_elevenlabs_voice_id": "auto_elevenlabs_voice_id", "zernio_api_key": "zernio_api_key",
            "bundle_social_api_key": "bundle_social_api_key", "bundle_social_team_id": "bundle_social_team_id",
            "postiz_api_key": "postiz_api_key", "postiz_url": "postiz_url",
            "youtube_client_id": "youtube_client_id", "youtube_client_secret": "youtube_client_secret"}
# these may hold several keys, written with commas
LIST_KEYS = {"pixabay": "pixabay_api_keys", "pexels": "pexels_api_keys", "coverr": "coverr_api_keys"}
# settings stored in their own config.toml section
SECTION_KEYS = {"azure_speech_key": ("azure", "speech_key"), "azure_speech_region": ("azure", "speech_region"),
                "elevenlabs_api_key": ("elevenlabs", "api_key")}


def get_settings():
    from app.config import config

    a = config.app
    keys = {field: (1 if a.get(name) else 0) for field, name in APP_KEYS.items()}
    keys.update({field: len([x for x in (a.get(name) or []) if x]) for field, name in LIST_KEYS.items()})
    keys.update({field: (1 if (getattr(config, section, None) or {}).get(name) else 0)
                 for field, (section, name) in SECTION_KEYS.items()})
    hub = tool_manager()
    methods = []
    if hub:
        methods = [pid.split(":", 1)[1] for pid in hub.PROVIDERS
                   if pid.startswith("upload:") and pid != "upload:manual-pack" and hub.configured(pid, a)]
        llm = any(pid.startswith("llm:") and hub.configured(pid, a) for pid in hub.PROVIDERS)
    else:
        llm = bool(a.get("gemini_api_key"))
        methods = ["upload-post"] if a.get("upload_post_api_key") else []
    return {
        "profile": a.get("upload_post_username", ""),
        "platforms": a.get("auto_platforms", ["youtube", "instagram"]),
        "privacy": a.get("auto_youtube_privacy", "private"),
        "thumbnail": bool(a.get("auto_thumbnail", False)),
        "youtube_connected": bool(a.get("youtube_refresh_token")),
        "youtube_audited": bool(a.get("youtube_api_audited")),
        "upload_methods": methods,
        "ready": {"llm": llm, "clips": any(keys[f] for f in LIST_KEYS), "upload": bool(methods)},
        "keys": keys,
    }


def save_settings(data):
    """Store what the user filled in. Returns "" or what is wrong (then nothing is saved)."""
    from app.config import config

    a = config.app

    def text(field):
        return str(data.get(field, "")).strip()

    url = text("postiz_url")
    if url and not re.match(r"^(https://|http://(localhost|127\.0\.0\.1)([:/]|$))", url):
        return "Postiz URL https:// se shuru hona chahiye"
    for field, pattern, label in (("cloudflare_account_id", r"^[A-Za-z0-9]+$", "Cloudflare Account ID"),
                                  ("azure_speech_region", r"^[A-Za-z0-9-]+$", "Azure region")):
        if text(field) and not re.match(pattern, text(field)):
            return f"{label} galat lag raha hai"
    changed = set()
    if text("profile"):
        a["upload_post_username"] = text("profile")
        changed.add("upload_post_username")
    plats = [p for p in data.get("platforms", []) if p in ("youtube", "instagram")]
    if plats:
        a["auto_platforms"] = plats
    if "thumbnail" in data:
        a["auto_thumbnail"] = bool(data["thumbnail"])
    if "youtube_audited" in data:
        a["youtube_api_audited"] = bool(data["youtube_audited"])
    if data.get("privacy") in ("private", "unlisted", "public"):
        a["auto_youtube_privacy"] = data["privacy"]
    for field, name in APP_KEYS.items():
        if text(field):
            a[name] = text(field)
            changed.add(name)
    if "upload_post_api_key" in changed:
        a["upload_post_enabled"] = True
        a.setdefault("upload_post_auto_upload", False)
    for field, name in LIST_KEYS.items():
        if text(field):
            a[name] = [k.strip() for k in data[field].split(",") if k.strip()]
            changed.add(name)
    for field, (section, name) in SECTION_KEYS.items():
        if text(field):
            getattr(config, section)[name] = text(field)
            changed.add(f"{section}.{name}")
    config.save_config()
    hub = tool_manager()
    if hub and changed:  # a new key gets a fresh chance right away
        hub.clear([pid for pid, row in hub.PROVIDERS.items() if changed & set(row[3])])
    return ""


def py_exe():
    exe = sys.executable
    if os.name == "nt" and exe.lower().endswith("pythonw.exe"):
        cand = exe[:-len("pythonw.exe")] + "python.exe"
        if os.path.isfile(cand):
            return cand
    return exe


def pump(proc):
    for line in proc.stdout:
        text = ANSI.sub("", line.rstrip())
        with LOCK:
            if text.startswith("##STEP "):
                RUN["step"] = text[7:].strip()
            RUN["log"].append(text)
            del RUN["log"][:-500]
    proc.wait()
    with LOCK:
        RUN["code"] = proc.returncode
        RUN["log"].append("--- Roka gaya ---" if RUN["stopped"] else f"--- Khatam (code {proc.returncode}) ---")


def start(action, data=None):
    data = data or {}
    flags = {"make": [], "reupload": ["--reupload"], "refill": ["--refill"], "resume": ["--resume"],
             # long videos (16:9, YouTube): same engine, separate topics/history/jobs
             "make_long": ["--long"], "reupload_long": ["--long", "--reupload"],
             "refill_long": ["--long", "--refill"], "resume_long": ["--long", "--resume"]}
    if action == "upload_video":
        task = str(data.get("id", ""))
        if not TASK_ID.match(task):
            return False
        flags["upload_video"] = ["--upload-video", task]
    if action == "revoice":
        task = str(data.get("id", ""))
        if not TASK_ID.match(task):
            return False
        flags["revoice"] = ["--revoice", task]
    if action not in flags:
        return False
    with LOCK:
        if RUN["proc"] and RUN["proc"].poll() is None:
            return False
        args = [py_exe(), os.path.join(ROOT, "auto.py")] + flags[action]
        RUN.update(log=["--- Shuru ---"], kind=action, step="", code=None, started=time.time(), stopped=False)
        extra = {"creationflags": NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        proc = subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                                encoding="utf-8", errors="replace", **extra)
        RUN["proc"] = proc
    threading.Thread(target=pump, args=(proc,), daemon=True).start()
    return True


def stop_run():
    with LOCK:
        proc = RUN["proc"]
        if not proc or proc.poll() is not None:
            return False
        RUN["stopped"] = True
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                           creationflags=NO_WINDOW)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:
        proc.kill()
    return True


def is_running():
    return bool(RUN["proc"] and RUN["proc"].poll() is None)


def schedule_info():
    if os.name != "nt":
        return {"supported": False, "active": False}
    r = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME, "/FO", "LIST", "/V"], capture_output=True,
                       text=True, errors="replace", creationflags=NO_WINDOW)
    if r.returncode != 0:
        return {"supported": True, "active": False}
    info = {"supported": True, "active": True, "next": "", "time": ""}
    for line in r.stdout.splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() in ("next run time", "naya run samay"):
            info["next"] = value.strip()
    return info


def schedule_set(time_text):
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", time_text or ""):
        return {"ok": False, "error": "Samay HH:MM mein likho, jaise 09:00"}
    if os.name != "nt":
        return {"ok": False, "error": "Roz ka schedule sirf Windows par chalta hai"}
    exe = os.path.join(ROOT, ".venv", "Scripts", "pythonw.exe")
    if not os.path.isfile(exe):
        exe = py_exe()
    command = f'"{exe}" "{os.path.join(ROOT, "auto.py")}"'
    r = subprocess.run(["schtasks", "/Create", "/F", "/SC", "DAILY", "/ST", time_text, "/TN", TASK_NAME,
                        "/TR", command], capture_output=True, text=True, errors="replace",
                       creationflags=NO_WINDOW)
    return {"ok": r.returncode == 0, "error": (r.stdout + r.stderr).strip() if r.returncode else ""}


def schedule_remove():
    if os.name != "nt":
        return {"ok": False, "error": "Windows only"}
    r = subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True, text=True,
                       errors="replace", creationflags=NO_WINDOW)
    return {"ok": r.returncode == 0, "error": (r.stdout + r.stderr).strip() if r.returncode else ""}


def make_shortcut():
    if os.name != "nt":
        return {"ok": False, "error": "Shortcut sirf Windows par banta hai"}
    try:
        from studio import branding as _b
        ico = _b.icon_file()
    except Exception:
        ico = None
    if not ico:
        ico = os.path.join(ROOT, "techsamjho.ico")
        with open(ico, "wb") as f:
            f.write(base64.b64decode(ICON_B64))
    name = re.sub(r'[\\/:*?"<>|]', "", brand()["name"]).strip() or "TechSamjho Studio"
    pythonw = os.path.join(ROOT, ".venv", "Scripts", "pythonw.exe")
    if os.path.isfile(pythonw):
        target, args = pythonw, '"' + os.path.join(ROOT, "panel.py") + '"'
    else:
        target, args = os.path.join(ROOT, "APP.bat"), ""

    def q(x):
        return "'" + x.replace("'", "''") + "'"

    ps = ("$d=[Environment]::GetFolderPath('Desktop');$p=Join-Path $d " + q(name + ".lnk") + ";"
          "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($p);"
          f"$s.TargetPath={q(target)};$s.Arguments={q(args)};$s.WorkingDirectory={q(ROOT)};"
          f"$s.IconLocation={q(ico)};$s.Description=" + q(name) + ";$s.Save();Write-Output $p")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW)
    path = r.stdout.strip()
    if r.returncode == 0 and path:
        try:
            from studio import common
            store = common.load_json("studio.json", {})
            old = store.get("shortcut")
            if old and old != path and os.path.isfile(old):
                os.remove(old)  # renamed app: remove the old-name shortcut
            store["shortcut"] = path
            common.save_json("studio.json", store)
        except Exception:
            pass
    return {"ok": r.returncode == 0, "path": path, "error": r.stderr.strip()[:300]}


def refresh_shortcut():
    """After a rename or icon change, rebuild the desktop shortcut if one was made before."""
    try:
        from studio import common
        if os.name == "nt" and common.load_json("studio.json", {}).get("shortcut"):
            make_shortcut()
    except Exception:
        pass


def open_folder(which, task=""):
    path = ROOT
    if which == "videos":
        path = os.path.join(ROOT, "storage", "tasks")
    if which == "video" and TASK_ID.match(task):
        path = os.path.join(ROOT, "storage", "tasks", task)
    if not os.path.isdir(path):
        return {"ok": False, "error": "Folder abhi nahi bana (pehle ek video banao)"}
    try:
        if os.name == "nt":
            os.startfile(path)  # noqa: S606 (fixed folders only)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True}


def self_update(skip=()):
    """Download the newest files. UPDATE.bat passes itself in skip: a running .bat must not be replaced."""
    changed, errors = [], []
    fetched = {}
    seeds = [n for n in SEED_FILES if not os.path.isfile(os.path.join(ROOT, n))]
    for name in [n for n in UPDATE_FILES + seeds if n not in skip]:
        try:
            req = urllib.request.Request(RAW + name, headers={"User-Agent": "TechSamjho-panel"})
            with urllib.request.urlopen(req, timeout=40) as resp:
                data = resp.read()
            if not data.strip():
                raise ValueError("khali file mili")
            if name.endswith(".py"):
                compile(data.decode("utf-8"), name, "exec")
            fetched[name] = data
        except Exception as exc:
            if (name in OPTIONAL_FILES or name in SEED_FILES) and "404" in str(exc):
                continue
            errors.append(f"{name}: {exc}")
    if errors:  # all or nothing, so a half-updated app is never left behind
        return {"ok": False, "error": " | ".join(errors)}
    for name, data in fetched.items():
        path = os.path.join(ROOT, *name.split("/"))
        try:
            with open(path, "rb") as f:
                same = f.read() == data
        except OSError:
            same = False
        if not same:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".new", "wb") as f:
                f.write(data)
            os.replace(path + ".new", path)
            changed.append(name)
    return {"ok": True, "changed": changed}


def free_gb():
    try:
        return round(shutil.disk_usage(ROOT).free / 1e9, 1)
    except OSError:
        return None


def safe(errors, name, fn, default):
    try:
        return fn()
    except Exception as exc:
        errors.append(f"{name}: {type(exc).__name__}: {exc}"[:200])
        return default


def state():
    errors = []
    history = safe(errors, "history", history_all, [])
    topics = safe(errors, "topics", lambda: [t.strip() for t in read("topics.txt").splitlines() if t.strip()], [])
    done = {r["topic"] for r in history if r["kind"] == "ok"}
    failed_topics = {r["topic"] for r in history if r["kind"] == "fail"} - done
    with LOCK:
        run = {"running": is_running(), "kind": RUN["kind"], "step": RUN["step"], "code": RUN["code"],
               "started": RUN["started"], "stopped": RUN["stopped"], "log": list(RUN["log"])}
    last = history[-1] if history else None
    if last and last["kind"] == "fail":
        last = {**last, "advice": safe(errors, "advice", lambda: explain(last["status"] + ": " + last["reason"]), "")}
    settings = safe(errors, "settings", get_settings, {
        "profile": "", "platforms": ["youtube", "instagram"], "privacy": "private",
        "keys": {}, "ready": {}, "upload_methods": []})
    can_re = bool(last and last["kind"] == "fail" and last["status"] == "UPLOAD_FAILED"
                  and last["video"] and os.path.isfile(last["video"]))
    return {
        "run": run, "history": history[-200:][::-1], "settings": settings, "topics": topics,
        "stats": {"uploaded": len(done), "failed": len(failed_topics), "topics_left": len(topics),
                  "can_reupload": can_re},
        "last": last, "videos": safe(errors, "videos", lambda: videos_list(history), []), "root": ROOT,
        "version": APP_VERSION, "disk_gb": free_gb(), "windows": os.name == "nt",
        "errors": errors + STUDIO["problems"], "studio": STUDIO["mods"], "brand": brand(),
    }


MOD_GET, MOD_POST, STUDIO = {}, {}, {"mods": [], "problems": [], "pages": "", "scripts": ""}


def load_studio():
    """Studio features live in the studio/ folder. If one is missing or broken the rest still work."""
    import importlib
    for name in ("branding", "voices", "trending", "clips", "analytics", "jobs", "editor", "longvideo",
                 "ytauth", "health", "topicplan", "dashboard"):
        if not os.path.isfile(os.path.join(ROOT, "studio", name + ".py")):
            continue
        try:
            mod = importlib.import_module("studio." + name)
            MOD_GET.update(getattr(mod, "GET", {}))
            MOD_POST.update(getattr(mod, "POST", {}))
            STUDIO["mods"].append(name)
        except Exception as exc:
            STUDIO["problems"].append(f"{name}: {type(exc).__name__}: {exc}"[:200])
    pages, scripts = [], []
    ui = os.path.join(ROOT, "studio", "ui")
    for name in sorted(glob.glob(os.path.join(ui, "*.html"))):
        pages.append(read(name))
    for name in sorted(glob.glob(os.path.join(ui, "*.js"))):
        scripts.append(read(name).replace("</script", "<\\/script"))
    STUDIO["pages"] = "\n".join(pages)
    STUDIO["scripts"] = "\n".join(f"<script>\n{x}\n</script>" for x in scripts)


def bootstrap_studio():
    """Older installs lack newer files (the old Update button did not know them). Fetch only what is missing."""
    for name in STUDIO_FILES + SEED_FILES:
        path = os.path.join(ROOT, *name.split("/"))
        if os.path.isfile(path):
            continue
        try:
            req = urllib.request.Request(RAW + name, headers={"User-Agent": "TechSamjho-panel"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = resp.read()
            if not data.strip():
                continue
            if name.endswith(".py"):
                compile(data.decode("utf-8"), name, "exec")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".new", "wb") as f:
                f.write(data)
            os.replace(path + ".new", path)
        except urllib.error.HTTPError:
            continue  # this file is not on GitHub (yet): that feature stays off
        except Exception:
            break  # no internet: try again next start


def brand():
    try:
        from studio import branding
        return branding.info()
    except Exception:
        return {"name": "TechSamjho Studio", "custom_icon": False}


def render_page():
    import html as _html
    name = _html.escape(brand()["name"])
    return (PAGE.replace("__APPNAME__", name).replace("<!--STUDIO_PAGES-->", STUDIO["pages"])
            .replace("<!--STUDIO_SCRIPTS-->", STUDIO["scripts"]))


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def handle_error(self, request, client_address):
        # The browser drops video connections when you seek or reload; that is normal.
        if isinstance(sys.exc_info()[1], (ConnectionError, BrokenPipeError, OSError)):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_bytes(self, body, ctype, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data, code=200):
        self.send_bytes(json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", code)

    def local_only(self):
        # Block web pages from other sites from driving this panel.
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin", "")
        return host in (f"127.0.0.1:{PORT}", f"localhost:{PORT}") and origin in (
            "", f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")

    def do_GET(self):
        try:
            self._get()
        except (ConnectionError, BrokenPipeError):
            pass
        except Exception as exc:
            try:
                self.send_json({"error": f"{type(exc).__name__}: {exc}"[:300]}, 500)
            except Exception:
                pass

    def _get(self):
        if not self.local_only():
            return self.send_json({"error": "forbidden"}, 403)
        path, _, query = self.path.partition("?")
        params = dict(parse_qsl(query, keep_blank_values=True))
        if path == "/":
            self.send_response(200)
            body = render_page().encode("utf-8")
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "script-src 'self' 'unsafe-inline'; img-src 'self' data: " + MEDIA_HOSTS + "; "
                             "media-src 'self' blob: " + MEDIA_HOSTS)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if path in ("/logo.png", "/favicon.ico"):
            try:
                from studio import branding
                custom = branding.logo_bytes()
            except Exception:
                custom = None
            if custom:
                return self.send_bytes(custom, "image/png")
            if path == "/logo.png":
                return self.send_bytes(base64.b64decode(LOGO_B64), "image/png")
            return self.send_bytes(base64.b64decode(ICON_B64), "image/x-icon")
        if path in MOD_GET:
            return self.send_module(MOD_GET[path](params))
        if path == "/api/state":
            return self.send_json(state())
        if path == "/api/schedule":
            return self.send_json(schedule_info())
        if path == "/api/tools":
            return self.send_json(tools_info())
        if path == "/thumb":
            task = params.get("id", "")
            file = os.path.join(ROOT, "storage", "tasks", task, "thumbnail.jpg")
            if not TASK_ID.match(task) or not os.path.isfile(file):
                return self.send_json({"error": "no thumbnail"}, 404)
            with open(file, "rb") as f:
                return self.send_bytes(f.read(), "image/jpeg")
        if path == "/api/alive":
            return self.alive()
        if path == "/video":
            return self.video(params)
        self.send_json({"error": "not found"}, 404)

    def send_module(self, result):
        if isinstance(result, tuple):
            return self.send_bytes(result[0], result[1])
        return self.send_json(result)

    def alive(self):
        """Held open by the window; when it closes the panel knows it can stop."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        with LOCK:
            LIVE["clients"] += 1
            LIVE["ever"] = True
        try:
            while True:
                self.wfile.write(b": ping\n\n")
                self.wfile.flush()
                time.sleep(4)
        except Exception:
            pass
        finally:
            with LOCK:
                LIVE["clients"] -= 1
                if LIVE["clients"] <= 0:
                    LIVE["zero_since"] = time.time()

    def video(self, params):
        task = params.get("id", "")
        name = params.get("f", "upload.mp4")
        if not re.match(r"^(upload|upload-original|edit-\d+|final-[\w.-]+)\.mp4$", name):
            return self.send_json({"error": "no video"}, 404)
        path = os.path.join(ROOT, "storage", "tasks", task, name)
        if not TASK_ID.match(task) or not os.path.isfile(path):
            return self.send_json({"error": "no video"}, 404)
        size = os.path.getsize(path)
        start_b, end_b = 0, size - 1
        rng = self.headers.get("Range", "")
        if rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            start_b = int(a or 0)
            end_b = min(int(b), size - 1) if b else size - 1
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end_b - start_b + 1))
        if params.get("dl"):
            self.send_header("Content-Disposition", 'attachment; filename="techsamjho-short.mp4"')
        if rng:
            self.send_header("Content-Range", f"bytes {start_b}-{end_b}/{size}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start_b)
            left = end_b - start_b + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def do_POST(self):
        if not self.local_only():
            return self.send_json({"error": "forbidden"}, 403)
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length > 8_000_000:
            return self.send_json({"error": "too large"}, 413)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self.send_json({"error": "bad json"}, 400)
        path = self.path
        try:
            if path in MOD_POST:
                result = MOD_POST[path](data)
                if path.startswith("/api/branding") and isinstance(result, dict) and result.get("ok"):
                    refresh_shortcut()
                return self.send_module(result)
            if path == "/api/run":
                ok = start(data.get("action", "make"), data)
                return self.send_json({"ok": ok, "message": "" if ok else "Pehle se kaam chal raha hai"})
            if path == "/api/stop":
                return self.send_json({"ok": stop_run()})
            if path == "/api/topics":
                lines = [t.strip() for t in str(data.get("text", "")).splitlines() if t.strip()]
                with open(os.path.join(ROOT, "topics.txt"), "w", encoding="utf-8") as f:
                    f.write("\n".join(lines) + ("\n" if lines else ""))
                return self.send_json({"ok": True, "count": len(lines)})
            if path == "/api/settings":
                problem = save_settings(data)
                return self.send_json({"ok": not problem, "error": problem})
            if path == "/api/open":
                return self.send_json(open_folder(data.get("which", "app"), data.get("id", "")))
            if path == "/api/shortcut":
                return self.send_json(make_shortcut())
            if path == "/api/schedule":
                if data.get("action") == "remove":
                    return self.send_json(schedule_remove())
                return self.send_json(schedule_set(data.get("time", "")))
            if path == "/api/update":
                return self.send_json(self_update())
            if path == "/api/restart":
                self.send_json({"ok": True})
                threading.Thread(target=restart_panel, daemon=True).start()
                return
            if path == "/api/quit":
                if is_running() and not data.get("force"):
                    return self.send_json({"ok": False, "message": "Kaam chal raha hai"})
                stop_run()
                self.send_json({"ok": True})
                threading.Thread(target=lambda: (time.sleep(0.5), os._exit(0)), daemon=True).start()
                return
        except Exception as exc:
            return self.send_json({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}, 500)
        self.send_json({"error": "not found"}, 404)


def restart_panel():
    time.sleep(0.6)
    extra = {"creationflags": NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    subprocess.Popen([sys.executable, os.path.join(ROOT, "panel.py"), "--no-window", "--watch"], cwd=ROOT, **extra)
    os._exit(0)


def find_browser():
    env = os.environ
    names = []
    for base in (env.get("ProgramFiles(x86)"), env.get("ProgramFiles"), env.get("LocalAppData")):
        if base:
            names += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                      os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    names += [shutil.which(n) or "" for n in ("msedge", "chrome", "google-chrome", "chromium")]
    return next((p for p in names if p and os.path.isfile(p)), "")


def open_window():
    exe = find_browser()
    if not exe:
        webbrowser.open(URL)
        return
    profile = os.path.join(ROOT, ".panel-profile")
    subprocess.Popen([exe, f"--app={URL}", "--window-size=1260,840", f"--user-data-dir={profile}",
                      "--no-first-run", "--no-default-browser-check"])


def watchdog():
    last = time.time()
    while True:
        time.sleep(3)
        now = time.time()
        if now - last > 10:  # the PC was asleep: give the window time to reconnect
            with LOCK:
                LIVE["zero_since"] = now
        last = now
        with LOCK:
            idle = LIVE["ever"] and LIVE["clients"] <= 0 and now - LIVE["zero_since"] > 25
        if idle and not is_running():
            os._exit(0)


def main():
    bootstrap_studio()
    load_studio()
    server = None
    for _ in range(25):  # after a restart the old panel may need a moment to free the port
        try:
            server = QuietServer(("127.0.0.1", PORT), Handler)
            break
        except OSError:
            if "--no-window" not in sys.argv and _ == 0:
                break
            time.sleep(0.4)
    if server is None:  # already running: just show its window
        if "--no-window" not in sys.argv:
            open_window()
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()
    watch = "--no-window" not in sys.argv or "--watch" in sys.argv
    if "--no-window" not in sys.argv:
        print("TechSamjho Studio chal raha hai. Window band karoge to ye bhi band ho jayega.", flush=True)
        open_window()
    if watch:
        threading.Thread(target=watchdog, daemon=True).start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


ICON_B64 = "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"
LOGO_B64 = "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"
PAGE = r'''<!doctype html>
<html lang="hi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__APPNAME__</title>
<link rel="icon" href="/favicon.ico">
<script>try{var t=localStorage.getItem("studio-theme");if(t==="dark")document.documentElement.setAttribute("data-theme","dark")}catch(e){}</script>
<style>
:root{
  color-scheme:light;
  --bg:#F7F8FC; --side:#FFFFFF; --card:#FFFFFF; --card2:#FFFFFF; --line:#E8EAF0; --line2:#DADDE8;
  --ink:#171923; --mut:#737B8C; --dim:#9AA1B2;
  --acc:#5267E8; --vio:#7655F5; --ok:#16A37A; --bad:#E5484D; --warn:#C98A04;
  --acc-rgb:82,103,232; --vio-rgb:118,85,245; --ok-rgb:22,163,122; --bad-rgb:229,72,77; --warn-rgb:201,138,4;
  --grad:linear-gradient(135deg,#5267E8,#7655F5); --on-grad:#fff; --on-ok:#fff; --chart:#5267E8;
  --hover:#F2F3FB; --chip:#EEF0FB; --chip2:#EEF0FB; --btn:#FFFFFF; --in:#FFFFFF; --code:#F1F3FA;
  --seg:#F0F2F8; --seg-on:#FFFFFF; --seg-on-ink:#171923; --seg-shadow:0 1px 3px rgba(23,25,35,.12);
  --tog:#FFFFFF; --step:#FBFBFE; --toast:#FFFFFF; --row-hover:rgba(82,103,232,.04);
  --bad-ink:#C23B45; --warn-ink:#8A5A00; --ok-ink:#0E7A5A; --ink2:#4A5163;
  --pop-shadow:0 12px 34px rgba(23,25,35,.16); --shadow:0 1px 2px rgba(23,25,35,.04),0 8px 24px rgba(23,25,35,.05);
  --brand-shadow:0 0 0 1px var(--line2),0 6px 16px rgba(118,85,245,.22);
  --nav-on-bg:#EEEBFF; --nav-on-ink:#4B34D8; --nav-on-line:transparent; --hov-filter:brightness(.97);
  --glow1:.07; --glow2:.04; --hero:linear-gradient(135deg,#EEF0FF,#F3EEFF 60%,#FFFFFF);
  --r:14px; --font:"Inter","Segoe UI Variable Text","Segoe UI","Nirmala UI","Noto Sans Devanagari",system-ui,sans-serif;
  --mono:"Cascadia Mono",Consolas,"Nirmala UI",monospace;
}
/* classic dark theme (toggle in the sidebar) */
:root[data-theme="dark"]{
  color-scheme:dark;
  --bg:#0a0b13; --side:#0e0f1a; --card:#141626; --card2:#1a1d31; --line:#252947; --line2:#323761;
  --ink:#eceefb; --mut:#8e93b8; --dim:#5f6490;
  --acc:#22d3ee; --vio:#8b5cf6; --ok:#34d399; --bad:#fb7185; --warn:#fbbf24;
  --acc-rgb:34,211,238; --vio-rgb:139,92,246; --ok-rgb:52,211,153; --bad-rgb:251,113,133; --warn-rgb:251,191,36;
  --grad:linear-gradient(135deg,#22d3ee,#8b5cf6); --on-grad:#06101c; --on-ok:#04150e; --chart:#12a9c4;
  --hover:#171a2e; --chip:#1c2040; --chip2:#232748; --btn:#252a4a; --in:#0b0d19; --code:#0b0d19;
  --seg:#0d0f1d; --seg-on:#262b50; --seg-on-ink:#fff; --seg-shadow:none;
  --tog:#0f1120; --step:rgba(10,11,19,.55); --toast:#1d2140; --row-hover:rgba(255,255,255,.02);
  --bad-ink:#ffb7c1; --warn-ink:#f5deaa; --ok-ink:#c9f5e3; --ink2:#c4c8e6;
  --pop-shadow:0 12px 34px rgba(0,0,0,.45); --shadow:none;
  --brand-shadow:0 0 0 1px var(--line2),0 6px 20px rgba(139,92,246,.35);
  --nav-on-bg:linear-gradient(135deg,rgba(34,211,238,.13),rgba(139,92,246,.16)); --nav-on-ink:#fff; --nav-on-line:var(--line2); --hov-filter:brightness(1.15);
  --glow1:.13; --glow2:.08; --hero:linear-gradient(135deg,rgba(34,211,238,.10),rgba(139,92,246,.14) 55%,rgba(20,22,38,.9));
}
*{box-sizing:border-box}
[hidden]{display:none!important}
html,body{height:100%}
body{margin:0;background:radial-gradient(1200px 600px at 85% -10%,rgba(var(--vio-rgb),var(--glow1)),transparent 60%),radial-gradient(900px 500px at 0% 110%,rgba(var(--acc-rgb),var(--glow2)),transparent 60%),var(--bg);
  color:var(--ink);font:14.5px/1.5 var(--font);-webkit-font-smoothing:antialiased}
button,input,select,textarea{font:inherit;color:inherit}
a{color:var(--acc)}
.app{display:grid;grid-template-columns:232px 1fr;height:100vh}
/* sidebar */
.side{background:var(--side);border-right:1px solid var(--line);display:flex;flex-direction:column;padding:18px 14px;gap:6px;overflow:auto}
.brand{display:flex;gap:11px;align-items:center;padding:4px 8px 18px}
.brand img{width:40px;height:40px;border-radius:12px;box-shadow:var(--brand-shadow)}
.brand b{display:block;font-size:16px;letter-spacing:.2px}
.brand small{color:var(--mut);font-size:12px}
.nav a{display:flex;align-items:center;gap:11px;padding:10px 12px;border-radius:11px;color:var(--mut);text-decoration:none;font-weight:600;cursor:pointer;border:1px solid transparent;transition:.15s}
.nav a svg{width:19px;height:19px;flex:none;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.nav a:hover{background:var(--hover);color:var(--ink)}
.nav a.on{background:var(--nav-on-bg);color:var(--nav-on-ink);border-color:var(--nav-on-line)}
.nav a .n{margin-left:auto;font-size:11px;background:var(--chip2);color:var(--mut);border-radius:20px;padding:1px 8px}
.side-foot{margin-top:auto;padding:12px 8px 2px;border-top:1px solid var(--line);display:grid;gap:8px}
.pill{display:inline-flex;align-items:center;gap:8px;border-radius:20px;padding:6px 12px;background:var(--hover);border:1px solid var(--line);font-size:12.5px;font-weight:600;width:max-content}
.dot{width:9px;height:9px;border-radius:50%;background:var(--dim)}
.pill.run .dot{background:var(--acc);box-shadow:0 0 0 0 rgba(var(--acc-rgb),.7);animation:pulse 1.4s infinite}
.pill.ok .dot{background:var(--ok)} .pill.bad .dot{background:var(--bad)}
@keyframes pulse{70%{box-shadow:0 0 0 9px rgba(var(--acc-rgb),0)}100%{box-shadow:0 0 0 0 rgba(var(--acc-rgb),0)}}
.side-foot small{color:var(--dim);font-size:11.5px}
/* main */
main{overflow:auto;padding:26px 32px 60px;scroll-behavior:smooth}
.wrap{max-width:1080px;margin:auto}
.top{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;margin-bottom:20px;flex-wrap:wrap}
.top h1{margin:0;font-size:25px;letter-spacing:.1px}
.top p{margin:3px 0 0;color:var(--mut)}
.banner{display:none;margin-bottom:16px;padding:12px 16px;border-radius:12px;background:rgba(var(--bad-rgb),.12);border:1px solid rgba(var(--bad-rgb),.4);color:var(--bad-ink)}
.banner.show{display:block}
.page{display:none;animation:fade .25s ease}
.page.on{display:block}
@keyframes fade{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
.card{background:linear-gradient(180deg,var(--card2),var(--card));border:1px solid var(--line);border-radius:var(--r);padding:18px 20px;margin-bottom:16px;box-shadow:var(--shadow)}
.card h2{margin:0 0 3px;font-size:15.5px}
.card .sub{margin:0 0 14px;color:var(--mut);font-size:13px}
.grid{display:grid;gap:16px}
.g2{grid-template-columns:1fr 1fr}.g4{grid-template-columns:repeat(4,1fr)}.g3{grid-template-columns:repeat(3,1fr)}
@media(max-width:1000px){.g4{grid-template-columns:1fr 1fr}.g2,.g3{grid-template-columns:1fr}}
/* mobile: the sidebar becomes a drawer opened from a top bar */
.mbar,.scrim{display:none}
@media(max-width:900px){
  .app{grid-template-columns:1fr;grid-template-rows:auto minmax(0,1fr);height:100vh;height:100dvh}
  .mbar{display:flex;align-items:center;gap:12px;padding:10px 14px;background:var(--side);border-bottom:1px solid var(--line);z-index:30}
  .mbar .burger{width:44px;height:44px;border-radius:12px;border:1px solid var(--line2);background:var(--btn);display:grid;place-items:center;cursor:pointer;padding:0;flex:none}
  .mbar .burger svg{width:22px;height:22px;stroke:var(--ink);fill:none;stroke-width:2;stroke-linecap:round}
  .mbar b{font-size:16px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.mbar .pill{margin-left:auto;flex:none}
  .side{position:fixed;top:0;bottom:0;left:0;width:min(84vw,300px);z-index:60;transform:translateX(-104%);transition:transform .22s ease;box-shadow:var(--pop-shadow);visibility:hidden}
  .side.open{transform:none;visibility:visible}
  .scrim{display:block;position:fixed;inset:0;background:rgba(10,12,24,.45);z-index:55;opacity:0;pointer-events:none;transition:opacity .2s}
  .scrim.show{opacity:1;pointer-events:auto}
  main{padding:16px 14px 60px}.g4{grid-template-columns:1fr 1fr}
}
@media(max-width:560px){#page-history .card{overflow-x:auto}.g4{grid-template-columns:1fr}.top h1{font-size:21px}.card{padding:15px 14px}.hero{padding:18px 16px}}
/* hero */
.hero{position:relative;overflow:hidden;border:1px solid var(--line2);background:var(--hero);border-radius:18px;padding:24px 26px;margin-bottom:16px}
.hero:after{content:"";position:absolute;right:-60px;top:-60px;width:240px;height:240px;border-radius:50%;background:var(--grad);opacity:.12;filter:blur(30px)}
.hero h2{margin:0 0 4px;font-size:21px}.hero p{margin:0 0 16px;color:var(--ink2);max-width:560px}
.btns{display:flex;gap:10px;flex-wrap:wrap;align-items:center;position:relative;z-index:1}
.btn{border:0;border-radius:12px;padding:11px 18px;font-weight:700;cursor:pointer;display:inline-flex;gap:8px;align-items:center;transition:transform .12s,filter .12s,opacity .12s;background:var(--btn);color:var(--ink);border:1px solid var(--line2)}
.btn:hover:not(:disabled){filter:var(--hov-filter);transform:translateY(-1px)}
.btn:active:not(:disabled){transform:none}
a.btn{text-decoration:none}
.btn:disabled{opacity:.45;cursor:not-allowed}
.busy{opacity:.6;pointer-events:none;cursor:progress}.btn.busy::after{content:" …"}
.btn.pri{background:var(--grad);color:var(--on-grad);border:0;box-shadow:0 8px 24px rgba(var(--acc-rgb),.25)}
.btn.bad{background:rgba(var(--bad-rgb),.15);color:var(--bad-ink);border-color:rgba(var(--bad-rgb),.5)}
.btn.sm{padding:7px 12px;font-size:13px;border-radius:10px}
.btn svg{width:17px;height:17px;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
/* stepper */
.steps{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin-top:20px;position:relative;z-index:1}
.step{background:var(--step);border:1px solid var(--line);border-radius:12px;padding:10px 12px;display:flex;gap:10px;align-items:center;min-width:0}
.step i{width:26px;height:26px;border-radius:50%;display:grid;place-items:center;flex:none;font-style:normal;font-size:12px;font-weight:800;background:var(--chip2);color:var(--mut);border:1px solid var(--line2)}
.step span{font-size:12.5px;font-weight:600;color:var(--mut);line-height:1.25}
.step.done{border-color:rgba(var(--ok-rgb),.4)} .step.done i{background:var(--ok);color:var(--on-ok);border-color:var(--ok)} .step.done span{color:var(--ok-ink)}
.step.active{border-color:var(--acc);box-shadow:0 0 0 3px rgba(var(--acc-rgb),.12)} .step.active i{background:var(--acc);color:var(--on-grad);border-color:var(--acc);animation:pulse 1.4s infinite} .step.active span{color:var(--ink)}
.step.fail{border-color:rgba(var(--bad-rgb),.6)} .step.fail i{background:var(--bad);color:var(--on-ok);border-color:var(--bad)} .step.fail span{color:var(--bad-ink)}
@media(max-width:900px){.steps{grid-template-columns:1fr 1fr}}
.stepnote{margin:10px 2px 0;color:var(--mut);font-size:13px;position:relative;z-index:1}
/* stats */
.stat{padding:16px 18px;margin:0}
.stat .k{color:var(--mut);font-size:12.5px;font-weight:600;text-transform:uppercase;letter-spacing:.6px}
.stat .v{font-size:30px;font-weight:800;margin-top:2px;line-height:1.15}
.stat .s{color:var(--dim);font-size:12.5px;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.v.ok{color:var(--ok)}.v.bad{color:var(--bad)}.v.acc{color:var(--acc)}
/* lists */
.check{display:flex;align-items:center;gap:11px;padding:9px 0;border-bottom:1px solid var(--line)}
.check:last-child{border-bottom:0}
.check .ic{width:22px;height:22px;border-radius:50%;display:grid;place-items:center;font-size:12px;font-weight:800;flex:none}
.ic.ok{background:rgba(var(--ok-rgb),.18);color:var(--ok)}.ic.no{background:rgba(var(--bad-rgb),.18);color:var(--bad)}.ic.opt{background:var(--chip2);color:var(--mut)}
.check b{font-weight:650}.check small{display:block;color:var(--mut);font-size:12.5px}
.check a{margin-left:auto;font-size:12.5px;font-weight:600;white-space:nowrap}
.badge{display:inline-block;border-radius:20px;padding:2px 10px;font-size:12px;font-weight:700;border:1px solid}
.badge.ok{color:var(--ok);background:rgba(var(--ok-rgb),.12);border-color:rgba(var(--ok-rgb),.4)}
.badge.fail{color:var(--bad);background:rgba(var(--bad-rgb),.12);border-color:rgba(var(--bad-rgb),.4)}
.badge.info{color:var(--mut);background:var(--chip);border-color:var(--line2)}
.badge.warn{color:var(--warn);background:rgba(var(--warn-rgb),.1);border-color:rgba(var(--warn-rgb),.4)}
.hint{padding:10px 13px;border-radius:11px;background:rgba(var(--warn-rgb),.08);border:1px solid rgba(var(--warn-rgb),.35);color:var(--warn-ink);font-size:13.5px;margin-top:10px}
.empty{padding:30px 10px;text-align:center;color:var(--mut)}
.empty b{display:block;color:var(--ink);font-size:15px;margin-bottom:4px}
/* log */
.log{background:#07080f;border:1px solid var(--line);border-radius:12px;padding:12px 14px;font:12.5px/1.55 var(--mono);height:300px;overflow:auto;white-space:pre-wrap;word-break:break-word}
.log.big{height:min(56vh,560px)}
.log div{padding:0 2px}
.log .e{color:#ff9aa8}.log .g{color:#7ee8b8}.log .w{color:#f7d57a}.log .c{color:#7fe3f5}.log .m{color:#6f74a0}
.tools{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
.seg{display:inline-flex;background:var(--seg);border:1px solid var(--line);border-radius:11px;padding:3px}
.seg button{border:0;background:transparent;color:var(--mut);padding:6px 13px;border-radius:8px;cursor:pointer;font-weight:650}
.seg button.on{background:var(--seg-on);color:var(--seg-on-ink);box-shadow:var(--seg-shadow)}
.chk{display:inline-flex;gap:7px;align-items:center;color:var(--mut);cursor:pointer;user-select:none}
/* forms */
label.f{display:block;font-weight:650;margin:0 0 5px}
.in,textarea.in,select.in{width:100%;background:var(--in);border:1px solid var(--line2);border-radius:10px;padding:9px 12px;outline:0;transition:.15s}
.in:focus{border-color:var(--acc);box-shadow:0 0 0 3px rgba(var(--acc-rgb),.14)}
textarea.in{min-height:340px;resize:vertical;line-height:1.7}
.row{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.row>.grow{flex:1;min-width:200px}
.toggle{display:inline-flex;gap:10px;align-items:center;padding:10px 14px;border:1px solid var(--line2);border-radius:12px;cursor:pointer;background:var(--tog);font-weight:650;user-select:none}
.toggle input{accent-color:var(--acc);width:17px;height:17px}
.toggle:has(input:checked){border-color:var(--acc);background:rgba(var(--acc-rgb),.08)}
.keyrow{display:grid;grid-template-columns:1.1fr 1.4fr auto;gap:12px;align-items:center;padding:10px 0;border-bottom:1px solid var(--line)}
.keyrow:last-child{border-bottom:0}.keyrow small{display:block;color:var(--mut);font-size:12.5px}
@media(max-width:760px){.keyrow{grid-template-columns:1fr}}
.savebar{position:sticky;bottom:0;margin:0 -8px;padding:12px 8px;background:linear-gradient(0deg,var(--bg) 60%,transparent);display:flex;gap:10px;align-items:center;z-index:5}
/* table */
.tbl{width:100%;border-collapse:collapse}
.tbl th{text-align:left;color:var(--mut);font-size:12px;text-transform:uppercase;letter-spacing:.5px;padding:8px 10px;border-bottom:1px solid var(--line2)}
.tbl td{padding:11px 10px;border-bottom:1px solid var(--line);vertical-align:top}
.tbl tr:hover td{background:var(--row-hover)}
.tbl .t{max-width:380px}.tbl .why{color:var(--bad-ink);font-size:12.5px;margin-top:3px;word-break:break-word}.tbl .adv{color:var(--warn-ink);font-size:12.5px;margin-top:3px}
.when{color:var(--mut);white-space:nowrap;font-size:13px}
/* videos */
.vgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:14px}
.vcard{background:var(--card2);border:1px solid var(--line);border-radius:14px;overflow:hidden;display:flex;flex-direction:column}
.vcard .th{position:relative;aspect-ratio:9/14;background:#05060c;cursor:pointer}
.vcard video{width:100%;height:100%;object-fit:cover;display:block;pointer-events:none}
.vcard .play{position:absolute;inset:0;display:grid;place-items:center;background:linear-gradient(0deg,rgba(0,0,0,.45),transparent 50%)}
.vcard .play span{width:46px;height:46px;border-radius:50%;background:rgba(255,255,255,.18);backdrop-filter:blur(6px);display:grid;place-items:center;border:1px solid rgba(255,255,255,.35)}
.vcard .meta{padding:10px 12px;display:grid;gap:6px}.vcard .meta b{font-size:13.5px;line-height:1.35;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.vcard .meta small{color:var(--mut)}
.vcard .acts{display:flex;gap:6px;padding:0 10px 10px}
.mini-video{display:flex;gap:16px;align-items:center}.mini-video video{width:112px;border-radius:12px;background:#000;aspect-ratio:9/14;object-fit:cover}
/* help */
details{background:var(--card2);border:1px solid var(--line);border-radius:12px;margin-bottom:10px;padding:2px 16px}
summary{cursor:pointer;padding:12px 0;font-weight:650;list-style:none;display:flex;justify-content:space-between;gap:10px}
summary::after{content:"+";color:var(--acc);font-weight:800}details[open] summary::after{content:"−"}
details .body{padding:0 0 14px;color:var(--ink2)}details .body li{margin:4px 0}
code{background:var(--code);border:1px solid var(--line);border-radius:6px;padding:1px 6px;font:12.5px var(--mono)}
/* toast + dialog */
.toasts{position:fixed;right:20px;bottom:20px;display:grid;gap:10px;z-index:50}
.toast{background:var(--toast);border:1px solid var(--line2);border-left:4px solid var(--acc);border-radius:12px;padding:11px 16px;box-shadow:var(--pop-shadow);max-width:380px;animation:fade .2s}
.toast.ok{border-left-color:var(--ok)}.toast.bad{border-left-color:var(--bad)}
dialog{background:var(--card2);color:var(--ink);border:1px solid var(--line2);border-radius:16px;padding:22px;max-width:440px;width:calc(100% - 40px)}
dialog::backdrop{background:rgba(3,4,10,.7);backdrop-filter:blur(3px)}
dialog h3{margin:0 0 6px}dialog p{margin:0 0 18px;color:var(--mut)}
dialog .btns{justify-content:flex-end}
dialog.player{max-width:430px;padding:12px}dialog.player video{width:100%;max-height:78vh;border-radius:12px;background:#000;display:block}
.muted{color:var(--mut)}.mono{font-family:var(--mono)}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
/* reusable components (Editor, Analytics, Long video) */
.tbar{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:0 0 16px}.tbar .grow{flex:1;min-width:180px}
.switch{display:inline-flex;gap:10px;align-items:center;cursor:pointer;user-select:none;color:var(--mut);font-weight:600}
.switch input{appearance:none;-webkit-appearance:none;width:40px;height:23px;border-radius:20px;background:var(--line2);position:relative;transition:background .2s;cursor:pointer;flex:none;margin:0}
.switch input:after{content:"";position:absolute;top:3px;left:3px;width:17px;height:17px;border-radius:50%;background:#fff;transition:left .2s;box-shadow:0 1px 3px rgba(0,0,0,.3)}
.switch input:checked{background:var(--acc)}.switch input:checked:after{left:20px}.switch input:disabled{opacity:.45;cursor:not-allowed}
.rng{-webkit-appearance:none;appearance:none;width:100%;height:6px;border-radius:6px;outline:0;margin:10px 0;cursor:pointer;background:linear-gradient(90deg,var(--acc) var(--p,50%),var(--line) var(--p,50%))}
.rng::-webkit-slider-thumb{-webkit-appearance:none;width:20px;height:20px;border-radius:50%;background:#fff;border:2px solid var(--acc);box-shadow:0 2px 6px rgba(var(--acc-rgb),.35)}
.rng::-moz-range-thumb{width:16px;height:16px;border-radius:50%;background:#fff;border:2px solid var(--acc)}
.rng:focus-visible{outline:2px solid var(--acc);outline-offset:4px}
@media(pointer:coarse){.rng::-webkit-slider-thumb{width:26px;height:26px}.rng{height:8px;margin:14px 0}}
.fld{display:flex;justify-content:space-between;align-items:baseline;gap:8px;font-weight:650}.fld output,.fld .val{font-weight:700;color:var(--acc);font-variant-numeric:tabular-nums;background:rgba(var(--acc-rgb),.10);border-radius:8px;padding:1px 9px;font-size:12.5px}
.iconbox{width:40px;height:40px;border-radius:12px;display:grid;place-items:center;flex:none;background:rgba(var(--acc-rgb),.10);color:var(--acc)}
.iconbox svg{width:20px;height:20px;stroke:currentColor;fill:none;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.iconbox.vio{background:rgba(var(--vio-rgb),.12);color:var(--vio)}.iconbox.ok{background:rgba(var(--ok-rgb),.12);color:var(--ok)}.iconbox.bad{background:rgba(var(--bad-rgb),.12);color:var(--bad)}.iconbox.warn{background:rgba(var(--warn-rgb),.14);color:var(--warn)}
.ibtn{width:36px;height:36px;border-radius:10px;border:1px solid var(--line2);background:var(--btn);color:var(--ink);display:inline-grid;place-items:center;cursor:pointer;padding:0;transition:filter .12s,transform .12s}
.ibtn:hover:not(:disabled){filter:var(--hov-filter)}.ibtn:disabled{opacity:.4;cursor:not-allowed}.ibtn svg{width:17px;height:17px;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.ibtn.bad{color:var(--bad);border-color:rgba(var(--bad-rgb),.4)}
.spin{width:16px;height:16px;border-radius:50%;border:2px solid rgba(var(--acc-rgb),.25);border-top-color:var(--acc);animation:spin .8s linear infinite;display:inline-block}
@keyframes spin{to{transform:rotate(360deg)}}
.theme-btn{justify-content:center;width:100%}
</style>
</head>
<body>
<div class="app">
  <header class="mbar"><button class="burger" id="menuBtn" aria-label="Menu kholo" aria-controls="side" aria-expanded="false"><svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h16"/></svg></button><b id="mTitle"></b><div class="pill" id="runPill2"><i class="dot"></i><span id="runText2">Khali</span></div></header>
  <aside class="side" id="side">
    <div class="brand"><img src="/logo.png" id="brandImg" alt=""><div><b id="brandName">__APPNAME__</b><small>Shorts Studio</small></div></div>
    <nav class="nav" id="nav"></nav>
    <div class="side-foot">
      <div class="pill" id="runPill"><i class="dot"></i><span id="runText">Khali</span></div>
      <button class="btn sm theme-btn" id="themeBtn" type="button" aria-pressed="false">Dark mode</button>
      <small id="verText"></small>
    </div>
  </aside>
  <div class="scrim" id="scrim"></div>
  <main>
    <div class="wrap">
      <div class="top"><div><h1 id="pageTitle"></h1><p id="pageSub"></p></div><div class="btns" id="topActions"></div></div>
      <div class="banner" id="banner"></div>

      <!-- HOME -->
      <section class="page" id="page-home">
        <div class="hero">
          <h2>Ek click mein poora video</h2>
          <p>Topic chunna, script, Hindi awaaz, clips, captions aur YouTube + Instagram upload. Sab apne aap.</p>
          <div class="btns">
            <button class="btn pri" id="btnMake"><svg viewBox="0 0 24 24"><path d="M6 4l14 8-14 8z"/></svg>Video banao + Upload karo</button>
            <button class="btn" id="btnRe" title="Sirf pichla fail hua upload dobara bhejta hai">Sirf dobara upload</button>
            <button class="btn bad" id="btnStop" hidden>Roko</button>
          </div>
          <div class="steps" id="stepsHome"></div>
          <div class="stepnote" id="stepNote"></div>
        </div>
        <div class="grid g4" style="margin-bottom:16px">
          <div class="card stat"><div class="k">Upload hue</div><div class="v ok" id="stUp">0</div><div class="s">Ab tak kul</div></div>
          <div class="card stat"><div class="k">Fail hue</div><div class="v bad" id="stFail">0</div><div class="s">Jo abhi tak nahi gaye</div></div>
          <div class="card stat"><div class="k">Topics bache</div><div class="v acc" id="stTop">0</div><div class="s" id="stTopSub"></div></div>
          <div class="card stat"><div class="k">Agla topic</div><div class="v" style="font-size:16px;line-height:1.4;min-height:44px" id="stNext">-</div><div class="s">Ye banega agli baar</div></div>
        </div>
        <div class="grid g2">
          <div>
            <div class="card"><h2>Tayyari check</h2><p class="sub">Sab hara ho to video banane ke liye tayyar ho.</p><div id="checklist"></div></div>
          </div>
          <div>
            <div class="card"><h2>Aakhri kaam</h2><p class="sub">Sabse naya result.</p><div id="lastBox"></div></div>
            <div class="card"><h2>Naya video</h2><p class="sub">Sabse naya bana hua video.</p><div id="homeVideo"></div></div>
          </div>
        </div>
      </section>

      <!-- RUN -->
      <section class="page" id="page-run">
        <div class="card">
          <div class="btns" style="margin-bottom:14px">
            <button class="btn pri" id="btnMake2"><svg viewBox="0 0 24 24"><path d="M6 4l14 8-14 8z"/></svg>Video banao + Upload karo</button>
            <button class="btn" id="btnRe2">Sirf dobara upload</button>
            <button class="btn bad" id="btnStop2" hidden>Roko</button>
          </div>
          <div class="steps" id="stepsRun" style="margin-top:0"></div>
          <div class="stepnote" id="stepNote2"></div>
        </div>
        <div class="card">
          <div class="tools">
            <div class="seg" id="logMode"><button data-m="simple" class="on">Saaf</button><button data-m="tech">Poora</button></div>
            <label class="chk"><input type="checkbox" id="autoScroll" checked> Neeche apne aap</label>
            <button class="btn sm" id="copyLog" style="margin-left:auto">Log copy karo</button>
          </div>
          <div class="log big" id="fullLog"></div>
        </div>
      </section>

      <!-- TOPICS -->
      <section class="page" id="page-topics">
        <div class="card" style="margin-bottom:14px">
          <label class="f" for="planPick">Topic ki poori script aur scene plan</label>
          <select class="in" id="planPick"></select>
          <div class="btns" style="margin-top:10px"><button class="btn sm pri" id="planMake">Script banao</button><button class="btn sm" id="planCopy" hidden>Script copy karo</button></div>
          <div id="planBox" style="margin-top:12px" aria-live="polite"></div>
        </div>
        <div class="card">
          <div class="row" style="margin-bottom:12px">
            <div class="grow"><label class="f" for="newTopic">Naya topic jodo</label>
              <input class="in" id="newTopic" placeholder="Jaise: ChatGPT se homework kaise karein" maxlength="90"></div>
            <button class="btn sm" id="addTopic" style="margin-top:24px">+ Jodo</button>
          </div>
          <div class="row" style="margin-bottom:10px">
            <span class="badge info" id="topicCount">0 topics</span>
            <span class="muted" id="topicDirty"></span>
            <div class="btns" style="margin-left:auto">
              <button class="btn sm" id="refill" title="Gemini 30 naye Hindi topics banata hai">30 naye topics banao (AI)</button>
              <button class="btn sm" id="dedupe">Duplicate hatao</button>
              <button class="btn sm pri" id="saveTopics">Save karo</button>
            </div>
          </div>
          <textarea class="in" id="topicsBox" spellcheck="false" aria-label="Topics, ek line mein ek"></textarea>
          <p class="muted" style="margin:10px 2px 0">Ek line = ek video. <b>Sabse upar wala topic</b> agla video banega. Banne ke baad wo list se hat jata hai. List khatam ho to AI apne aap naye topics bana leta hai.</p>
        </div>
      </section>

      <!-- VIDEOS -->
      <section class="page" id="page-videos">
        <div class="card"><div class="row"><div class="grow"><h2 style="margin:0">Bani hui videos</h2><p class="sub" style="margin:2px 0 0">Aakhri 24. Purani (3 din se zyada) apne aap saaf ho jati hain.</p></div>
          <button class="btn sm" data-open="videos">Folder kholo</button></div></div>
        <div id="videoGrid" class="vgrid"></div>
      </section>

      <!-- HISTORY -->
      <section class="page" id="page-history">
        <div class="card">
          <div class="tools">
            <div class="seg" id="histFilter"><button data-f="all" class="on">Sab</button><button data-f="ok">Upload hue</button><button data-f="fail">Fail</button></div>
            <input class="in" id="histSearch" placeholder="Topic dhundo..." style="max-width:260px">
          </div>
          <div id="histBox"></div>
        </div>
      </section>

      <!-- TOOLS -->
      <section class="page" id="page-tools">
        <div class="card"><h2>Tool status</h2><p class="sub">Har kaam pehle chalne wale tool se hota hai. Limit ya error aaye to agla apne aap. Paid tool kabhi apne aap nahi chalta. Free limits service badal sakti hai.</p>
          <div class="btns"><button class="btn sm pri" id="toolCheck">Sab tools check karo</button><button class="btn sm" id="toolRefresh">Refresh</button></div><div id="toolCheckOut" class="muted" style="margin-top:8px"></div><div id="toolChains"></div></div>
        <div class="card"><h2>Recent switches and errors</h2><p class="sub">Newest first.</p><div id="toolChanges"></div></div>
      </section>

      <!-- SETTINGS -->
      <section class="page" id="page-settings">
        <div class="card"><h2>Upload</h2><p class="sub">Kahan upload karna hai. Upload-Post use karte ho to us par jo profile bana hai wahi naam likho.</p>
          <div class="grid g2">
            <div><label class="f" for="setProfile">Upload-Post profile naam</label><input class="in" id="setProfile" placeholder="default" autocomplete="off">
              <p class="muted" style="margin:6px 0 0;font-size:12.5px">Aapke account par ye <b>default</b> hai. API key ka box alag hai.</p></div>
            <div><label class="f">Platform</label>
              <div class="row"><label class="toggle"><input type="checkbox" id="pfYoutube"> YouTube</label><label class="toggle"><input type="checkbox" id="pfInstagram"> Instagram</label></div></div>
          </div>
          <div style="margin-top:16px"><label class="f">YouTube video kaisi dikhe</label>
            <div class="seg" id="privSeg"><button data-p="private">Private (sirf aap)</button><button data-p="unlisted">Unlisted (link wale)</button><button data-p="public">Public (sabko)</button></div>
            <div style="margin-top:14px"><label class="toggle"><input type="checkbox" id="setThumb"> YouTube par thumbnail bhi bhejo</label>
            <p class="muted" style="margin:8px 0 0;font-size:12.5px">Thumbnail har video ke liye banta hai (Videos page par dikhta hai). YouTube par custom thumbnail ke liye channel verified hona chahiye, isliye ye abhi band hai. Pehle bina iske upload chalne do.</p></div>
          <p class="muted" style="margin:14px 0 0;font-size:12.5px">Instagram Reels hamesha turant public hoti hain. Shuru mein Private rakho, dekh kar khud Public karo.</p></div>
        </div>
        <div class="card"><h2>API keys</h2><p class="sub">Key yahan kabhi dikhai nahi jati. Naya daloge to purani badal jayegi. Khali chhodo = purani rahegi.</p><div id="keyRows"></div>
          <details style="margin-top:12px"><summary>Backup keys (AI, clips, awaaz) - optional</summary><div class="body" id="backupRows"></div></details></div>
        <div class="card"><h2>Upload ke raaste</h2><p class="sub">Ek ki limit khatam ho to app agla apne aap use karta hai. Kam se kam ek bharo; do ya zyada ho to upload kam rukega. Nateeja pata na ho to dobara nahi bhejta, taaki video do baar na chadhe.</p>
          <div id="uploadRows"></div>
          <div style="margin-top:14px;border-top:1px solid var(--line);padding-top:14px"><b>YouTube API (seedha, sirf YouTube)</b> <span class="badge info" id="ytStat">-</span>
            <p class="muted" style="margin:6px 0 10px;font-size:12.5px">Google Cloud mein YouTube Data API v3 chalu karo, "Desktop app" wala OAuth client banao, Client ID aur Secret upar bhar kar Save karo, phir Connect dabao. Google audit ke bina is raaste se video sirf Private rehti hai.</p>
            <div class="btns"><button class="btn sm" id="ytConnect">YouTube connect karo</button><button class="btn sm" id="ytDisconnect">Hatao</button><a class="btn sm" id="ytLink" target="_blank" rel="noopener" hidden>Google permission page kholo</a></div>
            <label class="toggle" style="margin-top:12px"><input type="checkbox" id="ytAudited"> Mera Google project audit pass kar chuka hai (tabhi Public/Unlisted bhi is raaste se)</label></div></div>
        <div class="card"><h2>Roz apne aap chalao</h2><p class="sub">Windows ka scheduler roz tay samay par ek video banata aur upload karta hai. PC chalu (sleep nahi) hona chahiye.</p>
          <div class="row"><div><label class="f" for="schedTime">Samay</label><input class="in" id="schedTime" type="time" value="09:00" style="width:150px"></div>
            <button class="btn sm" id="schedOn" style="margin-top:24px">Chalu karo</button><button class="btn sm" id="schedOff" style="margin-top:24px">Band karo</button>
            <span id="schedStat" class="muted" style="margin-top:24px"></span></div></div>
        <div class="card"><h2>Ye app</h2><p class="sub">Folder: <span class="mono" id="rootPath"></span> · Disk khali: <span id="diskFree"></span></p>
          <div class="btns">
            <button class="btn sm" id="mkShortcut">Desktop par icon banao</button>
            <button class="btn sm" data-open="app">App folder kholo</button>
            <button class="btn sm" id="doUpdate">Naya version download karo</button>
            <button class="btn sm" id="doRestart" hidden>Ab restart karo</button>
            <button class="btn sm bad" id="doQuit">Panel band karo</button>
          </div><div id="updNote" class="muted" style="margin-top:10px"></div></div>
        <div class="savebar"><button class="btn pri" id="saveSettings">Settings save karo</button><span class="muted" id="saveNote"></span></div>
      </section>

      <!--STUDIO_PAGES-->

      <!-- HELP -->
      <section class="page" id="page-help">
        <div class="card"><h2>Kuch gadbad ho to</h2><p class="sub">Zyada tar errors khud theek ho jate hain. Na ho to ye dekho.</p>
          <details><summary>Upload fail: 400 Bad Request</summary><div class="body"><ul><li>Settings mein profile naam <code>default</code> hona chahiye (jo Upload-Post par dikhta hai).</li><li>Upload-Post par YouTube/Instagram us profile se Connect hone chahiye.</li><li>History mein us line ka laal reason aur peela salah padho.</li></ul></div></details>
          <details><summary>Instagram gaya par YouTube nahi gaya</summary><div class="body"><ul><li>Upload-Post dashboard kholo, upload history mein YouTube ke saamne error dikhega.</li><li>YouTube ko Upload-Post mein Disconnect karke dobara Connect karo (channel ka naam badla ho to zaroor).</li><li>Fir "Sirf dobara upload" dabao. Ye <b>sirf fail hua platform</b> dobara bhejta hai, Instagram par dobara post nahi hota.</li></ul></div></details>
          <details><summary>Gemini / API limit khatam (429, quota)</summary><div class="body">Free limit roz reset hoti hai. App pehle dusra Gemini model, phir Groq, OpenRouter, Cloudflare aur Pollinations try karta hai (jinki keys Settings mein hain). Backup keys daal do to kabhi nahi rukega.</div></details>
          <details><summary>Clips topic se match nahi karte</summary><div class="body">Har scene ke liye alag search hoti hai aur pehle lag chuki clips dobara nahi li jati. Phir bhi stock footage hai, isliye kabhi-kabhi ajeeb nikal sakti hai. Pexels key bhi daal do to choice badhti hai.</div></details>
          <details><summary>Panel khulta nahi / window band</summary><div class="body"><ul><li>Desktop wale <b>TechSamjho</b> icon par double-click karo, ya <code>APP.bat</code> chalao.</li><li>Pehle ek window pehle se khuli ho to wahi khulegi.</li></ul></div></details>
        </div>
        <div class="card"><h2>Computer band ho tab phone se chalana</h2><p class="sub">PC band hone par ye panel nahi chal sakta. Uske liye GitHub ka cloud workflow hai.</p>
          <ol style="margin:0;padding-left:20px;color:var(--ink2)"><li>GitHub repo → Settings → Secrets and variables → Actions → keys daalo: <code>GEMINI_API_KEY</code>, <code>PIXABAY_API_KEY</code>, <code>UPLOAD_POST_API_KEY</code>, <code>UPLOAD_POST_USER</code> (=default).</li><li>Backup ke liye (optional): <code>GROQ_API_KEY</code>, <code>PEXELS_API_KEY</code>, <code>ZERNIO_API_KEY</code>, <code>BUNDLE_SOCIAL_API_KEY</code>.</li><li>Settings → General → Default branch = <code>auto-upload</code>.</li><li>Phone par GitHub app → repo → Actions → <b>Make Short and upload</b> → Run workflow (action: make / resume / refill).</li><li>Ya GitHub Pages se phone app: Settings → Pages → Branch <code>auto-upload</code>, folder <code>/docs</code> → Save. Phir wo link phone mein kholo aur 'Add to Home screen' karo.</li><li>Cloud har run ke baad topics, history aur adhure jobs <code>bot-data</code> branch mein save karta hai, isliye agla run shuru se nahi chalta.</li><li>Video Artifacts mein <b>video-and-logs</b> se milegi.</li></ol></div>
        <div class="card"><h2>Seedhe links</h2><div class="btns">
          <a class="btn sm" href="https://studio.youtube.com" target="_blank" rel="noopener">YouTube Studio</a>
          <a class="btn sm" href="https://www.instagram.com" target="_blank" rel="noopener">Instagram</a>
          <a class="btn sm" href="https://app.upload-post.com" target="_blank" rel="noopener">Upload-Post</a>
          <a class="btn sm" href="https://aistudio.google.com/apikey" target="_blank" rel="noopener">Gemini key</a>
          <a class="btn sm" href="https://pixabay.com/api/docs/" target="_blank" rel="noopener">Pixabay key</a></div></div>
      </section>
    </div>
  </main>
</div>
<div class="toasts" id="toasts"></div>
<dialog id="dlg"><h3 id="dlgT"></h3><p id="dlgP"></p><div class="btns"><button class="btn sm" id="dlgNo">Nahi</button><button class="btn sm pri" id="dlgYes">Haan</button></div></dialog>
<dialog id="player" class="player"><video id="playerVideo" controls></video><div class="btns" style="margin-top:10px;justify-content:flex-end"><button class="btn sm" id="playerClose">Band karo</button></div></dialog>

<script>
"use strict";
const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const ICONS={
 home:'<path d="M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10"/>',
 run:'<path d="M5 4l14 8-14 8z"/>',
 topics:'<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
 videos:'<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M10 9.5v5l4.5-2.5z"/>',
 history:'<path d="M3 12a9 9 0 109-9 9 9 0 00-6.4 2.6L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/>',
 settings:'<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z"/>',
 tools:'<path d="M14.7 6.3a4 4 0 00-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 005.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z"/>',
 help:'<circle cx="12" cy="12" r="9"/><path d="M9.1 9a3 3 0 015.8 1c0 2-3 2.5-3 4.5M12 17.5h.01"/>'
};
const PAGES=[
 ["home","Ghar","Aaj ka haal ek nazar mein"],["run","Banao","Live progress aur log"],["topics","Topics","Kaunse video banenge"],
 ["videos","Videos","Bani hui videos"],["history","History","Ab tak ka poora record"],["tools","Tools","Which service is working, and backups"],["settings","Settings","Keys, upload aur schedule"],["help","Madad","Error ka ilaaj aur phone se chalana"]];
let S=null, page="home", logMode="simple", histFilter="all", dirty={topics:false,settings:false}, offline=0, privacy="private";

/* mobile drawer + theme */
function closeMenu(){ $("#side").classList.remove("open"); $("#scrim").classList.remove("show"); $("#menuBtn").setAttribute("aria-expanded","false"); }
function openMenu(){ $("#side").classList.add("open"); $("#scrim").classList.add("show"); $("#menuBtn").setAttribute("aria-expanded","true"); const a=$("#nav a.on")||$("#nav a"); a&&a.focus(); }
$("#menuBtn").onclick=()=>$("#side").classList.contains("open")?closeMenu():openMenu();
$("#scrim").onclick=closeMenu;
document.addEventListener("keydown",e=>{ if(e.key==="Escape"&&$("#side").classList.contains("open")){ closeMenu(); $("#menuBtn").focus(); } });
matchMedia("(min-width:901px)").addEventListener("change",e=>{ if(e.matches) closeMenu(); });
function setTheme(t){ if(t==="dark") document.documentElement.setAttribute("data-theme","dark"); else document.documentElement.removeAttribute("data-theme");
  try{ localStorage.setItem("studio-theme",t); }catch(e){}
  $("#themeBtn").textContent=t==="dark"?"Light mode":"Dark mode"; $("#themeBtn").setAttribute("aria-pressed",t==="dark"?"true":"false"); }
$("#themeBtn").onclick=()=>setTheme(document.documentElement.getAttribute("data-theme")==="dark"?"light":"dark");
setTheme(document.documentElement.getAttribute("data-theme")==="dark"?"dark":"light");

/* nav */
const ORDER=["home","dashboard","run","topics","long","trending","voice","clips","videos","editor","analytics","history","jobs","tools","settings","help"];
const HOOKS={};
function buildNav(){
  PAGES.sort((a,b)=>ORDER.indexOf(a[0])-ORDER.indexOf(b[0]));
  $("#nav").innerHTML=PAGES.map(([id,name])=>`<a data-page="${id}" tabindex="0" role="link"><svg viewBox="0 0 24 24">${ICONS[id]}</svg><span>${name}</span><b class="n" hidden id="nav-${id}"></b></a>`).join("");
  $$("#nav a").forEach(a=>a.classList.toggle("on",a.dataset.page===page));
}
function registerPage(id,name,sub,icon,onShow){ if(PAGES.find(p=>p[0]===id)) return; PAGES.push([id,name,sub]); ICONS[id]=icon; HOOKS[id]=onShow; buildNav(); }
buildNav();
function go(id){ if(!PAGES.find(p=>p[0]===id)) id="home"; page=id; location.hash=id;
  $$(".page").forEach(p=>p.classList.toggle("on",p.id==="page-"+id));
  $$("#nav a").forEach(a=>a.classList.toggle("on",a.dataset.page===id));
  const meta=PAGES.find(p=>p[0]===id); $("#pageTitle").textContent=meta[1]; $("#pageSub").textContent=meta[2]; $("#mTitle").textContent=meta[1]; closeMenu();
  if(id==="settings") loadSchedule(); if(id==="tools") loadTools();
  if(HOOKS[id]) { try{ HOOKS[id](); }catch(e){ showBanner("Page error: "+(e.message||e)); } }
  render(); }
$("#nav").addEventListener("click",e=>{const a=e.target.closest("a");if(a)go(a.dataset.page)});
$("#nav").addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){const a=e.target.closest("a");if(a){e.preventDefault();go(a.dataset.page)}}});
window.addEventListener("hashchange",()=>{const h=location.hash.slice(1);if(h&&h!==page)go(h)});

/* helpers */
let lastBtn=null; const INFLIGHT=new Set();
document.addEventListener("click",e=>{const b=e.target.closest("button,.btn"); if(b&&!b.closest("#dlg")) lastBtn={el:b,t:Date.now()}; },true);
async function api(path,body){
  if(body===undefined){ const r=await fetch(path); return r.json(); }
  const data=JSON.stringify(body), key=path+" "+data;
  if(INFLIGHT.has(key)) return {ok:false,busy:true,error:"Ye kaam pehle se chal raha hai",message:"Ye kaam pehle se chal raha hai"};
  INFLIGHT.add(key);
  const el=lastBtn&&Date.now()-lastBtn.t<30000?lastBtn.el:null; lastBtn=null;
  if(el){ el.classList.add("busy"); el.setAttribute("aria-busy","true"); }
  try{ const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:data}); return await r.json(); }
  catch(e){ const msg="Panel se jawab nahi aaya. App band to nahi ho gaya? Dobara kholo."; toast(msg,"bad"); return {ok:false,error:msg,message:msg}; }
  finally{ INFLIGHT.delete(key); if(el){ el.classList.remove("busy"); el.removeAttribute("aria-busy"); } }
}
function toast(msg,kind=""){const t=document.createElement("div");t.className="toast "+kind;t.textContent=msg;$("#toasts").append(t);setTimeout(()=>t.remove(),kind==="bad"?7000:3800)}
function ask(title,text,yes="Haan"){return new Promise(res=>{const d=$("#dlg");$("#dlgT").textContent=title;$("#dlgP").textContent=text;$("#dlgYes").textContent=yes;
  const done=v=>{d.close();res(v)};$("#dlgYes").onclick=()=>done(true);$("#dlgNo").onclick=()=>done(false);d.oncancel=()=>res(false);d.showModal()})}
function when(t){ if(!t) return ""; const d=new Date(t.replace(" ","T")); if(isNaN(d)) return t;
  const now=new Date(), same=d.toDateString()===now.toDateString(), y=new Date(now-864e5).toDateString()===d.toDateString();
  const hm=d.toLocaleTimeString("en-IN",{hour:"2-digit",minute:"2-digit"});
  return (same?"Aaj ":y?"Kal ":d.toLocaleDateString("en-IN",{day:"numeric",month:"short"})+", ")+hm; }
function statusLabel(r){ return r.kind==="ok"?"Upload hua":({UPLOAD_FAILED:"Upload fail",VIDEO_FAILED:"Video fail",TOPICS_FAILED:"Topics fail",VIDEO_READY:"Video taiyar (upload nahi)"}[r.status]||r.status) }

/* stepper */
const STEPS=[["topic","Topic chuna"],["script","Script + awaaz"],["video","Clips + video"],["captions","Hindi captions"],["upload","Upload"]];
function stepperHTML(){
  const run=S.run, order=STEPS.map(s=>s[0]); let cur=order.indexOf(run.step), state=STEPS.map(()=>"");
  const finished=!run.running&&run.code!==null, isMake=["make","resume","revoice","make_long","resume_long"].includes(run.kind);
  let note="Abhi koi video nahi ban rahi. Upar wala button dabao.";
  if(run.kind&&!isMake){ note = run.kind.startsWith("refill")?"Naye topics ban rahe hain...":"Sirf upload ho raha hai...";
    if(run.kind==="refill"||run.kind==="refill_long"){state=state.map(()=>"")}
    else state=state.map((_,i)=>i<4?"done":run.running?"active":(run.code===0?"done":"fail"));
    if(finished) note=run.stopped?"Roka gaya.":run.code===0?"Kaam poora hua.":"Kaam fail hua. Neeche log ya History dekho."; }
  else if(isMake){
    if(run.running){ state=state.map((_,i)=>cur<0?(i===0?"active":""):i<cur?"done":i===cur?"active":""); note="Chal raha hai... Window band kar sakte ho, kaam nahi rukega."; }
    else if(finished){ if(run.code===0) state=state.map(()=>"done"); else state=state.map((_,i)=>cur<0?(i===0?"fail":""):i<cur?"done":i===cur?"fail":"");
      note=run.stopped?"Roka gaya.":run.code===0?"Video ban gayi. Upload ka nateeja History mein dekho.":"Kaam beech mein ruk gaya. History/log mein wajah likhi hai."; } }
  return {html:STEPS.map(([id,label],i)=>`<div class="step ${state[i]}"><i>${state[i]==="done"?"✓":state[i]==="fail"?"!":i+1}</i><span>${label}</span></div>`).join(""),note};
}

/* render */
function render(){ if(!S) return;
  const run=S.run, st=S.stats;
  /* sidebar pill */
  const pill=$("#runPill"); pill.className="pill "+(run.running?"run":run.code===0&&run.kind?"ok":run.code?"bad":""); $("#runPill2").className=pill.className;
  $("#runText").textContent=run.running?({make:"Video ban rahi hai",resume:"Adhura kaam chal raha hai",revoice:"Nayi voice ki video ban rahi hai",upload_video:"Upload ho raha hai",reupload:"Upload ho raha hai",refill:"Topics ban rahe hain",make_long:"Lambi video ban rahi hai",resume_long:"Lambi video ka adhura kaam",reupload_long:"Lambi video upload ho rahi hai",refill_long:"Long topics ban rahe hain"}[run.kind]||"Chal raha hai"):"Khali";
  $("#runText2").textContent=$("#runText").textContent;
  $("#verText").textContent="Version "+S.version;
  const nt=$("#nav-topics"); nt.hidden=false; nt.textContent=st.topics_left; const nv=$("#nav-videos"); nv.hidden=!S.videos.length; nv.textContent=S.videos.length;
  /* buttons */
  const busy=run.running;
  for(const id of ["#btnMake","#btnMake2"]) $(id).disabled=busy;
  for(const id of ["#btnRe","#btnRe2"]){ $(id).disabled=busy||!st.can_reupload; $(id).title=st.can_reupload?"Pichla fail hua upload dobara bhejo":"Abhi koi fail hua upload nahi hai"; }
  for(const id of ["#btnStop","#btnStop2"]) $(id).hidden=!busy;
  const sp=stepperHTML(); $("#stepsHome").innerHTML=sp.html; $("#stepsRun").innerHTML=sp.html; $("#stepNote").textContent=sp.note; $("#stepNote2").textContent=sp.note;
  /* home */
  if(page==="home"){
    $("#stUp").textContent=st.uploaded; $("#stFail").textContent=st.failed; $("#stTop").textContent=st.topics_left;
    $("#stTopSub").textContent=st.topics_left?`≈ ${st.topics_left} din (roz 1 video)`:"List khali: AI naye banayega";
    $("#stNext").textContent=S.topics[0]||"Naye topics apne aap banenge";
    renderChecklist(); renderLast(); renderHomeVideo();
  }
  if(page==="run"||page==="home") renderLog(page==="run"?"#fullLog":null);
  if(page==="topics") renderTopics();
  if(page==="videos") renderVideos();
  if(page==="history") renderHistory();
  if(page==="settings") renderSettings();
}
function renderChecklist(){
  const s=S.settings, k=s.keys, rd=s.ready||{}, um=s.upload_methods||[]; const items=[
   [rd.llm,"AI key (script aur topics)",k.gemini_api_key?"Gemini set hai":"Gemini ya koi backup AI key",true],
   [rd.clips,"Stock clips key","Pixabay, Pexels ya Coverr",true],
   [rd.upload,"Upload ka raasta",um.length?um.join(" → "):"Zernio, Upload-Post, bundle.social, Postiz ya YouTube API",true],
   [s.platforms.length,"Platform: "+(s.platforms.map(p=>p==="youtube"?"YouTube":"Instagram").join(" + ")||"koi nahi"),"YouTube: "+({private:"Private",unlisted:"Unlisted",public:"Public"}[s.privacy]),true],
   [k.groq_api_key||k.openrouter_api_key||k.cloudflare_api_key||k.pollinations_api_key,"Backup AI","Gemini ki limit khatam ho to",false],
   [(k.pixabay?1:0)+(k.pexels?1:0)+(k.coverr?1:0)>1,"Backup clips","Ek source fail ho to dusra",false],
   [um.length>1,"Backup upload","Ek ki limit khatam ho to dusra",false]];
  $("#checklist").innerHTML=items.map(([ok,name,sub,req])=>`<div class="check"><span class="ic ${ok?"ok":req?"no":"opt"}">${ok?"✓":req?"✕":"–"}</span><div><b>${esc(name)}</b><small>${esc(sub)}</small></div>${ok?"":`<a href="#settings" data-go="settings">${req?"Bharo":"Jodo (optional)"}</a>`}</div>`).join("");
}
function renderLast(){
  const l=S.last; if(!l){ $("#lastBox").innerHTML='<div class="empty"><b>Abhi kuch nahi hua</b>Pehla video banao, nateeja yahan dikhega.</div>'; return; }
  let h=`<div class="row"><span class="badge ${l.kind}">${esc(statusLabel(l))}</span><span class="muted">${esc(when(l.time))}</span></div><p style="margin:10px 0 0;font-weight:650">${esc(l.topic)}</p>`;
  if(l.kind==="fail"){ h+=`<p class="why" style="color:var(--bad-ink);font-size:13px;margin:8px 0 0;word-break:break-word">${esc(l.reason)}</p>`; if(l.advice) h+=`<div class="hint">${esc(l.advice)}</div>`; }
  if(l.kind==="ok") h+=(Object.keys(l.links||{}).length?`<div class="btns" style="margin-top:10px">${linkBtns(l.links)}</div>`:'<p class="muted" style="margin:8px 0 0;font-size:13px">YouTube Studio aur Instagram par check kar lo.</p>');
  $("#lastBox").innerHTML=h;
}
function renderHomeVideo(){
  const v=S.videos[0]; const box=$("#homeVideo");
  if(!v){ box.innerHTML='<div class="empty"><b>Abhi koi video nahi</b>Pehla video banane ke baad yahan dikhega.</div>'; return; }
  const key=v.id; if(box.dataset.id===key) return; box.dataset.id=key;
  box.innerHTML=`<div class="mini-video"><video src="/video?id=${esc(v.id)}" controls preload="metadata"></video><div><b>${esc(v.topic||"Video")}</b><div class="muted" style="margin:4px 0 10px">${esc(when(v.time))} · ${v.mb} MB</div><div class="btns"><button class="btn sm" data-open-video="${esc(v.id)}">Folder</button><a class="btn sm" href="/video?id=${esc(v.id)}&dl=1">Download</a></div></div></div>`;
}
function logClass(t){
  if(/error|traceback|failed|fail |galat|nahi mil|exception|UPLOAD_FAILED/i.test(t)) return "e";
  if(/UPLOADED|accepted|success|ban gayi|ho gaya|✓/i.test(t)) return "g";
  if(/warn|retry|\[Try|ruk kar|backup|fallback/i.test(t)) return "w";
  if(/^(-->|->|--- )|^##STEP|Topic:/.test(t)) return "c";
  if(/\| DEBUG /.test(t)) return "m"; return "";
}
function renderLog(sel){
  const lines=S.run.log; let shown=logMode==="simple"?lines.filter(t=>t.trim()&&!/\| DEBUG |^##STEP|app\.config\./.test(t)):lines;
  shown=shown.slice(-350);
  const html=shown.map(t=>`<div class="${logClass(t)}">${esc(t.replace(/^##STEP /,"▶ "))}</div>`).join("")||'<div class="m">Abhi log khali hai. Video banana shuru karo.</div>';
  if(sel){ const el=$(sel); const stick=el.scrollTop+el.clientHeight>=el.scrollHeight-40; if(el.dataset.h!==html){ el.innerHTML=html; el.dataset.h=html; if($("#autoScroll").checked&&(stick||true)) el.scrollTop=el.scrollHeight; } }
}
function renderTopics(){
  const box=$("#topicsBox"); if(!dirty.topics&&document.activeElement!==box){ const v=S.topics.join("\n"); if(box.value!==v) box.value=v; }
  const sig=S.topics.slice(0,30).join("\n")+"|"+S.run.running; if(sig!==planSig&&!planBusy){ planSig=sig; loadPlanList(); }
  const n=box.value.split("\n").filter(t=>t.trim()).length; $("#topicCount").textContent=n+" topics"; $("#topicDirty").textContent=dirty.topics?"● Save nahi hua":"";
}
// ---- topic script and scene plan ----
let planSig="", planNow=null, planBusy="", planSeq=0; const planTried=new Set();
const planSel=()=>{ const v=$("#planPick").value; return v?{long:v[0]==="1",topic:v.slice(2)}:null; };
async function loadPlanList(){
  let r; try{ r=await api("/api/plan"); }catch(e){ return; }
  const sel=$("#planPick"), keep=sel.value;
  if(!r.ok){ $("#planBox").innerHTML='<p class="muted">Ye feature abhi load nahi hua. Settings mein "Naya version download karo" dabao aur app dobara kholo.</p>'; return; }
  const group=(label,list,flag)=>list.length?`<optgroup label="${label}">${list.map((t,i)=>`<option value="${flag}:${esc(t)}">${i===0?"Agla: ":""}${esc(t)}</option>`).join("")}</optgroup>`:"";
  sel.innerHTML=group("Shorts",r.short,0)+group("Lambi video",r.long,1);
  if([...sel.options].some(o=>o.value===keep)) sel.value=keep;
  await showPlan();
}
async function showPlan(){
  const c=planSel(); if(!c){ planNow=null; drawPlan(null); return; }
  const seq=++planSeq;
  const r=await api(`/api/plan?long=${c.long?1:0}&topic=${encodeURIComponent(c.topic)}`);
  if(seq!==planSeq) return;
  planNow=r.plan||null; drawPlan(c);
  // the next Short gets its script by itself; other topics only when asked
  if(!planNow&&$("#planPick").selectedIndex===0&&!planTried.has(c.topic)&&S&&S.settings&&!S.run.running) makePlan(false);
}
async function makePlan(force){
  const c=planSel(); if(!c||planBusy) return;
  planTried.add(c.topic); planBusy=c.topic; drawPlan(c);
  const r=await api("/api/plan/make",{topic:c.topic,long:c.long,force});
  planBusy="";
  const now=planSel(); if(!now||now.topic!==c.topic||now.long!==c.long){ showPlan(); return; }
  if(r.ok){ planNow=r.plan; drawPlan(now); } else { drawPlan(now); $("#planBox").insertAdjacentHTML("afterbegin",`<p class="badge fail" style="white-space:normal">${esc(r.error||"Script nahi bani")}</p>`); }
}
function drawPlan(c){
  const box=$("#planBox"), make=$("#planMake"), p=planNow;
  make.disabled=!c||!!planBusy; make.textContent=planBusy?"Script ban rahi hai...":p?"Nayi script banao":"Script banao";
  $("#planCopy").hidden=!p;
  if(!c){ box.innerHTML='<p class="muted">List mein koi topic nahi hai.</p>'; return; }
  if(!p){ box.innerHTML=`<p class="muted">${planBusy===c.topic?"AI script aur scenes likh raha hai, 20-60 second lagenge...":'Is topic ki script abhi nahi bani. "Script banao" dabao.'}</p>`; return; }
  const dur=n=>n>=90?`${Math.round(n/60)} minute`:`${n} second`;
  const clock=n=>`${Math.floor(n/60)}:${String(Math.round(n%60)%60).padStart(2,"0")}`;
  const row=(k,v)=>v?`<p style="margin:8px 0"><span class="muted">${k}</span><br>${esc(v)}</p>`:"";
  let at=0;
  const scenes=p.scenes.map((x,i)=>{ const start=at; at+=x.line.split(/\s+/).length/2.4;
    return `<li style="margin:0 0 12px"><b>Scene ${i+1}</b> <span class="muted">~${clock(start)}</span><div>${esc(x.line)}</div>${x.visual?`<div class="muted">Dikhega: ${esc(x.visual)}</div>`:""}${x.search.length?`<div class="muted">Footage search: ${esc(x.search.join(", "))}</div>`:""}</li>`; }).join("");
  box.innerHTML=row("Topic",p.topic)+row("Video title",p.title)+row("Description",p.description)
    +row("Duration (andaaza)",`lagbhag ${dur(p.seconds)} · ${p.words} shabd`)+row("Target audience",p.audience)+row("Category",p.category)
    +row("Voice style (sujhav)",p.voice_style)+row("Background music (sujhav)",p.music)
    +`<p style="margin:14px 0 4px"><b>Complete script</b></p><p style="white-space:pre-wrap;margin:0;line-height:1.8">${esc(p.script)}</p>`
    +`<p style="margin:16px 0 8px"><b>Scene-by-scene</b></p><ol style="margin:0;padding:0;list-style:none">${scenes}</ol>`
    +'<p class="muted" style="margin-bottom:0">Video isi script se banegi. Awaaz aur music aapki Settings wale lagenge; upar ke do sujhav sirf salah hain.</p>';
}
$("#planPick").onchange=showPlan;
$("#planMake").onclick=()=>makePlan(!!planNow);
$("#planCopy").onclick=async()=>{ try{ await navigator.clipboard.writeText(planNow.script); toast("Script copy ho gayi","ok"); }catch(e){ toast("Copy nahi hui: script ko select karke copy karo","bad"); } };
function linkBtns(l){ return Object.entries(l||{}).map(([k,v])=>`<a class="btn sm" href="${esc(v)}" target="_blank" rel="noopener">${k==="youtube"?"YouTube link":"Instagram link"}</a>`).join(""); }
function renderVideos(){
  const g=$("#videoGrid"); const sig=S.videos.map(v=>v.id).join(",");
  if(g.dataset.sig===sig) return; g.dataset.sig=sig;
  if(!S.videos.length){ g.innerHTML='<div class="card empty" style="grid-column:1/-1"><b>Abhi koi video nahi</b>Pehla video banane par yahan dikhega.</div>'; return; }
  g.innerHTML=S.videos.map(v=>`<div class="vcard"><div class="th" data-play="${esc(v.id)}"><video src="/video?id=${esc(v.id)}#t=0.5" preload="metadata" muted></video><div class="play"><span><svg viewBox="0 0 24 24" width="22" height="22" fill="#fff"><path d="M8 5l12 7-12 7z"/></svg></span></div></div>
   <div class="meta"><b>${esc(v.topic||"Video")}</b><small>${esc(when(v.time))} · ${v.mb} MB</small>${v.status?`<span class="badge ${v.status==="UPLOADED"?"ok":"fail"}" style="width:max-content">${v.status==="UPLOADED"?"Upload hua":"Upload nahi hua"}</span>`:""}</div>
   <div class="acts" style="flex-wrap:wrap"><button class="btn sm" data-open-video="${esc(v.id)}">Folder</button><a class="btn sm" href="/video?id=${esc(v.id)}&dl=1">Download</a>${v.thumb?`<a class="btn sm" href="/thumb?id=${esc(v.id)}" target="_blank" rel="noopener">Thumbnail</a>`:""}${linkBtns(v.links)}
   ${HOOKS.editor?`<button class="btn sm" data-edit="${esc(v.id)}">Edit</button>`:""}${v.status!=="UPLOADED"?`<button class="btn sm pri" data-upv="${esc(v.id)}">Upload karo</button>`:""}</div></div>`).join("");
}
function renderHistory(){
  const q=$("#histSearch").value.trim().toLowerCase();
  const rows=S.history.filter(r=>(histFilter==="all"||r.kind===histFilter)&&(!q||r.topic.toLowerCase().includes(q)));
  if(!rows.length){ $("#histBox").innerHTML='<div class="empty"><b>Kuch nahi mila</b>Koi record is filter se match nahi karta.</div>'; return; }
  $("#histBox").innerHTML=`<table class="tbl"><thead><tr><th>Kab</th><th>Status</th><th>Topic aur wajah</th></tr></thead><tbody>${rows.map(r=>`<tr><td class="when">${esc(when(r.time))}</td><td><span class="badge ${r.kind}">${esc(statusLabel(r))}</span></td><td class="t"><div>${esc(r.topic)}</div>${r.reason?`<div class="why">${esc(r.reason)}</div>`:""}${Object.keys(r.links||{}).length?`<div class="btns" style="margin-top:6px">${linkBtns(r.links)}</div>`:""}${r.kind==="fail"?`<div class="adv">${esc(adviceFor(r))}</div>`:""}</td></tr>`).join("")}</tbody></table>`;
}
function adviceFor(r){ const t=(r.reason||"").toLowerCase();
  if(/not connected|no account|connect/.test(t)) return "Upload-Post par YouTube/Instagram us profile se Connect karo.";
  if(/400|bad request|profile|user not found/.test(t)) return "Profile naam check karo (Settings). Upload-Post par jo naam hai wahi likho.";
  if(/limit|quota|plan|upgrade/.test(t)) return "Free limit khatam. Agle mahine ya kal ruko.";
  if(/youtube/.test(t)) return "YouTube ko Upload-Post mein dobara Connect karo, phir Sirf dobara upload dabao.";
  if(r.status==="VIDEO_FAILED") return "Video nahi bani. Zyada tar baar khud retry ho jata hai; keys aur internet check karo.";
  return "Wajah upar likhi hai. Samajh na aaye to screenshot bhejo (keys chhupa kar)."; }
const KEYS=[
 ["keyRows","gemini_api_key","Gemini API key","Script aur topics"],["keyRows","pixabay","Pixabay API key","Video clips. Kai keys ho to comma se alag karo"],
 ["backupRows","groq_api_key","Groq key","Script AI backup"],["backupRows","openrouter_api_key","OpenRouter key","Script AI backup"],
 ["backupRows","cloudflare_api_key","Cloudflare API token","Workers AI (sirf Shorts)"],["backupRows","cloudflare_account_id","Cloudflare Account ID","Token ke saath zaroori",1],
 ["backupRows","pollinations_api_key","Pollinations key","Script AI backup"],["backupRows","pexels","Pexels key","Clips backup"],["backupRows","coverr","Coverr key","Clips backup"],
 ["backupRows","youtube_api_key","YouTube Data API key","Trending page ke liye"],["backupRows","azure_speech_key","Azure Speech key","Awaaz backup"],
 ["backupRows","azure_speech_region","Azure region","Jaise centralindia",1],["backupRows","elevenlabs_api_key","ElevenLabs key","Awaaz backup (free plan commercial nahi)"],
 ["backupRows","auto_elevenlabs_voice_id","ElevenLabs voice ID","Key ke saath zaroori",1],
 ["uploadRows","zernio_api_key","Zernio API key","YouTube + Instagram (free: 2 accounts)"],["uploadRows","upload_post_api_key","Upload-Post API key","YouTube + Instagram (free: 10/mahina)"],
 ["uploadRows","bundle_social_api_key","bundle.social API key","YouTube + Instagram (free: 20/mahina)"],["uploadRows","bundle_social_team_id","bundle.social Team ID","Ek se zyada team ho to",1],
 ["uploadRows","postiz_api_key","Postiz API key","YouTube (paid cloud ya khud host)"],["uploadRows","postiz_url","Postiz URL","Sirf khud host kiya ho to",1],
 ["uploadRows","youtube_client_id","YouTube Client ID","YouTube API ke liye",1],["uploadRows","youtube_client_secret","YouTube Client Secret","YouTube API ke liye"]];
let keyRowsBuilt=false;
function renderSettings(){
  if(!keyRowsBuilt){ keyRowsBuilt=true;
    for(const box of ["keyRows","backupRows","uploadRows"]) $("#"+box).innerHTML=KEYS.filter(k=>k[0]===box).map(([,field,name,sub,plain])=>`<div class="keyrow"><div><b>${name}</b><small>${sub}</small></div><input class="in key" data-field="${field}" type="${plain?"text":"password"}" autocomplete="new-password" spellcheck="false" aria-label="${name}" placeholder="Naya yahan paste karo"><span class="badge info" id="kb-${field}">-</span></div>`).join("");
    $$("#page-settings input,#page-settings .seg button").forEach(el=>el.addEventListener("input",()=>dirty.settings=true));
  }
  const s=S.settings;
  for(const [,field] of KEYS){ const n=s.keys[field], b=$("#kb-"+field); b.textContent=n?(n>1?`Set hai (${n})`:"Set hai"):"Khali"; b.className="badge "+(n?"ok":"info"); }
  if(!dirty.settings){ $("#setProfile").value=s.profile; $("#pfYoutube").checked=s.platforms.includes("youtube"); $("#pfInstagram").checked=s.platforms.includes("instagram"); $("#setThumb").checked=!!s.thumbnail; $("#ytAudited").checked=!!s.youtube_audited; privacy=s.privacy; }
  $("#ytStat").textContent=s.youtube_connected?"Connected":"Connected nahi"; $("#ytStat").className="badge "+(s.youtube_connected?"ok":"info");
  $("#ytDisconnect").hidden=!s.youtube_connected; if(s.youtube_connected) $("#ytLink").hidden=true;
  $$("#privSeg button").forEach(b=>b.classList.toggle("on",b.dataset.p===privacy));
  $("#rootPath").textContent=S.root; $("#diskFree").textContent=S.disk_gb==null?"?":S.disk_gb+" GB";
  $("#mkShortcut").disabled=!S.windows; $("#schedOn").disabled=!S.windows; $("#schedOff").disabled=!S.windows;
}
const STAT={"Active":"ok","Available":"info","Rate Limited":"warn","Limit Reached":"warn","Temporarily Unavailable":"fail","Authentication Required":"fail"};
function toolSub(r){ return [r.quota,r.note,r.ms!=null?"Jawab "+(r.ms/1000).toFixed(1)+"s mein":"",r.last_ok?"Aakhri success: "+r.last_ok:"",r.rest_until?"Dobara try: "+r.rest_until:"",r.last_error?"Aakhri error: "+r.last_error:""].filter(Boolean).map(esc).join(" · ")||"Abhi use nahi hua"; }
async function loadTools(){ try{ const t=await api("/api/tools");
  $("#toolChains").innerHTML=t.error?`<div class="hint">${esc(t.error)}</div>`:t.chains.map(c=>`<h2 style="margin:16px 0 8px;font-size:14px;color:var(--ink2)">${esc(c.title)}</h2>${c.rows.map(r=>`<div class="check"><div style="flex:1;min-width:0;overflow-wrap:anywhere"><b>${esc(r.name)}</b> <span class="badge info">${esc(r.cost)}</span><small>${toolSub(r)}</small></div><span class="badge ${STAT[r.status]||"info"}">${esc(r.status)}</span></div>`).join("")}${c.note?`<div class="hint">${esc(c.note)}</div>`:""}`).join("");
  $("#toolChanges").innerHTML=t.changes.length?t.changes.map(e=>`<div class="check"><span class="ic ${e.status==="error"?"no":"opt"}">${e.status==="error"?"!":"⇄"}</span><div style="min-width:0;overflow-wrap:anywhere"><b>${esc(e.tool)}</b><small>${esc(e.t)} · ${esc(e.detail)}</small></div></div>`).join(""):'<div class="empty"><b>Abhi kuch nahi</b>Switch aur error yahan dikhenge.</div>'; }catch(e){ $("#toolChains").innerHTML='<div class="hint">Tool status load nahi hua. Refresh dabao.</div>'; } }
$("#toolRefresh").onclick=async()=>{ await loadTools(); toast("Status taaza ho gaya","ok"); };
$("#toolCheck").onclick=async()=>{ $("#toolCheckOut").textContent="Check ho raha hai, thoda ruko...";
  const r=await api("/api/tools/check",{});
  if(!r.ok){ $("#toolCheckOut").textContent="Check nahi hua: "+(r.error||""); return; }
  $("#toolCheckOut").innerHTML=r.results.length?r.results.map(x=>`<div>${x.ok?"✓":"✕"} <b>${esc(x.name)}</b> · ${x.ms} ms${x.remaining?" · baaki: "+esc(x.remaining):""}${x.error?" · "+esc(x.error):""}</div>`).join(""):"Kisi tool ki key nahi bhari. Settings mein bharo.";
  loadTools(); };
$("#ytConnect").onclick=async()=>{ const r=await api("/api/youtube/connect",{});
  if(!r.ok){ toast(r.error||"Nahi hua","bad"); return; }
  $("#ytLink").href=r.url; $("#ytLink").hidden=false; toast(r.opened?"Browser mein Google page khula hai, wahan Allow karo":"Neeche wala Google permission button dabao","ok"); };
$("#ytDisconnect").onclick=async()=>{ if(!await ask("YouTube API hataein?","Is computer se YouTube API ka connection hat jayega.","Haan, hatao")) return; const r=await api("/api/youtube/disconnect",{}); toast(r.ok?"Hata diya":"Nahi hua",r.ok?"ok":"bad"); tick(); };
async function loadSchedule(){ try{ const r=await api("/api/schedule");
  $("#schedStat").textContent=!r.supported?"Ye sirf Windows par chalta hai":r.active?("Chalu hai"+(r.next?" · agla: "+r.next:"")):"Band hai"; }catch(e){} }

/* actions */
async function run(action){ const r=await api("/api/run",{action}); if(!r.ok) toast(r.message||"Shuru nahi hua","bad"); else{ toast(action==="make"?"Video banana shuru":"Shuru ho gaya","ok"); if(action!=="refill") go("run"); } tick(); }
$("#btnMake").onclick=$("#btnMake2").onclick=()=>{ if(!S){ toast("Panel ka data abhi load nahi hua. Upar laal wala message padho.","bad"); return; } const rd=S.settings.ready||{}; const miss=[!rd.llm&&"AI key (Gemini ya Groq)",!rd.clips&&"clips key (Pixabay ya Pexels)",!rd.upload&&"upload ka ek raasta"].filter(Boolean);
  if(miss.length){ toast("Pehle Settings mein bharo: "+miss.join(", "),"bad"); go("settings"); return; } run("make"); };
$("#btnRe").onclick=$("#btnRe2").onclick=()=>run("reupload");
$("#btnStop").onclick=$("#btnStop2").onclick=async()=>{ if(await ask("Kaam rok doge?","Abhi jo video ban rahi hai wo beech mein ruk jayegi.","Haan, roko")){ await api("/api/stop",{}); toast("Roka ja raha hai","ok"); tick(); } };
$("#logMode").onclick=e=>{const b=e.target.closest("button");if(!b)return;logMode=b.dataset.m;$$("#logMode button").forEach(x=>x.classList.toggle("on",x===b));$("#fullLog").dataset.h="";render()};
$("#copyLog").onclick=async()=>{ try{ await navigator.clipboard.writeText(S.run.log.join("\n")); toast("Log copy ho gaya","ok"); }catch(e){ toast("Copy nahi hua","bad"); } };
$("#histFilter").onclick=e=>{const b=e.target.closest("button");if(!b)return;histFilter=b.dataset.f;$$("#histFilter button").forEach(x=>x.classList.toggle("on",x===b));renderHistory()};
$("#histSearch").oninput=renderHistory;
$("#topicsBox").oninput=()=>{dirty.topics=true;renderTopics()};
$("#addTopic").onclick=()=>{ const v=$("#newTopic").value.trim(); if(!v){ toast("Pehle topic likho","bad"); $("#newTopic").focus(); return; } const box=$("#topicsBox"); if(!dirty.topics) box.value=S.topics.join("\n");
  const lines=box.value.split("\n").filter(t=>t.trim()); if(lines.includes(v)){ toast("Ye topic pehle se hai","bad"); return; } lines.push(v); box.value=lines.join("\n"); $("#newTopic").value=""; dirty.topics=true; renderTopics(); toast("Jud gaya. Save karna mat bhoolna","ok"); };
$("#newTopic").onkeydown=e=>{ if(e.key==="Enter") $("#addTopic").click(); };
$("#dedupe").onclick=()=>{ const box=$("#topicsBox"); const seen=new Set(); const out=box.value.split("\n").map(t=>t.trim()).filter(t=>t&&!seen.has(t)&&seen.add(t)); const removed=box.value.split("\n").filter(t=>t.trim()).length-out.length; box.value=out.join("\n"); dirty.topics=true; renderTopics(); toast(removed?`${removed} duplicate hataye`:"Koi duplicate nahi mila","ok"); };
$("#saveTopics").onclick=async()=>{ const r=await api("/api/topics",{text:$("#topicsBox").value}); if(r.ok){ dirty.topics=false; toast(`${r.count} topics save ho gaye`,"ok"); tick(); } else toast("Save nahi hua","bad"); };
$("#refill").onclick=async()=>{ if(dirty.topics){ toast("Pehle apne badlav Save karo","bad"); return; } toast("AI topics bana raha hai, 20-40 second lagenge...","ok"); const r=await api("/api/run",{action:"refill"}); if(!r.ok) toast(r.message||"Nahi hua","bad"); tick(); };
$("#privSeg").onclick=e=>{const b=e.target.closest("button");if(!b)return;privacy=b.dataset.p;dirty.settings=true;renderSettings()};
$("#saveSettings").onclick=async()=>{
  const body={profile:$("#setProfile").value.trim(),privacy,thumbnail:$("#setThumb").checked,youtube_audited:$("#ytAudited").checked,platforms:[$("#pfYoutube").checked&&"youtube",$("#pfInstagram").checked&&"instagram"].filter(Boolean)};
  if(!body.platforms.length){ toast("Kam se kam ek platform chuno","bad"); return; }
  for(const el of $$(".key")) if(el.value.trim()) body[el.dataset.field]=el.value.trim();
  const long=Object.entries(body).find(([k,v])=>k==="profile"&&v.length>40); if(long){ toast("Profile naam bahut lamba hai. Kya aapne key yahan paste kar di?","bad"); return; }
  const r=await api("/api/settings",body); if(r.ok){ dirty.settings=false; $$(".key").forEach(e=>e.value=""); $("#saveNote").textContent="Save ho gaya ✓"; toast("Settings save ho gayi","ok"); setTimeout(()=>$("#saveNote").textContent="",4000); tick(); } else toast("Save nahi hua: "+(r.error||""),"bad"); };
$("#schedOn").onclick=async()=>{ const r=await api("/api/schedule",{action:"set",time:$("#schedTime").value}); toast(r.ok?"Roz ka schedule chalu":"Nahi hua: "+(r.error||""),r.ok?"ok":"bad"); loadSchedule(); };
$("#schedOff").onclick=async()=>{ const r=await api("/api/schedule",{action:"remove"}); toast(r.ok?"Schedule band":"Nahi hua: "+(r.error||""),r.ok?"ok":"bad"); loadSchedule(); };
$("#mkShortcut").onclick=async()=>{ const r=await api("/api/shortcut",{}); toast(r.ok?"Desktop par TechSamjho icon ban gaya":"Nahi bana: "+(r.error||""),r.ok?"ok":"bad"); };
$("#doUpdate").onclick=async()=>{ $("#updNote").textContent="Download ho raha hai..."; const r=await api("/api/update",{});
  if(!r.ok){ $("#updNote").textContent="Update nahi hua (purani files safe): "+r.error; toast("Update fail","bad"); return; }
  if(!r.changed.length){ $("#updNote").textContent="Aap latest version par ho."; return; }
  $("#updNote").textContent="Update hua: "+r.changed.join(", ")+". Naya version chalane ke liye restart karo."; $("#doRestart").hidden=false; toast("Update ho gaya","ok"); };
$("#doRestart").onclick=async()=>{ await api("/api/restart",{}); toast("Restart ho raha hai...","ok"); };
$("#doQuit").onclick=async()=>{ const busy=S.run.running; if(await ask("Panel band karoge?",busy?"Video ban rahi hai. Band karne par wo ruk jayegi.":"Ye window band ho jayegi.","Haan, band karo")){ await api("/api/quit",{force:true}); document.body.innerHTML='<p style="padding:40px;font:16px sans-serif;color:#ccc">Panel band ho gaya. Ye window band kar do.</p>'; } };
document.addEventListener("click",async e=>{
  const g=e.target.closest("[data-go]"); if(g){ e.preventDefault(); go(g.dataset.go); return; }
  const ed=e.target.closest("[data-edit]"); if(ed){ window.EDIT_ID=ed.dataset.edit; go("editor"); return; }
  const uv=e.target.closest("[data-upv]"); if(uv){ if(!await ask("Ye video upload karein?","Chuni hui video ab YouTube/Instagram par jayegi (jaisa Settings mein set hai). Jo video pehle upload ho chuki hai wo dobara nahi jati.","Haan, upload karo")) return;
    const r=await api("/api/run",{action:"upload_video",id:uv.dataset.upv}); if(!r.ok) toast(r.message||"Shuru nahi hua","bad"); else { toast("Upload shuru","ok"); go("run"); } return; }
  const o=e.target.closest("[data-open]"); if(o){ const r=await api("/api/open",{which:o.dataset.open}); if(!r.ok) toast(r.error||"Nahi khula","bad"); return; }
  const ov=e.target.closest("[data-open-video]"); if(ov){ const r=await api("/api/open",{which:"video",id:ov.dataset.openVideo}); if(!r.ok) toast(r.error||"Nahi khula","bad"); return; }
  const p=e.target.closest("[data-play]"); if(p){ const v=$("#playerVideo"); v.src="/video?id="+p.dataset.play; $("#player").showModal(); v.play().catch(()=>{}); }
});
$("#playerClose").onclick=()=>$("#player").close(); $("#player").addEventListener("close",()=>{const v=$("#playerVideo");v.pause();v.removeAttribute("src");v.load()});

/* poll */
let timer=null;
function showBanner(msg){ const b=$("#banner"); b.textContent=msg; b.classList.add("show"); }
window.addEventListener("error",e=>showBanner("Screen mein dikkat: "+(e.message||"anjaan")+" (screenshot bhejo)"));
window.addEventListener("unhandledrejection",e=>showBanner("Dikkat: "+((e.reason&&e.reason.message)||e.reason)+" (screenshot bhejo)"));
async function tick(){ clearTimeout(timer); let got=false;
  try{ S=await api("/api/state"); got=true; }
  catch(e){ offline++; showBanner("Panel se connection nahi ban raha ("+(e.message||e)+"). Shayad panel band ho gaya ya restart ho raha hai. Desktop icon ya APP.bat se dobara kholo."); }
  if(got){ if(S.error){ showBanner("Panel ne error bataya: "+S.error); S=null; }
    else { offline=0; try{ render(); if(S.errors&&S.errors.length) showBanner("Kuch data padhne mein dikkat: "+S.errors.join(" | ")); else $("#banner").classList.remove("show"); }
      catch(e){ showBanner("Screen banane mein dikkat: "+(e.message||e)+" (screenshot bhejo)"); } } }
  timer=setTimeout(tick,(S&&S.run.running)?1200:3500); }
try{ const es=new EventSource("/api/alive"); es.onerror=()=>{}; }catch(e){}
</script>
<!--STUDIO_SCRIPTS-->
<script>
go(location.hash.slice(1)||"home"); tick();
</script>
</body>
</html>
'''

def fatal(exc):
    """Without a console a crash would be invisible, so write it down and show a message box."""
    import traceback
    text = traceback.format_exc()
    try:
        with open(os.path.join(ROOT, "panel.log"), "a", encoding="utf-8") as f:
            f.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] CRASH\n{text}")
    except OSError:
        pass
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, f"Panel shuru nahi hua:\n\n{type(exc).__name__}: {exc}\n\nDetail: panel.log (is folder mein)",
                                             "TechSamjho Studio", 0x10)
        except Exception:
            pass
    raise exc


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        fatal(error)
