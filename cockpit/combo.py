#!/usr/bin/env python3
"""Combine skin/body scan with subtitle sound notes; rank where they overlap.
usage: combo.py scan.json sound.json [body_thr=0.4] [gap=20] [near=15]
scan.json = job result with samples [t, ..., face, body]; sound.json = /api/sound_notes result."""
import json, sys
def hm(t): t=int(t); return "%d:%02d:%02d"%(t//3600,t%3600//60,t%60)
HOT=('moan','pant','breath','orgasm','sex','sensual','bed','head')  # sounds that are strong evidence by themselves
def combine(samples, sounds, thr=0.4, gap=20.0, near=15.0, minhits=2):
    cl=[]
    sig=lambda x: x[-1]>=thr or (len(x)>8 and x[5]>=0.15)  # body-part detector OR lots of skin (catches dark scenes)
    for x in samples:
        if sig(x):
            if cl and x[0]-cl[-1]["end"] <= gap:
                c=cl[-1]; c["end"]=x[0]; c["n"]+=1; c["max"]=max(c["max"],x[-1])
            else: cl.append({"start":x[0],"end":x[0],"n":1,"max":x[-1]})
    out=[]
    for c in cl:
        notes=[s["note"] for s in sounds if s["end"]>=c["start"]-near and s["start"]<=c["end"]+near]
        score=c["n"]+(4 if notes else 0)+(2 if c["max"]>=.7 else 0)
        hot=any(w in n.lower() for n in notes for w in HOT)
        c.update(notes=notes, score=score, strong=bool(notes) and ((c["n"]>=minhits and c["max"]>=0.5) or hot), hot=hot); out.append(c)
    # sound hits with no body cluster nearby
    alone=[s for s in sounds if not any(s["end"]>=c["start"]-near and s["start"]<=c["end"]+near for c in cl)]
    return sorted(out,key=lambda c:-c["score"]), alone
if __name__=="__main__":
    a=sys.argv; sm=json.load(open(a[1]))["samples"]; so=json.load(open(a[2]))["scenes"]
    r,alone=combine(sm,so,*(float(v) for v in a[3:6]))
    print("STRONG (picture + sound agree):")
    for c in sorted([c for c in r if c["strong"]],key=lambda c:c["start"]): print("  %s-%s  body max %.2f  n=%d  sound: %s"%(hm(c["start"]),hm(c["end"]),c["max"],c["n"],"; ".join(sorted(set(c["notes"])))))
    print("PICTURE ONLY with 3+ hits (check by eye):")
    for c in sorted([c for c in r if not c["strong"] and c["n"]>=3],key=lambda c:c["start"]): print("  %s-%s  body max %.2f  n=%d"%(hm(c["start"]),hm(c["end"]),c["max"],c["n"]))
    print("SOUND ONLY:", ", ".join("%s %s"%(hm(s["start"]),s["note"]) for s in alone))
