"""Simple video editor: cut and reorder parts, colour, fades, music, captions and a title text.

It works on a finished video's clean version (no captions burned in) and its caption file, so
captions can be switched, resized and moved. Every edit makes a NEW file (edit-*.mp4); the
original is kept. "Use this version" swaps it in as the file that gets uploaded.
"""
import glob
import os
import re
import shutil
import subprocess
import threading
import time

from . import common

TASK = re.compile(r"^[0-9a-fA-F-]{36}$")
FILE = re.compile(r"^(upload|upload-original|edit-\d+|final-[\w.-]+)\.mp4$")
JOBS = {}
LOCK = threading.Lock()
TRANSITIONS = ["none", "fade-in", "fade-out", "slide-in", "slide-out", "zoom-in", "zoom-out", "shuffle"]
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def ffmpeg():
    exe = os.environ.get("IMAGEIO_FFMPEG_EXE")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg") or "ffmpeg"


def folder(task):
    if not TASK.match(str(task)):
        raise ValueError("Video id sahi nahi hai.")
    path = common.path("storage", "tasks", task)
    if not os.path.isdir(path):
        raise ValueError("Video ka folder nahi mila.")
    return path


def clean_video(path):
    files = sorted(glob.glob(os.path.join(path, "final-*.mp4")), key=os.path.getmtime, reverse=True)
    return os.path.basename(files[0]) if files else ""


def duration(file):
    r = subprocess.run([ffmpeg(), "-hide_banner", "-i", file], capture_output=True, text=True, errors="replace",
                       creationflags=NO_WINDOW)
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    return round(int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]), 2) if m else 0


def video_size(file):
    """(width, height) of a video; the Shorts size when it cannot be read (the old fixed behaviour)."""
    r = subprocess.run([ffmpeg(), "-hide_banner", "-i", file], capture_output=True, text=True, errors="replace",
                       creationflags=NO_WINDOW)
    for line in r.stderr.splitlines():
        if "Video:" in line:
            m = re.search(r"[ ,](\d{2,5})x(\d{2,5})[ ,\[]", line)
            if m and int(m[1]) > 0 and int(m[2]) > 0:
                return int(m[1]), int(m[2])
    return 1080, 1920


def parse_srt(file):
    cues = []
    try:
        text = open(file, encoding="utf-8-sig").read().replace("\r", "")
    except OSError:
        return cues
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.split("\n")
        for i, line in enumerate(lines):
            m = re.match(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", line.strip())
            if m:
                g = [int(x) for x in m.groups()]
                cues.append({"start": g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000,
                             "end": g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000,
                             "text": " ".join(x.strip() for x in lines[i + 1:] if x.strip())})
                break
    return cues


def songs():
    return sorted(os.path.basename(p) for p in glob.glob(common.path("resource", "songs", "*.mp3")))


def info(params):
    try:
        path = folder(params.get("id", ""))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    clean = clean_video(path)
    base = clean or ("upload.mp4" if os.path.isfile(os.path.join(path, "upload.mp4")) else "")
    if not base:
        return {"ok": False, "error": "Is folder mein video file nahi mili."}
    srt = os.path.join(path, "captions.srt")
    edits = sorted(os.path.basename(p) for p in glob.glob(os.path.join(path, "edit-*.mp4")))
    width, height = video_size(os.path.join(path, base))
    return {"ok": True, "base": base, "clean": bool(clean), "duration": duration(os.path.join(path, base)),
            "width": width, "height": height,
            "cues": parse_srt(srt), "songs": songs(), "edits": edits,
            "has_original": os.path.isfile(os.path.join(path, "upload-original.mp4")),
            "transition": (common.app_config()[0].get("auto_transition") or "none"), "transitions": TRANSITIONS}


def strip(params):
    """A sprite of 10 frames for the timeline."""
    try:
        path = folder(params.get("id", ""))
    except ValueError as exc:
        return {"error": str(exc)}
    base = clean_video(path) or "upload.mp4"
    out = os.path.join(path, "timeline.jpg")
    if not os.path.isfile(out):
        total = max(1.0, duration(os.path.join(path, base)))
        subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", os.path.join(path, base), "-vf",
                        f"fps=10/{total},scale=-2:120,tile=10x1", "-frames:v", "1", out],
                       capture_output=True, creationflags=NO_WINDOW)
    if not os.path.isfile(out):
        return {"error": "Timeline nahi bani"}
    with open(out, "rb") as f:
        return (f.read(), "image/jpeg")


def song(params):
    name = str(params.get("name", ""))
    if name not in songs():
        return {"error": "Song nahi mila"}
    with open(common.path("resource", "songs", name), "rb") as f:
        return (f.read(), "audio/mpeg")


def ass_time(t):
    t = max(0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def make_ass(cues, opts, path, dims=(1080, 1920)):
    """Captions/title file. `dims` is the video size, so a 16:9 long video is not treated as a Short."""
    width, height = dims
    portrait = height >= width
    f = height / 1920.0  # the caption size slider is defined for a 1920-high Short
    size = int(round(min(130, max(50, opts.get("cap_size", 87))) * f))
    pos = opts.get("cap_pos", "bottom")
    # margins were chosen for 1080x1920 (Short) and 1920x1080 (long); other sizes scale from those
    m = height / (1920.0 if portrait else 1080.0)
    low, high = (int(round(v * m)) for v in ((400, 260) if portrait else (70, 60)))
    side, slide = int(round(40 * m)), int(round(70 * m))
    align, marginv = {"bottom": (2, low), "middle": (5, 0), "top": (8, high)}.get(pos, (2, low))
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0", "",
             "[V4+ Styles]",
             "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,"
             "StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
             f"Style: Default,Noto Sans Devanagari,{size},&Hffffff,&Hffffff,&H0,&H0,-1,0,0,0,100,100,0,0,1,{6 * f:g},0,{align},{side},{side},{marginv},1",
             f"Style: Title,Noto Sans Devanagari,{int(size * 1.15)},&H0000E5FF,&H0000E5FF,&H0,&H0,-1,0,0,0,100,100,0,0,1,{7 * f:g},0,8,{side},{side},{high},1",
             "", "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text"]
    if opts.get("captions", True):
        for c in cues:
            text = c["text"].replace("{", "(").replace("}", ")")
            lines.append(f"Dialogue: 0,{ass_time(c['start'])},{ass_time(c['end'])},Default,,0,0,0,,{text}")
    t = opts.get("title")
    if isinstance(t, str):
        t = {"text": t}
    if isinstance(t, dict) and t.get("text"):
        text = re.sub(r"[{}\\]", "", str(t["text"]))[:80]
        try:
            start, dur = float(t.get("start", 0)), min(15.0, max(1.0, float(t.get("dur", 3))))
        except (TypeError, ValueError):
            start, dur = 0.0, 3.0
        anim = {"fade": r"{\fad(400,400)}", "slide": r"{\move(%d,%d,%d,%d,0,350)\fad(250,300)}" % (width // 2, high + slide, width // 2, high),
                "pop": r"{\fscx60\fscy60\t(0,300,\fscx100\fscy100)\fad(150,250)}"}.get(t.get("anim"), r"{\fad(400,400)}")
        place = {"top": "", "middle": r"{\an5}", "bottom": r"{\an2}"}.get(t.get("pos"), "")
        lines.append(f"Dialogue: 1,{ass_time(start)},{ass_time(start + dur)},Title,,0,0,0,,{place}{anim}{text}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def build_command(path, base, opts, total, segs, out, dims=(1080, 1920)):
    """ffmpeg command: colour -> captions -> cut/reorder -> fades -> music -> loudness."""
    c = lambda v, lo, hi, d: min(hi, max(lo, float(v if v is not None else d)))
    bright, contrast, sat = c(opts.get("brightness"), -0.3, 0.3, 0), c(opts.get("contrast"), 0.7, 1.5, 1), c(opts.get("saturation"), 0, 2, 1)
    vol = c(opts.get("voice_volume"), 0, 2, 1)
    fade = c(opts.get("fade"), 0, 2, 0)
    k = len(segs)
    w, h = dims
    g = [f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
         f"eq=brightness={bright}:contrast={contrast}:saturation={sat},"
         "ass=edit.ass:fontsdir=fonts:shaping=complex[vb]",
         f"[0:a]volume={vol}[ab]"]
    if k == 1:
        g += ["[vb]null[vs0]", "[ab]anull[as0]"]
    else:
        g += [f"[vb]split={k}" + "".join(f"[vv{i}]" for i in range(k)), f"[ab]asplit={k}" + "".join(f"[aa{i}]" for i in range(k))]
    parts = []
    for i, (s, e) in enumerate(segs):
        src_v, src_a = (f"[vs{i}]", f"[as{i}]") if k == 1 else (f"[vv{i}]", f"[aa{i}]")
        if k == 1:
            parts.append(f"[vs0]trim=start={s}:end={e},setpts=PTS-STARTPTS[v{i}]")
            parts.append(f"[as0]atrim=start={s}:end={e},asetpts=PTS-STARTPTS[a{i}]")
        else:
            parts.append(f"{src_v}trim=start={s}:end={e},setpts=PTS-STARTPTS[v{i}]")
            parts.append(f"{src_a}atrim=start={s}:end={e},asetpts=PTS-STARTPTS[a{i}]")
    g += parts
    g.append("".join(f"[v{i}][a{i}]" for i in range(k)) + f"concat=n={k}:v=1:a=1[vc][ac]")
    if fade > 0 and total > 2 * fade:
        g.append(f"[vc]fade=t=in:st=0:d={fade},fade=t=out:st={round(total - fade, 2)}:d={fade}[vout]")
        g.append(f"[ac]afade=t=in:st=0:d={fade},afade=t=out:st={round(total - fade, 2)}:d={fade}[ao]")
    else:
        g += ["[vc]null[vout]", "[ac]anull[ao]"]
    cmd = [ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-progress", "pipe:1", "-nostats", "-i", base]
    music = opts.get("music")
    if music and music in songs():
        mv = c(opts.get("music_volume"), 0, 1, 0.2)
        cmd += ["-stream_loop", "-1", "-i", common.path("resource", "songs", music)]
        g.append(f"[1:a]atrim=0:{round(total, 2)},volume={mv}[mu]")
        g.append("[ao][mu]amix=inputs=2:duration=first:dropout_transition=0,volume=2[am]")
        final_a = "[am]"
    else:
        final_a = "[ao]"
    g.append(f"{final_a}loudnorm=I=-16:TP=-1.5:LRA=11[aout]")
    cmd += ["-filter_complex", ";".join(g), "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-movflags", "+faststart", out]
    return cmd


def render(data):
    try:
        path = folder(data.get("id", ""))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    base = clean_video(path)
    clean = bool(base)
    base = base or ("upload.mp4" if os.path.isfile(os.path.join(path, "upload.mp4")) else "")
    if not base:
        return {"ok": False, "error": "Video file nahi mili."}
    dur = duration(os.path.join(path, base))
    segs = []
    for s in (data.get("segments") or [])[:12]:
        try:
            a, b = max(0.0, float(s[0])), min(dur, float(s[1]))
        except (TypeError, ValueError, IndexError):
            continue
        if b - a >= 0.3:
            segs.append((round(a, 2), round(b, 2)))
    if not segs:
        return {"ok": False, "error": "Kam se kam ek hissa (0.3 sec se bada) rakho."}
    with LOCK:
        if any(j["state"] == "running" for j in JOBS.values()):
            return {"ok": False, "error": "Ek edit pehle se ban raha hai. Khatam hone do."}
    opts = {k: data[k] for k in ("brightness", "contrast", "saturation", "voice_volume", "fade", "music",
                                  "music_volume", "cap_size", "cap_pos", "title") if data.get(k) is not None}
    opts["captions"] = bool(data.get("captions", True)) and clean
    cues = parse_srt(os.path.join(path, "captions.srt")) if opts["captions"] else []
    fonts = os.path.join(path, "fonts")
    os.makedirs(fonts, exist_ok=True)
    font = common.path("resource", "fonts", "NotoSansDevanagari-Regular.ttf")
    if os.path.isfile(font):
        shutil.copy(font, fonts)
    dims = video_size(os.path.join(path, base))
    try:
        make_ass(cues, opts, os.path.join(path, "edit.ass"), dims)
    except (OSError, ValueError, TypeError) as exc:
        return {"ok": False, "error": f"Title/captions banane mein dikkat: {exc}"}
    total = round(sum(e - s for s, e in segs), 2)
    name = f"edit-{int(time.time())}.mp4"
    job = name
    cmd = build_command(path, base, opts, total, segs, name, dims)
    with LOCK:
        JOBS[job] = {"state": "running", "pct": 0, "error": "", "file": name, "task": os.path.basename(path), "total": total}
    threading.Thread(target=run_ffmpeg, args=(job, cmd, path, total), daemon=True).start()
    return {"ok": True, "job": job}


def run_ffmpeg(job, cmd, path, total):
    err = []
    try:
        proc = subprocess.Popen(cmd, cwd=path, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
                                creationflags=NO_WINDOW)
        threading.Thread(target=lambda: err.extend(proc.stderr.readlines()), daemon=True).start()
        for line in proc.stdout:
            m = re.match(r"out_time_(?:us|ms)=(\d+)", line)
            if m and total:
                JOBS[job]["pct"] = min(99, int(int(m[1]) / 1e6 / total * 100))
        proc.wait()
        if proc.returncode or not os.path.isfile(os.path.join(path, JOBS[job]["file"])):
            raise RuntimeError("".join(err)[-400:] or "ffmpeg fail")
        JOBS[job].update(state="done", pct=100)
    except Exception as exc:
        try:
            os.remove(os.path.join(path, JOBS[job]["file"]))
        except OSError:
            pass
        JOBS[job].update(state="error", error=str(exc)[-400:])


def status(params):
    job = JOBS.get(str(params.get("job", "")))
    return job or {"state": "unknown", "error": "Is edit ka record nahi mila."}


def apply(data):
    """Make an edited file the one that is uploaded. The first time, the original is kept aside."""
    try:
        path = folder(data.get("id", ""))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    name = str(data.get("name", ""))
    src = os.path.join(path, name)
    if not re.match(r"^edit-\d+\.mp4$", name) or not os.path.isfile(src):
        return {"ok": False, "error": "Edit file nahi mili."}
    up, orig = os.path.join(path, "upload.mp4"), os.path.join(path, "upload-original.mp4")
    if os.path.isfile(up) and not os.path.isfile(orig):
        shutil.copy2(up, orig)
    shutil.copy2(src, up)
    thumb = os.path.join(path, "timeline.jpg")
    if os.path.isfile(thumb):
        os.remove(thumb)
    return {"ok": True}


def restore(data):
    try:
        path = folder(data.get("id", ""))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    orig = os.path.join(path, "upload-original.mp4")
    if not os.path.isfile(orig):
        return {"ok": False, "error": "Original save nahi hui (abhi koi edit apply nahi hua)."}
    shutil.copy2(orig, os.path.join(path, "upload.mp4"))
    return {"ok": True}


def set_transition(data):
    mode = str(data.get("mode", "none"))
    if mode not in TRANSITIONS:
        return {"ok": False, "error": "Ye transition nahi hai."}
    app, config = common.app_config()
    app["auto_transition"] = mode
    config.save_config()
    return {"ok": True}


GET = {"/api/editor/info": info, "/api/editor/strip": strip, "/api/editor/status": status, "/api/editor/song": song}
POST = {"/api/editor/render": render, "/api/editor/apply": apply, "/api/editor/restore": restore,
        "/api/editor/transition": set_transition}
