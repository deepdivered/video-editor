/* Video Cockpit extras, batch 5: use subtitles as the transcript */
(function(){
const I=window.FXI;if(!I)return;
const {h,root,stageBox}=I;
const d=h('details');d.append(h('summary',{textContent:'Subtitles as transcript (no listening needed)'}));root.insertBefore(d,stageBox);
const clear=()=>d.querySelectorAll('.fxbody').forEach(e=>e.remove());
const P={text:'',save:true};
async function use(body,msg){msg.textContent='Reading the subtitles';const r=await api('/api/subs_use',Object.assign({file:cur},body));if(r.error){msg.textContent=r.error;return}
  data={file:r.file,duration:r.duration,lines:r.lines};renderLines();msg.textContent=r.lines.length+' lines loaded as your transcript. Edit them like normal.'}
async function build(){clear();const b=h('div',{className:'fxbody'});const msg=h('div',{className:'mut'});
  b.append(h('div',{className:'mut',textContent:'Skips Whisper: loads the movie\'s own subtitles as your transcript, so you can cut by text right away. Word times are spread evenly inside each subtitle, so bleeps and filler cuts are a little rougher than a real transcript. This replaces any transcript you already have.'}));
  if(!cur){b.append(h('div',{className:'mut',textContent:'Open a video first.'}));d.append(b);return}
  let L={streams:[],sidecars:[]};try{L=await api('/api/subs_list',{file:cur})}catch(e){}
  (L.streams||[]).forEach(s=>{b.append(h('div',{className:'fxr'},h('span',{textContent:'Inside the video: '+(s.lang||'unknown')+(s.title?' ('+s.title+')':'')+(s.text?'':'  [pictures, cannot read]'),style:'flex:1'}),s.text?h('button',{textContent:'Use',onclick:()=>use({kind:'embedded',index:s.index},msg)}):''))});
  (L.sidecars||[]).forEach(n=>{b.append(h('div',{className:'fxr'},h('span',{textContent:'Next to the video: '+n,style:'flex:1'}),h('button',{textContent:'Use',onclick:()=>use({kind:'sidecar',name:n},msg)})))});
  if(!(L.streams||[]).length&&!(L.sidecars||[]).length)b.append(h('div',{className:'mut',textContent:'No subtitles found in or next to this video. Paste them below, or ask Claude in chat to fetch them with your server browser.'}));
  const ta=h('textarea',{value:P.text,rows:4,style:'width:100%',placeholder:'Paste SRT or VTT subtitle text here'});ta.oninput=()=>{P.text=ta.value};
  const sv=h('input',{type:'checkbox',checked:P.save});sv.onchange=()=>{P.save=sv.checked};
  b.append(ta,h('label',{className:'fxr'},sv,h('span',{textContent:'Also save it next to the video (Jellyfin picks it up)'})),h('button',{className:'pri',textContent:'Use pasted subtitles',onclick:()=>{if(!P.text.trim()){msg.textContent='Paste the subtitle text first.';return}use({kind:'text',text:P.text,save:P.save},msg)}}),msg);d.append(b)}
d.ontoggle=()=>{if(d.open)build()};
})();
