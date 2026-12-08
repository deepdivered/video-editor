/* Video Cockpit extras, batch 12: MLT rough cut and Kdenlive project file */
(function(){
const I=window.FXI;if(!I)return;
const {h,root,stageBox}=I;
const d=h('details');d.append(h('summary',{textContent:'Rough cut and Kdenlive file (MLT)'}));root.insertBefore(d,stageBox);
const clear=()=>d.querySelectorAll('.fxbody').forEach(e=>e.remove());
function build(){clear();const b=h('div',{className:'fxbody'});const msg=h('div',{className:'mut'});
  b.append(h('div',{className:'mut',textContent:'Uses the MLT engine (the one inside Kdenlive). Rough cut: a fast cuts-only video of what you kept (no captions, effects or music), good for checking the story. Kdenlive file: saves the same cuts as a project you can open in Kdenlive for hand finishing. Both land in your out folder.'}));
  const go=async rough=>{if(!cur||!data||!data.lines){msg.textContent='Open a video with a transcript first.';return}msg.className='mut';msg.textContent='Working...';
    const r=await api('/api/mlt',{file:cur,lines:data.lines,options:(window.fxOpts?window.fxOpts():{}),rough});if(r.error){msg.className='err';msg.textContent=r.error;return}
    const tick=async()=>{const j=await api('/api/job/'+r.id);msg.textContent=(j.msg||'')+(j.state==='running'?'  '+Math.round((j.progress||0)*100)+'%':'');msg.className=j.state==='failed'?'err':(j.state==='done'?'okc':'mut');
      if(j.state==='running')setTimeout(tick,1500);else if(j.state==='done'&&typeof loadOuts==='function')loadOuts()};tick()};
  b.append(h('div',{className:'fxr'},h('button',{className:'pri',textContent:'Make rough cut (fast)',onclick:()=>go(true)}),h('button',{textContent:'Save Kdenlive file',onclick:()=>go(false)})),msg);d.append(b)}
d.ontoggle=()=>{if(d.open)build()};
})();
