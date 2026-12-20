"""App name and app icon that the user can change from the Settings page."""
import base64
import io
import os

from . import common

DEFAULT_NAME = "TechSamjho Studio"


def info():
    data = common.load_json("studio.json", {})
    custom = os.path.isfile(common.path("branding", "logo.png"))
    return {"name": data.get("name") or DEFAULT_NAME, "custom_icon": custom}


def set_name(data):
    name = common.clean_line(data.get("name"), 30)
    if len(name) < 2:
        return {"ok": False, "error": "Naam kam se kam 2 akshar ka rakho."}
    store = common.load_json("studio.json", {})
    store["name"] = name
    common.save_json("studio.json", store)
    return {"ok": True, "name": name}


def set_icon(data):
    from PIL import Image

    raw = str(data.get("png_b64", ""))
    if "," in raw[:80]:
        raw = raw.split(",", 1)[1]
    try:
        blob = base64.b64decode(raw, validate=False)
        img = Image.open(io.BytesIO(blob))
        img.load()
    except Exception:
        return {"ok": False, "error": "Ye image file nahi padh paye. PNG ya JPG chuno."}
    if min(img.size) < 64:
        return {"ok": False, "error": "Image bahut chhoti hai (kam se kam 64x64 chahiye)."}
    img = img.convert("RGBA")
    side = min(img.size)
    left, top = (img.width - side) // 2, (img.height - side) // 2
    img = img.crop((left, top, left + side, top + side)).resize((256, 256), Image.LANCZOS)
    os.makedirs(common.path("branding"), exist_ok=True)
    img.save(common.path("branding", "logo.png"), format="PNG")
    img.save(common.path("branding", "icon.ico"), format="ICO",
             sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    return {"ok": True}


def reset_icon(_data=None):
    for name in ("logo.png", "icon.ico"):
        try:
            os.remove(common.path("branding", name))
        except OSError:
            pass
    return {"ok": True}


def logo_bytes():
    file = common.path("branding", "logo.png")
    if os.path.isfile(file):
        with open(file, "rb") as f:
            return f.read()
    return None


def icon_file():
    file = common.path("branding", "icon.ico")
    return file if os.path.isfile(file) else None


GET = {"/api/branding": lambda params: info()}
POST = {"/api/branding/name": set_name, "/api/branding/icon": set_icon, "/api/branding/reset": reset_icon}
