/* Video Cockpit: visual timeline (drag to trim, move and reorder; sounds below the pictures) */
(function(){
const I=window.FXI;if(!I||!window.FXTL)return;
const {h,rng,root,stageBox}=I;const X0=window.FXTL,J=JSON.stringify,HS={u:[],r:[],cur:J(X0.get())};
const snapH=()=>{const t=J(X0.get());if(t!==HS.cur){HS.u.push(HS.cur);if(HS.u.length>60)HS.u.shift();HS.r=[];HS.cur=t}};
const X={get:X0.get,set:X0.set,rebuild:X0.rebuild,save(){snapH();X0.save()}};
window.FX20H={reset(){HS.u=[];HS.r=[];HS.cur=J(X0.get())}};
const libs=k=>(typeof lib!=='undefined'&&lib[k])||[];
const d=h('details');d.append(h('summary',{textContent:'Visual timeline (drag to trim, move and reorder)'}));root.insertBefore(d,stageBox);
const U={pps:40,snap:true,ph:0,sel:'',drag:null};const body=h('div',{className:'fxbody'});d.append(body);
const r1=v=>Math.round(v*10)/10;
function lay(){const T=X.get(),out=[];T.clips.forEach((c,i)=>{const img=c.kind==='image',len=img?Math.max(.5,+c.dur||4):Math.max(.3,(+c.end||0)-(+c.start||0));let g=0;
  if(i>0){const t=c.trans||(T.xf>0?'fade':'cut'),dd='tdur' in c?+c.tdur:(+T.xf||0);if(t!=='cut'&&dd>=.05)g=Math.min(dd,out[i-1].len/2.2,len/2.2)}
  const s=i?out[i-1].e-g:0;out.push({i,c,len,s,e:s+len,img})});return out}
const aud=()=>{const T=X.get();return T.audio=T.audio||[]};
function points(skip){const p=[0,U.ph];lay().forEach(x=>{if('v'+x.i!==skip)p.push(x.s,x.e)});aud().forEach((a,i)=>{if('a'+i!==skip){p.push(+a.start||0);if(+a.end>0)p.push(+a.end)}});return p}
const snapT=(t,pts)=>{if(!U.snap)return Math.max(0,t);let b=t,m=8/U.pps;pts.forEach(p=>{if(Math.abs(p-t)<m){m=Math.abs(p-t);b=p}});return Math.max(0,b)};
const ck=(t,o,k)=>{const c=h('input',{type:'checkbox',checked:!!o[k]});c.onchange=()=>{o[k]=c.checked;X.save()};return h('label',{className:'fxr'},c,h('span',{textContent:t}))};
function mk(x0,x1,top,hh,col,txt,id){const e=h('div',{textContent:txt,style:'position:absolute;left:'+x0+'px;top:'+top+'px;width:'+Math.max(26,x1-x0)+'px;height:'+hh+'px;background:'+col+';border:2px solid '+(U.sel===id?'#fff':'#0006')+';border-radius:5px;overflow:hidden;white-space:nowrap;font-size:11px;color:#fff;line-height:'+(hh-4)+'px;padding:0 14px;box-sizing:border-box;cursor:grab;user-select:none;touch-action:none'});
  if(U.drag&&U.drag.id===id){e.style.transform='translateX('+U.drag.dx+'px)';e.style.zIndex='5';e.style.opacity='.8'}
  const pin=st=>{const g=h('div',{style:'position:absolute;'+(st?'left':'right')+':-18px;width:36px;'+(st?'top':'bottom')+':-26px;height:'+(26+hh/2)+'px;touch-action:none;cursor:ew-resize;z-index:4'});
   g.append(h('div',{style:'position:absolute;left:16px;width:4px;background:#fff;'+(st?'top:20px;bottom:0':'top:0;bottom:20px')}),h('div',{style:'position:absolute;left:10px;width:16px;height:16px;border-radius:50%;background:#fff;border:2px solid #222;box-sizing:border-box;'+(st?'top:4px':'bottom:4px')}));
   g.onpointerdown=ev=>go(ev,st?'l':'r',id);return g};
  const tx=e.textContent;e.textContent='';e.style.overflow='visible';e.style.padding='0';e.append(h('div',{textContent:tx,style:'position:absolute;left:0;top:0;right:0;bottom:0;overflow:hidden;border-radius:4px;padding:0 22px;white-space:nowrap'}),pin(true),pin(false));e.onpointerdown=ev=>{if(ev.target===e)go(ev,'m',id)};return e}
function mkT(x0,w,top,hh,id,txt){const e=h('div',{textContent:txt,style:'position:absolute;left:'+x0+'px;top:'+top+'px;width:'+w+'px;height:'+hh+'px;background:repeating-linear-gradient(135deg,#ffd54a,#ffd54a 6px,#c9a000 6px,#c9a000 12px);border:2px solid '+(U.sel===id?'#fff':'#0008')+';border-radius:4px;overflow:hidden;white-space:nowrap;font-size:10px;color:#000;line-height:'+(hh-4)+'px;padding:0 12px;box-sizing:border-box;z-index:4;cursor:pointer;user-select:none;touch-action:none'});
  const pin=(st,m)=>{const g=h('div',{style:'position:absolute;'+(st?'left':'right')+':-18px;width:36px;'+(st?'top':'bottom')+':-26px;height:'+(26+hh/2)+'px;touch-action:none;cursor:ew-resize;z-index:4'});
   g.append(h('div',{style:'position:absolute;left:16px;width:4px;background:#fff;'+(st?'top:20px;bottom:0':'top:0;bottom:20px')}),h('div',{style:'position:absolute;left:10px;width:16px;height:16px;border-radius:50%;background:#fff;border:2px solid #222;box-sizing:border-box;'+(st?'top:4px':'bottom:4px')}));
   g.onpointerdown=ev=>go(ev,m,id);return g};
  const tx=e.textContent;e.textContent='';e.style.overflow='visible';e.style.padding='0';e.append(h('div',{textContent:tx,style:'position:absolute;left:0;top:0;right:0;bottom:0;overflow:hidden;border-radius:3px;padding:0 20px;white-space:nowrap'}),pin(true,'tl'),pin(false,'tr'));e.onpointerdown=ev=>{if(ev.target===e)go(ev,'s',id)};return e}
function toolbar(){const A=aud(),sn=h('input',{type:'checkbox',checked:U.snap});sn.onchange=()=>{U.snap=sn.checked};
 const addB=()=>{const T=X.get(),L=lay(),n=L.filter(x=>x.s+x.len/2<U.ph).length;T.clips.splice(n,0,{kind:'image',file:'__blank__',color:'#000000',dur:2,motion:'none',fit:'fit',trans:'cut',tdur:0});U.sel='v'+n;X.save();render();X.rebuild()};
 const add=(kind,file,vol,loop,fade,en)=>()=>{A.push({kind,file:'',start:r1(U.ph),end:en?r1(U.ph+2):0,vol,loop,fade,duck:false});U.sel='a'+(A.length-1);X.save();render()};
 return h('div',{className:'fxr'},h('button',{textContent:'Zoom -',onclick:()=>{U.pps=Math.max(8,U.pps/1.4);render()}}),h('button',{textContent:'Fit',onclick:()=>{const L=lay(),t=L.length?L[L.length-1].e:10;U.pps=Math.max(8,Math.min(240,(innerWidth-50)/Math.max(t,5)));render()}}),h('button',{textContent:'Zoom +',onclick:()=>{U.pps=Math.min(240,U.pps*1.4);render()}}),
  h('label',{className:'fxr'},sn,h('span',{textContent:'Edges snap together'})),h('button',{textContent:'+ Music at the red line',onclick:add('music','',-18,true,1.5)}),h('button',{textContent:'+ Sound at the red line',onclick:add('sfx','',0,false,0.05)}),h('button',{textContent:'+ Empty block (pictures)',onclick:addB}),h('button',{textContent:'+ Empty space (sounds)',onclick:add('sfx','',0,false,0.05,1)}))}
function ruler(tot){const ru=h('div',{style:'height:22px;position:relative;border-bottom:1px solid #444;cursor:pointer'}),st=U.pps>=100?1:U.pps>=40?2:U.pps>=20?5:10;
 for(let t=0;t<=tot;t+=st)ru.append(h('div',{textContent:t+'s',style:'position:absolute;left:'+t*U.pps+'px;top:2px;font-size:10px;color:#999;border-left:1px solid #555;padding-left:2px;height:18px'}));
 ru.onpointerdown=e=>{const rc=ru.getBoundingClientRect();U.ph=r1(Math.max(0,(e.clientX-rc.left)/U.pps));render()};return ru}
const FPSC={};
const fpsOf=()=>{try{const k=U.sel&&U.sel[0]==='v'?X.get().clips[+U.sel.slice(1)]:null;return k&&k.kind!=='image'&&FPSC[k.file]>0?FPSC[k.file]:30}catch(e){return 30}};
function bgV(x,e){const c=x.c,sh='0 0 3px #000,0 0 3px #000,0 0 5px #000';e.style.textShadow=sh;
 if(x.img){if(c.file==='__blank__')e.style.background=c.color||'#000';else if(c.file)e.style.background='url(/api/pic?file='+encodeURIComponent(c.file)+'&w=240) center/cover'}
 else if(c.file){e.style.background='url(/api/frame?file='+encodeURIComponent(c.file)+'&t='+(Math.round((+c.start||0)*10)/10)+'&w=240) center/cover';
  if(FPSC[c.file]===undefined){FPSC[c.file]=0;fetch('/api/vinfo?file='+encodeURIComponent(c.file)).then(r=>r.json()).then(j=>{FPSC[c.file]=+j.fps||30}).catch(()=>{})}}
 return e}
function bgA(a,col,e){if(a.file){e.style.backgroundColor=col;e.style.backgroundImage='url(/api/wave?kind=music&file='+encodeURIComponent(a.file)+')';e.style.backgroundSize='100% 100%';e.style.backgroundBlendMode='screen';e.style.textShadow='0 0 3px #000,0 0 3px #000'}return e}
function render(){if(PL.on)PL.cur='';body.innerHTML='';const T=X.get(),L=lay(),A=aud();
 const tot=Math.max(12,...L.map(x=>x.e),...A.map(a=>+a.end||0),...A.map(a=>(+a.start||0)+4))+3,W=Math.ceil(tot*U.pps);
 const wrap=h('div',{style:'padding:0 22px;box-sizing:border-box;overflow-x:auto;border:1px solid #444;border-radius:6px;background:#161616'}),inn=h('div',{style:'position:relative;width:'+W+'px'});inn.append(ruler(tot));
 let y=22;const lane=(title,h0)=>{const l=h('div',{style:'position:absolute;left:0;top:'+y+'px;width:'+W+'px;height:'+h0+'px;border-bottom:1px solid #333'});l.append(h('div',{textContent:title,style:'position:sticky;left:4px;font-size:10px;color:#888;display:inline-block;padding:0 4px;background:#161616cc;z-index:6'}));inn.append(l);const t=y;y+=h0;return t};
 const vy=lane('Pictures and clips (yellow = transitions, pull the edges to resize)',90);
 L.forEach(x=>inn.append(bgV(x,mk(x.s*U.pps,x.e*U.pps,vy+22,44,x.img?(x.c.file==='__blank__'?'#666':'#2a8a4a'):'#2a62c9',x.img&&x.c.file==='__blank__'?'Empty block':(x.img?'Picture ':'Clip ')+(x.i+1)+(x.img?'':' '+x.c.file),'v'+x.i))));
 const ty=lane('Transitions (pull a dot to make it longer or shorter)',90);
 L.forEach(x=>{if(x.i<1)return;const g=L[x.i-1].e-x.s,t=x.c.trans||(T.xf>0?'fade':'cut'),nm=((window.FX_TRS||[]).find(z=>z[0]===t)||[0,t])[1];
  inn.append(mkT(x.s*U.pps-(g<.05?8:0),g<.05?16:Math.max(g*U.pps,22),ty+22,44,'t'+x.i,g<.05?'':nm))});
 const rows=(kind,title,col)=>{const items=A.map((a,i)=>({a,i})).filter(o=>(o.a.kind||'music')===kind),ends=[];
  const pl=items.map(o=>{const s=+o.a.start||0,e=+o.a.end>0?+o.a.end:(kind==='sfx'?s+1.5:tot-1);let r=ends.findIndex(v=>v<=s+.01);if(r<0){r=ends.length;ends.push(0)}ends[r]=e;return{o,s,e,r}});
  const ly=lane(title,Math.max(1,ends.length)*48+30);pl.forEach(p=>inn.append(bgA(p.o.a,col,mk(p.s*U.pps,p.e*U.pps,ly+22+p.r*48,24,col,(p.o.a.file||'Empty space')+(+p.o.a.end>0||kind==='sfx'?'':'  (to the end)'),'a'+p.o.i))))};
 rows('music','Music','#8a3ac9');rows('sfx','Sounds','#c9792a');inn.style.height=y+'px';
 inn.append(h('div',{className:'fx20ph',style:'position:absolute;left:'+U.ph*U.pps+'px;top:0;height:'+y+'px;width:2px;background:#f33;pointer-events:none;z-index:7'}));wrap.append(inn);
 body.append(h('div',{className:'mut',textContent:'Drag the white edges to trim. Drag a block to move it (clips and pictures swap places). Pull a yellow transition wider or narrower. Tap the ruler to place the red line. Tap a block for details. Red line at '+r1(U.ph)+'s.'}),toolbar(),editBar(),pvEl(),nudgeBar(),wrap);detail(body)}
function go(ev,mode,id){ev.preventDefault();ev.stopPropagation();const T=X.get(),A=aud(),L=lay(),x0=ev.clientX,pts=points(id),k=id[0],idx=+id.slice(1);U.sel=id;U.edge=mode==='s'?'tr':mode;
 const o=k==='v'?L[idx]:null,a=k==='a'?A[idx]:null,pv=k==='t'?L[idx-1]:null,it=k==='t'?L[idx]:null;
 const s0=o?{cs:+o.c.start||0,s:o.s,len:o.len}:a?{st:+a.start||0,en:+a.end||0}:{g:Math.max(0,pv.e-it.s),cap:Math.min(3,pv.len/2.2,it.len/2.2)};
 const te=a?(s0.en>0?s0.en:s0.st+1.5):0;let moved=false;
 const mv=e=>{const dx=e.clientX-x0,dt=dx/U.pps;if(Math.abs(dx)>3)moved=true;if(!moved)return;
  if(k==='v'){
   if(mode==='r'){const nl=Math.max(.3,r1(snapT(s0.s+Math.max(.3,s0.len+dt),pts)-s0.s));o.c.kind==='image'?o.c.dur=Math.min(120,Math.max(.5,nl)):o.c.end=r1(s0.cs+nl)}
   else if(mode==='l'){const nl=Math.max(.3,s0.len-dt),dl=s0.len-nl;if(o.c.kind==='image')o.c.dur=Math.max(.5,r1(nl));else o.c.start=Math.max(0,r1(s0.cs+dl))}
   else U.drag={id,dx};
  }else if(k==='a'){
   if(mode==='m'){const ln=s0.en>0?s0.en-s0.st:0;let ns=snapT(s0.st+dt,pts);if(ln>0){const ne=snapT(s0.en+dt,pts);if(Math.abs(ne-(s0.en+dt))<Math.abs(ns-(s0.st+dt)))ns=Math.max(0,ne-ln)}a.start=r1(ns);if(ln>0)a.end=r1(ns+ln)}
   else if(mode==='l')a.start=r1(Math.min(snapT(s0.st+dt,pts),te-.2));
   else a.end=r1(Math.max((+a.start||0)+.2,snapT(te+dt,pts)));
  }else if(mode!=='s'){const ng=Math.max(0,Math.min(s0.cap,s0.g+(mode==='tr'?dt:-dt))),c=it.c;
   if(ng<.1){if(c.trans&&c.trans!=='cut')c.trans0=c.trans;c.trans='cut';c.tdur=0}else{if(!c.trans||c.trans==='cut')c.trans=c.trans0||'fade';c.tdur=r1(ng)}}
  render()};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);removeEventListener('pointercancel',up);
  if(k==='v'&&mode==='m'&&U.drag&&moved){const cx=s0.s+s0.len/2+U.drag.dx/U.pps,n=L.filter(x=>x.i!==idx&&x.s+x.len/2<cx).length;if(n!==idx){const [c]=T.clips.splice(idx,1);T.clips.splice(n,0,c);U.sel='v'+n}}
  U.drag=null;X.save();render();X.rebuild()};
 addEventListener('pointermove',mv);addEventListener('pointerup',up);addEventListener('pointercancel',up)}
const STEP=()=>{try{return Math.max(1,+(localStorage.getItem('fx_step')||1))}catch(e){return 1}};
const PL={on:false,t0:0,raf:0,cur:'',aud:{},last:0,btn:null};let pvV=null,pvI=null,pvW=null;
function pvEl(){if(!pvW){pvW=h('div',{style:'background:#000;height:22vh;max-height:240px;display:none;position:relative;margin:6px 0;border-radius:6px;overflow:hidden'});pvV=h('video',{style:'width:100%;height:100%;object-fit:contain;display:none',playsInline:true});pvI=h('div',{style:'position:absolute;left:0;top:0;right:0;bottom:0;background-position:center;background-size:contain;background-repeat:no-repeat;display:none'});pvW.append(pvV,pvI)}return pvW}
function stopTL(){PL.on=false;cancelAnimationFrame(PL.raf);if(pvV)pvV.pause();Object.values(PL.aud).forEach(a=>a.pause());PL.aud={};PL.cur='';if(pvW)pvW.style.display='none';if(PL.btn)PL.btn.textContent='▶ Play'}
function playTL(){if(PL.on){stopTL();return}const L=lay();if(!L.length)return;const tot=L[L.length-1].e;PL.on=true;pvEl().style.display='block';if(PL.btn)PL.btn.textContent='⏸ Stop';const tt=U.ph>=tot-.2?0:U.ph;PL.t0=performance.now()-tt*1000;PL.last=tt;U.ph=tt;
 const loop=()=>{if(!PL.on)return;if(Math.abs(U.ph-PL.last)>.05)PL.t0=performance.now()-U.ph*1000;const t=(performance.now()-PL.t0)/1000;U.ph=PL.last=t;
  const L2=lay(),tot2=L2.length?L2[L2.length-1].e:0;if(t>=tot2){stopTL();return}
  let cur=null;L2.forEach(x=>{if(x.s<=t&&t<x.e)cur=x});
  if(cur){const c=cur.c,key=cur.i+'|'+c.file+'|'+(c.start||'')+(c.color||'');
   if(key!==PL.cur){PL.cur=key;
    if(c.kind==='image'){pvV.pause();pvV.style.display='none';pvI.style.display='block';pvI.style.backgroundImage=c.file==='__blank__'?'none':'url(/api/pic?file='+encodeURIComponent(c.file)+'&w=640)';pvI.style.backgroundColor=c.file==='__blank__'?(c.color||'#000'):'#000'}
    else{pvI.style.display='none';pvV.style.display='block';pvV.src='/media/in/'+encodeURIComponent(c.file)+'#t='+((+c.start||0)+(t-cur.s));pvV.play().catch(()=>{})}}}
  aud().forEach((a,i)=>{if(!a.file)return;const st=+a.start||0,en=+a.end>0?+a.end:tot2,on=t>=st&&t<en;let e2=PL.aud[i];
   if(on&&!e2){e2=PL.aud[i]=new Audio('/media/music/'+encodeURIComponent(a.file));e2.loop=!!a.loop;e2.volume=Math.max(0,Math.min(1,Math.pow(10,(+a.vol||0)/20)));try{e2.currentTime=Math.max(0,t-st)}catch(e){}e2.play().catch(()=>{})}
   else if(!on&&e2){e2.pause();delete PL.aud[i]}});
  const ph=document.querySelector('.fx20ph');if(ph)ph.style.left=t*U.pps+'px';PL.raf=requestAnimationFrame(loop)};
 PL.raf=requestAnimationFrame(loop)}
function histGo(back){const from=back?HS.u:HS.r,to=back?HS.r:HS.u;if(!from.length)return;to.push(HS.cur);HS.cur=from.pop();X0.set(JSON.parse(HS.cur));X0.save();U.sel='';render();X.rebuild()}
function splitAt(){const T=X.get(),L=lay();let o=U.sel[0]==='v'?L[+U.sel.slice(1)]:null;if(!o||U.ph<=o.s+.1||U.ph>=o.e-.1)o=L.find(x=>U.ph>x.s+.1&&U.ph<x.e-.1);if(!o)return;
 const d=U.ph-o.s,c=o.c,n=JSON.parse(J(c));
 if(c.kind==='image'){c.dur=Math.round(d*1000)/1000;n.dur=Math.round((o.len-d)*1000)/1000}else{const m=(+c.start||0)+d;n.start=Math.round(m*1000)/1000;c.end=n.start}
 n.trans='cut';n.tdur=0;T.clips.splice(o.i+1,0,n);U.sel='v'+(o.i+1);X.save();render();X.rebuild()}
function dupSel(){if(!U.sel)return;const T=X.get(),A=aud(),k=U.sel[0],i=+U.sel.slice(1);
 if(k==='v'){const c=T.clips[i];if(!c)return;const n=JSON.parse(J(c));n.trans='cut';n.tdur=0;T.clips.splice(i+1,0,n);U.sel='v'+(i+1)}
 else if(k==='a'){const a=A[i];if(!a)return;const n=JSON.parse(J(a)),ln=+a.end>0?a.end-a.start:1.5;n.start=Math.round(((+a.start||0)+ln)*10)/10;if(+a.end>0)n.end=Math.round((n.start+ln)*10)/10;A.push(n);U.sel='a'+(A.length-1)}
 else return;X.save();render();X.rebuild()}
function editBar(){const b=(t,f,dis)=>h('button',{textContent:t,onclick:f,style:'padding:8px 10px'+(dis?';opacity:.4':'')});
 return h('div',{className:'fxr',style:'gap:6px;flex-wrap:wrap;margin:6px 0'},b('↶ Undo',()=>histGo(true),!HS.u.length),b('↷ Redo',()=>histGo(false),!HS.r.length),b('✂ Split at red line',splitAt),b('⧉ Duplicate',dupSel),(()=>{const pb=b(PL.on?'⏸ Stop':'▶ Play',playTL);PL.btn=pb;return pb})())}
function nudge(dir){const T=X.get(),A=aud(),L=lay(),k=U.sel[0],i=+U.sel.slice(1),E=U.edge||'m',dt=dir*STEP()/fpsOf(),r3=x=>Math.round(x*1000)/1000;
 if(k==='v'){const o=L[i];if(!o)return;const c=o.c;
  if(E==='m'){const n=i+dir;if(n<0||n>=T.clips.length)return;const [q]=T.clips.splice(i,1);T.clips.splice(n,0,q);U.sel='v'+n}
  else if(E==='r'){c.kind==='image'?c.dur=Math.max(.5,r3((+c.dur||4)+dt)):c.end=r3(Math.max((+c.start||0)+.3,(+c.end||0)+dt))}
  else{c.kind==='image'?c.dur=Math.max(.5,r3((+c.dur||4)-dt)):c.start=r3(Math.min((+c.end||0)-.3,Math.max(0,(+c.start||0)+dt)))}}
 else if(k==='a'){const a=A[i];if(!a)return;const st=+a.start||0,en=+a.end||0;
  if(E==='m'){a.start=r3(Math.max(0,st+dt));if(en>0)a.end=r3(Math.max(.1,en+dt))}
  else if(E==='l')a.start=r3(Math.max(0,Math.min(st+dt,(en>0?en:st+1.5)-.1)));
  else a.end=r3(Math.max(st+.1,(en>0?en:st+1.5)+dt))}
 else{const c=T.clips[i],pv=L[i-1],it=L[i];if(!c||!pv)return;const g0=Math.max(0,pv.e-it.s),cap=Math.min(3,pv.len/2.2,it.len/2.2),sg=(E==='tr'?1:-1)*dir;let ng=Math.max(0,Math.min(cap,g0+sg*STEP()/fpsOf()));if(g0<.1&&sg>0&&ng>0&&ng<.1)ng=.1;
  if(ng<.1){if(c.trans&&c.trans!=='cut')c.trans0=c.trans;c.trans='cut';c.tdur=0}else{if(!c.trans||c.trans==='cut')c.trans=c.trans0||'fade';c.tdur=r3(ng)}}
 X.save();render();X.rebuild()}
function nudgeBar(){const bar=h('div',{className:'fxr',style:'gap:8px;align-items:center;margin:6px 0;flex-wrap:wrap'});if(!U.sel)return bar;
 const k=U.sel[0],E=U.edge||'m',nm=k==='t'?(E==='tl'?'left edge of transition':'right edge of transition'):(E==='l'?'start':E==='r'?'end':(k==='v'?'whole block (swaps place)':'whole sound'));
 const sel=h('select');[1,2,3,5,10,15,30,60].forEach(n=>sel.append(h('option',{value:n,textContent:n+(n===1?' frame':' frames')})));sel.value=STEP();sel.onchange=()=>{try{localStorage.setItem('fx_step',sel.value)}catch(e){}render()};
 const b=(t,d)=>h('button',{textContent:t,style:'font-size:22px;min-width:58px;padding:6px 10px',onclick:()=>nudge(d)});
 bar.append(h('span',{textContent:'Fine adjust '+nm,style:'font-size:12px;color:#ccc'}),b('◀',-1),b('▶',1),h('span',{textContent:'Jump',style:'font-size:12px'}),sel,h('span',{textContent:'('+Math.round(fpsOf())+' frames = 1 sec)',style:'font-size:11px;color:#888'}));return bar}
function detail(p){if(!U.sel)return;const T=X.get(),A=aud(),k=U.sel[0],i=+U.sel.slice(1),box=h('div',{className:'fxitem'});
 const num=(lab,o,key,st)=>{const n=h('input',{type:'number',value:o[key]??0,step:st||0.1,style:'width:90px'});n.onchange=()=>{o[key]=+n.value||0;X.save();render();X.rebuild()};return h('label',{className:'fxr'},h('span',{textContent:lab}),n)};
 const rm=fn=>h('button',{textContent:'Remove',onclick:()=>{fn();U.sel='';X.save();render();X.rebuild()}});
 if(k==='v'){const c=T.clips[i];if(!c)return;box.append(h('b',{textContent:(c.kind==='image'?(c.file==='__blank__'?'Empty block ':'Picture '):'Clip ')+(i+1)}),...(c.kind==='image'?[num('Shows for (sec)',c,'dur',.5),...(c.file==='__blank__'?[(()=>{const k=h('input',{type:'color',value:c.color||'#000000'});k.onchange=()=>{c.color=k.value;X.save();render();X.rebuild()};return h('label',{className:'fxr'},h('span',{textContent:'Color'}),k)})()]:[])]:[num('Starts at (sec in the video)',c,'start'),num('Ends at (sec in the video)',c,'end')]),rm(()=>T.clips.splice(i,1)))}
 else if(k==='t'){const c=T.clips[i];if(!c)return;const s=h('select');(window.FX_TRS||[]).forEach(([v,t])=>s.append(h('option',{value:v,textContent:t})));s.value=c.trans||(T.xf>0?'fade':'cut');
  s.onchange=()=>{c.trans=s.value;if(!(+c.tdur>0))c.tdur=0.8;X.save();render();X.rebuild()};
  box.append(h('b',{textContent:'Transition into '+(c.kind==='image'?'picture ':'clip ')+(i+1)}),h('label',{className:'fxr'},h('span',{textContent:'Effect'}),s),num('Length (sec)',c,'tdur'))}
 else{const a=A[i];if(!a)return;const s=h('select');s.append(h('option',{value:'',textContent:'Pick a sound'}));libs('music').forEach(n=>s.append(h('option',{textContent:n})));s.value=a.file||'';s.onchange=()=>{a.file=s.value;X.save();render()};
  box.append(h('b',{textContent:a.kind==='sfx'?'Sound':'Music'}),h('label',{className:'fxr'},h('span',{textContent:'File'}),s),num('Starts at (sec)',a,'start'),num('Stops at (sec, 0 = to the end)',a,'end'),rng('How loud (dB)',a,'vol',-40,6,1,a.kind==='sfx'?0:-18),ck('Repeat if shorter',a,'loop'),ck('Dip under the video sound',a,'duck'),rm(()=>A.splice(i,1)),h('button',{textContent:'Remove and close the gap',onclick:()=>{const st=+a.start||0,ln=+a.end>0?a.end-st:0;A.splice(i,1);if(ln>0)A.forEach(z=>{if((z.kind||'music')===(a.kind||'music')&&(+z.start||0)>=st+ln-.01){z.start=Math.max(0,Math.round((z.start-ln)*10)/10);if(+z.end>0)z.end=Math.max(.1,Math.round((z.end-ln)*10)/10)}});U.sel='';X.save();render();X.rebuild()}}))}
 p.append(box)}
window.FX20BODY=body;window.FX20R=render;d.remove();
})();
