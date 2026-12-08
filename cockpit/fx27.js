(function(){
const $=id=>document.getElementById(id);
function lib(){const card=$('libinfo')&&$('libinfo').closest('.card');if(!card||card.dataset.fx27)return;card.dataset.fx27=1;
 const d=document.createElement('details');const s=document.createElement('summary');s.textContent='Your library (intros, outros, B-roll, photos)';s.style.cssText='cursor:pointer;font-weight:600';
 const h2=card.querySelector('h2');if(h2)h2.remove();while(card.firstChild)d.append(card.firstChild);d.prepend(s);card.append(d)}
function big(){const b=$('tbtn');if(b&&!b.dataset.fx27){b.dataset.fx27=1;b.style.cssText+=';font-size:18px;padding:14px 18px;width:100%;margin-top:6px'}}
function go(){setTimeout(()=>{const t=$('title');if(t)t.scrollIntoView({behavior:'smooth',block:'start'})},350)}
function start(){lib();big();
 if(typeof window.pick==='function'&&!window.pick.fx27){const o=window.pick;window.pick=function(){const r=o.apply(this,arguments);go();return r};window.pick.fx27=1}}
setTimeout(start,600);setTimeout(start,2000);
})();
