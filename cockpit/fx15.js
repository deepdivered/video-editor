/* Video Cockpit: music and sound finder (free to use) + sound clips at set times */
(function(){
const I=window.FXI;if(!I)return;
const {h,S,rng,timef,persist,root,stageBox}=I;
const E=()=>{S.ext=S.ext||{};return S.ext};
const libs=k=>(typeof lib!=='undefined'&&lib[k])||[];
const sec=t=>{const d=h('details');d.append(h('summary',{textContent:t}));root.insertBefore(d,stageBox);return d};
const sF=sec('Music and sound finder (free to use)'),sX=sec('Sound clips at set times');
const clear=d=>d.querySelectorAll('.fxbody').forEach(e=>e.remove());
let mode='music',res=[],pick=new Set();
const q=h('input',{type:'text',placeholder:'e.g. calm piano, door slam, applause',style:'width:100%;font-size:16px'});
const md=h('select');[['music','Background music'],['sfx','Sound effects (short clips)']].forEach(([v,t])=>md.append(h('option',{value:v,textContent:t})));md.onchange=()=>{mode=md.value;moods()};
const msg=h('div',{className:'mut'}),list=h('div'),chips=h('div',{className:'fxr'});
function moods(){chips.innerHTML='';(mode==='music'?['calm','upbeat','cinematic','tense','happy','sad','acoustic guitar','electronic','piano','ambient']:['click','whoosh','door','applause','laugh','bell','beep','typing','explosion','rain']).forEach(w=>chips.append(h('button',{textContent:w,onclick:()=>{q.value=w;run()}})))}
async function run(){const t=q.value.trim();if(!t){msg.textContent='Type something to look for.';return}
 msg.textContent='Searching...';list.innerHTML='';pick.clear();
 try{const r=await api('/api/bsearch',{q:t,kind:'audio'});if(r.error){msg.textContent=r.error;return}res=r.results;
  msg.textContent=(res.length?res.length+' found. Tap play to listen, Select the ones you want, then Add.':'Nothing found. Try simpler words.')+' '+(r.note||'');draw()}catch(e){msg.textContent='Search failed: '+e}}
function draw(){list.innerHTML='';res.forEach((x,i)=>{const c=h('div',{className:'fxitem',style:'border-left:4px solid '+(pick.has(i)?'#4af':'transparent')});
 c.append(h('b',{textContent:x.title}),h('div',{className:'mut',textContent:x.license+(x.nc?' (NON-COMMERCIAL: not for monetized videos)':'')+(x.author?' - '+x.author:'')+(x.dur?' - '+Math.round(x.dur)+'s':'')+' - '+x.src}),
  h('audio',{controls:true,preload:'none',src:x.url,style:'width:100%'}),h('button',{textContent:pick.has(i)?'Selected (tap to undo)':'Select',onclick:()=>{pick.has(i)?pick.delete(i):pick.add(i);draw()}}),h('a',{href:x.page,target:'_blank',textContent:'  view source'}));list.append(c)})}
async function addSel(){if(!pick.size){msg.textContent='Select some first.';return}
 const L=[...pick].map(i=>res[i]);msg.textContent='Downloading '+L.length+'...';let ok=0,bad=[];
 for(const x of L){try{const r=await api('/api/bget',Object.assign({},x,{as:mode}));let s;for(let n=0;n<200;n++){await new Promise(z=>setTimeout(z,3000));s=await api('/api/bstat',{key:r.key});if(s.state!=='running')break}
  if(s&&s.state==='done'){ok++;try{(lib.music=lib.music||[]).push(s.file)}catch(e){}}else bad.push((s&&s.error)||'timed out')}catch(e){bad.push(String(e))}}
 pick.clear();draw();msg.textContent='Added '+ok+' of '+L.length+'. Find '+(mode==='sfx'?'them in Sound clips at set times':'them in Background music')+' (close and reopen that section).'+(bad.length?' Problems: '+bad.join('; '):'')}
q.onkeydown=e=>{if(e.key==='Enter')run()};
sF.append(h('div',{className:'fxbody'},h('div',{className:'mut',textContent:'Searches free-to-use music and sounds (Creative Commons, public domain and similar). Check the license shown. Credits are saved to library/broll_credits.txt.'}),md,chips,q,h('div',{className:'fxr'},h('button',{className:'pri',textContent:'Search',onclick:run}),h('button',{textContent:'Add selected',onclick:addSel})),msg,list));moods();
/* sound clips at set times */
function buildX(){clear(sX);const b=h('div',{className:'fxbody'});const L=E().sfx=E().sfx||[];
 b.append(h('div',{className:'mut',textContent:'Pick a short sound and the second it should play. Get sounds from the finder above.'}));
 L.forEach((x,i)=>{const d=h('div',{className:'fxitem'});const s=h('select');s.append(h('option',{value:'',textContent:'Choose a sound'}));libs('music').forEach(n=>s.append(h('option',{textContent:n})));s.value=x.file||'';s.onchange=()=>{x.file=s.value;persist()};
  d.append(h('b',{textContent:'Sound '+(i+1)}),h('button',{textContent:'Remove',style:'float:right',onclick:()=>{L.splice(i,1);persist();buildX()}}),h('label',{className:'fxr'},h('span',{textContent:'Sound'}),s),timef('Plays at (sec)',x,'start'),rng('Loudness (dB)',x,'vol',-20,12,1,0));b.append(d)});
 b.append(h('button',{textContent:'+ Add a sound at the playhead',onclick:()=>{if(typeof cur==='undefined'||!cur)return;L.push({file:'',start:Math.round((document.getElementById('vid').currentTime||0)*10)/10,vol:0,duck:false});persist();buildX()}}));sX.append(b)}
sX.ontoggle=()=>{if(sX.open)buildX()};
const base=window.fxOpts;window.fxOpts=()=>{const o=base();const L=(E().sfx||[]).filter(x=>x.file);if(L.length)o.voiceovers=(o.voiceovers||[]).concat(L.map(x=>Object.assign({},x,{duck:false})));return o};
})();
