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
;(function(){
var css=document.createElement("style");
css.textContent="header button{height:42px;padding:0 12px;font-size:14px;white-space:nowrap;margin:0!important;min-width:96px}#fmic{right:76px!important;bottom:var(--fxlift,84px)!important}@media(max-width:700px){header{flex-wrap:wrap;row-gap:8px}header h1{flex:1 1 100%;white-space:nowrap}header button{flex:1 1 0;min-width:0}header #top{order:9;flex:1 1 100%;font-size:12px}header #top:empty{display:none}}";
document.head.append(css);
function lift(){var n=document.getElementById("fx22nav"),h=(n&&n.offsetHeight)||0,b=(h+14)+"px";
document.documentElement.style.setProperty("--fxlift",b);
document.querySelectorAll("button").forEach(function(x){if(x.textContent==="💬"&&x.style.position==="fixed")x.style.bottom=b});}
[0,400,1500,3500].forEach(function(t){setTimeout(lift,t)});addEventListener("resize",lift);
})();
;(function(){
var css=document.createElement("style");
css.textContent="#fmic{right:10px!important;width:40px!important;height:40px!important;font-size:18px!important;padding:0!important}.fx29chip{display:none!important}#fx29tab{position:fixed;left:50%;transform:translateX(-50%);z-index:9999;width:60px;height:20px;padding:0;border-radius:8px 8px 0 0;border:1px solid #555;border-bottom:0;background:#2c313a;color:#cfd3da;font-size:11px;line-height:18px;display:none}";
document.head.append(css);
var tab=document.createElement("button");tab.id="fx29tab";tab.textContent="▲";tab.title="Ask Claude";document.body.append(tab);
function chipEl(){var f=null;document.querySelectorAll("button").forEach(function(x){if(x.textContent==="💬"&&x.style.position==="fixed"){x.classList.add("fx29chip");f=x}});return f}
tab.onclick=function(){var c=chipEl();if(c)c.click()};
function sync(){var c=chipEl(),n=document.getElementById("fx22nav"),h=(n&&n.offsetHeight)||0;tab.style.bottom=h+"px";tab.style.display=(c&&c.style.display==="block")?"block":"none"}
setInterval(sync,500);sync();
})();
;(function(){
var css=document.createElement("style");
css.textContent="#fmic{bottom:128px!important}.fx24go{bottom:var(--fxlift,76px)!important}#fx30t{position:fixed;left:10px;right:60px;bottom:176px;z-index:9997;background:#3a2a2a;color:#fff;border-radius:8px;padding:8px 12px;font-size:13px;display:none}";
document.head.append(css);
var t=document.createElement("div");t.id="fx30t";document.body.append(t);var tm;
function show(s,ms){t.textContent=s;t.style.display="block";clearTimeout(tm);if(ms)tm=setTimeout(function(){t.style.display="none"},ms)}
var o={childList:true,characterData:true,subtree:true},rm=document.getElementById("rmsg"),fm=document.getElementById("fmic");
if(rm)new MutationObserver(function(){var s=rm.textContent;if(s&&/^(Mic problem|The mic needs|Tap a text box)/.test(s))show(s,8000)}).observe(rm,o);
if(fm)new MutationObserver(function(){if(fm.textContent==="⏹")show("Listening... speak, then tap the square to finish",0);else if(t.textContent.indexOf("Listening")===0)t.style.display="none"}).observe(fm,o);
})();
;(function(){
var fm=document.getElementById("fmic");if(!fm)return;
new MutationObserver(function(){var s=fm.textContent;
if(s==="⏹"){fm.textContent="■";return}
if(s==="■"){fm.style.setProperty("background","#e5534b","important");fm.style.setProperty("border-color","#e5534b","important")}
else{fm.style.removeProperty("background");fm.style.removeProperty("border-color")}
}).observe(fm,{childList:true,characterData:true,subtree:true});
})();
;(function(){var s=document.createElement("style");s.textContent=".fx24go{padding:8px 14px!important;font-size:14px!important}";document.head.append(s)})();
;(function(){var s=document.createElement("style");s.textContent="#fmic{bottom:var(--fxmic,118px)!important}";document.head.append(s)})();
;(function(){var s=document.createElement("style");s.textContent="#fx30t{left:auto!important;right:10px!important;max-width:70vw;bottom:170px!important}";document.head.append(s);
var tp=document.getElementById("top");if(tp)new MutationObserver(function(){var v=tp.textContent;if(v&&v.indexOf("Uploading")!==0)setTimeout(function(){if(tp.textContent===v)tp.textContent=""},6000)}).observe(tp,{childList:true,characterData:true,subtree:true});
})();
;(function(){
var st=document.createElement("style");st.textContent="#fmic{z-index:9997!important}";document.head.append(st);
function bar(){var t=document.querySelector('textarea[placeholder^="Type to Claude"]');return t?t.parentElement:null}
function adj(){var b=bar(),n=document.getElementById("fx22nav"),nh=(n&&n.offsetHeight)||0,base=nh+14;
if(b&&getComputedStyle(b).display!=="none"){var top=b.getBoundingClientRect().top;if(top>0)base=Math.max(base,Math.round(innerHeight-top)+10)}
base=Math.min(base,Math.round(innerHeight*0.5));
var r=document.documentElement.style;r.setProperty("--fxlift",base+"px");r.setProperty("--fxmic",(base+42)+"px");
var t=document.getElementById("fx30t");if(t)t.style.setProperty("bottom",(base+94)+"px","important")}
setInterval(adj,400);adj();
})();
;(function(){
var $=function(i){return document.getElementById(i)};
var box=document.createElement("div"),tx=document.createElement("div"),bar=document.createElement("div"),fill=document.createElement("div"),ht;
box.style.cssText="position:fixed;top:8px;left:10px;right:10px;z-index:10001;background:#1d2026;border:1px solid #4f8cff;border-radius:10px;padding:10px 12px;font-size:14px;color:#e8eaed;display:none;box-shadow:0 2px 10px #000a";
bar.style.cssText="height:8px;background:#2c313a;border-radius:4px;margin-top:8px;overflow:hidden";fill.style.cssText="height:100%;width:0;background:#4f8cff";
bar.append(fill);box.append(tx,bar);document.body.append(box);window.fx40box=box;
function msg(s,p,ms,er){clearTimeout(ht);box.style.display="block";box.style.borderColor=er?"#e5534b":"#4f8cff";tx.textContent=s;bar.style.display=p==null?"none":"block";if(p!=null)fill.style.width=p+"%";if(ms)ht=setTimeout(function(){box.style.display="none"},ms)}
function hook(){var pk=$("picker");if(!pk)return;pk.multiple=true;pk.onchange=function(e){var inp=e.target,fs=[].slice.call(inp.files),ix=0,tot=fs.length;if(!tot)return;(function nx(){if(ix>=tot){inp.value="";return}var f=fs[ix++],lb=tot>1?" ("+ix+"/"+tot+")":"";
var kind=(typeof upKind!=="undefined")?upKind:"in",x=new XMLHttpRequest();
x.open("POST","/api/upload?kind="+kind+"&name="+encodeURIComponent(f.name));
msg("Uploading "+f.name+lb+" 0%",0);
x.upload.onprogress=function(v){if(v.lengthComputable){var p=Math.round(v.loaded*100/v.total);msg("Uploading "+f.name+lb+" "+p+"%",p)}};
x.onerror=function(){msg("Upload failed: lost connection",null,4000,1);setTimeout(nx,1500)};
x.onload=function(){var r={};try{r=JSON.parse(x.responseText)}catch(z){r={error:"bad reply"}}
if(r.error){var ex=(f.name.split(".").pop()||"").toLowerCase();msg(/right kind/.test(r.error)?("Not a video type I can use (."+ex+"). Use mp4, mov, mkv, webm, avi or m4v."):("Upload failed: "+r.error),null,4000,1);setTimeout(nx,1500);return}
msg("Uploaded "+r.name+lb,100,3000);
if(typeof loadFiles==="function")loadFiles();
if(typeof loadLib==="function")loadLib().then(function(){if(kind==="photo"){var c=[].slice.call(document.querySelectorAll("#photos input")).filter(function(i){return i.value===r.name})[0];if(c&&document.querySelectorAll("#photos input:checked").length<4)c.checked=true}});
if(kind==="in"&&tot===1&&typeof pick==="function")pick(r.name);
document.dispatchEvent(new Event("fx40uploaded"));setTimeout(nx,tot>1?800:0)};
x.send(f)})()}}
function row(){var g=$("go"),t=$("tbtn");if(!g||!t||g.parentElement.id==="fx40row")return;
var r=document.createElement("div");r.id="fx40row";r.style.cssText="display:flex;gap:8px;margin-top:8px;align-items:stretch";
g.parentElement.insertBefore(r,g);g.style.cssText="flex:1;margin:0;width:auto";
t.style.cssText="flex:0 0 100px;width:100px;white-space:normal;line-height:1.15;padding:6px 8px;font-size:13px;text-align:center";
r.append(g,t)}
[700,2500].forEach(function(d){setTimeout(function(){hook();row()},d)});
})();
;(function(){
function esc(s){return String(s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
var ov=document.createElement("div"),tb=document.createElement("div"),h=document.createElement("div"),up=document.createElement("button"),cl=document.createElement("button"),gr=document.createElement("div");
ov.style.cssText="position:fixed;top:0;left:0;right:0;bottom:0;z-index:10000;background:#14161a;overflow:auto;display:none";
tb.style.cssText="position:sticky;top:0;display:flex;align-items:center;gap:8px;padding:10px 12px;background:#14161a;border-bottom:1px solid #2c313a;z-index:1";
h.textContent="Media";h.style.cssText="flex:1;font-size:18px;font-weight:600";
up.textContent="Upload";up.className="pri";up.style.cssText="height:40px;padding:0 16px";
cl.textContent="✕";cl.style.cssText="height:40px;width:44px";
tb.append(h,up,cl);gr.style.cssText="display:grid;grid-template-columns:repeat(auto-fill,minmax(100px,1fr));gap:10px;padding:12px";
ov.append(tb,gr);document.body.append(ov);window.fx41ov=ov;window.fx41gr=gr;
function close(){ov.style.display="none";if(window.fx41place)window.fx41place(0)}
cl.onclick=close;up.onclick=function(){var b=document.getElementById("upin");if(b)b.click()};
async function fill(){var f=[];try{f=await api("/api/files")}catch(e){}
gr.innerHTML="";if(!f.length){gr.innerHTML='<div style="color:#9aa3af;grid-column:1/-1">Nothing here yet. Tap Upload.</div>';return}
f.forEach(function(x){var c=document.createElement("div"),sel=(typeof cur!=="undefined"&&cur===x.name);c.style.cssText="min-width:0;cursor:pointer";
c.innerHTML='<div style="aspect-ratio:1/1;border-radius:8px;overflow:hidden;background:#000;border:2px solid '+(sel?"#4f8cff":"#2c313a")+'"><video src="/media/in/'+encodeURIComponent(x.name)+'#t=0.1" preload="metadata" muted playsinline style="width:100%;height:100%;object-fit:cover;pointer-events:none"></video></div><div style="font-size:11px;margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">'+esc(x.name)+'</div>';
c.onclick=function(){close();pick(x.name)};gr.append(c)})}
window.fx41open=function(){ov.style.display="block";if(window.fx41place)window.fx41place(1);fill()};
document.addEventListener("fx40uploaded",function(){if(ov.style.display==="block")setTimeout(fill,400)});
})();
;(function(){
var D=function(i){return document.getElementById(i)};
function card(){var fl=D("files");if(!fl||D("fx41btn"))return;var cd=fl.closest(".card"),hh=cd.querySelector("h2"),rb=D("upin");
if(hh)hh.textContent="Video";fl.style.display="none";if(rb)rb.parentElement.style.display="none";
var b=document.createElement("button"),nm=document.createElement("div");b.id="fx41btn";b.className="pri";b.textContent="🎞 Media";b.style.cssText="height:44px;padding:0 22px";
b.onclick=function(){if(window.fx41open)window.fx41open()};
nm.id="fx41nm";nm.style.cssText="color:#9aa3af;font-size:12px;margin-top:6px;word-break:break-all";
cd.insertBefore(b,fl);cd.insertBefore(nm,fl)}
window.fx41place=function(o){var b=window.fx40box,ov=window.fx41ov;if(!b||!ov)return;var d=b.style.display,c=b.style.borderColor;
if(o){var tb=ov.children[0],hh=tb.children[0];b.style.cssText="margin:0;flex:1;min-width:0;padding:6px 10px;background:#1d2026;border:1px solid #4f8cff;border-radius:8px;font-size:12px;color:#e8eaed;overflow:hidden";tb.insertBefore(b,tb.children[1]);if(!b.dataset.fx45){b.dataset.fx45=1;new MutationObserver(function(){hh.style.display=(b.parentNode===tb&&b.style.display!=="none")?"none":""}).observe(b,{attributes:true,attributeFilter:["style"]})}hh.style.display=b.style.display!=="none"?"none":""}
else{b.style.cssText="position:fixed;top:8px;left:10px;right:10px;z-index:10001;background:#1d2026;border:1px solid #4f8cff;border-radius:10px;padding:10px 12px;font-size:14px;color:#e8eaed;box-shadow:0 2px 10px #000a";document.body.append(b)}
b.style.display=d;if(c)b.style.borderColor=c};
function tr(){var t=D("tbtn");if(!t)return;
if(!t.dataset.fx42){t.dataset.fx42=1;var fix=function(){if(t.textContent==="Write the transcript")t.textContent="Transcribe"};fix();new MutationObserver(fix).observe(t,{childList:true,characterData:true,subtree:true})}
t.style.setProperty("flex","0 0 96px");t.style.setProperty("width","96px")}
[700,2500].forEach(function(d){setTimeout(function(){card();tr()},d)});
setInterval(function(){var n=D("fx41nm");if(n)n.textContent=(typeof cur!=="undefined"&&cur)?"Selected\n"+cur:"No video selected"},600);
})();
;(function(){
var gr=window.fx41gr,ov=window.fx41ov;if(!gr||!ov)return;
var sel=[],tb=ov.children[0],sb=document.createElement("button");
sb.className="pri";sb.style.cssText="height:40px;padding:0 16px;background:#38b26b;border-color:#38b26b;display:none";
tb.insertBefore(sb,tb.children[1]);var db=document.createElement("button"),dt;db.style.cssText="height:40px;padding:0 14px;background:#e5534b;border-color:#e5534b;color:#fff;display:none";db.textContent="Delete";tb.insertBefore(db,tb.children[2]);
function upd(){db.style.display=sel.length?"block":"none";db.textContent="Delete";db.dataset.arm="";clearTimeout(dt);sb.style.display=sel.length?"block":"none";sb.textContent="Select"+(sel.length>1?" ("+sel.length+")":"")}
function deco(){[].slice.call(gr.children).forEach(function(c){var t=c.children[0],n=c.children[1];if(!t||!n||c.dataset.fx43)return;c.dataset.fx43=1;var name=n.textContent;
t.style.position="relative";var ck=document.createElement("div");
ck.style.cssText="position:absolute;top:4px;right:4px;width:26px;height:26px;border-radius:50%;background:#38b26b;color:#fff;font-size:18px;line-height:26px;text-align:center;font-weight:bold;display:none";
ck.textContent="✓";t.append(ck);
function show(){var on=sel.indexOf(name)>=0;ck.style.display=on?"block":"none";t.style.borderColor=on?"#38b26b":"#2c313a"}
c.onclick=function(ev){ev.stopPropagation();var i=sel.indexOf(name);if(i>=0)sel.splice(i,1);else sel.push(name);show();upd()};show()})}
new MutationObserver(deco).observe(gr,{childList:true});deco();
new MutationObserver(function(){if(ov.style.display==="none"){sel=[];upd()}}).observe(ov,{attributes:true,attributeFilter:["style"]});
db.onclick=function(){if(!sel.length)return;if(db.dataset.arm!=="1"){db.dataset.arm="1";db.textContent="Tap again: delete "+sel.length;dt=setTimeout(function(){db.dataset.arm="";db.textContent="Delete"},4000);return}
var names=sel.slice();fetch("/api/delete_in",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({names:names})}).then(function(r){return r.json()}).then(function(r){sel=[];upd();var d=r.deleted||[];if(typeof cur!=="undefined"&&d.indexOf(cur)>=0){cur=null;var v=document.getElementById("vid");if(v){v.removeAttribute("src");v.style.display="none"}var t=document.getElementById("title");if(t)t.textContent="Pick a video above"}if(typeof loadFiles==="function")loadFiles();document.dispatchEvent(new Event("fx40uploaded"))})};
var more=document.createElement("span");more.id="fx43more";more.style.cssText="color:#9aa3af;font-size:12px";
sb.onclick=function(){var names=sel.slice();if(!names.length)return;sel=[];upd();ov.style.display="none";if(window.fx41place)window.fx41place(0);
window.fx43sel=names;pick(names[0]);if(names.length>1&&window.fx54join)window.fx54join(names);
var nm=document.getElementById("fx41nm");if(nm&&!more.parentNode)nm.parentNode.insertBefore(more,nm.nextSibling);
more.textContent=names.length>1?names.slice(1).join("\n"):""}
})();
;(function(){var s=document.createElement("style");
s.textContent="#fx41btn{float:left!important;margin:0 10px 6px 0!important}#fx41nm,#fx43more{display:block!important;margin-top:0!important;white-space:pre-wrap!important}";document.head.append(s);
function fl(){var b=document.getElementById("fx41btn");if(b&&b.closest(".card"))b.closest(".card").style.display="flow-root"}
[800,2600].forEach(function(d){setTimeout(fl,d)});
})();
;(function(){
var st=document.createElement("style");st.textContent=".fxbusy{pointer-events:none;opacity:.85}.fxbusy::before{content:\"\";display:inline-block;width:12px;height:12px;border:2px solid #fff6;border-top-color:#fff;border-radius:50%;margin-right:6px;vertical-align:-2px;animation:fxspin .8s linear infinite}@keyframes fxspin{to{transform:rotate(360deg)}}";document.head.append(st);
function busy(b,on){if(!b)return;if(!b.isConnected&&b.dataset.fxt){var c=[].filter.call(document.querySelectorAll("button"),function(x){return x.textContent.trim()===b.dataset.fxt&&x.offsetParent!==null})[0];if(c)b=c}b.classList.toggle("fxbusy",!!on);if(b.id==="go"){var g=document.querySelector(".fx24go");if(g)g.classList.toggle("fxbusy",!!on)}}
window.fxBusy=busy;
var of=window.fetch.bind(window),lb=null,lt=0,SKIP=/\/api\/(ask|thumb_request|state_put|delete_in)/;
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest("button");if(b){lb=b;lt=Date.now();b.dataset.fxt=b.textContent.trim()}},true);
function track(id,b){setTimeout(function(){of("/api/job/"+id).then(function(r){return r.json()}).then(function(j){if(j&&j.state==="running"){busy(b,1);track(id,b)}else busy(b,0)}).catch(function(){busy(b,0)})},1500)}
window.fetch=function(u,o){var b=null;if(o&&o.method==="POST"&&lb&&Date.now()-lt<1500&&!lb.classList.contains("mic")&&lb.id!=="fmic"&&lb.id!=="fx41btn"&&!SKIP.test(String(u)))b=lb;
if(!b)return of(u,o);var t=setTimeout(function(){busy(b,1)},600);
return of(u,o).then(function(r){clearTimeout(t);r.clone().json().then(function(j){if(j&&j.id&&!j.error){busy(b,1);track(j.id,b)}else busy(b,0)}).catch(function(){busy(b,0)});return r},function(er){clearTimeout(t);busy(b,0);throw er})};
})();
;(function(){
var s=document.createElement("style");s.textContent="#voicebtn,#fmic,.mic{display:none!important}";document.head.append(s);
try{localStorage.setItem("voice","0")}catch(e){}
try{if(typeof voiceOn!=="undefined")voiceOn=false}catch(e){}
function sweep(){document.querySelectorAll("button").forEach(function(b){if(b.textContent==="Talk"||b.textContent==="Listening...")b.style.display="none"});
document.querySelectorAll("label").forEach(function(l){if(l.textContent.indexOf("Read new answers out loud")>=0){l.style.display="none";var c=l.querySelector("input");if(c&&c.checked)c.click()}})}
setInterval(sweep,1000);sweep();
})();

;(function(){
var H={"How quiet counts as silence (%, higher cuts more)":"How soft a sound must be to count as quiet. Higher cuts more, but too high can clip the ends of words.",
"Breathing room kept (sec)":"Quiet left on each side of your words so they do not sound chopped.",
"Only cut silence longer than (sec)":"Pauses shorter than this stay in. Raise it to cut only long gaps.",
"Cut pauses longer than (sec)":"Pauses longer than this get cut out.",
"How loud (dB)":"Volume change. Higher is louder, lower is quieter.",
"How loud (dB, lower is quieter)":"Volume. A lower number is quieter.",
"Music loudness (dB)":"How loud the background music is. Lower keeps it under your voice.",
"New voice-over loudness (dB)":"How loud the new voice-over is.",
"Loudness (dB)":"Volume of this sound.",
"Dip under my voice":"Lowers the music while you talk.",
"How much it dips":"How far the music drops while you talk.",
"How fast it dips (milliseconds, lower is faster)":"How quickly the music ducks when you start talking.",
"How long before it comes back (milliseconds)":"How long the music waits after you stop before rising again.",
"Fade in (sec)":"How long it takes to fade in at the start.",
"Fade out (sec)":"How long it takes to fade out at the end.",
"Fade in and out (sec)":"Length of the fade at the start and end.",
"Starts at (sec)":"The second in the video where this begins.",
"Starts at (sec in the video)":"The second in the video where this begins.",
"Ends at (sec in the video)":"The second in the video where this ends.",
"Stops at (sec, 0 = to the end)":"Where it stops. 0 means it runs to the end.",
"How long it shows (sec)":"How many seconds it stays on screen.",
"Shows for (sec)":"How many seconds it stays on screen.",
"Zoom amount":"How much it magnifies. Bigger zooms in closer.",
"Voice speed":"How fast the voice talks.",
"Speed":"How fast it plays.",
"How strong":"How strong the effect is.",
"Strength":"How strong the effect is.",
"See-through (100 = solid)":"How see-through it is. 100 is fully solid.",
"See-through (low = faint)":"Lower numbers make it fainter.",
"Default crossfade between clips (sec, 0 = hard cut)":"How long clips blend into each other. 0 is a straight cut.",
"Transition length (sec)":"How long the transition between clips lasts.",
"Extra room around each face (%)":"How much extra area is covered around a detected face.",
"Soft edge (low = auto)":"How blurry the border of the effect is. Low lets the app choose.",
"Edge softness":"How blurry the border of the effect is."};
function tip(t,y){var o=document.getElementById("fx51p");if(o)o.remove();var d=document.createElement("div");d.id="fx51p";d.textContent=t;d.style.cssText="position:fixed;left:50%;transform:translateX(-50%);top:"+Math.max(10,Math.min(y+14,innerHeight-140))+"px;max-width:80vw;background:#222;color:#fff;border:1px solid #888;border-radius:10px;padding:10px 14px;font-size:14px;z-index:99999;box-shadow:0 4px 18px #0008";document.body.append(d);setTimeout(function(){document.addEventListener("click",function f(){d.remove();document.removeEventListener("click",f,true)},true)},50)}
function add(){document.querySelectorAll("label.fxr:not([data-q])").forEach(function(l){l.dataset.q=1;var s=l.querySelector("span");var name=(s?s.textContent:l.textContent).trim();var b=document.createElement("button");b.type="button";b.textContent="?";b.style.cssText="width:22px;height:22px;min-width:22px;padding:0;margin-left:6px;border-radius:50%;border:1px solid #999;background:transparent;color:inherit;font-size:13px;line-height:1;flex:none";b.onclick=function(e){e.preventDefault();e.stopPropagation();var t=H[name]||("Adjusts: "+name.replace(/\s*\(.*\)\s*$/,"")+". Change it and the result shows in the preview or the finished video.");tip(t,e.clientY)};l.append(b)})}
new MutationObserver(add).observe(document.body,{childList:true,subtree:true});add();
})();

;(function(){
window.fx54join=function(names){var T=window.FXTL;if(!T)return;
Promise.all(names.map(function(n){return fetch("/api/vinfo?file="+encodeURIComponent(n)).then(function(r){return r.json()}).then(function(j){return {n:n,d:j.dur||0}}).catch(function(){return {n:n,d:0}})})).then(function(a){
var t=T.get();t.clips=t.clips||[];var added=0;a.forEach(function(x){if(x.d>0.3){t.clips.push({file:x.n,start:0,end:Math.floor(x.d*100)/100,trans:"cut",tdur:0});added++}});
T.save();T.rebuild();var m=document.getElementById("gmsg");if(m)m.textContent=added+" videos added to the timeline in order."})};
})();
;(function(){
var PH={"Pick one":1,"Pick a picture":1,"Pick a sound":1},AUD=/\.(mp3|wav|m4a|aac|ogg|flac|opus)$/i;
var ov=document.createElement("div"),tb=document.createElement("div"),ti=document.createElement("div"),cl=document.createElement("button"),gr=document.createElement("div");
ov.style.cssText="position:fixed;top:0;left:0;right:0;bottom:0;z-index:10001;background:#14161a;overflow:auto;display:none";
tb.style.cssText="position:sticky;top:0;display:flex;align-items:center;gap:8px;padding:10px 12px;background:#14161a;border-bottom:1px solid #2c313a;z-index:1";
ti.style.cssText="flex:1;font-size:18px;font-weight:600";cl.textContent="✕";cl.style.cssText="height:40px;width:44px";
gr.style.cssText="display:grid;grid-template-columns:repeat(auto-fill,minmax(100px,1fr));gap:10px;padding:12px";
tb.append(ti,cl);ov.append(tb,gr);document.body.append(ov);cl.onclick=function(){ov.style.display="none"};
function tile(label,val,cur,pickf,thumb){var c=document.createElement("div");c.style.cssText="min-width:0;cursor:pointer";
var box=document.createElement("div");box.style.cssText="aspect-ratio:1/1;border-radius:8px;overflow:hidden;background:#000;display:flex;align-items:center;justify-content:center;font-size:34px;color:#9aa3af;border:2px solid "+(cur?"#4f8cff":"#2c313a");
if(thumb){var im=document.createElement("img");im.loading="lazy";im.src=thumb;im.style.cssText="width:100%;height:100%;object-fit:cover";im.onerror=function(){im.remove();box.textContent="🎞"};box.append(im)}else box.textContent=AUD.test(val)?"♪":(val===""?"∅":"■");
var t=document.createElement("div");t.textContent=label;t.style.cssText="font-size:11px;margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap";
c.append(box,t);c.onclick=pickf;return c}
function openFor(sel,title,btn){ti.textContent=title;gr.innerHTML="";
[].forEach.call(sel.options,function(o){var v=o.value!==""||o.textContent in PH?o.value:o.textContent,label=o.textContent;
if(o.value===""&&o.textContent in PH){gr.append(tile("None","",sel.value==="",function(){set(sel,"",btn);},null));return}
var val=o.value||o.textContent,isF=/\.[a-z0-9]{2,4}$/i.test(val)&&!AUD.test(val);
gr.append(tile(label,val,sel.value===val,function(){set(sel,val,btn)},isF?"/api/pic?w=200&file="+encodeURIComponent(val):null))});
ov.style.display="block";ov.scrollTop=0}
function set(sel,v,btn){sel.value=v;sel.dispatchEvent(new Event("change",{bubbles:true}));ov.style.display="none";if(btn&&btn.isConnected)btn.textContent=lab(sel)}
function lab(sel){var o=sel.options[sel.selectedIndex];return "▦ "+(o&&sel.value!==""?o.textContent:(sel.options[0]?sel.options[0].textContent:"Pick one"))}
function enhance(){[].forEach.call(document.querySelectorAll("select"),function(s){if(s.dataset.fx55||!s.options.length||!(s.options[0].textContent in PH))return;
s.dataset.fx55=1;var b=document.createElement("button");b.type="button";b.textContent=lab(s);b.style.cssText="min-height:40px;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap";
b.onclick=function(e){e.preventDefault();openFor(s,s.options[0].textContent,b)};s.style.display="none";s.parentNode.insertBefore(b,s.nextSibling)})}
var tm=null;new MutationObserver(function(){clearTimeout(tm);tm=setTimeout(enhance,150)}).observe(document.body,{childList:true,subtree:true});enhance();
})();

;(function(){
var I=window.FXI;if(!I||!I.S)return;
var MAP=[["cut the quiet parts","sil"],["cut silence","sil"],["remove \"um\"s","fillers,fcfg"],["fillers and long","fillers,fcfg"],["caption style","cap"],["voice-over","vo"],["sound clips at set","sfx"],["music tracks","tracks"],["cut the video sound","mutes"],["background music","music"],["put a picture or clip","inserts"],["insert a picture","inserts"],["green screen","green"],["vertical version","vertical"],["output format","profile"],["on-screen text","S:texts"],["cover, zoom or cut","S:spots"],["swear words","S:swears"],["transitions","S:trans"],["audio dip","dip"],["blur faces automatically","fb"]];
var DEF={texts:function(){return []},spots:function(){return []},swears:function(){return []},trans:function(){return {kind:"none",len:.5}}};
function gs(k){return k.indexOf("S:")===0?[I.S,k.slice(2)]:[E(),k]}
var st=document.createElement("style");st.textContent="details.fx56off>:not(summary){opacity:.55}.fx56bar{display:flex;justify-content:flex-end;padding:8px 12px;border-bottom:1px solid #2c313a}summary .fx56cb{width:20px;height:20px;margin:0 8px 0 0;vertical-align:middle}summary.fx56s{list-style:none}summary.fx56s::-webkit-details-marker{display:none}.fx56ar{display:inline-block;margin-right:8px;transition:transform .15s}details[open]>summary .fx56ar{transform:rotate(90deg)}";document.head.append(st);
var E=function(){var S=I.S;S.ext=S.ext||{};return S.ext};
function keysOf(d){var t=((d.querySelector("summary")||{}).textContent||"").toLowerCase();for(var i=0;i<MAP.length;i++)if(t.indexOf(MAP[i][0])===0)return MAP[i][1].split(",");return null}
function mk(d){var ks=keysOf(d);if(!ks)return;var sm=d.querySelector("summary");
var cb=sm.querySelector(".fx56cb");
if(!cb){cb=document.createElement("input");cb.type="checkbox";cb.className="fx56cb";cb.onclick=function(ev){ev.stopPropagation()};
cb.onchange=function(){var e=E();e.on=e.on||{};if(cb.checked)e.on[ks[0]]=true;else delete e.on[ks[0]];I.persist();sync()};sm.insertBefore(cb,sm.firstChild);sm.classList.add("fx56s");var ar=document.createElement("span");ar.className="fx56ar";ar.textContent="\u25b8";sm.insertBefore(ar,cb.nextSibling)}
function sync(){var K=ks[0];if(K.indexOf("S:")===0){var W=window.FX85N=window.FX85N||{},n=(I.S[K.slice(2)]||[]).length;if(W[K]!==undefined&&n>W[K]){var e=E();e.on=e.on||{};if(!e.on[K]){e.on[K]=true;I.persist()}}W[K]=n}var on=!!(E().on||{})[ks[0]];cb.checked=on;d.classList.toggle("fx56off",!on)}
d._fx56sync=sync;
var old=d.querySelector(".fx56bar");if(old&&!old.dataset.v2)old.remove();
if(!d.querySelector(".fx56bar")){var bar=document.createElement("div");bar.className="fx56bar";bar.dataset.v2=1;var rs=document.createElement("button");rs.type="button";rs.textContent="Reset";rs.style.cssText="height:36px;padding:0 14px";
rs.onclick=function(ev){ev.preventDefault();var e=E();ks.forEach(function(k){var p=gs(k);if(p[0]===I.S)p[0][p[1]]=DEF[p[1]]();else delete p[0][p[1]]});I.persist();sync();if(I.rebuild)I.rebuild();else if(I.rebuildBase)I.rebuildBase();var m=document.getElementById("gmsg");if(m)m.textContent="Reset: "+sm.textContent};bar.append(rs);d.insertBefore(bar,sm.nextSibling)}
sync()}
function scan(){[].forEach.call(document.querySelectorAll("details"),function(d){mk(d);if(d._fx56sync)d._fx56sync()})}
var tm=null;new MutationObserver(function(){clearTimeout(tm);tm=setTimeout(scan,200)}).observe(document.body,{childList:true,subtree:true});scan();
var base=window.fxOpts;window.fxOpts=function(){var e=E(),on=e.on||{},saved={},hid=[];
MAP.forEach(function(m){var ks=m[1].split(",");if(on[ks[0]])return;ks.forEach(function(x){var p=gs(x),id=x;if(hid.indexOf(id)>=0||!(p[1] in p[0]))return;saved[id]=p[0][p[1]];hid.push(id);if(p[0]===I.S)p[0][p[1]]=DEF[p[1]]();else delete p[0][p[1]]})});
try{return base()}finally{hid.forEach(function(x){var p=gs(x);p[0][p[1]]=saved[x]})}};
})();

;(function(){
var I=window.FXI;if(!I)return;var Q={src:'tr',q:'',res:[],msg:'',mode:'cut',opts:[],file:''};
var h=I.h;
function render(host){host.innerHTML='';var b=document.createElement('div');b.className='fxbody';host.append(b);
if(Q.file!==cur&&cur){Q.file=cur;Q.opts=[];api('/api/subs_list',{file:cur}).then(function(r){(r.streams||[]).filter(function(x){return x.text}).forEach(function(x){Q.opts.push({kind:'embedded',index:x.index,label:'Subtitles inside the video: '+(x.lang||'?')})});(r.sidecars||[]).forEach(function(n){Q.opts.push({kind:'sidecar',name:n,label:'Subtitles: '+n})});render(host)}).catch(function(){})}
var R=window.fx3R||{};
var sl=h('select');sl.append(h('option',{value:'tr',textContent:'Transcript'}));Q.opts.forEach(function(o,i){sl.append(h('option',{value:String(i),textContent:o.label}))});sl.value=Q.src;sl.onchange=function(){Q.src=sl.value};
var qi=h('input',{type:'text',value:Q.q,placeholder:'word or phrase',style:'flex:1'});qi.oninput=function(){Q.q=qi.value};
var go=async function(){if(!cur)return;var q=Q.q.trim().toLowerCase();if(!q){Q.msg='Type something to search for.';render(host);return}
if(Q.src==='tr'){var L=(typeof data!=='undefined'&&data&&data.lines)||[],qs=q.split(/\s+/),f=L.filter(function(l){return qs.every(function(w){return l.text.toLowerCase().indexOf(w)>=0})});Q.res=f.slice(0,300).map(function(l){return {start:l.start,end:l.end,text:l.text.slice(0,160),on:false}});Q.msg=f.length+' found'+(L.length?'':' (no transcript yet: make one, or pick subtitles)')}
else{var o=Q.opts[+Q.src];var r=await api('/api/sub_lines',Object.assign({file:cur,kind:'text',text:R.stxt||'',q:q,shift:R.sh||0,drift:R.dr||0},o||{}));if(r.error){Q.msg=r.error;render(host);return}Q.res=r.lines.map(function(x){return Object.assign(x,{on:false})});Q.msg=r.total+' found'+(r.total>300?' (first 300 shown)':'')}
render(host)};
qi.onkeydown=function(e){if(e.key==='Enter')go()};
b.append(h('b',{textContent:'Find words in the movie (transcript or captions) and pick spots'}),h('div',{className:'fxr'},sl),h('div',{className:'fxr'},qi,h('button',{className:'pri',textContent:'Search',onclick:go})));
if(Q.msg)b.append(h('div',{className:'mut',textContent:Q.msg}));
Q.res.forEach(function(x){var r=h('div',{className:'fxr'}),k=h('input',{type:'checkbox',checked:x.on});k.onchange=function(){x.on=k.checked};r.append(k,h('span',{textContent:fmt(x.start)+'  '+x.text,style:'flex:1'}),h('button',{textContent:'Look',onclick:function(){var v=$('vid');v.currentTime=Math.max(0,x.start-.5);v.play();setTimeout(function(){v.pause()},Math.min(8,x.end-x.start+1.5)*1000)}}));b.append(r)});
if(Q.res.length){var ms=h('select');[['cut','Cut it out of the video'],['blur','Blur the whole picture'],['black','Cover with black']].forEach(function(p){ms.append(h('option',{value:p[0],textContent:p[1]}))});ms.value=Q.mode;ms.onchange=function(){Q.mode=ms.value};
b.append(h('div',{className:'fxr'},h('button',{textContent:'Tick all',onclick:function(){Q.res.forEach(function(x){x.on=true});render(host)}}),ms),h('button',{className:'pri',textContent:'Add ticked as spots',onclick:function(){var t=Q.res.filter(function(x){return x.on});t.forEach(function(x){var base={start:Math.max(0,x.start-.2),end:x.end+.2,shape:'rect',pts:[[0,0],[1,1]],intensity:90,feather:null,opacity:100,track:false,nudges:[],image:'',zoom:{amount:1.6,cx:.5,cy:.5,ease:.6,improve:'low'},style:'smooth',darken:0};I.S.spots.push(Q.mode==='cut'?Object.assign(base,{action:'cut'}):Q.mode==='black'?Object.assign(base,{action:'blur',style:'black'}):Object.assign(base,{action:'blur'}))});I.persist();I.rebuildBase&&I.rebuildBase();Q.res=Q.res.filter(function(x){return !x.on});Q.msg=t.length+' spot(s) added above. Check them, then press Go.';var m=$('gmsg');if(m)m.textContent=Q.msg}}))}
b.append(h('button',{textContent:'Reset search',onclick:function(){Q.res=[];Q.q='';Q.msg='';render(host)}}))}
function scan(){[].forEach.call(document.querySelectorAll('details'),function(d){var s=d.querySelector('summary');if(!s||s.textContent.toLowerCase().indexOf('cover, zoom or cut')!==0)return;if(d.querySelector('.fx61'))return;var host=document.createElement('div');host.className='fx61';host.style.cssText='border-top:1px solid #2c313a;margin-top:8px';d.append(host);render(host)})}
var tm=null;new MutationObserver(function(){clearTimeout(tm);tm=setTimeout(scan,250)}).observe(document.body,{childList:true,subtree:true});scan();
})();

;(function(){
var mq=window.matchMedia("(max-width:700px)"),v=document.getElementById("vid");if(!v)return;
var st=document.createElement("style");st.textContent="@media(max-width:700px){#vid.fx63{position:fixed!important;top:0;left:0;right:0;width:100%!important;height:30vh;max-height:none!important;z-index:900;border-radius:0!important;background:#000;object-fit:contain;transition:transform .25s}#vid.fx63.fx63c{transform:translateY(-100%)}#fx63tab{position:fixed;right:8px;z-index:901;height:26px;padding:0 12px;border-radius:0 0 10px 10px;border-top:0;font-size:13px;opacity:.95;transition:top .25s}}@media(min-width:701px){#fx63tab{display:none}}";document.head.append(st);
var tab=document.createElement("button");tab.id="fx63tab";tab.type="button";document.body.append(tab);
var closed=false;
function show(){return v.style.display!=="none"&&mq.matches}
function apply(){var on=show();v.classList.toggle("fx63",mq.matches);v.classList.toggle("fx63c",on&&closed);
tab.style.display=on?"block":"none";
var h=on&&!closed?v.offsetHeight:0;tab.style.top=h+"px";tab.textContent=closed?"▾ Player":"▴ Hide player";
document.body.style.paddingTop=(on&&!closed?h+30:(on?30:0))+"px"}
tab.onclick=function(){closed=!closed;apply()};
v.addEventListener("play",function(){if(closed){closed=false;apply()}});
new MutationObserver(function(){apply()}).observe(v,{attributes:true,attributeFilter:["style"]});
mq.addEventListener&&mq.addEventListener("change",apply);window.addEventListener("resize",apply);
v.addEventListener("loadedmetadata",apply);setTimeout(apply,300);setTimeout(apply,1500);
})();

;(function(){
var v=document.getElementById('vid');if(!v)return;
v.setAttribute('controlsList','nodownload noremoteplayback nofullscreen noplaybackrate');
v.disablePictureInPicture=true;v.setAttribute('disablePictureInPicture','');
v.addEventListener('contextmenu',function(e){e.preventDefault()});
var st=document.createElement('style');
st.textContent='#vid{-webkit-touch-callout:none;-webkit-user-select:none;user-select:none}#vid.fx64f{position:fixed!important;top:0!important;left:0!important;right:0!important;width:100vw!important;height:100vh!important;max-height:none!important;z-index:950!important;background:#000;object-fit:contain;transform:none!important;border-radius:0!important}#fx64bar{position:fixed;z-index:960;display:none;gap:4px;align-items:center;flex-wrap:wrap;justify-content:flex-end;max-width:92vw}#fx64bar button{height:30px;min-width:34px;padding:0 7px;border-radius:7px;border:1px solid #555;background:rgba(20,22,26,.78);color:#fff;font-size:13px}#fx64bar .m{background:rgba(30,90,200,.85)}#fx64t{position:fixed;z-index:961;display:none;background:rgba(0,0,0,.8);color:#fff;font-size:12px;padding:3px 8px;border-radius:6px}';
document.head.append(st);
var bar=document.createElement('div');bar.id='fx64bar';var tip=document.createElement('div');tip.id='fx64t';document.body.append(bar,tip);
var fps={},pend=null,tt=0;
function F(){var f=(typeof cur!=='undefined'&&cur)||'';if(!f)return 30;if(fps[f]===undefined){fps[f]=0;fetch('/api/vinfo?file='+encodeURIComponent(f)).then(function(r){return r.json()}).then(function(j){fps[f]=+j.fps||30}).catch(function(){fps[f]=30})}return fps[f]||30}
function ts(t){var m=Math.floor(t/60),s=t-m*60;return m+':'+(s<10?'0':'')+s.toFixed(2)}
function toast(x){tip.textContent=x;tip.style.display='block';clearTimeout(tt);tt=setTimeout(function(){tip.style.display='none'},2600);place()}
function step(n){v.pause();var f=F(),k=Math.floor(v.currentTime*f+1e-3);v.currentTime=Math.max(0,(k+n+.5)/f)}
function R(){return window.fx3R}
function reb(){window.fx3B&&window.fx3B()}
function mark(w){var r=R();if(!r){toast('Skin scan is not loaded');return}var t=+v.currentTime.toFixed(2);if(w==='start')r.mb=t;else r.me=t;toast((w==='start'?'Begin ':'End ')+ts(t)+' marked. Tap Set on a scene');reb()}
function mk(txt,fn,cls){var b=document.createElement('button');b.type='button';b.textContent=txt;if(cls)b.className=cls;b.onclick=function(e){e.stopPropagation();fn()};bar.append(b)}
mk('\u23ea5',function(){step(-5)});mk('\u25c01',function(){step(-1)});mk('[ Begin',function(){mark('start')},'m');mk('End ]',function(){mark('end')},'m');mk('1\u25b6',function(){step(1)});mk('5\u23e9',function(){step(5)});
mk('\u26f6',function(){v.classList.toggle('fx64f');place()});
function place(){var vis=v.style.display!=='none',rc=v.getBoundingClientRect();
 var on=vis&&rc.height>20&&rc.bottom>30&&rc.top<innerHeight-30;bar.style.display=on?'flex':'none';
 if(on){bar.style.top=Math.max(4,rc.top+6)+'px';bar.style.right=Math.max(4,innerWidth-rc.right+6)+'px';tip.style.top=Math.max(4,rc.top+rc.height/2-10)+'px';tip.style.left='50%';tip.style.transform='translateX(-50%)'}
 else{tip.style.display='none';v.classList.remove('fx64f')}}
setInterval(place,300);addEventListener('scroll',place,{passive:true});addEventListener('resize',place);v.addEventListener('loadedmetadata',place);
})();
;(function(){
function mk(){var hd=document.querySelector("header");if(!hd||document.getElementById("fx95btn"))return;
var st=document.createElement("style");st.textContent="header{position:sticky;top:0;z-index:15;background:var(--bg,#14161a)}#fx95btn{max-width:60vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-right:6px}";document.head.append(st);
var b=document.createElement("button");b.id="fx95btn";b.className="pri";b.textContent="🎞 Media";b.onclick=function(){if(window.fx41open)window.fx41open()};
var h1=hd.querySelector("h1");if(h1&&h1.nextSibling)hd.insertBefore(b,h1.nextSibling);else hd.append(b);
setInterval(function(){var n=(typeof cur!=="undefined"&&cur)?cur:"";var t="🎞 "+(n?n.replace(/\.[^.]+$/,""):"Media");if(b.textContent!==t)b.textContent=t},1500)}
setTimeout(mk,700);setTimeout(mk,2500);
})();
