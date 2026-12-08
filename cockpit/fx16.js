/* Video Cockpit: timed music tracks and audio cuts */
(function(){
const I=window.FXI;if(!I)return;
const {h,S,rng,timef,persist,root,stageBox}=I;
const E=()=>{S.ext=S.ext||{};return S.ext};
const libs=k=>(typeof lib!=='undefined'&&lib[k])||[];
const sec=t=>{const d=h('details');d.append(h('summary',{textContent:t}));root.insertBefore(d,stageBox);return d};
const sT=sec('Music tracks (set when each one plays)'),sM=sec('Cut the video sound for a stretch');
const clear=d=>d.querySelectorAll('.fxbody').forEach(e=>e.remove());
const now=()=>Math.round((document.getElementById('vid').currentTime||0)*10)/10;
const cb=(t,o,k)=>{const c=h('input',{type:'checkbox',checked:!!o[k]});c.onchange=()=>{o[k]=c.checked;persist()};return h('label',{className:'fxr'},c,h('span',{textContent:t}))};
function buildT(){clear(sT);const b=h('div',{className:'fxbody'});const L=E().tracks=E().tracks||[];
 b.append(h('div',{className:'mut',textContent:'Each track starts and stops where you say. Stops at 0 = plays to the end of the video. Repeat loops a short track. Add tracks from the Music and sound finder, or the + Add a music file button in Background music.'}));
 L.forEach((x,i)=>{const d=h('div',{className:'fxitem'});const s=h('select');s.append(h('option',{value:'',textContent:'Choose a track'}));libs('music').forEach(n=>s.append(h('option',{textContent:n})));s.value=x.file||'';s.onchange=()=>{x.file=s.value;persist()};
  d.append(h('b',{textContent:'Track '+(i+1)}),h('button',{textContent:'Remove',style:'float:right',onclick:()=>{L.splice(i,1);persist();buildT()}}),h('label',{className:'fxr'},h('span',{textContent:'Track'}),s),
   timef('Starts at (sec)',x,'start'),timef('Stops at (sec, 0 = the end)',x,'end'),cb('Repeat if the track is shorter',x,'loop'),rng('How loud (dB, lower is quieter)',x,'vol',-40,6,1,-20),rng('Fade in and out (sec)',x,'fade',0,8,0.5,1.5),cb('Dip under my voice',x,'duck'));b.append(d)});
 b.append(h('button',{textContent:'+ Add a music track at the playhead',onclick:()=>{if(typeof cur==='undefined'||!cur)return;L.push({file:'',start:now(),end:0,loop:true,vol:-20,fade:1.5,duck:true});persist();buildT()}}));sT.append(b)}
function buildM(){clear(sM);const b=h('div',{className:'fxbody'});const L=E().mutes=E().mutes||[];
 b.append(h('div',{className:'mut',textContent:'Silences the video\'s own sound between the two times. Music and added sounds keep playing.'}));
 L.forEach((x,i)=>{const d=h('div',{className:'fxitem'});d.append(h('b',{textContent:'Cut '+(i+1)}),h('button',{textContent:'Remove',style:'float:right',onclick:()=>{L.splice(i,1);persist();buildM()}}),timef('From (sec)',x,'start'),timef('To (sec)',x,'end'));b.append(d)});
 b.append(h('button',{textContent:'+ Add a cut at the playhead',onclick:()=>{if(typeof cur==='undefined'||!cur)return;const t=now();L.push({start:t,end:t+3});persist();buildM()}}));sM.append(b)}
sT.ontoggle=()=>{if(sT.open)buildT()};sM.ontoggle=()=>{if(sM.open)buildM()};
const base=window.fxOpts;window.fxOpts=()=>{const o=base();const T=(E().tracks||[]).filter(x=>x.file),M=(E().mutes||[]).filter(x=>x.end>x.start);if(T.length)o.tracks=T;if(M.length)o.mutes=M;return o};
})();
