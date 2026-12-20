(function(){
  const ICON='<rect x="2" y="4" width="20" height="16" rx="3"/><path d="M2 9h20M7 4v5M12 4v5M17 4v5"/>';
  let st={mode:"search",q:"",page:1,hits:[],picks:[],keep:"once",busy:false,info:null};
  const byId=id=>st.picks.find(p=>String(p.id)===String(id));
  function card(h,key){ const on=byId(h.id);
    return `<div class="vcard"><div class="th" data-cplay="${h.id}" style="aspect-ratio:16/10"><img src="${esc(h.thumb)}" alt="" style="width:100%;height:100%;object-fit:cover" loading="lazy"><div class="play"><span><svg width="20" height="20" viewBox="0 0 24 24" fill="#fff"><path d="M8 5v14l11-7z"/></svg></span></div></div>
    <div class="meta"><small class="muted">${h.duration}s · ${esc(h.quality)} · ${h.orientation==="vertical"?"vertical":"landscape"}</small>
      <div style="font-size:12.5px">${esc(h.tags.slice(0,4).join(", "))}</div>
      ${h.relevance!=null?`<small class="muted">Match: ${h.relevance}%</small>`:""}
      ${h.flags.map(f=>`<span class="badge warn" style="font-size:11px">${esc(f)}</span>`).join(" ")}
      <small class="muted"><a href="${esc(h.page)}" target="_blank" rel="noopener">Pixabay · ${esc(h.user)}</a></small></div>
    <div class="acts"><button class="btn sm ${on?"":"pri"}" data-cadd="${h.id}" data-ckey="${key}">${on?"Hatao":"Chuno"}</button></div></div>`; }
  function drawPicks(){ $("#clCount").textContent=st.picks.length;
    $("#clPicks").innerHTML=st.picks.length?st.picks.map((p,i)=>`<div class="check"><span class="muted">${i+1}</span><img src="${esc(p.thumb||"")}" alt="" style="width:64px;height:40px;object-fit:cover;border-radius:6px"><div><b style="font-size:13px">${esc((p.tags||[]).slice(0,3).join(", "))}</b><small>${p.duration}s${p.dl?" · PC par save":""}</small></div>
      <div class="btns" style="margin-left:auto;gap:4px"><button class="btn sm" data-cup="${i}">↑</button><button class="btn sm" data-cdn="${i}">↓</button><button class="btn sm" data-crm="${i}">✕</button></div></div>`).join(""):'<div class="muted">Abhi koi clip nahi chuni. Chuni nahi to video apne aap clips dhundegi.</div>';
    $$("#clKeep button").forEach(b=>b.classList.toggle("on",b.dataset.k===st.keep)); }
  function drawGrid(){ $("#clGrid").innerHTML=st.hits.length?st.hits.map(h=>card(h,"s")).join(""):(st.q?'<div class="card empty" style="grid-column:1/-1"><b>Kuch nahi mila</b>Doosra shabd try karo.</div>':""); }
  async function search(more){ const q=$("#clQ").value.trim(); if(!q) return; if(!more){ st.q=q; st.page=1; st.hits=[]; } else st.page++;
    $("#clGo").disabled=true; $("#clInfo").textContent="Dhundh raha hai...";
    const r=await api("/api/clips/search?q="+encodeURIComponent(st.q)+"&page="+st.page); $("#clGo").disabled=false;
    if(!r.ok){ $("#clInfo").textContent=""; toast(r.error,"bad"); return; }
    st.hits=st.hits.concat(r.hits); $("#clInfo").textContent=r.total+" clips mili (Pixabay). Thumbnail dabao: preview chalega."; $("#clMore").hidden=r.hits.length<12; drawGrid(); }
  function findHit(id){ for(const h of st.hits) if(String(h.id)===String(id)) return h; for(const r of (st.rows||[])) for(const h of r.hits) if(String(h.id)===String(id)) return h; }
  function toggle(id){ const h=findHit(id); const i=st.picks.findIndex(p=>String(p.id)===String(id)); if(i>=0) st.picks.splice(i,1); else if(h) st.picks.push(h); drawPicks(); drawGrid(); drawRows(); }
  function preview(id){ const h=findHit(id); if(!h) return; const d=$("#player"), v=$("#playerVideo"); v.src=h.preview; d.showModal(); v.play().catch(()=>{}); }
  function drawRows(){ if(!st.rows) return; $("#clRows").innerHTML=st.rows.map((r,n)=>{ const chosen=st.picks.find(p=>r.hits.some(h=>String(h.id)===String(p.id)));
    return `<div class="card"><b>${n+1}. ${esc(r.sentence)}</b><div class="muted" style="font-size:12.5px;margin:3px 0 10px">Search word: ${esc(r.term)}${chosen?" · chuni: clip #"+chosen.id:" · koi clip nahi chuni"}</div>
      <div class="vgrid">${r.hits.slice(0,6).map(h=>card(h,"r")).join("")||'<div class="muted">Is vakya ke liye kuch nahi mila.</div>'}</div></div>`; }).join(""); }
  $("#clGo").onclick=()=>search(false); $("#clQ").onkeydown=e=>{ if(e.key==="Enter") search(false); }; $("#clMore").onclick=()=>search(true);
  $("#clMode").addEventListener("click",e=>{ const b=e.target.closest("button"); if(!b) return; st.mode=b.dataset.m; $$("#clMode button").forEach(x=>x.classList.toggle("on",x===b)); $("#clSearch").hidden=st.mode!=="search"; $("#clScript").hidden=st.mode!=="script"; });
  $("#page-clips").addEventListener("click",e=>{ const a=e.target.closest("[data-cadd]"),p=e.target.closest("[data-cplay]"),u=e.target.closest("[data-cup]"),d=e.target.closest("[data-cdn]"),x=e.target.closest("[data-crm]");
    if(a) toggle(a.dataset.cadd); if(p) preview(p.dataset.cplay);
    if(u&&+u.dataset.cup>0){ const i=+u.dataset.cup; [st.picks[i-1],st.picks[i]]=[st.picks[i],st.picks[i-1]]; drawPicks(); }
    if(d&&+d.dataset.cdn<st.picks.length-1){ const i=+d.dataset.cdn; [st.picks[i+1],st.picks[i]]=[st.picks[i],st.picks[i+1]]; drawPicks(); }
    if(x){ st.picks.splice(+x.dataset.crm,1); drawPicks(); drawGrid(); drawRows(); } });
  $("#clKeep").addEventListener("click",e=>{ const b=e.target.closest("button"); if(b){ st.keep=b.dataset.k; drawPicks(); } });
  $("#clLatest").onclick=()=>{ if(st.info&&st.info.script) $("#clScr").value=st.info.script; else toast("Abhi koi script nahi bani. Pehle ek video banao ya script paste karo.","bad"); };
  $("#clPlan").onclick=async()=>{ $("#clPlan").disabled=true; $("#clPlanNote").textContent="Har vakya ke liye clips dhundh raha hai (kuch second)...";
    const r=await api("/api/clips/plan",{topic:st.info?st.info.topic:"",script:$("#clScr").value}); $("#clPlan").disabled=false; $("#clPlanNote").textContent=r.note||"";
    if(!r.ok){ toast(r.error,"bad"); return; } st.rows=r.rows; st.picks=st.picks.filter(p=>!r.rows.some(x=>x.hits.some(h=>h.id===p.id)));
    r.rows.forEach(x=>{ const h=x.hits.find(h=>h.id===x.pick); if(h&&!byId(h.id)) st.picks.push(h); }); drawPicks(); drawRows(); toast("Har vakya ke liye sabse achhi clip pehle se chuni hai. Badalni ho to doosri 'Chuno' dabao.","ok"); };
  $("#clSave").onclick=async()=>{ if(!st.picks.length){ toast("Pehle kuch clips chuno","bad"); return; } $("#clSave").disabled=true;
    for(let i=0;i<st.picks.length;i++){ const p=st.picks[i]; $("#clNote").textContent=`Download ${i+1}/${st.picks.length}...`;
      const r=await api("/api/clips/download",{id:p.id,url:p.download}); if(!r.ok){ toast(r.error,"bad"); $("#clSave").disabled=false; $("#clNote").textContent=""; return; } p.dl=true; }
    const r=await api("/api/clips/save",{items:st.picks.map(p=>({id:p.id,tags:p.tags,duration:p.duration,page:p.page,user:p.user})),mode:st.keep,enabled:true,match_script:$("#clMatch").checked});
    $("#clSave").disabled=false; $("#clNote").textContent=""; if(r.ok){ toast(r.count+" clips save: agli video inhi se banegi.","ok"); drawPicks(); } else toast(r.error||"Save nahi hua","bad"); };
  $("#clClear").onclick=async()=>{ await api("/api/clips/clear",{}); st.picks=[]; drawPicks(); drawGrid(); drawRows(); toast("Chuni hui clips hata di","ok"); };
  async function load(){ try{ st.info=await api("/api/clips"); $("#clNoKey").hidden=st.info.has_key; $("#clMatch").checked=st.info.match_script; st.keep=st.info.mode;
      if(!st.picks.length) st.picks=st.info.items.map(i=>({id:i.id,tags:i.tags,duration:i.duration,page:i.page,user:i.user,thumb:"",dl:true}));
      if(!$("#clQ").value) $("#clQ").value=st.info.topic||""; drawPicks(); }catch(e){} }
  registerPage("clips","Clip Finder","Topic ya script ke hisaab se clips dhundo aur chuno",ICON,load);
})();
