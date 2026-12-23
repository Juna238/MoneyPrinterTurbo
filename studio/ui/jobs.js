(function(){
  const ICON='<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>';
  const LAB={running:["Chal raha hai","info"],uploaded:["Upload hua","ok"],failed:["Fail (aage se ho sakta hai)","fail"],interrupted:["Beech mein ruka (aage se ho sakta hai)","warn"],
    needs_check:["Upload ka nateeja pata nahi","fail"],ready:["Video taiyar (upload nahi hui)","info"],discarded:["Band kiya","info"]};
  const ST={script:"Script",video:"Clips",captions:"Captions",upload:"Upload"};
  let J=null;
  async function load(){ try{ J=await api("/api/jobs"); draw(); }catch(e){ $("#jbList").innerHTML='<div class="card empty"><b>Jobs nahi mile</b>'+esc(e.message||e)+'</div>'; } }
  function draw(){ $("#jbDb").textContent=J.db;
    $("#jbCounts").innerHTML=Object.entries(J.counts).map(([k,v])=>`<span class="badge ${(LAB[k]||["","info"])[1]}">${esc((LAB[k]||[k])[0])}: ${v}</span>`).join("")||'<span class="muted">Abhi koi job nahi.</span>';
    const u=J.jobs.filter(j=>j.upload_state==="started");
    $("#jbUnclear").hidden=!u.length; if(u.length) $("#jbUnclear").textContent="Dhyan: "+u.length+" video ka upload beech mein ruka aur nateeja pata nahi. Double post se bachne ke liye ye apne aap dobara nahi bheji jayegi. YouTube/Instagram dekho, phir neeche batao.";
    $("#jbList").innerHTML=J.jobs.length?J.jobs.map(j=>{ const l=LAB[j.status]||[j.status,"info"], idx=["script","video","captions","upload"].indexOf(j.stage);
      const steps=["script","video","captions","upload"].map((s,n)=>`<span class="badge ${j.status==="uploaded"||n<idx?"ok":n===idx?"warn":"info"}">${ST[s]}</span>`).join(" ");
      let btn=""; if(j.upload_state==="started") btn=`<button class="btn sm" data-jup="${j.id}">Video online hai (job band karo)</button><button class="btn sm" data-jre="${j.id}">Online nahi hai, dobara upload ki ijazat</button>`;
      else if(["failed","interrupted"].includes(j.status)&&j.source==="auto") btn=`<button class="btn sm" data-jdis="${j.id}">Is job ko band karo</button>`;
      return `<div class="card"><div class="row" style="justify-content:space-between"><b>${esc(j.topic)}</b><span class="badge ${l[1]}">${esc(l[0])}</span></div>
        <div class="muted" style="font-size:12.5px;margin:4px 0">${esc(j.created)} · ${j.source==="revoice"?"voice badli":"auto"} · voice: ${esc(j.voice||"-")} · koshish: ${j.attempts+1}</div>
        <div class="row" style="gap:6px;margin:6px 0">${steps}</div>
        ${j.error?`<div class="why" style="color:var(--bad-ink);font-size:12.5px;word-break:break-word">${esc(j.error)}</div>`:""}
        <details><summary>Kya kya hua</summary><div class="body">${j.events.map(e=>`<div style="font-size:12.5px"><span class="muted">${esc(e.time)}</span> ${esc(e.message)}</div>`).join("")}</div></details>
        ${btn?`<div class="btns" style="margin-top:8px">${btn}</div>`:""}</div>`; }).join(""):'<div class="card empty"><b>Abhi koi job nahi</b>Pehli video banne par yahan dikhega.</div>'; }
  $("#jbRefresh").onclick=load;
  $("#jbResume").onclick=async()=>{ const r=await api("/api/run",{action:"resume"}); if(!r.ok) toast(r.message||"Shuru nahi hua","bad"); else{ toast("Aage se shuru","ok"); go("run"); } };
  $("#jbList").addEventListener("click",async e=>{ const a=e.target.closest("[data-jup]"),b=e.target.closest("[data-jre]"),c=e.target.closest("[data-jdis]");
    if(a){ await api("/api/jobs/uploaded",{id:a.dataset.jup}); toast("Job band ho gaya","ok"); load(); }
    if(b){ if(!await ask("Pakka online nahi hai?","Agar video asal mein upload ho chuki hai to dobara bhejne par double post hogi.","Haan, online nahi hai")) return; await api("/api/jobs/retry_upload",{id:b.dataset.jre}); toast("Ab Videos page se upload kar sakte ho","ok"); load(); }
    if(c){ await api("/api/jobs/discard",{id:c.dataset.jdis}); load(); } });
  registerPage("jobs","Jobs","Adhure kaam aur recovery",ICON,load);
})();
