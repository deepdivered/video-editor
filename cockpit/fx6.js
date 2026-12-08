/* Video Cockpit extras, batch 6: word-highlight captions and Ask Claude hand-offs */
(function(){
const I=window.FXI;if(!I)return;
const {S,h,rng,persist,root,stageBox}=I;
const E=()=>{S.ext=S.ext||{};return S.ext};
const sec=t=>{const d=h('details');d.append(h('summary',{textContent:t}));root.insertBefore(d,stageBox);return d};
const sCap=sec('Caption style (word highlight)'),sAsk=sec('Ask Claude (titles, subtitles, music...)');
const clear=d=>d.querySelectorAll('.fxbody').forEach(e=>e.remove());
function buildCap(){clear(sCap);const e=E();const c=e.cap=e.cap||{style:'plain',color:'#ffdd00'};const b=h('div',{className:'fxbody'});
  const s=h('select');[['plain','Plain captions'],['words','Highlight each word as it is said']].forEach(([v,t])=>s.append(h('option',{value:v,textContent:t})));s.value=c.style;s.onchange=()=>{c.style=s.value;persist()};
  const co=h('input',{type:'color',value:c.color});co.oninput=()=>{c.color=co.value;persist()};
  b.append(h('label',{className:'fxr'},h('span',{textContent:'Captions'}),s),h('label',{className:'fxr'},h('span',{textContent:'Highlight color'}),co),
    h('div',{className:'mut',textContent:'Needs "Burn in captions" ticked under Options. Works on transcripts made by listening. Lines you retyped fall back to plain captions. Subtitle-based transcripts have only rough word timing.'}));sCap.append(b)}
sCap.ontoggle=()=>{if(sCap.open)buildCap()};
const A={topic:'Title, description and tags',notes:''};
const TOP=['Title, description and tags','Find subtitles for this video','Find music I can use','Suggest B-roll for my lines','Something else'];
async function buildAsk(){clear(sAsk);const b=h('div',{className:'fxbody'});const msg=h('div',{className:'mut'});
  const s=h('select');TOP.forEach(t=>s.append(h('option',{textContent:t})));s.value=A.topic;s.onchange=()=>{A.topic=s.value};
  const ta=h('textarea',{value:A.notes,rows:3,style:'width:100%',placeholder:'Anything Claude should know (who it is for, the feel you want...)'});ta.oninput=()=>{A.notes=ta.value};
  b.append(h('div',{className:'mut',textContent:'The page cannot call Claude by itself. This saves your request, with a piece of your transcript, then you tell Claude in chat: "check my requests". Claude answers here.'}),
    h('label',{className:'fxr'},h('span',{textContent:'What for'}),s),ta,
    h('button',{className:'pri',textContent:'Send to Claude',onclick:async()=>{if(!cur){msg.textContent='Open a video first.';return}const ex=(typeof data!=='undefined'&&data&&data.lines?data.lines.map(l=>l.text).join(' '):'').slice(0,5000);
      const r=await api('/api/ask',{file:cur,topic:A.topic,notes:A.notes,excerpt:ex});msg.textContent=r.error||'Saved. Now tell Claude in chat: check my requests.';buildAsk()}}),msg);
  let L=[];try{L=await api('/api/asks')}catch(e){}
  L.forEach(r=>{const d=h('div',{className:'fxitem'});d.append(h('b',{textContent:r.topic+'  ('+(r.status==='done'?'answered':'waiting')+')'}),h('div',{className:'mut',textContent:r.video+'  '+r.id}));
    if(r.answer){d.append(h('div',{textContent:r.answer,style:'white-space:pre-wrap;margin:6px 0'}),h('button',{textContent:'Copy answer',onclick:()=>{try{navigator.clipboard.writeText(r.answer)}catch(e){}}}))}b.append(d)});
  sAsk.append(b)}
sAsk.ontoggle=()=>{if(sAsk.open)buildAsk()};
const base=window.fxOpts;window.fxOpts=()=>{const o=base();const c=E().cap;if(c&&c.style==='words'){o.cap_style='words';o.cap_color=c.color}return o};
const rb=I.rebuild;I.rebuild=()=>{rb&&rb();buildCap()};
buildCap();
})();
