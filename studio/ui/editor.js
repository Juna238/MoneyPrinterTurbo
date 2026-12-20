(function(){
  const ICON='<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>';
  let E=null, id="", segs=[], cap="bottom", job="", poll=null;
  const v=$("#edVid"), fmt=t=>(+t).toFixed(1);
  const val=i=>+$("#"+i).value;
  function fillSel(){ const vs=(S&&S.videos)||[]; $("#edSel").innerHTML=vs.length?vs.map(x=>`<option value="${esc(x.id)}">${esc(x.topic||"Video")} · ${esc(x.time)}</option>`).join(""):'<option value="">Koi video nahi</option>';
    if(window.EDIT_ID&&vs.find(x=>x.id===window.EDIT_ID)) $("#edSel").value=window.EDIT_ID; }
  async function open(){ id=$("#edSel").value; $("#edBody").hidden=true; $("#edMsg").hidden=true; if(!id){ $("#edMsg").textContent="Pehle ek video banao."; $("#edMsg").hidden=false; return; }
    E=await api("/api/editor/info?id="+encodeURIComponent(id)); if(!E.ok){ $("#edMsg").textContent=E.error; $("#edMsg").hidden=false; return; }
    segs=[[0,E.duration]]; $("#edBody").hidden=false; v.src="/video?id="+encodeURIComponent(id)+"&f="+encodeURIComponent(E.base);
    $("#edTl").style.backgroundImage=`url(/api/editor/strip?id=${encodeURIComponent(id)})`;
    $("#edSong").innerHTML='<option value="">Koi music nahi</option>'+E.songs.map(s=>`<option>${esc(s)}</option>`).join("");
    $("#edTr").innerHTML=E.transitions.map(t=>`<option ${t===E.transition?"selected":""}>${t}</option>`).join("");
    $("#edCapOn").disabled=!E.clean; if(!E.clean){ $("#edCapOn").checked=false; $("#edCapNote").textContent="Is video ki bina-caption wali file nahi mili, isliye captions yahan badle nahi ja sakte."; }
    drawSegs(); drawEdits(); preview(); }
  function drawSegs(){ const d=E.duration||1; $("#edSegs").innerHTML=segs.map((s,i)=>`<div style="position:absolute;top:0;bottom:0;left:${s[0]/d*100}%;width:${(s[1]-s[0])/d*100}%;background:rgba(34,211,238,.28);border:2px solid var(--acc);box-sizing:border-box"><b style="font-size:11px;padding:2px 4px">${i+1}</b></div>`).join("");
    $("#edTotal").textContent="Final lambai: "+fmt(segs.reduce((a,s)=>a+s[1]-s[0],0))+" sec";
    $("#edSegList").innerHTML=segs.map((s,i)=>`<div class="row" style="margin:4px 0"><b>${i+1}</b><input class="in" type="number" step="0.1" min="0" max="${E.duration}" value="${fmt(s[0])}" data-sa="${i}" style="width:90px"> <span class="muted">se</span>
      <input class="in" type="number" step="0.1" min="0" max="${E.duration}" value="${fmt(s[1])}" data-sb="${i}" style="width:90px"> <span class="muted">sec</span>
      <button class="btn sm" data-su="${i}">↑</button><button class="btn sm" data-sd="${i}">↓</button><button class="btn sm bad" data-sx="${i}">Hatao</button></div>`).join(""); }
  $("#edSegList").addEventListener("input",e=>{ const a=e.target.dataset.sa,b=e.target.dataset.sb; if(a!==undefined) segs[a][0]=Math.max(0,+e.target.value); if(b!==undefined) segs[b][1]=Math.min(E.duration,+e.target.value); drawSegsLite(); });
  function drawSegsLite(){ const keep=document.activeElement; const d=E.duration||1; $("#edSegs").innerHTML=segs.map((s,i)=>`<div style="position:absolute;top:0;bottom:0;left:${s[0]/d*100}%;width:${Math.max(0,s[1]-s[0])/d*100}%;background:rgba(34,211,238,.28);border:2px solid var(--acc);box-sizing:border-box"></div>`).join(""); $("#edTotal").textContent="Final lambai: "+fmt(segs.reduce((a,s)=>a+Math.max(0,s[1]-s[0]),0))+" sec"; }
  $("#edSegList").addEventListener("click",e=>{ const u=e.target.closest("[data-su]"),d=e.target.closest("[data-sd]"),x=e.target.closest("[data-sx]");
    if(u&&+u.dataset.su>0){ const i=+u.dataset.su; [segs[i-1],segs[i]]=[segs[i],segs[i-1]]; drawSegs(); }
    if(d&&+d.dataset.sd<segs.length-1){ const i=+d.dataset.sd; [segs[i+1],segs[i]]=[segs[i],segs[i+1]]; drawSegs(); }
    if(x){ if(segs.length<2){ toast("Kam se kam ek hissa rakhna hai","bad"); return; } segs.splice(+x.dataset.sx,1); drawSegs(); } });
  $("#edSplit").onclick=()=>{ const t=v.currentTime; const i=segs.findIndex(s=>t>s[0]+0.3&&t<s[1]-0.3); if(i<0){ toast("Yahan kaatne layak jagah nahi (kinare se 0.3 sec door ho)","bad"); return; } segs.splice(i,1,[segs[i][0],t],[t,segs[i][1]]); drawSegs(); };
  $("#edTl").onclick=e=>{ const r=e.currentTarget.getBoundingClientRect(); v.currentTime=(e.clientX-r.left)/r.width*E.duration; };
  v.addEventListener("timeupdate",()=>{ if(!E) return; const t=v.currentTime, d=E.duration||1; $("#edHead").style.left=(t/d*100)+"%"; $("#edTime").textContent=fmt(t)+" / "+fmt(d)+" sec";
    if(!v.paused){ const ord=[...segs].sort((a,b)=>a[0]-b[0]); if(!ord.some(s=>t>=s[0]&&t<s[1])){ const nx=ord.find(s=>s[0]>t); if(nx) v.currentTime=nx[0]; else v.pause(); } }
    const c=E.cues.find(c=>t>=c.start&&t<=c.end); $("#edCap").textContent=($("#edCapOn").checked&&c)?c.text:"";
    const ts=val("edTS"),td=val("edTD"); $("#edTit").textContent=($("#edTT").value&&t>=ts&&t<=ts+td)?$("#edTT").value:""; });
  v.addEventListener("play",()=>{ const s=$("#edSong").value; if(s){ $("#edMus").src="/api/editor/song?name="+encodeURIComponent(s); $("#edMus").volume=val("edMV"); $("#edMus").play().catch(()=>{}); } });
  v.addEventListener("pause",()=>$("#edMus").pause());
  function preview(){ const w=$("#edStage").clientWidth||300, k=w/1080;
    v.style.filter=`brightness(${1+val("edB")*1.5}) contrast(${val("edC")}) saturate(${val("edS")})`; v.volume=Math.min(1,val("edV"));
    $("#vb").textContent=val("edB"); $("#vc").textContent=val("edC"); $("#vs").textContent=val("edS"); $("#vv").textContent=val("edV")+"x"; $("#vf").textContent=val("edF"); $("#vm").textContent=val("edMV"); $("#vz").textContent=val("edCS");
    const c=$("#edCap"); c.style.fontSize=(val("edCS")*k)+"px"; c.style.top=c.style.bottom=""; if(cap==="bottom") c.style.bottom=(400*k)+"px"; else if(cap==="top") c.style.top=(260*k)+"px"; else { c.style.top="50%"; c.style.transform="translateY(-50%)"; } if(cap!=="middle") c.style.transform="";
    const t=$("#edTit"); t.style.fontSize=(val("edCS")*1.15*k)+"px"; t.style.top=t.style.bottom=""; t.style.transform=""; const p=$("#edTP").value; if(p==="top") t.style.top=(260*k)+"px"; else if(p==="bottom") t.style.bottom=(400*k)+"px"; else { t.style.top="50%"; t.style.transform="translateY(-50%)"; }
    $("#edMus").volume=val("edMV"); }
  $("#edBody").addEventListener("input",preview); $("#edSong").onchange=()=>{ if(!v.paused) v.dispatchEvent(new Event("play")); };
  $("#edCP").addEventListener("click",e=>{ const b=e.target.closest("button"); if(!b) return; cap=b.dataset.p; $$("#edCP button").forEach(x=>x.classList.toggle("on",x===b)); preview(); });
  $("#edTNow").onclick=()=>{ $("#edTS").value=fmt(v.currentTime); };
  $("#edRender").onclick=async()=>{ const body={id,segments:segs,brightness:val("edB"),contrast:val("edC"),saturation:val("edS"),voice_volume:val("edV"),fade:val("edF"),music:$("#edSong").value,music_volume:val("edMV"),
      captions:$("#edCapOn").checked,cap_size:val("edCS"),cap_pos:cap}; if($("#edTT").value.trim()) body.title={text:$("#edTT").value.trim(),start:val("edTS"),dur:val("edTD"),anim:$("#edTA").value,pos:$("#edTP").value};
    const r=await api("/api/editor/render",body); if(!r.ok){ toast(r.error,"bad"); return; } job=r.job; $("#edRender").disabled=true; $("#edProg").hidden=false; clearInterval(poll);
    poll=setInterval(async()=>{ const s=await api("/api/editor/status?job="+encodeURIComponent(job)); $("#edBar").style.width=(s.pct||0)+"%"; $("#edNote").textContent=s.state==="running"?"Ban rahi hai... "+(s.pct||0)+"%":"";
      if(s.state!=="running"){ clearInterval(poll); $("#edRender").disabled=false; $("#edProg").hidden=true; if(s.state==="done"){ toast("Edit taiyar! Neeche list mein dekho.","ok"); $("#edNote").textContent=""; open2(); } else { $("#edNote").textContent=""; toast("Render fail: "+(s.error||"anjaan"),"bad"); } } },800); };
  async function open2(){ E=await api("/api/editor/info?id="+encodeURIComponent(id)); drawEdits(); }
  function drawEdits(){ $("#edList").innerHTML=E.edits.length?E.edits.slice().reverse().map(n=>`<div class="check"><b>${esc(n)}</b><div class="btns" style="margin-left:auto"><button class="btn sm" data-ep="${esc(n)}">Dekho</button><button class="btn sm pri" data-ea="${esc(n)}">Isse upload wali video banao</button></div></div>`).join("")+(E.has_original?'<div class="btns" style="margin-top:10px"><button class="btn sm" id="edRest">Original wapas lagao</button></div>':""):'<div class="muted">Abhi koi edit nahi bani.</div>'; }
  $("#edList").addEventListener("click",async e=>{ const p=e.target.closest("[data-ep]"),a=e.target.closest("[data-ea]"),r=e.target.closest("#edRest");
    if(p){ const d=$("#player"),pv=$("#playerVideo"); pv.src="/video?id="+encodeURIComponent(id)+"&f="+encodeURIComponent(p.dataset.ep); d.showModal(); pv.play().catch(()=>{}); }
    if(a){ if(!await ask("Ye edit upload wali video banayein?","Original save rahega. Is video par ab 'Upload karo' dabaoge to ye edit wali file jayegi.","Haan")) return; const x=await api("/api/editor/apply",{id,name:a.dataset.ea}); toast(x.ok?"Ho gaya: ab Videos page se upload kar sakte ho":x.error,x.ok?"ok":"bad"); open2(); }
    if(r){ const x=await api("/api/editor/restore",{id}); toast(x.ok?"Original wapas aa gayi":x.error,x.ok?"ok":"bad"); } });
  $("#edTrSave").onclick=async()=>{ const r=await api("/api/editor/transition",{mode:$("#edTr").value}); toast(r.ok?"Transition save hua (agli videos par lagega)":r.error,r.ok?"ok":"bad"); };
  $("#edSel").onchange=()=>{ window.EDIT_ID=$("#edSel").value; open(); };
  registerPage("editor","Editor","Video kato, rang badlo, music aur title lagao",ICON,()=>{ fillSel(); if($("#edSel").value && (!E||id!==$("#edSel").value)) open(); });
})();
