"""Color Lab for the chat connector: labcli.py show|save, a JSON body on stdin, one JSON answer on stdout. Runs in the look-lab
Python (numpy, cv2, scipy) and uses lab.Lab itself, so the chat and the page save the very same look."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lab  # noqa: E402
import lookmodel as lm  # noqa: E402


def run(cmd, b, L):
    slug, t = b.get("slug"), b.get("t") or 0
    code, f = L.frame({"slug": [slug], "t": [str(t)]})
    if code != 200:
        return f
    n = f["mode"]
    if cmd == "show":
        code, r = L.look({"slug": [slug]})
        return {"windows": n, "look": r.get("look")} if code == 200 else r
    auto, sides = b.get("auto"), b.get("sides")
    if auto and auto not in lab.AUTO_TOOLS:
        return {"error": "auto must be autoadjust or autolevels"}
    if sides is None:
        sides = [{} for _ in range(n)]
    if not isinstance(sides, list) or not all(isinstance(s, dict) for s in sides) or len(sides) not in (1, n):
        return {"error": "this picture has %d window(s): give one object per window" % n}
    out = []
    for i, s in enumerate(sides):
        if set(s) - {"bars", "detail"}:
            return {"error": "a side takes bars and detail"}
        side = {"tool": auto or "manual", "bars": dict(lm.flat(), **(s.get("bars") or {}))}
        if s.get("detail"):
            side["detail"] = s["detail"]
        if auto:
            q = {"slug": [slug], "t": [str(t)], "side": [str(i)], "tool": [auto], "mode": [str(len(sides))]}
            code, r = L.auto(q)
            if code != 200:
                return r
            side["autobars"] = r["bars"]
        out.append(side)
    code, r = L.save({"slug": slug, "mode": len(out), "sides": out})
    return {"look": r["look"]} if code == 200 else r


if __name__ == "__main__":
    try:
        res = run(sys.argv[1], json.load(sys.stdin), lab._L)
    except Exception as e:
        res = {"error": "%s: %s" % (type(e).__name__, str(e)[-300:])}
    print(json.dumps(res))
