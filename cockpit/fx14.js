/* Video Cockpit: B-roll finder (free pictures and clips) */
(function(){
const I=window.FXI;if(!I)return;
const {h,root,stageBox}=I;
const d=h('details');d.append(h('summary',{textContent:'B-roll finder (free pictures and clips)'}));root.insertBefore(d,stageBox);
const SW=new Set('that this with from have what when your they them then than were been will would could should about there their which into just like some more very also over only other because while where these those being does here said says make made much many such even most each after before again really going gonna know think want need thing things people'.split(' '));
let kind='image',res=[],pick=new Set();
const q=h('input',{type:'text',placeholder:'What to look for, e.g. mountain sunrise',style:'width:100%;font-size:16px'});
const kd=h('select');[['image','Pictures'],['video','Video clips']].forEach(([v,t])=>kd.append(h('option',{value:v,textContent:t})));kd.onchange=()=>{kind=kd.value};
const msg=h('div',{className:'mut'}),grid=h('div',{style:'display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:8px;margin-top:8px'}),ideas=h('div');
const go=h('button',{className:'pri',textContent:'Search',onclick:()=>run()});
q.onkeydown=e=>{if(e.key==='Enter')run()};
const add=h('button',{textContent:'Add selected to my media',onclick:()=>addSel()});
async function run(){const t=q.value.trim();if(!t){msg.textContent='Type something to look for.';return}
 msg.textContent='Searching...';grid.innerHTML='';pick.clear();
 try{const r=await api('/api/bsearch',{q:t,kind});if(r.error){msg.textContent=r.error;return}res=r.results;
  msg.textContent=(res.length?res.length+' found. Tap one or more, then Add.':'Nothing found. Try simpler words.')+' '+(r.note||'')+(r.pexels?'':' (Wikimedia only. A free Pexels key adds more.)');draw()}catch(e){msg.textContent='Search failed: '+e}}
function draw(){grid.innerHTML='';res.forEach((x,i)=>{const c=h('div',{style:'border:2px solid '+(pick.has(i)?'#4af':'#444')+';border-radius:6px;padding:3px;font-size:11px;cursor:pointer'});
 c.append(h('img',{src:x.thumb,loading:'lazy',style:'width:100%;height:90px;object-fit:cover'}),h('div',{textContent:(x.kind==='video'?'[clip] ':'')+x.title}),h('div',{className:'mut',textContent:x.license+(x.author?' - '+x.author:'')}),
  h('a',{href:x.page,target:'_blank',textContent:'view source',onclick:e=>e.stopPropagation()}));
 c.onclick=()=>{pick.has(i)?pick.delete(i):pick.add(i);draw()};grid.append(c)})}
async function addSel(){if(!pick.size){msg.textContent='Tap some results first.';return}
 const L=[...pick].map(i=>res[i]);msg.textContent='Downloading '+L.length+'... clips take a minute or more.';let ok=0,bad=[];
 for(const x of L){try{const r=await api('/api/bget',x);let s;for(let n=0;n<400;n++){await new Promise(z=>setTimeout(z,3000));s=await api('/api/bstat',{key:r.key});if(s.state!=='running')break}
  if(s&&s.state==='done'){ok++;try{(lib.broll=lib.broll||[]).push(s.file)}catch(e){}}else bad.push((s&&s.error)||'timed out')}catch(e){bad.push(String(e))}}
 pick.clear();draw();msg.textContent='Added '+ok+' of '+L.length+'. Now pick them in Inserts under "Picture or clip" (close and reopen that section).'+(bad.length?' Problems: '+bad.join('; '):'')}
function buildIdeas(){ideas.innerHTML='';const ls=(typeof data!=='undefined'&&data&&data.lines)||[];if(!ls.length){ideas.append(h('div',{className:'mut',textContent:'Open a video with a transcript to see ideas by section.'}));return}
 for(let i=0;i<ls.length;i+=8){const ch=ls.slice(i,i+8),f={};ch.forEach(l=>(String(l.text||'').toLowerCase().match(/[a-z]{4,}/g)||[]).forEach(w=>{if(!SW.has(w))f[w]=(f[w]||0)+1}));
  const top=Object.entries(f).sort((a,b)=>b[1]-a[1]).slice(0,4).map(e=>e[0]);if(!top.length)continue;
  const t0=typeof ch[0].start==='number'?Math.round(ch[0].start)+'s':'part '+(i/8+1);const row=h('div',{className:'fxr'});row.append(h('span',{className:'mut',textContent:t0+': '}));
  top.forEach(w=>row.append(h('button',{textContent:w,onclick:()=>{q.value=w;run()}})));
  row.append(h('button',{textContent:'all together',onclick:()=>{q.value=top.slice(0,3).join(' ');run()}}));ideas.append(row)}}
d.ontoggle=()=>{if(d.open)buildIdeas()};
const body=h('div',{className:'fxbody'});body.append(h('div',{className:'mut',textContent:'Free-to-use pictures and clips. Tap an idea from your video, or type your own. Credits are saved to library/broll_credits.txt.'}),
 h('b',{textContent:'Ideas from each part of your video'}),ideas,q,h('div',{className:'fxr'},kd,go,add),msg,grid);d.append(body);
})();
