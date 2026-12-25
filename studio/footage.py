"""Footage that follows the script scene by scene and is not repeated between videos.

The narration timings (subtitle.srt) are cut into slots of a few seconds. Each slot gets a stock clip
searched with the words of the scene being spoken. Clips already used in an earlier video are skipped;
state/used_footage.json remembers them. When no new video is left, a new photo (shown with a slow
zoom) is used, and only after that the clip that was used longest ago.
"""
import glob
import math
import os
import re
import time

from . import clips, common

USED = "state/used_footage.json"
MAX_USED = 8000
PHOTO_API = "https://pixabay.com/api/"
MAX_BYTES = 60 * 1048576  # bigger renditions only slow the download down
PREFIX = "scene-"
TIMING = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")


# ---- timing ------------------------------------------------------------------------------------
def subtitle_rows(path):
    """[(start, end, characters)] of every subtitle line."""
    with open(path, encoding="utf-8-sig") as f:
        blocks = re.split(r"\n\s*\n", f.read().replace("\r", ""))
    rows = []
    for block in blocks:
        lines = block.strip().split("\n")
        for i, line in enumerate(lines):
            m = TIMING.search(line)
            if m:
                n = [int(x) for x in m.groups()]
                rows.append((n[0] * 3600 + n[1] * 60 + n[2] + n[3] / 1000,
                             n[4] * 3600 + n[5] * 60 + n[6] + n[7] / 1000,
                             max(1, len("".join(lines[i + 1:]).strip()))))
                break
    return rows


def scene_slots(scenes, rows, clip_seconds):
    """For every slot of clip_seconds, which scene is being spoken in its middle."""
    if not scenes or not rows:
        return []
    weights = [max(1, len(s["line"])) for s in scenes]
    ends = [sum(weights[:i + 1]) / sum(weights) for i in range(len(weights))]
    total = sum(r[2] for r in rows)

    def progress(t):  # share of the narration already spoken at time t
        done = 0
        for start, end, size in rows:
            if t < start:
                break
            if t < end:
                return (done + size * (t - start) / max(0.001, end - start)) / total
            done += size
        return done / total

    count = math.ceil((rows[-1][1] + 1.5) / clip_seconds) + 1  # one spare, so nothing has to loop
    slots = []
    for i in range(count):
        share = progress((i + 0.5) * clip_seconds)
        slots.append(next((n for n, end in enumerate(ends) if share < end), len(scenes) - 1))
    return slots


# ---- searching ---------------------------------------------------------------------------------
def rendition(videos, portrait_target, portrait_source):
    """The smallest file that still looks sharp on the output, never a huge one."""
    files = [v for v in (videos or {}).values()
             if isinstance(v, dict) and v.get("url") and v.get("height") and v.get("width")
             and (v.get("size") or 0) <= MAX_BYTES]
    if not files:
        return None
    files.sort(key=lambda v: v["width"] * v["height"])
    if portrait_target:
        wanted = 1920 if portrait_source else 1440  # a wide clip loses its sides when cut to 9:16
        sharp = [v for v in files if v["height"] >= wanted]
    else:
        sharp = [v for v in files if v["width"] >= 1920]
    best = sharp[0] if sharp else files[-1]
    return best if best["height"] >= 720 else None


def pixabay_videos(term, portrait, seconds):
    words = clips.tokens(term)
    out = []
    for hit in clips.raw_search(term, 1, 50).get("hits", []):
        videos = hit.get("videos") or {}
        shape = videos.get("medium") or videos.get("small") or {}
        tall = (shape.get("height") or 0) > (shape.get("width") or 0)
        file = rendition(videos, portrait, tall)
        if not file or (hit.get("duration") or 0) < seconds or (not portrait and tall):
            continue
        out.append({"id": f"pixabay:{hit.get('id')}", "url": file["url"], "kind": "video", "tall": tall,
                    "match": len(words & clips.tokens(hit.get("tags", ""))), "page": hit.get("pageURL", "")})
    return out


def pixabay_photos(term, portrait, seconds):
    words = clips.tokens(term)
    data = clips.raw_search(term, 1, 30, api=PHOTO_API,
                            extra={"image_type": "photo", "orientation": "vertical" if portrait else "horizontal"})
    return [{"id": f"pixabay-photo:{h.get('id')}", "url": h["largeImageURL"], "kind": "image", "tall": portrait,
             "match": len(words & clips.tokens(h.get("tags", ""))), "page": h.get("pageURL", "")}
            for h in data.get("hits", []) if h.get("largeImageURL")]


def _material_videos(provider):
    """Pexels and Coverr through the app's own search, which already checks size and orientation."""
    def search(term, portrait, seconds):
        import importlib

        from app.models.schema import VideoAspect

        module = importlib.import_module(f"app.providers.material.{provider}")
        aspect = VideoAspect.portrait if portrait else VideoAspect.landscape
        words = clips.tokens(term)
        out = []
        for item in getattr(module, f"search_videos_{provider}")(term, seconds, aspect):
            info = item.source_info or {}
            ident = info.get("asset_id") or item.url.split("?", 1)[0]
            out.append({"id": f"{provider}:{ident}", "url": item.url, "kind": "video", "tall": portrait,
                        "match": len(words & clips.tokens(info.get("source_page") or "")),
                        "page": info.get("source_page") or ""})
        return out
    return search


def sources():
    """(video searches, photo searches) for the stock services that have a key."""
    app, _ = common.app_config()

    def has(name):
        value = app.get(name)
        return any(str(x or "").strip() for x in (value if isinstance(value, list) else [value]))

    videos, photos = [], []
    if has("pixabay_api_keys"):
        videos.append(pixabay_videos)
        photos.append(pixabay_photos)
    for provider in ("pexels", "coverr"):
        if has(f"{provider}_api_keys"):
            videos.append(_material_videos(provider))
    return videos, photos


# ---- downloading -------------------------------------------------------------------------------
def download(candidate):
    """Save one clip or photo into the folder the video builder reads local files from."""
    from app.services import material
    from app.utils import utils

    folder = utils.storage_dir("local_videos", create=True)
    stem = PREFIX + re.sub(r"[^A-Za-z0-9]+", "-", candidate["id"])[-60:]
    if candidate["kind"] == "image":
        path = os.path.join(folder, stem + ".jpg")
        blob = common.http_get(candidate["url"], timeout=60, max_bytes=20_000_000)
        if len(blob) < 5_000:
            return ""
        with open(path, "wb") as f:
            f.write(blob)
        return path
    path = os.path.join(folder, stem + ".mp4")
    if os.path.isfile(path) and os.path.getsize(path) > 10_000:
        return path
    saved = material.save_video(candidate["url"], folder)
    if not saved:
        return ""
    os.replace(saved, path)
    return path


def clean_old(days=1):
    """Delete only the files this module downloaded (and their photo clips) from earlier days."""
    from app.utils import utils

    folder = utils.storage_dir("local_videos", create=True)
    for name in glob.glob(os.path.join(folder, PREFIX + "*")):
        try:
            if time.time() - os.path.getmtime(name) > days * 86400:
                os.remove(name)
        except OSError:
            pass


# ---- choosing ----------------------------------------------------------------------------------
def used():
    data = common.load_json(USED, {})
    return data if isinstance(data, dict) else {}


def mark_used(picks, topic):
    """Call after the video is really made, so a failed try does not use up clips."""
    os.makedirs(common.path("state"), exist_ok=True)
    data = used()
    for pick in [p for p in picks if p.get("shown", True)]:
        old = data.pop(pick["id"], {})
        data[pick["id"]] = {"count": int(old.get("count", 0)) + 1, "last": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "topic": common.clean_line(topic, 100)}
    for key in list(data)[:-MAX_USED]:
        del data[key]
    common.save_json(USED, data)


def collect(scenes, general, rows, clip_seconds, portrait, log=print):
    """One file per slot, in order. Returns [] when the stock services could not supply enough."""
    videos, photos = sources()
    slots = scene_slots(scenes, rows, clip_seconds)
    if not videos or not slots:
        return []
    history, memo, taken, picks, errors = used(), {}, set(), [], []

    def results(search, term):
        if (search, term) not in memo:
            try:
                memo[(search, term)] = search(term, portrait, clip_seconds)
            except Exception as exc:
                errors.append(str(exc))
                memo[(search, term)] = []
        return memo[(search, term)]

    def options(searches, terms):
        for term in terms:
            found = [c for search in searches for c in results(search, term) if c["id"] not in taken]
            # tagged with the searched words first, then clips that are already vertical
            found.sort(key=lambda c: (c["match"] == 0, c["tall"] != portrait))
            yield from ((term, c) for c in found)

    def fetch(candidate):
        taken.add(candidate["id"])
        try:
            return download(candidate)
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
            return ""

    def first_new(terms):
        tries = 0
        for searches, words in ((videos, terms), (photos, terms), (videos, general), (photos, general)):
            for term, candidate in options(searches, words):
                if candidate["id"] in history:
                    continue
                path = fetch(candidate)
                if path:
                    return term, candidate, path, False
                tries += 1
                if tries >= 5:  # the network is down, not one bad file
                    return None
        return None

    def oldest_used(terms):
        found = list(options(videos + photos, terms + general))
        found.sort(key=lambda pair: history.get(pair[1]["id"], {}).get("last", ""))
        for term, candidate in found[:5]:
            path = fetch(candidate)
            if path:
                return term, candidate, path, True
        return None

    clean_old()
    for number, scene_index in enumerate(slots, 1):
        terms = scenes[scene_index].get("search") or general
        chosen = first_new(terms) or oldest_used(terms)
        if not chosen:
            continue
        term, candidate, path, reused = chosen
        picks.append({"id": candidate["id"], "file": path, "scene": scene_index + 1, "term": term,
                      "kind": candidate["kind"], "reused": reused,
                      # spare clips after the narration never appear in the video
                      "shown": (number - 1) * clip_seconds < rows[-1][1] + 0.5})
        kind = "photo" if candidate["kind"] == "image" else "video"
        log(f"Clip {number}/{len(slots)}: scene {scene_index + 1} '{term}' ({kind}"
            f"{', pehle use hui thi: nayi nahi mili' if reused else ''})")
    if len(picks) < math.ceil(len(slots) * 0.7):
        log(f"Scene ke hisaab se poori clips nahi mili ({len(picks)}/{len(slots)})"
            + (f": {errors[-1][:160]}" if errors else ""))
        return []
    return picks
