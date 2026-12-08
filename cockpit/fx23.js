// fx23: Studio screen for joining clips/pictures, slideshows and placing sounds
(function(){
const F=window.FX21;if(!F)return;const {root,LS,SV,el}=F,$=id=>document.getElementById(id);
const dk=p=>F.all().find(d=>d.dataset.k.indexOf(p)===0);
const D={tl:dk('Timeline (build'),sl:dk('Slideshow maker'),sc:dk('Sound clips at set times'),mt:dk('Music tracks')};
Object.values(D).forEach(d=>{if(d)d.dataset.studio='1'});setTimeout(()=>root.dispatchEvent(new Event('click')),0);
const css=el('style');css.textContent=`#fxstudio{position:fixed;left:0;right:0;top:0;bottom:0;z-index:9990;background:#101114;overflow-y:auto;display:none;padding:10px 10px 150px}
@media(min-width:900px){#fxstudio{left:150px;padding:14px 24px 80px}}
#fxstudio .sbar{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:8px}
#fxstudio .sbar button.on{background:#2a3550;color:#fff}
#fxstudio .svid{position:sticky;top:0;z-index:20;background:#101114;padding:4px 0}
#fxstudio .svid video{width:100%;max-height:30vh;background:#000}
#fxstudio details{border:0}`;document.head.append(css);
const S=el('div');S.id='fxstudio';document.body.append(S);
const head=el('div');head.className='sbar';
const back=el('button','font-size:16px;padding:8px 12px','← Back');back.onclick=()=>close();
const VIEWS=[['join','Join clips and pictures'],['slides','Slideshow'],['sounds','Place music and sounds']];
const vb={};VIEWS.forEach(([k,t])=>{const b=el('button','padding:8px 10px',t);b.onclick=()=>open(k);vb[k]=b;head.append(b)});
head.prepend(back);
const vw=el('div');vw.className='svid';const note=el('div','font-size:12px;color:#e8b04a;display:none','Pick a video on the Video tab first, to mark clips from it.');
const body=el('div');S.append(head,vw,note,body);
F.studio={S,D,body,vw,note,vb,VIEWS,head,close:null,open:null};
})();
(function(){
const F=window.FX21;if(!F||!F.studio)return;const {root,el}=F,{S,D,body,vw,note,vb,VIEWS}=F.studio,$=id=>document.getElementById(id);
const stage=(window.FXI&&FXI.stageBox)||null;let ph=null;
function restore(){Object.values(D).forEach(d=>{if(d&&d.parentNode===body)root.insertBefore(d,stage&&stage.parentNode===root?stage:null)})}
function close(){restore();const v=$('vid');if(ph&&v&&ph.parentNode){ph.parentNode.replaceChild(v,ph)}ph=null;S.style.display='none';root.dispatchEvent(new Event('click'))}
function open(view){restore();S.style.display='block';const v=$('vid');
 if(v&&!ph&&v.parentNode!==vw){ph=document.createComment('vid');v.parentNode.insertBefore(ph,v);vw.append(v)}
 note.style.display=(!v||v.style.display==='none')?'block':'none';
 const list=view==='slides'?[D.sl]:view==='sounds'?[D.tl,D.sc,D.mt]:[D.tl];
 list.forEach(d=>{if(!d)return;d.style.display='';body.append(d);d.open=true});
 if(window.FXTL&&D.tl&&D.tl.open&&list.includes(D.tl))window.FXTL.rebuild();
 Object.keys(vb).forEach(k=>vb[k].classList.toggle('on',k===view));S.scrollTop=0;
 if(view==='sounds')setTimeout(()=>{const f=window.FX20BODY;if(f&&f.scrollIntoView)f.scrollIntoView({block:'start'})},400)}
F.studio.open=open;F.studio.close=close;
const box=el('div','display:none;gap:8px;flex-wrap:wrap;margin:8px 0');box.id='fxstudiobtns';
[['🎞 Join clips and pictures','join'],['🖼 Slideshow','slides'],['🎵 Place music and sounds','sounds']].forEach(([t,k])=>{const b=el('button','flex:1;min-width:150px;font-size:15px;padding:14px 10px',t);b.onclick=()=>open(k);box.append(b)});
const q=root.querySelector('input[type=search]');root.insertBefore(box,q?q.nextSibling:root.children[1]||null);
const nav=$('fx22nav');
function sync(){const on=nav&&nav.querySelector('button.on');box.style.display=(on&&on===nav.children[4])?'flex':'none'}
if(nav){[...nav.children].forEach(b=>b.addEventListener('click',()=>{close();setTimeout(sync,0)}))}
root.addEventListener('click',()=>setTimeout(sync,0));sync();setInterval(sync,700);
[...document.querySelectorAll('button')].forEach(b=>{if(b.textContent==='📈 Timeline')b.onclick=()=>open('join')});
})();
