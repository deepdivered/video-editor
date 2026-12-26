"""Gallery page builder (ported from the approved make_gallery.py).

build(frames, question, render_button) -> one self-contained index.html string.
Each frame: {"file": "f487.7.jpg" | None, "raw": unblurred copy | None (Hold to remove blur), "t": float, "label": "8:07.7", "group": str, "scene": int}.
file None = hidden tile; its optional "hidden" text says why (default "hidden: could not blur safely").
The page shows one scene at a time ("Scene 2 of 7", Previous/Next scene buttons that send
nothing and keep unsent ticks); Back/Next, the strip, Keep all and Cut all work in that scene.
"Send this scene" POSTs to ./answer:
{"question", "scene": n, "render": bool, "frames": [that scene's {"t", "choice": "keep"|"skip"|null,
"note", "dots": [{"x","y","text"}]}]}, then moves to the next unsent scene; a sent scene shows
"Sent" with its controls disabled. With render_button, the last unsent scene also has
"Send & Render" (render: true). The send buttons are off while a send is on its way (a
double tap posts once). On load the page GETs answer-scene-<n>.json and answer.json: saved
scenes show "Sent" with their ticks, notes and dots, and it opens on the first unsent scene.
lanshow.serve joins the scenes into answer.json.

build_pick(cards, question, title, help) -> a "pick one" page (YouTube asks, kind "pick"): every card
{"id", "file" | None, "label"} has one "✅ Pick this" button (its id in data-id, one click listener); picking one un-picks the others; "Send my
pick" POSTs {"question", "pick": <card id>} to ./answer (no scene: lanshow.serve saves it as
answer.json, first wins; a later send becomes a late file). On load a saved answer.json shows as Sent.
No blur (these are not movie frames).
"""
import html
import json

# Placeholders (__F__, __Q__, __RB__, __RENDER__, __KEEP__, __SKIP__, __KALL__, __CALL__) are swapped in, so no %-escaping is needed.
_TEMPLATE = r"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<style>body{-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent;margin:0;background:#000;color:#eee;font:16px sans-serif;text-align:center}
img{max-width:100vw;max-height:70vh;display:block;margin:0 auto;cursor:crosshair}.dot{position:absolute;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;background:#f0f;border:2px solid #fff;color:#fff;font:bold 13px/22px sans-serif;text-align:center;cursor:pointer}.dt{position:absolute;margin:12px 0 0 -11px;background:rgba(0,0,0,.75);color:#fff;font-size:13px;padding:1px 5px;border-radius:4px;white-space:nowrap;pointer-events:none}
label{margin:4px 12px;display:inline-flex;flex-direction:column;align-items:center;vertical-align:middle;font-size:15px}input[type=checkbox]{transform:scale(1.4);margin:4px 0 6px}
button{-webkit-user-select:none;user-select:none;-webkit-touch-callout:none;-webkit-tap-highlight-color:transparent;font-size:20px;margin:4px 10px;padding:5px 14px}
#sh{white-space:nowrap}#sh button{font-size:15px;margin:4px 3px;padding:4px 8px}#sn{font-size:16px}#nv{white-space:nowrap;margin-bottom:34px}#nv button{font-size:15px;margin:4px 3px;padding:4px 8px}#nv label{margin:4px 6px}
#ub{font-size:15px;padding:4px 10px;-webkit-touch-callout:none;touch-action:none}
#hid{display:none;width:min(90vw,640px);height:30vh;margin:0 auto;background:#444;color:#ddd;font-size:20px;line-height:30vh}
#tt{font-size:22px;font-weight:bold;color:#0ff;padding:8px 10px 0}#hl{padding:2px 10px;color:#ddd;font-size:15px;max-width:700px;margin:0 auto}#q{padding:6px 10px;color:#ff0}#strip{margin:6px 0}#strip span{display:inline-block;width:14px;height:10px;margin:1px;cursor:pointer}
textarea{-webkit-user-select:text;user-select:text;width:90vw;max-width:700px;height:40px;font-size:15px}</style></head><body>
<div id=tt>__TT__</div><div id=hl>__HL__</div><div id=q></div><div id=sh><button id=ps onclick=scene(-1)>&#9664; Previous scene</button><b id=sn></b><button id=ns onclick=scene(1)>Next scene &#9654;</button></div><div id=n></div><div id=wrap style="position:relative;display:inline-block"><img id=i title="tap the picture to put a comment dot there"><div id=hid>hidden: could not blur safely</div><div id=dots></div></div>
<div><button id=ub>Hold to remove blur</button></div><div id=strip></div>
<div id=nv><button onclick=go(-1)>&larr; Back</button>
<label><input type=checkbox id=ck onchange="pick(this.checked?'keep':null)"><span>__KEEP__</span></label>
<label><input type=checkbox id=cs onchange="pick(this.checked?'skip':null)"><span>__SKIP__</span></label>
<button onclick=go(1)>Next &rarr;</button></div>
<div><button id=ka onclick="setAll('keep')">__KALL__</button><button id=ca onclick="setAll('skip')">__CALL__</button></div>
<textarea id=note placeholder="Note for this frame (optional)" oninput="setNote(this.value)"></textarea><br>
<button id=sb onclick=send(false)>Send this scene</button>__RENDER__<div id=st></div>
<script>
const $=id=>document.getElementById(id);
const ub=$('ub'),q=$('q'),n=$('n'),i=$('i'),hid=$('hid'),dots=$('dots'),strip=$('strip'),ck=$('ck'),cs=$('cs'),note=$('note'),st=$('st'),sn=$('sn');
const F=__F__, Q=__Q__, RB=__RB__; const C={}, N={}, P={}, SENT={}; let PENDING=false, ALL=false;
const S=[...new Set(F.map(f=>f.scene||1))].sort((a,b)=>a-b);
let si=0, k=0;
q.textContent=Q;
function cur(){return F.map((f,j)=>j).filter(j=>(F[j].scene||1)==S[si])}
function unsent(){return S.filter(s=>!SENT[s])}
function draw(typing){const L=cur(),p=Math.max(0,L.indexOf(k)),f=F[k],sc=S[si],done=!!SENT[sc];
 sn.textContent=' Scene '+(si+1)+' of '+S.length+(done?'  Sent':'')+' ';
 $('ps').disabled=si==0;$('ns').disabled=si==S.length-1;
 if(f.file){i.src=f.file;i.style.display='block';hid.style.display='none'}else{i.style.display='none';hid.textContent=f.hidden||'hidden: could not blur safely';hid.style.display='block'}
 ub.style.display=f.raw?'':'none';
 n.textContent=(f.group?f.group+'  ':'')+(p+1)+' / '+L.length+'  '+f.label+(N[k]?'  (note)':'')+(P[k]?'  ('+P[k].length+' dot'+(P[k].length>1?'s':'')+')':'');
 if(!typing)note.value=N[k]||'';
 const D=P[k]||[];dots.innerHTML=f.file?D.map((d,j)=>'<div class=dot style="left:'+(d.x*100)+'%;top:'+(d.y*100)+'%" onclick="event.stopPropagation();editDot('+j+')">'+(j+1)+'</div><div class=dt style="left:'+(d.x*100)+'%;top:'+(d.y*100)+'%">'+esc(d.text)+'</div>').join(''):'';
 ck.checked=C[k]=='keep';cs.checked=C[k]=='skip';
 ['ck','cs','note','ka','ca'].forEach(id=>{const b=$(id);if(b)b.disabled=done});
 ['sb','sr'].forEach(id=>{const b=$(id);if(b)b.disabled=done||PENDING});
 const U=unsent(),sr=$('sr');if(sr)sr.style.display=RB&&!done&&U.length==1&&U[0]==sc?'':'none';
 strip.innerHTML=L.map(j=>'<span title="'+esc(F[j].label)+'" onclick="k='+j+';draw()" style="background:'+(C[j]=='keep'?'#2a6':C[j]=='skip'?'#a33':'#555')+(N[j]||P[j]?';border-bottom:3px solid #fff':'')+(j==k?';outline:2px solid #ff0':'')+'"></span>').join('')}
function peek(on){const f=F[k];if(!f.raw)return;if(!on)return draw();i.src=f.raw;i.style.display='block';hid.style.display='none';dots.innerHTML=''}
ub.onpointerdown=e=>{e.preventDefault();peek(true)};ub.onpointerup=ub.onpointerleave=ub.onpointercancel=()=>peek(false);ub.oncontextmenu=e=>e.preventDefault();
function show(x){si=x;k=cur()[0];draw()}
function scene(d){const x=si+d;if(x>=0&&x<S.length)show(x)}
function go(d){const L=cur();k=L[Math.max(0,Math.min(L.length-1,L.indexOf(k)+d))];draw()}
function pick(c){if(SENT[S[si]])return;if(c)C[k]=c;else delete C[k];draw()}
function setAll(c){if(SENT[S[si]])return;cur().forEach(j=>{if(c)C[j]=c;else delete C[j]});draw()}
function setNote(v){if(SENT[S[si]])return;if(v)N[k]=v;else delete N[k];draw(1)}
function esc(t){return String(t).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function addDot(x,y,t){if(SENT[S[si]])return;(P[k]=P[k]||[]).push({x:x,y:y,text:t});draw()}
i.onclick=e=>{if(SENT[S[si]])return;const t=prompt('Comment for this spot:');if(!t)return;addDot(+(e.offsetX/i.clientWidth).toFixed(3),+(e.offsetY/i.clientHeight).toFixed(3),t)};
function editDot(j){if(SENT[S[si]])return;const D=P[k];const t=prompt('Edit comment (clear it to remove the dot):',D[j].text);if(t===null)return;if(t)D[j].text=t;else D.splice(j,1);if(!D.length)delete P[k];draw()}
document.onkeydown=e=>{if(e.target&&e.target.tagName=='TEXTAREA')return;if(e.key=='ArrowRight')go(1);if(e.key=='ArrowLeft')go(-1)};
function lock(v){PENDING=v;['sb','sr'].forEach(id=>{const b=$(id);if(b)b.disabled=v||!!SENT[S[si]]})}
async function send(render){const sc=S[si];if(SENT[sc]||PENDING)return;
 const a={question:Q,scene:sc,render:!!render,frames:cur().map(j=>({t:F[j].t,choice:C[j]||null,note:N[j]||'',dots:P[j]||[]}))};
 if(!render&&a.frames.every(f=>!f.choice&&!f.note&&!f.dots.length)){st.textContent='Nothing ticked yet: tick __KEEP__/__SKIP__ or __KALL__ / __CALL__ first.';return}
 lock(true);   // no second post from a double tap
 try{const r=await fetch('answer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(a)});
 let j={};try{j=await r.json()}catch(e){}
 if(!r.ok){lock(false);st.textContent='Could not send ('+r.status+')';return}
 SENT[sc]=true;PENDING=false;const U=unsent();
 st.textContent=j.late?'Already answered: this scene was saved but not used.':U.length?'Scene '+(si+1)+' sent.':'All scenes sent. Thanks!';
 if(U.length){const nx=S.findIndex((s,x)=>x>si&&!SENT[s]);show(nx>=0?nx:S.indexOf(U[0]))}else draw()}catch(e){lock(false);st.textContent='Could not send: '+e}}
async function get(name){try{const r=await fetch(name,{cache:'no-store'});return r.ok?await r.json():null}catch(e){return null}}
function restore(a){const L=F.map((f,j)=>j).filter(j=>(F[j].scene||1)==a.scene);
 (a.frames||[]).forEach(r=>{const j=L.find(j=>Math.abs(F[j].t-r.t)<1e-6);if(j===undefined)return;
  if(r.choice=='keep'||r.choice=='skip')C[j]=r.choice;if(r.note)N[j]=r.note;if(r.dots&&r.dots.length)P[j]=r.dots})}
async function init(){   // what the server already has: sent scenes, or the whole answer
 const got=await Promise.all(S.map(s=>get('answer-scene-'+s+'.json')));
 got.forEach((a,x)=>{if(a){a.scene=S[x];restore(a);SENT[S[x]]=true}});
 if(await get('answer.json')){ALL=true;S.forEach(s=>SENT[s]=true)}
 const U=unsent();
 if(ALL||!U.length){st.textContent='All scenes sent. Thanks!';draw()}
 else if(U.length<S.length)show(S.indexOf(U[0]))}
show(0);const READY=init();
</script></body></html>"""

_RENDER_BTN = '<button id=sr onclick=send(true)>Send &amp; Render</button>'


def _js(v):
    # JSON safe inside <script>: no raw "<" so "</script>" and "<!--" cannot appear.
    return json.dumps(v).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')


_LABELS = {False: ("Keep", "Skip", "Keep all", "Cut all"),
           True: ("Clean", "Not clean", "All clean", "None clean")}   # Ed: edge galleries


def build(frames, question, render_button, clean=False, title="", help=""):
    """clean=True (edge galleries): the boxes ask Clean / Not clean; Clean still means keep.
    title/help: what kind of check this is and what Ed is looking for, shown on top (Ed 12-17)."""
    fs = [{"file": f.get("file"), "raw": f.get("raw"), "t": f["t"], "label": f["label"], "group": f.get("group", ""),
           "scene": f.get("scene") if isinstance(f.get("scene"), int) else 1,
           "hidden": None if f.get("file") else f.get("hidden")} for f in frames]
    k, sk, ka, ca = _LABELS[clean is True]
    return (_TEMPLATE.replace('__KEEP__', k).replace('__SKIP__', sk).replace('__KALL__', ka)
            .replace('__CALL__', ca).replace('__RENDER__', _RENDER_BTN if render_button else '')
            .replace('__RB__', 'true' if render_button else 'false')
            .replace('__TT__', html.escape(title or '')).replace('__HL__', html.escape(help or ''))
            .replace('__F__', _js(fs)).replace('__Q__', _js(question)))


_PICK_TEMPLATE = r"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<style>body{margin:0;background:#000;color:#eee;font:16px sans-serif;text-align:center;-webkit-tap-highlight-color:transparent}
#tt{font-size:22px;font-weight:bold;color:#0ff;padding:8px 10px 0}#hl{padding:2px 10px;color:#ddd;font-size:15px;max-width:700px;margin:0 auto}#q{padding:6px 10px;color:#ff0;font-size:18px}
.card{display:inline-block;vertical-align:top;margin:8px;padding:6px;border:3px solid #333;border-radius:8px;width:min(92vw,480px)}.card.on{border-color:#2c6}
.card img{width:100%;display:block}.card .no{height:180px;line-height:180px;background:#444;color:#ddd}.card .lb{margin:4px 0;font-size:15px}
button{-webkit-user-select:none;user-select:none;-webkit-touch-callout:none;-webkit-tap-highlight-color:transparent;font-size:20px;margin:4px 10px;padding:6px 16px}#bar{position:sticky;bottom:0;background:#111;padding:6px 0}</style></head><body>
<div id=tt>__TT__</div><div id=hl>__HL__</div><div id=q></div><div id=cards></div>
<div id=bar><button id=sb onclick=send()>Send my pick</button><div id=st></div></div>
<script>
const $=id=>document.getElementById(id);
const K=__K__, Q=__Q__; let PICKED=null, SENT=false, PENDING=false;
$('q').textContent=Q;
function esc(t){return String(t).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function draw(){$('cards').innerHTML=K.map(c=>'<div id=k-'+esc(c.id)+' class="card'+(PICKED==c.id?' on':'')+'">'+
 (c.file?'<img loading=lazy src="'+esc(c.file)+'">':'<div class=no>no picture</div>')+'<div class=lb>'+esc(c.label)+'</div>'+
 '<button data-id="'+esc(c.id)+'"'+(SENT?' disabled':'')+'>'+(PICKED==c.id?'&#9989; Picked':'&#9989; Pick this')+'</button></div>').join('');
 $('sb').disabled=SENT||PENDING||PICKED===null}
function choose(id){if(SENT||PENDING)return;if(K.some(c=>c.id==id))PICKED=id;draw()}
$('cards').addEventListener('click',e=>{const b=e.target&&e.target.closest&&e.target.closest('button[data-id]');if(b)choose(b.dataset.id)});
async function send(){if(SENT||PENDING||PICKED===null)return;PENDING=true;draw();
 try{const r=await fetch('answer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:Q,pick:PICKED})});
 let j={};try{j=await r.json()}catch(e){}
 PENDING=false;if(!r.ok){$('st').textContent='Could not send ('+r.status+')';draw();return}
 SENT=true;$('st').textContent=j.late?'Already answered: this pick was saved but not used.':'Sent. Thanks!';draw()}
 catch(e){PENDING=false;$('st').textContent='Could not send: '+e;draw()}}
async function init(){try{const r=await fetch('answer.json',{cache:'no-store'});if(r.ok){const a=await r.json();
 if(a&&K.some(c=>c.id==a.pick))PICKED=a.pick;SENT=true;$('st').textContent='Sent.'}}catch(e){}draw()}
draw();const READY=init();
</script></body></html>"""


def build_pick(cards, question, title="", help=""):
    """A "pick one" page: one "Pick this" button per card {id, file, label}; Send posts {"pick": id}."""
    ks = [{"id": str(c["id"]), "file": c.get("file"), "label": str(c.get("label") or "")} for c in cards]
    return (_PICK_TEMPLATE.replace('__TT__', html.escape(title or '')).replace('__HL__', html.escape(help or ''))
            .replace('__K__', _js(ks)).replace('__Q__', _js(question)))
