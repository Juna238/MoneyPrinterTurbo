"""Checks a finished video before it may be uploaded. The result is saved as qc.json next to it."""
import json
import os
import re
import subprocess

from . import footage

NAME = "qc.json"


def _run(command):
    return subprocess.run(command, capture_output=True, text=True, errors="replace")


def probe(ffmpeg, path):
    """(width, height, seconds, has_audio); zeros when the file cannot be read."""
    text = _run([ffmpeg, "-hide_banner", "-i", path]).stderr
    size = re.search(r"Stream .*Video:.*?\b(\d{3,5})x(\d{3,5})\b", text)
    length = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    seconds = (int(length[1]) * 3600 + int(length[2]) * 60 + float(length[3])) if length else 0.0
    return (int(size[1]) if size else 0, int(size[2]) if size else 0, seconds, bool(re.search(r"Stream .*Audio:", text)))


def words(text):
    return [w for w in re.split(r"[\s.,!?;:\"'()\[\]\-–—।॥…]+", str(text).lower()) if w]


def subtitle_problems(rows_text, rows, script):
    if not rows:
        return ["Subtitles khali hain"]
    if any(end <= start for start, end, *_ in rows) or any(b[0] + 0.05 < a[0] for a, b in zip(rows, rows[1:])):
        return ["Subtitles ka timing galat hai"]
    wanted, shown = words(script), set(words(rows_text))
    if wanted and sum(w in shown for w in wanted) / len(wanted) < 0.7:
        return ["Subtitles script se match nahi karte"]
    return []


def srt_text(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    except OSError:
        return ""
    return " ".join(x for x in lines if x.strip() and not x.strip().isdigit() and "-->" not in x)


def check(ffmpeg, video, source, srt, script, size, picks=(), captions_ok=True, music_ok=True):
    """video: the file that would be uploaded. source: the same pictures and voice before music/captions."""
    problems, warnings = [], []
    if not os.path.isfile(video) or os.path.getsize(video) < 2_000:
        return {"ok": False, "problems": ["Video file nahi bani ya khali hai"], "warnings": []}
    width, height, seconds, audio = probe(ffmpeg, video)
    if (width, height) != tuple(size):
        problems.append(f"Resolution {width}x{height} hai, {size[0]}x{size[1]} chahiye")
    decode = _run([ffmpeg, "-v", "error", "-i", video, "-f", "null", "-"])
    if decode.returncode or decode.stderr.strip():
        problems.append("Rendering error: video file kharab hai")
    rows = footage.subtitle_rows(srt)
    problems += subtitle_problems(srt_text(srt), rows, script)
    if rows and seconds + 0.7 < rows[-1][1]:
        problems.append("Video voice se chhoti hai (kuch hissa kat gaya)")
    if not audio:
        problems.append("Video mein awaaz hi nahi hai")
    scan = _run([ffmpeg, "-hide_banner", "-i", source if os.path.isfile(source) else video,
                 "-vf", "blackdetect=d=1.5:pix_th=0.06", "-af", "volumedetect", "-f", "null", "-"]).stderr
    if "black_start" in scan:
        problems.append("Black screen mili (koi scene missing hai)")
    mean = re.search(r"mean_volume: (-?[\d.]+|-inf) dB", scan)
    if not mean or mean[1] == "-inf" or float(mean[1]) < -40:
        problems.append("Voice bahut dheemi ya gayab hai")
    if not captions_ok:
        problems.append("Captions nahi lag paye")
    if not music_ok:
        problems.append("Background music mix nahi hua")
    shown = [p for p in picks if p.get("shown", True)]
    if len({p["id"] for p in shown}) < len(shown):
        problems.append("Ek hi clip video mein dobara aayi")
    if any(p.get("reused") for p in shown):
        warnings.append("Kuch clips pehle ki video mein bhi aa chuki hain (nayi nahi mili)")
    if not shown:
        warnings.append("Clip repeat aur scene match is video mein check nahi ho sake")
    warnings.append("Footage sahi vishay ki hai ya nahi, ye sirf dekh kar pakka ho sakta hai")
    return {"ok": not problems, "problems": problems, "warnings": warnings}


def save(folder, report):
    with open(os.path.join(folder, NAME), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)


def failed(folder):
    """The saved problems of a video that did not pass, else []. Videos without a report are old ones."""
    try:
        with open(os.path.join(folder, NAME), encoding="utf-8") as f:
            report = json.load(f)
    except (OSError, ValueError):
        return []
    return [] if report.get("ok") else list(report.get("problems") or ["Quality check fail"])
