(function(){
  const ICON='<path d="M12 3a3 3 0 00-3 3v6a3 3 0 006 0V6a3 3 0 00-3-3zM5 11a7 7 0 0014 0M12 18v3"/>';
  let V=null, sel="", src="sample", fl={lang:"",gen:"",q:""}, audio=null, busyId="";
  const L={"Hindi":"Hindi","Indian English":"Indian English","English":"English"};
  function langOk(v){ if(!fl.lang) return true; if(fl.lang==="English") return v.lang.startsWith("English")&&v.lang!=="Indian English"; return v.lang.includes(fl.lang); }
  function draw(){ if(!V) return; const list=V.voices.filter(v=>langOk(v)&&(!fl.gen||v.gender===fl.gen)&&(!fl.q||(v.style+" "+v.label+" "+v.lang).toLowerCase().includes(fl.q)));
    $("#vNow").textContent=labelOf(V.current.voice)+" · speed "+V.current.rate+" · volume "+V.current.volume;
    $("#vList").innerHTML=list.length?list.map(v=>`<div class="vcard" style="padding:14px;gap:8px"><div class="row" style="justify-content:space-between"><b>${esc(v.label)}</b>${v.id===sel?'<span class="badge ok">Chuni hui</span>':''}</div>
      <small class="muted">${esc(v.lang)}${v.gender!=="-"?" · "+esc(v.gender):""}</small><div>${esc(v.style)}</div><small class="muted">${esc(v.provider)}</small>
      <div class="row"><button class="btn sm" data-vplay="${esc(v.id)}" ${busyId===v.id?"disabled":""}>${busyId===v.id?"Ban rahi hai...":"▶ Suno"}</button><button class="btn sm" data-vpick="${esc(v.id)}">Ye chuno</button></div></div>`).join(""):'<div class="empty"><b>Koi voice nahi mili</b>Filter badal ke dekho.</div>';
  }
  function labelOf(id){ const v=V&&V.voices.find(x=>x.id===id); return v?v.label+" ("+v.lang+")":id; }
  async function load(){ try{ V=await api("/api/voices"); sel=sel||V.current.voice; $("#vRate").value=V.current.rate; $("#vVol").value=V.current.volume; sync(); draw(); revo(); mLoad(); }catch(e){ $("#vList").innerHTML='<div class="empty"><b>Voice list nahi mili</b>'+esc(e.message||e)+'</div>'; } }
  function sync(){ $("#vRateV").textContent=$("#vRate").value+"x"; $("#vVolV").textContent=$("#vVol").value+"x"; }
  function seg(id,key){ $("#"+id).addEventListener("click",e=>{ const b=e.target.closest("button"); if(!b) return; $$("#"+id+" button").forEach(x=>x.classList.toggle("on",x===b)); fl[key]=b.dataset.v; draw(); }); }
  seg("vLang","lang"); seg("vGen","gen");
  $("#vFind").oninput=e=>{ fl.q=e.target.value.trim().toLowerCase(); draw(); };
  $("#vRate").oninput=sync; $("#vVol").oninput=sync;
  $("#vSrc").addEventListener("click",e=>{ const b=e.target.closest("button"); if(!b) return; src=b.dataset.s; $$("#vSrc button").forEach(x=>x.classList.toggle("on",x===b)); $("#vText").hidden=src!=="text"; });
  async function play(id){ busyId=id; draw(); $("#vErr").hidden=true;
    try{ const q=new URLSearchParams({voice:id,rate:$("#vRate").value,volume:$("#vVol").value,source:src,text:$("#vText").value});
      const r=await fetch("/api/voice/preview?"+q); const ct=r.headers.get("content-type")||"";
      if(!ct.includes("audio")){ const j=await r.json(); throw new Error(j.error||"Voice sample nahi bana"); }
      const blob=await r.blob(); if(audio){ audio.pause(); } audio=new Audio(URL.createObjectURL(blob)); await audio.play();
    }catch(e){ $("#vErr").textContent=(e.message||e)+" (Sample banane ke liye internet chahiye.)"; $("#vErr").hidden=false; }
    busyId=""; draw(); }
  $("#vList").addEventListener("click",e=>{ const p=e.target.closest("[data-vplay]"), k=e.target.closest("[data-vpick]"); if(p) play(p.dataset.vplay); if(k){ sel=k.dataset.vpick; draw(); $("#vNote").textContent="Chuni: "+labelOf(sel)+" (abhi save nahi hui)"; } });
  $("#vSave").onclick=async()=>{ const r=await api("/api/voice/save",{voice:sel,rate:$("#vRate").value,volume:$("#vVol").value});
    if(r.ok){ toast("Voice save ho gayi: "+labelOf(sel),"ok"); $("#vNote").textContent="Save ho gayi."; load(); } else toast(r.error||"Save nahi hui","bad"); };
  /* ---- background music ---- */
  let M=null, mSel="random", mMode="random";
  function mLabel(){ return mSel==="none"?"Koi music nahi":(mSel==="random"?"Auto":mSel)+" · awaaz "+Math.round(($("#mVol").value||0.15)*100)+"%"; }
  function mDraw(){ if(!M) return; $("#mNow").textContent=mLabel(); $("#mVolBox").hidden=mSel==="none"; $("#mVolV").textContent=Math.round($("#mVol").value*100)+"%";
    $$("#mMode button").forEach(b=>b.classList.toggle("on",b.dataset.m===mMode));
    $("#mSongs").hidden=mMode!=="song";
    $("#mSongs").innerHTML=M.songs.map(n=>`<div class="vcard" style="padding:12px;gap:6px"><div class="row" style="justify-content:space-between"><b>${esc(n)}</b>${n===mSel?'<span class="badge ok">Chuna hua</span>':''}</div><div class="row"><button class="btn sm" data-msong="${esc(n)}">▶ Suno</button><button class="btn sm" data-mpick="${esc(n)}">Ye chuno</button></div></div>`).join(""); }
  async function mLoad(){ try{ M=await api("/api/music"); mSel=M.current.music; mMode=mSel==="none"?"none":(mSel==="random"?"random":"song"); $("#mVol").value=M.current.volume||0.15; $("#mSfx").checked=M.current.sfx!==false; mDraw(); }catch(e){ $("#mNow").textContent="Music list nahi mili: "+(e.message||e); } }
  $("#mMode").addEventListener("click",e=>{ const b=e.target.closest("button"); if(!b) return; mMode=b.dataset.m; if(mMode!=="song") mSel=mMode; else if(mSel==="none"||mSel==="random") mSel=M&&M.songs[0]||"random"; mDraw(); });
  $("#mVol").oninput=mDraw;
  $("#mSongs").addEventListener("click",async e=>{ const p=e.target.closest("[data-msong]"), k=e.target.closest("[data-mpick]");
    if(k){ mSel=k.dataset.mpick; mDraw(); }
    if(p){ const pl=$("#mPlayer"); pl.hidden=false; pl.src="/api/music/file?name="+encodeURIComponent(p.dataset.msong); pl.volume=Math.min(1,Math.max(0.05,$("#mVol").value*3)); try{ await pl.play(); }catch(x){} } });
  $("#mSave").onclick=async()=>{ const r=await api("/api/music/save",{music:mSel,volume:$("#mVol").value,sfx:$("#mSfx").checked});
    if(r.ok){ toast("Music save ho gaya","ok"); $("#mNote").textContent="Save ho gaya. Agle video se lagega."; mLoad(); } else toast(r.error||"Save nahi hua","bad"); };
  function revo(){ const vs=(typeof S!=="undefined"&&S&&S.videos)?S.videos.slice(0,6):[]; $("#vRevo").innerHTML=vs.length?vs.map(v=>`<div class="check"><div><b>${esc(v.topic)}</b><small>${esc(when(v.time))}</small></div><button class="btn sm" style="margin-left:auto" data-revoice="${esc(v.id)}">Chuni hui voice se dobara banao</button></div>`).join(""):'<div class="empty"><b>Abhi koi video nahi</b>Pehle ek video banao.</div>'; }
  $("#vRevo").addEventListener("click",async e=>{ const b=e.target.closest("[data-revoice]"); if(!b) return;
    if(!await ask("Voice badal ke dobara banao?","Chuni hui voice: "+labelOf(V.current.voice)+". Naya video banega (kuch minute), upload nahi hoga.","Haan, banao")) return;
    const r=await api("/api/run",{action:"revoice",id:b.dataset.revoice}); if(!r.ok) toast(r.message||"Shuru nahi hua","bad"); else { toast("Shuru ho gaya","ok"); go("run"); } });
  registerPage("voice","Voice Studio","Voice sunke chuno, speed aur volume set karo",ICON,load);
})();
