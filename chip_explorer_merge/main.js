/* ========= live status of the IPs from the dashboard (chip_status.json through /api/chip/status; only when this page is opened through the dashboard server) ========= */
let ST={d:null,proj:''};
const ST_COL={'OK':'#2a9d8f','No IP BOM':'#8d96a8','Not in hier BOM':'#e15759','Older than IP BOM':'#f28e2b','File problems':'#d99a1e','Revision mismatch':'#b07aa1','No release ticket':'#4e79a7','(no data)':'#d5d9e0'};
const REL_COL={'Released':'#2a9d8f','In progress':'#edc948','No release':'#e15759','SOCTAG ok':'#2a9d8f','No SOCTAG':'#f28e2b','Bad SOCTAG':'#e15759','(no release)':'#8d96a8','(no data)':'#d5d9e0'};
const ATTR_LIVE={status:1,release:1,soctag:1,bugs:2};      // 1 = needs the IP status, 2 = needs the bug counts
/* ---- bug summary per hierarchy (chip_bugs.json through /api/chip/bugs): totals only, matched to the units by hierarchy name ---- */
let BG={d:null,sheet:'',map:{}};
const nkey=s=>String(s||'').toUpperCase().replace(/^[0-9]{1,2}[_ -]+/,'').replace(/[^A-Z0-9]/g,'');   // 05_GPC, gpc and Gpc are the same hierarchy
const BUG_COL={'0 open':'#2a9d8f','1-5 open':'#edc948','6-20 open':'#f28e2b','21+ open':'#e15759','(no data)':'#d5d9e0'};
const liveOn=x=>!ATTR_LIVE[x]||(ATTR_LIVE[x]===2?BG.d:ST.d);
function bgBuild(){BG.map={};const sh=(BG.d&&BG.d.sheets&&BG.d.sheets[BG.sheet])||{};
  for(const [h,v] of Object.entries(sh)){const k=nkey(h),o=BG.map[k]||(BG.map[k]={names:[],total:0,open:0,close:0,overdue:0,page:''});o.names.push(h);o.total+=v.total;o.open+=v.open;o.close+=v.close;o.overdue+=v.overdue;if(!o.page)o.page=v.page||''}}
const bgOf=name=>BG.d?(BG.map[nkey(name)]||null):null;
const unitNode=name=>D?D.nodes.find(x=>x.isUnit&&nkey(x.name)===nkey(name)):null;
function bgLinks(b){const L=(s,t)=>b.page?`<a href="/${esc(b.page)}_${s}subticket_summary.html" target="_blank" rel="noopener">${t}</a>`:t;
  return `${L('',b.total+' total')} · ${L('open_',b.open+' open')} · ${L('overduedate_',b.overdue+' overdue')} · ${b.close} closed`}
function bgSec(name){if(!BG.d)return'';const b=bgOf(name);
  if(!b)return `<div class="sec"><h4>Bugs</h4><div class="mut">No bug hierarchy named “${esc(name)}” in ${esc(BG.sheet)}</div></div>`;
  return `<div class="sec"><h4>Bugs <span class="mut">(${esc(BG.sheet)}, ${esc(BG.d.generated||'')})</span></h4><div class="dl"><b>Hierarchy</b><span>${esc(b.names.join(', '))}</span><b>Open</b><span><span class="bdg ${b.open?'e':''}" style="${b.open?'':'background:var(--ok)'}">${b.open}</span> ${b.overdue?`<span class="bdg w" title="overdue">${b.overdue} overdue</span>`:''}</span><b>Summary</b><span>${bgLinks(b)}</span></div></div>`}
function bugCard(){if(!BG.d)return'';const rows=Object.values(BG.map).sort((a,b)=>b.open-a.open||b.total-a.total),mx=Math.max(...rows.map(r=>r.total),1);
  return `<div class="card"><h3>Bugs by hierarchy <span class="mut">${esc(BG.sheet)} · red = open, green = closed</span></h3>`+rows.slice(0,30).map(b=>{const u=unitNode(b.names[0]);
    return `<div class="bgr" ${u?`data-u="${u.id}" title="${esc(b.names.join(', '))}: open this unit in Hierarchy"`:`style="cursor:default" title="${esc(b.names.join(', '))}: no unit of this name in the chip"`}><span class="n">${esc(b.names[0])}${u?'':' <span class="mut">(no unit)</span>'}</span><span class="t"><i style="width:${b.open/mx*100}%;background:#e15759"></i><i style="width:${b.close/mx*100}%;background:#2a9d8f"></i></span><span class="x" title="open / total">${b.open}/${b.total}</span></div>`}).join('')+(rows.length>30?`<div class="mut">+ ${rows.length-30} more</div>`:'')+`</div>`}
const stOf=r=>{const p=ST.d&&ST.d.projects&&ST.d.projects[ST.proj];return p?(p[String(r.mod||'').toLowerCase()]||null):null};
ATTR.status=r=>{const s=stOf(r);return s?s.cat:'(no data)'};
ATTR.release=r=>{const s=stOf(r);return s?(s.rel.st==='OK'?'Released':s.rel.st==='PROGRESS'?'In progress':'No release'):'(no data)'};
ATTR.soctag=r=>{const s=stOf(r);return !s?'(no data)':!s.rel.id?'(no release)':!s.rel.soctag?'No SOCTAG':s.rel.tag_ok===false?'Bad SOCTAG':'SOCTAG ok'};
Object.assign(ATTR_LABEL,{status:'dashboard status (IP BOM)',release:'release state',soctag:'SOCTAG',bugs:'open bugs of the unit'});
ATTR.bugs=r=>{const u=firstHier(r),b=bgOf(u==='(chip)'?'top':u);if(!b)return '(no data)';return b.open===0?'0 open':b.open<=5?'1-5 open':b.open<=20?'6-20 open':'21+ open'};
const stDot=r=>{const s=stOf(r);return s?`<span class="stdot" style="background:${ST_COL[s.cat]||'#b8bfcc'}" title="${esc(s.cat+(s.rel&&s.rel.soctag?' · '+s.rel.soctag:''))}"></span>`:''};
function stSec(r){const s=stOf(r);
  if(!s)return ST.d?`<div class="sec"><h4>Dashboard status</h4><div class="mut">Not in the BOM check of ${esc(ST.proj)}</div></div>`:'';
  const rl=s.rel||{},pg='/'+(ST.d.page||'output/BOM_Summary.html'),row=(l,v)=>v?`<b>${l}</b><span>${v}</span>`:'';
  const a=(u,t)=>u?`<a href="${esc(u)}" target="_blank" rel="noopener">${esc(t)}</a>`:esc(t);
  return `<div class="sec"><h4>Dashboard status <span class="mut">(${esc(ST.proj)}, ${esc(ST.d.generated||'')})</span></h4><div class="dl">`+
   row('IP BOM',`<span class="tag" style="background:${ST_COL[s.cat]||'#8d96a8'}">${esc(s.cat)}</span> ${s.bom_url?a(s.bom_url,'r'+(s.bom_rev??'?')):''}`)+
   (s.probs&&s.probs.length?row('Problems',s.probs.map(esc).join('<br>')):'')+
   row('Release',esc(rl.st||'-')+(rl.n?` (${rl.n} ticket${rl.n>1?'s':''}${rl.rej?`, ${rl.rej} rejected`:''})`:''))+
   (rl.id?row('Latest official',a(rl.url,'#'+rl.id)+(rl.rev!=null?' r'+rl.rev:'')):'')+
   row('SOCTAG',rl.soctag?esc(rl.soctag)+(rl.tag_ok===false?' <span class="bdg e">bad</span>':''):(rl.id?'<span class="bdg w">none</span>':''))+
   `<b>Dashboard</b><span><a href="${esc(pg)}#ip=${encodeURIComponent(s.mod)}" target="_blank" rel="noopener">Open on the BOM page</a></span></div></div>`}
