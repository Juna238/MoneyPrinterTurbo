"""Long videos (16:9, about 7 minutes, YouTube only): their own topic list and history.

The video itself is made by `auto.py --long`. This module only shows and edits the long-video
topic list and lists the recent long videos, so the Shorts lists stay untouched.
"""
import json
import os

from . import common

TOPICS = "topics_long.txt"
HISTORY = "history_long.txt"


def _lines(name):
    try:
        with open(common.path(name), encoding="utf-8-sig") as f:
            return [x.strip() for x in f.read().splitlines() if x.strip()]
    except OSError:
        return []


def _links():
    found = {}
    for line in _lines("uploads.jsonl"):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        found[rec.get("topic", "")] = rec.get("links", {})
    return found


def listing(_params=None):
    links = _links()
    rows = []
    for line in _lines(HISTORY)[-30:]:
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        status, topic = parts[1], parts[-1]
        ok = status.startswith("UPLOADED")
        rows.append({"time": parts[0], "status": status.split(":", 1)[0], "topic": topic,
                     "error": status.split(":", 1)[1].strip()[:200] if (":" in status and not ok) else "",
                     "links": links.get(topic, {}) if ok else {}})
    rows.reverse()
    return {"topics": _lines(TOPICS), "rows": rows, "last_failed_upload": bool(rows) and rows[0]["status"] == "UPLOAD_FAILED"}


def save_topics(data):
    lines = []
    for raw in str(data.get("text", "")).splitlines():
        line = " ".join(raw.split())[:100]
        if line and line not in lines:
            lines.append(line)
    tmp = common.path(TOPICS + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("".join(x + "\n" for x in lines))
    os.replace(tmp, common.path(TOPICS))
    return {"ok": True, "count": len(lines)}


GET = {"/api/long": listing}
POST = {"/api/long/topics": save_topics}
