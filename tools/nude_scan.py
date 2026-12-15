# nude_scan.py: frame scan for exposed nudity with NudeNet. Report TIMES only (never view results).
# usage: python3 nude_scan.py video.mp4 out.json START-END[,START-END...] [step_frames=2] [thr=0.25]
import sys,json,time
sys.path.insert(0,'/work/tools/pylibs')
import cv2
from nudenet import NudeDetector
V,OUT,R=sys.argv[1],sys.argv[2],sys.argv[3]
step=int(sys.argv[4]) if len(sys.argv)>4 else 2
thr=float(sys.argv[5]) if len(sys.argv)>5 else 0.25
EXP={'FEMALE_BREAST_EXPOSED','FEMALE_GENITALIA_EXPOSED','MALE_GENITALIA_EXPOSED','BUTTOCKS_EXPOSED','ANUS_EXPOSED'}
det=NudeDetector()
cap=cv2.VideoCapture(V); fps=cap.get(cv2.CAP_PROP_FPS) or 23.976
res=[]; t0=time.time(); n=0
for rg in R.split(','):
    a,b=[float(x) for x in rg.split('-')]
    cap.set(cv2.CAP_PROP_POS_MSEC,a*1000); i=0
    while True:
        ok,fr=cap.read()
        if not ok: break
        t=cap.get(cv2.CAP_PROP_POS_MSEC)/1000.0-1.0/fps
        if t>b: break
        if i%step==0:
            d=[x for x in det.detect(fr) if x['class'] in EXP and x['score']>=thr]
            if d: res.append({'t':round(t,3),'d':[{'c':x['class'],'s':round(x['score'],2),'b':[int(v) for v in x['box']]} for x in d]})
            n+=1
            if n%200==0:
                open(OUT+'.prog','w').write('%s t=%.1f frames=%d hits=%d el=%ds\n'%(rg,t,n,len(res),time.time()-t0))
        i+=1
json.dump({'video':V,'step':step,'thr':thr,'fps':fps,'hits':res},open(OUT,'w'))
open(OUT+'.prog','w').write('DONE frames=%d hits=%d el=%ds\n'%(n,len(res),time.time()-t0))
