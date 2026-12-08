/* ========= opened through the dashboard server: load the master module list and the live status by itself ========= */
function applyModHash(){const m=/[#&]mod=([^&]+)/.exec(location.hash);if(!m||!D)return;     // Chip_Explorer.html#mod=<module name>: opens that module
  const t=decodeURIComponent(m[1]).toLowerCase(),r=D.rows.find(x=>String(x.mod).toLowerCase()===t),n=r&&r.insts&&r.insts[0]&&r.insts[0].node;
  if(n){sel=n.id;openNode()}else toast('Module "'+t+'" not found in the loaded list')}
async function loadLive(){
  if(!/^https?:/.test(location.protocol))return;      // opened as a file: use the Load button
  try{const r=await fetch('/api/chip/master');if(r.ok){const b=await r.blob();await loadFiles([new File([b],'master_mod_list.xlsx')])}
    else{$('#src').textContent=r.status===404?'No master list on the server yet: run the summary script once (it saves master_mod_list.xlsx) and restart the dashboard server, or load the file with the button':'Master list: HTTP '+r.status;toast($('#src').textContent)}}
  catch(e){$('#src').textContent='Cannot reach the dashboard server ('+e.message+'): use the Load button';toast($('#src').textContent)}
  try{const r=await fetch('/api/chip/bugs');
    if(r.ok){BG.d=await r.json();const ss=Object.keys(BG.d.sheets||{});BG.sheet=ss[0]||'';bgBuild();
      const sp=$('#bgSheet');if(ss.length>1){sp.innerHTML=ss.map(p=>`<option>${esc(p)}</option>`).join('');sp.style.display='';sp.onchange=()=>{BG.sheet=sp.value;bgBuild();if(D)refresh()}}
      if(D)refresh()}}catch(e){}
  try{const r=await fetch('/api/chip/status');
    if(r.ok){ST.d=await r.json();const ps=Object.keys(ST.d.projects||{});ST.proj=ps[0]||'';
      const sp=$('#stProj');if(ps.length>1){sp.innerHTML=ps.map(p=>`<option>${esc(p)}</option>`).join('');sp.style.display='';sp.onchange=()=>{ST.proj=sp.value;if(D)refresh()}}
      $('#stInfo').textContent='status of '+(ST.d.generated||'');$('#back').style.display='';
      colsOn.add('status');colsOn.add('soctag');if(D)refresh()}}catch(e){}
  applyModHash()}
addEventListener('hashchange',applyModHash);
function ckLive(){CK.pending=/^https?:/.test(location.protocol);      // the clock spec (10 MB, 30 MB of memory) is fetched only when the Clock tab is opened for the first time, not when the page opens
  if(/[#&]clock=/.test(location.hash))showTab('clock')}
loadLive();
ckLive();
