import json, os, subprocess, threading, uuid, time, shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
OUT = "/videos/out"
JOBS = {}
def safe(p):
    r = os.path.realpath(os.path.join("/videos", p))
    if not r.startswith("/videos/") or not os.path.isfile(r):
        raise ValueError("input must be an existing file under /videos")
    return r
def build(job, a):
    i = safe(a["input"])
    b = os.path.splitext(os.path.basename(i))[0]
    os.makedirs(OUT, exist_ok=True)
    if job == "captions":
        return ["python", "/work/whisper_srt.py", i, f"{OUT}/{b}.srt", str(a.get("model", "small"))]
    if job == "cut_silence":
        return ["auto-editor", i, "--no-open", "-o", f"{OUT}/{b}_cut.mp4"]
    if job == "encode":
        h = int(a.get("height", 1080))
        return ["ffmpeg", "-y", "-vaapi_device", "/dev/dri/renderD128", "-i", i, "-vf", f"scale=-2:{h},format=nv12,hwupload", "-c:v", "h264_vaapi", "-qp", str(int(a.get("qp", 23))), "-c:a", "aac", f"{OUT}/{b}_{h}p.mp4"]
    if job == "thumbnail":
        return ["ffmpeg", "-y", "-ss", str(float(a.get("at", 5))), "-i", i, "-frames:v", "1", f"{OUT}/{b}.jpg"]
    if job == "burn_captions":
        srt = f"{OUT}/{b}.srt"
        if not os.path.isfile(srt):
            subprocess.run(["python", "/work/whisper_srt.py", i, srt, str(a.get("model", "small"))], check=True)
        return ["ffmpeg", "-y", "-i", i, "-vf", f"subtitles={srt}", "-c:v", "libx264", "-crf", "20", "-c:a", "copy", f"{OUT}/{b}_captioned.mp4"]
    raise ValueError("unknown job; use captions, cut_silence, encode, thumbnail or burn_captions")
def run(jid, cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    JOBS[jid].update(state="done" if p.returncode == 0 else "failed", log=(p.stdout + p.stderr)[-1500:])
class H(BaseHTTPRequestHandler):
    def send(self, code, obj):
        d = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(d)
    def do_GET(self):
        if self.path == "/health": return self.send(200, {"ok": True, "jobs": ["captions", "cut_silence", "encode", "thumbnail", "burn_captions"]})
        if self.path.startswith("/status/") and self.path[8:] in JOBS: return self.send(200, JOBS[self.path[8:]])
        self.send(404, {"error": "not found"})
    def do_POST(self):
        try:
            a = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            cmd = build(a.get("job", ""), a)
        except Exception as e:
            return self.send(400, {"error": str(e)})
        jid = uuid.uuid4().hex[:8]
        JOBS[jid] = {"state": "running", "log": ""}
        threading.Thread(target=run, args=(jid, cmd), daemon=True).start()
        self.send(202, {"id": jid})
def notify(msg):
    try:
        import smtplib, ssl
        from email.message import EmailMessage
        c = json.load(open("/secrets/notify.json"))
        m = EmailMessage(); m["From"] = c["sender"]; m["To"] = c["to"]; m["Subject"] = "Video editor"; m.set_content(msg[:150])
        with smtplib.SMTP_SSL(c["server"], c["port"], context=ssl.create_default_context(), timeout=20) as sm:
            sm.login(c["user"], c["password"]); sm.send_message(m)
    except Exception as e:
        open("/work/notify_error.txt", "w").write(str(e))
IN = "/videos/in"
VEXT = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")
def process(video, spec):
    base = os.path.splitext(os.path.basename(video))[0]
    cur = os.path.relpath(video, "/videos")
    log = []
    ok = True
    for step in spec.get("steps", []):
        step = {"job": step} if isinstance(step, str) else dict(step)
        step["input"] = cur
        try:
            cmd = build(step.get("job", ""), step)
            p = subprocess.run(cmd, capture_output=True, text=True)
            log.append(step["job"] + ": " + ("ok" if p.returncode == 0 else "FAILED\n" + (p.stdout + p.stderr)[-800:]))
            if p.returncode != 0:
                ok = False; break
            if step["job"] == "cut_silence":
                cur = f"out/{base}_cut.mp4"; base = base + "_cut"
        except Exception as e:
            log.append(str(step.get("job")) + ": FAILED " + str(e)); ok = False; break
    return ok, "\n".join(log)
def watcher():
    while True:
        try:
            for f in sorted(os.listdir(IN)):
                if not f.endswith(".job.json"): continue
                jp = f"{IN}/{f}"
                base = f[:-9]
                vid = next((f"{IN}/{base}{e}" for e in VEXT if os.path.isfile(f"{IN}/{base}{e}")), None)
                if not vid: continue
                s1 = os.path.getsize(vid); time.sleep(5)
                if os.path.getsize(vid) != s1: continue
                try: spec = json.load(open(jp))
                except Exception as e:
                    os.rename(jp, jp + ".bad"); open(f"{OUT}/{base}.log.txt", "w").write("bad job file: " + str(e)); continue
                os.makedirs(OUT, exist_ok=True)
                ok, log = process(vid, spec)
                open(f"{OUT}/{base}.log.txt", "w").write(log)
                os.makedirs(f"{IN}/done" if ok else f"{IN}/failed", exist_ok=True)
                dest = f"{IN}/done" if ok else f"{IN}/failed"
                notify(("Done: " if ok else "FAILED: ") + os.path.basename(vid))
                shutil.move(vid, f"{dest}/{os.path.basename(vid)}"); shutil.move(jp, f"{dest}/{f}")
        except Exception:
            pass
        time.sleep(10)
threading.Thread(target=watcher, daemon=True).start()
ThreadingHTTPServer(("0.0.0.0", 8765), H).serve_forever()
