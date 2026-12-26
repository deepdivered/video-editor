#!/usr/bin/env python3
# Openverse free-media search (no key needed). Usage:
#   openverse.py search audio|images "query" [--license cc0,pdm] [--n 10]
#   openverse.py get audio|images ID [outfile]   (saves to /work/zz_media/)
# Default licenses cc0,pdm = public domain, no credit needed. Add by,by-sa etc. only if Ed agrees (credit required).
import sys,json,urllib.request,urllib.parse,os
API="https://api.openverse.org/v1/"
UA={"User-Agent":"video-editor-openverse/1.0"}
def call(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers=UA),timeout=40) as r:
        return json.load(r)
def main():
    a=sys.argv[1:]
    if len(a)<3: print(__doc__);return
    cmd,kind=a[0],a[1]
    if kind not in ("audio","images"): print("kind must be audio or images");return
    if cmd=="search":
        q=a[2];lic="cc0,pdm";n=10
        if "--license" in a: lic=a[a.index("--license")+1]
        if "--n" in a: n=int(a[a.index("--n")+1])
        u=API+kind+"/?"+urllib.parse.urlencode({"q":q,"license":lic,"page_size":n})
        d=call(u)
        print("found",d.get("result_count"),"showing",len(d["results"]))
        for r in d["results"]:
            print("%s | %s | by %s | %s | %ss | %s"%(r["id"],(r.get("title") or "")[:50],(r.get("creator") or "?")[:25],r.get("license"),(r.get("duration") or 0)//1000 if kind=="audio" else "-",r.get("foreign_landing_url")))
    elif cmd=="get":
        d=call(API+kind+"/"+a[2]+"/")
        url=d.get("url")
        ext=os.path.splitext(urllib.parse.urlparse(url).path)[1] or (".mp3" if kind=="audio" else ".jpg")
        out=a[3] if len(a)>3 else "/work/zz_media/openverse_%s%s"%(a[2][:8],ext)
        req=urllib.request.Request(url,headers=UA)
        with urllib.request.urlopen(req,timeout=120) as r,open(out,"wb") as f: f.write(r.read())
        print("saved",out,"| license",d.get("license"),d.get("license_version"),"| by",d.get("creator"),"|",d.get("foreign_landing_url"))
main()
