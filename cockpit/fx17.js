/* Video Cockpit: audio dip options */
(function(){
const I=window.FXI;if(!I)return;
const {h,S,rng,persist,root,stageBox}=I;
const E=()=>{S.ext=S.ext||{};return S.ext};
const d=h('details');d.append(h('summary',{textContent:'Audio dip options (music under voice)'}));root.insertBefore(d,stageBox);
const STR=[['3','Light (music stays fairly loud)'],['6','Medium'],['12','Strong (usual)'],['20','Very strong (music almost gone)']];
const SEN=[['0.008','Picks up quiet talking'],['0.02','Normal (usual)'],['0.05','Only loud talking']];
function build(){d.querySelectorAll('.fxbody').forEach(e=>e.remove());const b=h('div',{className:'fxbody'});
 const P=E().dip=E().dip||{ratio:12,attack:30,release:600,threshold:0.02};
 const sel=(t,k,opts)=>{const s=h('select');opts.forEach(([v,n])=>s.append(h('option',{value:v,textContent:n})));s.value=String(P[k]);if(s.value!==String(P[k]))s.value=opts[2>opts.length-1?0:(k==='ratio'?2:1)][0];s.onchange=()=>{P[k]=Number(s.value);persist()};return h('label',{className:'fxr'},h('span',{textContent:t}),s)};
 const sl=(t,k,mn,mx,st)=>{const o={v:P[k]};const r=rng(t,P,k,mn,mx,st,P[k]);return r};
 b.append(h('div',{className:'mut',textContent:'Controls how background music and the video sound lower themselves while someone talks or a voice-over plays. Applies to every track, the Background music box, and voice-overs that have Dip turned on. Turn Dip on or off for each one in its own folder.'}),
  sel('How much it dips','ratio',STR),sel('What counts as talking','threshold',SEN),
  rng('How fast it dips (milliseconds, lower is faster)',P,'attack',5,500,5,30),rng('How long before it comes back (milliseconds)',P,'release',100,3000,50,600),
  h('button',{textContent:'Back to the usual settings',onclick:()=>{delete E().dip;persist();build()}}));d.append(b)}
d.ontoggle=()=>{if(d.open)build()};
const base=window.fxOpts;window.fxOpts=()=>{const o=base();if(E().dip)o.dip=E().dip;return o};
})();
