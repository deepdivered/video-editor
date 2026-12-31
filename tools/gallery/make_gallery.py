"""make_gallery.py <gallery dir> "<question>"  - writes index.html for the f<seconds>.jpg frames in that dir.
Per-frame Keep/Skip, Keep all / Cut all, a note box and Send answer (POST ./answer -> answer.json)."""
import json, os, sys
d, q = sys.argv[1], sys.argv[2]
fs = sorted([f for f in os.listdir(d) if f.startswith('f') and f.endswith('.jpg')], key=lambda f: float(f[1:-4]))
html = """<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<style>body{-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent;margin:0;background:#000;color:#eee;font:16px sans-serif;text-align:center}
img{max-width:100vw;max-height:70vh;display:block;margin:0 auto;cursor:crosshair}.dot{position:absolute;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%%;background:#f0f;border:2px solid #fff;color:#fff;font:bold 13px/22px sans-serif;text-align:center;cursor:pointer}.dt{position:absolute;margin:12px 0 0 -11px;background:rgba(0,0,0,.75);color:#fff;font-size:13px;padding:1px 5px;border-radius:4px;white-space:nowrap;pointer-events:none}
label{margin:4px 12px;display:inline-flex;flex-direction:column;align-items:center;vertical-align:middle;font-size:15px}input[type=checkbox]{transform:scale(1.4);margin:4px 0 6px}
button{-webkit-user-select:none;user-select:none;-webkit-touch-callout:none;font-size:16px;margin:4px 10px;padding:5px 14px}
#q{padding:6px 10px;color:#ff0}#strip{margin:6px 0}#strip span{display:inline-block;width:14px;height:10px;margin:1px;cursor:pointer}
textarea{-webkit-user-select:text;user-select:text;width:90vw;max-width:700px;height:40px;font-size:15px}</style></head><body>
<div id=q></div><div id=n></div><div id=wrap style="position:relative;display:inline-block"><img id=i title="tap the picture to put a comment dot there"><div id=dots></div></div>
<div id=strip></div>
<div><button onclick=go(-1)>&larr; Back</button>
<label><input type=checkbox id=ck onchange="pick(this.checked?'keep':null)"><span>Keep</span></label>
<label><input type=checkbox id=cs onchange="pick(this.checked?'skip':null)">Skip</label>
<button onclick=go(1)>Next &rarr;</button></div>
<div><button onclick="setAll('keep')">Keep all</button><button onclick="setAll('skip')">Cut all</button></div>
<textarea id=note placeholder="Note for this frame (optional)" oninput="if(this.value)N[F[k]]=this.value;else delete N[F[k]];draw(1)"></textarea><br>
<button onclick=send() style="font-size:18px;padding:6px 22px">Send answer</button><div id=st></div>
<script>
const F=%s, Q=%s; let k=0; const C={}, N={}, P={};
q.textContent=Q;
function lab(f){const t=parseFloat(f.slice(1,-4));return Math.floor(t/60)+':'+(t%%60).toFixed(1).padStart(4,'0')}
function draw(typing){i.src=F[k];n.textContent=(k+1)+' / '+F.length+'  '+lab(F[k])+(N[F[k]]?'  (note)':'')+(P[F[k]]?'  ('+P[F[k]].length+' dot'+(P[F[k]].length>1?'s':'')+')':'');if(!typing)note.value=N[F[k]]||'';const D=P[F[k]]||[];dots.innerHTML=D.map((d,j)=>'<div class=dot style="left:'+(d.x*100)+'%%;top:'+(d.y*100)+'%%" onclick="event.stopPropagation();editDot('+j+')">'+(j+1)+'</div><div class=dt style="left:'+(d.x*100)+'%%;top:'+(d.y*100)+'%%">'+esc(d.text)+'</div>').join('');
 ck.checked=C[F[k]]=='keep';cs.checked=C[F[k]]=='skip';
 strip.innerHTML=F.map((f,j)=>'<span title="'+lab(f)+'" onclick="k='+j+';draw()" style="background:'+(C[f]=='keep'?'#2a6':C[f]=='skip'?'#a33':'#555')+(N[f]||P[f]?';border-bottom:3px solid #fff':'')+(j==k?';outline:2px solid #ff0':'')+'"></span>').join('')}
function go(d){k=Math.max(0,Math.min(F.length-1,k+d));draw()}
function pick(c){if(c)C[F[k]]=c;else delete C[F[k]];draw()}
function setAll(c){F.forEach(f=>{if(c)C[f]=c;else delete C[f]});draw()}
function esc(t){return t.replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
i.onclick=e=>{const t=prompt('Comment for this spot:');if(!t)return;(P[F[k]]=P[F[k]]||[]).push({x:+(e.offsetX/i.clientWidth).toFixed(3),y:+(e.offsetY/i.clientHeight).toFixed(3),text:t});draw()};
function editDot(j){const D=P[F[k]];const t=prompt('Edit comment (clear it to remove the dot):',D[j].text);if(t===null)return;if(t)D[j].text=t;else D.splice(j,1);if(!D.length)delete P[F[k]];draw()}
document.onkeydown=e=>{if(e.key=='ArrowRight')go(1);if(e.key=='ArrowLeft')go(-1)};
async function send(){const a={question:Q,frames:F.map(f=>({t:parseFloat(f.slice(1,-4)),choice:C[f]||null,note:N[f]||'',dots:P[f]||[]}))};
 if(a.frames.every(f=>!f.choice&&!f.note&&!f.dots.length)){st.textContent='Nothing ticked yet: tick Keep/Skip or Keep all / Cut all first.';return}
 try{const r=await fetch('answer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(a)});
 st.textContent=r.ok?'Sent. Thanks!':'Could not send ('+r.status+')'}catch(e){st.textContent='Could not send: '+e}}
draw();
</script></body></html>""" % (json.dumps(fs), json.dumps(q))
open(os.path.join(d, 'index.html'), 'w').write(html)
