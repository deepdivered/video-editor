/* Hal Video extras, batch 7: find faces, blur them automatically, make the tall view follow the speaker */
(function(){
const I=window.FXI;if(!I)return;
const {S,h,persist,root,stageBox}=I;
const E=()=>{S.ext=S.ext||{};return S.ext};
const d=h('details');d.append(h('summary',{textContent:'Faces (auto blur, tall view follows you)'}));root.insertBefore(d,stageBox);
const clear=()=>d.querySelectorAll('.fxbody').forEach(e=>e.remove());
const F={tracks:null,follow:null,style:'smooth',msg:''};
function build(){clear();const b=h('div',{className:'fxbody'});const msg=h('div',{className:'mut',textContent:F.msg});
  b.append(HLP('Looks at the video for faces that look toward the camera. Side views and people far away can be missed, so check what it finds.'),
    h('button',{className:'pri',textContent:'Find faces in this video',onclick:async()=>{if(!cur)return;const m=$('gmsg');F.tracks=null;F.follow=null;F.msg='';build();m.textContent='Looking for faces';const r=await api('/api/faces',{file:cur});if(r.error){m.textContent=r.error;return}
      poll(r.id,'gprog','gmsg',j=>{if(j.state==='done'){F.tracks=j.tracks;F.follow=j.follow;F.msg='Faces seen in '+j.seen+' of '+j.total+' checks.';build()}})}}),msg);
  if(F.tracks){b.append(h('b',{textContent:F.tracks.length+' face moments'}));
    F.tracks.forEach((x,i)=>{b.append(h('div',{className:'fxr'},h('span',{textContent:fmt(x.start)+' to '+fmt(x.end),style:'flex:1'}),h('button',{textContent:'Look',onclick:()=>{const v=$('vid');v.currentTime=Math.max(0,x.start);v.play();setTimeout(()=>v.pause(),Math.min(6,x.end-x.start)*1000)}}),h('button',{textContent:'X',onclick:()=>{F.tracks.splice(i,1);build()}})))});
    const st=h('select');[['smooth','Smooth blur'],['mosaic','Mosaic'],['black','Black']].forEach(([v,t])=>st.append(h('option',{value:v,textContent:t})));st.value=F.style;st.onchange=()=>{F.style=st.value};
    b.append(h('label',{className:'fxr'},h('span',{textContent:'Blur style'}),st),h('button',{textContent:'Blur these faces (they follow movement)',onclick:()=>{F.tracks.forEach(x=>{S.spots.push({action:'blur',shape:'oval',style:F.style,start:x.start,end:x.end,pts:[[x.box[0],x.box[1]],[x.box[2],x.box[3]]],intensity:90,feather:null,darken:0,opacity:100,track:true,nudges:[],image:'',zoom:{amount:1.6,cx:.5,cy:.5,ease:.6,improve:'low'}})});persist();I.rebuildBase&&I.rebuildBase();F.tracks=[];F.msg='Blur spots added. Check them under Cover, zoom or cut spots.';build()}}));
    if(F.follow&&F.follow.length)b.append(h('button',{textContent:'Make the tall (9:16) view follow the main face',onclick:()=>{const e=E();e.vertical=Object.assign(e.vertical||{x:.5,y:.5,hd:true},{on:true,follow:true,keys:F.follow});persist();I.rebuild&&I.rebuild();F.msg='Tall view will follow the main face.';build()}}))}
  d.append(b)}
d.ontoggle=()=>{if(d.open)build()};
})();
