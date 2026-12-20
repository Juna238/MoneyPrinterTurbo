(function(){
  const card=$("#brandCard"); $("#page-settings").prepend(card); card.hidden=false;
  const nameIn=$("#brandNameIn");
  async function load(){ try{ const b=await api("/api/branding"); nameIn.value=b.name; applyName(b.name); }catch(e){} }
  function applyName(n){ $("#brandName").textContent=n; document.title=n; }
  function bust(){ const t="?v="+Date.now(); $("#brandImg").src="/logo.png"+t; $("#brandPrev").src="/logo.png"+t;
    let l=document.querySelector("link[rel=icon]"); if(l) l.href="/favicon.ico"+t; }
  $("#brandNameSave").onclick=async()=>{ const r=await api("/api/branding/name",{name:nameIn.value});
    if(r.ok){ applyName(r.name); toast("Naam badal gaya: "+r.name,"ok"); } else toast(r.error||"Naam nahi badla","bad"); };
  $("#brandIconPick").onclick=()=>$("#brandFile").click();
  $("#brandFile").onchange=e=>{ const f=e.target.files[0]; if(!f) return;
    if(f.size>6e6){ toast("File bahut badi hai (6 MB se chhoti chuno)","bad"); return; }
    const rd=new FileReader(); rd.onload=async()=>{ const r=await api("/api/branding/icon",{png_b64:rd.result});
      if(r.ok){ bust(); toast("Icon badal gaya. Desktop shortcut ka icon naya banane ke liye 'Desktop par icon banao' dabao.","ok"); } else toast(r.error||"Icon nahi badla","bad"); e.target.value=""; };
    rd.readAsDataURL(f); };
  $("#brandIconReset").onclick=async()=>{ const r=await api("/api/branding/reset",{}); if(r.ok){ bust(); toast("Purana icon wapas aa gaya","ok"); } };
  load();
})();
