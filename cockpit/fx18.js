/* Hal Video: automatic face blur, choose who to leave clear */
(function(){
const I=window.FXI;if(!I)return;
const {h,S,rng,persist,root,stageBox}=I;
const E=()=>{S.ext=S.ext||{};return S.ext};
const d=h('details');d.append(h('summary',{textContent:'Blur faces automatically (choose who to leave clear)'}));root.insertBefore(d,stageBox);
const F=()=>{const e=E();e.fb=e.fb||{on:false,exclude:[],style:'smooth',intensity:60,padp:35};return e.fb};
let people=null;const msg=h('div',{className:'mut'}),pbox=h('div',{style:'display:flex;flex-wrap:wrap;gap:8px;margin:8px 0'}),img=h('img',{style:'max-width:100%;display:none;margin-top:8px'}),ctl=h('div');
const fname=()=>(typeof cur!=='undefined'&&cur)||'';
const opts=()=>{const f=F();return {exclude:f.exclude,style:f.style,intensity:f.intensity,pad:f.padp/100}};
function draw(){pbox.innerHTML='';ctl.innerHTML='';if(!people)return;
 if(!people.length){msg.textContent='No faces found in this video.';return}
 const f=F();
 people.forEach(p=>{const ex=f.exclude.includes(p.id);const c=h('div',{style:'width:130px;text-align:center;border:3px solid '+(ex?'#3c3':'#c33')+';border-radius:8px;padding:4px;font-size:12px'});
  c.append(h('img',{src:p.thumb,style:'width:96px;height:96px;object-fit:cover'}),h('div',{textContent:'Person '+(p.id+1)}),h('div',{className:'mut',textContent:'seen '+p.n+' times, '+p.first+'s to '+p.last+'s'}),
   h('button',{textContent:ex?'Left clear (tap to blur)':'Blurred (tap to leave clear)',onclick:()=>{f.exclude=ex?f.exclude.filter(x=>x!==p.id):f.exclude.concat(p.id);persist();draw()}}));pbox.append(c)});
 const on=h('input',{type:'checkbox',checked:f.on});on.onchange=()=>{f.on=on.checked;persist()};
 const st=h('select');[['smooth','Smooth blur'],['mosaic','Mosaic (pixels)'],['black','Black oval']].forEach(([v,t])=>st.append(h('option',{value:v,textContent:t})));st.value=f.style;st.onchange=()=>{f.style=st.value;persist()};
 ctl.append(h('label',{className:'fxr'},on,h('span',{textContent:'Blur the faces in the final video'})),h('label',{className:'fxr'},h('span',{textContent:'Style'}),st),
  rng('How strong',f,'intensity',10,100,5,60),rng('Extra room around each face (%)',f,'padp',0,100,5,35),
  h('button',{textContent:'Show the picture at the playhead',onclick:async()=>{msg.textContent='Making the picture...';const r=await api('/api/fb_still',{file:fname(),t:(document.getElementById('vid').currentTime||0),opts:opts()});if(r.error){msg.textContent=r.error;return}img.src=r.img;img.style.display='block';msg.textContent='This is what the final video will show at that second.'}}),img)}
async function load(){if(!fname()){msg.textContent='Open a video first.';return}const r=await api('/api/fb_load',{file:fname()});if(r.error){msg.textContent=r.error;return}people=r.people;if(people)msg.textContent=people.length+' people found. Red = blurred, green = left clear.';draw()}
async function find(){if(!fname()){msg.textContent='Open a video first.';return}people=null;draw();img.style.display='none';msg.textContent='Starting...';const fb=[...d.querySelectorAll('button')].find(x=>x.textContent==='Find the faces');window.fxBusy&&window.fxBusy(fb,1);
 try{const r=await api('/api/fb_scan',{file:fname(),step:0.25});if(r.error){msg.textContent=r.error;return}let s;
  for(let n=0;n<2400;n++){await new Promise(z=>setTimeout(z,2000));s=await api('/api/fb_stat',{key:r.key});if(s.state==='running')msg.textContent='Looking for faces... '+Math.round((s.progress||0)*100)+'%';else break}
  if(s.state==='done'){people=s.people;F().exclude=[];persist();msg.textContent=people.length+' people found. Red = blurred, green = left clear.';draw()}else msg.textContent='Failed: '+(s.error||s.state)}catch(e){msg.textContent='Failed: '+e}finally{window.fxBusy&&window.fxBusy(fb,0)}}
d.ontoggle=()=>{if(d.open)load()};
d.append(h('div',{className:'fxbody'},HLP('1. Tap Find the faces. 2. Tap anyone you want to leave clear (they turn green). 3. Tick the box and render. Everyone else is blurred. Turned-away or very fast faces can be missed, so check the picture.'),
 h('button',{className:'pri',textContent:'Find the faces',onclick:find}),msg,pbox,ctl));
const base=window.fxOpts;window.fxOpts=()=>{const o=base();const f=E().fb;if(f&&f.on)o.faceblur={on:true,exclude:f.exclude,style:f.style,intensity:f.intensity,pad:f.padp/100};return o};
})();
