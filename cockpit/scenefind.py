#!/usr/bin/env python3
"""One-command scene finder: picture scan + sound scan + combine + contact sheets.
usage: scenefind.py "<movie file in /videos/in/movies>" [--bg] [--step 2] [--scan-json FILE] [--imdb ttNNNNNNN] [--thr 0.4] [--pad 10] [--max 40]
Output folder: work/finds/<slug>/  ->  report.md (read this), candidates.json, sheets/*.jpg, scan.json, sound.json, status.txt
--bg runs it detached (the scan takes about an hour for a feature film). Poll status.txt."""
import sys, os, re, json, time, math, subprocess, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from combo import combine, hm
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
try:
    from editorconf import LAN_IP, VIDEOS   # this server's own address and folders
except ImportError:                         # scenefind.py on its own, without the tools folder
    LAN_IP, VIDEOS = "127.0.0.1", "/srv/mergerfs/storage/storage/videos"
# runs on the host (it calls docker exec); the editor container publishes its API on lan_ip only
API = os.environ.get("EDITOR_API") or "http://%s:8766" % LAN_IP
DOCKER = ["docker"] if os.access("/var/run/docker.sock", os.W_OK) else ["sudo", "docker"]   # the job runner's user is in the docker group
IN = os.environ.get("JOB_VIDEOS_IN") or VIDEOS + "/in/movies"
WORK = os.path.dirname(os.path.abspath(__file__))  # library copy: same folder the video-editor container mounts as /work
# Server tests Dec 9: yts-subs.com works by script; opensubtitles.org (bot check), opensubtitles.com and subdl.com (403),
# subf2m.co (empty page), podnapisi.net (unreachable) only work in the hal browser, which Claude drives, not this script.
SOURCES = ["yts-subs.com", "opensubtitles.org", "opensubtitles.com", "podnapisi.net", "subdl.com", "subf2m.co", "addic7ed.com"]
WORDS = ("moaning,moans,groaning,groans,panting,pants,gasping,gasps,whimpering,whimpers,heavy breathing,"
         "breathing heavily,breathes heavily,sensual,sultry,seductive,intimate,sexual,sex,orgasm,climax,"
         "bed creaking,bedsprings,headboard,lips smacking,kissing,shower,towel")
BR = re.compile(r"[\[\(][^\]\)]{2,60}[\]\)]")
def post(path, body):
    r = urllib.request.Request(API + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=60).read())
def get(path): return json.loads(urllib.request.urlopen(API + path, timeout=60).read())
def best_srt(movie):
    stem = os.path.splitext(movie)[0]; best = None
    for f in os.listdir(IN):
        if f.startswith(stem) and f.lower().endswith(".srt"):
            n = len(BR.findall(open(os.path.join(IN, f), encoding="utf-8", errors="ignore").read()))
            if best is None or n > best[1]: best = (f, n)
    return best
def align(movie, name, out):
    """Time-match the subtitle to the movie (editor's /api/align_subs: Whisper listens to 3 samples). Returns (shift, drift, msg)."""
    cf = os.path.join(out, "align.json")
    if os.path.exists(cf):
        c = json.load(open(cf))
        if c.get("name") == name: return c["shift"], c["drift"], c["msg"] + " (cached)"
    try:
        jid = post("/api/align_subs", {"file": movie, "kind": "sidecar", "name": name})["id"]
        for _ in range(240):
            j = get("/api/job/" + jid)
            if j.get("state") != "running": break
            time.sleep(5)
        if j.get("state") == "done":
            r = (float(j.get("shift") or 0), float(j.get("drift") or 0), j.get("msg", ""))
            json.dump({"name": name, "shift": r[0], "drift": r[1], "msg": r[2]}, open(cf, "w"))
            return r
        return 0.0, 0.0, "ALIGN FAILED: %s (wrong movie/cut? try the next-best subtitle) - times NOT corrected" % j.get("msg")
    except Exception as e:
        return 0.0, 0.0, "ALIGN FAILED: %s - times NOT corrected" % e
def title_query(movie):
    t = re.sub(r"[._]+", " ", os.path.splitext(movie)[0])
    e = re.search(r"\bS(\d{1,2})E(\d{1,3})\b", t, re.I)
    if e and e.start() > 0:      # a TV episode: "<series> SxxExx"
        return "%s S%02dE%02d" % (t[:e.start()].strip(" ([-"), int(e.group(1)), int(e.group(2)))
    m = re.search(r"\b(19|20)\d\d\b", t)
    return (t[:m.start()] if m and m.start() > 0 else t).strip(" ([-")
def main():
    a = sys.argv[1:]
    if not a: print(__doc__); sys.exit(1)
    movie = a[0]; opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d
    slug = re.sub(r"[^A-Za-z0-9]+", "_", os.path.splitext(movie)[0]).strip("_")[:40]
    out = os.path.join(WORK, "finds", slug); os.makedirs(os.path.join(out, "sheets"), exist_ok=True)
    for d in (os.path.join(WORK, "finds"), out, os.path.join(out, "sheets")):
        try: os.chmod(d, 0o777)
        except PermissionError: pass
    status = lambda s: open(os.path.join(out, "status.txt"), "w").write(time.strftime("%H:%M:%S ") + s + "\n")
    if "--bg" in a:
        rest = [x for x in sys.argv if x != "--bg"]
        subprocess.Popen(["nohup", "python3"] + rest, stdout=open(os.path.join(out, "log"), "w"), stderr=subprocess.STDOUT, start_new_session=True)
        status("started in background"); print("started; read", os.path.join(out, "status.txt")); return
    if not os.path.exists(os.path.join(IN, movie)): print("movie not found in", IN); sys.exit(2)
    thr = float(opt("--thr", 0.4)); pad = float(opt("--pad", 10)); cap = int(opt("--max", 40)); step = float(opt("--step", 2))
    # 0. make sure hearing-impaired subtitles exist (editor fetch: IMDb lookup + yts-subs.com, saves <movie>.en.hi.srt)
    b = best_srt(movie)
    if not (b and b[1] >= 5):
        status("fetching hearing-impaired subtitles")
        q = opt("--imdb") or title_query(movie)
        try:
            jid = post("/api/sub_fetch", {"file": movie, "query": q})["id"]
            for _ in range(60):
                j = get("/api/job/" + jid)
                if j.get("state") != "running": break
                time.sleep(5)
            print("sub_fetch:", j.get("state"), j.get("msg"))
        except Exception as e: print("sub_fetch failed:", e)
        b = best_srt(movie)
        if not (b and b[1] >= 5):
            open(os.path.join(out, "subs_tried.txt"), "a").write("yts-subs.com: none\n")
            status("NEED SUBS: yts-subs.com had none. Claude must try the other sources in the hal browser, in order, and log each in subs_tried.txt; the scan runs meanwhile")
            print("NEED SUBS: no hearing-impaired subtitles yet (tried query %r)" % q)
    # 1. picture scan
    sj = opt("--scan-json")
    if sj: scan = json.load(open(sj))
    else:
        jid = post("/api/scan", {"file": movie, "step": step, "mode": "sensitive"})["id"]
        while True:
            j = get("/api/job/" + jid); status("scanning %d%%" % round(100 * j.get("progress", 0)))
            if j.get("state") != "running": break
            time.sleep(15)
        if j.get("state") != "done": status("scan failed: " + str(j.get("msg"))); sys.exit(3)
        scan = j
    json.dump(scan, open(os.path.join(out, "scan.json"), "w"))
    samples = scan["samples"]
    # 2. sound scan: pick the .srt next to the movie with the most bracketed sound notes
    status("sound scan"); best = best_srt(movie)
    sounds = []; subnote = "NO subtitle file next to the movie: picture-only result. Get a hearing-impaired .srt (see cockpit-notes) and rerun with --scan-json %s/scan.json" % out
    if best and best[1] >= 5:
        status("time-matching subtitle (listens to 3 samples, a few minutes)")
        sh, dr, am = align(movie, best[0], out)
        if opt("--shift") is not None: sh = float(opt("--shift")); am = "manual shift"
        if opt("--drift") is not None: dr = float(opt("--drift"))
        sounds = post("/api/sound_notes", {"file": movie, "kind": "sidecar", "name": best[0], "words": WORDS, "shift": sh, "drift": dr})["scenes"]
        subnote = "Subtitles used: %s (%d bracketed sound notes)\nTime match: %s (shift %+.2f s, drift %+.6f)" % (best + (am, sh, dr))
    elif best: subnote = "Subtitle %s has only %d bracketed notes (not hearing-impaired?): sound scan unreliable. Get an SDH file." % best
    json.dump(sounds, open(os.path.join(out, "sound.json"), "w"))
    if not sounds:
        tf = os.path.join(out, "subs_tried.txt"); tried = open(tf).read() if os.path.exists(tf) else ""
        todo = [x for x in SOURCES if x not in tried]
        subnote += "\nSUBTITLE SOURCES STILL TO TRY before accepting picture-only: " + (", ".join(todo) if todo else "none (all tried)")
    # 3. combine
    status("combining")
    cl, alone = combine(samples, sounds, thr, 20.0, 15.0)
    cand = []
    for c in cl:
        if c["strong"]: cand.append({"kind": "STRONG", "start": c["start"], "end": c["end"], "body": c["max"], "n": c["n"], "notes": sorted(set(c["notes"]))})
        elif c["n"] >= 3: cand.append({"kind": "PICTURE", "start": c["start"], "end": c["end"], "body": c["max"], "n": c["n"], "notes": []})
    for s in alone: cand.append({"kind": "SOUND", "start": s["start"], "end": s["end"], "body": 0, "n": 0, "notes": [s["note"]]})
    rank = {"STRONG": 0, "PICTURE": 1, "SOUND": 2}
    cand.sort(key=lambda c: c["start"])
    keep = sorted(cand, key=lambda c: (rank[c["kind"]], -c["body"]))[:cap]
    keep.sort(key=lambda c: c["start"])
    # 4. contact sheets (low priority so a render in progress is not slowed much)
    for i, c in enumerate(keep):
        status("sheet %d of %d" % (i + 1, len(keep)))
        s0 = max(0, c["start"] - pad); ln = (c["end"] - c["start"]) + 2 * pad
        st = max(0.5, round(ln / 40 * 2) / 2)
        name = "%02d_%s.jpg" % (i + 1, hm(c["start"]).replace(":", "-")); c["sheet"] = "sheets/" + name
        subprocess.run(DOCKER + ["exec", "video-editor", "nice", "-n", "19", "ffmpeg", "-v", "error", "-y", "-ss", str(s0), "-t", str(ln),
                        "-i", "/videos/in/movies/" + movie, "-vf", "fps=1/%s,scale=240:-1,tile=8x5" % st, "-frames:v", "1", "-q:v", "4",
                        "/work/finds/%s/sheets/%s" % (slug, name)], check=False)
        c["step"] = st; c["sheet_from"] = s0
    json.dump(keep, open(os.path.join(out, "candidates.json"), "w"), indent=1)
    # 5. report
    L = ["# Scene finder report: " + movie, "", subnote, "",
         "Picture scan: %d frames. Candidates to look at (in time order). STRONG = picture and sound agree; PICTURE = body detector only; SOUND = sound note only." % len(samples), ""]
    for i, c in enumerate(keep):
        L.append("%02d. %s %s-%s  body %.2f  hits %d  %s  sheet=%s (from %s, 1 tile every %ss)" % (i + 1, c["kind"], hm(c["start"]), hm(c["end"]), c["body"], c["n"], "; ".join(c["notes"]), c["sheet"], hm(c["sheet_from"]), c["step"]))
    if len(cand) > len(keep): L += ["", "%d lower-ranked candidates were left out (raise --max to include)." % (len(cand) - len(keep))]
    L += ["", "NEXT: look at every sheet yourself, decide cuts, find exact edges with finer sheets, then render (cockpit-notes step 6). Detectors flag shirtless men and kissing too."]
    open(os.path.join(out, "report.md"), "w").write("\n".join(L) + "\n")
    status("DONE report.md ready")
if __name__ == "__main__": main()
