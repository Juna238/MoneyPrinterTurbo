(function(){
  const ICON='<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>';
  const NAME={youtube:"YouTube",instagram:"Instagram",tiktok:"TikTok"};
  let timer=null, busy=false, detail={};
  const fmt=v=>typeof v==="number"?(Number.isInteger(v)?v.toLocaleString("en-IN"):v.toFixed(1)):v;
  function spark(vals){ const w=260,h=44,mx=Math.max(...vals),mn=Math.min(...vals),r=mx-mn||1; const pts=vals.map((v,i)=>`${(i/(vals.length-1)*w).toFixed(1)},${(h-4-(v-mn)/r*(h-8)).toFixed(1)}`).join(" ");
    return `<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" preserveAspectRatio="none"><polyline fill="none" stroke="var(--acc)" stroke-width="2" points="${pts}"/></svg>`; }
  async function load(){ if(busy) return; busy=true; $("#anRefresh").disabled=true;
    try{ const [o,h]=await Promise.all([api("/api/analytics"),api("/api/analytics/history")]); draw(o,h); }
    catch(e){ $("#anUpdated").textContent="Analytics nahi mila: "+(e.message||e); }
    busy=false; $("#anRefresh").disabled=false; }
  function draw(o,h){
    if(!o.ok){ $("#anUpdated").textContent=o.error; $("#anPlat").innerHTML=""; }
    else { $("#anUpdated").textContent="Aakhri update: "+o.updated+" · profile: "+o.profile+" · "+o.note;
      $("#anPlat").innerHTML=o.platforms.map(p=>`<div class="card"><h2>${esc(NAME[p.platform]||p.platform)}</h2>`+
        (!p.ok?`<div class="hint">Available nahi: ${esc(p.error)}</div>`:p.empty?'<div class="muted">Is account ke liye abhi koi number nahi mila (naya account ya platform ne data nahi diya).</div>':
        `<div class="grid g4">${p.tiles.map(t=>`<div class="card stat" style="margin:0"><div class="k">${esc(t.label)}</div><div class="v acc">${fmt(t.value)}</div></div>`).join("")}</div>`+
        p.series.map(s=>`<div style="margin-top:12px"><small class="muted">${esc(s.label)}</small>${spark(s.values)}</div>`).join(""))+`</div>`).join(""); }
    if(!h.ok){ $("#anHist").innerHTML='<div class="muted">'+esc(h.error)+'</div>'; return; }
    $("#anHist").innerHTML=h.rows.length?`<table class="tbl"><thead><tr><th>Kab</th><th>Platform</th><th>Status</th><th>Detail</th></tr></thead><tbody>${h.rows.map((r,i)=>`<tr><td class="when">${esc(r.time)}</td><td>${esc(NAME[r.platform]||r.platform)}</td>
      <td><span class="badge ${r.success?"ok":"fail"}">${r.success?"Upload hua":"Fail"}</span></td><td class="t">${esc(r.title).slice(0,70)}${r.url?` <a href="${esc(r.url)}" target="_blank" rel="noopener">Link</a>`:""}${r.error?`<div class="why">${esc(r.error)}</div>`:""}
      ${r.success&&r.request_id?`<div><button class="btn sm" data-anp="${esc(r.request_id)}|${esc(r.platform)}">Is video ke numbers</button> <span id="anp-${esc(r.request_id)}-${esc(r.platform)}"></span></div>`:""}</td></tr>`).join("")}</tbody></table>${h.in_progress?`<p class="muted">${h.in_progress} upload abhi chal rahi hai.</p>`:""}`:'<div class="empty"><b>Abhi koi upload record nahi</b></div>'; }
  $("#anHist").addEventListener("click",async e=>{ const b=e.target.closest("[data-anp]"); if(!b) return; const [rid,pf]=b.dataset.anp.split("|"); b.disabled=true;
    const r=await api("/api/analytics/post?request_id="+encodeURIComponent(rid)+"&platform="+encodeURIComponent(pf)); const box=document.getElementById("anp-"+rid+"-"+pf);
    box.innerHTML=r.ok?(r.tiles.length?r.tiles.map(t=>`<span class="badge info">${esc(t.label)}: ${fmt(t.value)}</span>`).join(" "):'<span class="muted">Abhi numbers nahi aaye (platform thoda time leta hai)</span>'):'<span class="muted">'+esc(r.error)+'</span>'; b.disabled=false; });
  $("#anRefresh").onclick=load;
  registerPage("analytics","Analytics","Channel aur video ka live haal",ICON,()=>{ load(); clearInterval(timer); timer=setInterval(()=>{ if(page==="analytics"&&$("#anAuto").checked) load(); },120000); });
})();
