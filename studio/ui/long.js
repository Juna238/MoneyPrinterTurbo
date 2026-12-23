(function(){
  const ICON='<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M10 9.5v5l4.5-2.5z"/>';
  let L=null, dirty=false;
  const LAB={UPLOADED:["Upload hua","ok"],UPLOAD_FAILED:["Upload fail","fail"],VIDEO_FAILED:["Video fail","fail"],TOPICS_FAILED:["Topics fail","fail"],VIDEO_READY:["Video taiyar (upload nahi)","info"]};
  async function load(){ try{ L=await api("/api/long"); draw(); }catch(e){ $("#lgList").innerHTML='<div class="empty"><b>Long video list nahi mili</b>'+esc(e.message||e)+'</div>'; } }
  function draw(){
    if(!dirty) $("#lgTopics").value=L.topics.join("\n");
    $("#lgCount").textContent=(dirty?$("#lgTopics").value.split("\n").filter(x=>x.trim()).length:L.topics.length)+" topics";
    $("#lgReup").hidden=!L.last_failed_upload;
    $("#lgList").innerHTML=L.rows.length?L.rows.map(r=>{ const l=LAB[r.status]||[r.status,"info"], yt=(r.links||{}).youtube;
      return `<div class="check"><div><b>${esc(r.topic)}</b><small>${esc(r.time)}${r.error?" · "+esc(r.error):""}</small></div><span class="badge ${l[1]}" style="margin-left:auto">${esc(l[0])}</span>${yt?`<a class="btn sm" href="${esc(yt)}" target="_blank" rel="noopener">YouTube</a>`:""}</div>`; }).join("")
      :'<div class="empty"><b>Abhi koi long video nahi bani</b>Upar "Lambi video banao" dabao.</div>';
  }
  async function start(action,okText){ const r=await api("/api/run",{action}); if(!r.ok){ toast(r.message||"Shuru nahi hua","bad"); return; } toast(okText,"ok"); if(action!=="refill_long") go("run"); }
  $("#lgTopics").oninput=()=>{ dirty=true; draw(); };
  $("#lgSave").onclick=async()=>{ const r=await api("/api/long/topics",{text:$("#lgTopics").value}); if(r.ok){ dirty=false; toast(r.count+" topics save ho gaye","ok"); load(); } else toast("Save nahi hua","bad"); };
  $("#lgMake").onclick=async()=>{ if(dirty){ toast("Pehle topics Save karo","bad"); return; }
    if(!await ask("Lambi video banao?","Lagbhag 6-8 minute ki video banegi. PC par 20-40 minute lag sakte hain. Bani video "+(L&&L.topics.length?"'"+L.topics[0].slice(0,50)+"' topic par":"naye topic par")+" YouTube par upload hogi (privacy: Settings mein jo rakhi hai).","Haan, banao")) return;
    start("make_long","Lambi video banana shuru"); };
  $("#lgResume").onclick=()=>start("resume_long","Adhura kaam shuru");
  $("#lgReup").onclick=async()=>{ if(await ask("Upload dobara karo?","Sirf tab karo jab YouTube par ye video dikh nahi rahi.","Haan, upload karo")) start("reupload_long","Upload shuru"); };
  $("#lgRefill").onclick=async()=>{ if(dirty){ toast("Pehle topics Save karo","bad"); return; } toast("AI topics bana raha hai, 20-40 second lagenge...","ok"); await start("refill_long","Topics ban rahe hain"); setTimeout(load,45000); };
  registerPage("long","Long video","Lambi 16:9 video, sirf YouTube",ICON,load);
})();
