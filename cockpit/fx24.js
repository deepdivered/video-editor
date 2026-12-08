// fx24: Go button that follows you on every tab
(function(){
const F=window.FX21;if(!F)return;const {el}=F,$=id=>document.getElementById(id);
const g=$('go'),nav=$('fx22nav');if(!g)return;
const css=el('style');css.textContent=`.fx24go{position:fixed;right:10px;z-index:9996;padding:12px 16px;font-size:16px;font-weight:bold;border-radius:26px;background:#3b6fd4;color:#fff;border:0;box-shadow:0 2px 8px #000a;max-width:70vw;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
#go{display:none!important}
.fx24go[data-off]{background:#3a4560;color:#aab}
@media(max-width:899px){.fx24go{bottom:128px}}@media(min-width:900px){.fx24go{bottom:78px}}`;document.head.append(css);
const b=el('button',null,'▶ Go');b.className='fx24go';b.style.display='none';document.body.append(b);
const toast=el('div','position:fixed;right:10px;z-index:9996;background:#e8b04a;color:#000;padding:8px 12px;border-radius:8px;font-size:13px;display:none;max-width:70vw');
document.body.append(toast);
function say(t){toast.textContent=t;toast.style.bottom=(innerWidth<900?'184px':'134px');toast.style.display='block';setTimeout(()=>{toast.style.display='none'},4500)}
b.onclick=()=>{if(g.disabled){const m=$('gmsg');say(m&&m.textContent&&/\w/.test(m.textContent)&&g.textContent!=='Go'?'Working: '+m.textContent:'Pick a video first (Video tab). Making a slideshow or joining clips? Open Studio on the Media tab.');return}
 g.click();say('Started. Watch progress on the Video tab, or here on the button.')};
function sync(){const on=nav&&nav.querySelector('button.on'),video=!nav||on===nav.children[0],st=F.studio&&F.studio.S.style.display==='block';
 b.style.display=st?'none':'block';const m=$('gmsg'),run=g.disabled&&g.textContent.trim()!=='Go'&&m&&/\w/.test(m.textContent||'');
 b.textContent=run?('⏳ '+m.textContent.trim().slice(0,28)):'▶ Go';if(g.disabled&&!run)b.setAttribute('data-off','1');else b.removeAttribute('data-off')}
setInterval(sync,600);sync();
})();

(function(){
const F=window.FX21;if(!F||typeof window.poll!=='function')return;const {el}=F,$=id=>document.getElementById(id);
const op=window.poll;
const box=el('div','position:fixed;left:10px;right:10px;z-index:9996;background:#1f3a24;border:1px solid #4a8;border-radius:10px;padding:10px;display:none;color:#fff;font-size:14px');
const txt=el('div','margin-bottom:8px'),row=el('div','display:flex;gap:8px');
const go=el('button','flex:1;padding:10px;font-weight:bold','Open it to edit'),x=el('button','padding:10px','Close');
row.append(go,x);box.append(txt,row);document.body.append(box);
const place=()=>{box.style.bottom=innerWidth<900?'190px':'20px';box.style.left=innerWidth<900?'10px':'170px'};
let nm='';x.onclick=()=>{box.style.display='none'};
go.onclick=async()=>{box.style.display='none';try{if(F.studio&&F.studio.close)F.studio.close();await loadFiles();await pick(nm);const nav=$('fx22nav');if(nav)nav.children[0].click();window.scrollTo(0,0)}catch(e){}};
window.poll=function(id,bar,msg,done){return op(id,bar,msg,j=>{let r;try{r=done&&done(j)}finally{}
 try{const m=j&&j.state==='done'&&/Timeline ready: (.+?\.mp4) \(/.exec(j.msg||'');if(m){nm=m[1];txt.textContent='Finished: '+nm+'. Open it to add text, music, blur and more.';place();box.style.display='block'}}catch(e){}return r})};
})();
