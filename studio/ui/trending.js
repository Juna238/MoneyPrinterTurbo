(function(){
  const ICON='<path d="M3 17l6-6 4 4 8-8M15 7h6v6"/>';
  let T=null, reg="", safe=false, timer=null, extra={}, loading=false;
  const bar=(n,c)=>`<div style="height:6px;background:var(--line);border-radius:4px;overflow:hidden"><div style="width:${n}%;height:100%;background:${c}"></div></div>`;
  const riskCls={"Lower":"ok","Medium":"warn","Higher":"fail"};
  function draw(){ if(!T){ return; }
    $("#trUpdated").textContent="Aakhri update: "+T.updated+" · "+T.items.length+" topics";
    $("#trSources").innerHTML=T.sources.map(s=>`<span class="badge ${s.ok?"ok":"fail"}" title="${esc(s.error||"")}">${esc(s.label)}: ${s.ok?s.count:"fail"}</span>`).join("")+(T.youtube_key?"":'<span class="badge info">YouTube trending: key nahi (Settings)</span>');
    let items=T.items.filter(i=>(!reg||i.regions.includes(reg))&&(!safe||!i.score.sensitive));
    if(!items.length){ $("#trList").innerHTML='<div class="card empty"><b>Is filter mein koi topic nahi</b>Filter badlo ya refresh karo.</div>'; return; }
    $("#trList").innerHTML=items.map((i,n)=>{ const k=i.title, x=extra[k]||{}, sc=i.score, col=sc.total>=70?"var(--ok)":sc.total>=50?"var(--warn)":"var(--bad)";
      const heads=(x.verify&&x.verify.ok?x.verify.headlines:i.news).slice(0,5);
      return `<div class="card"><div class="row" style="align-items:flex-start;gap:16px">
        <div style="min-width:58px;text-align:center"><div style="font-size:28px;font-weight:800;color:${col};line-height:1">${sc.total}</div><small class="muted">score /100</small></div>
        <div class="grow"><b style="font-size:16px">${i.link?`<a href="${esc(i.link)}" target="_blank" rel="noopener" style="color:inherit">${esc(i.title)}</a>`:esc(i.title)}</b>
          <div class="row" style="gap:6px;margin:6px 0">${i.regions.map(r=>`<span class="badge info">${esc(r)}</span>`).join("")}
            <span class="badge ${riskCls[sc.misinfo_risk]||"info"}">Galat-khabar risk: ${esc(sc.misinfo_risk)}</span>
            ${sc.sensitive?'<span class="badge fail">Sensitive topic</span>':''}${sc.growth?`<span class="badge ok">${esc(sc.growth)}</span>`:''}
            <span class="badge info">${esc(sc.publishers)} publishers</span>${i.hours_old!=null?`<span class="badge info">${i.hours_old}h purani</span>`:''}</div>
          <div class="grid g4" style="gap:10px;margin:8px 0"><div><small class="muted">Popularity</small>${bar(sc.popularity,"var(--acc)")}</div><div><small class="muted">Coverage</small>${bar(sc.coverage,"var(--vio)")}</div><div><small class="muted">Freshness</small>${bar(sc.freshness,"var(--ok)")}</div><div><small class="muted">Video ke layak</small>${bar(sc.suitability,"var(--warn)")}</div></div>
          <small class="muted">Popularity ka aadhar: ${esc(sc.basis)} · Sources: ${esc(i.feeds.join(", "))}</small>
          ${heads.length?`<div style="margin-top:8px">${heads.map(h=>`<div style="font-size:13px">• <a href="${esc(h.url||h.link||"#")}" target="_blank" rel="noopener">${esc(h.title)}</a> <span class="muted">${esc(h.source||"")}</span></div>`).join("")}</div>`:""}
          ${x.verify&&!x.verify.ok?`<div class="hint">Sources check nahi ho paya: ${esc(x.verify.error)}</div>`:""}
          ${x.verify&&x.verify.ok?`<div class="muted" style="margin-top:6px">Google News par ${x.verify.publishers} alag publishers mile${x.verify.publishers<3?" (kam: pehle doosre source se confirm karo)":""}.</div>`:""}
          ${x.brief?`<div class="hint" style="white-space:pre-wrap;background:rgba(34,211,238,.07);border-color:rgba(34,211,238,.35);color:var(--ink2)">${esc(x.brief)}</div>`:""}
          <div class="btns" style="margin-top:10px"><button class="btn sm" data-tv="${n}">Sources check karo</button><button class="btn sm" data-tb="${n}">AI research note</button><button class="btn sm pri" data-tu="${n}">Is topic par video banao</button></div>
        </div></div></div>`; }).join("");
    $("#trList")._items=items; }
  async function load(force){ if(loading) return; loading=true; $("#trRefresh").disabled=true; $("#trRefresh").textContent="Load ho raha hai...";
    try{ T=await api("/api/trending"+(force?"?refresh=1":"")); draw(); }
    catch(e){ $("#trUpdated").textContent="Trending nahi mila: "+(e.message||e); }
    loading=false; $("#trRefresh").disabled=false; $("#trRefresh").textContent="Abhi refresh karo"; }
  $("#trRefresh").onclick=()=>load(true);
  $("#trBest").onclick=async()=>{ const b=$("#trBest"); b.disabled=true; b.textContent="Chun raha hai...";
    try{ const r=await api("/api/trending/auto",{}); if(r.ok) toast("Topic chuna aur list ke sabse upar daala: "+r.topic,"ok"); else toast(r.error||"Nahi hua","bad"); }
    catch(e){ toast(e.message||String(e),"bad"); }
    b.disabled=false; b.textContent="Best topic khud chuno"; };
  $("#trEvery").onchange=async e=>{ const r=await api("/api/trending/setting",{on:e.target.checked}); e.target.checked=r.on; toast(r.on?"On: agle Short se":"Off","ok"); };
  api("/api/trending/setting").then(r=>{ $("#trEvery").checked=r.on; }).catch(()=>{});
  $("#trReg").addEventListener("click",e=>{ const b=e.target.closest("button"); if(!b) return; $$("#trReg button").forEach(x=>x.classList.toggle("on",x===b)); reg=b.dataset.v; draw(); });
  $("#trSafe").onchange=e=>{ safe=e.target.checked; draw(); };
  $("#trList").addEventListener("click",async e=>{ const it=$("#trList")._items||[]; const v=e.target.closest("[data-tv]"),b=e.target.closest("[data-tb]"),u=e.target.closest("[data-tu]");
    if(v){ const i=it[v.dataset.tv]; v.disabled=true; v.textContent="Check ho raha hai..."; extra[i.title]={...extra[i.title],verify:await api("/api/trending/verify?q="+encodeURIComponent(i.title))}; draw(); }
    if(b){ const i=it[b.dataset.tb]; const vv=(extra[i.title]||{}).verify; const heads=(vv&&vv.ok?vv.headlines:i.news).map(h=>h.title); b.disabled=true; b.textContent="Likh raha hai...";
      const r=await api("/api/trending/brief",{title:i.title,headlines:heads}); extra[i.title]={...extra[i.title],brief:r.ok?r.text:"Note nahi bana: "+r.error}; draw(); }
    if(u){ const i=it[u.dataset.tu]; if(i.score.sensitive && !await ask("Sensitive topic","Ye topic hinsa ya hadse se juda lag raha hai. Phir bhi video banana hai?","Haan")) return;
      const r=await api("/api/trending/use",{title:i.title}); if(r.ok){ toast("Topic list ke sabse upar daal diya. Ab 'Banao' page par video banao.","ok"); } else toast(r.error||"Nahi hua","bad"); } });
  registerPage("trending","Trending","Live: abhi kya chal raha hai",ICON,()=>{ load(false); clearInterval(timer); timer=setInterval(()=>{ if(page==="trending"&&$("#trAuto").checked) load(false); },300000); });
})();
