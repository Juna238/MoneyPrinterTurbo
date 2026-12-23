"""Job records in a small SQLite database, so work survives restarts and new cloud runs.

Every video job stores its steps (script, video, captions, upload). A job that was cut off
is picked up again from its last finished step. An upload that was started but never
confirmed is never repeated automatically, because that could post the same video twice.
"""
import json
import os
import sqlite3
import threading
import time
import uuid
from datetime import datetime

from . import common

LOCK = threading.Lock()
STAGES = ["script", "video", "captions", "upload"]
FIELDS = ("status", "stage", "draft_id", "final_id", "script", "voice", "video", "upload_state",
          "upload_note", "attempts", "error", "source")


def db_path():
    os.makedirs(common.path("state"), exist_ok=True)
    return common.path("state", "studio.db")


def connect():
    con = sqlite3.connect(db_path(), timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, topic TEXT, created TEXT, updated TEXT, status TEXT, stage TEXT,
            draft_id TEXT, final_id TEXT, script TEXT, voice TEXT, video TEXT,
            upload_state TEXT DEFAULT 'none', upload_note TEXT DEFAULT '', attempts INTEGER DEFAULT 0,
            error TEXT DEFAULT '', source TEXT DEFAULT 'auto');
        CREATE TABLE IF NOT EXISTS events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, time TEXT, stage TEXT, kind TEXT, message TEXT);
    """)
    return con


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def create(topic, source="auto", voice=""):
    job = uuid.uuid4().hex[:12]
    with LOCK, connect() as con:
        con.execute("INSERT INTO jobs(id,topic,created,updated,status,stage,voice,source) VALUES(?,?,?,?,?,?,?,?)",
                    (job, topic, now(), now(), "running", "script", voice, source))
    event(job, "script", "start", "Job shuru hua")
    return job


def get(job):
    with connect() as con:
        row = con.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
    return dict(row) if row else None


def update(job, **fields):
    keys = [k for k in fields if k in FIELDS]
    if not keys:
        return
    sets = ",".join(f"{k}=?" for k in keys) + ",updated=?"
    with LOCK, connect() as con:
        con.execute(f"UPDATE jobs SET {sets} WHERE id=?", [fields[k] for k in keys] + [now(), job])


def event(job, stage, kind, message):
    with LOCK, connect() as con:
        con.execute("INSERT INTO events(job_id,time,stage,kind,message) VALUES(?,?,?,?,?)",
                    (job, now(), stage, kind, str(message)[:400]))


def bump_attempt(job):
    with LOCK, connect() as con:
        con.execute("UPDATE jobs SET attempts=attempts+1, updated=? WHERE id=?", (now(), job))


def recover():
    """Call at start. Jobs left 'running' by a stopped run are marked interrupted."""
    with LOCK, connect() as con:
        rows = con.execute("SELECT id FROM jobs WHERE status='running'").fetchall()
        for row in rows:
            con.execute("UPDATE jobs SET status='interrupted', updated=? WHERE id=?", (now(), row["id"]))
            con.execute("INSERT INTO events(job_id,time,stage,kind,message) VALUES(?,?,?,?,?)",
                        (row["id"], now(), "", "interrupted", "Pichla run beech mein ruk gaya tha"))
    return [r["id"] for r in rows]


def find_resumable(topic=None, max_age_hours=48, source="auto"):
    """Newest unfinished job (for this topic, or any). Jobs with an unclear upload are never resumed.
    `source` keeps Shorts (auto) and long videos (long) apart."""
    cutoff = time.time() - max_age_hours * 3600
    sql = ("SELECT * FROM jobs WHERE status IN ('interrupted','failed') AND source=? "
           "AND upload_state IN ('none','failed')")
    with connect() as con:
        if topic is None:
            rows = con.execute(sql + " ORDER BY updated DESC LIMIT 5", (source,)).fetchall()
        else:
            rows = con.execute(sql + " AND topic=? ORDER BY updated DESC LIMIT 5", (source, topic)).fetchall()
    for row in rows:
        try:
            when = datetime.strptime(row["updated"], "%Y-%m-%d %H:%M:%S").timestamp()
        except ValueError:
            continue
        if when >= cutoff:
            return dict(row)
    return None


def by_final(task_id):
    with connect() as con:
        row = con.execute("SELECT * FROM jobs WHERE final_id=? ORDER BY created DESC LIMIT 1", (task_id,)).fetchone()
    return dict(row) if row else None


def by_video(path):
    with connect() as con:
        row = con.execute("SELECT * FROM jobs WHERE video=? ORDER BY created DESC LIMIT 1", (path,)).fetchone()
    return dict(row) if row else None


def unclear_uploads():
    with connect() as con:
        return [dict(r) for r in con.execute("SELECT * FROM jobs WHERE upload_state='started' ORDER BY updated DESC")]


def stage_done(job, stage):
    """Mark a step finished and move the job to the next one."""
    nxt = STAGES[min(STAGES.index(stage) + 1, len(STAGES) - 1)]
    update(job, stage=nxt)
    event(job, stage, "done", f"{stage} poora hua")


def listing(_params=None):
    with connect() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM jobs ORDER BY created DESC LIMIT 40")]
        for row in rows:
            row["script"] = (row["script"] or "")[:140]
            row["events"] = [dict(e) for e in con.execute(
                "SELECT time,stage,kind,message FROM events WHERE job_id=? ORDER BY id DESC LIMIT 8", (row["id"],))]
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    unclear = [r["id"] for r in rows if r["upload_state"] == "started"]
    return {"jobs": rows, "counts": counts, "unclear": unclear, "db": os.path.relpath(db_path(), common.ROOT)}


def mark_uploaded(data):
    """The user checked YouTube/Instagram and the video is there: close the job for good."""
    job = get(str(data.get("id", "")))
    if not job:
        return {"ok": False, "error": "Job nahi mila"}
    update(job["id"], status="uploaded", upload_state="success", error="")
    event(job["id"], "upload", "manual", "Aapne confirm kiya ki video upload ho chuki hai")
    return {"ok": True}


def discard(data):
    job = get(str(data.get("id", "")))
    if not job:
        return {"ok": False, "error": "Job nahi mila"}
    update(job["id"], status="discarded")
    event(job["id"], "", "manual", "Aapne job band kar diya")
    return {"ok": True}


def allow_retry(data):
    """The user checked and the video is NOT online: allow one more upload attempt."""
    job = get(str(data.get("id", "")))
    if not job:
        return {"ok": False, "error": "Job nahi mila"}
    update(job["id"], status="interrupted", upload_state="failed", error="")
    event(job["id"], "upload", "manual", "Aapne bataya ki video online nahi hai: dobara upload ki ijazat di")
    return {"ok": True}


GET = {"/api/jobs": listing}
POST = {"/api/jobs/uploaded": mark_uploaded, "/api/jobs/discard": discard, "/api/jobs/retry_upload": allow_retry}
