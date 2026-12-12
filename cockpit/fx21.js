// fx21: easier layout - groups, search, favorites, steps, hints
(function(){
const root=document.getElementById('fxcard');if(!root)return;
const LS=k=>{try{return JSON.parse(localStorage.getItem(k)||'null')}catch(e){return null}};
const SV=(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}};
const el=(t,st,txt)=>{const x=document.createElement(t);if(st)x.style.cssText=st;if(txt!=null)x.textContent=txt;return x};
const NICE={'Timeline (build a video from clips)':'Timeline (pictures, clips, sounds)','Cut silence (auto-editor)':'Cut the quiet parts','Rough cut and Kdenlive file (MLT)':'Rough cut (and a file for Kdenlive)','Presets and quick preview':'Saved settings and quick preview','Skin scan (find possible nudity)':'Skin scan (finds possible nudity)','Animated title (Blender)':'Animated title','Fillers and long pauses':'Remove "um"s and long pauses','Cover, zoom or cut spots':'Cover, zoom or cut parts','Insert a picture or clip in a box':'Put a picture or clip in a box','Talk to Claude (voice mode and messages)':'Talk to Claude (voice and messages)'};
const GROUPS=[
['Look and style',['Transitions','On-screen text','Cover, zoom','Caption style','Subtitles','Animated title','Insert a picture','Green screen','Vertical version','Whole video']],
['Sound',['Background music','Sound clips','Music tracks','Cut the video sound','Audio dip','Music and sound finder','Voice-over']],
['Pictures, clips and slideshow',['Timeline (build','B-roll finder','Slideshow maker','Visual timeline']],
['Clean up and fixes',['Cut silence','Fillers','Swear words','Faces','Blur faces','Skin scan','Sound scan']],
['Send out',['Output format','Presets']],
['Claude, voice and other tools',['Ask Claude','Talk to Claude','Settings','Rough cut']]];
const grp=t=>{for(const [n,ks] of GROUPS)if(ks.some(k=>t.indexOf(k)===0||t.indexOf(k)>=0))return n;return 'More'};
const all=()=>[...root.children].filter(d=>d.tagName==='DETAILS');
window.FX21={root,LS,SV,el,NICE,GROUPS,grp,all};
})();
(function(){
const F=window.FX21;if(!F)return;const {root,LS,SV,el,NICE,GROUPS,grp,all}=F;
const stage=(window.FXI&&FXI.stageBox)||null;
let fav=LS('fx21_fav');if(Array.isArray(fav))fav=fav.map(k=>k.indexOf('Visual timeline')===0?'Timeline (build a video from clips)':k);if(!Array.isArray(fav))fav=['Timeline (build a video from clips)','B-roll finder (free pictures and clips)','Background music'];
all().forEach(d=>{const s=d.querySelector('summary');if(!s)return;d.dataset.k=s.textContent;const nice=NICE[s.textContent];if(nice)s.textContent=nice;
 const st=el('span','float:right;font-size:20px;line-height:1;padding:0 6px;cursor:pointer;color:#f5c542','☆');st.title='Pin to the top';st.className='fx21star';
 st.onclick=e=>{e.preventDefault();e.stopPropagation();const k=d.dataset.k,i=fav.indexOf(k);i<0?fav.push(k):fav.splice(i,1);SV('fx21_fav',fav);if(window.FXSYNC)FXSYNC.put({fav});layout()};s.append(st)});
const q=el('input','width:100%;box-sizing:border-box;margin:6px 0;padding:10px;font-size:15px;border-radius:8px;border:1px solid #555;background:#111;color:#eee');q.type='search';q.placeholder='Search tools (music, blur, text...)';
const hd=t=>el('div','margin:14px 0 4px;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:#9ab;font-weight:bold',t);
let heads=[];
function layout(){heads.forEach(x=>x.remove());heads=[];const D=all(),put=n=>root.insertBefore(n,stage&&stage.parentNode===root?stage:null);
 if(!q.parentNode)root.insertBefore(q,root.children[1]||null);
 const isF=d=>fav.includes(d.dataset.k),fl=D.filter(isF);
 if(fl.length){const h1=hd('★ Favorites');heads.push(h1);put(h1);fl.forEach(put)}
 [...GROUPS.map(g=>g[0]),'More'].forEach(n=>{const L=D.filter(d=>!isF(d)&&grp(d.dataset.k)===n);if(!L.length)return;const h2=hd(n);heads.push(h2);put(h2);L.forEach(put)});
 D.forEach(d=>{const st=d.querySelector('.fx21star');if(st)st.textContent=isF(d)?'★':'☆'});filter()}
function filter(){const v=q.value.trim().toLowerCase();all().forEach(d=>{d.style.display=!v||d.dataset.k.toLowerCase().includes(v)||(d.querySelector('summary').textContent.toLowerCase().includes(v))?'':'none'});heads.forEach(x=>x.style.display=v?'none':'')}
q.oninput=filter;layout();F.layout=layout;F.setFav=a=>{fav=a.slice();SV('fx21_fav',fav);layout()};F.getFav=()=>fav;
})();
(function(){
const F=window.FX21;if(!F)return;const {root,LS,SV,el}=F,$=id=>document.getElementById(id);
const go=(n)=>{if(n&&n.scrollIntoView)n.scrollIntoView({behavior:'smooth',block:'start'})};
const dk=p=>F.all().find(d=>d.dataset.k.indexOf(p)===0);
const hdr=document.querySelector('header')||document.body.firstElementChild;
const tb=el('button','margin-right:6px','📈 Timeline');tb.onclick=()=>{const d=dk('Timeline (build');if(d){d.open=true;d.dispatchEvent(new Event('toggle'));go(d)}};
if(hdr){const slot=hdr.querySelector('button');slot?slot.parentNode.insertBefore(tb,slot):hdr.append(tb)}
const steps=el('div','display:flex;gap:6px;margin:8px 0;flex-wrap:wrap');
[['1 Pick a video',()=>go($('files'))],['2 Edit',()=>go(root)],['3 Add sound',()=>{const d=dk('Background music');if(d){d.open=true;go(d)}}],['4 Go',()=>go($('go'))]].forEach(([t,f])=>{const b=el('button','flex:1;min-width:70px;font-size:13px;padding:8px 4px',t);b.onclick=f;steps.append(b)});
const main=document.querySelector('main');if(main)main.parentNode.insertBefore(steps,main);else document.body.prepend(steps);
const g=$('go');if(g){const hint=el('div','text-align:center;font-size:13px;color:#e8b04a;margin-top:6px','');g.after(hint);
 setInterval(()=>{hint.textContent=g.disabled&&!/Working|Rendering/.test(g.textContent)?'Pick a video first (tap one under Videos waiting). Then write its transcript.':''},1000)}
document.body.style.paddingBottom='110px';
const bar=[...document.body.children].find(x=>x.style&&x.style.zIndex==='9999');
if(bar){const chip=el('button','position:fixed;right:10px;bottom:10px;z-index:9999;font-size:22px;padding:8px 12px;border-radius:24px;display:none','💬');
 const cl=el('button','align-self:flex-start;padding:2px 8px','▾');cl.title='Hide';bar.prepend(cl);
 const set=h=>{bar.style.display=h?'none':'flex';chip.style.display=h?'block':'none';SV('fx21_bar',h)};
 cl.onclick=()=>set(true);chip.onclick=()=>set(false);document.body.append(chip);set(!!LS('fx21_bar'))}
})();
