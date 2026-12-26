# Mark tool server: serves index.html, videos (with Range) from out/ and previews/, saves marks JSON to work/marks
import os,sys,json,math,re,shutil,urllib.parse
import projects
sys.path.insert(1,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import editorconf
from blur_rules import clean_style
# ruling P3: the approval list and reasons come from the job runner's own files (tools/jobrun), never a copy
from jobrun import approval, reasons
try: import yt_pages  # YouTube pre-run page routes; the movie mark tool never depends on tools/youtube
except Exception as _e:
    yt_pages=None; print('YouTube pages not loaded: %r'%(_e,),flush=True)
YT_GET=('/yt','/yt/script-template.txt','/yt-icon-192.png','/yt-icon-512.png'); YT_POST=('/api/yt/start','/api/yt/continue','/api/yt/retry','/api/yt/preset')
MAX_MARKS=16*1024*1024
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
W=os.environ.get('MARK_WORK',editorconf.WORK)
VID=os.environ.get('MARK_VIDEOS',editorconf.VIDEOS)
ROOTS={'out':VID+'/out','prev':W+'/zz_music/previews','in':VID+'/in'}
LIB=os.environ.get('MARK_LIBRARY',editorconf.VIDEOS+'/library')
MARKS=W+'/marks'; PROJ=W+'/projects'; HERE=os.path.dirname(os.path.abspath(__file__))
def readb(path):
    with open(path,'rb') as f: return f.read()
def index_page():
    # the page may be open on its own Tailscale name; gallery links are on the server's name
    return readb(HERE+'/index.html').replace(b'name="gallery-host" content=""',b'name="gallery-host" content="'+editorconf.HOST.encode()+b'"',1)
def real_in(path,*bases):
    r=os.path.realpath(path)
    return any(r.startswith(os.path.realpath(b)+os.sep) for b in bases)
def map_vid(p):
    # '/videos/x' -> VID/x; only if it resolves inside VID or W, else None
    if not isinstance(p,str) or not p.startswith('/videos/'): return None
    f=os.path.normpath(VID+p[len('/videos'):])
    return f if real_in(f,VID,W) else None
def trusted(h):
    # only the local Tailscale-serve proxy (connection arrives on 127.0.0.1) with a login header; never client-supplied forwarding headers
    try: local=h.connection.getsockname()[0]=='127.0.0.1'
    except Exception: return False
    return local and bool((h.headers.get('Tailscale-User-Login') or '').strip())
HOSTS=[h.strip().lower() for h in os.environ.get('MARK_HOSTS',','.join(editorconf.allowed_hosts(8797,'marker','youtube'))).split(',') if h.strip()]
def csrf_error(h):
    # trusted POSTs: refuse cross-site/rebinding requests; returns (code,msg) or None
    host=(h.headers.get('Host') or '').strip().lower()
    if host not in HOSTS: return 403,'bad host'
    sf=h.headers.get('Sec-Fetch-Site')
    if sf is not None and sf!='same-origin': return 403,'cross-site request refused'
    o=h.headers.get('Origin')
    if o is not None and o.strip().lower()!='https://'+host: return 403,'bad origin'
    if (h.headers.get('Content-Type') or '').split(';')[0].strip().lower()!='application/json': return 415,'json only'
    return None
def same_site_error(h):
    # mark/style saves (LAN may mark too): JSON only, refuse other sites; returns (code,msg) or None
    sf=h.headers.get('Sec-Fetch-Site')
    if sf is not None and sf not in('same-origin','none'): return 403,'cross-site request refused'
    o=h.headers.get('Origin'); host=(h.headers.get('Host') or '').strip().lower()
    if o is not None and o.strip().lower() not in('http://'+host,'https://'+host): return 403,'bad origin'
    if (h.headers.get('Content-Type') or '').split(';')[0].strip().lower()!='application/json': return 415,'json only'
    return None
EDITOR_API=os.environ.get('EDITOR_API','http://%s:8766'%editorconf.LAN_IP)
def _vinfo(name):
    # the editor container's ffprobe of /videos/in/<name> (this server runs as claude-ops: no docker, no ffprobe)
    import urllib.request
    with urllib.request.urlopen(EDITOR_API+'/api/vinfo?file='+urllib.parse.quote(name),timeout=4) as r: return json.loads(r.read())
_PROBES={}
def probe_movie(path):
    # host path of a movie in /videos/in -> {fps, vstart, start, duration} for approval_list (rulings P11/P18), cached
    # by size+mtime; None when the probe fails (the list then says length unknown). vinfo gives no stream starts: t0 0.
    try: st=os.stat(path)
    except OSError: return None
    key=(path,st.st_size,st.st_mtime)
    if key in _PROBES: return _PROBES[key]
    try: d=_vinfo(os.path.basename(path))
    except Exception: return None
    num=lambda v: v if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) else None
    dur=num(d.get('dur')) if isinstance(d,dict) else None
    if not dur or dur<=0: return None
    fps=d.get('fps') if isinstance(d.get('fps'),str) else num(d.get('fps'))
    out={'fps':fps,'vstart':num(d.get('vstart')),'start':num(d.get('start')),'duration':dur}
    _PROBES[key]=out
    return out
def guide_lines(items):
    # guide_items for the page: found_mark_id and a Needs line (category + time only); the guide's own text never leaves
    out=[]
    for g in items or []:
        if not isinstance(g,dict): continue
        t=g.get('t0') if isinstance(g.get('t0'),(int,float)) and not isinstance(g.get('t0'),bool) else None
        need=reasons.guide_need(g['category'],t) if g.get('category') in reasons.CATEGORY else 'Guide lists a scene (time unknown)'
        out.append({'found_mark_id':g.get('found_mark_id'),'need':need})
    return out
def last_render(P):
    rs=[r for r in P.get('renders') or [] if isinstance(r,dict) and isinstance(r.get('file'),str)]
    return os.path.basename(rs[-1]['file']) if rs else None
def stored_probe(src,f):
    # ruling P24: the draft step's probe (source.probe), used while the movie's size and mtime still match
    pr=src.get('probe')
    if not (f and isinstance(pr,dict)): return None
    try: st=os.stat(f)
    except OSError: return None
    if pr.get('size')!=st.st_size or pr.get('mtime')!=st.st_mtime: return None
    return {k:pr.get(k) for k in ('fps','vstart','start','duration')}
def public_project(P):
    # the project for the page: guide items as Needs lines only (no guide text to any address)
    o=dict(P); o['guide_items']=guide_lines(P.get('guide_items')); return o
def approval_view(P):
    # approval_list of the project with the probed movie as its source (P18)
    src=dict(P.get('source') or {}) if isinstance(P.get('source'),dict) else {}
    f=map_vid(src.get('file'))
    pr=stored_probe(src,f) or (probe_movie(f) if f else None)
    for k,v in (pr or {}).items():  # merged: a value vinfo lacks never clobbers one the source has
        if v is not None: src[k]=v
    a=approval.approval_list(dict(P,source=src))
    a['rev']=P.get('rev',0) if type(P.get('rev')) is int else 0
    return a
MOVIE_EXT=('.mp4','.mkv','.m4v')
def movies(d=None):
    d=d or VID+'/in/movies'
    try: return sorted(n for n in os.listdir(d) if n.lower().endswith(MOVIE_EXT) and os.path.isfile(os.path.join(d,n)))
    except OSError: return []
def proj_video(slug):
    try: P=projects.load(PROJ,slug)
    except (ValueError,OSError): return None
    ds=P.get('drafts') or []
    f=map_vid(ds[-1].get('file')) if ds and isinstance(ds[-1],dict) else None
    if not (f and os.path.isfile(f)): f=map_vid((P.get('source') or {}).get('file'))
    return f if f and os.path.isfile(f) else None
class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def send(self,code,body,ct='application/json',extra=None):
        self.send_response(code); self.send_header('Content-Type',ct); self.send_header('Content-Length',str(len(body)))
        for k,v in (extra or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(body)
    def send_file(self,f):
        size=os.path.getsize(f); a,b=0,size-1; code=200; hd={'Accept-Ranges':'bytes'}
        m=re.match(r'bytes=(\d*)-(\d*)',self.headers.get('Range',''))
        if m:
            if m.group(1)!='': a=int(m.group(1))
            if m.group(2)!='': b=min(int(m.group(2)),size-1)
            if m.group(1)=='' and m.group(2)!='': a=max(0,size-int(m.group(2))); b=size-1
            code=206; hd['Content-Range']='bytes %d-%d/%d'%(a,b,size)
        self.send_response(code); self.send_header('Content-Type','video/mp4'); self.send_header('Content-Length',str(b-a+1))
        for k,v in hd.items(): self.send_header(k,v)
        self.end_headers()
        try:
            with open(f,'rb') as fh:
                fh.seek(a); left=b-a+1
                while left>0:
                    c=fh.read(min(1<<20,left))
                    if not c: break
                    self.wfile.write(c); left-=len(c)
        except Exception: pass
    def do_GET(self):
        u=urllib.parse.urlparse(self.path); q=urllib.parse.parse_qs(u.query); p=urllib.parse.unquote(u.path)
        if yt_pages and p in yt_pages.APP_PATHS and yt_pages.app_host(self): return yt_pages.get(self,p,PROJ,LIB)
        if p in('/manifest.json','/sw.js','/icon-192.png','/icon-512.png','/review.js','/review-ui.js','/blurlook.js','/review.css'):
            ct={'json':'application/manifest+json','js':'application/javascript','png':'image/png','css':'text/css'}[p.rsplit('.',1)[1]]
            return self.send(200,readb(HERE+p),ct)
        if p=='/': return self.send(200,index_page(),'text/html; charset=utf-8')
        if p in YT_GET: return yt_pages.get(self,p,PROJ,LIB) if yt_pages else self.send(503,b'YouTube editor not installed','text/plain')
        if p=='/api/style':
            f=MARKS+'/blur_style.json'
            return self.send(200,readb(f) if os.path.exists(f) else b'{}')
        if p=='/api/auto':
            n=q.get('file',[''])[0]; k='K4' if 'K4' in n else 'K3' if 'K3' in n else ''
            f=MARKS+'/auto_'+k+'.json'
            return self.send(200,readb(f) if k and os.path.exists(f) else b'{"marks":[]}')
        if p=='/api/hit':
            try: t=float(q.get('t',['0'])[0])
            except ValueError: return self.send(400,b'{"error":"bad t"}')
            if not math.isfinite(t): return self.send(400,b'{"error":"bad t"}')
            best=None
            try:
                D=json.loads(readb(W+'/tools/nudescan/k4_low.json'))
                for h in D['hits']:
                    if best is None or abs(h['t']-t)<abs(best['t']-t): best=h
            except Exception: pass
            return self.send(200,json.dumps(best or {}).encode())
        if p=='/api/list':
            L=[{'id':'proj/'+x['slug'],'name':'\u2605 '+x['title'],'root':'proj','mb':0,'state':x['state']} for x in projects.list_projects(PROJ)]
            for r,d in ROOTS.items():
                if r=='in': continue
                try: names=sorted(os.listdir(d))
                except OSError: continue
                for n in names:
                    if not n.lower().endswith(('.mp4','.m4v')): continue
                    try: L.append({'id':r+'/'+n,'name':n,'root':r,'mb':round(os.path.getsize(d+'/'+n)/1e6,1)})
                    except OSError: pass
            return self.send(200,json.dumps(L).encode())
        if p=='/api/filters':
            return self.send(200,json.dumps({'profile':projects.load_profile(PROJ),'defaults':projects.defaults(),'music_folders':projects.music_folders(LIB),'movies':movies()}).encode())
        if p=='/api/project':
            try: return self.send(200,json.dumps(public_project(projects.load(PROJ,q.get('slug',[''])[0]))).encode())
            except (ValueError,OSError): return self.send(404,b'no')
        if p=='/api/approval':
            try: P=projects.load(PROJ,q.get('slug',[''])[0])
            except (ValueError,OSError): return self.send(404,b'no')
            return self.send(200,json.dumps(approval_view(P)).encode())
        if p=='/api/marks' and q.get('file',[''])[0].startswith('proj_'):
            slug=q['file'][0][5:]
            try: P=projects.load(PROJ,slug)
            except (ValueError,OSError): return self.send(404,b'no')
            o={k:P.get(k) for k in ('marks','rev','words','job','music_tools')}; o['file']='proj/'+slug
            o['job']=projects.job_view(PROJ,slug,P.get('job'))   # stale: true on a left-over busy state (M3)
            o['guide_items']=guide_lines(P.get('guide_items')); o['last_render']=last_render(P)
            if type(o['rev']) is not int: o['rev']=0
            return self.send(200,json.dumps(o).encode())
        if p=='/api/marks':
            f=MARKS+'/'+re.sub(r'[^A-Za-z0-9._ -]','_',q.get('file',[''])[0])+'.json'
            if not os.path.exists(f): return self.send(200,b'{"marks":[]}')
            with open(f,'rb') as fh: return self.send(200,fh.read())
        if p.startswith('/v/proj/'):
            f=proj_video(p[8:])
            if not f: return self.send(404,b'no')
            return self.send_file(f)
        if p.startswith('/v/'):
            r,_,n=p[3:].partition('/'); d=ROOTS.get(r); f=os.path.join(d,os.path.basename(n)) if d else ''
            if not d or not os.path.isfile(f): return self.send(404,b'no')
            return self.send_file(f)
        self.send(404,b'no')
    def body_json(self):
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<=n<=262144: return None
            return json.loads(self.rfile.read(n))
        except (ValueError,TypeError): return None
    def read_json(self,limit):
        # (0,obj) or (code,None): 400 bad length/JSON, 413 too big
        try: n=int(self.headers.get('Content-Length',''))
        except ValueError: return 400,None
        if n<0: return 400,None
        if n>limit: return 413,None
        try: return 0,json.loads(self.rfile.read(n))
        except ValueError: return 400,None
    def do_POST(self):
        u=urllib.parse.urlparse(self.path); q=urllib.parse.parse_qs(u.query)
        if u.path in('/api/filters','/api/job','/api/notes-job','/api/job-retry','/api/render','/api/gallery'):
            if not trusted(self): return self.send(403,json.dumps({'error':'Use the Tailscale address to start jobs'}).encode())
            e=csrf_error(self)
            if e: return self.send(e[0],json.dumps({'error':e[1]}).encode())
            return self.job_post(u.path,q)
        if u.path in YT_POST:  # starting work: the same Tailscale + same-site rules as Start job
            if not trusted(self): return self.send(403,json.dumps({'error':'Use the Tailscale address to start jobs'}).encode())
            e=csrf_error(self)
            if e: return self.send(e[0],json.dumps({'error':e[1]}).encode())
            if not yt_pages: return self.send(503,b'{"error":"YouTube editor not installed"}')
            return yt_pages.post(self,u.path,self.body_json(),PROJ,LIB)
        if u.path in('/api/style','/api/marks'):
            e=same_site_error(self)
            if e: return self.send(e[0],json.dumps({'error':e[1]}).encode())
        if u.path in('/api/style','/api/marks'):
            code,D=self.read_json(MAX_MARKS)
            if code: return self.send(code,b'{"error":"bad body"}')
        if u.path=='/api/style':
            if not isinstance(D,dict): return self.send(400,b'{"error":"bad body"}')
            projects._atomic_write(MARKS+'/blur_style.json',clean_style(D)); return self.send(200,b'{"ok":true}')
        if u.path=='/api/marks' and q.get('file',[''])[0].startswith('proj_'):
            try:
                marks=D['marks']; rev=D.get('rev')
                if not isinstance(D,dict) or not isinstance(marks,list): raise ValueError
            except (ValueError,KeyError,TypeError): return self.send(400,b'{"error":"bad body"}')
            if type(rev) is not int: return self.send(400,b'{"error":"rev required"}')
            try: new=projects.save_marks(PROJ,q['file'][0][5:],marks,rev)
            except projects.StaleRev as e: return self.send(409,json.dumps({'error':'stale','rev':e.rev}).encode())
            except (ValueError,OSError): return self.send(404,b'no')
            return self.send(200,json.dumps({'ok':True,'rev':new}).encode())
        if u.path=='/api/marks':
            if not isinstance(D,dict): return self.send(400,b'{"error":"bad body"}')
            f=MARKS+'/'+re.sub(r'[^A-Za-z0-9._ -]','_',q.get('file',[''])[0])+'.json'
            projects._atomic_write(f,D)
            return self.send(200,b'{"ok":true}')
        self.send(404,b'no')
def _profile_ok(prof,lib=None):
    prof=projects.validate_profile(prof)
    if prof['music']['folder'] not in projects.music_folders(lib or LIB): raise ValueError('unknown music folder')
    return prof
MODES=('normal','quick','lucky')
class QueueFailed(Exception): pass
def start_clean(root,movie,prof,mode):
    # /api/job after validation: save the profile, make the project, queue the clean request; a failed queue removes the project
    lucky=mode!='normal'; auto=mode=='lucky'  # old fields kept so an old runner still behaves
    projects.save_profile(root,prof)
    slug=projects.new_project(root,movie,prof)['slug']
    try: projects.queue_request(root,'clean',slug,{'movie':movie,'filters':prof,'mode':mode,'lucky':lucky,'auto_render':auto})
    except Exception:
        shutil.rmtree(root+'/'+slug,ignore_errors=True)
        raise QueueFailed()
    return slug
def _job_post(self,path,q):
    bad=lambda m: self.send(400,json.dumps({'error':m}).encode())
    D=self.body_json()
    if not isinstance(D,dict): return bad('bad body')
    try:
        if path=='/api/filters':
            projects.save_profile(PROJ,_profile_ok(D)); return self.send(200,b'{"ok":true}')
        if path=='/api/job':
            m=D.get('movie')
            if not isinstance(m,str) or m not in movies(): return bad('unknown movie')
            prof=_profile_ok(D.get('filters'))
            if 'mode' in D:
                mode=D['mode']
                if 'lucky' in D or 'auto_render' in D: return bad('send mode only')
                if type(mode) is not str or mode not in MODES: return bad('mode must be normal, quick or lucky')
            else:  # old clients: lucky + auto_render -> lucky, lucky alone -> quick, neither -> normal
                lucky=D.get('lucky',False); auto=D.get('auto_render',False)
                if type(lucky) is not bool or type(auto) is not bool: return bad('lucky and auto_render must be true or false')
                mode='lucky' if lucky and auto else 'quick' if lucky else 'normal'
            try: slug=start_clean(PROJ,m,prof,mode)
            except QueueFailed: return self.send(500,b'{"error":"could not queue job"}')
            return self.send(200,json.dumps({'ok':True,'slug':slug}).encode())
        slug=q.get('slug',[''])[0]; projects.load(PROJ,slug)
        if path=='/api/render':
            rev=D.get('rev')
            if type(rev) is not int: return bad('rev required')
            try: name=projects.queue_render(PROJ,slug,rev,approval.blockers)
            except projects.RenderRefused as e: return self.send(e.code,json.dumps(e.body).encode())
            return self.send(200,json.dumps({'ok':True,'slug':slug,'request':name}).encode())
        if path=='/api/gallery':
            # a review gallery of the cut edges (or one cut's); never a Render button (that is the Quick-check chain's)
            mark=q.get('mark',[None])[0]
            try: name=projects.queue_gallery(PROJ,slug,mark=mark or None,render_button=False)
            except projects.RenderRefused as e: return self.send(e.code,json.dumps(e.body).encode())
            return self.send(200,json.dumps({'ok':True,'slug':slug,'request':name}).encode())
        if path=='/api/job-retry':
            try: name=projects.retry_request(PROJ,slug)
            except projects.RetryRefused as e: return self.send(e.code,json.dumps({'error':str(e)}).encode())
            return self.send(200,json.dumps({'ok':True,'slug':slug,'request':name}).encode())
        try: snap=projects.queue_notes(PROJ,slug)   # check, snapshot and queue under one lock (M5)
        except projects.JobRefused as e: return self.send(e.code,json.dumps(e.body).encode())
        # rev, ids and marks: when its marks equal these (ids aside) the mark tool takes the ids and rev
        return self.send(200,json.dumps({'ok':True,'slug':slug,'rev':snap['rev'],'ids':snap['ids'],'marks':snap['marks']}).encode())
    except ValueError as e:
        return bad(str(e)) if path not in('/api/notes-job','/api/job-retry','/api/render','/api/gallery') else self.send(404,b'no')
    except OSError: return self.send(404,b'no')
H.job_post=_job_post
def make_server(host,port):
    return ThreadingHTTPServer((host,port),H)
if __name__=='__main__':
    import threading
    port=int(os.environ.get('MARK_PORT','8797'))
    loc=make_server('127.0.0.1',port); threading.Thread(target=loc.serve_forever,daemon=True).start()
    bind=os.environ.get('MARK_BIND',editorconf.LAN_IP)
    if bind=='127.0.0.1': threading.Event().wait()   # already listening there
    make_server(bind,port).serve_forever()
