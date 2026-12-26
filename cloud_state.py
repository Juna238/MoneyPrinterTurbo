"""Keeps progress between cloud runs (GitHub Actions starts every run on an empty machine).

restore: bring back topics, history, upload records, the job database and any finished-but-not-uploaded
         video from the private-state branch `bot-data`.
save:    write them back. The branch has ONE commit that is replaced each time, so the repository
         never grows. No keys are stored there.
Environment: GITHUB_TOKEN + GITHUB_REPOSITORY (set by GitHub), or STATE_REMOTE (a git URL, for tests).
"""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
BRANCH = "bot-data"
FILES = ["topics.txt", "history.txt", "topics_long.txt", "history_long.txt", "uploads.jsonl", "tool_events.jsonl",
         os.path.join("state", "studio.db"), os.path.join("state", "toolhub.json"),
         os.path.join("state", "topic_plans.json"), os.path.join("state", "used_footage.json"),
         os.path.join("state", "used_music.json")]
# (topic list, history) of Shorts and of long videos: each list is merged on its own
TOPIC_SETS = [("topics.txt", "history.txt"), ("topics_long.txt", "history_long.txt")]
MAX_MB = 60


def remote():
    url = os.environ.get("STATE_REMOTE")
    if url:
        return url
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        raise SystemExit("GITHUB_TOKEN / GITHUB_REPOSITORY missing: cannot reach the state branch.")
    return f"https://x-access-token:{token}@github.com/{repo}.git"


def git(args, cwd, check=True):
    return subprocess.run(["git"] + args, cwd=cwd, check=check, capture_output=True, text=True)


def pending_media():
    """upload.mp4 (+ thumbnail, pack) of jobs that are not finished, so a later run can upload them."""
    db = os.path.join(ROOT, "state", "studio.db")
    out = []
    if not os.path.isfile(db):
        return out
    try:
        con = sqlite3.connect(db)
        rows = con.execute("SELECT final_id FROM jobs WHERE upload_state!='success' AND status IN "
                           "('interrupted','failed','running','needs_check','ready') AND final_id!=''").fetchall()
        con.close()
    except sqlite3.Error:
        return out
    for (final,) in rows:
        folder = os.path.join("storage", "tasks", final)
        video = os.path.join(ROOT, folder, "upload.mp4")
        if os.path.isfile(video) and os.path.getsize(video) < MAX_MB * 1048576:
            for name in ("upload.mp4", "thumbnail.jpg", "upload_pack.txt"):
                if os.path.isfile(os.path.join(ROOT, folder, name)):
                    out.append(os.path.join(folder, name))
    return out


def read_lines(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return [x.strip() for x in f.read().splitlines() if x.strip()]
    except OSError:
        return []


def consumed_topics(history_path):
    done = set()
    for line in read_lines(history_path):
        parts = line.split("\t")
        if len(parts) >= 3 and parts[1].split(":")[0] in ("UPLOADED", "UPLOAD_FAILED", "VIDEO_READY"):
            done.add(parts[-1])
    return done


def restore():
    tmp = tempfile.mkdtemp()
    try:
        git(["init", "-q"], tmp)
        got = git(["fetch", "-q", "--depth=1", remote(), BRANCH], tmp, check=False)
        if got.returncode:
            print("Pichli state nahi mili (pehla run ho sakta hai): sab kuch repo ke hisaab se chalega.")
            return 0
        git(["checkout", "-q", "FETCH_HEAD"], tmp)
        repo_topics = {name: read_lines(os.path.join(ROOT, name)) for name, _ in TOPIC_SETS}
        for root, _, names in os.walk(tmp):
            if os.sep + ".git" in root + os.sep:
                continue
            for name in names:
                src = os.path.join(root, name)
                rel = os.path.relpath(src, tmp)
                dst = os.path.join(ROOT, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
        # topics: the saved (shortened) list wins; topics you added to the repo file are kept unless already used
        for name, history in TOPIC_SETS:
            saved = read_lines(os.path.join(ROOT, name))
            used = consumed_topics(os.path.join(ROOT, history))
            extra = [t for t in repo_topics[name] if t not in saved and t not in used]
            if not (saved or extra) and not repo_topics[name]:
                continue  # nothing saved and nothing in the repo: leave the file alone
            with open(os.path.join(ROOT, name), "w", encoding="utf-8") as f:
                f.write("\n".join(saved + extra) + "\n")
            print(f"State wapas mili. {name}: {len(saved) + len(extra)} topics ({len(extra)} repo se naye).")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def save():
    tmp = tempfile.mkdtemp()
    try:
        db = os.path.join(ROOT, "state", "studio.db")
        if os.path.isfile(db):
            try:
                con = sqlite3.connect(db)
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                con.close()
            except sqlite3.Error:
                pass
        count = 0
        for rel in FILES + pending_media():
            src = os.path.join(ROOT, rel)
            if os.path.isfile(src):
                os.makedirs(os.path.dirname(os.path.join(tmp, rel)) or tmp, exist_ok=True)
                shutil.copy2(src, os.path.join(tmp, rel))
                count += 1
        if count == 0:
            print("Save karne ke liye abhi koi file nahi.")
            return 0
        git(["init", "-q", "-b", "main"], tmp)
        git(["config", "user.name", "github-actions"], tmp)
        git(["config", "user.email", "actions@users.noreply.github.com"], tmp)
        git(["add", "-A"], tmp)
        git(["commit", "-q", "-m", "state"], tmp)
        pushed = git(["push", "-q", "--force", remote(), f"HEAD:refs/heads/{BRANCH}"], tmp, check=False)
        if pushed.returncode:
            err = (pushed.stderr or "").replace(os.environ.get("GITHUB_TOKEN", "x" * 40), "***")
            print("State save nahi hui:", err[-300:])
            return 1
        print(f"State save ho gayi ({count} files).")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    sys.exit({"restore": restore, "save": save}.get(cmd, lambda: print("use: restore | save") or 2)())
