/* Video Cockpit extras, batch 3: skin-tone scan with sliders and scene notes */
(function(){
const I=window.FXI;if(!I)return;
const {S,h,chk,rng,num,persist,root,stageBox}=I;
const d=h('details');d.append(h('summary',{textContent:'Skin scan (find possible nudity)'}));root.insertBefore(d,stageBox);
const R={thr:.18,min:2,pad:1,found:[],samples:null,step:1,faces:true,mode:'blur',notes:'',file:''};
const clear=()=>d.querySelectorAll('.fxbody').forEach(e=>e.remove());
const E=()=>{S.ext=S.ext||{};return S.ext};
const tm=s=>{const p=String(s).split(':').map(Number);return p.reduce((a,v)=>a*60+v,0)};
function parseNotes(txt){const out=[];const re=/(\d{1,2}(?::\d{2}){1,2})\s*(?:-|–|to|until)?\s*(\d{1,2}(?::\d{2}){1,2})?\s*[:\-–]?\s*(.*)/i;
  txt.split(/\n/).forEach(l=>{const m=re.exec(l.trim());if(!m)return;const a=tm(m[1]);let b=m[2]?tm(m[2]):a+3;if(b<=a)b=a+3;out.push({start:a,end:b,note:(m[3]||'').slice(0,40),src:'notes'})});return out}
function recompute(){const sm=R.samples;if(!sm)return;const ranges=[];let cur=null;sm.forEach(([t,r])=>{if(r>=R.thr){if(cur&&t-cur.end<=1.5+R.step)cur.end=t+R.step,cur.score=Math.max(cur.score,r);else{cur={start:t,end:t+R.step,score:r};ranges.push(cur)}}});
  R.found=ranges.filter(x=>x.end-x.start>=R.min).map(x=>({start:Math.max(0,+(x.start-R.pad).toFixed(1)),end:+(x.end+R.pad).toFixed(1),score:x.score,src:'scan'}))}
function build(){clear();const b=h('div',{className:'fxbody'});
  b.append(h('div',{className:'mut',textContent:'Checks one small picture every second or two for skin color, ignoring faces. It is a guide, not a promise: it can flag beaches, arms and wood, and miss things. Always look at what it finds.'}),
    chk('Ignore faces',R,'faces'),
    h('button',{className:'pri',textContent:'Scan this video',onclick:async()=>{if(!cur)return;R.file=cur;const m=$('gmsg');m.textContent='Scanning';const r=await api('/api/scan',{file:cur,step:R.step,faces:R.faces});if(r.error){m.textContent=r.error;return}
      poll(r.id,'gprog','gmsg',j=>{if(j.state==='done'){R.samples=j.samples;R.step=j.step;recompute();build()}})}}));
  if(R.samples){b.append(rng('How much skin counts (higher = fewer flags)',R,'thr',.05,.6,.01,.18),rng('Shortest scene to flag (sec)',R,'min',0,10,.5,2),rng('Extra seconds before and after',R,'pad',0,5,.5,1));
    const sl=b.querySelectorAll('input[type=range]');sl.forEach(x=>x.addEventListener('change',()=>{recompute();build()}));
    const mx=Math.max(.01,...R.samples.map(x=>x[1]));const cv=h('canvas',{width:300,height:40,style:'width:100%;height:40px;background:#111;border-radius:6px'});const g=cv.getContext('2d');const T=R.samples.length?R.samples[R.samples.length-1][0]+R.step:1;
    R.samples.forEach(([t,r])=>{g.fillStyle=r>=R.thr?'#e44':'#4a7';g.fillRect(t/T*300,40-r/mx*38,Math.max(1,R.step/T*300),r/mx*38)});b.append(cv)}
  b.append(h('div',{className:'mut',textContent:'Or paste scene notes with times, one per line, like  12:30-13:10 love scene  or  1:02:15 shower'}));
  const ta=h('textarea',{value:R.notes,rows:4,style:'width:100%',placeholder:'12:30-13:10 love scene'});ta.oninput=()=>{R.notes=ta.value};b.append(ta,h('button',{textContent:'Add the times from my notes',onclick:()=>{R.found=R.found.filter(x=>x.src!=='notes').concat(parseNotes(R.notes));build()}}));
  const all=R.found||[];
  if(R.samples||all.length)b.append(h('b',{textContent:all.length+' scene'+(all.length==1?'':'s')+' found'}));
  all.forEach((x,i)=>{const r=h('div',{className:'fxr'});r.append(h('span',{textContent:fmt(x.start)+' to '+fmt(x.end)+(x.note?'  '+x.note:'')+(x.score?'  ('+Math.round(x.score*100)+'% skin)':''),style:'flex:1'}),
    h('button',{textContent:'Look',onclick:()=>{const v=$('vid');v.currentTime=Math.max(0,x.start);v.play();setTimeout(()=>v.pause(),Math.min(8,x.end-x.start+.5)*1000)}}),h('button',{textContent:'X',onclick:()=>{R.found.splice(i,1);build()}}));b.append(r)});
  if(all.length){const ms=h('select');[['blur','Blur the whole picture'],['black','Cover with black'],['cut','Cut it out of the video']].forEach(([v,t])=>ms.append(h('option',{value:v,textContent:t})));ms.value=R.mode;ms.onchange=()=>{R.mode=ms.value};
    b.append(h('label',{className:'fxr'},h('span',{textContent:'What to do with them'}),ms),h('button',{className:'pri',textContent:'Add these as spots',onclick:()=>{all.forEach(x=>{const base={start:x.start,end:x.end,shape:'rect',pts:[[0,0],[1,1]],intensity:90,feather:null,opacity:100,track:false,nudges:[],image:'',zoom:{amount:1.6,cx:.5,cy:.5,ease:.6,improve:'low'},style:'smooth',darken:0};
      S.spots.push(R.mode==='cut'?Object.assign(base,{action:'cut'}):R.mode==='black'?Object.assign(base,{action:'blur',style:'black'}):Object.assign(base,{action:'blur'}))});persist();I.rebuildBase&&I.rebuildBase();R.found=[];build();$('gmsg').textContent='Spots added. Open Cover, zoom or cut spots to check them, then press Go.'}}))}
  d.append(b)}
d.ontoggle=()=>{if(d.open)build()};
})();
