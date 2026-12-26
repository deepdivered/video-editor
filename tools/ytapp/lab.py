"""Color Lab backend (ytapp). Routes: GET /api/lab/frame, /api/lab/img, /api/lab/auto; POST /api/lab/save.

A project's look is `<project>/look.json`: {"mode": 1|2, "sides": [{"tool": str, "bars": {bar: -100..100}}]}. Each side is
one window of the recording (mode 2: left then right). Saving also appends a summary of each side's curves to
keep/look-curves/log.jsonl, so the looks of several videos can be compared. The page applies the bars live in the browser
(lab.js, same maths as lookmodel); the server supplies each window's still, an auto tool's starting bars (the tool is run on
that still and the bars are fitted to its result) and the save."""
import datetime
import json
import math
import os
import re
import subprocess
import sys
import urllib.parse

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import editorconf  # noqa: E402
import autoparams as ap
import lookmodel as lm

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECTS = os.environ.get("YTAPP_PROJECTS", editorconf.WORK + "/projects")
KEEP = os.environ.get("YTAPP_KEEP", editorconf.TOOLS_CONFIG + "/keep/look-curves")
CONTAINER = "video-editor"
SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
AUTO_TOOLS = ("autoadjust", "autolevels")              # the two tools that run on their own; both can also follow the video
TOOLS = ("manual",) + AUTO_TOOLS                       # manual = no plugin, just the bars on the original
FOLLOW_TOOLS = ("autoadjust", "autolevels")        # tools that can run through the whole video (temporal)
SPEEDS = ("slow", "medium", "fast")


def _one(q, k):
    v = q.get(k)
    return v[0] if isinstance(v, list) and v else v


class Lab:
    def __init__(self, root, keep, deps):
        self.root, self.keep, self.d = root, keep, deps

    # -- helpers
    def _project(self, slug):
        """(edit dict, None) or (None, (code, error))."""
        if not isinstance(slug, str) or not SLUG.match(slug) or ".." in slug:
            return None, (400, {"error": "bad project name"})
        f = os.path.join(self.root, slug, "edit.json")
        try:
            return json.load(open(f)), None
        except (OSError, ValueError):
            return None, (400, {"error": "no such project"})

    def _moment(self, q):
        slug = _one(q, "slug")
        ed, err = self._project(slug)
        if err:
            return None, err
        try:
            t = float(_one(q, "t"))
        except (TypeError, ValueError):
            return None, (400, {"error": "bad time"})
        dur = float(((ed.get("src") or {}).get("duration")) or 0) or 1e9
        if not math.isfinite(t) or t < 0 or t > dur:
            return None, (400, {"error": "time is outside the recording"})
        return (slug, ed, t), None

    def _wins(self, q, slug, ed):
        """The windows to work on: the detected ones, or (mode=1) the whole picture as one window."""
        wins = self.d.windows(slug, self.d.source(ed))
        if _one(q, "mode") == "1" and len(wins) > 1:
            x0, y0 = min(w[0] for w in wins), min(w[1] for w in wins)
            wins = [(x0, y0, max(w[0] + w[2] for w in wins) - x0, max(w[1] + w[3] for w in wins) - y0)]
        return wins

    def _side(self, q, n):
        try:
            s = int(_one(q, "side") or 0)
        except ValueError:
            return None
        return s if 0 <= s < n else None

    # -- routes
    def frame(self, q):
        m, err = self._moment(q)
        if err:
            return err
        slug, ed, t = m
        wins = self._wins(q, slug, ed)
        base = "/api/lab/img?" + urllib.parse.urlencode({"slug": slug, "t": "%g" % t})
        return 200, {"mode": len(wins), "t": t,
                     "windows": [{"x": x, "y": y, "w": w, "h": h} for x, y, w, h in wins],
                     "url": base + "&mode=%d" % len(wins), "tools": list(TOOLS)}

    def _window_still(self, q):
        m, err = self._moment(q)
        if err:
            return None, err
        slug, ed, t = m
        wins = self._wins(q, slug, ed)
        side = self._side(q, len(wins))
        if side is None:
            return None, (400, {"error": "bad side"})
        return self.d.grab(self.d.source(ed), t, wins[side]), None

    def img(self, q):
        im, err = self._window_still(q)
        if err:
            return err
        import cv2
        ok, buf = cv2.imencode(".png", im)
        return 200, (buf.tobytes(), "image/png")

    def params(self, q):
        """Every setting of the two auto tools (the page builds its controls from this)."""
        return 200, {"tools": ap.SCHEMA, "speeds": ap.SPEEDS}

    @staticmethod
    def _settings(q, tool):
        raw = _one(q, "params")
        try:
            return ap.clean(tool, json.loads(raw) if raw else None) if tool in ap.SCHEMA else {}, None
        except (ValueError, TypeError) as e:
            return None, (400, {"error": "bad settings: %s" % e})

    def auto(self, q):
        tool = _one(q, "tool")
        if tool not in AUTO_TOOLS:
            return 400, {"error": "unknown tool"}
        settings, bad = self._settings(q, tool)
        if bad:
            return bad
        im, err = self._window_still(q)
        if err:
            return err
        after, err = self._tool_result(q, tool, None, settings)
        if err:
            return err
        return 200, {"bars": lm.fit_bars(im, after), "tool": tool}

    def _tool_result(self, q, tool, speed, settings):
        """The tool's result on this side at this moment, run over the real frames around it (these tools average the frames
        either side, so a lone still gives a different picture than the render does)."""
        m, err = self._moment(q)
        if err:
            return None, err
        slug, ed, t = m
        wins = self._wins(q, slug, ed)
        side = self._side(q, len(wins))
        if side is None:
            return None, (400, {"error": "bad side"})
        return self.d.toolclip(self.d.source(ed), wins[side], t, tool, speed, settings), None

    def toolimg(self, q):
        """The tool's own result on this side's still (the base the bars sit on when the tool follows the video)."""
        tool, speed = _one(q, "tool"), _one(q, "speed") or "medium"
        if tool not in FOLLOW_TOOLS or speed not in SPEEDS:
            return 400, {"error": "unknown tool or speed"}
        settings, bad = self._settings(q, tool)
        if bad:
            return bad
        res, err = self._tool_result(q, tool, speed, settings)
        if err:
            return err
        import cv2
        ok, buf = cv2.imencode(".png", res)
        return 200, (buf.tobytes(), "image/png")

    def look(self, q):
        slug = _one(q, "slug")
        ed, err = self._project(slug)
        if err:
            return err
        try:
            return 200, {"look": json.load(open(os.path.join(self.root, slug, "look.json")))}
        except (OSError, ValueError):
            return 200, {"look": None}

    def save(self, body):
        slug = body.get("slug")
        ed, err = self._project(slug)
        if err:
            return err
        mode, sides = body.get("mode"), body.get("sides")
        if mode not in (1, 2) or not isinstance(sides, list) or len(sides) != mode:
            return 400, {"error": "mode must be 1 or 2 with one side per picture"}
        clean = []
        for s in sides:
            if isinstance(s, dict) and s.get("tool") == "original":      # older looks: the original with flat bars is manual
                s = dict(s, tool="manual")
            if not isinstance(s, dict) or s.get("tool") not in TOOLS:
                return 400, {"error": "unknown tool"}
            try:
                lm.curves(s.get("bars") or {})
            except ValueError as e:
                return 400, {"error": str(e)}
            bars = dict(lm.flat())
            bars.update({k: v for k, v in (s.get("bars") or {}).items()})
            side = {"tool": s["tool"], "bars": bars}
            if s.get("autobars") is not None:
                if s["tool"] not in AUTO_TOOLS or s.get("follow"):
                    return 400, {"error": "fitted levels only belong to an auto tool that is not following the video"}
                try:
                    lm.curves(s["autobars"])
                    ab = dict(lm.flat())
                    ab.update(s["autobars"])
                except (ValueError, TypeError, AttributeError):
                    return 400, {"error": "bad fitted levels"}
                side["autobars"] = ab
            try:
                detail = lm.clean_detail(s.get("detail"))
            except ValueError as e:
                return 400, {"error": str(e)}
            if detail:
                side["detail"] = detail
            if "follow" in s:
                if s["follow"] is not True or s["tool"] not in FOLLOW_TOOLS or s.get("speed", "medium") not in SPEEDS:
                    return 400, {"error": "follow needs AutoAdjust or AutoLevels and a speed of slow, medium or fast"}
                side["follow"], side["speed"] = True, s.get("speed", "medium")
            if s.get("params") is not None:
                try:
                    kept = ap.clean(s["tool"], s["params"])
                except ValueError as e:
                    return 400, {"error": str(e)}
                if kept:
                    side["params"] = kept
            clean.append(side)
        look = {"mode": mode, "sides": clean}
        path = os.path.join(self.root, slug, "look.json")
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(look, f, indent=1)
        os.replace(tmp, path)
        try:
            os.makedirs(self.keep, exist_ok=True)
            row = {"ts": datetime.datetime.now().isoformat(timespec="seconds"), "slug": slug, "mode": mode,
                   "sides": [{"tool": s["tool"], "bars": s["bars"],
                              "summary": lm.summary(lm.curves(s["bars"]) if s["tool"] != "original" else lm.curves(lm.flat()))}
                             for s in clean]}
            with open(os.path.join(self.keep, "log.jsonl"), "a") as f:
                f.write(json.dumps(row) + "\n")
        except OSError as e:                   # the look is saved; only the cross-video log failed
            return 200, {"ok": True, "look": look, "log": "not written: %s" % e}
        return 200, {"ok": True, "look": look}


class RealDeps:
    """docker exec ffmpeg for stills, the project's picture box, the look-lab venv for the auto tools."""
    def __init__(self):
        self._wins = {}

    def source(self, ed):
        """The recording's path inside the video-editor container (edit.json stores the drop-folder file name)."""
        sys.path.insert(0, os.path.join(HERE, ".."))
        from youtube import steps
        return steps.source_paths(ed)[1]

    def windows(self, slug, src):
        if slug in self._wins:
            return self._wins[slug]
        sys.path.insert(0, os.path.join(HERE, ".."))
        from youtube import grade, steps
        ed = json.load(open(os.path.join(PROJECTS, slug, "edit.json")))
        movie = src                                             # the container path: probe / picture_box run ffmpeg in the container
        info = steps.probe(movie)
        box = steps.picture_box(movie, ed.get("src", {}).get("duration") or info["dur"]) or "%d:%d:0:0" % (info["w"], info["h"])
        _, _, _, y = grade.parse_box(box)
        out = [(x, y, w, h) for (w, h, x, _) in grade.windows(box)]
        self._wins[slug] = out
        return out

    def grab(self, src, t, box=None):
        import cv2
        import numpy as np
        vf = "crop=%d:%d:%d:%d" % (box[2], box[3], box[0], box[1]) if box else "null"
        p = subprocess.run(["docker", "exec", CONTAINER, "ffmpeg", "-v", "error", "-nostdin", "-ss", "%.3f" % t, "-i", src,
                            "-frames:v", "1", "-vf", vf, "-f", "image2pipe", "-vcodec", "png", "-"],
                           capture_output=True, timeout=60)
        im = cv2.imdecode(np.frombuffer(p.stdout, np.uint8), cv2.IMREAD_COLOR) if p.returncode == 0 else None
        if im is None:
            raise RuntimeError("could not read the frame: %s" % p.stderr.decode(errors="replace")[-200:])
        return im

    def toolclip(self, src, win, t, tool, speed=None, params=None):
        """The tool run over the real frames around t (its follow window either side); returns its result on frame t."""
        import tempfile
        import numpy as np
        FPS = 25
        sys.path.insert(0, HERE)
        r = ap.radius(tool, params, speed)
        start = max(0.0, t - r / float(FPS))
        before = int(round((t - start) * FPS))
        x, y, w, h = win
        p = subprocess.run(["docker", "exec", CONTAINER, "ffmpeg", "-v", "error", "-nostdin", "-ss", "%.3f" % start, "-i", src,
                            "-vf", "fps=%d,crop=%d:%d:%d:%d" % (FPS, w, h, x, y), "-frames:v", str(before + r + 1), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                           capture_output=True, timeout=300)
        n = len(p.stdout) // (w * h * 3)
        if p.returncode != 0 or n < 1:
            raise RuntimeError("could not read the frames around %.1f s" % t)
        frames = np.frombuffer(p.stdout[:n * w * h * 3], np.uint8).reshape(n, h, w, 3)
        d = tempfile.mkdtemp(prefix="ytapp_")
        try:
            a, b = os.path.join(d, "frames.npy"), os.path.join(d, "out.png")
            np.save(a, frames)
            q = subprocess.run(["nice", "-n", "19", sys.executable, os.path.join(HERE, "autotool.py"), tool, a, b, "--index", str(min(before, n - 1))]
                               + (["--speed", speed] if speed else []) + (["--params", json.dumps(params)] if params else []), capture_output=True, timeout=900)
            import cv2
            out = cv2.imread(b)
            if q.returncode != 0 or out is None:
                raise RuntimeError("%s failed: %s" % (tool, q.stderr.decode(errors="replace")[-300:]))
            return out
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def autotool(self, tool, img, speed=None, params=None):
        import tempfile
        import cv2
        d = tempfile.mkdtemp(prefix="ytapp_")
        try:
            a, b = os.path.join(d, "in.png"), os.path.join(d, "out.png")
            cv2.imwrite(a, img)
            p = subprocess.run(["nice", "-n", "19", sys.executable, os.path.join(HERE, "autotool.py"), tool, a, b] + (["--speed", speed] if speed else []) + (["--params", json.dumps(params)] if params else []),
                               capture_output=True, timeout=600)
            out = cv2.imread(b)
            if p.returncode != 0 or out is None:
                raise RuntimeError("%s failed: %s" % (tool, p.stderr.decode(errors="replace")[-300:]))
            return out
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


_L = Lab(PROJECTS, KEEP, RealDeps())
GET = {"/api/lab/frame": _L.frame, "/api/lab/img": _L.img, "/api/lab/auto": _L.auto, "/api/lab/look": _L.look,
       "/api/lab/toolimg": _L.toolimg, "/api/lab/params": _L.params}
POST = {"/api/lab/save": _L.save}
