/* Hal Video extras, batch 4: auto-editor silence cutter and Blender animated titles */
(function(){
const I=window.FXI;if(!I)return;
const {S,h,chk,rng,timef,persist,root,stageBox}=I;
const E=()=>{S.ext=S.ext||{};return S.ext};
const sec=t=>{const d=h('details');d.append(h('summary',{textContent:t}));root.insertBefore(d,stageBox);return d};
const sSil=sec('Cut silence (auto-editor)'),sTit=sec('Animated title (Blender)');
const clear=d=>d.querySelectorAll('.fxbody').forEach(e=>e.remove());
const now1=()=>Math.round(($('vid').currentTime||0)*10)/10;
const C={thr:4,margin:.15,min:.6};
function buildSil(){clear(sSil);const b=h('div',{className:'fxbody'});const L=E().sil=E().sil||[];
  b.append(HLP('Finds the quiet parts straight from the sound, so it works even before you make a transcript. Ticked parts are cut out when you press Go.'),
    rng('How quiet counts as silence (%, higher cuts more)',C,'thr',1,15,.5,4),rng('Breathing room kept (sec)',C,'margin',0,.6,.05,.15),rng('Only cut silence longer than (sec)',C,'min',.3,4,.1,.6),
    h('button',{className:'pri',textContent:'Find the quiet parts',onclick:async()=>{if(!cur)return;const m=$('gmsg');m.textContent='Listening';E().sil=[];persist();buildSil();const nb=[...sSil.querySelectorAll('button')].find(x=>x.textContent==='Find the quiet parts');window.fxBusy&&window.fxBusy(nb,1);const r=await api('/api/silence',{file:cur,thr:C.thr,margin:C.margin,min:C.min});if(r.error){m.textContent=r.error;buildSil();return}
      poll(r.id,'gprog','gmsg',j=>{if(j.state==='done'){E().sil=(j.ranges||[]).map(x=>({start:x.start,end:x.end,on:true}));persist();buildSil()}else buildSil()})}}));
  if(L.length){const tot=L.filter(x=>x.on!==false).reduce((a,x)=>a+x.end-x.start,0);b.append(h('b',{textContent:L.length+' quiet parts, about '+Math.round(tot)+' seconds would go'}))}
  L.forEach(x=>{const r=h('div',{className:'fxr'});const k=h('input',{type:'checkbox',checked:x.on!==false});k.onchange=()=>{x.on=k.checked;persist()};
    r.append(k,h('span',{textContent:fmt(x.start)+'  ('+(x.end-x.start).toFixed(1)+'s)',style:'flex:1'}),h('button',{textContent:'Listen',onclick:()=>{const v=$('vid');v.currentTime=Math.max(0,x.start-.8);v.play();setTimeout(()=>v.pause(),(x.end-x.start+1.6)*1000)}}));b.append(r)});
  sSil.append(b)}
sSil.ontoggle=()=>{if(sSil.open)buildSil()};
const T={text:'',style:'pop',color:'#ffffff',dur:4};
function buildTit(){clear(sTit);const b=h('div',{className:'fxbody'});
  const ta=h('textarea',{value:T.text,rows:2,style:'width:100%',placeholder:'Our Home Tour'});ta.oninput=()=>{T.text=ta.value};
  const st=h('select');[['pop','Pop in'],['fly','Fly in from the side'],['flip','3D flip'],['rise','Rise up']].forEach(([v,t])=>st.append(h('option',{value:v,textContent:t})));st.value=T.style;st.onchange=()=>{T.style=st.value};
  const co=h('input',{type:'color',value:T.color});co.oninput=()=>{T.color=co.value};
  const msg=h('div',{className:'mut'});
  b.append(HLP('Blender draws a 3D animated title with a see-through background. It lands on your video at the spot you are playing. Takes a minute or two.'),ta,
    h('label',{className:'fxr'},h('span',{textContent:'Style'}),st),h('label',{className:'fxr'},h('span',{textContent:'Color'}),co),rng('Length (sec)',T,'dur',2,8,.5,4),
    h('button',{className:'pri',textContent:'Make the title',onclick:async()=>{if(!cur||!T.text.trim()){msg.textContent='Open a video and type the text first.';return}msg.textContent='Starting Blender';const r=await api('/api/title',T);if(r.error){msg.textContent=r.error;return}
      poll(r.id,'gprog','gmsg',async j=>{msg.textContent=j.msg||'';if(j.state==='done'){const t=now1();const L=E().inserts=E().inserts||[];L.push({file:j.file,start:t,end:t+j.dur,fit:'fit',fade:false,shape:'rect',pts:[[0,0],[1,1]]});persist();try{await loadLib()}catch(e){}I.rebuild&&I.rebuild();$('gmsg').textContent='Title added at '+t+' sec. Find it under Insert a picture or clip in a box.'}})}}),msg);
  sTit.append(b)}
sTit.ontoggle=()=>{if(sTit.open)buildTit()};
const base=window.fxOpts;window.fxOpts=()=>{const o=base();const L=(E().sil||[]).filter(x=>x.on!==false);if(L.length)o.spots=(o.spots||[]).concat(L.map(x=>({action:'cut',start:x.start,end:x.end})));return o};
const rb=I.rebuild;I.rebuild=()=>{rb&&rb();buildSil();buildTit()};
buildSil();buildTit();
})();
