import csv,subprocess,numpy as np,json
def shots(p,off):
    r=list(csv.reader(open(p)))[2:]
    return [(float(x[3])+off,float(x[6])+off) for x in r if len(x)>6]
def frame(v,t,crop):
    c=["ffmpeg","-v","error","-ss",str(t),"-i",v,"-frames:v","1","-vf",(crop+",")+"scale=32:14,format=gray","-f","rawvideo","-"]
    b=subprocess.run(c,capture_output=True).stdout
    if len(b)!=448: return None
    a=np.frombuffer(b,dtype=np.uint8).astype(float);a-=a.mean();s=a.std()
    return a/s if s>0 else None
O="/videos/in/Halloween (2007) [Bluray-1080p].mkv";F="/videos/in/Rob Zombie's Halloween - (The 1978 Cut).m4v"
os_=shots("/work/tools/sd/orig.csv",0);fs=shots("/work/tools/sd/fan.csv",0)
print(os_[:2],fs[:2],flush=True)
of=[(s,e,frame(O,(s+e)/2,"crop=iw:ih")) for s,e in os_]
ff=[(s,e,frame(F,(s+e)/2,"crop=1920:798")) for s,e in fs]
res=[]
for s,e,a in of:
    if a is None: continue
    best=(-1,None)
    for s2,e2,b in ff:
        if b is None: continue
        c=float(np.dot(a,b)/len(a))
        if c>best[0]: best=(c,(s2,e2))
    res.append({"o":[s,e],"fan":best[1],"corr":round(best[0],2)})
json.dump(res,open("/work/tools/sd/match.json","w"))
print("done",len(res))
