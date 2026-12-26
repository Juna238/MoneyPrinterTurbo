"""One place to see what the automation is doing. Every number is read from the app's own records;
when a service does not tell us something (for example how much quota is left) it says so."""
import json
import os

from . import common

GOOD = ("Active", "Available")
BAD = ("Limit Reached", "Rate Limited", "Authentication Required", "Temporarily Unavailable")


def _lines(name):
    try:
        with open(common.path(name), encoding="utf-8-sig") as f:
            return [x.strip() for x in f if x.strip()]
    except OSError:
        return []


def _jobs():
    from . import jobs

    with jobs.connect() as con:
        counts = dict(con.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
        running = [dict(r) for r in con.execute(
            "SELECT topic, stage, updated FROM jobs WHERE status='running' ORDER BY updated DESC LIMIT 5")]
    return counts, running


def overview(_params=None):
    from . import toolhub, trending

    counts, running = _jobs()
    queue = _lines("topics.txt"), _lines("topics_long.txt")
    plans = common.load_json("state/topic_plans.json", {})
    history = []
    for kind, name in (("Short", "history.txt"), ("Long", "history_long.txt")):
        for line in _lines(name):
            parts = line.split("\t")
            if len(parts) >= 3:
                history.append({"time": parts[0], "status": parts[1].split(":")[0], "topic": parts[-1], "kind": kind})
    history.sort(key=lambda r: r["time"], reverse=True)

    app, config = common.app_config()
    chains = toolhub.report(app, {"azure": getattr(config, "azure", {}), "elevenlabs": getattr(config, "elevenlabs", {})})
    tools = [{**row, "group": chain["title"]} for chain in chains for row in chain["rows"]
             if row["status"] != "Key nahi hai"]
    switched = []
    for line in _lines("tool_events.jsonl")[-200:]:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("status") == "switched":
            switched.append({k: str(event.get(k, ""))[:160] for k in ("time", "tool", "detail")})
    found = trending.CACHE.get("data")
    return {
        "ok": True,
        "numbers": {
            "queued": len(queue[0]) + len(queue[1]),
            "trending": len(found["items"]) if found else None,
            "scripts": len(plans) if isinstance(plans, dict) else 0,
            "running": counts.get("running", 0),
            # videos uploaded before job records existed are only in the history file
            "completed": max(counts.get("uploaded", 0), sum(r["status"] == "UPLOADED" for r in history))
            + counts.get("ready", 0),
            "failed": counts.get("failed", 0) + counts.get("interrupted", 0),
            "pending": counts.get("ready", 0) + counts.get("needs_check", 0),
            "uploaded": sum(r["status"] == "UPLOADED" for r in history),
        },
        "next": {"short": (queue[0] or [""])[0], "long": (queue[1] or [""])[0]},
        "running": running,
        "active": [t for t in tools if t["status"] in GOOD],
        "failing": [t for t in tools if t["status"] in BAD],
        "switched": switched[-8:][::-1],
        "history": history[:10],
        "report": os.path.isfile(common.path("tool_events.jsonl")),
    }


GET = {"/api/dashboard": overview}
