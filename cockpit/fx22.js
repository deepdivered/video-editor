// fx22: tabs on phone, sidebar on desktop, with a temporary Classic switch
(function(){
const F=window.FX21;if(!F)return;const {root,LS,SV,el}=F;
const main=document.querySelector('main'),sec=root.parentNode;
const TABS=[['video','🎬','Video'],['fav','★','Favs'],['look','🎨','Look'],['sound','🔊','Sound'],['media','🖼','Media'],['fix','🧹','Fixes'],['send','📤','Send'],['more','⋯','More']];
const MAP={'Look and style':'look','Sound':'sound','Pictures, clips and slideshow':'media','Clean up and fixes':'fix','Send out':'send'};
const tabOf=d=>MAP[F.grp(d.dataset.k)]||'more';
const favs=()=>LS('fx21_fav')||[];
const css=el('style');css.textContent=`
#fx22nav{position:fixed;z-index:9998;background:#15161a;display:flex;gap:2px;border-top:1px solid #444}
#fx22nav button{flex:1;display:flex;flex-direction:column;align-items:center;gap:2px;background:none;border:0;color:#aab;font-size:11px;padding:6px 2px}
#fx22nav button b{font-size:19px;font-weight:normal}
#fx22nav button.on{color:#fff;background:#2a3550;border-radius:8px}
@media(max-width:899px){html,body{overflow-x:hidden}main,main>*,#fxcard,#fxcard details{min-width:0;max-width:100%;box-sizing:border-box}#fxcard .fxbody,#fxcard .fxr{flex-wrap:wrap}#fx22nav{left:0;right:0;bottom:0;height:54px}.fx22bar{bottom:54px!important}.fx22chip{bottom:64px!important}body{padding-bottom:130px!important}}
@media(min-width:900px){#fx22nav{left:0;top:0;bottom:0;width:150px;flex-direction:column;border-top:0;border-right:1px solid #444;padding-top:60px}
#fx22nav button{flex:0 0 auto;flex-direction:row;gap:10px;font-size:14px;padding:12px;justify-content:flex-start}
body{padding-left:160px!important}.fx22bar{left:150px!important}header{position:relative}}
@media(min-width:900px){.fx22tool main{grid-template-columns:minmax(300px,36%) 1fr!important}.fx22tool .fx22pv{position:sticky;top:8px;align-self:start;max-height:92vh;overflow:auto}}`;
document.head.append(css);
const nav=el('div');nav.id='fx22nav';
const bar=[...document.body.children].find(x=>x.style&&x.style.zIndex==='9999'&&x.style.position==='fixed'&&x.tagName==='DIV');if(bar)bar.classList.add('fx22bar');
[...document.querySelectorAll('button')].filter(b=>b.textContent==='💬').forEach(b=>b.classList.add('fx22chip'));
let cur=LS('fx22_tab')||'video';
const btns={};
TABS.forEach(([k,ic,t])=>{const b=el('button');b.append(el('b',null,ic),el('span',null,t));b.onclick=()=>show(k);btns[k]=b;nav.append(b)});
const cl=el('button');cl.append(el('b',null,'↩'),el('span',null,'Classic'));cl.onclick=()=>{SV('fx22_classic',true);classic()};
document.body.append(nav);
const pv=(document.getElementById('title')||{}).closest?document.getElementById('title').closest('section'):null,wide=()=>matchMedia('(min-width:900px)').matches;
const others=()=>[...(main?main.children:[])].filter(x=>x!==sec&&!(x===pv&&cur!=='video'&&wide())).concat([...sec.children].filter(x=>x!==root));
const isH=x=>x.tagName==='DIV'&&x.style.textTransform==='uppercase';
function apply(){const v=cur==='video';others().forEach(x=>{x.style.display=v?'':'none'});root.style.display=v?'none':'';document.body.classList.toggle('fx22tool',!v&&wide());if(pv)pv.classList.add('fx22pv');
 if(v)return;const qv=(root.querySelector('input[type=search]')||{value:''}).value.trim();
 F.all().forEach(d=>{const ok=!d.dataset.studio&&(qv?(d.dataset.k.toLowerCase().includes(qv.toLowerCase())||(d.textContent||'').toLowerCase().includes(qv.toLowerCase())):(cur==='fav'?favs().includes(d.dataset.k):tabOf(d)===cur));d.style.display=ok?'':'none'});
 [...root.children].forEach(x=>{if(isH(x))x.style.display='none'})}
function show(k){cur=k;SV('fx22_tab',k);Object.keys(btns).forEach(x=>btns[x].classList.toggle('on',x===k));
 if(k==='media'){const d=F.all().find(d=>d.dataset.k.indexOf('Timeline (build')===0);if(d&&!d.dataset.o){d.open=true;d.dataset.o=1}}
 apply();window.scrollTo(0,0)}
root.addEventListener('click',()=>setTimeout(apply,0));root.addEventListener('input',()=>setTimeout(apply,0));
function classic(){document.body.classList.add('fx22off');document.body.style.paddingLeft='0';document.body.style.paddingBottom='';cur='video';
 others().forEach(x=>x.style.display='');root.style.display='';F.all().forEach(d=>d.style.display='');
 [...root.children].forEach(x=>{if(isH(x))x.style.display=''});
 const nb=el('button','position:fixed;left:8px;bottom:70px;z-index:9998','New view');nb.id='fx22back';nb.onclick=()=>{SV('fx22_classic',false);location.reload()};document.body.append(nb)}
[...document.querySelectorAll('button')].forEach(b=>{if(b.textContent==='2 Edit')b.onclick=()=>show('look');if(b.textContent==='3 Add sound')b.onclick=()=>show('sound');if(b.textContent==='4 Go')b.onclick=()=>{show('video');setTimeout(()=>{const g=document.getElementById('go');if(g)g.scrollIntoView({behavior:'smooth'})},50)};if(b.textContent==='1 Pick a video')b.onclick=()=>{show('video');window.scrollTo(0,0)}});
SV('fx22_classic',false);show(cur);
})();
