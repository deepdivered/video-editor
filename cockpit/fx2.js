/* Video Cockpit extras, batch 2: music, inserts, green screen, vertical, fillers, presets, quick preview */
(function(){
const I=window.FXI;if(!I)return;
const {S,h,sel,chk,rng,num,timef,col,persist,showStage,stage,stMsg,stImg,root,stageBox}=I;
const E=()=>{S.ext=S.ext||{};return S.ext};
const sec=t=>{const d=h('details');d.append(h('summary',{textContent:t}));root.insertBefore(d,stageBox);return d};
const sTl=sec('Timeline (build a video from clips)'),sOut=sec('Output format (YouTube, Fire TV, phone...)'),sMusic=sec('Background music'),sIns=sec('Insert a picture or clip in a box'),sGreen=sec('Green screen'),sVert=sec('Vertical version (Shorts, Reels)'),sFill=sec('Fillers and long pauses'),sPre=sec('Presets and quick preview');
const clear=d=>d.querySelectorAll('.fxbody').forEach(e=>e.remove());
const libs=k=>(typeof lib!=='undefined'&&lib[k])||[];
const mediaNames=()=>[...libs('broll'),...libs('sticker'),...libs('photo')];
function mediaSel(label,obj,k,extra){const s=h('select');s.append(h('option',{value:'',textContent:'Pick one'}));(extra||[]).forEach(([v,t])=>s.append(h('option',{value:v,textContent:t})));mediaNames().forEach(n=>s.append(h('option',{textContent:n})));s.value=obj[k]||'';s.onchange=()=>{obj[k]=s.value;persist()};return h('label',{className:'fxr'},h('span',{textContent:label}),s)}
const upBtn=(label,kind,acc)=>h('button',{textContent:label,onclick:()=>{upKind=kind;$('picker').accept=acc;$('picker').click()}});
async function showBlob(r,msg){if(!r.ok){let m='failed';try{m=(await r.json()).error}catch(e){}throw new Error(m)}
  const u=URL.createObjectURL(await r.blob());stageBox.style.display='block';stage.preview=true;stage.item=null;stImg.src=u;stMsg.textContent=msg}

/* music */
function buildMusic(){clear(sMusic);const m=E().music=E().music||{file:'',vol:-20,duck:true};const b=h('div',{className:'fxbody'});
  const s=h('select');s.append(h('option',{value:'',textContent:'No music'}));libs('music').forEach(n=>s.append(h('option',{textContent:n})));s.value=m.file||'';s.onchange=()=>{m.file=s.value;persist()};
  b.append(h('label',{className:'fxr'},h('span',{textContent:'Track'}),s),upBtn('+ Add a music file','music','audio/*'),rng('How loud (dB, lower is quieter)',m,'vol',-40,-6,1,-20),chk('Dip under my voice',m,'duck'),
    h('div',{className:'mut',textContent:'Use music you have the right to use. It fades in and out and repeats if it is short. Close and reopen this section to refresh the list after adding.'}));sMusic.append(b)}
sMusic.ontoggle=()=>{if(sMusic.open)buildMusic()};

/* inserts */
function buildIns(){clear(sIns);const b=h('div',{className:'fxbody'});const L=E().inserts=E().inserts||[];
  L.forEach((it,i)=>{const d=h('div',{className:'fxitem'});d.append(h('b',{textContent:'Insert '+(i+1)}),h('button',{textContent:'Remove',style:'float:right',onclick:()=>{L.splice(i,1);persist();buildIns()}}));
    d.append(mediaSel('Picture or clip',it,'file'),timef('From (sec)',it,'start'),timef('To (sec)',it,'end'),sel('Fit in the box',it,'fit',[['fit','Shrink to fit'],['fill','Fill the box (crops)'],['stretch','Stretch']]),chk('Fade in and out',it,'fade'),
      h('button',{textContent:'Draw the box on a frame',onclick:()=>{stage.preview=false;stage.dirty=null;showStage(it.start,'shape',it,'Drag on the picture to draw the box. Drag a white dot to resize.')}}));b.append(d)});
  b.append(h('button',{textContent:'+ Add an insert',onclick:()=>{if(!cur)return;const t=Math.round(($('vid').currentTime||0)*10)/10;L.push({file:'',start:t,end:t+4,fit:'fit',fade:true,shape:'rect',pts:[[.62,.08],[.95,.38]]});persist();buildIns()}}),upBtn('+ Add a picture or clip','broll','image/*,video/*'),
    h('div',{className:'mut',textContent:'Pictures and clips come from your B-roll folder and stickers. They sit in the box you draw instead of filling the screen.'}));sIns.append(b)}
sIns.ontoggle=()=>{if(sIns.open)buildIns()};

/* green screen */
function buildGreen(){clear(sGreen);const g=E().green=E().green||{on:false,color:'#00ff00',sim:.15,blend:.1,spill:.6,segs:[]};const b=h('div',{className:'fxbody'});
  b.append(chk('Use green screen',g,'on'),h('div',{className:'fxr'},h('button',{textContent:'Tap the green on a frame',onclick:()=>{if(!cur)return;stage.preview=false;stage.dirty=()=>buildGreen();showStage(Math.round(($('vid').currentTime||0)*10)/10,'pick',g,'Tap a clean part of the green background.')}}),h('span',{textContent:g.color,style:'padding:4px 10px;border-radius:6px;background:'+g.color+';color:#000'})),
    rng('How much green to remove',g,'sim',0.05,0.4,0.01,.15),rng('Edge softness',g,'blend',0,0.3,0.01,.1),rng('Green glow clean-up',g,'spill',0,1,0.05,.6));
  g.segs.forEach((s,i)=>{const d=h('div',{className:'fxitem'});d.append(h('b',{textContent:'Background '+(i+1)}),h('button',{textContent:'Remove',style:'float:right',onclick:()=>{g.segs.splice(i,1);persist();buildGreen()}}));
    const isc=(s.bg||'').startsWith('#');const bs=h('select');bs.append(h('option',{value:'',textContent:'Pick one'}),h('option',{value:'__c',textContent:'A solid color'}));mediaNames().forEach(n=>bs.append(h('option',{textContent:n})));bs.value=isc?'__c':(s.bg||'');
    bs.onchange=()=>{s.bg=bs.value==='__c'?'#222222':bs.value;persist();buildGreen()};d.append(h('label',{className:'fxr'},h('span',{textContent:'Background'}),bs));
    if(isc)d.append(col('Color',s,'bg','#222222'));
    d.append(timef('From (sec)',s,'start'),timef('To (sec)',s,'end'),sel('How it fits',s,'fit',[['fill','Fill the screen'],['fit','Shrink to fit (bars)'],['box','Shrink into a box I draw']],buildGreen));
    if(!isc&&(s.fit==='fit'||s.fit==='box'))d.append(col('Bar color',s,'bgcolor','#000000'));
    if(s.fit==='box')d.append(h('button',{textContent:'Draw the box on a frame',onclick:()=>{stage.preview=false;stage.dirty=null;showStage(s.start,'shape',s,'Drag to draw where the background goes. Drag a white dot to resize.')}}));
    d.append(h('button',{className:'pri',textContent:'Preview this frame',onclick:async()=>{stMsg.textContent='Working…';stageBox.style.display='block';try{await showBlob(await fetch('/api/green_preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({file:cur,t:s.start,green:g,seg:i})}),'This is what the final video shows at '+s.start+' seconds.')}catch(e){stMsg.textContent='Preview failed: '+e.message}}}));b.append(d)});
  b.append(h('button',{textContent:'+ Add a background',onclick:()=>{if(!cur)return;const t=Math.round(($('vid').currentTime||0)*10)/10;g.segs.push({bg:'',start:t,end:t+5,fit:'fill',bgcolor:'#000000',shape:'rect',pts:[[.05,.05],[.6,.6]]});persist();buildGreen()}}),upBtn('+ Add a picture or clip','broll','image/*,video/*'),
    h('div',{className:'mut',textContent:'Outside the backgrounds you add, your video stays as it was filmed.'}));sGreen.append(b)}
sGreen.ontoggle=()=>{if(sGreen.open)buildGreen()};

/* vertical */
function buildVert(){clear(sVert);const v=E().vertical=E().vertical||{on:false,x:.5,y:.5,hd:true};const b=h('div',{className:'fxbody'});
  b.append(chk('Also make it tall (9:16)',v,'on'),h('button',{textContent:'Tap the center of the tall view',onclick:()=>{if(!cur)return;stage.preview=false;stage.dirty=null;showStage(Math.round(($('vid').currentTime||0)*10)/10,'point',v,'Tap where the person is. The tall crop centers on that spot.')}}),chk('Make it 1080 by 1920',v,'hd'),
    h('div',{className:'mut',textContent:'Crops to a tall picture around the spot you tap and fixes it for the whole video. Text and captions are sized for the tall view. Following a moving speaker is not in yet.'}));sVert.append(b)}

/* fillers */
function buildFill(){clear(sFill);const c=E().fcfg=E().fcfg||{words:'um,uh,uhm,umm,er,erm,ah,hmm',gap:1.0};const L=E().fillers=E().fillers||[];const b=h('div',{className:'fxbody'});
  const ta=h('input',{type:'text',value:c.words,style:'width:100%'});ta.oninput=()=>{c.words=ta.value;persist()};
  b.append(h('div',{className:'mut',textContent:'Filler words:'}),ta,num('Cut pauses longer than (sec)',c,'gap',{step:.1,min:.4,def:1}),
    h('button',{className:'pri',textContent:'Find fillers and pauses',onclick:()=>{if(!data)return;const W=c.words.split(',').map(x=>x.trim().toLowerCase()).filter(Boolean);const out=[];
      data.lines.forEach(l=>{const ws=l.words||[];ws.forEach((w,i)=>{const s=w[2].toLowerCase().replace(/[^a-z']/g,'');if(W.includes(s))out.push({start:Math.max(0,w[0]-.02),end:w[1]+.03,word:w[2],on:true});
        if(i+1<ws.length&&ws[i+1][0]-w[1]>c.gap){const a=w[1]+.25,e=ws[i+1][0]-.25;if(e-a>.2)out.push({start:a,end:e,word:'pause '+(ws[i+1][0]-w[1]).toFixed(1)+'s',on:true})}})});
      E().fillers=out;persist();buildFill()}}));
  L.forEach(x=>{const r=h('div',{className:'fxr'});const k=h('input',{type:'checkbox',checked:x.on!==false});k.onchange=()=>{x.on=k.checked;persist()};
    r.append(k,h('span',{textContent:fmt(x.start)+'  '+x.word,style:'flex:1'}),h('button',{textContent:'Listen',onclick:()=>{const v=$('vid');v.currentTime=Math.max(0,x.start-.8);v.play();setTimeout(()=>v.pause(),(x.end-x.start+1.6)*1000)}}));b.append(r)});
  if(L.length)b.append(h('div',{className:'mut',textContent:'Ticked ones are cut out when you press Go. Captions keep the written word, so fix the line text if you want it gone there too.'}));sFill.append(b)}

/* presets + quick preview */
const PK='fx_presets';const getP=()=>{try{return JSON.parse(localStorage.getItem(PK)||'{}')}catch(e){return {}}};
function buildPre(){clear(sPre);const b=h('div',{className:'fxbody'});const P=getP();const nm=h('input',{type:'text',placeholder:'Preset name, like Home tour'});
  const sv=h('button',{textContent:'Save my settings',onclick:()=>{if(!nm.value.trim())return;const e=E();P[nm.value.trim()]={fx:S.fx,trans:S.trans,bmotion:S.bmotion,texts:S.texts,sw:S.sw,music:e.music,vertical:e.vertical,green:e.green?Object.assign({},e.green,{segs:[]}):null,fcfg:e.fcfg,profile:e.profile};localStorage.setItem(PK,JSON.stringify(P));buildPre()}});
  b.append(h('div',{className:'fxr'},nm,sv));
  const ps=h('select');Object.keys(P).forEach(k=>ps.append(h('option',{textContent:k})));
  b.append(h('div',{className:'fxr'},ps,h('button',{textContent:'Load',onclick:()=>{const p=P[ps.value];if(!p)return;S.fx=p.fx||{};S.trans=p.trans||{kind:'none',len:.5};S.bmotion=p.bmotion;S.texts=p.texts||[];S.sw=p.sw||S.sw;const e=E();e.music=p.music;e.vertical=p.vertical;if(p.green)e.green=Object.assign({},p.green,{segs:(e.green&&e.green.segs)||[]});e.fcfg=p.fcfg;if(p.profile)e.profile=p.profile;persist();window.FXI.rebuild()}}),h('button',{textContent:'Delete',onclick:()=>{delete P[ps.value];localStorage.setItem(PK,JSON.stringify(P));buildPre()}})));
  const pv=E().pv=E().pv||{start:0,end:10};
  b.append(h('hr'),h('b',{textContent:'Quick preview'}),h('div',{className:'mut',textContent:'A small, fast version of just one part, so you can check text, blurs and music without a full render.'}),timef('From (sec)',pv,'start'),timef('To (sec)',pv,'end'));
  const out=h('video',{controls:true,style:'width:100%;display:none;margin-top:8px'});
  b.append(h('button',{className:'pri',textContent:'Make a quick preview',onclick:async()=>{if(!cur||!data)return;const o=Object.assign({captions:$('caps').checked,size:$('size').value,position:$('pos').value,text_me:false},window.fxOpts());o.preview={start:pv.start,end:Math.max(pv.end,pv.start+1)};
    $('gmsg').textContent='Starting the preview';await api('/api/transcript',{file:cur,duration:data.duration,lines:data.lines});const r=await api('/api/go',{file:cur,lines:data.lines,options:o});if(r.error){$('gmsg').textContent=r.error;return}
    poll(r.id,'gprog','gmsg',j=>{const f=(j.outputs||[]).find(n=>n.endsWith('.mp4'));if(j.state==='done'&&f){out.src='/media/out/'+encodeURIComponent(f)+'?r='+Date.now();out.style.display='block';out.play()}})}}),out);sPre.append(b)}

/* timeline */
let TL;try{TL=JSON.parse(localStorage.getItem('fx_tl')||'null')}catch(e){}TL=TL||{clips:[],name:'My timeline',xf:0};
const saveTl=()=>{try{localStorage.setItem('fx_tl',JSON.stringify(TL))}catch(e){}if(window.FXSYNC)window.FXSYNC.tl()};setInterval(saveTl,2500);
const TRS=[['cut','Hard cut'],['fade','Crossfade'],['fadeblack','Dip to black'],['fadewhite','Dip to white'],['dissolve','Dissolve'],['wipeleft','Wipe left'],['wiperight','Wipe right'],['wipeup','Wipe up'],['wipedown','Wipe down'],['slideleft','Slide left'],['slideright','Slide right'],['slideup','Slide up'],['slidedown','Slide down'],['circleopen','Circle open'],['circleclose','Circle close'],['pixelize','Pixelate'],['radial','Radial'],['smoothleft','Smooth left'],['smoothright','Smooth right'],['zoomin','Zoom in'],['diagtl','Diagonal'],['horzopen','Doors open sideways'],['vertopen','Doors open up and down']];window.FX_TRS=TRS;
const newPic=()=>({kind:'image',file:'',dur:4,motion:'none',fit:'fit',trans:'fade',tdur:0.8});
const trCtl=(c,i)=>{const w=h('div');const s=h('select');TRS.forEach(([v,t])=>s.append(h('option',{value:v,textContent:t})));s.value=c.trans||(TL.xf>0?'fade':'cut');s.onchange=()=>{c.trans=s.value;if(!('tdur' in c))c.tdur=0.8;saveTl()};
  w.append(h('label',{className:'fxr'},h('span',{textContent:'How it arrives'}),s),rng('Transition length (sec)',c,'tdur',0.1,2,0.1,TL.xf||0.8),h('button',{textContent:'+ Picture after this',onclick:()=>{TL.clips.splice(i+1,0,newPic());saveTl();buildTl()}}));return w};
const imgItem=(c,i,d)=>{const mv=k=>()=>{const j=i+k;if(j<0||j>=TL.clips.length)return;[TL.clips[i],TL.clips[j]]=[TL.clips[j],TL.clips[i]];saveTl();buildTl()};
  const kinds=[['photo',libs('photo')],['broll',libs('broll').filter(n=>/\.(jpe?g|png|webp)$/i.test(n))],['sticker',libs('sticker')]];
  const s=h('select');s.append(h('option',{value:'',textContent:'Pick a picture'}));kinds.forEach(([k,L])=>L.forEach(n=>s.append(h('option',{textContent:n}))));s.value=c.file||'';s.onchange=()=>{c.file=s.value;saveTl();buildTl()};
  const mk=(opts,k)=>{const x=h('select');opts.forEach(([v,t])=>x.append(h('option',{value:v,textContent:t})));x.value=c[k]||opts[0][0];x.onchange=()=>{c[k]=x.value;saveTl()};return x};
  const kd=(kinds.find(([k,L])=>L.includes(c.file))||[''])[0];
  d.append(h('b',{textContent:'Picture '+(i+1)}),h('span',{style:'float:right'},h('button',{textContent:'▲',onclick:mv(-1)}),h('button',{textContent:'▼',onclick:mv(1)}),h('button',{textContent:'Copy',onclick:()=>{TL.clips.splice(i+1,0,Object.assign({},c));saveTl();buildTl()}}),h('button',{textContent:'Remove',onclick:()=>{TL.clips.splice(i,1);saveTl();buildTl()}})),
    h('label',{className:'fxr'},h('span',{textContent:'Picture'}),s));
  if(kd)d.append(h('img',{src:'/media/'+kd+'/'+encodeURIComponent(c.file),style:'max-width:160px;max-height:100px;display:block;margin:4px 0'}));
  d.append(rng('How long it shows (sec)',c,'dur',0.5,30,0.5,4),h('label',{className:'fxr'},h('span',{textContent:'Movement'}),mk([['none','Still'],['zoomin','Slow zoom in'],['zoomout','Slow zoom out'],['panleft','Slow pan left'],['panright','Slow pan right']],'motion')),
    h('label',{className:'fxr'},h('span',{textContent:'Picture size'}),mk([['fit','Whole picture (bars if needed)'],['fill','Fill the screen (crops)']],'fit')));
  if(i>0)d.append(trCtl(c,i));return d};
window.FXTL={set:o=>{TL=o},get:()=>TL,save:saveTl,rebuild:()=>{if(sTl.open)buildTl()}};
async function buildTl(){clear(sTl);const b=h('div',{className:'fxbody'});let files=[];try{files=(await api('/api/files')).map(f=>f.name)}catch(e){}
  const now1=()=>Math.round(($('vid').currentTime||0)*10)/10;
  const st=h('div',{className:'mut',textContent:TL.mark?'Start marked at '+TL.mark.start+' sec in '+TL.mark.file+'. Now play to the end and press Mark end.':'Play a video, press Mark start where the clip should begin, then Mark end where it stops.'});
  b.append(h('div',{className:'fxr'},h('button',{textContent:'Mark start here',onclick:()=>{if(!cur)return;TL.mark={file:cur,start:now1()};saveTl();buildTl()}}),h('button',{className:'pri',textContent:'Mark end, add clip',onclick:()=>{if(!TL.mark)return;const e=now1();if(e<=TL.mark.start+0.2){st.textContent='The end must be after the start.';return}TL.clips.push({file:TL.mark.file,start:TL.mark.start,end:e});TL.mark=null;saveTl();buildTl()}})),st);
  TL.clips.forEach((c,i)=>{const d=h('div',{className:'fxitem'});if(c.kind==='image'&&c.file==='__blank__'){return}if(c.kind==='image'){b.append(imgItem(c,i,d));return}const fs=h('select');(files.includes(c.file)?files:[c.file,...files]).forEach(n=>fs.append(h('option',{textContent:n})));fs.value=c.file;fs.onchange=()=>{c.file=fs.value;saveTl()};
    const mv=(k)=>()=>{const j=i+k;if(j<0||j>=TL.clips.length)return;[TL.clips[i],TL.clips[j]]=[TL.clips[j],TL.clips[i]];saveTl();buildTl()};
    d.append(h('b',{textContent:'Clip '+(i+1)+'  ('+Math.max(0,c.end-c.start).toFixed(1)+' sec)'}),h('span',{style:'float:right'},h('button',{textContent:'▲',onclick:mv(-1)}),h('button',{textContent:'▼',onclick:mv(1)}),h('button',{textContent:'Copy',onclick:()=>{TL.clips.splice(i+1,0,Object.assign({},c));saveTl();buildTl()}}),h('button',{textContent:'Remove',onclick:()=>{TL.clips.splice(i,1);saveTl();buildTl()}})),
      h('label',{className:'fxr'},h('span',{textContent:'From video'}),fs),timef('Starts at (sec)',c,'start'),timef('Ends at (sec)',c,'end'),h('button',{textContent:'Play this clip',onclick:()=>{if(c.file!==cur)return;const v=$('vid');v.currentTime=c.start;v.play();setTimeout(()=>v.pause(),Math.max(0.5,(c.end-c.start))*1000)}}));d.append(i>0?trCtl(c,i):h('button',{textContent:'+ Picture after this',onclick:()=>{TL.clips.splice(i+1,0,newPic());saveTl();buildTl()}}));b.append(d)});
  const nm=h('input',{type:'text',value:TL.name,placeholder:'Name for the new video'});nm.oninput=()=>{TL.name=nm.value;saveTl()};
  b.append(h('label',{className:'fxr'},h('span',{textContent:'Name'}),nm),h('button',{textContent:'+ Add a picture at the end',onclick:()=>{TL.clips.push(newPic());saveTl();buildTl()}}),upBtn('+ Upload pictures','photo','image/*'),rng('Default crossfade between clips (sec, 0 = hard cut)',TL,'xf',0,1.5,0.1,0),
    h('button',{className:'pri',textContent:'Build the timeline video',onclick:async()=>{if(!TL.clips.length){st.textContent='Add at least one clip first.';return}if(TL.clips.some(c=>c.kind==='image'&&!c.file)){st.textContent='Pick a picture for every picture box first.';return}saveTl();$('gmsg').textContent='Starting';const r=await api('/api/timeline',{clips:TL.clips,name:TL.name,xfade:TL.xf,opts:{audio:(TL.audio||[]).filter(a=>a.file)}});if(r.error){$('gmsg').textContent=r.error;return}
      poll(r.id,'gprog','gmsg',j=>{if(j.state==='done'){loadFiles();$('gmsg').textContent=j.msg+' Pick it in the list above, then write its transcript to keep editing.'}})}}),
    h('div',{className:'mut',textContent:'This makes a new video in your in folder with the clips in this order. Then edit that video like any other: transcript, text, blurs, music and so on.'}));sTl.append(b);if(window.FX20BODY){sTl.insertBefore(window.FX20BODY,sTl.children[1]);window.FX20R()}}
sTl.ontoggle=()=>{if(sTl.open)buildTl()};
/* output profile */
const PROF=[['source','Same as original (fast)','Quick and good. Keeps the original size.'],['youtube','YouTube (best quality)','High quality H.264, steady keyframes, fast start. Slower to make.'],['firetv','Jellyfin on Fire TV Stick (1080p)','H.264 1080p with stereo sound, so Jellyfin can play it without converting. Safe for most Fire TV sticks.'],['firetv4k','Jellyfin on Fire TV 4K Max (4K H.265)','Smaller 4K file for the newer 4K Max sticks. Much slower to make. Needs a 4K Max or similar.'],['phone','Phone or sharing (720p, small)','Small file that is easy to send or stream.'],['tiny','Tiny file (480p)','Smallest. Good for quick checks.']];
function buildOut(){clear(sOut);const e=E();if(e.profile===undefined)e.profile=localStorage.getItem('fx_profile')||'source';const b=h('div',{className:'fxbody'});
  const s=h('select');PROF.forEach(([v,t])=>s.append(h('option',{value:v,textContent:t})));s.value=e.profile;const d=h('div',{className:'mut'});const show=()=>{d.textContent=(PROF.find(x=>x[0]===s.value)||PROF[0])[2]};show();
  s.onchange=()=>{e.profile=s.value;localStorage.setItem('fx_profile',s.value);show();persist()};b.append(h('label',{className:'fxr'},h('span',{textContent:'Make the finished video for'}),s),d,h('div',{className:'mut',textContent:'The Size choice under Options still works too. The captions file (.srt) is saved next to the video, which Jellyfin picks up by itself.'}));sOut.append(b)}
I.rebuild=()=>{I.rebuildBase&&I.rebuildBase();buildTl();buildOut();buildMusic();buildIns();buildGreen();buildVert();buildFill();buildPre()};
const base=window.fxOpts;window.fxOpts=()=>{const o=base();const e=E();o.profile=e.profile||'source';
  if(e.music&&e.music.file)o.music=e.music;if(e.inserts&&e.inserts.length)o.inserts=e.inserts.filter(i=>i.file);if(e.green&&e.green.on)o.green=e.green;if(e.vertical&&e.vertical.on)o.vertical=e.vertical;
  o.spots=(o.spots||[]).concat((e.fillers||[]).filter(x=>x.on!==false).map(x=>({action:'cut',start:x.start,end:x.end})));return o};
const p0=window.pick;window.pick=async function(){const r=await p0.apply(this,arguments);I.rebuild();return r};
buildMusic();buildIns();buildGreen();buildVert();buildFill();buildPre();
})();