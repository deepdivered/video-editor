# auto_blur.py: detector hits -> filtered events -> CSRT tracking between/around hits -> blurred preview.
# usage: auto_blur.py src.mp4 hits.json start dur out.mp4 [marks.json] [ext=12] [pad=0.5]
# marks.json (optional): Mark tool file; D marks (delete blur) drop events whose boxes lie under their dots.
import sys,json,subprocess
sys.path.insert(0,'/work/tools/pylibs_contrib'); sys.path.insert(1,'/work/tools/pylibs')
import cv2,numpy as np
import os; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from blur_rules import skip_own_tracking
src,hj,ss,dur,out=sys.argv[1],sys.argv[2],float(sys.argv[3]),float(sys.argv[4]),sys.argv[5]
mj=sys.argv[6] if len(sys.argv)>6 and sys.argv[6]!='-' else None
EXT=int(sys.argv[7]) if len(sys.argv)>7 else 12
PAD=float(sys.argv[8]) if len(sys.argv)>8 else 0.5
H=json.load(open(hj)); fps=H['fps']
S=0.5
f_lo,f_hi=round(ss*fps),round((ss+dur)*fps)
def iou(a,b):
    ax,ay,aw,ah=a; bx,by,bw,bh=b
    ix=max(0,min(ax+aw,bx+bw)-max(ax,bx)); iy=max(0,min(ay+ah,by+bh)-max(ay,by))
    i=ix*iy; return i/(aw*ah+bw*bh-i+1e-9)
hits=sorted((round(h['t']*fps),d['b'],d['s']) for h in H['hits'] for d in h['d'])
events=[]
for fi,b,s in hits:
    best=None
    for e in events:
        if fi-e['last']<=6 and iou(e['obs'][-1][1],b)>0.05: best=e
    if best is None:
        best={'obs':[],'last':fi}; events.append(best)
    best['obs'].append((fi,b,s)); best['last']=fi
kept=[];dropped=[]
for e in events:
    n=len(e['obs']); mx=max(o[2] for o in e['obs'])
    (kept if (n>=3 or mx>=0.5) else dropped).append(e)
MK=[];MD={}
if mj:
    try: MD=json.load(open(mj)); MK=MD.get('marks',[])
    except Exception as ex: print('marks read failed',ex)
dm=[m for m in MK if m.get('mode')=='D']
c0=cv2.VideoCapture(src); W0=int(c0.get(3)); H0=int(c0.get(4)); c0.release()
import math
manual={}  # drawn B shapes from the Mark tool: keyframes {t,id,x,y,w,h} (centre, fractions); each id is its own shape and glides between its keyframes
for m in MK:
    if m.get('mode')!='B': continue
    for idv in sorted({q.get('id',0) for q in m.get('pts',[]) if q.get('w')}):
        K=sorted([q for q in m.get('pts',[]) if q.get('w') and q.get('id',0)==idv],key=lambda q:q['t'])
        for fi in range(max(round(m['start']*fps),f_lo),min(round(m['end']*fps),f_hi)+1):
            t=fi/fps
            if t<=K[0]['t']: q=K[0]
            elif t>=K[-1]['t']: q=K[-1]
            else:
                i=max(j for j in range(len(K)-1) if K[j]['t']<=t); w=(t-K[i]['t'])/(K[i+1]['t']-K[i]['t'])
                q={k:K[i][k]*(1-w)+K[i+1][k]*w for k in 'xywh'}; q['a']=K[i].get('a',0)*(1-w)+K[i+1].get('a',0)*w
            manual.setdefault(fi,[]).append((int((q['x']-q['w']/2)*W0),int((q['y']-q['h']/2)*H0),int(q['w']*W0),int(q['h']*H0),m.get('shape','oval'),q.get('a',0),m.get('style') or None))
print('manual shape frames',len(manual),flush=True)
def dot_hits(e):
    for m in dm:
        for p in m.get('pts',[]):
            for fi,(x,y,w,h),s in e['obs']:
                if abs(fi/fps-p['t'])<0.8 and x-w*.2<=p['x']*W0<=x+w*1.2 and y-h*.2<=p['y']*H0<=y+h*1.2: return True
    return False
kept2=[e for e in kept if not dot_hits(e)]
if skip_own_tracking(MD): kept2=[]; print('auto blurs come from the marks file (imported); skipping own tracking',flush=True)
exports=[]
print('events',len(events),'kept',len(kept),'after D',len(kept2),'dropped weak',len(dropped))
cap=cv2.VideoCapture(src)
def load(fa,fb):
    cap.set(cv2.CAP_PROP_POS_MSEC,max(0,fa/fps-0.5)*1000)
    fr={}
    while True:
        ok,f=cap.read()
        if not ok: break
        fi=round((cap.get(cv2.CAP_PROP_POS_MSEC)/1000.0-1.0/fps)*fps)
        if fi>fb: break
        if fi>=fa: fr[fi]=cv2.resize(f,None,fx=S,fy=S,interpolation=cv2.INTER_AREA)
    return fr
def track(fr,order,box0):
    t=cv2.legacy.TrackerCSRT_create(); x,y,w,h=[v*S for v in box0]
    out={}; last=tuple(box0)
    if not order or order[0] not in fr: return out
    t.init(fr[order[0]],(x,y,max(w,8),max(h,8))); out[order[0]]=tuple(box0)
    for fi in order[1:]:
        if fi not in fr: break
        ok,bb=t.update(fr[fi])
        if ok:
            b=tuple(v/S for v in bb)
            if 0.4<b[2]/max(1,last[2])<2.5 and 0.4<b[3]/max(1,last[3])<2.5 and b[0]>-b[2]/2 and b[1]>-b[3]/2 and b[0]<W0 and b[1]<H0: last=b
        out[fi]=last
    return out
traj={}
summary=[]
for e in kept2:
    obs=e['obs']; f0,f1=obs[0][0],obs[-1][0]
    if f1<f_lo or f0>f_hi: continue
    a=max(f_lo,f0-EXT); b=min(f_hi,f1+EXT)
    fr=load(a,b)
    seeds={}
    for fi,bx,s in obs: seeds.setdefault(fi,[]).append(bx)
    seeds={fi:[int(sum(v)/len(v)) for v in zip(*bl)] for fi,bl in seeds.items()}
    sf=sorted(seeds); res={}
    for fi in sf: res[fi]=seeds[fi]
    for i in range(len(sf)-1):
        p,q=sf[i],sf[i+1]
        if q-p<=1: continue
        fw=track(fr,list(range(p,q+1)),seeds[p]); bw=track(fr,list(range(q,p-1,-1)),seeds[q])
        for fi in range(p+1,q):
            if fi in fw and fi in bw:
                w=(fi-p)/(q-p); res[fi]=[fw[fi][k]*(1-w)+bw[fi][k]*w for k in range(4)]
            elif fi in fw: res[fi]=list(fw[fi])
    aft=track(fr,list(range(f1,b+1)),seeds[f1]); bef=track(fr,list(range(f0,a-1,-1)),seeds[f0])
    for fi,bx in aft.items(): res.setdefault(fi,list(bx))
    for fi,bx in bef.items(): res.setdefault(fi,list(bx))
    for fi,bx in res.items(): traj.setdefault(fi,[]).append(bx)
    exports.append(dict(res))
    summary.append({'start':round(min(res)/fps,2),'end':round(max(res)/fps,2),'hits':len(obs),'max_score':round(max(o[2] for o in obs),2),'frames':len(res)})
    del fr
json.dump({'events':summary,'dropped_weak':[{'t':round(e['obs'][0][0]/fps,2),'hits':len(e['obs']),'score':round(max(o[2] for o in e['obs']),2)} for e in dropped]},open(out+'.events.json','w'),indent=1)
print('events kept',len(summary),flush=True)
# blur style from the Blur lab (Mark tool /lab), saved at /work/marks/blur_style.json
import os
ST={'effect':'mb','cell':28,'sigma':15,'darken':0,'pad':0.5,'feather':20,'shape':'rect'}
try: ST.update(json.load(open('/work/marks/blur_style.json')))
except Exception: pass
PAD=ST['pad']
print('style',ST,flush=True)
def style_blur(r,shape=None,rot=None,own=None):
    # own = a blur's own look from the Mark tool (Blur look > This blur); missing keys use the default ST
    S=dict(ST,**{k:v for k,v in (own or {}).items() if k in('effect','cell','sigma','darken','feather')})
    h,w=r.shape[:2]; k=S['effect']; o=r; shape=shape or S['shape']
    if k=='k': o=np.zeros_like(r)
    else:
        if k in('mb','m'):
            sm=cv2.resize(r,(max(1,int(w//S['cell'])),max(1,int(h//S['cell']))),interpolation=cv2.INTER_AREA)
            o=cv2.resize(sm,(w,h),interpolation=cv2.INTER_NEAREST)
        if k in('mb','b') and S['sigma']>0: o=cv2.GaussianBlur(o,(0,0),S['sigma'])
    if S['darken']>0: o=(o*(1-S['darken'])).astype(np.uint8)
    fe=int(S.get('feather',0)); m=np.zeros((h,w),np.uint8)
    if rot:
        Wd,Hd,ang,cxm,cym=rot; hw,hh=max(1,Wd/2-fe),max(1,Hd/2-fe)
        if shape=='oval': cv2.ellipse(m,(int(cxm),int(cym)),(int(hw),int(hh)),math.degrees(ang),0,360,255,-1)
        else:
            c_,s_=math.cos(ang),math.sin(ang)
            pts=np.array([[cxm+sx*hw*c_-sy*hh*s_,cym+sx*hw*s_+sy*hh*c_] for sx,sy in((-1,-1),(1,-1),(1,1),(-1,1))],np.int32)
            cv2.fillConvexPoly(m,pts,255)
    elif shape=='oval': cv2.ellipse(m,(w//2,h//2),(max(1,w//2-fe),max(1,h//2-fe)),0,0,360,255,-1)
    else: cv2.rectangle(m,(fe,fe),(max(fe+1,w-fe),max(fe+1,h-fe)),255,-1)
    if fe>0: m=cv2.GaussianBlur(m,(0,0),fe/2)
    a=(m.astype(np.float32)/255)[:,:,None]
    return (o*a+r*(1-a)).astype(np.uint8)
if os.environ.get('EXPORT_MARKS'):
    om=[]
    for res in exports:
        ks=sorted(res); keep=ks[::5]
        if ks[-1] not in keep: keep.append(ks[-1])
        pts=[]
        for fi in keep:
            x,y,w,h=res[fi]; pw,ph=w*(1+2*PAD),h*(1+2*PAD)
            pts.append({'t':round(fi/fps,3),'x':round((x+w/2)/W0,4),'y':round((y+h/2)/H0,4),'w':round(pw/W0,4),'h':round(ph/H0,4)})
        om.append({'mode':'B','start':pts[0]['t'],'end':pts[-1]['t'],'shape':ST['shape'],'auto':True,'pts':pts})
    json.dump({'marks':sorted(om,key=lambda m:m['start'])},open(os.environ['EXPORT_MARKS'],'w')); print('exported',len(om),flush=True)
    if os.environ.get('EXPORT_ONLY'): sys.exit(0)
cap=cv2.VideoCapture(src); cap.set(cv2.CAP_PROP_POS_MSEC,ss*1000)
Wo,Ho=1280,720
p=subprocess.Popen(['ffmpeg','-nostdin','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s','%dx%d'%(Wo,Ho),'-r',str(fps),'-i','-','-ss',str(ss),'-t',str(dur),'-i',src,'-map','0:v','-map','1:a','-c:v','libx264','-preset','veryfast','-crf','24','-c:a','aac','-b:a','96k','-shortest',out],stdin=subprocess.PIPE)
for k in range(int(dur*fps)):
    ok,f=cap.read()
    if not ok: break
    t=cap.get(cv2.CAP_PROP_POS_MSEC)/1000.0-1.0/fps; fi=round(t*fps)
    boxes=traj.get(fi,[])
    for x,y,w,h in boxes:
        px,py=int(w*PAD),int(h*PAD)
        x0,y0,x1,y1=int(max(0,x-px)),int(max(0,y-py)),int(min(W0,x+w+px)),int(min(H0,y+h+py))
        if x1-x0<4 or y1-y0<4: continue
        f[y0:y1,x0:x1]=style_blur(f[y0:y1,x0:x1])
    for x,y,w,h,shp,ang,own in manual.get(fi,[]):
        if abs(ang)>0.004:
            cxr,cyr=x+w/2,y+h/2; ca,sa=math.cos(ang),math.sin(ang)
            if shp=='oval': hx=math.hypot(w/2*ca,h/2*sa); hy=math.hypot(w/2*sa,h/2*ca)
            else: hx=abs(w/2*ca)+abs(h/2*sa); hy=abs(w/2*sa)+abs(h/2*ca)
            x0,y0,x1,y1=int(max(0,cxr-hx)),int(max(0,cyr-hy)),int(min(W0,cxr+hx)),int(min(H0,cyr+hy))
            if x1-x0>=4 and y1-y0>=4: f[y0:y1,x0:x1]=style_blur(f[y0:y1,x0:x1],shp,(w,h,ang,cxr-x0,cyr-y0),own)
            continue
        x0,y0,x1,y1=max(0,x),max(0,y),min(W0,x+w),min(H0,y+h)
        if x1-x0>=4 and y1-y0>=4: f[y0:y1,x0:x1]=style_blur(f[y0:y1,x0:x1],shp,None,own)
    if fi in manual: boxes=list(boxes)+[0]
    f=cv2.resize(f,(Wo,Ho))
    OFF=float(os.environ.get('CLOCK_OFF','0')); tt=t+OFF
    cv2.putText(f,"%d:%05.2f%s"%(tt//60,tt%60,"  B" if boxes else ""),(20,50),cv2.FONT_HERSHEY_SIMPLEX,1.3,(0,255,255),3)
    p.stdin.write(f.tobytes())
p.stdin.close(); p.wait(); print('done',k)
