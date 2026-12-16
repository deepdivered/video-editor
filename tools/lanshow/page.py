"""Gallery page builder (ported from the approved make_gallery.py).

build(frames, question, render_button) -> one self-contained index.html string.
Each frame: {"file": "f487.7.jpg" | None, "t": float, "label": "8:07.7", "group": str}.
file None = hidden tile; its optional "hidden" text says why (default "hidden: could not blur safely"). The page POSTs to ./answer:
{"question", "render": bool, "frames": [{"t", "choice": "keep"|"skip"|null, "note", "dots": [{"x","y","text"}]}]}.
"""
import json

# Placeholders (__F__, __Q__, __R__, __RENDER__) are swapped in, so no %-escaping is needed.
_TEMPLATE = r"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<style>body{-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent;margin:0;background:#000;color:#eee;font:16px sans-serif;text-align:center}
img{max-width:100vw;max-height:70vh;display:block;margin:0 auto;cursor:crosshair}.dot{position:absolute;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;background:#f0f;border:2px solid #fff;color:#fff;font:bold 13px/22px sans-serif;text-align:center;cursor:pointer}.dt{position:absolute;margin:12px 0 0 -11px;background:rgba(0,0,0,.75);color:#fff;font-size:13px;padding:1px 5px;border-radius:4px;white-space:nowrap;pointer-events:none}
label{margin:4px 12px;display:inline-flex;flex-direction:column;align-items:center;vertical-align:middle;font-size:15px}input[type=checkbox]{transform:scale(1.4);margin:4px 0 6px}
button{font-size:20px;margin:4px 10px;padding:5px 14px}
#hid{display:none;width:min(90vw,640px);height:30vh;margin:0 auto;background:#444;color:#ddd;font-size:20px;line-height:30vh}
#q{padding:6px 10px;color:#ff0}#strip{margin:6px 0}#strip span{display:inline-block;width:14px;height:10px;margin:1px;cursor:pointer}
textarea{-webkit-user-select:text;user-select:text;width:90vw;max-width:700px;height:40px;font-size:15px}</style></head><body>
<div id=q></div><div id=n></div><div id=wrap style="position:relative;display:inline-block"><img id=i title="tap the picture to put a comment dot there"><div id=hid>hidden: could not blur safely</div><div id=dots></div></div>
<div id=strip></div>
<div><button onclick=go(-1)>&larr; Back</button>
<label><input type=checkbox id=ck onchange="pick(this.checked?'keep':null)"><span>Keep</span></label>
<label><input type=checkbox id=cs onchange="pick(this.checked?'skip':null)"><span>Skip</span></label>
<button onclick=go(1)>Next &rarr;</button></div>
<div><button onclick="setAll('keep')">Keep all</button><button onclick="setAll('skip')">Cut all</button></div>
<textarea id=note placeholder="Note for this frame (optional)" oninput="setNote(this.value)"></textarea><br>
<button onclick=send(false)>Send answer</button>__RENDER__<div id=st></div>
<script>
const $=id=>document.getElementById(id);
const q=$('q'),n=$('n'),i=$('i'),hid=$('hid'),dots=$('dots'),strip=$('strip'),ck=$('ck'),cs=$('cs'),note=$('note'),st=$('st');
const F=__F__, Q=__Q__; let k=0; const C={}, N={}, P={};
q.textContent=Q;
function draw(typing){const f=F[k];
 if(f.file){i.src=f.file;i.style.display='block';hid.style.display='none'}else{i.style.display='none';hid.textContent=f.hidden||'hidden: could not blur safely';hid.style.display='block'}
 n.textContent=(f.group?f.group+'  ':'')+(k+1)+' / '+F.length+'  '+f.label+(N[k]?'  (note)':'')+(P[k]?'  ('+P[k].length+' dot'+(P[k].length>1?'s':'')+')':'');
 if(!typing)note.value=N[k]||'';
 const D=P[k]||[];dots.innerHTML=f.file?D.map((d,j)=>'<div class=dot style="left:'+(d.x*100)+'%;top:'+(d.y*100)+'%" onclick="event.stopPropagation();editDot('+j+')">'+(j+1)+'</div><div class=dt style="left:'+(d.x*100)+'%;top:'+(d.y*100)+'%">'+esc(d.text)+'</div>').join(''):'';
 ck.checked=C[k]=='keep';cs.checked=C[k]=='skip';
 strip.innerHTML=F.map((g,j)=>'<span title="'+esc(g.label)+'" onclick="k='+j+';draw()" style="background:'+(C[j]=='keep'?'#2a6':C[j]=='skip'?'#a33':'#555')+(N[j]||P[j]?';border-bottom:3px solid #fff':'')+(j==k?';outline:2px solid #ff0':'')+'"></span>').join('')}
function go(d){k=Math.max(0,Math.min(F.length-1,k+d));draw()}
function pick(c){if(c)C[k]=c;else delete C[k];draw()}
function setAll(c){F.forEach((f,j)=>{if(c)C[j]=c;else delete C[j]});draw()}
function setNote(v){if(v)N[k]=v;else delete N[k];draw(1)}
function esc(t){return String(t).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function addDot(x,y,t){(P[k]=P[k]||[]).push({x:x,y:y,text:t});draw()}
i.onclick=e=>{const t=prompt('Comment for this spot:');if(!t)return;addDot(+(e.offsetX/i.clientWidth).toFixed(3),+(e.offsetY/i.clientHeight).toFixed(3),t)};
function editDot(j){const D=P[k];const t=prompt('Edit comment (clear it to remove the dot):',D[j].text);if(t===null)return;if(t)D[j].text=t;else D.splice(j,1);if(!D.length)delete P[k];draw()}
document.onkeydown=e=>{if(e.target&&e.target.tagName=='TEXTAREA')return;if(e.key=='ArrowRight')go(1);if(e.key=='ArrowLeft')go(-1)};
async function send(render){const a={question:Q,render:!!render,frames:F.map((f,j)=>({t:f.t,choice:C[j]||null,note:N[j]||'',dots:P[j]||[]}))};
 if(!render&&a.frames.every(f=>!f.choice&&!f.note&&!f.dots.length)){st.textContent='Nothing ticked yet: tick Keep/Skip or Keep all / Cut all first.';return}
 try{const r=await fetch('answer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(a)});
 let j={};try{j=await r.json()}catch(e){}
 st.textContent=!r.ok?'Could not send ('+r.status+')':j.late?'Already answered: this one was saved but not used.':'Sent. Thanks!'}catch(e){st.textContent='Could not send: '+e}}
draw();
</script></body></html>"""

_RENDER_BTN = '<button onclick=send(true)>Render</button>'


def _js(v):
    # JSON safe inside <script>: no raw "<" so "</script>" and "<!--" cannot appear.
    return json.dumps(v).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')


def build(frames, question, render_button):
    fs = [{"file": f.get("file"), "t": f["t"], "label": f["label"], "group": f.get("group", ""),
           "hidden": None if f.get("file") else f.get("hidden")} for f in frames]
    return (_TEMPLATE.replace('__RENDER__', _RENDER_BTN if render_button else '')
            .replace('__F__', _js(fs)).replace('__Q__', _js(question)))
