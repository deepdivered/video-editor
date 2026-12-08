// fx25: pinned player on phone tool tabs, no step strip, deeper search
(function(){
const F=window.FX21;if(!F)return;const {el}=F,$=id=>document.getElementById(id);
[...document.querySelectorAll('button')].forEach(b=>{if(b.textContent==='1 Pick a video'&&b.parentNode&&b.parentNode.children.length<=4)b.parentNode.style.display='none'});
const nav=$('fx22nav'),vid=$('vid'),pv=$('title')?$('title').closest('section'):null;if(!nav||!vid||!pv)return;
const pp=el('div','position:sticky;top:0;z-index:30;background:#111;display:none;padding:4px 0');
const info=el('div','font-size:11px;color:#9ab;padding:0 4px',''),mini=el('video');mini.style.cssText='display:none';
pp.append(info);F.root.insertBefore(pp,F.root.children[1]||null);
let ph=null;
function toPin(){if(ph||vid.parentNode!==pv&&vid.parentNode!==pp)return;if(vid.parentNode===pp)return;ph=document.createComment('vid25');vid.parentNode.insertBefore(ph,vid);pp.insertBefore(vid,info);vid.style.maxHeight='26vh';vid.style.width='100%';pp.style.display='block'}
function back(){if(!ph)return;if(vid.parentNode===pp&&ph.parentNode){ph.parentNode.replaceChild(vid,ph)}ph=null;vid.style.maxHeight='';pp.style.display='none'}
function sync(){const on=nav.querySelector('button.on'),tool=on&&on!==nav.children[0],wide=matchMedia('(min-width:900px)').matches,studio=F.studio&&F.studio.S.style.display==='block';
 const has=vid.style.display!=='none'&&vid.getAttribute('src');
 if(tool&&!wide&&!studio&&has)toPin();else if(ph&&vid.parentNode===pp)back();
 if(pp.style.display==='block')info.textContent=($('title')||{}).textContent||''}
setInterval(sync,500);sync();
})();
