import sys,json,time,glob
sys.path.insert(0,'/work')
import fx
cv2,np=fx._cv()
import onnxruntime as ort
def S(p): return ort.InferenceSession(p,providers=['CPUExecutionProvider'])
ims=[cv2.imread(f) for f in sorted(glob.glob('/tmp/fr/*.png'))]
R={}
def sm(o):
    e=np.exp(o-o.max()); return e/e.sum()
def nn(path,size):
    s=S(path); out=[]
    for im in ims:
        h,w=im.shape[:2]; m=max(h,w)
        pad=cv2.copyMakeBorder(im,0,m-h,0,m-w,cv2.BORDER_CONSTANT)
        b=cv2.dnn.blobFromImage(pad,1/255.0,(size,size),(0,0,0),swapRB=True,crop=False)
        o=np.transpose(np.squeeze(s.run(None,{s.get_inputs()[0].name:b})[0]))
        out.append(float(o[:,[6,7,8,10,18]].max()))
    return out
def cls(path,size,idx):
    s=S(path); n=s.get_inputs()[0].name; out=[]
    for im in ims:
        x=cv2.resize(im,(size,size))[:,:,::-1].astype(np.float32)/255.
        x=((x-.5)/.5).transpose(2,0,1)[None]
        out.append(float(sm(s.run(None,{n:x})[0][0])[idx]))
    return out
def mp():
    s=S('/models/cand/mpseg/m.onnx'); n=s.get_inputs()[0].name; B=[];F=[];X=[]
    for i,im in enumerate(ims):
        x=cv2.resize(im,(256,256))[:,:,::-1].astype(np.float32)[None]/255.
        a=s.run(None,{n:x})[0][0].argmax(-1)
        B.append(float((a==2).mean())); F.append(float((a==3).mean()))
        ys,xs=np.where(a==2)
        X.append([int(xs.min()),int(ys.min()),int(xs.max()),int(ys.max())] if len(xs)>50 else None)
        if i in (87,91,100,113,118,160):
            ov=cv2.resize(im,(256,256)).copy(); ov[a==2]=(0,0,255); ov[a==3]=(0,255,0)
            cv2.imwrite('/tmp/viz_mp_%d.jpg'%i,np.hstack([cv2.resize(im,(256,256)),ov]))
    return B,F,X
def sf():
    s=S('/models/seg/m.onnx'); n=s.get_inputs()[0].name; out=[]
    mean=np.array([.485,.456,.406],np.float32); std=np.array([.229,.224,.225],np.float32)
    for im in ims:
        x=(cv2.resize(im,(512,512))[:,:,::-1].astype(np.float32)/255.-mean)/std
        a=s.run(None,{n:x.transpose(2,0,1)[None]})[0][0].argmax(0)
        out.append([float(np.isin(a,[12,13,14,15]).mean()),float((a==11).mean()),float((a>0).mean())])
    return out
jobs=[('nn320',lambda:nn('/models/nn/nudenet/320n.onnx',320)),
 ('nn640',lambda:nn('/models/nn/nudenet/640m.onnx',640)),
 ('vit_adam384',lambda:cls('/models/nsfwcls/m.onnx',384,1)),
 ('vit_falcon224',lambda:cls('/models/cand/falcon/m.onnx',224,1)),
 ('mp_skin',mp),('segformer_limbs',sf),
 ('vit_large224',lambda:cls('/models/cand/vitl/m.onnx',224,0))]
for k,f in jobs:
    t=time.time()
    try: R[k]=f(); print(k,'ok %.0fs'%(time.time()-t),flush=True)
    except Exception as e: print(k,'ERR',str(e)[:200],flush=True)
    json.dump(R,open('/tmp/bench.json','w'))
print('DONE',flush=True)
