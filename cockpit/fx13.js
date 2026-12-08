(function(){
const e=(t,c)=>{const x=document.createElement(t);if(c)x.style.cssText=c;return x};
const bar=e('div','position:fixed;left:0;right:0;bottom:0;z-index:9999;background:#1b1b1b;border-top:1px solid #555;padding:6px;display:flex;gap:6px;align-items:flex-end');
const ans=e('div','position:absolute;bottom:100%;left:0;right:0;background:#262626;color:#eee;font-size:14px;padding:6px 10px;display:none;white-space:pre-wrap;max-height:35vh;overflow:auto;border-top:1px solid #555');
const ta=e('textarea','flex:1;font-size:16px;max-height:90px');ta.rows=2;ta.placeholder='Type to Claude here, then tap Send. Then tell Claude: check my requests';
const btn=e('button','padding:10px 14px');btn.textContent='Send';
bar.append(ans,ta,btn);document.body.append(bar);document.body.style.paddingBottom='90px';
const seen=()=>{try{return JSON.parse(localStorage.getItem('fx13_seen')||'[]')}catch(x){return[]}};
btn.onclick=async()=>{const t=ta.value.trim();if(!t)return;btn.disabled=true;
 try{const c=(typeof cur!=='undefined'&&cur)||'';const ex=(typeof data!=='undefined'&&data&&data.lines?data.lines.map(l=>l.text).join(' '):'').slice(0,5000);
  let tl='';try{tl=JSON.stringify(window.FXTL.get())}catch(x){}const r=await api('/api/ask',{file:c,topic:'Typed request',notes:t,excerpt:ex,timeline:tl});
  if(r.error){show(r.error)}else{ta.value='';show('Sent. Now tell Claude in the chat: check my requests')}}catch(x){show('Could not send: '+x)}
 btn.disabled=false};
function show(s,id){ans.textContent=s;ans.style.display='block';if(id){const d=e('button','float:right');d.textContent='Close';d.onclick=()=>{const l=seen();l.push(id);localStorage.setItem('fx13_seen',JSON.stringify(l.slice(-50)));ans.style.display='none'};ans.prepend(d)}else{setTimeout(()=>{ans.style.display='none'},6000)}}
async function poll(){try{const L=await api('/api/asks');const n=L.filter(r=>r.answer&&!seen().includes(r.id)).pop();if(n)show('Claude: '+n.answer,n.id)}catch(x){}}
setInterval(poll,15000);poll();
})();
