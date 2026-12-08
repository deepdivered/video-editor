/* Video Cockpit extras, batch 9: Kokoro voice (hear text, voice-overs) and voice mode */
(function(){
const I=window.FXI;if(!I)return;
const {S,h,rng,timef,persist,root,stageBox}=I;
const E=()=>{S.ext=S.ext||{};return S.ext};
/*SETTINGS10*/const SET=()=>{const e=E();e.set=e.set||{voice:'af_heart',speed:1,read:true,duck:true,vol:0};return e.set};
const sec=t=>{const d=h('details');d.append(h('summary',{textContent:t}));root.insertBefore(d,stageBox);return d};
const sSet=sec('Settings (voice and defaults)'),sVo=sec('Voice-over (Kokoro voice)'),sTalk=sec('Talk to Claude (voice mode and messages)');
const clear=d=>d.querySelectorAll('.fxbody').forEach(e=>e.remove());
const now1=()=>Math.round(($('vid').currentTime||0)*10)/10;
const VOICES=[['af_heart','Heart (woman, warm)'],['af_bella','Bella (woman)'],['af_nicole','Nicole (woman, soft)'],['af_sarah','Sarah (woman)'],['af_sky','Sky (woman)'],['am_adam','Adam (man)'],['am_michael','Michael (man)'],['bf_emma','Emma (British woman)'],['bm_george','George (British man)']];
const V={text:'',voice:'af_heart',speed:1};
let audio=null;
async function say(text,voice,speed,msg){if(!text.trim())return;msg&&(msg.textContent='Making the voice');try{const r=await fetch('/api/say',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text,voice,speed})});if(!r.ok)throw new Error((await r.json()).error||'failed');
  const u=URL.createObjectURL(await r.blob());if(audio)audio.pause();audio=new Audio(u);audio.play();msg&&(msg.textContent='')}catch(e){msg&&(msg.textContent='Voice failed: '+e.message)}}
function buildVo(){clear(sVo);V.voice=SET().voice;V.speed=SET().speed;const b=h('div',{className:'fxbody'});const L=E().vo=E().vo||[];const msg=h('div',{className:'mut'});
  const ta=h('textarea',{value:V.text,rows:3,style:'width:100%',placeholder:'Type what the voice should say'});ta.oninput=()=>{V.text=ta.value};
  const vs=h('select');VOICES.forEach(([v,t])=>vs.append(h('option',{value:v,textContent:t})));vs.value=V.voice;vs.onchange=()=>{V.voice=vs.value};
  b.append(h('div',{className:'mut',textContent:'A natural computer voice that runs on your server. Hear it first, then drop it into the video where you are playing. The video sound dips while it talks.'}),ta,h('label',{className:'fxr'},h('span',{textContent:'Voice'}),vs),rng('Speed',V,'speed',.7,1.3,.05,1),
    h('div',{className:'fxr'},h('button',{textContent:'Hear it',onclick:()=>say(V.text,V.voice,V.speed,msg)}),h('button',{className:'pri',textContent:'Add to the video here',onclick:async()=>{if(!cur||!V.text.trim()){msg.textContent='Open a video and type the text first.';return}msg.textContent='Making the voice-over';
      const r=await api('/api/voiceover',{text:V.text,voice:V.voice,speed:V.speed});if(r.error){msg.textContent=r.error;return}L.push({file:r.file,start:now1(),vol:SET().vol,duck:SET().duck,text:V.text.slice(0,40)});persist();msg.textContent='Added at '+now1()+' seconds.';buildVo()}})),msg);
  /*RECORD11*/{const rc=h('div',{className:'fxitem'});const rm=h('div',{className:'mut'});let mr=null,chunks=[],blob=null,t0=0;
  const prev=h('audio',{controls:true,style:'width:100%;display:none'});const bs=h('button',{textContent:'Record my voice'}),ba=h('button',{className:'pri',textContent:'Add recording to the video',style:'display:none'});
  bs.onclick=async()=>{if(mr&&mr.state==='recording'){mr.stop();return}
    if(!navigator.mediaDevices||!window.isSecureContext){rm.textContent='The mic needs the secure address (the https one on your tailnet).';return}
    try{const st=await navigator.mediaDevices.getUserMedia({audio:true});chunks=[];mr=new MediaRecorder(st);t0=now1();mr.ondataavailable=e=>chunks.push(e.data);
      mr.onstop=()=>{st.getTracks().forEach(t=>t.stop());blob=new Blob(chunks,{type:mr.mimeType});prev.src=URL.createObjectURL(blob);prev.style.display='block';ba.style.display='inline-block';bs.textContent='Record again';rm.textContent='Recorded. Listen, then add it or record again.'};
      mr.start();bs.textContent='Stop recording';rm.textContent='Recording. It will start at '+t0+' seconds in the video.'}catch(e){rm.textContent='Could not use the mic: '+e.message}};
  ba.onclick=async()=>{if(!blob||!cur){rm.textContent='Open a video and record first.';return}rm.textContent='Saving...';const fr=new FileReader();
    fr.onload=async()=>{const r=await api('/api/voicerec',{data:fr.result.split(',')[1],mime:blob.type});if(r.error){rm.textContent=r.error;return}L.push({file:r.file,start:t0,vol:SET().vol,duck:SET().duck,text:'My recording'});persist();buildVo()};fr.readAsDataURL(blob)};
  rc.append(h('b',{textContent:'Record my own voice'}),h('div',{className:'mut',textContent:'Play the video to where it should start, tap Record, talk, then tap Stop.'}),h('div',{className:'fxr'},bs,ba),prev,rm);b.append(rc)}
  L.forEach((x,i)=>{const d=h('div',{className:'fxitem'});d.append(h('b',{textContent:'Voice-over '+(i+1)+': '+(x.text||x.file)}),h('button',{textContent:'Remove',style:'float:right',onclick:()=>{L.splice(i,1);persist();buildVo()}}),timef('Starts at (sec)',x,'start'),rng('Loudness (dB)',x,'vol',-12,12,1,0));b.append(d)});
  sVo.append(b)}
sVo.ontoggle=()=>{if(sVo.open)buildVo()};
const T={notes:'',read:SET().read};
async function buildTalk(){clear(sTalk);const b=h('div',{className:'fxbody'});const msg=h('div',{className:'mut'});
  const ta=h('textarea',{value:T.notes,rows:3,style:'width:100%',placeholder:'Tap Talk and speak, or type'});ta.oninput=()=>{T.notes=ta.value};
  const SR=window.SpeechRecognition||window.webkitSpeechRecognition;
  const talk=h('button',{textContent:'Talk',onclick:()=>{if(!SR){msg.textContent='This browser cannot listen. Use the keyboard mic instead.';return}const r=new SR();r.lang='en-US';r.interimResults=false;talk.textContent='Listening...';r.onresult=e=>{T.notes=(T.notes+' '+e.results[0][0].transcript).trim();ta.value=T.notes};r.onend=()=>{talk.textContent='Talk'};r.onerror=()=>{talk.textContent='Talk';msg.textContent='Could not hear that.'};r.start()}});
  const rd=h('input',{type:'checkbox',checked:T.read});rd.onchange=()=>{T.read=rd.checked};
  b.append(h('div',{className:'mut',textContent:'Say or type a request, send it, then tell Claude in chat: check my requests. Claude\'s answers show here and can be read aloud.'}),ta,
    h('div',{className:'fxr'},talk,h('button',{className:'pri',textContent:'Send to Claude',onclick:async()=>{if(!cur||!T.notes.trim()){msg.textContent='Open a video and say or type something first.';return}const ex=(typeof data!=='undefined'&&data&&data.lines?data.lines.map(l=>l.text).join(' '):'').slice(0,5000);
      const r=await api('/api/ask',{file:cur,topic:'Voice request',notes:T.notes,excerpt:ex});msg.textContent=r.error||'Sent. Tell Claude: check my requests.';T.notes='';buildTalk()}})),
    h('label',{className:'fxr'},rd,h('span',{textContent:'Read new answers out loud'})),msg);
  let L=[];try{L=await api('/api/asks')}catch(e){}
  const seen=new Set(JSON.parse(localStorage.getItem('fx_heard')||'[]'));
  L.forEach(r=>{if(!r.answer)return;const d=h('div',{className:'fxitem'});d.append(h('b',{textContent:r.topic+'  '+r.id}),h('div',{textContent:r.answer,style:'white-space:pre-wrap;margin:6px 0'}),h('button',{textContent:'Read aloud',onclick:()=>say(r.answer,SET().voice,SET().speed,msg)}));b.append(d);
    if(T.read&&!seen.has(r.id)){seen.add(r.id);try{localStorage.setItem('fx_heard',JSON.stringify([...seen].slice(-50)))}catch(e){}say(r.answer,SET().voice,SET().speed,msg)}});
  sTalk.append(b)}
sTalk.ontoggle=()=>{if(sTalk.open)buildTalk()};
function buildSet(){clear(sSet);const b=h('div',{className:'fxbody'});const c=SET();const msg=h('div',{className:'mut'});
  const vs=h('select');VOICES.forEach(([v,t])=>vs.append(h('option',{value:v,textContent:t})));vs.value=c.voice;vs.onchange=()=>{c.voice=vs.value;persist()};
  const rd=h('input',{type:'checkbox',checked:c.read});rd.onchange=()=>{c.read=rd.checked;T.read=rd.checked;persist()};
  const dk=h('input',{type:'checkbox',checked:c.duck});dk.onchange=()=>{c.duck=dk.checked;persist()};
  b.append(h('div',{className:'mut',textContent:'Your standing choices. They are saved in this browser and used every time.'}),
    h('label',{className:'fxr'},h('span',{textContent:'Voice for everything'}),vs),rng('Voice speed',c,'speed',.7,1.3,.05,1),
    h('label',{className:'fxr'},rd,h('span',{textContent:'Read new Claude answers out loud'})),
    h('label',{className:'fxr'},dk,h('span',{textContent:'New voice-overs lower the video sound'})),rng('New voice-over loudness (dB)',c,'vol',-12,12,1,0),
    h('div',{className:'fxr'},h('button',{textContent:'Hear this voice',onclick:()=>say('Hi Ed. This is how I sound.',c.voice,c.speed,msg)}),h('button',{textContent:'Reset to Heart',onclick:()=>{Object.assign(c,{voice:'af_heart',speed:1,read:true,duck:true,vol:0});persist();buildSet()}})),msg);
  sSet.append(b)}
sSet.ontoggle=()=>{if(sSet.open)buildSet()};
const base=window.fxOpts;window.fxOpts=()=>{const o=base();const L=(E().vo||[]).filter(x=>x.file);if(L.length)o.voiceovers=L;return o};
const rb=I.rebuild;I.rebuild=()=>{rb&&rb();buildVo()};
buildVo();
})();
