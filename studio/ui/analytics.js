(function(){
  const ICON='<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>';
  const NAME={youtube:"YouTube",instagram:"Instagram",tiktok:"TikTok"};
  const svg=d=>`<svg viewBox="0 0 24 24">${d}</svg>`;
  const IC={subs:svg('<circle cx="9" cy="8" r="4"/><path d="M2 21v-1a7 7 0 0114 0v1M19 8v6M22 11h-6"/>'),views:svg('<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>'),
    likes:svg('<path d="M12 21s-8-4.7-8-11a4.5 4.5 0 018-2.8A4.5 4.5 0 0120 10c0 6.3-8 11-8 11z"/>'),comments:svg('<path d="M21 12a8 8 0 01-11.6 7.1L4 21l1.9-5.4A8 8 0 1121 12z"/>'),
    follow:svg('<rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><path d="M17.5 6.5h.01"/>'),reach:svg('<path d="M3 17l6-6 4 4 8-8M15 7h6v6"/>')};
  const CONNECT=/not connected|not linked|no .{0,30}account|connect (your|the)|re-?connect|re-?auth|token.{0,30}(expired|invalid|revoked)/i;
  let timer=null, busy=false, data=null, hist=null, range=30, pick="", points=[];
  const views={};   // post numbers already fetched, kept across auto refresh
  const fmt=v=>typeof v==="number"?(Number.isInteger(v)?v.toLocaleString("en-IN"):v.toFixed(1)):v;
  const day=s=>{ const d=new Date(s+"T00:00:00Z"); return isNaN(d)?s:d.toLocaleDateString("en-IN",{day:"numeric",month:"short",timeZone:"UTC"}); };
  const okUrl=u=>/^https?:\/\//i.test(u||"");

  async function load(){ if(busy) return; busy=true; $("#anRefresh").disabled=true; $("#anRefresh").innerHTML='<span class="spin"></span> Load...';
    if(!data) $("#anUpdated").textContent="Numbers la rahe hain...";
    try{ const [o,h]=await Promise.all([api("/api/analytics"),api("/api/analytics/history")]); data=o; hist=h; draw(); }
    catch(e){ $("#anUpdated").textContent="Analytics nahi mila: "+(e.message||e)+(data?" (purane numbers dikh rahe hain)":""); }
    busy=false; $("#anRefresh").disabled=false; $("#anRefresh").textContent="↻ Refresh"; }

  /* ---- headline numbers ---- */
  const plats=()=>data&&data.ok?data.platforms.filter(p=>p.ok):[];
  function num(platform,...keys){ const p=plats().find(x=>x.platform===platform); if(!p) return null; for(const k of keys){ const t=p.tiles.find(t=>t.key===k); if(t) return t.value; } return null; }
  function total(key){ const parts=plats().map(p=>[p.platform,num(p.platform,key)]).filter(x=>x[1]!==null); return parts.length?{v:parts.reduce((a,x)=>a+x[1],0),parts}:null; }
  function metricName(p,s){ return /^reach/i.test(s.key)&&p.metric==="views"?"views":s.key.replace(/_?time_?series$|_?series$/i,"").replace(/_/g," ")||"numbers"; }
  function allSeries(){ const out=[]; for(const p of plats()) for(const s of p.series) out.push({id:p.platform+":"+s.key,platform:p.platform,metric:metricName(p,s),values:s.values,dates:s.dates||null}); return out; }
  /* last 7 days against the 7 before them: only from a daily series that really has 14 points */
  function trend(metric,platform){ const s=allSeries().find(x=>x.metric===metric&&(!platform||x.platform===platform)); if(!s||s.values.length<14) return "";
    const v=s.values, sum=a=>a.reduce((x,y)=>x+y,0), a=sum(v.slice(-7)), b=sum(v.slice(-14,-7)); if(b<=0) return "";
    const pct=(a-b)/b*100, up=pct>=0.5, down=pct<=-0.5;
    return `<div class="trend ${up?"up":down?"down":""}" title="${esc(NAME[s.platform]||s.platform)}: aakhri 7 din ${esc(fmt(a))}, usse pehle ke 7 din ${esc(fmt(b))}">${up?"▲":down?"▼":"●"} ${Math.abs(pct).toFixed(0)}% <span>7 din · ${esc(NAME[s.platform]||s.platform)}</span></div>`; }
  function tile(label,icon,cls,value,sub,tr){ return `<div class="an-tile"><span class="iconbox ${cls}">${icon}</span><div style="min-width:0"><div class="k">${label}</div>
      <div class="v ${value===null?"na":""}">${value===null?"Available nahi":esc(fmt(value))}</div>${sub?`<div class="s">${sub}</div>`:""}${tr||""}</div></div>`; }
  function sumTile(label,icon,cls,key,tr){ const t=total(key); const sub=t?t.parts.map(([p,v])=>`${esc(NAME[p]||p)} ${esc(fmt(v))}`).join(" · "):"Platform ne ye number nahi diya"; return tile(label,icon,cls,t?t.v:null,sub,tr); }
  function single(label,icon,cls,platform,keys,tr){ const v=num(platform,...keys); const p=data&&data.ok&&data.platforms.find(x=>x.platform===platform);
    const why=v!==null?NAME[platform]:!p?NAME[platform]+" upload settings mein chuna nahi hai":!p.ok?NAME[platform]+" ke numbers nahi mile":"Platform ne ye number nahi diya";
    return tile(label,icon,cls,v,esc(why),tr); }
  function drawTiles(){ if(!data||!data.ok){ $("#anTiles").innerHTML=""; return; }
    $("#anTiles").innerHTML=single("YouTube subscribers",IC.subs,"bad","youtube",["subscribers","followers"])+sumTile("Views",IC.views,"","views",trend("views"))+sumTile("Likes",IC.likes,"vio","likes")
      +sumTile("Comments",IC.comments,"warn","comments")+single("Instagram followers",IC.follow,"vio","instagram",["followers"])+single("Reach",IC.reach,"ok","instagram",["reach"],trend("reach","instagram")); }

  /* ---- connection states ---- */
  function connCard(title,text,reason,action){ return `<div class="card an-conn"><span class="iconbox warn">${svg('<path d="M10 14a5 5 0 007 0l3-3a5 5 0 00-7-7l-1 1M14 10a5 5 0 00-7 0l-3 3a5 5 0 007 7l1-1"/>')}</span><div class="tx"><h2>${title}</h2><div class="muted">${text}</div>${reason?`<div class="why" style="font-size:12.5px;color:var(--mut);margin-top:6px;overflow-wrap:anywhere">Wajah: ${esc(reason)}</div>`:""}</div><div class="btns">${action}</div></div>`; }
  const CONNECT_BTN='<a class="btn sm pri" href="https://app.upload-post.com" target="_blank" rel="noopener">Upload-Post mein connect karo</a>';
  function drawConnect(){ let h="";
    if(data&&!data.ok) h=connCard("Analytics ke liye setup baaki hai",esc(data.error||""),"",'<button class="btn sm pri" data-ago="settings">Settings kholo</button> '+CONNECT_BTN);
    else if(data) for(const p of data.platforms.filter(p=>!p.ok)){ const n=esc(NAME[p.platform]||p.platform);
      h+=CONNECT.test(p.error||"")?connCard(n+" connect nahi hai",`${n} ko apne Upload-Post profile se jodo, phir yahan Refresh dabao.`,p.error,CONNECT_BTN)
        :connCard(n+" ke numbers abhi nahi mile","Thodi der baad Refresh karo.",p.error,""); }
    $("#anConnect").innerHTML=h; }

  /* ---- chart ---- */
  function slice(s){ let pts=s.values.map((v,i)=>({v,d:s.dates?s.dates[i]:""}));
    if(s.dates){ pts.sort((a,b)=>a.d<b.d?-1:1); const last=Date.parse(pts[pts.length-1].d+"T00:00:00Z"), from=last-(range-1)*864e5; pts=pts.filter(p=>Date.parse(p.d+"T00:00:00Z")>=from); }
    else pts=pts.slice(-range);
    return pts; }
  function drawChart(){ const list=allSeries(); if(!list.find(x=>x.id===pick)) pick=(list.find(x=>x.platform==="instagram"&&x.metric==="reach")||list[0]||{}).id||"";
    $("#anSeries").innerHTML=list.length>1?list.map(x=>`<button data-as="${esc(x.id)}" class="${x.id===pick?"on":""}" aria-pressed="${x.id===pick}">${esc(NAME[x.platform]||x.platform)} ${esc(x.metric)}</button>`).join(""):"";
    const s=list.find(x=>x.id===pick); points=s?slice(s):[];
    if(!s||points.length<2){ $("#anChart").innerHTML='<div class="empty"><b>Chart ke liye roz ka data nahi mila</b>Naya account ho to platform thode din baad data deta hai.</div>'; $("#anRangeNote").textContent=""; $("#anTableBox").hidden=true; return; }
    const label=(NAME[s.platform]||s.platform)+" "+s.metric, dated=!!s.dates;
    const span=dated?Math.round((Date.parse(points[points.length-1].d)-Date.parse(points[0].d))/864e5)+1:points.length;
    $("#anRangeNote").textContent=label+" · "+(dated?day(points[0].d)+" se "+day(points[points.length-1].d)+" tak":points.length+" data points (platform ne tareekh nahi di)")+(span<range?" · "+range+" din maange the, platform ne sirf "+span+(dated?" din":" points")+" ka data diya":"");
    paint(label);
    $("#anTableBox").hidden=false; $("#anTable").innerHTML=`<table class="tbl"><thead><tr><th>${dated?"Tareekh":"Point"}</th><th>${esc(label)}</th></tr></thead><tbody>${points.map((p,i)=>`<tr><td>${esc(p.d?day(p.d):String(i+1))}</td><td>${esc(fmt(p.v))}</td></tr>`).join("")}</tbody></table>`; }
  /* monotone cubic: a smooth line that never dips below or rises above the real points */
  function smooth(x,y){ const n=x.length, d=[], m=[]; for(let i=0;i<n-1;i++) d[i]=(y[i+1]-y[i])/(x[i+1]-x[i]);
    m[0]=d[0]; m[n-1]=d[n-2]; for(let i=1;i<n-1;i++) m[i]=d[i-1]*d[i]<=0?0:(d[i-1]+d[i])/2;
    for(let i=0;i<n-1;i++){ if(d[i]===0){ m[i]=m[i+1]=0; continue; } const a=m[i]/d[i], b=m[i+1]/d[i], h=Math.hypot(a,b); if(h>3){ m[i]=3/h*a*d[i]; m[i+1]=3/h*b*d[i]; } }
    let path=`M${x[0]},${y[0]}`; for(let i=0;i<n-1;i++){ const k=(x[i+1]-x[i])/3; path+=`C${x[i]+k},${y[i]+m[i]*k} ${x[i+1]-k},${y[i+1]-m[i+1]*k} ${x[i+1]},${y[i+1]}`; } return path; }
  function niceMax(v){ if(v<=4) return 4; const p=Math.pow(10,Math.floor(Math.log10(v))); for(const k of [1,2,4,5,8,10]) if(v<=k*p) return k*p; return 10*p; }
  const short=v=>v>=1e7?+(v/1e7).toFixed(1)+"Cr":v>=1e5?+(v/1e5).toFixed(1)+"L":v>=1e3?+(v/1e3).toFixed(1)+"K":String(+v.toFixed(1));
  function paint(label){ const box=$("#anChart"), W=Math.max(260,box.clientWidth||700), H=W<500?200:250, L=44, R=12, T=12, B=26;
    const max=niceMax(Math.max(...points.map(p=>p.v),0)), n=points.length;
    const X=i=>L+(n===1?0:i/(n-1)*(W-L-R)), Y=v=>T+(1-v/max)*(H-T-B), xs=points.map((_,i)=>+X(i).toFixed(2)), ys=points.map(p=>+Y(p.v).toFixed(2));
    const line=smooth(xs,ys), every=Math.max(1,Math.ceil(n/(W<500?4:7)));
    let g=""; for(let k=0;k<=4;k++){ const v=max*k/4, y=Y(v); g+=`<line class="gridl" x1="${L}" x2="${W-R}" y1="${y}" y2="${y}"/><text class="axl" x="${L-8}" y="${y+4}" text-anchor="end">${short(v)}</text>`; }
    for(let i=n-1;i>=0;i-=every) g+=`<text class="axl" x="${xs[i]}" y="${H-6}" text-anchor="${i===n-1?"end":i===0?"start":"middle"}">${esc(points[i].d?day(points[i].d):String(i+1))}</text>`;
    box.innerHTML=`<svg viewBox="0 0 ${W} ${H}" height="${H}" tabindex="0" role="img" aria-label="${esc(label)} ka line chart, ${n} points. Teer wale button se har point padho.">
      <defs><linearGradient id="anFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" style="stop-color:var(--chart);stop-opacity:.18"/><stop offset="1" style="stop-color:var(--chart);stop-opacity:0"/></linearGradient></defs>
      ${g}<path d="${line}L${xs[n-1]},${Y(0)}L${xs[0]},${Y(0)}Z" fill="url(#anFill)"/><path d="${line}" fill="none" style="stroke:var(--chart)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
      <line id="anCross" y1="${T}" y2="${H-B}" style="stroke:var(--dim)" stroke-width="1" visibility="hidden"/><circle id="anDot" r="5" style="fill:var(--chart);stroke:var(--card)" stroke-width="2" visibility="hidden"/></svg><div class="an-tip" hidden></div>`;
    const el=box.querySelector("svg"), tip=box.querySelector(".an-tip"); let at=-1;
    function show(i){ at=Math.max(0,Math.min(n-1,i)); const x=xs[at], y=ys[at], k=el.clientWidth/W||1;
      const c=el.querySelector("#anCross"), d=el.querySelector("#anDot"); c.setAttribute("x1",x); c.setAttribute("x2",x); d.setAttribute("cx",x); d.setAttribute("cy",y); c.setAttribute("visibility","visible"); d.setAttribute("visibility","visible");
      tip.textContent=""; const b=document.createElement("b"); b.textContent=fmt(points[at].v); tip.append(b,document.createTextNode((points[at].d?day(points[at].d):"Point "+(at+1))+" · "+label));
      tip.hidden=false; const w=tip.offsetWidth; tip.style.left=Math.max(0,Math.min(box.clientWidth-w,x*k-w/2))+"px"; tip.style.top=Math.max(0,y*k-62)+"px"; }
    function hide(){ tip.hidden=true; el.querySelector("#anCross").setAttribute("visibility","hidden"); el.querySelector("#anDot").setAttribute("visibility","hidden"); }
    const move=e=>{ const r=el.getBoundingClientRect(), x=(e.clientX-r.left)/r.width*W; show(Math.round((x-L)/(W-L-R)*(n-1))); };
    el.addEventListener("pointermove",move); el.addEventListener("pointerdown",move); el.addEventListener("pointerleave",hide);
    el.addEventListener("focus",()=>show(at<0?n-1:at)); el.addEventListener("blur",hide);
    el.addEventListener("keydown",e=>{ const k={ArrowLeft:-1,ArrowRight:1}[e.key]; if(!k) return; e.preventDefault(); show((at<0?n-1:at)+k); }); }

  /* ---- every other number, per platform ---- */
  function drawMore(){ $("#anPlat").innerHTML=plats().map(p=>`<div class="card"><h2>${esc(NAME[p.platform]||p.platform)}: saare numbers</h2>`+
      (p.tiles.length?`<div class="an-more" style="margin-top:10px">${p.tiles.map(t=>`<div><small>${esc(t.label)}</small><b>${esc(fmt(t.value))}</b></div>`).join("")}</div>`
        :'<div class="muted">Is account ke liye abhi koi number nahi mila (naya account ya platform ne data nahi diya).</div>')+`</div>`).join(""); }

  /* ---- upload history ---- */
  function thumbFor(url){ const v=url&&((S&&S.videos)||[]).find(x=>x.thumb&&Object.values(x.links||{}).includes(url)); return v?`<img class="thumbx" src="/thumb?id=${encodeURIComponent(v.id)}" alt="" loading="lazy">`
      :`<span class="thumbx" title="Is upload ki thumbnail is computer par nahi hai">${svg('<path d="M8 5l12 7-12 7z"/>')}</span>`; }
  function viewsCell(r){ if(!r.success||!r.request_id) return '<span class="muted">—</span>'; const key=r.request_id+"|"+r.platform, c=views[key];
    if(!c) return `<button class="btn sm" data-anp="${esc(key)}">Views dekho</button>`;
    if(c==="busy") return '<span class="spin" aria-label="Load ho raha hai"></span>';
    if(c.error) return `<span class="muted" style="font-size:12.5px">${esc(c.error)}</span><button class="btn sm" data-anp="${esc(key)}">Dobara</button>`;
    if(!c.tiles.length) return `<span class="muted" style="font-size:12.5px">Abhi numbers nahi aaye (platform thoda time leta hai)</span><button class="btn sm" data-anp="${esc(key)}">Dobara</button>`;
    return c.tiles.map(t=>`<span class="badge info">${esc(t.label)}: ${esc(fmt(t.value))}</span>`).join(""); }
  function drawHist(){ const h=hist; if(!h) return; if(!h.ok){ $("#anHist").innerHTML='<div class="muted">'+esc(h.error)+'</div>'; return; }
    $("#anHist").innerHTML=h.rows.length?`<div class="hrow hh"><span></span><span>Video</span><span>Tareekh</span><span>Platform</span><span>Status</span><span>Views</span></div>`+h.rows.map(r=>`<div class="hrow">
        <div class="c-th">${thumbFor(r.url)}</div>
        <div class="c-tt" style="min-width:0"><div class="ttl">${esc(String(r.title||"(title nahi)").slice(0,90))}</div>${okUrl(r.url)?`<a href="${esc(r.url)}" target="_blank" rel="noopener" style="font-size:12.5px">Link ↗</a>`:""}${r.error?`<div class="why">${esc(r.error)}</div>`:""}</div>
        <div class="c-dt when">${esc(r.time)}</div><div class="c-pf">${esc(NAME[r.platform]||r.platform)}</div>
        <div class="c-st"><span class="badge ${r.success?"ok":"fail"}">${r.success?"Upload hua":"Fail"}</span></div>
        <div class="c-vw vw">${viewsCell(r)}</div></div>`).join("")+(h.in_progress?`<p class="muted">${esc(h.in_progress)} upload abhi chal rahi hai.</p>`:""):'<div class="empty"><b>Abhi koi upload record nahi</b>Pehli video upload hone ke baad yahan dikhegi.</div>'; }

  function draw(){ const o=data;
    $("#anUpdated").textContent=o.ok?"Aakhri update: "+o.updated+" · profile: "+o.profile+" · "+o.note:"Numbers nahi aaye";
    drawConnect(); drawTiles(); drawChart(); drawMore(); drawHist(); }

  $("#anRange").addEventListener("click",e=>{ const b=e.target.closest("[data-d]"); if(!b) return; range=+b.dataset.d; $$("#anRange button").forEach(x=>x.classList.toggle("on",x===b)); if(data) drawChart(); });
  $("#anSeries").addEventListener("click",e=>{ const b=e.target.closest("[data-as]"); if(!b) return; pick=b.dataset.as; drawChart(); });
  $("#anConnect").addEventListener("click",e=>{ const b=e.target.closest("[data-ago]"); if(b) go(b.dataset.ago); });
  $("#anHist").addEventListener("click",async e=>{ const b=e.target.closest("[data-anp]"); if(!b) return; const key=b.dataset.anp, [rid,pf]=key.split("|"); views[key]="busy"; drawHist();
    let r; try{ r=await api("/api/analytics/post?request_id="+encodeURIComponent(rid)+"&platform="+encodeURIComponent(pf)); }catch(x){ r={ok:false,error:"Server se jawab nahi aaya"}; }
    views[key]=r.ok?{tiles:r.tiles}:{error:r.error||"Nahi mila"}; drawHist(); });
  let width=0; if(window.ResizeObserver) new ResizeObserver(()=>{ const w=$("#anChart").clientWidth; if(w&&w!==width){ width=w; if(data) drawChart(); } }).observe($("#anChart"));
  $("#anRefresh").onclick=load;
  registerPage("analytics","Analytics","Channel aur video ka live haal",ICON,()=>{ load(); clearInterval(timer); timer=setInterval(()=>{ if(page==="analytics"&&$("#anAuto").checked) load(); },120000); });
})();
