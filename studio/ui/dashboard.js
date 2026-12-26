(function(){
  const ICON='<path d="M4 4h7v7H4zM13 4h7v4h-7zM13 10h7v10h-7zM4 13h7v7H4z"/>';
  let timer=null;
  const tile=(label,value,note)=>`<div class="card" style="margin:0"><small class="muted">${label}</small><div style="font-size:28px;font-weight:800">${value}</div>${note?`<small class="muted">${note}</small>`:""}</div>`;
  const STEP={script:"Script aur voice",video:"Clips jud rahi hain",captions:"Captions aur check",upload:"Upload"};
  const line=(left,right)=>`<div class="check" style="flex-wrap:wrap"><div style="min-width:0;word-break:break-word">${left}</div><div style="margin-left:auto">${right||""}</div></div>`;
  const card=(title,rows,empty)=>`<div class="card"><h2>${title}</h2>${rows.length?rows.join(""):`<div class="muted">${empty}</div>`}</div>`;
  async function load(){
    let d; try{ d=await api("/api/dashboard"); }catch(e){ $("#dbBox").innerHTML='<div class="card empty"><b>Dashboard load nahi hua</b>'+esc(e.message||e)+'</div>'; return; }
    const n=d.numbers;
    const tool=t=>line(`<b>${esc(t.name)}</b> <small class="muted">${esc(t.group)}${t.quota?" · "+esc(t.quota):""}</small>`,`<span class="badge ${t.status==="Active"?"ok":t.status==="Available"?"info":"fail"}">${esc(t.status)}</span>`);
    $("#dbBox").innerHTML=
      `<div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin-bottom:16px">${tile("Topics list mein",n.queued,n.trending==null?"Trending page kholne par ginti dikhegi":n.trending+" trending mile")}${tile("Scripts bani",n.scripts)}${tile("Abhi ban rahi",n.running)}${tile("Videos poori",n.completed)}${tile("Fail / ruki",n.failed)}${tile("Upload baaki",n.pending)}${tile("Upload hui",n.uploaded)}${tile("Kharcha","₹0","App paid tool apne aap nahi chunta. Aapki key par billing chalu ho to service ke account mein dekho.")}</div>`
      +card("Live status",d.running.map(r=>line(`<b>${esc(r.topic)}</b>`,`<span class="badge warn">${esc(STEP[r.stage]||r.stage)}</span>`)),"Abhi koi video nahi ban rahi.")
      +card("Agla chuna hua topic",[["Short",d.next.short],["Long",d.next.long]].filter(x=>x[1]).map(x=>line(esc(x[1]),`<span class="badge info">${x[0]}</span>`)),"List khali hai.")
      +card("Chalu tools aur limit",d.active.map(tool),"Koi key nahi mili. Settings mein daalo.")
      +card("Fail hue tools",d.failing.map(tool),"Abhi koi tool fail nahi hai.")
      +card("Backup kab use hua",d.switched.map(s=>line(`${esc(s.detail)} <small class="muted">${esc(s.time)} · ${esc(s.tool)}</small>`)),"Ab tak backup ki zarurat nahi padi.")
      +card("Upload history (aakhri 10)",d.history.map(h=>line(`${esc(h.topic)} <small class="muted">${esc(h.time)} · ${h.kind}</small>`,`<span class="badge ${h.status==="UPLOADED"?"ok":h.status.includes("FAILED")?"fail":"info"}">${esc(h.status)}</span>`)),"Abhi tak koi upload nahi.")
      +`<p class="muted" style="font-size:12.5px">Bachi hui limit sirf wahi dikhti hai jo service khud batati hai. Baaki mein is app se hue calls ki ginti hai.</p>`;
  }
  registerPage("dashboard","Dashboard","Poore system ka haal",ICON,()=>{ load(); clearInterval(timer); timer=setInterval(()=>{ if(page==="dashboard") load(); },10000); });
})();
