(function(){
  const ICON='<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>';
  const PLAY='<path d="M8 5l12 7-12 7z"/>', PAUSE='<path d="M8 5v14M16 5v14"/>';
  const SOUND='<path d="M4 9v6h4l5 4V5L8 9zM16.5 8.5a5 5 0 010 7M19 6a8.5 8.5 0 010 12"/>', MUTED='<path d="M4 9v6h4l5 4V5L8 9zM17 9l5 6M22 9l-5 6"/>';
  const BTN={up:'<svg viewBox="0 0 24 24"><path d="M12 19V5M5 12l7-7 7 7"/></svg>',down:'<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12l7 7 7-7"/></svg>',del:'<svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>'};
  const DEFAULTS={edB:0,edC:1,edS:1,edV:1,edF:0};
  let E=null, id="", segs=[], sel=-1, cap="bottom", job="", poll=null, scrub=false, loading=0;
  const v=$("#edVid"), fmt=t=>(+t).toFixed(1), val=i=>+$("#"+i).value;
  const clock=t=>{ t=Math.max(0,+t||0); return Math.floor(t/60)+":"+String(Math.floor(t%60)).padStart(2,"0"); };
  const dur=()=>(E&&E.duration)||1;
  function setState(s,text){ $("#edState").dataset.s=s; $("#edStateTx").textContent=text; }
  function msg(t){ $("#edMsg").textContent=t||""; $("#edMsg").hidden=!t; }
  function fillSel(){ const vs=(S&&S.videos)||[]; $("#edSel").innerHTML=vs.length?vs.map(x=>`<option value="${esc(x.id)}">${esc(x.topic||"Video")} · ${esc(x.time)}</option>`).join(""):'<option value="">Koi video nahi</option>';
    if(window.EDIT_ID&&vs.find(x=>x.id===window.EDIT_ID)) $("#edSel").value=window.EDIT_ID; }
  async function open(){ id=$("#edSel").value; const want=id; const mine=++loading;
    $("#edBody").hidden=true; msg(""); $("#edRender").disabled=true; E=null; sel=-1; v.pause(); $("#edNote").textContent="";
    if(!id){ msg("Pehle ek video banao."); setState("idle","Koi video nahi"); return; }
    setState("busy","Video load ho rahi hai...");
    let info; try{ info=await api("/api/editor/info?id="+encodeURIComponent(id)); }catch(e){ info={ok:false,error:"Server se jawab nahi aaya: "+(e.message||e)}; }
    if(mine!==loading||want!==$("#edSel").value) return;
    if(!info.ok){ msg(info.error); setState("bad","Video load nahi hui"); return; }
    E=info; segs=[[0,E.duration]]; $("#edBody").hidden=false;
    const w=E.width||1080, h=E.height||1920; $("#edGrid").classList.toggle("land",w>h); $("#edStage").style.aspectRatio=w+"/"+h;
    v.src="/video?id="+encodeURIComponent(id)+"&f="+encodeURIComponent(E.base);
    $("#edTl").style.backgroundImage=`url(/api/editor/strip?id=${encodeURIComponent(id)})`;
    $("#edTl").setAttribute("aria-valuemax",E.duration); $("#edDur").textContent=clock(E.duration); $("#edCur").textContent="0:00"; $("#edTime").textContent="0.0 / "+fmt(E.duration)+" sec"; $("#edHead").style.left="0%"; $("#edSeek").value=0; $("#edCap").textContent=""; $("#edTit").textContent="";
    $("#edSong").innerHTML='<option value="">Koi music nahi</option>'+E.songs.map(s=>`<option>${esc(s)}</option>`).join("");
    $("#edTr").innerHTML=E.transitions.map(t=>`<option ${t===E.transition?"selected":""}>${t}</option>`).join("");
    $("#edCapOn").disabled=!E.clean; if(!E.clean){ $("#edCapOn").checked=false; $("#edCapNote").textContent="Is video ki bina-caption wali file nahi mili, isliye captions yahan badle nahi ja sakte."; }
    $("#edRender").disabled=false; setState("idle","Taiyar"); drawSegs(); drawEdits(); preview(); }
  /* ---- timeline ---- */
  function ruler(){ const d=dur(), steps=[1,2,5,10,15,30,60,120,300], step=steps.find(s=>d/s<=8)||600; let h="";
    for(let t=0;t<d-step*0.25;t+=step) h+=`<span style="left:${t/d*100}%">${clock(t)}</span>`; $("#edRuler").innerHTML=h; }
  function cuts(){ const d=dur(), ord=segs.filter(s=>s[1]>s[0]).map(s=>[Math.max(0,s[0]),Math.min(d,s[1])]).sort((a,b)=>a[0]-b[0]); let at=0, h="";
    for(const s of ord){ if(s[0]>at) h+=`<div class="cut" style="left:${at/d*100}%;width:${(s[0]-at)/d*100}%"></div>`; at=Math.max(at,s[1]); }
    if(at<d) h+=`<div class="cut" style="left:${at/d*100}%;width:${(d-at)/d*100}%"></div>`; $("#edCuts").innerHTML=h; }
  function drawStrip(){ const d=dur();
    $("#edSegs").innerHTML=segs.map((s,i)=>`<div class="sg ${i===sel?"sel":""}" data-seg="${i}" style="left:${s[0]/d*100}%;width:${Math.max(0,s[1]-s[0])/d*100}%"><b>${i+1}</b></div>`).join("");
    cuts(); $("#edTotal").textContent="Final lambai: "+fmt(segs.reduce((a,s)=>a+Math.max(0,s[1]-s[0]),0))+" sec";
    const s=segs[sel]; $("#edSelInfo").textContent=s?`Segment ${sel+1} chuna hai: ${fmt(s[0])} se ${fmt(s[1])} sec`:""; $("#edClearSel").hidden=!s; }
  function drawSegs(){ ruler(); drawStrip();
    $("#edSegList").innerHTML=segs.map((s,i)=>`<div class="ed-seg ${i===sel?"on":""}" data-row="${i}"><span class="n">${i+1}</span>
      <span class="len">${fmt(Math.max(0,s[1]-s[0]))} sec</span>
      <div class="rg"><input class="in" type="number" step="0.1" min="0" max="${E.duration}" value="${fmt(s[0])}" data-sa="${i}" aria-label="Segment ${i+1} shuru (sec)"> <span class="muted">se</span>
        <input class="in" type="number" step="0.1" min="0" max="${E.duration}" value="${fmt(s[1])}" data-sb="${i}" aria-label="Segment ${i+1} khatam (sec)"> <span class="muted">sec</span></div>
      <div class="acts"><button class="ibtn" data-su="${i}" aria-label="Segment ${i+1} upar karo" ${i===0?"disabled":""}>${BTN.up}</button><button class="ibtn" data-sd="${i}" aria-label="Segment ${i+1} neeche karo" ${i===segs.length-1?"disabled":""}>${BTN.down}</button><button class="ibtn bad" data-sx="${i}" aria-label="Segment ${i+1} hatao">${BTN.del}</button></div></div>`).join(""); }
  function select(i){ sel=(i===sel||i<0)?-1:i; drawSegs(); }
  $("#edSegList").addEventListener("input",e=>{ const a=e.target.dataset.sa,b=e.target.dataset.sb; if(a!==undefined) segs[a][0]=Math.max(0,+e.target.value); if(b!==undefined) segs[b][1]=Math.min(E.duration,+e.target.value); drawStrip(); });
  $("#edSegList").addEventListener("click",e=>{ const u=e.target.closest("[data-su]"),d=e.target.closest("[data-sd]"),x=e.target.closest("[data-sx]");
    if(u&&+u.dataset.su>0){ const i=+u.dataset.su; [segs[i-1],segs[i]]=[segs[i],segs[i-1]]; if(sel===i) sel=i-1; else if(sel===i-1) sel=i; drawSegs(); return; }
    if(d&&+d.dataset.sd<segs.length-1){ const i=+d.dataset.sd; [segs[i+1],segs[i]]=[segs[i],segs[i+1]]; if(sel===i) sel=i+1; else if(sel===i+1) sel=i; drawSegs(); return; }
    if(x){ if(segs.length<2){ toast("Kam se kam ek hissa rakhna hai","bad"); return; } const i=+x.dataset.sx; segs.splice(i,1); if(sel===i) sel=-1; else if(sel>i) sel--; drawSegs(); return; }
    if(e.target.closest("input,button")) return; const row=e.target.closest("[data-row]"); if(row){ const i=+row.dataset.row; sel=sel===i?-1:i; drawSegs(); if(sel>=0&&segs[sel]) v.currentTime=Math.min(E.duration,segs[sel][0]); } });
  $("#edClearSel").onclick=()=>{ sel=-1; drawSegs(); };
  $("#edSplit").onclick=()=>{ const t=v.currentTime; const i=segs.findIndex(s=>t>s[0]+0.3&&t<s[1]-0.3); if(i<0){ toast("Yahan kaatne layak jagah nahi (kinare se 0.3 sec door ho)","bad"); return; } segs.splice(i,1,[segs[i][0],t],[t,segs[i][1]]); sel=i+1; drawSegs(); };
  function seekTo(e){ const r=$("#edTl").getBoundingClientRect(); v.currentTime=Math.min(E.duration,Math.max(0,(e.clientX-r.left)/r.width*E.duration)); }
  $("#edTl").addEventListener("pointerdown",e=>{ if(!E) return; scrub=true; try{ e.currentTarget.setPointerCapture(e.pointerId); }catch(x){} seekTo(e);
    const sg=e.target.closest("[data-seg]"); if(sg){ const i=+sg.dataset.seg; if(sel!==i){ sel=i; drawSegs(); } } });
  $("#edTl").addEventListener("pointermove",e=>{ if(scrub&&E) seekTo(e); });
  for(const n of ["pointerup","pointercancel"]) $("#edTl").addEventListener(n,()=>{ scrub=false; });
  $("#edTl").addEventListener("keydown",e=>{ if(!E) return; const k={ArrowLeft:-1,ArrowRight:1}[e.key]; if(!k) return; e.preventDefault(); v.currentTime=Math.min(E.duration,Math.max(0,v.currentTime+k*(e.shiftKey?5:0.5))); });
  /* ---- player controls ---- */
  const playing=()=>!v.paused&&!v.ended;
  function togglePlay(){ if(!E) return; if(playing()) v.pause(); else v.play().catch(()=>toast("Video chal nahi paayi. Dobara dabao.","bad")); }
  function syncPlay(){ $("#edPlayIc").innerHTML=playing()?PAUSE:PLAY; $("#edBig").classList.toggle("hide",playing()); $("#edPlay").setAttribute("aria-label",playing()?"Pause":"Play"); }
  $("#edPlay").onclick=togglePlay; $("#edBig").onclick=togglePlay; $("#edStage").addEventListener("click",e=>{ if(e.target===$("#edVid")) togglePlay(); });
  $("#edSeek").addEventListener("input",e=>{ if(E) v.currentTime=+e.target.value/1000*E.duration; });
  $("#edMute").onclick=()=>{ v.muted=!v.muted; $("#edMuteIc").innerHTML=v.muted?MUTED:SOUND; $("#edMute").setAttribute("aria-pressed",v.muted?"true":"false"); if(v.muted) $("#edMus").pause(); else if(playing()) v.dispatchEvent(new Event("play")); };
  const stage=$("#edStage"), canFs=!!(stage.requestFullscreen||stage.webkitRequestFullscreen||v.webkitEnterFullscreen);
  $("#edFs").hidden=!canFs;
  $("#edFs").onclick=()=>{ if(document.fullscreenElement){ document.exitFullscreen(); return; } try{ if(stage.requestFullscreen) stage.requestFullscreen(); else if(stage.webkitRequestFullscreen) stage.webkitRequestFullscreen(); else v.webkitEnterFullscreen(); }catch(e){ toast("Fullscreen nahi ho paaya","bad"); } };
  document.addEventListener("fullscreenchange",()=>setTimeout(preview,60));
  if(window.ResizeObserver) new ResizeObserver(()=>{ if(E) preview(); }).observe(stage);
  v.addEventListener("play",syncPlay); v.addEventListener("pause",syncPlay); v.addEventListener("ended",syncPlay);
  v.addEventListener("error",()=>{ if(E) setState("bad","Video play nahi ho rahi"); });
  v.addEventListener("loadedmetadata",()=>{ if(E&&$("#edState").dataset.s==="bad") setState("idle","Taiyar"); });
  v.addEventListener("timeupdate",()=>{ if(!E) return; const t=v.currentTime, d=E.duration||1; $("#edHead").style.left=(t/d*100)+"%"; $("#edTime").textContent=fmt(t)+" / "+fmt(d)+" sec";
    $("#edCur").textContent=clock(t); if(document.activeElement!==$("#edSeek")){ $("#edSeek").value=Math.round(t/d*1000); setFill($("#edSeek")); } $("#edTl").setAttribute("aria-valuenow",t.toFixed(1));
    if(!v.paused){ const ord=[...segs].sort((a,b)=>a[0]-b[0]); if(!ord.some(s=>t>=s[0]&&t<s[1])){ const nx=ord.find(s=>s[0]>t); if(nx) v.currentTime=nx[0]; else v.pause(); } }
    const c=E.cues.find(c=>t>=c.start&&t<=c.end); $("#edCap").textContent=($("#edCapOn").checked&&c)?c.text:"";
    const ts=val("edTS"),td=val("edTD"); $("#edTit").textContent=($("#edTT").value&&t>=ts&&t<=ts+td)?$("#edTT").value:""; });
  v.addEventListener("play",()=>{ const s=$("#edSong").value; if(s&&!v.muted){ $("#edMus").src="/api/editor/song?name="+encodeURIComponent(s); $("#edMus").volume=val("edMV"); $("#edMus").play().catch(()=>{}); } });
  v.addEventListener("pause",()=>$("#edMus").pause());
  /* ---- sliders, captions, title preview ---- */
  function setFill(r){ const lo=+r.min, hi=+r.max; r.style.setProperty("--p",((+r.value-lo)/(hi-lo)*100)+"%"); }
  function preview(){ if(!E) return; const H=E.height||1920, W=E.width||1080, portrait=H>=W, unit=(stage.clientHeight||300)/H, f=H/1920;
    v.style.filter=`brightness(${1+val("edB")*1.5}) contrast(${val("edC")}) saturate(${val("edS")})`; v.volume=Math.min(1,val("edV"));
    $("#vb").textContent=val("edB"); $("#vc").textContent=val("edC"); $("#vs").textContent=val("edS"); $("#vv").textContent=val("edV")+"x"; $("#vf").textContent=val("edF"); $("#vm").textContent=val("edMV"); $("#vz").textContent=val("edCS");
    $$("#page-editor .rng").forEach(setFill);
    const m=(stage.clientHeight||300)/(portrait?1920:1080), low=(portrait?400:70)*m, high=(portrait?260:60)*m;
    const c=$("#edCap"); c.style.fontSize=(val("edCS")*f*unit)+"px"; c.style.top=c.style.bottom=""; c.style.transform=""; if(cap==="bottom") c.style.bottom=low+"px"; else if(cap==="top") c.style.top=high+"px"; else { c.style.top="50%"; c.style.transform="translateY(-50%)"; }
    const t=$("#edTit"); t.style.fontSize=(val("edCS")*1.15*f*unit)+"px"; t.style.top=t.style.bottom=""; t.style.transform=""; const p=$("#edTP").value; if(p==="top") t.style.top=high+"px"; else if(p==="bottom") t.style.bottom=low+"px"; else { t.style.top="50%"; t.style.transform="translateY(-50%)"; }
    $("#edMus").volume=val("edMV"); }
  $("#edBody").addEventListener("input",e=>{ preview(); if(e.target.closest(".ed-sliders,#edCS,#edMV,#edCapOn,#edTT,#edTS,#edTD,#edTA,#edTP,#edSong")&&$("#edState").dataset.s==="ok") setState("idle","Taiyar"); });
  $("#edSong").onchange=()=>{ if(!v.paused) v.dispatchEvent(new Event("play")); };
  $("#edCP").addEventListener("click",e=>{ const b=e.target.closest("button"); if(!b) return; cap=b.dataset.p; $$("#edCP button").forEach(x=>x.classList.toggle("on",x===b)); preview(); });
  $("#edTNow").onclick=()=>{ $("#edTS").value=fmt(v.currentTime); };
  $("#edReset").onclick=()=>{ for(const [k,d] of Object.entries(DEFAULTS)) $("#"+k).value=d; preview(); toast("Rang aur awaaz default par aa gaye","ok"); };
  /* ---- render ---- */
  function busyUi(on){ $("#edRender").disabled=on||!E; $("#edProg").hidden=!on; }
  $("#edRender").onclick=async()=>{ if(!E) return; const body={id,segments:segs,brightness:val("edB"),contrast:val("edC"),saturation:val("edS"),voice_volume:val("edV"),fade:val("edF"),music:$("#edSong").value,music_volume:val("edMV"),
      captions:$("#edCapOn").checked,cap_size:val("edCS"),cap_pos:cap}; if($("#edTT").value.trim()) body.title={text:$("#edTT").value.trim(),start:val("edTS"),dur:val("edTD"),anim:$("#edTA").value,pos:$("#edTP").value};
    busyUi(true); $("#edBar").style.width="0%"; setState("busy","Render shuru ho raha hai..."); $("#edNote").textContent="";
    let r; try{ r=await api("/api/editor/render",body); }catch(e){ r={ok:false,error:"Server se jawab nahi aaya: "+(e.message||e)}; }
    if(!r.ok){ busyUi(false); setState("bad","Render shuru nahi hua"); $("#edNote").textContent=r.error||""; toast(r.error,"bad"); return; }
    job=r.job; clearInterval(poll);
    poll=setInterval(async()=>{ let s; try{ s=await api("/api/editor/status?job="+encodeURIComponent(job)); }catch(e){ return; }
      $("#edBar").style.width=(s.pct||0)+"%"; if(s.state==="running") setState("busy","Render ho rahi hai... "+(s.pct||0)+"%");
      if(s.state!=="running"){ clearInterval(poll); busyUi(false);
        if(s.state==="done"){ setState("ok","Edit taiyar ✓"); $("#edNote").textContent="Nayi file neeche 'Bani hui edits' mein hai."; toast("Edit taiyar! Neeche list mein dekho.","ok"); open2(); }
        else { setState("bad","Render fail"); $("#edNote").textContent=s.error||"Wajah pata nahi chali."; toast("Render fail: "+(s.error||"anjaan"),"bad"); } } },800); };
  async function open2(){ try{ const n=await api("/api/editor/info?id="+encodeURIComponent(id)); if(n.ok){ E=n; drawEdits(); } }catch(e){} }
  function drawEdits(){ $("#edList").innerHTML=E.edits.length?E.edits.slice().reverse().map(n=>`<div class="check"><b>${esc(n)}</b><div class="btns" style="margin-left:auto"><button class="btn sm" data-ep="${esc(n)}">Dekho</button><button class="btn sm pri" data-ea="${esc(n)}">Isse upload wali video banao</button></div></div>`).join("")+(E.has_original?'<div class="btns" style="margin-top:10px"><button class="btn sm" id="edRest">Original wapas lagao</button></div>':""):'<div class="muted">Abhi koi edit nahi bani.</div>'; }
  $("#edList").addEventListener("click",async e=>{ const p=e.target.closest("[data-ep]"),a=e.target.closest("[data-ea]"),r=e.target.closest("#edRest");
    if(p){ const d=$("#player"),pv=$("#playerVideo"); pv.src="/video?id="+encodeURIComponent(id)+"&f="+encodeURIComponent(p.dataset.ep); d.showModal(); pv.play().catch(()=>{}); }
    if(a){ if(!await ask("Ye edit upload wali video banayein?","Original save rahega. Is video par ab 'Upload karo' dabaoge to ye edit wali file jayegi.","Haan")) return; const x=await api("/api/editor/apply",{id,name:a.dataset.ea}); toast(x.ok?"Ho gaya: ab Videos page se upload kar sakte ho":x.error,x.ok?"ok":"bad"); open2(); }
    if(r){ const x=await api("/api/editor/restore",{id}); toast(x.ok?"Original wapas aa gayi":x.error,x.ok?"ok":"bad"); } });
  $("#edTrSave").onclick=async()=>{ const r=await api("/api/editor/transition",{mode:$("#edTr").value}); toast(r.ok?"Transition save hua (agli videos par lagega)":r.error,r.ok?"ok":"bad"); };
  $("#edSel").onchange=()=>{ window.EDIT_ID=$("#edSel").value; open(); };
  registerPage("editor","Editor","Video kato, rang badlo, music aur title lagao",ICON,()=>{ fillSel(); if($("#edSel").value && (!E||id!==$("#edSel").value)) open(); else if(!$("#edSel").value){ setState("idle","Koi video nahi"); } });
})();
