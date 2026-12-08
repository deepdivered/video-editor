/* Video Cockpit: slideshow maker (pictures to a video, with transitions, movement and music) */
(function(){
const I=window.FXI;if(!I)return;
const {h,rng,root,stageBox}=I;
const libs=k=>(typeof lib!=='undefined'&&lib[k])||[];
const d=h('details');d.append(h('summary',{textContent:'Slideshow maker (pictures to video)'}));root.insertBefore(d,stageBox);
const SS={sel:[],secs:4,trans:'fade',tdur:0.8,motion:'mix',fit:'fit',size:'1920x1080',music:'',vol:-18,name:'My slideshow'};
const pics=()=>[...libs('photo').map(n=>['photo',n]),...libs('broll').filter(n=>/\.(jpe?g|png|webp)$/i.test(n)).map(n=>['broll',n]),...libs('sticker').map(n=>['sticker',n])];
const sel=(label,k,opts,after)=>{const s=h('select');opts.forEach(([v,t])=>s.append(h('option',{value:v,textContent:t})));s.value=SS[k];s.onchange=()=>{SS[k]=s.value;after&&after()};return h('label',{className:'fxr'},h('span',{textContent:label}),s)};
function build(){d.querySelectorAll('.fxbody').forEach(e=>e.remove());const b=h('div',{className:'fxbody'});const P=pics();
 b.append(h('div',{className:'mut',textContent:'Tap pictures in the order you want them. The number shows the order. Add more with the upload button.'}));
 const g=h('div',{style:'display:grid;grid-template-columns:repeat(auto-fill,minmax(90px,1fr));gap:6px;margin:6px 0'});
 P.forEach(([k,n])=>{const i=SS.sel.indexOf(n);const c=h('div',{style:'position:relative;border:3px solid '+(i>=0?'#4af':'#444')+';border-radius:6px;cursor:pointer;overflow:hidden'});
  c.append(h('img',{src:'/media/'+k+'/'+encodeURIComponent(n),loading:'lazy',style:'width:100%;height:70px;object-fit:cover;display:block'}));
  if(i>=0)c.append(h('div',{textContent:String(i+1),style:'position:absolute;top:2px;left:2px;background:#4af;color:#000;border-radius:10px;padding:0 6px;font-weight:bold'}));
  c.onclick=()=>{i>=0?SS.sel.splice(i,1):SS.sel.push(n);build()};g.append(c)});
 if(!P.length)g.append(h('div',{className:'mut',textContent:'No pictures yet. Upload some, or use the B-roll finder.'}));
 b.append(g,h('div',{className:'fxr'},h('button',{textContent:'Clear selection',onclick:()=>{SS.sel=[];build()}}),h('button',{textContent:'Select all',onclick:()=>{SS.sel=P.map(x=>x[1]);build()}}),
  h('button',{textContent:'+ Upload pictures',onclick:()=>{upKind='photo';document.getElementById('picker').accept='image/*';document.getElementById('picker').click()}})));
 const n=SS.sel.length,tot=Math.max(0,n*SS.secs-(n>1?(n-1)*SS.tdur:0));
 b.append(rng('Seconds per picture',SS,'secs',1,15,0.5,4),sel('Transition','trans',(window.FX_TRS||[['fade','Crossfade']]).filter(x=>x[0]!=='cut').concat([['cut','Hard cut']])),rng('Transition length (sec)',SS,'tdur',0.2,2,0.1,0.8),
  sel('Movement','motion',[['mix','Mix of zoom and pan'],['none','Still'],['zoomin','Slow zoom in'],['zoomout','Slow zoom out'],['panleft','Slow pan left'],['panright','Slow pan right']]),
  sel('Picture size','fit',[['fit','Whole picture (bars if needed)'],['fill','Fill the screen (crops)']]),
  sel('Video shape','size',[['1920x1080','YouTube (wide)'],['1080x1920','Shorts, Reels (tall)'],['1080x1080','Square']]),
  sel('Music','music',[['','No music']].concat(libs('music').map(x=>[x,x]))),rng('Music loudness (dB)',SS,'vol',-40,0,1,-18));
 const nm=h('input',{type:'text',value:SS.name});nm.oninput=()=>{SS.name=nm.value};const st=h('div',{className:'mut',textContent:n?n+' pictures, about '+Math.round(tot)+' seconds.':'Pick some pictures first.'});
 b.append(h('label',{className:'fxr'},h('span',{textContent:'Name'}),nm),st,h('button',{className:'pri',textContent:'Make the slideshow video',onclick:async()=>{
  if(!SS.sel.length){st.textContent='Pick some pictures first.';return}document.getElementById('gmsg').textContent='Starting';
  const clips=SS.sel.map(f=>({kind:'image',file:f,dur:SS.secs,motion:SS.motion,fit:SS.fit,trans:SS.trans,tdur:SS.tdur}));
  const r=await api('/api/timeline',{clips,name:SS.name,xfade:0,opts:{size:SS.size,music:SS.music?{file:SS.music,vol:SS.vol}:null}});
  if(r.error){document.getElementById('gmsg').textContent=r.error;return}
  poll(r.id,'gprog','gmsg',j=>{if(j.state==='done'){loadFiles();document.getElementById('gmsg').textContent=j.msg+' Pick it in the list above to keep editing.'}})}}),
  h('div',{className:'mut',textContent:'The finished video is saved in your in folder like any other, so you can add a transcript, text, music and everything else.'}));d.append(b)}
d.ontoggle=()=>{if(d.open)build()};
})();
