# blur_apply.py: tracked blur from nude_scan.py hits. usage: blur_apply.py src.mp4 hits.json start dur out.mp4 [carry=6] [pad=0.4] [clock=1]
import sys,json,subprocess
sys.path.insert(0,'/work/tools/pylibs')
import cv2,numpy as np
src,hj,ss,dur,out=sys.argv[1],sys.argv[2],float(sys.argv[3]),float(sys.argv[4]),sys.argv[5]
carry=int(sys.argv[6]) if len(sys.argv)>6 else 6
pad=float(sys.argv[7]) if len(sys.argv)>7 else 0.4
clock=int(sys.argv[8]) if len(sys.argv)>8 else 1
H=json.load(open(hj)); fps=H['fps']
hits={round(h['t']*fps):h['d'] for h in H['hits']}
cap=cv2.VideoCapture(src); cap.set(cv2.CAP_PROP_POS_MSEC,ss*1000)
W,Hh=1280,720
p=subprocess.Popen(['ffmpeg','-nostdin','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s','%dx%d'%(W,Hh),'-r',str(fps),'-i','-','-ss',str(ss),'-t',str(dur),'-i',src,'-map','0:v','-map','1:a','-c:v','libx264','-preset','veryfast','-crf','24','-c:a','aac','-b:a','96k','-shortest',out],stdin=subprocess.PIPE)
n=int(dur*fps)
for k in range(n):
    ok,f=cap.read()
    if not ok: break
    t=cap.get(cv2.CAP_PROP_POS_MSEC)/1000.0-1.0/fps
    fi=round(t*fps)
    boxes=[]
    for j in range(fi-carry,fi+carry+1):
        for d in hits.get(j,[]): boxes.append(d['b'])
    for x,y,w,h in boxes:
        px,py=int(w*pad),int(h*pad)
        x0,y0,x1,y1=max(0,x-px),max(0,y-py),min(1920,x+w+px),min(1080,y+h+py)
        if x1-x0<4 or y1-y0<4: continue
        r=f[y0:y1,x0:x1]
        sm=cv2.resize(r,(max(1,(x1-x0)//28),max(1,(y1-y0)//28)),interpolation=cv2.INTER_LINEAR)
        r=cv2.resize(sm,(x1-x0,y1-y0),interpolation=cv2.INTER_NEAREST)
        f[y0:y1,x0:x1]=cv2.GaussianBlur(r,(0,0),15)
    f=cv2.resize(f,(W,Hh))
    if clock: cv2.putText(f,"%d:%05.2f%s"%(t//60,t%60,"  B" if boxes else ""),(20,50),cv2.FONT_HERSHEY_SIMPLEX,1.3,(0,255,255),3)
    p.stdin.write(f.tobytes())
p.stdin.close(); p.wait(); print('done',k)
