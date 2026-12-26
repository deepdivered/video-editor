window.HLP=function(t){const w=document.createElement('div');w.className='qw';const b=document.createElement('button');b.type='button';b.className='qb';b.textContent='?';b.title='What is this?';const x=document.createElement('div');x.className='qt';x.textContent=t;b.onclick=e=>{e.preventDefault();e.stopPropagation();w.classList.toggle('open')};w.append(b,x);return w};
/* Hal Video extras: whole-video settings, transitions, on-screen text, cover/zoom/cut spots, swear words */
(function(){
const css=document.createElement('link');css.rel='stylesheet';css.href='/fx.css';document.head.append(css);
const S={texts:[],spots:[],swears:[],trans:{kind:'none',len:0.5},fx:{},sw:{mode:'bleep',list:null}};
const DEF_SW='fuck,fucking,fucked,fucker,motherfucker,shit,shitty,bullshit,bitch,bastard,asshole,damn,goddamn,dick,pussy,cunt,piss,crap';
let stage={img:null,mode:null,item:null,drag:null,t:0};
const h=(tag,props,...kids)=>{const e=document.createElement(tag);Object.assign(e,props||{});kids.flat().forEach(k=>e.append(k));return e};
const key=()=>'fx_'+(typeof cur==='undefined'||!cur?'':cur);
function persist(){try{localStorage.setItem(key(),JSON.stringify(S))}catch(e){}}
function load(){try{const j=JSON.parse(localStorage.getItem(key())||'null');if(j){S.texts=j.texts||[];S.spots=j.spots||[];S.swears=j.swears||[];S.trans=j.trans||{kind:'none',len:.5};S.fx=j.fx||{};S.sw=j.sw||S.sw;S.bmotion=j.bmotion;S.ext=j.ext||{};return}}catch(e){}
  S.texts=[];S.spots=[];S.swears=[];S.trans={kind:'none',len:.5};S.fx={};S.ext={}}
const now=()=>Math.round(($('vid').currentTime||0)*10)/10;
function num(label,obj,k,o={}){const i=h('input',{type:'number',value:obj[k]??o.def??0,step:o.step||1,min:o.min,max:o.max,style:'width:80px'});i.oninput=()=>{obj[k]=+i.value;persist()};return h('label',{className:'fxr'},h('span',{textContent:label}),i)}
function sel(label,obj,k,opts,cb){const s=h('select');opts.forEach(([v,t])=>s.append(h('option',{value:v,textContent:t})));s.value=obj[k]??opts[0][0];s.onchange=()=>{obj[k]=s.value;persist();cb&&cb()};return h('label',{className:'fxr'},h('span',{textContent:label}),s)}
function chk(label,obj,k,cb){const c=h('input',{type:'checkbox',checked:!!obj[k]});c.onchange=()=>{obj[k]=c.checked;persist();cb&&cb()};return h('label',{className:'fxr'},c,h('span',{textContent:label}))}
function rng(label,obj,k,min,max,step,def){const r=h('input',{type:'range',min,max,step,value:obj[k]??def});const v=h('small',{textContent:r.value});r.oninput=()=>{obj[k]=+r.value;v.textContent=r.value;persist()};return h('label',{className:'fxr'},h('span',{textContent:label}),r,v)}
function txt(label,obj,k,ph){const i=h('input',{type:'text',value:obj[k]||'',placeholder:ph||''});i.oninput=()=>{obj[k]=i.value;persist()};return h('label',{className:'fxr'},h('span',{textContent:label}),i)}
function col(label,obj,k,def){const i=h('input',{type:'color',value:obj[k]||def});i.oninput=()=>{obj[k]=i.value;persist()};return h('label',{className:'fxr'},h('span',{textContent:label}),i)}
function timef(label,obj,k){const i=h('input',{type:'number',value:obj[k]??0,step:.1,min:0,style:'width:80px'});i.oninput=()=>{obj[k]=+i.value;persist()};
  const b=h('button',{type:'button',textContent:'Use video time',onclick:()=>{obj[k]=now();i.value=obj[k];persist()}});return h('label',{className:'fxr'},h('span',{textContent:label}),i,b)}

/* ---- stage: a still frame you can tap or drag on ---- */
const stageBox=h('div',{className:'fxstage',style:'display:none'});
const stImg=h('img',{style:'width:100%;display:block'});const cv=h('canvas',{style:'position:absolute;left:0;top:0;width:100%;height:100%;touch-action:none'});
const stWrap=h('div',{style:'position:relative'},stImg,cv);
const stMsg=h('div',{className:'mut',style:'margin:4px 0'});
stageBox.append(stWrap,stMsg);
function frameUrl(t){return '/api/frame?file='+encodeURIComponent(cur)+'&t='+t+'&w=900&r='+Date.now()}
function showStage(t,mode,item,msg){stage.mode=mode;stage.item=item;stage.t=t;stageBox.style.display='block';stMsg.textContent=msg||'';stImg.onload=()=>{cv.width=stImg.clientWidth;cv.height=stImg.clientHeight;draw()};stImg.src=frameUrl(t);}
function pt(e){const r=cv.getBoundingClientRect();return [Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))]}
function draw(){const c=cv.getContext('2d');c.clearRect(0,0,cv.width,cv.height);const it=stage.item;if(!it||stage.preview)return;const W=cv.width,H=cv.height;
  c.lineWidth=2;c.strokeStyle='#4f8cff';c.fillStyle='#4f8cff44';
  if(stage.mode==='point'){const x=(it.x??.5)*W,y=(it.y??.5)*H;c.beginPath();c.arc(x,y,10,0,7);c.fill();c.stroke();return}
  if(stage.mode==='shape'&&it.pts){const p=quad(it);c.beginPath();
    if(it.shape==='oval'){const b=bbox(p);c.ellipse((b[0]+b[2])/2*W,(b[1]+b[3])/2*H,(b[2]-b[0])/2*W,(b[3]-b[1])/2*H,0,0,7)}else{p.forEach((q,i)=>i?c.lineTo(q[0]*W,q[1]*H):c.moveTo(q[0]*W,q[1]*H));c.closePath()}
    c.fill();c.stroke();if(it.shape==='quad'||it.shape==='rect'||it.shape==='oval'){p.forEach(q=>{c.beginPath();c.arc(q[0]*W,q[1]*H,9,0,7);c.fillStyle='#fff';c.fill();c.stroke()})}}
  if(stage.mode==='zoom'){c.beginPath();c.arc((it.zoom.cx)*W,(it.zoom.cy)*H,12,0,7);c.fillStyle='#e5534b88';c.fill();c.stroke()}}
const bbox=p=>[Math.min(...p.map(q=>q[0])),Math.min(...p.map(q=>q[1])),Math.max(...p.map(q=>q[0])),Math.max(...p.map(q=>q[1]))];
function quad(it){if(it.shape==='quad'&&it.pts.length===4)return it.pts;const [a,b]=it.pts;const x0=Math.min(a[0],b[0]),x1=Math.max(a[0],b[0]),y0=Math.min(a[1],b[1]),y1=Math.max(a[1],b[1]);return [[x0,y0],[x1,y0],[x1,y1],[x0,y1]]}
cv.onpointerdown=e=>{const it=stage.item;if(!it)return;cv.setPointerCapture(e.pointerId);const p=pt(e);
  if(stage.preview){return}
  if(stage.mode==='point'){it.x=p[0];it.y=p[1];it.pos='xy';persist();draw();stage.dirty&&stage.dirty();return}
  if(stage.mode==='pick'){const c=document.createElement('canvas');c.width=stImg.naturalWidth;c.height=stImg.naturalHeight;const x=c.getContext('2d');x.drawImage(stImg,0,0);const d=x.getImageData(Math.floor(p[0]*c.width),Math.floor(p[1]*c.height),1,1).data;it.color='#'+[d[0],d[1],d[2]].map(v=>v.toString(16).padStart(2,'0')).join('');persist();stage.dirty&&stage.dirty();return}
  if(stage.mode==='zoom'){it.zoom.cx=p[0];it.zoom.cy=p[1];persist();draw();return}
  if(stage.mode==='shape'){const q=quad(it);const W=cv.width,H=cv.height;let best=-1,bd=30*30;q.forEach((v,i)=>{const d=(v[0]*W-p[0]*W)**2+(v[1]*H-p[1]*H)**2;if(d<bd){bd=d;best=i}});
    if(best>=0){stage.drag={i:best,o:q[(best+2)%4].slice()}}
    else{stage.drag={new:true,o:p};it.pts=[p.slice(),p.slice()];if(it.shape==='quad'){it.pts=[[p[0],p[1]],[p[0],p[1]],[p[0],p[1]],[p[0],p[1]]]}}}};
cv.onpointermove=e=>{const d=stage.drag,it=stage.item;if(!d||!it)return;const p=pt(e);
  if(d.new){if(it.shape==='quad'){const o=d.o;it.pts=[[o[0],o[1]],[p[0],o[1]],[p[0],p[1]],[o[0],p[1]]]}else it.pts=[d.o,p]}
  else if(it.shape==='quad'){it.pts[d.i]=p}
  else{const o=d.o;it.pts=[o,p]}
  draw()};
cv.onpointerup=()=>{if(stage.drag){stage.drag=null;persist()}};

/* ---- sections ---- */
function section(title,open){const d=h('details',{open:!!open});d.append(h('summary',{textContent:title}));return d}
const root=h('div',{className:'card',id:'fxcard'},h('h2',{textContent:'Extras'}));
const secWhole=section('Whole video'),secTrans=section('Transitions'),secText=section('On-screen text'),secSpot=section('Cover, zoom or cut spots'),secSwear=section('Swear words');
root.append(secWhole,secTrans,secText,secSpot,secSwear,stageBox);

function buildWhole(){secWhole.querySelectorAll('.fxbody').forEach(e=>e.remove());const b=h('div',{className:'fxbody'});
  const o=S.fx;const on=(label,k,def,ctl)=>{const c=h('input',{type:'checkbox',checked:o[k]!==undefined&&o[k]!==false});const w=h('div',{className:'fxw'});const row=h('label',{className:'fxr'},c,h('span',{textContent:label}));w.append(row);
    let extra=null;if(ctl){extra=h('input',{type:'range',min:ctl[0],max:ctl[1],step:ctl[2],value:o[k]!==undefined&&o[k]!==false?o[k]:def});const v=h('small',{textContent:extra.value});extra.oninput=()=>{o[k]=+extra.value;v.textContent=extra.value;persist()};extra.style.display=c.checked?'':'none';v.style.display=extra.style.display;row.append(extra,v)}
    c.onchange=()=>{if(c.checked)o[k]=ctl?+extra.value:true;else delete o[k];if(extra){extra.style.display=c.checked?'':'none';row.lastChild.style.display=extra.style.display}persist()};b.append(w)};
  on('Even out loudness (intro, main, outro match)','loud');on('Clean up voice (hiss, hum, steady volume)','voice');on('Volume (dB)','vol',3,[-12,12,1]);
  on('Brightness','bri',0.05,[-0.3,0.3,0.01]);on('Contrast','con',1.1,[0.7,1.5,0.01]);on('Color strength','sat',1.1,[0,2,0.01]);
  on('Warmth (cool to warm)','warm',0.3,[-1,1,0.05]);on('Tint (magenta to green)','tint',0.1,[-1,1,0.05]);on('Auto-fix picture','auto');on('Light sharpen','sharp');on('Light noise clean-up','denoise');
  const lk=h('label',{className:'fxr'},h('span',{textContent:'One-click look'}));const ls=h('select');[['','None'],['natural','Natural'],['punchy','A bit punchier']].forEach(([v,t])=>ls.append(h('option',{value:v,textContent:t})));ls.value=o.look||'';ls.onchange=()=>{if(ls.value)o.look=ls.value;else delete o.look;persist()};lk.append(ls);b.append(lk);
  b.append(HLP('Each setting is its own switch. Only the ones you turn on are used.'));secWhole.append(b)}
function buildPics(){secTrans.querySelectorAll('.fxpic').forEach(e=>e.remove());const d=h('div',{className:'fxbody fxpic'});d.append(sel('Still pictures used as B-roll',S,'bmotion',[['zoom','Slow zoom in'],['still','Keep still'],['panleft','Pan left'],['panright','Pan right']]));secTrans.append(d)}
function buildTrans(){secTrans.querySelectorAll('.fxbody').forEach(e=>e.remove());const b=h('div',{className:'fxbody'});
  b.append(sel('Between cuts',S.trans,'kind',[['none','None (hard cut)'],['fade','Crossfade'],['dip','Dip to black'],['wipeleft','Wipe left'],['wiperight','Wipe right'],['wipeup','Wipe up'],['wipedown','Wipe down']]),num('Length (seconds)',S.trans,'len',{step:.1,min:.1,max:2,def:.5}));
  b.append(HLP('Used at every place you cut something out. Keep it short for a natural feel.'));secTrans.append(b)}

const POS=[['tl','Top left'],['tc','Top center'],['tr','Top right'],['ml','Middle left'],['mc','Middle center'],['mr','Middle right'],['bl','Bottom left'],['bc','Bottom center'],['br','Bottom right'],['xy','Where I tapped']];
const SIZES=[[0.035,'Small'],[0.05,'Medium'],[0.075,'Large'],[0.11,'Huge']];
function newText(){return {type:'text',text:'',items:'',pos:'bc',size:0.05,color:'#ffffff',opacity:1,box:false,boxcolor:'#000000',boxop:.5,start:now(),dur:4,fin:.4,fout:.4,reveal:'all',step:1,bullets:true,x:.5,y:.5}}
function buildText(){secText.querySelectorAll('.fxbody').forEach(e=>e.remove());const b=h('div',{className:'fxbody'});
  S.texts.forEach((t,i)=>{const d=h('div',{className:'fxitem'});
    d.append(h('b',{textContent:'Text '+(i+1)}),h('button',{textContent:'Remove',style:'float:right',onclick:()=>{S.texts.splice(i,1);persist();buildText()}}));
    d.append(sel('Type',t,'type',[['text','Text'],['list','List (one line per item)']],buildText));
    if(t.type==='list'){const ta=h('textarea',{rows:4,value:t.items,placeholder:'One feature per line',style:'width:100%'});ta.oninput=()=>{t.items=ta.value;persist()};d.append(ta);
      d.append(sel('Show',t,'reveal',[['all','All at once'],['one','One at a time']]),num('Seconds between items',t,'step',{step:.1,min:.2}),chk('Bullet dots',t,'bullets'))}
    else{const ta=h('textarea',{rows:2,value:t.text,placeholder:'Words on the screen',style:'width:100%'});ta.oninput=()=>{t.text=ta.value;persist()};d.append(ta)}
    d.append(sel('Spot',t,'pos',POS,()=>{if(t.pos==='xy')pickPoint(t)}),h('button',{textContent:'Tap the spot on a frame',onclick:()=>pickPoint(t)}));
    d.append(sel('Size',t,'size',SIZES.map(([v,l])=>[v,l])),col('Color',t,'color','#ffffff'),rng('See-through (low = faint)',t,'opacity',0.1,1,0.05,1),chk('Box behind the text',t,'box'),col('Box color',t,'boxcolor','#000000'),rng('Box see-through',t,'boxop',0.1,1,0.05,.5));
    d.append(timef('Starts at (sec)',t,'start'),num('Stays on screen (sec)',t,'dur',{step:.5,min:.5,def:4}),num('Fade in (sec)',t,'fin',{step:.1,min:0}),num('Fade out (sec)',t,'fout',{step:.1,min:0}));
    b.append(d)});
  b.append(h('button',{textContent:'+ Add text',onclick:()=>{S.texts.push(newText());persist();buildText()}}));secText.append(b);}
function pickPoint(t){if(!cur){return}stage.dirty=()=>buildText();showStage(t.start||now(),'point',t,'Tap where the text should sit. The center of the text goes there.')}

const STYLES=[['smooth','Smooth blur'],['box','Box blur'],['mosaic','Mosaic'],['frosted','Frosted (grain)'],['black','Black, soft edge'],['image','Picture / sticker']];
function newSpot(){const t=now();return {action:'blur',shape:'rect',style:'smooth',start:t,end:t+3,pts:[[.4,.4],[.6,.6]],intensity:60,feather:null,darken:0,opacity:100,track:false,nudges:[],image:'',zoom:{amount:1.6,cx:.5,cy:.5,ease:.6,improve:'low'}}}
function buildSpot(){secSpot.querySelectorAll('.fxbody').forEach(e=>e.remove());const b=h('div',{className:'fxbody'});
  S.spots.forEach((s,i)=>{const d=h('div',{className:'fxitem'});
    d.append(h('b',{textContent:'Spot '+(i+1)}),h('button',{textContent:'Remove',style:'float:right',onclick:()=>{S.spots.splice(i,1);persist();buildSpot()}}));
    d.append(sel('What to do',s,'action',[['blur','Blur or cover'],['zoom','Zoom and reframe'],['cut','Cut this part out']],buildSpot),timef('From (sec)',s,'start'),timef('To (sec)',s,'end'));
    if(s.action==='blur'){
      d.append(sel('Shape',s,'shape',[['rect','Box'],['oval','Oval'],['quad','Free corners']],()=>{if(s.shape==='quad')s.pts=quad(s);buildSpot()}),sel('Style',s,'style',STYLES,buildSpot));
      if(s.style==='image'){const ss=h('select');ss.append(h('option',{value:'',textContent:'Pick a picture'}));(lib.sticker||[]).forEach(n=>ss.append(h('option',{textContent:n})));ss.value=s.image||'';ss.onchange=()=>{s.image=ss.value;persist()};d.append(h('label',{className:'fxr'},h('span',{textContent:'Picture'}),ss),h('button',{textContent:'+ Add sticker picture',onclick:()=>{upKind='sticker';$('picker').accept='image/*';$('picker').click()}}))}
      else d.append(rng('Strength',s,'intensity',0,100,1,60));
      d.append(rng('Soft edge (low = auto)',s,'feather',0,100,1,0),rng('Darken',s,'darken',0,100,1,0),rng('See-through (100 = solid)',s,'opacity',10,100,1,100),chk('Follow the thing as it moves',s,'track'))}
    if(s.action==='zoom'){d.append(rng('Zoom amount',s.zoom,'amount',1.1,3,0.05,1.6),rng('Ease in and out (sec)',s.zoom,'ease',0.1,2,0.1,.6),sel('Improve zoomed picture',s.zoom,'improve',[['off','Off'],['low','Low'],['med','Medium'],['high','High']]),chk('Follow the area as it moves',s,'track'));
      d.append(h('button',{textContent:'Tap where the view should center',onclick:()=>showStage(s.start,'zoom',s,'Tap the center of the zoomed view. Moving it up pushes things at the top off screen.')}))}
    if(s.action!=='cut'){const row=h('div',{className:'fxr'});
      row.append(h('button',{textContent:'Show frame, set area',onclick:()=>{stage.preview=false;stage.dirty=null;showStage(s.start,s.action==='zoom'?'zoom':'shape',s,s.action==='zoom'?'Tap the center of the zoomed view.':'Drag on the picture to draw the area. Drag a white dot to reshape.')}}));
      const tr=h('input',{type:'range',min:s.start,max:s.end,step:.1,value:s.start,style:'flex:1'});const pv=h('button',{className:'pri',textContent:'Preview result',onclick:()=>previewSpot(s,+tr.value)});
      row.append(tr,pv);d.append(row);
      if(s.track){d.append(h('div',{className:'fxr'},...[['◀',-.01,0],['▶',.01,0],['▲',0,-.01],['▼',0,.01]].map(([l,dx,dy])=>h('button',{textContent:l,onclick:()=>{const t=+tr.value;s.nudges.push([t,dx,dy]);persist();previewSpot(s,t)}})),h('button',{textContent:'Clear nudges',onclick:()=>{s.nudges=[];persist()}})),HLP('If it drifts, scrub to the spot, press an arrow to push the cover back, then preview again.'))}}
    b.append(d)});
  b.append(h('button',{textContent:'+ Add a spot',onclick:()=>{if(!cur){return}S.spots.push(newSpot());persist();buildSpot()}}));secSpot.append(b)}
async function previewSpot(s,t){stMsg.textContent='Working…';try{const r=await fetch('/api/spot_preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({file:cur,t,spot:s})});if(!r.ok){const j=await r.json();throw new Error(j.error||'failed')}
  const u=URL.createObjectURL(await r.blob());stageBox.style.display='block';stage.preview=true;stage.item=null;stImg.onload=()=>draw();stImg.src=u;stMsg.textContent='This is exactly what the final video will show at '+t+' seconds. Tap "Show frame, set area" to edit again.'}catch(e){stMsg.textContent='Preview failed: '+e.message}}

/* ---- swear words ---- */
function stem(w){return w.toLowerCase().replace(/[^a-z']/g,'')}
function swList(){return (S.sw.list==null?DEF_SW:S.sw.list).split(/[,\n]/).map(x=>x.trim().toLowerCase()).filter(Boolean)}
function scan(){if(!data){return}const L=swList();const out=[];data.lines.forEach(l=>{(l.words||[]).forEach(w=>{const s=stem(w[2]);if(s&&L.some(x=>s===x||s===x+'s'||s===x+'ed'||s===x+'ing'||s===x+'er'))out.push({start:Math.max(0,w[0]-.03),end:w[1]+.05,word:w[2],mode:S.sw.mode,on:true})})});S.swears=out;persist();buildSwear()}
function buildSwear(){secSwear.querySelectorAll('.fxbody').forEach(e=>e.remove());const b=h('div',{className:'fxbody'});
  const ta=h('textarea',{rows:2,value:S.sw.list==null?DEF_SW:S.sw.list,style:'width:100%'});ta.oninput=()=>{S.sw.list=ta.value;persist()};
  b.append(h('div',{className:'mut',textContent:'Words to catch (edit freely):'}),ta,sel('Default for the whole video',S.sw,'mode',[['bleep','Bleep'],['mute','Silence'],['voice','Voice only (keeps music and effects, rough)']]),
    h('div',{className:'fxr'},h('button',{className:'pri',textContent:'Find them in the transcript',onclick:scan}),h('button',{textContent:'Use default on all',onclick:()=>{S.swears.forEach(x=>x.mode=S.sw.mode);persist();buildSwear()}})));
  if(data&&!(data.lines[0]&&data.lines[0].words))b.append(h('div',{className:'err',textContent:'This transcript has no word timing. Write the transcript again to get it.'}));
  S.swears.forEach((x,i)=>{const r=h('div',{className:'fxr'});const c=h('input',{type:'checkbox',checked:x.on!==false});c.onchange=()=>{x.on=c.checked;persist()};
    const m=h('select');[['bleep','Bleep'],['mute','Silence'],['voice','Voice only']].forEach(([v,t])=>m.append(h('option',{value:v,textContent:t})));m.value=x.mode;m.onchange=()=>{x.mode=m.value;persist()};
    r.append(c,h('span',{textContent:fmt(x.start)+'  '+x.word,style:'flex:1'}),m,h('button',{textContent:'Listen',onclick:()=>{const v=$('vid');v.currentTime=Math.max(0,x.start-.8);v.play();setTimeout(()=>v.pause(),(x.end-x.start+1.6)*1000)}}));b.append(r)});
  if(S.swears.length)b.append(h('div',{className:'mut',textContent:'Untick a hit that is not really a swear word. Listen plays the original sound; the bleep or silence is added when you press Go.'}));
  secSwear.append(b)}

/* ---- wiring ---- */
function buildAll(){buildWhole();buildTrans();buildPics();buildText();buildSpot();buildSwear()}
window.fxOpts=()=>{const o={texts:S.texts.filter(t=>(t.type==='list'?t.items.trim():t.text.trim())),spots:S.spots.map(s=>{const c=JSON.parse(JSON.stringify(s));if(c.feather===0)c.feather=null;return c}),trans:S.trans,fx:S.fx,broll_motion:S.bmotion||'zoom'};
  o.swears=S.swears.filter(x=>x.on!==false).map(x=>({start:x.start,end:x.end,mode:x.mode}));return o};
function mount(){const sec=document.querySelector('main section:last-child');sec.querySelector('.card').after(root)}
const _pick=window.pick;window.pick=async function(n){stage.item=null;stageBox.style.display='none';const r=await _pick(n);load();buildAll();return r};
const _rl=window.renderLines;if(_rl)window.renderLines=function(){const r=_rl.apply(this,arguments);try{buildSwear()}catch(e){}return r};
window.FXI={S,h,sel,chk,rng,num,timef,col,persist,showStage,stage,stMsg,stImg,stageBox,root,quad,draw,rebuildBase:buildAll};
mount();load();buildAll();
})();
