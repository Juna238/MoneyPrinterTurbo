"""Shared helpers for the Studio modules."""
import json
import os
import re
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = "Mozilla/5.0 (TechSamjho Studio)"


def path(*parts):
    return os.path.join(ROOT, *parts)


def load_json(name, default):
    try:
        with open(path(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(name, data):
    tmp = path(name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path(name))


def http_get(url, headers=None, timeout=20, max_bytes=4_000_000):
    """Small GET helper. Raises on any error; callers turn that into a visible message."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("response too large")
    return data


def app_config():
    from app.config import config

    return config.app, config


def clean_line(text, limit=200):
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]
