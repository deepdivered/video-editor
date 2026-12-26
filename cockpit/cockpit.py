import json, os, re, subprocess, threading, time, uuid, mimetypes, smtplib, ssl, glob
import fx
import broll
import facex
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

IN, OUT, LIB, WORK = "/videos/in/movies", "/videos/out", "/videos/library", "/work/cockpit"
KINDS = {"in": IN, "intro": LIB + "/intro", "outro": LIB + "/outro", "broll": LIB + "/broll",
         "photo": LIB + "/photos", "thumb": LIB + "/thumbnails", "sticker": LIB + "/stickers", "music": LIB + "/music"}
REQ = LIB + "/requests"
ASKS = LIB + "/asks"
VEXT = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")
IEXT = (".jpg", ".jpeg", ".png", ".webp")
AEXT = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")
for d in [WORK, OUT, REQ] + list(KINDS.values()):
    os.makedirs(d, exist_ok=True)
JOBS = {}
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = {"/manifest.json": "application/manifest+json", "/sw.js": "application/javascript", "/icon-192.png": "image/png", "/icon-512.png": "image/png",
          "/fx.js": "application/javascript", "/fx2.js": "application/javascript", "/fx3.js": "application/javascript", "/fx4.js": "application/javascript", "/fx5.js": "application/javascript", "/fx6.js": "application/javascript", "/fx7.js": "application/javascript", "/fx9.js": "application/javascript", "/fx12.js": "application/javascript", "/fx13.js": "application/javascript", "/fx14.js": "application/javascript", "/fx15.js": "application/javascript", "/fx16.js": "application/javascript", "/fx17.js": "application/javascript", "/fx18.js": "application/javascript", "/fx19.js": "application/javascript",
    "/fx20.js": "application/javascript",
    "/fx21.js": "application/javascript",
    "/fx22.js": "application/javascript",
    "/fx23.js": "application/javascript",
    "/fx24.js": "application/javascript",
    "/fx25.js": "application/javascript",
    "/fx26.js": "application/javascript",
    "/fx27.js": "application/javascript", "/fx.css": "text/css"}
TRANS = {"fade": "fade", "dip": "fadeblack", "wipeleft": "wipeleft", "wiperight": "wiperight", "wipeup": "wipeup", "wipedown": "wipedown"}


def notify(msg):
    try:
        c = json.load(open("/secrets/notify.json"))
        m = EmailMessage(); m["From"] = c["sender"]; m["To"] = c["to"]; m["Subject"] = "Video editor"; m.set_content(msg[:150])
        with smtplib.SMTP_SSL(c["server"], c["port"], context=ssl.create_default_context(), timeout=20) as sm:
            sm.login(c["user"], c["password"]); sm.send_message(m)
    except Exception as e:
        open("/work/notify_error.txt", "w").write(str(e))


STATE_LOCK = threading.Lock()
def state_get():
    try: return json.load(open(WORK + "/ui_state.json"))
    except Exception: return {"rev": 0}

def state_put(a):
    with STATE_LOCK:
        d = state_get(); ch = False
        for k in ("tl", "fav"):
            if k in a and a[k] != d.get(k): d[k] = a[k]; ch = True
        if ch: d["rev"] = int(d.get("rev", 0)) + 1
        os.makedirs(WORK, exist_ok=True); json.dump(d, open(WORK + "/ui_state.json", "w"))
        return {"rev": d.get("rev", 0)}

def vname(name, kind="in"):
    name = os.path.basename(name or "")
    if not name.lower().endswith(VEXT) or not os.path.isfile(os.path.join(KINDS[kind], name)):
        raise ValueError(f"pick a video that is in the {kind} folder")
    return name


def iname(name, kind):
    name = os.path.basename(name or "")
    if not name.lower().endswith(IEXT) or not os.path.isfile(os.path.join(KINDS[kind], name)):
        raise ValueError(f"pick a picture that is in the {kind} folder")
    return name


def tpath(name):
    return os.path.join(WORK, name + ".json")


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,avg_frame_rate:stream_side_data=rotation:stream_tags=rotate:format=duration",
                        "-of", "json", path], capture_output=True, text=True, check=True)
    d = json.loads(r.stdout)
    w = h = 0; audio = False; fps = 30.0
    for s in d.get("streams", []):
        if s.get("codec_type") == "video" and not w:
            w, h = s.get("width", 0), s.get("height", 0)
            try:
                rot = [x.get("rotation") for x in s.get("side_data_list", []) if x.get("rotation") is not None]
                rot = int(float(rot[0] if rot else (s.get("tags") or {}).get("rotate", 0)))
                if abs(rot) % 180 == 90: w, h = h, w
            except Exception: pass
            try:
                n, m = s.get("avg_frame_rate", "30/1").split("/"); fps = float(n) / float(m) if float(m) else 30.0
            except Exception: fps = 30.0
        if s.get("codec_type") == "audio": audio = True
    if not 5 < fps < 121: fps = 30.0
    return float(d["format"]["duration"]), w, h, audio, round(fps, 3)


def set_job(jid, **kw):
    JOBS[jid].update(kw)


def run_subfetch(jid, p, query):
    import urllib.request, urllib.parse, base64, zipfile, io
    import subfetch as sf
    H = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) video-cockpit", "Accept-Language": "en"}
    BR = sf.BR
    def get(u, raw=False, ref=None, ua=None):
        h = dict(H)
        if ref: h["Referer"] = ref
        if ua: h["User-Agent"] = ua
        d = urllib.request.urlopen(urllib.request.Request(u, headers=h), timeout=25).read()
        return d if raw else d.decode("utf-8", "replace")
    def srt_from_zip(b):
        z = zipfile.ZipFile(io.BytesIO(b))
        nm = next(x for x in z.namelist() if x.lower().endswith(".srt"))
        raw = z.read(nm)
        try: return nm, raw.decode("utf-8")
        except UnicodeDecodeError: return nm, raw.decode("latin-1")
    def yts_files(imdb):
        page = get("https://yts-subs.com/movie-imdb/" + imdb)
        links = []
        for r in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
            m = re.search(r'href="(/subtitles/[^"]+)"', r)
            if m and "English" in r and m.group(1) not in links: links.append(m.group(1))
        def one(l):
            sp = get("https://yts-subs.com" + l)
            u = base64.b64decode(re.search(r'data-link="([^"]+)"', sp).group(1)).decode()
            return srt_from_zip(get(u, True, "https://yts-subs.com/"))
        return [(lambda l=l: one(l)) for l in links[:12]]
    def os_files(url):
        ids = sf.rss_items(get(url))
        def one(i):
            return srt_from_zip(get(sf.OS_DOWNLOAD + i, True, sf.OS_REFERER, "Mozilla/5.0"))
        return [(lambda i=i: one(i)) for i, _ in ids[:12]]
    st = {"best": None, "tried": 0, "withcc": 0}
    def check(fetchers, label, title):
        n = len(fetchers)
        for i, f in enumerate(fetchers):
            set_job(jid, msg="Checking %s subtitle %d of %d for sound descriptions" % (label, i + 1, n), progress=0.1 + 0.8 * i / max(n, 1) / 2)
            try:
                nm, txt = f()
                subs = fx.parse_subs(txt); st["tried"] += 1
                if not subs: continue
                sc = sum(1 for c in subs if re.search(BR, c["text"]))
                if sc > 0: st["withcc"] += 1
                best = sf.best_by_notes([st["best"], (sc, txt, nm, len(subs))])
                st["best"] = best
            except Exception:
                continue
    sources = []
    try:
        q = str(query or "").strip()
        if not q: raise ValueError("type a movie title or its IMDb number first")
        ep = sf.parse_episode(q) or sf.parse_episode(os.path.basename(p))
        if ep:
            series, se, epn = ep
            title = "%s S%02dE%02d" % (series, se, epn)
            set_job(jid, msg="Looking up the series", progress=0.05)
            sid, sname = None, series      # no exact IMDb title match: the file's own name, no id
            try:
                j = json.loads(get("https://v2.sg.media-imdb.com/suggestion/%s/%s.json" % (re.sub(r"[^a-z0-9]", "x", series.lower()[:1]) or "x", urllib.parse.quote(series.lower()))))
                ps = sf.pick_series(j, series)
                if ps: sid, sname = ps[0], ps[1]
            except Exception: pass
            if sid: title += " (IMDb %s)" % sid
            set_job(jid, msg="Finding English subtitles for " + title, progress=0.1)
            sources.append("OpenSubtitles")
            def os_ep(url):
                ids = sf.only_series(sf.rss_items(get(url)), sname)
                return [(lambda i=i: srt_from_zip(get(sf.OS_DOWNLOAD + i, True, sf.OS_REFERER, "Mozilla/5.0"))) for i, _ in ids[:12]]
            try: check(os_ep(sf.episode_url(sname, se, epn)), "OpenSubtitles", title)
            except Exception: pass
            if not st["tried"] and sid:
                try: check(os_ep(sf.episode_imdb_url(sid, se, epn)), "OpenSubtitles (IMDb id)", title)
                except Exception: pass
        else:
            imdb, title = None, q
            if re.fullmatch(r"tt\d{6,9}", q): imdb = q
            else:
                set_job(jid, msg="Looking up the title")
                try:
                    j = json.loads(get("https://v2.sg.media-imdb.com/suggestion/t/" + urllib.parse.quote(q.lower()) + ".json"))
                    hit = next((d for d in j.get("d", []) if str(d.get("id", "")).startswith("tt")), None)
                    if hit: imdb, title = hit["id"], "%s (%s)" % (hit.get("l"), hit.get("y"))
                except Exception: pass
            set_job(jid, msg="Finding English subtitles for " + title, progress=0.1)
            if imdb:
                sources.append("yts-subs")
                try: check(yts_files(imdb), "yts-subs", title)
                except Exception: pass
            if not st["best"] or st["best"][0] == 0:
                sources.append("OpenSubtitles")
                try: check(os_files(sf.movie_url(re.sub(r"\s*\(\d{4}\)\s*$", "", title) if not imdb else None, imdb)), "OpenSubtitles", title)
                except Exception: pass
        tried_txt = "tried: " + ", ".join(sources)
        best = st["best"]; tried = st["tried"]; withcc = st["withcc"]
        if not best: raise ValueError("no English subtitles found for %s (%s)" % (title, tried_txt))
        out = os.path.join(os.path.dirname(p), os.path.splitext(os.path.basename(p))[0] + ".en.hi.srt")
        if best[0] > 0: open(out, "w", encoding="utf-8").write(best[1])
        msg = ("Searched %d files for %s: %d have sound descriptions (cc). Saved the best, with %d sound notes. Pick it under Next to the video. (%s)" % (tried, title, withcc, best[0], tried_txt)) if best[0] > 0 else ("Checked %d files for %s but none have sound descriptions (no hearing-impaired version found) (%s)." % (tried, title, tried_txt))
        set_job(jid, state="done", progress=1, msg=msg, described=best[0])
    except Exception as e:
        m = str(e)
        if sources and "tried:" not in m: m += " (tried: %s)" % ", ".join(sources)
        set_job(jid, state="error", progress=1, msg=m, error=m)


def run_align(jid, p, txt):
    import numpy as np
    from faster_whisper import WhisperModel
    try:
        subs = fx.parse_subs(txt)
        if not subs: raise ValueError("no subtitle lines found")
        norm = lambda s: set(w for w in re.sub(r"[^a-z' ]", " ", re.sub(r"[\[\(][^\]\)]*[\]\)]", " ", s.lower())).split() if len(w) > 2)
        cues = [(c["start"], norm(c["text"])) for c in subs]; cues = [c for c in cues if len(c[1]) >= 3]
        dur = probe(p)[0]; W = 150.0
        starts = [0.0] if dur < 900 else [dur * 0.2, dur * 0.5, dur * 0.8]
        set_job(jid, msg="Loading the listening model", progress=0.05)
        m = WhisperModel("base", device="cpu", compute_type="int8", download_root="/models")
        pts = []
        for wi, ss in enumerate(starts):
            set_job(jid, msg="Listening to sample %d of %d" % (wi + 1, len(starts)), progress=0.1 + 0.8 * wi / len(starts))
            raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(ss), "-t", str(W), "-i", p, "-f", "f32le", "-ac", "1", "-ar", "16000", "-"], capture_output=True, check=True).stdout
            segs, _ = m.transcribe(np.frombuffer(raw, dtype=np.float32), vad_filter=True)
            offs = []
            for sg in segs:
                ws = norm(sg.text)
                if len(ws) < 3: continue
                best = None
                for cs, cw in cues:
                    j = len(ws & cw) / len(ws | cw)
                    if j >= 0.6 and (best is None or j > best[0]): best = (j, cs)
                if best: offs.append((ss + sg.start) - best[1])
            if len(offs) >= 3:
                offs.sort(); med = offs[len(offs) // 2]
                good = [o for o in offs if abs(o - med) < 2.5]
                if len(good) >= 3: pts.append((ss + W / 2, sum(good) / len(good), len(good)))
        if not pts: raise ValueError("could not match this subtitle to the movie's speech (wrong movie or version?)")
        a, b = pts[0][1], 0.0
        if len(pts) > 1:
            (t0, o0, _), (t1, o1, _) = pts[0], pts[-1]
            b = (o1 - o0) / (t1 - t0); a = o0 - b * t0
        set_job(jid, state="done", progress=1, shift=round(a, 2), drift=b, matched=sum(x[2] for x in pts), samples=len(pts),
                msg="Lined up using %d sample(s): shift %+.1f s%s." % (len(pts), a, (", drift %+.1f s per hour" % (b * 3600)) if len(pts) > 1 else ""))
    except Exception as e:
        set_job(jid, state="error", progress=1, msg=str(e), error=str(e))


# ---------- transcription ----------
def transcribe(jid, name, model):
    try:
        import numpy as np
        from faster_whisper import WhisperModel
        src = os.path.join(IN, name)
        dur = probe(src)[0]
        set_job(jid, msg="Reading the audio")
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                             capture_output=True, check=True).stdout
        audio = np.frombuffer(raw, dtype=np.float32)
        set_job(jid, msg="Loading the " + model + " model (first time downloads it)")
        m = WhisperModel(model, device="cpu", compute_type="int8", download_root="/models")
        set_job(jid, msg="Listening")
        segs, info = m.transcribe(audio, vad_filter=True, word_timestamps=True, initial_prompt="Um, uh, so, like, you know, uhm, er, ah, hmm.")
        lines, cur = [], []

        def flush():
            if cur:
                lines.append({"id": len(lines), "start": round(cur[0][0], 2), "end": round(cur[-1][1], 2),
                              "text": "".join(w[2] for w in cur).strip(), "keep": True, "broll": "",
                              "words": [[round(w[0], 2), round(w[1], 2), w[2].strip()] for w in cur]})
                cur.clear()
        for s in segs:
            for w in (s.words or []):
                if cur and (w.start - cur[-1][1] > 0.7 or len(cur) >= 10): flush()
                cur.append((w.start, w.end, w.word))
            flush()
            set_job(jid, progress=min(0.99, s.end / max(dur, 1)))
        json.dump({"file": name, "duration": dur, "lines": lines}, open(tpath(name), "w"))
        set_job(jid, state="done", progress=1, msg="Transcript ready")
    except Exception as e:
        set_job(jid, state="failed", msg=str(e)[-300:])


# ---------- render ----------
def ass_time(t):
    cs = int(round(max(t, 0) * 100))
    h, r = divmod(cs, 360000); m, r = divmod(r, 6000); s, c = divmod(r, 100)
    return f"{h}:{m:02}:{s:02}.{c:02}"


def srt_time(t):
    ms = int(round(max(t, 0) * 1000))
    h, r = divmod(ms, 3600000); m, r = divmod(r, 60000); s, x = divmod(r, 1000)
    return f"{h:02}:{m:02}:{s:02},{x:03}"


def norm_chain(idx, W, H, F, has_audio, dur, tag, loud=""):
    v = (f"[{idx}:v]setpts=PTS-STARTPTS,scale={W}:{H}:force_original_aspect_ratio=decrease,"
         f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={F},format=yuv420p[v{tag}]")
    if has_audio:
        a = f"[{idx}:a]asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo{loud}[a{tag}]"
    else:
        a = f"anullsrc=r=48000:cl=stereo,atrim=duration={dur:.3f}[a{tag}]"
    return [v, a]


def render(jid, name, lines, opt):
    try:
        src = os.path.join(IN, name)
        base = os.path.splitext(name)[0] + "_edited"
        dur, W, H, has_audio, F = probe(src)
        W, H = W - W % 2, H - H % 2
        fbo = opt.get("faceblur")
        if fbo and fbo.get("on"):
            set_job(jid, msg="Blurring faces (the first time takes a while)", progress=0)
            src = facex.blurred_source(src, name, dur, W, H, F, fbo, WORK, lambda u: set_job(jid, msg="Blurring faces", progress=min(0.99, u)))
        kept = sorted([l for l in lines if l.get("keep", True) and str(l.get("text", "")).strip()],
                      key=lambda l: l["start"])
        if not kept and lines:
            raise ValueError("every line is switched off, nothing to keep")
        ranges = []
        for l in kept:
            a, b = max(0, l["start"] - 0.05), min(dur, l["end"] + 0.12)
            if ranges and a - ranges[-1][1] < 0.3: ranges[-1][1] = max(ranges[-1][1], b)
            else: ranges.append([a, b])
        if not lines: ranges = [[0, dur]]
        spots = [s for s in (opt.get("spots") or []) if isinstance(s, dict)]
        cuts = [(fx.fnum(s.get("start")), fx.fnum(s.get("end"))) for s in spots if s.get("action") == "cut"]
        if cuts: ranges = fx.subtract_ranges(ranges, cuts)
        if not ranges:
            raise ValueError("nothing left after the cuts")
        pv = opt.get("preview") or None
        if pv:
            p0, p1 = fx.fnum(pv.get("start")), fx.fnum(pv.get("end"), 10)
            ranges = fx.clip_ranges(ranges, p0, p1)
            if not ranges: raise ValueError("nothing to preview in that part")
            opt = dict(opt, intro="", outro="", thumb_mode="none", text_me=False, height=360)
            base += "_preview"
        fo = opt.get("fx") or {}
        tr = opt.get("trans") or {}
        tkind = tr.get("kind", "none")
        tlen = 0.0
        if tkind in TRANS and len(ranges) > 1:
            tlen = max(0.1, min(2.0, fx.fnum(tr.get("len"), 0.5)))
            tlen = min(tlen, min(b - a for a, b in ranges) / 2.2)
        offs, tot = [], 0.0
        for a, b in ranges:
            offs.append(tot); tot += b - a - tlen
        tot += tlen
        # extra clips
        inputs = ["-i", src]; n_in = 1
        intro = outro = None
        for kind in ("intro", "outro"):
            f = opt.get(kind)
            if f:
                p = os.path.join(KINDS[kind], vname(f, kind)); d, w, h, au, fp = probe(p)
                inputs += ["-i", p]
                if kind == "intro": intro = (n_in, d, au)
                else: outro = (n_in, d, au)
                n_in += 1
        intro_d = intro[1] if intro else 0.0
        cues, brolls, cue_words = [], [], []
        for l in kept:
            mid = (l["start"] + l["end"]) / 2
            k = next((i for i, (a, b) in enumerate(ranges) if a <= mid <= b), None)
            if k is None: continue
            a, b = ranges[k]
            s, e = offs[k] + max(l["start"], a) - a, offs[k] + min(l["end"], b) - a
            cues.append((s + intro_d, e + intro_d, str(l["text"]).strip()))
            cw = []
            for w in (l.get("words") or []):
                try: ws_, we_ = float(w[0]), float(w[1])
                except Exception: continue
                if we_ < a or ws_ > b: continue
                cw.append((offs[k] + max(ws_, a) - a + intro_d, offs[k] + min(we_, b) - a + intro_d, str(w[2])))
            cue_words.append(cw)
            if l.get("broll") and e - s > 0.2:
                bn = os.path.basename(str(l["broll"])); bp = os.path.join(KINDS["broll"], bn)
                if not os.path.isfile(bp): raise ValueError("B-roll not found: " + bn)
                if bn.lower().endswith(IEXT):
                    zoom = str(l.get("bmotion") or opt.get("broll_motion") or "zoom"); nfr = max(2, int((e - s) * F))
                    inputs += ["-loop", "1", "-framerate", str(F), "-t", f"{e - s:.3f}", "-i", bp]
                    brolls.append((n_in, s + intro_d, e + intro_d, ("img", zoom, nfr, bool(opt.get("broll_fade", True)))))
                else:
                    inputs += ["-stream_loop", "-1", "-i", bp]
                    brolls.append((n_in, s + intro_d, e + intro_d, None))
                n_in += 1
        with open(f"{OUT}/{base}.srt", "w") as f:
            for i, (s, e, t) in enumerate(cues, 1):
                f.write(f"{i}\n{srt_time(s)} --> {srt_time(e)}\n{t}\n\n")
        # blur / cover / zoom spots become small prepared clips overlaid on the source
        clips = []
        todo = [s for s in spots if s.get("action") in ("blur", "zoom") and fx.fnum(s.get("end")) > fx.fnum(s.get("start"))
                and (not pv or (fx.fnum(s.get("end")) > fx.fnum(pv.get("start")) and fx.fnum(s.get("start")) < fx.fnum(pv.get("end"), 10)))]
        for si, sp in enumerate(todo):
            set_job(jid, msg=f"Preparing blur/zoom spot {si + 1} of {len(todo)}", progress=0)
            out = f"{WORK}/{base}_spot{si}.mp4"
            fx.render_clip(src, sp, W, H, F, out, LIB + "/stickers",
                           lambda u, si=si: set_job(jid, msg=f"Preparing blur/zoom spot {si + 1} of {len(todo)}", progress=min(0.99, u)))
            clips.append((n_in, fx.fnum(sp.get("start")), fx.fnum(sp.get("start")) + (os.path.getsize(out) and fx.fnum(sp.get("end")) - fx.fnum(sp.get("start")))))
            inputs += ["-i", out]; n_in += 1
        parts = []
        R = len(ranges)
        vsrc = "0:v"
        if clips:
            cur = "0:v"
            for ci, (idx, a, b) in enumerate(clips):
                parts.append(f"[{idx}:v]setpts=PTS-STARTPTS+{a:.3f}/TB,format=yuv420p[cl{ci}]")
                parts.append(f"[{cur}][cl{ci}]overlay=eof_action=pass:enable='between(t,{a:.3f},{b:.3f})'[sv{ci}]"); cur = f"sv{ci}"
            parts.append(f"[{cur}]" + (f"split={R}" + "".join(f"[sp{i}]" for i in range(R)) if R > 1 else "null[sp0]"))
            vlab = lambda i: f"sp{i}"
        else:
            vlab = lambda i: "0:v"
        alab = lambda i: "0:a"
        if has_audio:
            sw = [s for s in (opt.get("swears") or []) if isinstance(s, dict)]
            ap, al = fx.swear_audio(sw, "0:a", "swa", dur) if sw else ([], "0:a")
            if ap:
                parts += ap
                if R > 1:
                    parts.append(f"[{al}]asplit={R}" + "".join(f"[sa{i}]" for i in range(R))); alab = lambda i: f"sa{i}"
                else: alab = lambda i: al
        ins = ""
        for i, (a, b) in enumerate(ranges):
            parts.append(f"[{vlab(i)}]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,fps={F},format=yuv420p[mv{i}]")
            if has_audio: parts.append(f"[{alab(i)}]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[ma{i}]")
            ins += f"[mv{i}]" + (f"[ma{i}]" if has_audio else "")
        if tlen and R > 1:
            cumv = ranges[0][1] - ranges[0][0]; pv = "mv0"; pa = "ma0"
            for i in range(1, R):
                parts.append(f"[{pv}][mv{i}]xfade=transition={TRANS[tkind]}:duration={tlen:.3f}:offset={cumv - tlen:.3f}[xv{i}]"); pv = f"xv{i}"
                if has_audio: parts.append(f"[{pa}][ma{i}]acrossfade=d={tlen:.3f}[xa{i}]"); pa = f"xa{i}"
                cumv += ranges[i][1] - ranges[i][0] - tlen
            parts.append(f"[{pv}]scale={W}:{H},setsar=1,fps={F},format=yuv420p[vmain]")
            amain_src = pa if has_audio else None
        else:
            parts.append(f"{ins}concat=n={R}:v=1:a={1 if has_audio else 0}[mvc]" + ("[mac]" if has_audio else ""))
            parts.append(f"[mvc]scale={W}:{H},setsar=1,fps={F},format=yuv420p[vmain]")
            amain_src = "mac" if has_audio else None
        loud = ("," + fx.LOUD) if fo.get("loud") else ""
        parts.append(f"[{amain_src}]aresample=48000,aformat=channel_layouts=stereo{loud}[amain]" if has_audio
                     else f"anullsrc=r=48000:cl=stereo,atrim=duration={tot:.3f}[amain]")
        seq = []
        if intro: parts += norm_chain(intro[0], W, H, F, intro[2], intro[1], "intro", loud); seq.append("intro")
        seq.append("main")
        if outro: parts += norm_chain(outro[0], W, H, F, outro[2], outro[1], "outro", loud); seq.append("outro")
        total = tot + intro_d + (outro[1] if outro else 0)
        parts.append("".join(f"[v{t}][a{t}]" for t in seq) + f"concat=n={len(seq)}:v=1:a=1[vcat][acat]")
        last = "vcat"
        for j, (idx, s, e, kind) in enumerate(brolls):
            if kind:
                _, zoom, nfr, fade = kind
                zp = {"zoom": f"z='1+0.12*on/{nfr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
                      "panleft": f"z=1.15:x='(iw-iw/zoom)*(1-on/{nfr})':y='ih/2-(ih/zoom/2)'",
                      "panright": f"z=1.15:x='(iw-iw/zoom)*on/{nfr}':y='ih/2-(ih/zoom/2)'"}.get(zoom)
                z = f"zoompan={zp}:d=1:s={W * 2}x{H * 2}:fps={F}," if zp else ""
                zoom = bool(zp)
                fd = f",fade=t=in:st=0:d=0.3,fade=t=out:st={max(e - s - 0.3, 0):.3f}:d=0.3" if fade and e - s > 1 else ""
                parts.append(f"[{idx}:v]scale={W * 2 if zoom else W}:{H * 2 if zoom else H}:force_original_aspect_ratio=increase,crop={W * 2 if zoom else W}:{H * 2 if zoom else H},"
                             f"{z}scale={W}:{H},setsar=1,fps={F},format=yuv420p{fd},setpts=PTS-STARTPTS+{s:.3f}/TB[br{j}]")
            else:
                parts.append(f"[{idx}:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={F},format=yuv420p,"
                             f"trim=duration={e - s:.3f},setpts=PTS-STARTPTS+{s:.3f}/TB[br{j}]")
            parts.append(f"[{last}][br{j}]overlay=enable='between(t,{s:.3f},{e:.3f})':eof_action=pass[ov{j}]"); last = f"ov{j}"
        gp = fx.green_stage(opt.get("green"), last, W, H, F, ranges, offs, intro_d, n_in, KINDS)
        if gp: inputs += gp[0]; parts += gp[1]; last = gp[2]; n_in = gp[3]
        ip = fx.insert_stage(opt.get("inserts"), last, W, H, F, ranges, offs, intro_d, n_in, KINDS)
        if ip: inputs += ip[0]; parts += ip[1]; last = ip[2]; n_in = ip[3]
        vt = opt.get("vertical")
        if vt and vt.get("on"):
            if vt.get("follow") and vt.get("keys"):
                vt = dict(vt, _keys=fx.map_follow_keys(vt["keys"], ranges, offs, intro_d))
            vp, last, W, H = fx.vertical_stage(vt, last, W, H)
            parts += vp
        texts = [t for t in (opt.get("texts") or []) if isinstance(t, dict)]
        if texts:
            tp, last = fx.text_filters(texts, last, W, H, ranges, [o for o in offs], intro_d, WORK, base)
            parts += tp
        if opt.get("captions"):
            size = {"small": 0.045, "medium": 0.06, "large": 0.08}.get(opt.get("size", "medium"), 0.06)
            align = {"bottom": 2, "middle": 5, "top": 8}.get(opt.get("position", "bottom"), 2)
            ph = 1080; pw = int(round(ph * W / H))
            ass = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {pw}\nPlayResY: {ph}\nWrapStyle: 0\n\n"
                   "[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,"
                   "Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
                   f"Style: Default,DejaVu Sans,{int(ph * size)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,1,{align},{int(pw * 0.06)},{int(pw * 0.06)},{int(ph * 0.06)},1\n\n"
                   "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n")
            esc = lambda x: str(x).replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")
            wm = opt.get("cap_style") == "words"
            for ci, (s, e, t) in enumerate(cues):
                cw = cue_words[ci] if ci < len(cue_words) else []
                if wm and fx.words_match(cw, t):
                    cw[0] = (s, cw[0][1], cw[0][2])
                    for ws_, we_, tx in fx.ass_word_events(cw, fx.ass_color(opt.get("cap_color")), esc, e):
                        ass += f"Dialogue: 0,{ass_time(ws_)},{ass_time(max(we_, ws_ + 0.05))},Default,,0,0,0,,{tx}\n"
                else:
                    ass += f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Default,,0,0,0,,{esc(t)}\n"
            open(f"{WORK}/{base}.ass", "w").write(ass)
            parts.append(f"[{last}]subtitles={WORK}/{base}.ass[vs]"); last = "vs"
        vf = fx.video_fx_chain(fo)
        if vf: parts.append(f"[{last}]{vf}[vfx]"); last = "vfx"
        h = int(opt.get("height") or 0)
        if h:
            parts.append(f"[{last}]scale=-2:{h}[vh]"); last = "vh"
        pst = fx.profile_stage(opt.get("profile"), last, F) if not pv else None
        if pst: parts += pst[0]; last = pst[1]
        af = fx.audio_fx_chain(fo)
        alast = "acat"
        if af: parts.append(f"[acat]{af}[afx]"); alast = "afx"
        fx.DIP = opt.get("dip") or {}
        mu = fx.mute_stage(opt.get("mutes"), alast, ranges, offs, intro_d)
        if mu: parts += mu[0]; alast = mu[1]
        mp = fx.music_stage(opt.get("music"), alast, total, n_in, KINDS)
        if mp: inputs += mp[0]; parts += mp[1]; alast = mp[2]; n_in = mp[3]
        tk = fx.tracks_stage(opt.get("tracks"), alast, total, n_in, ranges, offs, intro_d, KINDS)
        if tk: inputs += tk[0]; parts += tk[1]; alast = tk[2]; n_in = tk[3]
        vo = fx.vo_stage(opt.get("voiceovers"), alast, n_in, ranges, offs, intro_d, KINDS)
        if vo: inputs += vo[0]; parts += vo[1]; alast = vo[2]; n_in = vo[3]
        open(f"{WORK}/{base}.graph", "w").write(";\n".join(parts))
        cmd = ["ffmpeg", "-y", "-v", "error", "-progress", "pipe:1"] + inputs + ["-filter_complex_script", f"{WORK}/{base}.graph",
               "-map", f"[{last}]", "-map", f"[{alast}]"] + fx.encode_args(opt.get("profile"), F, bool(pv)) + [f"{OUT}/{base}.mp4"]
        set_job(jid, msg="Rendering", progress=0)
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        err = []
        threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True).start()
        for ln in p.stdout:
            mm = re.match(r"out_time_us=(\d+)", ln)
            if mm: set_job(jid, progress=min(0.98, int(mm.group(1)) / 1e6 / max(total, 0.1)))
        p.wait()
        if p.returncode != 0:
            time.sleep(0.3); raise RuntimeError("".join(err)[-500:])
        for f in glob.glob(f"{WORK}/{base}_spot*.mp4") + glob.glob(f"{WORK}/{base}_t*.txt"):
            try: os.remove(f)
            except OSError: pass
        outs = [base + ".mp4", base + ".srt"]
        mode = opt.get("thumb_mode", "none")
        if mode == "image":
            img = os.path.join(KINDS["thumb"], iname(opt.get("thumb_image"), "thumb"))
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", img, "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720",
                            "-frames:v", "1", "-q:v", "2", f"{OUT}/{base}.jpg"], check=True)
            outs.append(base + ".jpg")
        elif mode == "frame":
            at = min(float(opt.get("thumb_at") or 3), max(total - 0.1, 0))
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(at), "-i", f"{OUT}/{base}.mp4", "-frames:v", "1", f"{OUT}/{base}.jpg"], check=True)
            outs.append(base + ".jpg")
        set_job(jid, state="done", progress=1, msg=f"Finished: {int(total)} seconds long (kept {int(tot)} of {int(dur)} from the original).", outputs=outs)
        if opt.get("text_me", True): notify("Done: " + base + ".mp4")
    except Exception as e:
        set_job(jid, state="failed", msg=str(e)[-500:])
        if opt.get("text_me", True): notify("FAILED: " + name)


XF = {"fade", "fadeblack", "fadewhite", "dissolve", "wipeleft", "wiperight", "wipeup", "wipedown", "slideleft", "slideright", "slideup", "slidedown",
      "circleopen", "circleclose", "pixelize", "radial", "smoothleft", "smoothright", "zoomin", "diagtl", "horzopen", "vertopen"}

def _find_pic(n):
    n = os.path.basename(str(n or ""))
    for k in ("photo", "broll", "sticker", "thumb", "in"):
        p = os.path.join(KINDS[k], n)
        if n and os.path.isfile(p): return p
    raise ValueError("picture not found: " + n)

def _tl_items(clips, o):
    items = []
    for c in clips[:80]:
        if c.get("kind") == "image":
            items.append({"img": ("__blank__" if c.get("file") == "__blank__" else _find_pic(c.get("file"))), "len": max(0.5, min(120.0, fx.fnum(c.get("dur"), 4))), "c": c})
        else:
            p = os.path.join(IN, vname(c.get("file"))); d, w, h, au, fp = probe(p)
            a = max(0.0, fx.fnum(c.get("start"))); b = min(d, fx.fnum(c.get("end"), d))
            if b - a < 0.3: raise ValueError(f"clip {len(items) + 1} is too short")
            items.append({"p": p, "a": a, "len": b - a, "w": w, "h": h, "au": au, "fp": fp, "c": c})
    vid = next((i for i in items if "p" in i), None)
    if vid: W, H, F = vid["w"], vid["h"], vid["fp"]
    else:
        try: W, H = [int(x) for x in str(o.get("size") or "1920x1080").split("x")]
        except ValueError: W, H = 1920, 1080
        F = 30
    return items, W - W % 2, H - H % 2, F

def _tl_filters(i, it, W, H, F):
    """returns (input args, filter lines) for one clip or picture"""
    if "img" not in it:
        a, ln = it["a"], it["len"]
        return ["-ss", f"{a:.3f}", "-t", f"{ln:.3f}", "-i", it["p"]], [
            f"[{i}:v]setpts=PTS-STARTPTS,scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={F},format=yuv420p[v{i}]",
            (f"[{i}:a]asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo[a{i}]" if it["au"]
             else f"anullsrc=r=48000:cl=stereo,atrim=duration={ln:.3f}[a{i}]")]
    if it["img"] == "__blank__":
        col = re.sub(r"[^0-9a-fA-F]", "", str(it["c"].get("color") or "000000"))[:6].ljust(6, "0")
        return ["-f", "lavfi", "-i", f"color=c=0x{col}:s={W}x{H}:r={F}:d={it['len']:.3f}"], [f"[{i}:v]format=yuv420p,setsar=1[v{i}]",
                f"anullsrc=r=48000:cl=stereo,atrim=duration={it['len']:.3f}[a{i}]"]
    c = it["c"]; n = max(2, int(round(it["len"] * F))); W2, H2 = W * 2, H * 2
    base = (f"scale={W2}:{H2}:force_original_aspect_ratio=increase,crop={W2}:{H2}" if c.get("fit") == "fill"
            else f"scale={W2}:{H2}:force_original_aspect_ratio=decrease,pad={W2}:{H2}:(ow-iw)/2:(oh-ih)/2:black")
    mo = c.get("motion", "none")
    if mo == "mix": mo = ("zoomin", "zoomout", "panleft", "panright")[i % 4]
    ctr = ("iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)")
    z, x, y = {"zoomin": (f"1+0.15*on/{n}",) + ctr, "zoomout": (f"1.15-0.15*on/{n}",) + ctr,
               "panleft": ("1.15", f"(iw-iw/zoom)*(1-on/{n})", ctr[1]), "panright": ("1.15", f"(iw-iw/zoom)*on/{n}", ctr[1])}.get(mo, ("1",) + ctr)
    return ["-i", it["img"]], [f"[{i}:v]{base},setsar=1,zoompan=z='{z}':x='{x}':y='{y}':d={n}:s={W}x{H}:fps={F},format=yuv420p[v{i}]",
                               f"anullsrc=r=48000:cl=stereo,atrim=duration={it['len']:.3f}[a{i}]"]

def build_timeline2(jid, clips, name, xf, o=None):
    o = o or {}
    try:
        if not clips: raise ValueError("add at least one clip or picture")
        items, W, H, F = _tl_items(clips, o)
        nm = re.sub(r"[^A-Za-z0-9._ -]", "_", str(name or "timeline").strip()) or "timeline"
        out, k = os.path.join(IN, nm + ".mp4"), 1
        while os.path.exists(out):
            k += 1; out = os.path.join(IN, f"{nm} {k}.mp4")
        inputs, parts = [], []
        for i, it in enumerate(items):
            a, b = _tl_filters(i, it, W, H, F); inputs += a; parts += b
        n = len(items); lens = [it["len"] for it in items]; gx = max(0.0, min(2.0, fx.fnum(xf)))
        def pair(i):
            c = items[i]["c"]; t = c.get("trans") or ("fade" if gx > 0 else "cut"); d = fx.fnum(c.get("tdur"), gx) if "tdur" in c else gx
            if t == "cut" or d < 0.05 or t not in XF: return None
            return t, max(0.05, min(d, lens[i - 1] / 2.2, lens[i] / 2.2))
        pr = [None] + [pair(i) for i in range(1, n)]
        if n > 1 and any(pr[1:]):
            cum = lens[0]; pv_, pa = "v0", "a0"
            for i in range(1, n):
                t, d = pr[i] or ("fade", 0.04)
                parts.append(f"[{pv_}][v{i}]xfade=transition={t}:duration={d:.3f}:offset={cum - d:.3f}[xv{i}]"); pv_ = f"xv{i}"
                parts.append(f"[{pa}][a{i}]acrossfade=d={d:.3f}[xa{i}]"); pa = f"xa{i}"
                cum += lens[i] - d
            lv, la, total = pv_, pa, cum
        else:
            parts.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[cv][ca]")
            lv, la, total = "cv", "ca", sum(lens)
        nin = n
        mus = o.get("music") or {}; mp = os.path.join(KINDS["music"], os.path.basename(str(mus.get("file") or "")))
        if mus.get("file") and os.path.isfile(mp):
            vol = max(-40.0, min(6.0, fx.fnum(mus.get("vol"), -18))); inputs += ["-stream_loop", "-1", "-i", mp]
            parts.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol:.1f}dB,atrim=duration={total:.3f},afade=t=in:st=0:d=1,afade=t=out:st={max(total - 2.5, 0):.3f}:d=2.5[mus]")
            parts.append(f"[{la}][mus]amix=inputs=2:normalize=0:duration=first[mixa]"); la = "mixa"
            nin += 1
        au = [x for x in (o.get("audio") or []) if isinstance(x, dict) and x.get("file")]
        if au:
            tk = fx.tracks_stage(au, la, total, nin, [(0, 1e9)], [0], 0, KINDS)
            if tk: inputs += tk[0]; parts += tk[1]; la = tk[2]
        open(f"{WORK}/timeline_{jid}.graph", "w").write(";\n".join(parts))
        cmd = ["ffmpeg", "-y", "-v", "error", "-progress", "pipe:1"] + inputs + ["-filter_complex_script", f"{WORK}/timeline_{jid}.graph", "-map", f"[{lv}]", "-map", f"[{la}]",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out]
        set_job(jid, msg="Building the video")
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True); err = []
        threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True).start()
        for ln in p.stdout:
            mm = re.match(r"out_time_us=(\d+)", ln)
            if mm: set_job(jid, progress=min(0.98, int(mm.group(1)) / 1e6 / max(total, 0.1)))
        p.wait()
        try: os.remove(f"{WORK}/timeline_{jid}.graph")
        except OSError: pass
        if p.returncode != 0:
            time.sleep(0.3); raise RuntimeError("".join(err)[-500:])
        set_job(jid, state="done", progress=1, msg=f"Video ready: {os.path.basename(out)} ({int(total)} seconds).")
    except Exception as e:
        set_job(jid, state="failed", msg=str(e)[-500:])


# ---------- timeline: build a new video from clips in a chosen order ----------
def build_timeline(jid, clips, name, xf):
    try:
        if not clips: raise ValueError("add at least one clip")
        items = []
        for c in clips[:60]:
            n = vname(c.get("file")); p = os.path.join(IN, n)
            d, w, h, au, fp = probe(p)
            a = max(0.0, fx.fnum(c.get("start"))); b = min(d, fx.fnum(c.get("end"), d))
            if b - a < 0.3: raise ValueError(f"clip {len(items) + 1} is too short")
            items.append((p, a, b, w, h, au, fp))
        W, H, F = items[0][3] - items[0][3] % 2, items[0][4] - items[0][4] % 2, items[0][6]
        nm = re.sub(r"[^A-Za-z0-9._ -]", "_", str(name or "timeline").strip()) or "timeline"
        out, k = os.path.join(IN, nm + ".mp4"), 1
        while os.path.exists(out):
            k += 1; out = os.path.join(IN, f"{nm} {k}.mp4")
        inputs, parts = [], []
        for i, (p, a, b, w, h, au, fp) in enumerate(items):
            inputs += ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", p]
            parts.append(f"[{i}:v]setpts=PTS-STARTPTS,scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={F},format=yuv420p[v{i}]")
            parts.append(f"[{i}:a]asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo[a{i}]" if au
                         else f"anullsrc=r=48000:cl=stereo,atrim=duration={b - a:.3f}[a{i}]")
        n = len(items); lens = [b - a for (_, a, b, *_r) in items]
        xf = max(0.0, min(2.0, fx.fnum(xf)))
        if xf > 0 and n > 1: xf = min(xf, min(lens) / 2.2)
        if xf > 0.05 and n > 1:
            cum = lens[0]; pv_, pa = "v0", "a0"
            for i in range(1, n):
                parts.append(f"[{pv_}][v{i}]xfade=transition=fade:duration={xf:.3f}:offset={cum - xf:.3f}[xv{i}]"); pv_ = f"xv{i}"
                parts.append(f"[{pa}][a{i}]acrossfade=d={xf:.3f}[xa{i}]"); pa = f"xa{i}"
                cum += lens[i] - xf
            lv, la, total = pv_, pa, cum
        else:
            parts.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[cv][ca]")
            lv, la, total = "cv", "ca", sum(lens)
        open(f"{WORK}/timeline_{jid}.graph", "w").write(";\n".join(parts))
        cmd = ["ffmpeg", "-y", "-v", "error", "-progress", "pipe:1"] + inputs + ["-filter_complex_script", f"{WORK}/timeline_{jid}.graph",
               "-map", f"[{lv}]", "-map", f"[{la}]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-c:a", "aac", "-b:a", "192k",
               "-movflags", "+faststart", out]
        set_job(jid, msg="Building the timeline")
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        err = []
        threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True).start()
        for ln in p.stdout:
            mm = re.match(r"out_time_us=(\d+)", ln)
            if mm: set_job(jid, progress=min(0.98, int(mm.group(1)) / 1e6 / max(total, 0.1)))
        p.wait()
        try: os.remove(f"{WORK}/timeline_{jid}.graph")
        except OSError: pass
        if p.returncode != 0:
            time.sleep(0.3); raise RuntimeError("".join(err)[-500:])
        set_job(jid, state="done", progress=1, msg=f"Timeline ready: {os.path.basename(out)} ({int(total)} seconds).")
    except Exception as e:
        set_job(jid, state="failed", msg=str(e)[-500:])


# ---------- skin-tone scan ----------
def run_scan(jid, path, step, faces, ss=0.0, to=0.0, mode="normal"):
    try:
        d = probe(path)[0]
        step = max(0.5, min(5.0, step))
        pr = probe(path); sm = fx.skin_scan2(path, step, lambda p: set_job(jid, progress=p), d, pr[1], pr[2], ss, to, mode)
        set_job(jid, state="done", progress=1, step=step, samples=sm, msg=f"Scan finished: {len(sm)} frames checked.")
    except Exception as e:
        set_job(jid, state="failed", msg=str(e)[-300:])


# ---------- auto-editor silence + Blender titles ----------
def run_silence(jid, path, a):
    try:
        r = fx.silence_ranges(path, fx.fnum(a.get("thr"), 4), fx.fnum(a.get("margin"), 0.15), fx.fnum(a.get("min"), 0.6), WORK)
        set_job(jid, state="done", progress=1, ranges=r, msg=f"Found {len(r)} quiet parts.")
    except Exception as e:
        set_job(jid, state="failed", msg=str(e)[-300:])


def run_title(jid, a):
    try:
        text = str(a.get("text") or "").strip()[:120]
        if not text: raise ValueError("type the title text first")
        style = a.get("style") if a.get("style") in ("pop", "fly", "flip", "rise") else "pop"
        dur = max(2.0, min(8.0, fx.fnum(a.get("dur"), 4)))
        color = fx.hexcol(a.get("color"), "ffffff")[2:]
        slug = re.sub(r"[^A-Za-z0-9]+", "_", text)[:24].strip("_") or "title"
        out = os.path.join(KINDS["broll"], f"title_{slug}_{style}.mov")
        args = {"text": text, "style": style, "dur": dur, "color": "#" + color, "w": 1280, "h": 720, "fps": 30}
        fx.render_title(args, out, os.path.join(WORK, "title_blender.py"), lambda p: set_job(jid, progress=p))
        set_job(jid, state="done", progress=1, file=os.path.basename(out), dur=dur, msg="Title ready: " + os.path.basename(out))
    except Exception as e:
        set_job(jid, state="failed", msg=str(e)[-300:])


# ---------- MLT rough cut / project file ----------
def run_mlt(jid, name, lines, opt, rough):
    try:
        src = os.path.join(IN, name)
        base = os.path.splitext(name)[0]
        dur, W, H, au, F = probe(src)
        W, H = W - W % 2, H - H % 2
        kept = sorted([l for l in lines if l.get("keep", True) and str(l.get("text", "")).strip()], key=lambda l: l["start"])
        ranges = []
        for l in kept:
            a, b = max(0, l["start"] - 0.05), min(dur, l["end"] + 0.12)
            if ranges and a - ranges[-1][1] < 0.3: ranges[-1][1] = max(ranges[-1][1], b)
            else: ranges.append([a, b])
        cuts = [(fx.fnum(s.get("start")), fx.fnum(s.get("end"))) for s in (opt.get("spots") or []) if isinstance(s, dict) and s.get("action") == "cut"]
        if cuts: ranges = fx.subtract_ranges(ranges, cuts)
        if not ranges: raise ValueError("nothing left to cut: check that some lines are switched on")
        xml = fx.mlt_xml(src, ranges, F, W, H, dur)
        total = sum(b - a for a, b in ranges)
        if rough:
            tmp = os.path.join(WORK, f"rough_{jid}.mlt"); open(tmp, "w").write(xml)
            out = f"{OUT}/{base}_rough.mp4"
            try: fx.melt_render(tmp, out, lambda p: set_job(jid, progress=p))
            finally:
                try: os.remove(tmp)
                except Exception: pass
            set_job(jid, state="done", progress=1, file=os.path.basename(out), msg=f"Rough cut ready: {os.path.basename(out)} ({total:.0f} seconds)")
        else:
            out = f"{OUT}/{base}.mlt"; open(out, "w").write(xml)
            set_job(jid, state="done", progress=1, file=os.path.basename(out), msg=f"Project file ready: {os.path.basename(out)} (open it in Kdenlive)")
    except Exception as e:
        set_job(jid, state="failed", msg=str(e)[-300:])


# ---------- faces ----------
def run_faces(jid, path):
    try:
        d = probe(path)[0]
        step = 0.5 if d < 1200 else 1.0
        sm = fx.detect_faces(path, step, lambda p: set_job(jid, progress=p), d)
        tr = fx.face_tracks(sm, step)
        fl = fx.face_follow(sm, step)
        set_job(jid, state="done", progress=1, tracks=tr, follow=fl, seen=sum(1 for t, b in sm if b), total=len(sm), msg=f"Found {len(tr)} face moments.")
    except Exception as e:
        set_job(jid, state="failed", msg=str(e)[-300:])


# ---------- web ----------
def listing(folder, exts=VEXT):
    return sorted(f for f in os.listdir(folder) if f.lower().endswith(exts) and os.path.isfile(f"{folder}/{f}")) if os.path.isdir(folder) else []


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, obj):
        d = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)

    def raw(self, d, ctype):
        self.send_response(200); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)

    def media(self, folder, name):
        name = os.path.basename(unquote(name))
        path = os.path.join(folder, name)
        if not os.path.isfile(path): return self.send(404, {"error": "not found"})
        size = os.path.getsize(path); a, b = 0, size - 1
        rng = self.headers.get("Range")
        if rng:
            mm = re.match(r"bytes=(\d*)-(\d*)", rng)
            if mm:
                if mm.group(1): a = int(mm.group(1))
                if mm.group(2): b = min(int(mm.group(2)), size - 1)
                if not mm.group(1) and mm.group(2): a, b = max(0, size - int(mm.group(2))), size - 1
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", mimetypes.guess_type(path)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes"); self.send_header("Content-Length", str(b - a + 1))
        if rng: self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(a); left = b - a + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk: break
                    self.wfile.write(chunk); left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        try:
            if u.path in STATIC:
                d = open(os.path.join(HERE, u.path[1:]), "rb").read()
                self.send_response(200); self.send_header("Content-Type", STATIC[u.path]); self.send_header("Content-Length", str(len(d))); self.end_headers(); return self.wfile.write(d)
            if u.path == "/api/frame":
                n = vname(q.get("file", [""])[0]); d = fx.frame_jpg(os.path.join(IN, n), float(q.get("t", ["0"])[0]), int(q.get("w", ["900"])[0]))
                return self.raw(d, "image/jpeg")
            if u.path == "/api/boxview":
                import bodybox
                n = vname(q.get("file", [""])[0]); d = fx.frame_jpg(os.path.join(IN, n), float(q.get("t", ["0"])[0]), int(q.get("w", ["700"])[0]))
                cv2, np = fx._cv(); im = cv2.imdecode(np.frombuffer(d, np.uint8), 1)
                ok, jb = cv2.imencode(".jpg", bodybox.draw(im, bodybox.find(im)), [cv2.IMWRITE_JPEG_QUALITY, 85])
                return self.raw(jb.tobytes(), "image/jpeg")
            if u.path == "/api/boxtrack":
                import bodybox
                n = vname(q.get("file", [""])[0]); pth = os.path.join(IN, n); pr = probe(pth)
                res = bodybox.track(pth, float(q.get("start", ["0"])[0]), float(q.get("end", ["10"])[0]), pr[1], pr[2], float(q.get("step", ["1"])[0]))
                return self.raw(json.dumps(res).encode(), "application/json")
            if u.path == "/":
                d = open(os.path.join(HERE, "cockpit.html"), "rb").read()
                self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(d))); self.end_headers(); return self.wfile.write(d)
            if u.path.startswith("/media/out/"): return self.media(OUT, u.path[11:])
            mm = re.match(r"/media/(in|intro|outro|broll|photo|thumb|sticker|music)/(.+)", u.path)
            if mm: return self.media(KINDS[mm.group(1)], mm.group(2))
            if u.path == "/api/files":
                return self.send(200, [{"name": f, "mb": round(os.path.getsize(f"{IN}/{f}") / 1e6, 1), "transcript": os.path.isfile(tpath(f))}
                                       for f in listing(IN)])
            if u.path == "/api/state":
                return self.send(200, state_get())
            if u.path == "/api/vinfo":
                d, w, h_, au, fp = probe(os.path.join(IN, vname(q.get("file", [""])[0])))
                return self.send(200, {"dur": d, "w": w, "h": h_, "fps": fp, "audio": bool(au)})
            if u.path == "/api/pic":
                pp = _find_pic(q.get("file", [""])[0])
                r = subprocess.run(["ffmpeg", "-v", "error", "-i", pp, "-frames:v", "1", "-vf", "scale=%d:-2" % max(40, min(800, int(q.get("w", ["240"])[0]))), "-f", "mjpeg", "pipe:1"], capture_output=True, timeout=60)
                return self.raw(r.stdout, "image/jpeg")
            if u.path == "/api/wave":
                k = q.get("kind", ["music"])[0]
                if k not in ("music", "in"): raise ValueError("bad kind")
                wp = os.path.join(KINDS[k], os.path.basename(q.get("file", [""])[0]))
                if not os.path.isfile(wp): raise ValueError("file not found")
                r = subprocess.run(["ffmpeg", "-v", "error", "-i", wp, "-filter_complex", "aformat=channel_layouts=mono,showwavespic=s=600x60:colors=white", "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1"], capture_output=True, timeout=60)
                return self.raw(r.stdout, "image/png")
            if u.path == "/api/library":
                d = {k: listing(KINDS[k]) for k in ("intro", "outro")}
                d["broll"] = listing(KINDS["broll"], VEXT + IEXT)
                d.update({k: listing(KINDS[k], IEXT) for k in ("photo", "thumb", "sticker")})
                d["music"] = listing(KINDS["music"], AEXT)
                return self.send(200, d)
            if u.path == "/api/asks":
                os.makedirs(ASKS, exist_ok=True)
                rs = []
                for f in sorted(os.listdir(ASKS), reverse=True)[:10]:
                    if f.endswith(".json"): rs.append(json.load(open(f"{ASKS}/{f}")))
                return self.send(200, rs)
            if u.path == "/api/thumb_requests":
                rs = []
                for f in sorted(os.listdir(REQ), reverse=True)[:12]:
                    if f.endswith(".json"): rs.append(json.load(open(f"{REQ}/{f}")))
                return self.send(200, rs)
            if u.path == "/api/outputs":
                fs = [f for f in os.listdir(OUT) if os.path.isfile(f"{OUT}/{f}") and not f.endswith(".log.txt")]
                return self.send(200, sorted(fs, key=lambda f: -os.path.getmtime(f"{OUT}/{f}"))[:40])
            if u.path == "/api/transcript":
                n = vname(q.get("file", [""])[0])
                return self.send(200, json.load(open(tpath(n))) if os.path.isfile(tpath(n)) else {"lines": None})
            if u.path.startswith("/api/job/"):
                j = JOBS.get(u.path[9:])
                return self.send(200 if j else 404, j or {"error": "unknown job"})
            self.send(404, {"error": "not found"})
        except Exception as e:
            self.send(400, {"error": str(e)})

    def do_POST(self):
        try:
            u = urlparse(self.path); q = parse_qs(u.query)
            if u.path == "/api/upload":
                kind = q.get("kind", [""])[0]
                if kind not in KINDS: raise ValueError("unknown folder")
                name = re.sub(r"[^A-Za-z0-9._ -]", "_", os.path.basename(q.get("name", [""])[0]))
                if not name.lower().endswith(AEXT if kind == "music" else (IEXT if kind in ("photo", "thumb", "sticker") else (VEXT + IEXT if kind == "broll" else VEXT))):
                    raise ValueError("that is not the right kind of file for this folder")
                left = int(self.headers.get("Content-Length", 0)); tmp = os.path.join(KINDS[kind], "." + name + ".part")
                with open(tmp, "wb") as f:
                    while left > 0:
                        chunk = self.rfile.read(min(1 << 20, left))
                        if not chunk: break
                        f.write(chunk); left -= len(chunk)
                if left: os.remove(tmp); raise ValueError("upload was cut off")
                os.replace(tmp, os.path.join(KINDS[kind], name))
                return self.send(200, {"ok": True, "name": name})
            a = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if u.path.startswith("/api/fb_"):
                return self.send(200, facex.handle(u.path, a, probe, IN, WORK))
            if u.path in ("/api/bsearch", "/api/bget", "/api/bstat"):
                return self.send(200, broll.handle(u.path, a, KINDS["broll"]))
            if u.path == "/api/delete_in":
                done = []
                for n in (a.get("names") or [])[:50]:
                    b = os.path.basename(str(n)); p = os.path.join(KINDS["in"], b)
                    if b.lower().endswith(VEXT) and os.path.isfile(p):
                        os.remove(p); done.append(b)
                        try:
                            t = tpath(b)
                            if os.path.isfile(t): os.remove(t)
                        except Exception: pass
                return self.send(200, {"ok": True, "deleted": done})
            if u.path == "/api/thumb_request":
                rid = time.strftime("%Y%m%d-%H%M%S")
                r = {"id": rid, "status": "waiting", "video": vname(a.get("file")), "text": str(a.get("text", ""))[:300],
                     "notes": str(a.get("notes", ""))[:600], "ai": str(a.get("ai", "all"))[:20],
                     "photos": [iname(p, "photo") for p in a.get("photos", [])][:4], "results": []}
                json.dump(r, open(f"{REQ}/{rid}.json", "w"), indent=1)
                return self.send(200, r)
            if u.path == "/api/voicerec":
                import base64, subprocess
                tmp = "/tmp/rec_%d.bin" % int(time.time() * 1000)
                open(tmp, "wb").write(base64.b64decode(a.get("data", "")))
                fn = "vo_rec_%s.wav" % time.strftime("%H%M%S")
                r = subprocess.run(["ffmpeg", "-y", "-i", tmp, "-vn", "-ar", "48000", "-ac", "1", "-af", "highpass=f=80,loudnorm=I=-18:TP=-2", os.path.join(KINDS["music"], fn)], capture_output=True)
                try: os.remove(tmp)
                except Exception: pass
                if r.returncode: return self.send(200, {"error": "Could not read that recording."})
                return self.send(200, {"file": fn})
            if u.path == "/api/say":
                return self.raw(fx.tts_wav(a.get("text", ""), a.get("voice"), a.get("speed")), "audio/wav")
            if u.path == "/api/voiceover":
                nm = re.sub(r"[^A-Za-z0-9]+", "_", str(a.get("text", ""))[:24]).strip("_") or "voice"
                fn = f"vo_{nm}_{time.strftime('%H%M%S')}.wav"
                open(os.path.join(KINDS["music"], fn), "wb").write(fx.tts_wav(a.get("text", ""), a.get("voice"), a.get("speed")))
                return self.send(200, {"file": fn})
            if u.path == "/api/mlt":
                jid = uuid.uuid4().hex[:8]; JOBS[jid] = {"state": "running", "progress": 0.05, "msg": "MLT is cutting"}
                threading.Thread(target=run_mlt, args=(jid, os.path.basename(str(a.get("file") or "")), a.get("lines") or [], a.get("options") or {}, bool(a.get("rough"))), daemon=True).start()
                return self.send(202, {"id": jid})
            if u.path == "/api/title":
                jid = uuid.uuid4().hex[:8]; JOBS[jid] = {"state": "running", "progress": 0, "msg": "Blender is drawing the title"}
                threading.Thread(target=run_title, args=(jid, a), daemon=True).start()
                return self.send(202, {"id": jid})
            if u.path == "/api/state_put":
                return self.send(200, state_put(a))
            if u.path == "/api/timeline":
                jid = uuid.uuid4().hex[:8]; JOBS[jid] = {"state": "running", "progress": 0, "msg": "Starting"}
                threading.Thread(target=build_timeline2, args=(jid, a.get("clips") or [], a.get("name"), a.get("xfade"), a.get("opts") or {}), daemon=True).start()
                return self.send(202, {"id": jid})
            n = vname(a.get("file"))
            if u.path == "/api/ask":
                os.makedirs(ASKS, exist_ok=True)
                rid = time.strftime("%Y%m%d-%H%M%S")
                r = {"id": rid, "status": "waiting", "topic": str(a.get("topic", ""))[:60], "notes": str(a.get("notes", ""))[:1500],
                     "video": os.path.basename(str(a.get("file") or "")), "excerpt": str(a.get("excerpt", ""))[:6000], "timeline": str(a.get("timeline", ""))[:12000], "answer": ""}
                json.dump(r, open(f"{ASKS}/{rid}.json", "w"), indent=1)
                return self.send(200, r)
            if u.path == "/api/subs_list":
                p = os.path.join(IN, n)
                return self.send(200, {"streams": fx.subs_streams(p), "sidecars": fx.sidecars(p)})
            if u.path == "/api/subs_use":
                p = os.path.join(IN, n); kind = a.get("kind")
                if kind == "embedded": txt = fx.extract_sub(p, a.get("index", 0))
                elif kind == "sidecar":
                    nm = os.path.basename(str(a.get("name") or ""))
                    if nm not in fx.sidecars(p): raise ValueError("that subtitle file is not next to the video")
                    txt = open(os.path.join(IN, nm), encoding="utf-8", errors="replace").read()
                else: txt = str(a.get("text") or "")[:3000000]
                subs = fx.parse_subs(txt)
                if not subs: raise ValueError("no subtitle lines found in that text")
                if kind == "text" and a.get("save"):
                    sp = os.path.join(IN, os.path.splitext(n)[0] + ".en.srt")
                    if not os.path.exists(sp):
                        def tc(x): return "%02d:%02d:%02d,%03d" % (int(x // 3600), int(x // 60 % 60), int(x % 60), int(round(x % 1 * 1000)) % 1000)
                        open(sp, "w", encoding="utf-8").write("\n".join(f"{i + 1}\n{tc(c['start'])} --> {tc(c['end'])}\n{c['text']}\n" for i, c in enumerate(subs)))
                dur = probe(p)[0]
                lines = fx.lines_from_subs(subs, dur)
                json.dump({"file": n, "duration": dur, "lines": lines}, open(tpath(n), "w"))
                return self.send(200, {"file": n, "duration": dur, "lines": lines})
            if u.path == "/api/sound_notes":
                p = os.path.join(IN, n); kind = a.get("kind")
                if kind == "embedded": txt = fx.extract_sub(p, a.get("index", 0))
                elif kind == "sidecar":
                    nm = os.path.basename(str(a.get("name") or ""))
                    if nm not in fx.sidecars(p): raise ValueError("that subtitle file is not next to the video")
                    txt = open(os.path.join(IN, nm), encoding="utf-8", errors="replace").read()
                else: txt = str(a.get("text") or "")[:3000000]
                subs = fx.parse_subs(txt)
                if not subs: raise ValueError("no subtitle lines found in that text")
                kw = [x.strip().lower() for x in str(a.get("words") or "").split(",") if x.strip()]
                try: shift = float(a.get("shift") or 0)
                except ValueError: shift = 0.0
                try: drift = float(a.get("drift") or 0)
                except ValueError: drift = 0.0
                BR = r"[\[\(][^\]\)]{2,60}[\]\)]"
                hits = []
                for c in subs:
                    for m in re.findall(BR, c["text"]):
                        if any(k in m.lower() for k in kw):
                            hits.append({"start": max(0.0, c["start"] * (1 + drift) + shift), "end": max(0.0, c["end"] * (1 + drift) + shift), "note": re.sub(r"\\h", "", m).strip("[]() ")}); break
                hits.sort(key=lambda x: x["start"]); scenes = []
                for h_ in hits:
                    if scenes and h_["start"] - scenes[-1]["end"] <= 3:
                        scenes[-1]["end"] = max(scenes[-1]["end"], h_["end"])
                        if h_["note"] not in scenes[-1]["notes"] and len(scenes[-1]["notes"]) < 3: scenes[-1]["notes"].append(h_["note"])
                    else: scenes.append({"start": h_["start"], "end": h_["end"], "notes": [h_["note"]]})
                brk = sum(1 for c in subs if re.search(BR, c["text"]))
                return self.send(200, {"scenes": [{"start": round(x["start"], 1), "end": round(x["end"], 1), "note": ", ".join(x["notes"])} for x in scenes], "cues": len(subs), "described": brk})
            if u.path == "/api/sub_fetch":
                jid = uuid.uuid4().hex[:8]; JOBS[jid] = {"state": "running", "progress": 0.02, "msg": "Starting"}
                threading.Thread(target=run_subfetch, args=(jid, os.path.join(IN, n), a.get("query")), daemon=True).start()
                return self.send(202, {"id": jid})
            if u.path == "/api/align_subs":
                p = os.path.join(IN, n); kind = a.get("kind")
                if kind == "embedded": txt = fx.extract_sub(p, a.get("index", 0))
                elif kind == "sidecar":
                    nm = os.path.basename(str(a.get("name") or ""))
                    if nm not in fx.sidecars(p): raise ValueError("that subtitle file is not next to the video")
                    txt = open(os.path.join(IN, nm), encoding="utf-8", errors="replace").read()
                else: txt = str(a.get("text") or "")[:3000000]
                jid = uuid.uuid4().hex[:8]; JOBS[jid] = {"state": "running", "progress": 0.02, "msg": "Starting"}
                threading.Thread(target=run_align, args=(jid, p, txt), daemon=True).start()
                return self.send(202, {"id": jid})
            if u.path == "/api/sub_lines":
                p = os.path.join(IN, n); kind = a.get("kind")
                if kind == "embedded": txt = fx.extract_sub(p, a.get("index", 0))
                elif kind == "sidecar":
                    nm = os.path.basename(str(a.get("name") or ""))
                    if nm not in fx.sidecars(p): raise ValueError("that subtitle file is not next to the video")
                    txt = open(os.path.join(IN, nm), encoding="utf-8", errors="replace").read()
                else: txt = str(a.get("text") or "")[:3000000]
                subs = fx.parse_subs(txt)
                if not subs: raise ValueError("no subtitle lines found in that text")
                try: shift = float(a.get("shift") or 0); drift = float(a.get("drift") or 0)
                except ValueError: shift = drift = 0.0
                qs = [x for x in re.split(r"\s+", str(a.get("q") or "").lower().strip()) if x]
                out = [{"start": round(max(0.0, c["start"] * (1 + drift) + shift), 1), "end": round(max(0.0, c["end"] * (1 + drift) + shift), 1), "text": re.sub(r"\\h", "", c["text"])[:160]}
                       for c in subs if all(w in c["text"].lower() for w in qs)]
                return self.send(200, {"lines": out[:300], "total": len(out)})
            if u.path == "/api/faces":
                jid = uuid.uuid4().hex[:8]; JOBS[jid] = {"state": "running", "progress": 0, "msg": "Looking for faces"}
                threading.Thread(target=run_faces, args=(jid, os.path.join(IN, n)), daemon=True).start()
                return self.send(202, {"id": jid})
            if u.path == "/api/silence":
                jid = uuid.uuid4().hex[:8]; JOBS[jid] = {"state": "running", "progress": 0.1, "msg": "auto-editor is listening"}
                threading.Thread(target=run_silence, args=(jid, os.path.join(IN, n), a), daemon=True).start()
                return self.send(202, {"id": jid})
            if u.path == "/api/scene_box":
                pth = os.path.join(IN, n); pr = probe(pth)
                res = fx.scene_box(pth, fx.fnum(a.get("start")), fx.fnum(a.get("end")), pr[1], pr[2])
                try:
                    import bodybox
                    bb = bodybox.scene(pth, fx.fnum(a.get("start")), fx.fnum(a.get("end")), pr[1], pr[2])
                    if bb: res["box"] = bb[0]; res["boxes"] = bb
                    else: res["box"] = None; res["boxes"] = []
                except Exception as e:
                    res["boxerr"] = str(e)[:100]
                return self.send(200, res)
            if u.path == "/api/scan":
                jid = uuid.uuid4().hex[:8]; JOBS[jid] = {"state": "running", "progress": 0, "msg": "Scanning"}
                threading.Thread(target=run_scan, args=(jid, os.path.join(IN, n), fx.fnum(a.get("step"), 1.0), bool(a.get("faces", True)), fx.fnum(a.get("ss")), fx.fnum(a.get("to")), str(a.get("mode") or "normal")), daemon=True).start()
                return self.send(202, {"id": jid})
            if u.path == "/api/green_preview":
                d, w, h, au, fp = probe(os.path.join(IN, n)); w -= w % 2; h -= h % 2
                return self.raw(fx.green_preview(os.path.join(IN, n), float(a.get("t", 0)), a.get("green") or {}, int(a.get("seg", 0)), w, h, fp, KINDS), "image/jpeg")
            if u.path == "/api/spot_preview":
                d, w, h, au, fp = probe(os.path.join(IN, n)); w -= w % 2; h -= h % 2
                jp = fx.spot_preview(os.path.join(IN, n), a["spot"], float(a.get("t", 0)), w, h, fp, LIB + "/stickers")
                return self.raw(jp, "image/jpeg")
            if u.path == "/api/transcript":
                json.dump({"file": n, "duration": a.get("duration", 0), "lines": a["lines"]}, open(tpath(n), "w"))
                return self.send(200, {"ok": True})
            jid = uuid.uuid4().hex[:8]
            JOBS[jid] = {"state": "running", "progress": 0, "msg": "Starting"}
            if u.path == "/api/transcribe":
                m = a.get("model", "small")
                if m not in ("base", "small", "medium"): raise ValueError("model must be base, small or medium")
                threading.Thread(target=transcribe, args=(jid, n, m), daemon=True).start()
            elif u.path == "/api/go":
                threading.Thread(target=render, args=(jid, n, a["lines"], a.get("options", {})), daemon=True).start()
            else:
                return self.send(404, {"error": "not found"})
            self.send(202, {"id": jid})
        except Exception as e:
            self.send(400, {"error": str(e)})


ThreadingHTTPServer(("0.0.0.0", 8766), H).serve_forever()
