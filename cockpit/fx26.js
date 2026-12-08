// fx26: keep timeline and favorites on the server so phone, desktop and Claude see the same thing
(function(){
const X=window.FXTL,F=window.FX21;if(!X||!F)return;
let rev=-1,last='';const J=JSON.stringify;
const post=b=>fetch('/api/state_put',{method:'POST',headers:{'Content-Type':'application/json'},body:J(b)}).then(r=>r.json()).then(r=>{if(r&&r.rev>=0)rev=r.rev;return r}).catch(()=>{});
function adopt(s){let ch=false;
 if(s.tl&&J(s.tl)!==J(X.get())){X.set(s.tl);ch=true}
 if(s.fav&&F.setFav&&J(s.fav)!==J(F.getFav())){F.setFav(s.fav)}
 if(s.tl)last=J(s.tl);
 if(ch){if(window.FX20H)FX20H.reset();try{localStorage.setItem('fx_tl',J(s.tl))}catch(e){}if(window.FX20R)window.FX20R();X.rebuild()}}
window.FXSYNC={put:post,tl(){const t=J(X.get());if(t!==last&&rev>=0){last=t;post({tl:X.get()})}}};
async function pull(first){try{const s=await (await fetch('/api/state')).json();
 if(first){rev=s.rev||0;if(s.rev>0)adopt(s);else{const t=X.get();if(t&&(t.clips||[]).length){last=J(t);post({tl:t,fav:F.getFav()})}else post({fav:F.getFav()})}}
 else if((s.rev||0)>rev){rev=s.rev;adopt(s)}}catch(e){}}
pull(true);setInterval(()=>pull(false),4000);
})();
