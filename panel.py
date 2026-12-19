"""One-click control panel (runs only on this PC). Start it with APP.bat."""
import glob
import json
import os
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
PORT = 8765
RUN = {"proc": None, "log": [], "title": ""}
LOCK = threading.Lock()


def read(path):
    try:
        with open(os.path.join(ROOT, path), encoding="utf-8-sig") as f:
            return f.read()
    except OSError:
        return ""


def history_rows():
    rows = []
    for line in read("history.txt").splitlines()[-15:]:
        parts = line.split("\t")
        rows.append({"time": parts[0], "status": parts[1] if len(parts) > 1 else "",
                     "topic": parts[-1] if len(parts) > 2 else ""})
    return rows[::-1]


def latest_video():
    files = glob.glob(os.path.join(ROOT, "storage", "tasks", "*", "upload.mp4"))
    return max(files, key=os.path.getmtime) if files else ""


def get_settings():
    from app.config import config

    a = config.app
    return {
        "profile": a.get("upload_post_username", ""),
        "platforms": a.get("auto_platforms", ["youtube", "instagram"]),
        "privacy": a.get("auto_youtube_privacy", "private"),
        "keys": {k: bool(a.get(k)) for k in
                 ("gemini_api_key", "upload_post_api_key", "groq_api_key", "openrouter_api_key")}
        | {"pixabay": bool([x for x in (a.get("pixabay_api_keys") or []) if x])},
    }


def save_settings(data):
    from app.config import config

    a = config.app
    if data.get("profile"):
        a["upload_post_username"] = data["profile"].strip()
    plats = [p for p in data.get("platforms", []) if p in ("youtube", "instagram")]
    if plats:
        a["auto_platforms"] = plats
    if data.get("privacy") in ("private", "unlisted", "public"):
        a["auto_youtube_privacy"] = data["privacy"]
    for key in ("gemini_api_key", "upload_post_api_key", "groq_api_key", "openrouter_api_key"):
        if data.get(key, "").strip():
            a[key] = data[key].strip()
    if data.get("pixabay", "").strip():
        a["pixabay_api_keys"] = [k.strip() for k in data["pixabay"].split(",") if k.strip()]
    config.save_config()


def pump(proc):
    for line in proc.stdout:
        with LOCK:
            RUN["log"].append(line.rstrip())
            del RUN["log"][:-400]
    proc.wait()
    with LOCK:
        RUN["log"].append(f"--- Khatam (code {proc.returncode}) ---")


def start(action):
    with LOCK:
        if RUN["proc"] and RUN["proc"].poll() is None:
            return False
        args = [sys.executable, os.path.join(ROOT, "auto.py")] + (["--reupload"] if action == "reupload" else [])
        RUN["log"] = ["--- Shuru ---"]
        proc = subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                env={**os.environ, "PYTHONUTF8": "1"}, encoding="utf-8", errors="replace")
        RUN["proc"] = proc
    threading.Thread(target=pump, args=(proc,), daemon=True).start()
    return True


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # The browser drops video connections when you seek or reload; that is normal.
        if isinstance(sys.exc_info()[1], (ConnectionError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def local_only(self):
        # Block web pages from other sites from driving this panel.
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin", "")
        return host in (f"127.0.0.1:{PORT}", f"localhost:{PORT}") and origin in (
            "", f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")

    def do_GET(self):
        if not self.local_only():
            return self.send_json({"error": "forbidden"}, 403)
        if self.path == "/":
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if self.path.startswith("/api/state"):
            with LOCK:
                running = bool(RUN["proc"] and RUN["proc"].poll() is None)
                log = list(RUN["log"])
            return self.send_json({"running": running, "log": log, "history": history_rows(),
                                   "topics": read("topics.txt"), "settings": get_settings(),
                                   "video": bool(latest_video())})
        if self.path.startswith("/video"):
            path = latest_video()
            if not path:
                return self.send_json({"error": "no video"}, 404)
            size = os.path.getsize(path)
            start_b, end_b = 0, size - 1
            rng = self.headers.get("Range", "")
            if rng.startswith("bytes="):
                a, _, b = rng[6:].partition("-")
                start_b = int(a or 0)
                end_b = int(b) if b else size - 1
            self.send_response(206 if rng else 200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end_b - start_b + 1))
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
            return
        self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        if not self.local_only():
            return self.send_json({"error": "forbidden"}, 403)
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 2) or b"{}")
        if self.path == "/api/run":
            ok = start(data.get("action", "make"))
            return self.send_json({"ok": ok, "message": "" if ok else "Pehle se kaam chal raha hai"})
        if self.path == "/api/topics":
            with open(os.path.join(ROOT, "topics.txt"), "w", encoding="utf-8") as f:
                f.write(data.get("text", "").strip() + "\n")
            return self.send_json({"ok": True})
        if self.path == "/api/settings":
            save_settings(data)
            return self.send_json({"ok": True})
        self.send_json({"error": "not found"}, 404)


PAGE = """<!doctype html><html lang="hi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TechSamjho Panel</title>
<style>
:root{--bg:#0f1020;--card:#1a1b33;--ink:#eef;--mut:#9aa;--acc:#22d3ee;--ok:#4ade80;--bad:#f87171}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px system-ui,sans-serif;padding:16px;max-width:900px;margin:auto}
h1{font-size:22px}h2{font-size:16px;margin:0 0 10px;color:var(--acc)}
.card{background:var(--card);border-radius:12px;padding:14px;margin:12px 0}
button{background:var(--acc);color:#012;border:0;border-radius:10px;padding:12px 18px;font-weight:700;font-size:15px;cursor:pointer;margin:4px 6px 4px 0}
button.alt{background:#34355a;color:var(--ink)}button:disabled{opacity:.5;cursor:wait}
input,textarea,select{width:100%;background:#0f1020;color:var(--ink);border:1px solid #34355a;border-radius:8px;padding:8px;margin:4px 0 8px;font:inherit}
textarea{height:130px}pre{background:#0a0a16;border-radius:8px;padding:10px;max-height:260px;overflow:auto;white-space:pre-wrap;font-size:12px}
table{width:100%;border-collapse:collapse;font-size:13px}td{padding:5px;border-bottom:1px solid #2a2b4a;vertical-align:top}
.ok{color:var(--ok)}.bad{color:var(--bad)}.mut{color:var(--mut);font-size:12px}video{width:100%;max-width:260px;border-radius:10px}
label.inl{display:inline-flex;gap:6px;margin-right:14px;align-items:center}label.inl input{width:auto;margin:0}
</style>
<h1>TechSamjho Control Panel</h1>
<div class="card"><h2>Ek click</h2>
<button id="mk" onclick="run('make')">Video banao + Upload karo</button>
<button class="alt" onclick="run('reupload')">Sirf dobara upload</button>
<div id="st" class="mut"></div><pre id="log">Abhi kuch nahi chal raha.</pre></div>
<div class="card"><h2>Aakhri video</h2><div id="vid" class="mut">Abhi koi video nahi.</div></div>
<div class="card"><h2>History</h2><table id="hist"></table></div>
<div class="card"><h2>Topics (ek line = ek video)</h2><textarea id="tp"></textarea>
<button class="alt" onclick="saveTopics()">Topics save karo</button></div>
<div class="card"><h2>Settings</h2>
<div>Upload-Post profile naam</div><input id="pf">
<div><label class="inl"><input type="checkbox" id="yt"> YouTube</label><label class="inl"><input type="checkbox" id="ig"> Instagram</label></div>
<div>YouTube privacy</div><select id="pv"><option>private</option><option>unlisted</option><option>public</option></select>
<div class="mut" id="keys"></div><div>Keys badalni ho to hi bharo (khali = purani rahegi)</div>
<input id="k_gemini" type="password" placeholder="Gemini key"><input id="k_up" type="password" placeholder="Upload-Post key">
<input id="k_px" type="password" placeholder="Pixabay key (comma se alag)"><input id="k_gr" type="password" placeholder="Groq key (backup)">
<input id="k_or" type="password" placeholder="OpenRouter key (backup)">
<button class="alt" onclick="saveSettings()">Settings save karo</button></div>
<script>
const $=id=>document.getElementById(id);let fresh=true;
async function api(p,b){const r=await fetch(p,b?{method:'POST',body:JSON.stringify(b)}:{});return r.json()}
async function run(a){const r=await api('/api/run',{action:a});if(!r.ok)alert(r.message);poll()}
async function saveTopics(){await api('/api/topics',{text:$('tp').value});alert('Save ho gaya')}
async function saveSettings(){const p=[];if($('yt').checked)p.push('youtube');if($('ig').checked)p.push('instagram');
await api('/api/settings',{profile:$('pf').value,platforms:p,privacy:$('pv').value,gemini_api_key:$('k_gemini').value,
upload_post_api_key:$('k_up').value,pixabay:$('k_px').value,groq_api_key:$('k_gr').value,openrouter_api_key:$('k_or').value});
['k_gemini','k_up','k_px','k_gr','k_or'].forEach(i=>$(i).value='');alert('Save ho gaya');fresh=true;poll()}
let vshown=false,lastRunning=false;
async function poll(){const s=await api('/api/state');
$('mk').disabled=s.running;$('st').textContent=s.running?'Kaam chal raha hai... window band mat karo':'';
if(s.log.length)$('log').textContent=s.log.join('\\n');$('log').scrollTop=1e9;
$('hist').innerHTML=s.history.map(h=>`<tr><td>${h.time}</td><td class="${h.status.startsWith('UPLOADED')?'ok':'bad'}">${h.status.slice(0,60)}</td><td>${h.topic}</td></tr>`).join('')||'<tr><td class="mut">Abhi history khali hai</td></tr>';
if(s.video&&(!vshown||(lastRunning&&!s.running))){$('vid').innerHTML='<video controls src="/video?'+Date.now()+'"></video>';vshown=true}
lastRunning=s.running;
if(fresh){$('tp').value=s.topics;$('pf').value=s.settings.profile;$('yt').checked=s.settings.platforms.includes('youtube');
$('ig').checked=s.settings.platforms.includes('instagram');$('pv').value=s.settings.privacy;fresh=false}
const k=s.settings.keys;$('keys').innerHTML=Object.entries(k).map(([n,v])=>n.replace('_api_key','')+': '+(v?'<span class=ok>set</span>':'<span class=bad>khali</span>')).join(' | ')}
poll();setInterval(poll,2500);
</script></html>"""

if __name__ == "__main__":
    server = QuietServer(("127.0.0.1", PORT), Handler)
    print(f"Panel chal raha hai: http://127.0.0.1:{PORT}  (band karne ke liye ye window band karo)")
    threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}")).start()
    server.serve_forever()
