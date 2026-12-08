/* ========= Clock spec (RCar*_Clock_user.xlsm): Clock_USER = the clocks, False_USER = launch/capture true/false matrix =========
   Own light reader (the page reader builds a DOM of the whole sheet: far too heavy for a 26 MB False_USER sheet).
   Clock_USER is read at once (ALL its columns are kept); the False_USER matrix is read only when asked (button), because it is ~5000 x 5000 cells. */
const CK={d:null,bk:null,F:null,fname:'',view:'ov',f:null,sel:-1,exp:new Set(),lim:300,sort:{k:'name',d:1},chk:'',chkq:'',busy:false,mroot:-1,mcol:'kind',vis:null,cm:{},hid:{}};
function ckNewF(){return {q:'',hier:new Set(),group:new Set(),owner:new Set(),kind:new Set(),user:new Set(),icn:new Set(),freq:new Set()}}
CK.f=ckNewF();
const ckColNum=(()=>{const m={};return s=>m[s]||(m[s]=[...s].reduce((a,c)=>a*26+c.charCodeAt(0)-64,0))})();
const ckUn=s=>s.replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&quot;/g,'"').replace(/&apos;/g,"'").replace(/&#10;/g,'\n').replace(/_x000D_/g,'').replace(/&amp;/g,'&');
const ckYield=()=>new Promise(r=>setTimeout(r));
const ckN=v=>{const x=parseFloat(v);return isFinite(x)?(Math.abs(x)>=100?x.toFixed(1):x.toPrecision(4)).replace(/\.?0+$/,''):(v||'')};
const ckLetter=i=>{let s='',n=i+1;while(n){const r=(n-1)%26;s=String.fromCharCode(65+r)+s;n=Math.floor((n-1)/26)}return s};
function ckSt(t){const e=document.getElementById('ckst');if(e)e.textContent=t||''}
async function ckBook(file){
  const buf=await file.arrayBuffer();const z=await unzip(buf);
  const sst=[];const sx=z['xl/sharedStrings.xml']?await z['xl/sharedStrings.xml']():'';
  for(const m of sx.matchAll(/<si>([\s\S]*?)<\/si>/g)){const b=m[1].replace(/<rPh[\s\S]*?<\/rPh>/g,'');let t='';for(const x of b.matchAll(/<t[^>]*>([\s\S]*?)<\/t>/g))t+=x[1];sst.push(ckUn(t))}
  const wb=await z['xl/workbook.xml'](),rel=await z['xl/_rels/workbook.xml.rels']();
  const rm={};for(const m of rel.matchAll(/<Relationship\b[^>]*>/g)){const id=/\bId="([^"]*)"/.exec(m[0]),tg=/\bTarget="([^"]*)"/.exec(m[0]);if(id&&tg)rm[id[1]]=tg[1]}
  const sheets={};for(const m of wb.matchAll(/<sheet\b[^>]*>/g)){const nm=/\bname="([^"]*)"/.exec(m[0]),rid=/\br:id="([^"]*)"/.exec(m[0]);if(!nm||!rid||!rm[rid[1]])continue;let t=rm[rid[1]];t=t.startsWith('/')?t.slice(1):'xl/'+t;sheets[ckUn(nm[1])]=t}
  return {z,sst,sheets,buf}}
async function ckRows(bk,name,o={}){      // rows as sparse arrays of strings (index = column-1); a.r = Excel row number
  const path=bk.sheets[name];if(!path||!bk.z[path])return[];const x=await bk.z[path]();const out=[],mc=o.maxCol||999;
  const rr=/<row\b[^>]*?\br="(\d+)"[^>]*?(?:\/>|>([\s\S]*?)<\/row>)/g;let m,n=0;
  while((m=rr.exec(x))){const r=+m[1];if(o.max&&r>o.max)break;if(!m[2]||r<(o.min||1))continue;const a=[];let any=false;
    const cr=/<c\b([^>]*?)(?:\/>|>([\s\S]*?)<\/c>)/g;let c;
    while((c=cr.exec(m[2]))){if(!c[2])continue;const at=c[1],rf=/\br="([A-Z]+)/.exec(at);if(!rf)continue;const col=ckColNum(rf[1]);if(col>mc)continue;
      const ty=/\bt="(\w+)"/.exec(at),v=/<v>([\s\S]*?)<\/v>/.exec(c[2]);let s='';
      if(ty&&ty[1]==='s')s=v?bk.sst[+v[1]]||'':'';else if(ty&&ty[1]==='inlineStr'){const t=/<t[^>]*>([\s\S]*?)<\/t>/.exec(c[2]);s=t?ckUn(t[1]):''}else s=v?ckUn(v[1]):'';
      if(s!==''){a[col-1]=s;any=true}}
    if(any){a.r=r;out.push(a)}
    if(++n%400===0)await ckYield()}
  return out}
const CK_F=[['user',/^#?user mode clock/],['hm',/^#?hardmacro internal clock/],['group',/^#group$/],['name',/^#name$/],['mark',/^mark$/],['lat',/^#inside$/],['ext',/^#external direction$/],
 ['mhz',/^mhz\(spec\)$/],['ns',/^#ns\(spec\)$/],['mhzs',/^mhz\(sta\)$/],['org',/^org$/],['nss',/^#ns\(sta\)$/],['odiv',/^#org div\/list\/edge$/],['div',/^#div\/list\/edge$/],['src',/^#src_clk$/],
 ['duty',/^duty\(syn\)$/],['cg',/^#c\/g$/],['defp',/^#definition part of spec$/],['defr',/^#definition part of spec for rtl/],['pin',/^#source pin/],['typ',/^#net\/pin\/port\/virtual$/],
 ['hier',/^hier$/],['hcg',/^hier c\/g$/],['hdefp',/^hier definition part of spec$/],['cmt',/^comment$/],['pt',/^#primetime opt/],['net',/^net$/],['cpg',/^internal clock of cpg/],['inst',/^instance name$/],['owner',/^the person in charge$/],
 ['dft',/^dft_hier$/],['gen',/^create_generated_clock$/],['rlay',/^repeated layout/],['rcore',/^repeated core/]];
const CK_DEF=['name','_typ','group','mhzs','nss','div','src','hier','owner','_icn','defp'];      // columns shown by default (the others are added with the "Columns" button)
async function ckLoad(file,quiet){
  if(CK.busy)return;CK.busy=true;if(!quiet)showTab('clock');ckSt('Reading '+file.name+' …');
  try{const bk=await ckBook(file);
    if(!bk.sheets['Clock_USER']){toast('No sheet "Clock_USER" in '+file.name);ckSt('No Clock_USER sheet');return}
    const rows=await ckRows(bk,'Clock_USER');
    const hi=rows.findIndex(a=>a.r<=12&&a.some(c=>/^#name$/i.test(String(c).trim())));
    if(hi<0){toast('Clock_USER: header row with "#NAME" not found');ckSt('Header not found');return}
    const col={};rows[hi].forEach((h,i)=>{const t=String(h).replace(/\s+/g,' ').trim().toLowerCase();for(const [k,rx] of CK_F)if(col[k]===undefined&&rx.test(t)){col[k]=i;break}});
    if(col.name===undefined){toast('Column #NAME missing');return}
    const cols=[],tc={};
    rows[hi].forEach((h,i)=>{const t=String(h).replace(/\s+/g,' ').trim();if(t){cols.push({k:'c'+i,idx:i,t,ne:0});tc[t]=(tc[t]||0)+1}});
    for(const c of cols)if(tc[c.t]>1)c.t+=' ['+ckLetter(c.idx)+']';        // the same header twice: the column letter tells them apart
    const list=[];
    for(const a of rows.slice(hi+1)){const nm=(a[col.name]||'').trim();if(!nm||nm==='-')continue;
      const o={i:list.length,row:a.r,raw:a};for(const k in col)o[k]=(a[col[k]]||'').trim();
      o.l=nm.toLowerCase();o.cgv=(o.cg||'').toUpperCase().charAt(0);o.fq=parseFloat(o.mhzs||o.mhz);o.hiers=(o.hier||'').split(/\s*,\s*/).filter(Boolean);
      o.virt=/virtual/i.test(o.typ);      // #net/pin/port/virtual = virtual: a clock that exists only in the constraints (label V)
      o.ukey=/^yes/i.test(o.user)?'YES':/^no/i.test(o.user)?'NO':'';o.hmv=/^yes/i.test(o.hm)?o.hm:'';list.push(o)}
    for(const c of cols)c.ne=list.reduce((n,o)=>{const v=(o.raw[c.idx]||'').trim();return n+(v&&v!=='-'?1:0)},0);
    const by=new Map();for(const c of list)if(!by.has(c.l))by.set(c.l,c);
    for(const c of list){c.kids=[];c.par=null}
    for(const c of list){const s=(c.src||'').toLowerCase();if(c.cgv==='G'&&s&&s!=='-'){const p=by.get(s);if(p&&p!==c){c.par=p;p.kids.push(c)}}}
    const icn=new Map();const ir=await ckRows(bk,'Initial_Clocks',{maxCol:3});
    for(const a of ir){if(a.r<4||!a[0])continue;icn.set(String(a[0]).toLowerCase(),{id:a[1]||'',init:a[2]||''})}
    for(const c of list){const x=icn.get(c.l);c.icn=x?x.id:'';c.init=x?x.init:''}
    const chk={};
    for(const nm of ['Check_Definition','Period-Check','Reference-Check','Start-End_Order','Table-Check']){if(!bk.sheets[nm])continue;
      const r=await ckRows(bk,nm,{maxCol:12});const h=r.findIndex(a=>/^no\.?$/i.test(String(a[0]||'').trim()));if(h<0)continue;
      let body=r.slice(h+1).filter(a=>a[1]||a[4]);const total=body.length;
      if(nm==='Start-End_Order'||nm==='Table-Check'){const oi=r[h].findIndex(x=>/ok\/ng/i.test(x||''));if(oi>=0)body=body.filter(a=>String(a[oi]||'').toUpperCase()!=='OK')}
      chk[nm]={head:[...r[h]].map(x=>x||''),rows:body,total}}
    const nameCol=cols.find(c=>c.idx===col.name);
    const tcols=[nameCol,{k:'_typ',t:'Type (C / G / V)',ne:list.length},...cols.filter(c=>c!==nameCol),{k:'_icn',t:'Initial-clock group (ICN)',ne:list.filter(c=>c.icn).length}];
    CK.bk=bk;CK.F=null;CK.d={list,by,col,chk,cols:tcols,icnN:new Set(list.map(c=>c.icn).filter(Boolean)).size};CK.fname=file.name;CK.sel=-1;CK.exp=new Set();CK.f=ckNewF();CK.view='ov';CK.lim=300;CK.chk='';CK.mroot=-1;CK.cm={};CK.hid={};
    let want=null;try{want=JSON.parse(localStorage.getItem('ck.vis')||'null')}catch(e){}
    const wk=want&&want.map(t=>tcols.find(c=>c.t===t)).filter(Boolean).map(c=>c.k);
    CK.vis=new Set(wk&&wk.length?wk:CK_DEF.map(k=>k.startsWith('_')?k:(col[k]!==undefined?'c'+col[k]:null)).filter(Boolean));
    const sn=bk.sheets['False_USER']?'False_USER is not read yet (button on the False paths view)':'no False_USER sheet';
    ckSt(`${file.name}: ${list.length} clocks, ${list.filter(c=>c.virt).length} virtual. ${sn}`);if(!quiet)toast('Clock spec loaded: '+list.length+' clocks');ckShow();ckHash()}
  catch(e){console.error(e);toast('Clock spec load failed: '+e.message);ckSt('Load failed: '+e.message)}
  finally{CK.busy=false}}
/* False_USER: row = Launch clock, column = Capture clock, cell T / F / S (setup false) / H (hold false) / blank (= true).
   The 26 MB sheet is read in CHUNKS while it is decompressed (row by row), never as one string: the peak memory stays small. */
function ckEntry(buf,name){const dv=new DataView(buf),u8=new Uint8Array(buf);let e=u8.length-22;while(e>=0&&dv.getUint32(e,true)!==0x06054b50)e--;if(e<0)return null;
  const n=dv.getUint16(e+10,true);let p=dv.getUint32(e+16,true);
  for(let i=0;i<n;i++){const method=dv.getUint16(p+10,true),csz=dv.getUint32(p+20,true),nl=dv.getUint16(p+28,true),xl=dv.getUint16(p+30,true),cl=dv.getUint16(p+32,true),lo=dv.getUint32(p+42,true);
    const nm=new TextDecoder().decode(u8.subarray(p+46,p+46+nl));p+=46+nl+xl+cl;
    if(nm===name){const lnl=dv.getUint16(lo+26,true),lxl=dv.getUint16(lo+28,true),start=lo+30+lnl+lxl;return {method,data:u8.subarray(start,start+csz)}}}
  return null}
async function* ckChunks(ent){const dec=new TextDecoder();
  if(ent.method===0){yield dec.decode(ent.data);return}
  const rd=new Blob([ent.data]).stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader();
  for(;;){const {done,value}=await rd.read();if(done)break;yield dec.decode(value,{stream:true})}
  const t=dec.decode();if(t)yield t}
async function ckFalse(){
  const bk=CK.bk;if(!bk||!bk.sheets['False_USER']){toast('No False_USER sheet in the loaded file');return}
  if(CK.busy)return;CK.busy=true;ckSt('Reading False_USER (large sheet, read in chunks) …');await ckYield();
  try{const ent=ckEntry(bk.buf,bk.sheets['False_USER']);if(!ent)throw new Error('sheet not found in the file');
    const code={};bk.sst.forEach((s,i)=>{const u=s.trim().toUpperCase();if(u==='T')code[i]=1;else if(u==='F')code[i]=2;else if(u==='S')code[i]=3;else if(u==='H')code[i]=4});
    const cn=[],rn=[],ri=[];let m=null,nr=0,nc=0,nc0=0,buf='',k=0;
    const row=(rs)=>{const rm=/<row\b[^>]*?\br="(\d+)"[^>]*?>([\s\S]*)<\/row>/.exec(rs);if(!rm)return;const r=+rm[1];if(r<2)return;const cr=/<c\b([^>]*?)(?:\/>|>([\s\S]*?)<\/c>)/g;let c;
      if(r===2){while((c=cr.exec(rm[2]))){if(!c[2])continue;const rf=/\br="([A-Z]+)/.exec(c[1]);const col=ckColNum(rf[1]);if(col<4)continue;const ty=/\bt="(\w+)"/.exec(c[1]),v=/<v>([\s\S]*?)<\/v>/.exec(c[2]);
          cn[col-4]=ty&&ty[1]==='s'&&v?bk.sst[+v[1]]:v?ckUn(v[1]):''}nc=cn.length;return}
      const idx=nr++;let nm='',ic='';
      while((c=cr.exec(rm[2]))){if(!c[2])continue;const at=c[1],rf=/\br="([A-Z]+)/.exec(at);const col=ckColNum(rf[1]);const ty=/\bt="(\w+)"/.exec(at),v=/<v>([\s\S]*?)<\/v>/.exec(c[2]);if(!v)continue;
        if(col===2)ic=ty&&ty[1]==='s'?bk.sst[+v[1]]:v[1];
        else if(col===3)nm=ty&&ty[1]==='s'?bk.sst[+v[1]]:ckUn(v[1]);
        else if(col>=4&&col-4<nc0&&idx*nc0+col-4<m.length){const cd=ty&&ty[1]==='s'?code[+v[1]]:({T:1,F:2,S:3,H:4})[v[1].trim().toUpperCase()];if(cd)m[idx*nc0+col-4]=cd}}
      rn[idx]=nm;ri[idx]=ic};
    for await(const ch of ckChunks(ent)){buf+=ch;
      if(!m){const dim=/<dimension ref="[A-Z]+\d+:([A-Z]+)(\d+)"/.exec(buf);if(!dim&&buf.length<20000)continue;
        const lastRow=dim?+dim[2]:6000,lastCol=dim?ckColNum(dim[1]):6000;nc0=lastCol-3;const nr0=lastRow-2;
        if(nr0*nc0>200e6)throw new Error('False_USER is too large for the browser ('+nr0+' x '+nc0+')');m=new Uint8Array(nr0*nc0)}
      let e;while((e=buf.indexOf('</row>'))>=0){const s=buf.lastIndexOf('<row ',e);if(s>=0)row(buf.slice(s,e+6));buf=buf.slice(e+6);
        if(++k%150===0)ckSt('Reading False_USER … '+nr+' rows')}
      await ckYield()}
    if(!m)throw new Error('empty sheet');
    const rmap=new Map(),cmap=new Map();rn.forEach((s,i)=>s&&rmap.set(s.toLowerCase(),i));cn.forEach((s,i)=>s&&cmap.set(s.toLowerCase(),i));
    CK.F={m,nr,nc,nc0,rn,cn,ri,rmap,cmap};ckHdr();ckSt(`${CK.fname}: ${CK.d.list.length} clocks, False_USER ${nr} x ${nc}`);toast('False_USER loaded');ckShow()}
  catch(e){console.error(e);toast('False_USER failed: '+e.message);ckSt('False_USER failed: '+e.message)}
  finally{CK.busy=false}}
function ckFS(c){      // true/false summary of one clock (as launch = its row, as capture = its column)
  const F=CK.F;if(!F)return null;const r=F.rmap.get(c.l),k=F.cmap.get(c.l);const o={r:[0,0,0,0,0],c:[0,0,0,0,0],rt:[],ct:[]};
  if(r!==undefined)for(let j=0;j<F.nc;j++){const v=F.m[r*F.nc0+j];o.r[v]++;if((v===1||v===0)&&o.rt.length<80)o.rt.push(F.cn[j])}
  if(k!==undefined)for(let i=0;i<F.nr;i++){const v=F.m[i*F.nc0+k];o.c[v]++;if((v===1||v===0)&&o.ct.length<80)o.ct.push(F.rn[i])}
  o.hasR=r!==undefined;o.hasC=k!==undefined;return o}
/* ---- links to the chip structure: clock definition path / instance name vs instance names of the master list ---- */
let ckInstIdx=null,ckInstFor=null;
function ckLinks(c){if(!D)return null;if(ckInstFor!==D){ckInstIdx=new Map();for(const i of D.insts){const k=String(i.name).toLowerCase();(ckInstIdx.get(k)||ckInstIdx.set(k,[]).get(k)).push(i)}ckInstFor=D}
  const segs=[...(c.defp||'').replace(/\$\{[^}]*\}/g,'').split('/'),...(c.defr||'').replace(/\$\{[^}]*\}/g,'').split('/'),c.inst||''].map(s=>s.trim().toLowerCase()).filter(Boolean);
  const out=[],seen=new Set();for(const s of segs.reverse()){const l=ckInstIdx.get(s);if(l&&l.length<=3&&!seen.has(s)){seen.add(s);out.push(...l)}if(out.length>=5)break}return out.slice(0,5)}
/* ---- search words: every word must be found (part of a word is enough, any case); -word leaves the clocks that contain it out ---- */
function ckTerms(q){const pos=[],neg=[];for(const w of String(q||'').toLowerCase().split(/\s+/)){if(!w)continue;if(w.length>1&&w[0]==='-')neg.push(w.slice(1));else pos.push(w)}return {pos,neg}}
const ckHit=(s,t)=>t.pos.every(w=>s.includes(w))&&!t.neg.some(w=>s.includes(w));
const ckHay=c=>c.hay||(c.hay=c.raw.filter(x=>x!=null).join(' ').toLowerCase()+' '+(c.virt?'virtual':'')+' '+c.icn);
/* ---- filters (several values per filter; a clock passes when it matches ONE value of every filter that is set) ---- */
let ckTq=null,ckTqs='';
function ckPass(c){const f=CK.f;
  if(f.q){if(ckTqs!==f.q){ckTqs=f.q;ckTq=ckTerms(f.q)}if(!ckHit(ckHay(c),ckTq))return false}
  if(f.hier.size&&!c.hiers.some(h=>f.hier.has(h)))return false;
  if(f.group.size&&!f.group.has(c.group))return false;
  if(f.owner.size&&!f.owner.has(c.owner))return false;
  if(f.icn.size&&!f.icn.has(c.icn))return false;
  if(f.freq.size&&!f.freq.has(ckFbOf(c)))return false;
  if(f.user.size&&!f.user.has(c.ukey))return false;
  if(f.kind.size&&!((f.kind.has('Master')&&c.cgv==='C')||(f.kind.has('Generated')&&c.cgv==='G')||(f.kind.has('Virtual')&&c.virt)))return false;
  return true}
const ckHasF=()=>{const f=CK.f;return !!f.q||f.hier.size+f.group.size+f.owner.size+f.kind.size+f.user.size+f.icn.size+f.freq.size>0};
const ckCnt=(arr,fn)=>{const m=new Map();for(const c of arr)for(const k of [].concat(fn(c)))if(k)m.set(k,(m.get(k)||0)+1);return [...m].sort((a,b)=>b[1]-a[1])};
/* ---- the clock forest (generated clocks below their source clock); when a filter is set only the matching clocks and the clocks above them are kept ---- */
function ckForest(){const L=CK.d.list,hid=CK.view==='map'?CK.hid[CK.mcol]:null,hs=hid&&hid.size?hid:null,act=ckHasF()||!!hs,memo=new Map();
  const build=c=>{if(memo.has(c.i))return memo.get(c.i);memo.set(c.i,null);const ks=[];for(const k of c.kids){const n=build(k);if(n)ks.push(n)}
    const m=!act||(ckPass(c)&&!(hs&&hs.has(ckLgKey(c))));const n=(m||ks.length)?{c,k:ks,w:1+ks.reduce((a,b)=>a+b.w,0),m}:null;memo.set(c.i,n);return n};
  const roots=[];for(const c of L)if(!c.par){const n=build(c);if(n)roots.push(n)}
  return {roots,memo,act}}
/* ---- render ---- */
const ckSub=[['ov','Overview'],['map','Clock map'],['tree','Clock tree'],['tab','Clock table'],['false','False paths'],['chk','Checks']];
function ckHdr(){const e=document.getElementById("ckInfo");if(!e)return;const d=CK.d;e.className=d?"":"off";
  e.innerHTML=d?`<b>${esc(CK.fname)}</b> <i>&middot; ${d.list.length} clocks${CK.F?" &middot; False_USER "+CK.F.nr+" x "+CK.F.nc:""}</i>`:"not loaded";e.title=d?CK.fname+": "+d.list.length+" clocks"+(CK.F?", False_USER matrix loaded":", False_USER not loaded"):"No clock spec loaded"}
function ckShow(){ckHdr();const el=document.getElementById('s-clock');if(!el)return;
  const head=`<div class="card ckhead"><div class="cktop"><div><h3 style="margin:0">Clock spec</h3><div class="hint" style="margin:2px 0 0" id="ckst">${esc(CK.fname?(CK.fname+': '+CK.d.list.length+' clocks'+(CK.F?', False_USER '+CK.F.nr+' x '+CK.F.nc:'')):'No clock spec loaded')}</div></div><div class="sp"></div>
    <label class="btn pri">Load clock spec (.xlsm / .xlsx)<input id="ckfile" type="file" accept=".xlsm,.xlsx" hidden></label>
    ${CK.d?'<button id="ckunload" title="Release the clock data and the False_USER matrix from the memory of the browser">Unload clock spec</button>':''}</div>
    ${CK.d?`<div class="cksub">${ckSub.map(([k,t])=>`<button data-v="${k}" class="${k===CK.view?'on':''}">${t}</button>`).join('')}</div>`:''}</div>`;
  if(!CK.d){el.innerHTML=head+`<div class="card empty">Load the clock-user workbook (for example RCarX5Lv2_Clock_user.xlsm: sheets Clock_USER, False_USER, Initial_Clocks and the check sheets).<br>Opened through the dashboard server it loads by itself when the script was run with <b>--clock_spec &lt;file&gt;</b>.<br>It is read in your browser; nothing is uploaded.</div>`;return}
  el.innerHTML=head+`<div id="ckbody"></div>`;ckView()}
/* multi-select filter: a button with a list of checkboxes (with a search box) */
function ckMs(key,label,items){const s=CK.f[key],n=s.size;const txt=n===0?'all':n===1?[...s][0]:n+' selected';
  return `<div class="ms"><button class="msb${n?' act':''}" data-ms="${key}">${label}: ${esc(String(txt).slice(0,24))} ▾</button><div class="msp"><input class="msq" type="search" placeholder="Search the list …"><div class="msa"><a href="#" data-msshown="${key}">Select shown</a> · <a href="#" data-msclr="${key}">Clear</a></div>
    <div class="msl">${items.slice(0,1500).map(([v,c])=>`<label><input type="checkbox" data-mk="${key}" data-msv="${esc(v)}"${s.has(v)?' checked':''}><span>${esc(v)}</span><i>${c}</i></label>`).join('')}</div></div></div>`}
function ckToolbar(v){const L=CK.d.list;
  const kinds=[['Master',L.filter(c=>c.cgv==='C').length],['Generated',L.filter(c=>c.cgv==='G').length],['Virtual',L.filter(c=>c.virt).length]];
  return `<div class="tools"><input type="search" id="ckq" placeholder="Search words (part of a word is enough; -word leaves it out) …" value="${esc(CK.f.q)}">
    ${ckMs('kind','Type',kinds)}${ckMs('hier','Hier',ckCnt(L,c=>c.hiers))}${ckMs('group','Group',ckCnt(L,c=>c.group))}${ckMs('owner','Owner',ckCnt(L,c=>c.owner))}${ckMs('user','User mode',ckCnt(L,c=>c.ukey))}${ckMs('freq','Frequency',CK_FB.map(([a,b,t])=>[t,L.filter(c=>ckFbOf(c)===t).length]).filter(x=>x[1]))}${ckMs('icn','ICN',ckCnt(L,c=>c.icn))}
    <button id="ckclr">Clear filters</button>
    ${v==='tab'?'<span class="ms"><button id="ckcolb">Columns ▾</button><span id="ckcolp" class="msp colp"></span></span><button id="ckcsv">Export CSV</button>':''}
    ${v==='map'?`<label class="hint" style="margin:0">Colour by <select id="ckmcol">${[['kind','type'],['hier','hierarchy'],['group','group'],['owner','owner'],['freq','frequency']].map(([k,t])=>`<option value="${k}"${CK.mcol===k?' selected':''}>${t}</option>`).join('')}</select></label>`:''}</div>`}
function ckView(){const b=document.getElementById('ckbody');if(!b)return;const v=CK.view;
  document.querySelectorAll('#s-clock .cksub button').forEach(x=>x.classList.toggle('on',x.dataset.v===v));
  if(v==='ov'){b.innerHTML=ckOv();return}
  if(v==='chk'){b.innerHTML=ckChkHtml();return}
  if(v==='false'){b.innerHTML=ckFalseHtml();ckFalseRes();return}
  const title={map:'Clock map (a box per clock, generated clocks inside their source clock)',tree:'Clock tree (source clock → generated clocks)',tab:'Clock table'}[v];
  b.innerHTML=`<div class="ckwrap"><div class="card"><h3>${title}</h3>${ckToolbar(v)}${v==='map'?'<div id="ckbc" class="ckbc"></div><div id="ckmap" class="ckmap"></div><div id="cklg" class="legend"></div>':'<div id="ckres" class="ckres"></div>'}</div><div class="card ckdet" id="ckdet"></div></div>`;ckRes();ckDet()}
function ckOv(){const L=CK.d.list,M=L.filter(c=>c.cgv==='C').length,G=L.filter(c=>c.cgv==='G').length,V=L.filter(c=>c.virt).length,off=L.filter(c=>c.ukey==='NO').length,hm=L.filter(c=>c.hmv).length;
  let ce=0,pe=0;const ch=CK.d.chk;if(ch.Check_Definition)ce=ch.Check_Definition.rows.length;if(ch['Period-Check'])pe=ch['Period-Check'].rows.length;
  const k=(v,l,go)=>`<div class="card kpi"${go?` data-go="${go}" style="cursor:pointer"`:''}><div class="v">${v}</div><div class="l">${l}</div></div>`;
  const bars=(t,pairs,key,col)=>{const mx=Math.max(1,...pairs.map(p=>p[1]));return `<div class="card"><h3>${t}</h3>${pairs.map(([n,c])=>`<div class="bar" data-f="${key}:${esc(n)}"><span class="n" title="${esc(n)}">${esc(n)}</span><span class="t"><i style="width:${c/mx*100}%;background:${col}"></i></span><span class="x">${c}</span></div>`).join('')}</div>`};
  const fb=CK_FB.map(([a,b,t])=>[t,L.filter(c=>ckFbOf(c)===t).length]);
  return `<div class="grid kpis">${k(L.length,'clocks','tab')}${k(M,'master clocks (C)')}${k(G,'generated clocks (G)')}${k(V,'virtual clocks (V)')}${k(CK.d.icnN,'initial-clock groups','false')}${k(new Set(L.map(c=>c.group)).size,'groups')}${k(ckCnt(L,c=>c.hiers).length,'hierarchies')}${k(off,'user mode = NO')}${k(hm,'hard-macro internal')}${k(ce+pe,'check findings','chk')}</div>
   <div class="grid cols">${bars('Clocks per hierarchy',ckCnt(L,c=>c.hiers).slice(0,14),'hier','#4e79a7')}${bars('Clocks per group',ckCnt(L,c=>c.group).slice(0,14),'group','#59a14f')}${bars('Clocks per owner',ckCnt(L,c=>c.owner).slice(0,14),'owner','#f28e2b')}
   <div class="card"><h3>Clocks per frequency range (STA)</h3>${(()=>{const mx=Math.max(1,...fb.map(p=>p[1]));return fb.map(([n,c])=>`<div class="bar" data-f="freq:${esc(n)}" title="show these clocks"><span class="n">${n}</span><span class="t"><i style="width:${c/mx*100}%;background:#b07aa1"></i></span><span class="x">${c}</span></div>`).join('')})()}</div></div>`}
function ckBadge(c){return `<span class="ckb ${c.cgv==='G'?'g':'c'}" title="${c.cgv==='G'?'generated clock':'master clock'}">${c.cgv||'?'}</span>`+(c.virt?'<span class="ckb v" title="virtual clock">V</span>':'')}
const ckTypeTxt=c=>(c.cgv||'?')+(c.virt?' V':'');
function ckCell(c,col){return col.k==='_typ'?ckTypeTxt(c):col.k==='_icn'?c.icn:(c.raw[col.idx]||'').trim()}
const ckShowV=v=>/^-?\d*\.\d{4,}(e-?\d+)?$/i.test(v)?ckN(v):v;
function ckRes(){if(CK.view==='map'){ckMapDraw();return}
  const r=document.getElementById('ckres');if(!r)return;const L=CK.d.list;
  if(CK.view==='tab'){const rows=L.filter(ckPass);const cols=CK.d.cols.filter(c=>CK.vis.has(c.k));const sc=CK.d.cols.find(c=>c.k===CK.sort.k)||cols[0],d=CK.sort.d;
    const num=s=>/^-?\d+(\.\d+)?(e-?\d+)?$/i.test(s);
    rows.sort((a,b)=>{const x=ckCell(a,sc),y=ckCell(b,sc);return (num(x)&&num(y)?parseFloat(x)-parseFloat(y):String(x).localeCompare(String(y),undefined,{numeric:true}))*d});
    r.innerHTML=`<div class="hint">${rows.length} of ${L.length} clocks, ${cols.length} columns shown</div><div class="ckscroll"><table><thead><tr>${cols.map(c=>`<th data-s="${c.k}" title="${esc(c.t)}">${esc(c.t.length>34?c.t.slice(0,32)+'…':c.t)}${sc.k===c.k?(d>0?' ▲':' ▼'):''}</th>`).join('')}</tr></thead><tbody>${rows.slice(0,CK.lim).map(c=>`<tr data-i="${c.i}" class="${c.i===CK.sel?'sel':''}">${cols.map((col,j)=>col.k==='_typ'?`<td>${ckBadge(c)}</td>`:`<td${j===0?' class="mono"':''}>${esc(ckShowV(ckCell(c,col)))}</td>`).join('')}</tr>`).join('')}</tbody></table></div>${rows.length>CK.lim?`<button id="ckmore">Show ${Math.min(500,rows.length-CK.lim)} more</button>`:''}`;return}
  // tree: with a filter the matching clocks and the clocks above them are shown, all opened
  const F=ckForest(),act=F.act;let n=0;const srt=(a,b)=>(b.k.length-a.k.length)||a.c.name.localeCompare(b.c.name);
  const walk=(nd,dp)=>{if(n>2500)return'';n++;const c=nd.c,has=nd.k.length>0,open=act||CK.exp.has(c.i);let s=ckRow(c,dp,has,open,nd.m);if(open&&has)for(const k of nd.k.slice().sort(srt))s+=walk(k,dp+1);return s};
  const roots=F.roots.slice().sort(srt),withKids=roots.filter(x=>x.k.length).length;
  r.innerHTML=`<div class="hint">${act?`${F.roots.length} root clock(s) of the matching clocks; their source clocks are shown above them`:`${roots.length} root clocks (${withKids} with generated clocks below them). Click ▸ to open.`}</div>`+(act?roots:roots.slice(0,CK.lim+withKids)).map(x=>walk(x,0)).join('')+(n>2500?'<div class="hint">Only the first 2500 rows are shown: narrow the filter.</div>':'')}
function ckRow(c,dp=0,has=false,open=false,m=true){return `<div class="ckr ${c.i===CK.sel?'sel':''}${m?'':' dim'}" data-i="${c.i}" style="padding-left:${6+dp*18}px"><span class="tg" data-tg="${c.i}">${has?(open?'▾':'▸'):''}</span>${ckBadge(c)}<b class="mono">${esc(c.name)}</b><span class="m">${ckN(c.mhzs||c.mhz)?ckN(c.mhzs||c.mhz)+' MHz':''}${c.div&&c.div!=='-'?' · /'+esc(c.div):''}</span><span class="a">${has?c.kids.length+' gen':''}${c.hiers.length?' · '+esc(c.hiers.join(',')):''}</span></div>`}
/* ---- clock map: a treemap of the clock tree ---- */
const CK_PAL=['#4e79a7','#f28e2b','#59a14f','#b07aa1','#e15759','#76b7b2','#edc948','#9c755f','#ff9da7','#86bcb6','#af7aa1','#bab0ac','#2a9d8f','#e76f51','#6a994e','#7b6cd9'];
const ckHex=(h,s,l)=>{l/=100;const a=s*Math.min(l,1-l)/100,f=n=>{const k=(n+h/30)%12,c=l-a*Math.max(Math.min(k-3,9-k,1),-1);return Math.round(255*c).toString(16).padStart(2,'0')};return '#'+f(0)+f(8)+f(4)};
function ckColor(c){const m=CK.mcol;
  if(m==='kind')return c.virt?'#8b5cf6':c.cgv==='G'?'#0d9488':'#2563eb';
  if(m==='freq'){const t=Math.max(0,Math.min(1,(Math.log10(c.fq>0?c.fq:0.1)+1)/5));return ckHex(220-t*220,65,48)}
  const v=m==='hier'?(c.hiers[0]||'-'):(c[m]||'-');const mp=CK.cm[m]||(CK.cm[m]=new Map());if(!mp.has(v))mp.set(v,CK_PAL[mp.size%CK_PAL.length]);return mp.get(v)}
function ckSq(items,x,y,w,h){const out=[];let tot=0;for(const i of items)tot+=i.w;if(!tot||w<=0||h<=0)return out;const sc=w*h/tot;let rest=items;
  while(rest.length&&w>0.5&&h>0.5){const s=Math.min(w,h);let row=[],sum=0,mx=0,mn=1e18,worst=Infinity,k=0;
    for(;k<rest.length;k++){const a=rest[k].w*sc,ns=sum+a,nmx=Math.max(mx,a),nmn=Math.min(mn,a),nw=Math.max(s*s*nmx/(ns*ns),ns*ns/(s*s*nmn));
      if(row.length&&nw>worst)break;row.push(rest[k]);sum=ns;mx=nmx;mn=nmn;worst=nw}
    rest=rest.slice(k);
    if(w>=h){const rw=sum/h;let yy=y;for(const it of row){const hh=it.w*sc/rw;out.push({n:it,x,y:yy,w:rw,h:hh});yy+=hh}x+=rw;w-=rw}
    else{const rh=sum/w;let xx=x;for(const it of row){const ww=it.w*sc/rh;out.push({n:it,x:xx,y,w:ww,h:rh});xx+=ww}y+=rh;h-=rh}}
  return out}
function ckMapDraw(){const el=document.getElementById('ckmap');if(!el)return;const W=Math.max(320,el.clientWidth),H=640;el.style.height=H+'px';
  const F=ckForest();let root=CK.mroot>=0?F.memo.get(CK.mroot):null;
  if(!root){CK.mroot=-1;root={c:null,k:F.roots,w:F.roots.reduce((a,b)=>a+b.w,0)}}
  const parts=[];let cnt=0;
  const draw=(n,x,y,w,h)=>{if(++cnt>6000)return;const c=n.c,col=ckColor(c),sl=c.i===CK.sel?' sel':'',dm=n.m?'':' dim';
    const tip=esc(c.name+' · '+(ckN(c.mhzs||c.mhz)||'?')+' MHz'+(n.k.length?' · '+(n.w-1)+' generated below':'')+(c.virt?' · virtual':'')+(c.hier?' · '+c.hier:''));
    if(!n.k.length||w<34||h<26){parts.push(`<div class="tmb leaf${sl}${dm}" data-i="${c.i}" title="${tip}" style="left:${x}px;top:${y}px;width:${w}px;height:${h}px;background:${col}">${w>46&&h>15?`<span>${esc(c.name)}</span>`:''}</div>`);return}
    parts.push(`<div class="tmb grp${sl}${dm}" data-i="${c.i}" title="${tip}" style="left:${x}px;top:${y}px;width:${w}px;height:${h}px;border-color:${col};background:${col}1c"><div class="tmh" style="background:${col}">${esc(c.name)} <small>${n.w-1}</small></div></div>`);
    inner(n,x+1,y+17,w-2,h-18)};
  const inner=(n,x,y,w,h)=>{for(const r of ckSq(n.k.slice().sort((a,b)=>b.w-a.w),x,y,w,h))draw(r.n,r.x+.5,r.y+.5,Math.max(0,r.w-1),Math.max(0,r.h-1))};
  if(root.c)draw(root,0,0,W,H);else inner(root,0,0,W,H);
  el.innerHTML=parts.join('')||'<div class="empty">No clock matches the filters</div>';
  const chain=[];{let x=CK.mroot>=0?CK.d.list[CK.mroot]:null;const s=new Set();while(x&&!s.has(x.i)){s.add(x.i);chain.unshift(x);x=x.par}}
  document.getElementById('ckbc').innerHTML=`<a href="#" data-mz="-1">All clocks</a>${chain.map(x=>` › <a href="#" data-mz="${x.i}">${esc(x.name)}</a>`).join('')} <span class="hint">· ${F.act?'filtered: matching clocks and their source clocks · ':''}click = details, double click = zoom in</span>`;
  const hid=CK.hid[CK.mcol]||(CK.hid[CK.mcol]=new Set()),items=ckLegend();
  document.getElementById('cklg').innerHTML=`<span class="lgh">Show:</span>`+items.slice(0,24).map(([k,col,n])=>`<label class="lgi"><input type="checkbox" data-lg="${esc(k)}"${hid.has(k)?'':' checked'}><i class="dot" style="background:${col}"></i>${esc(k)} <em>${n}</em></label>`).join('')
    +(items.length>24?`<span class="hint">+${items.length-24} more values (use the filters)</span>`:'')+` <a href="#" data-lgall="1">all</a> · <a href="#" data-lgnone="1">none</a>`+(F.act?'<span style="opacity:.6"> · faded = only a source clock of a match</span>':'')}
/* legend of the colours = tick / untick the clocks of a colour (the unticked ones leave the map; the clocks above them stay, faded) */
const CK_FB=[[0,1,'< 1 MHz'],[1,10,'1 - 10 MHz'],[10,50,'10 - 50 MHz'],[50,100,'50 - 100 MHz'],[100,200,'100 - 200 MHz'],[200,500,'200 - 500 MHz'],[500,1000,'500 - 1000 MHz'],[1000,1e9,'>= 1 GHz']];
function ckFbOf(c){const f=c.fq>0?c.fq:0;for(const [a,b,t] of CK_FB)if(f>=a&&f<b)return t;return CK_FB[0][2]}
function ckLgKey(c){const m=CK.mcol;if(m==='kind')return c.virt?'Virtual (V)':c.cgv==='G'?'Generated (G)':'Master (C)';
  if(m==='freq')return ckFbOf(c);
  return m==='hier'?(c.hiers[0]||'-'):(c[m]||'-')}
function ckLegend(){const m=CK.mcol,cnt=new Map(),rep=new Map();
  for(const c of CK.d.list){const k=ckLgKey(c);cnt.set(k,(cnt.get(k)||0)+1);if(!rep.has(k))rep.set(k,c)}
  let keys=[...cnt.keys()];
  if(m==='kind')keys=['Master (C)','Generated (G)','Virtual (V)'].filter(k=>cnt.has(k));
  else if(m==='freq')keys=CK_FB.map(x=>x[2]).filter(k=>cnt.has(k));
  else keys.sort((a,b)=>cnt.get(b)-cnt.get(a));
  return keys.map(k=>[k,m==='freq'?ckColor({fq:Math.sqrt(Math.max(CK_FB.find(x=>x[2]===k)[0],0.3)*Math.min(CK_FB.find(x=>x[2]===k)[1],5000))}):ckColor(rep.get(k)),cnt.get(k)])}
/* ---- detail panel ---- */
/* the source chain from the master clock down to this clock; between two clocks a line says whether a hierarchy boundary is crossed (the Hier column lists the hierarchies the clock is defined in) */
function ckChainHtml(chain,c){let h='<div class="chain">';
  chain.forEach((x,i)=>{
    if(i){const p=chain[i-1],en=x.hiers.filter(y=>!p.hiers.includes(y)),lv=p.hiers.filter(y=>!x.hiers.includes(y));
      h+=en.length||lv.length?`<div class="cbd x">⇣ hierarchy boundary${en.length?' · into '+en.map(y=>`<b>${esc(y)}</b>`).join(', '):''}${lv.length?' · not in '+lv.map(y=>`<b>${esc(y)}</b>`).join(', '):''}</div>`:`<div class="cbd">⇣ same hierarchies</div>`}
    h+=`<div class="cst${x===c?' cur':''}" data-i="${x.i}"><div>${ckBadge(x)} <b class="mono">${esc(x.name)}</b> <span class="hint" style="margin:0">${ckN(x.mhzs||x.mhz)?ckN(x.mhzs||x.mhz)+' MHz':''}${x.div&&x.div!=='-'?' · /'+esc(x.div):''}</span></div>
      <div>${x.hiers.length?x.hiers.map(y=>`<span class="hpill">${esc(y)}</span>`).join(''):'<span class="hint" style="margin:0">no hierarchy listed</span>'}${x.hcg?` <span class="hint" style="margin:0">as ${esc(x.hcg)} in the hierarchy</span>`:''}</div>
      ${x.hdefp&&x.hdefp!=='-'?`<div class="mono sm" title="Hier Definition Part of SPEC">${esc(x.hdefp)}</div>`:''}</div>`});
  return h+'</div>'}
function ckDet(){const e=document.getElementById('ckdet');if(!e)return;const c=CK.d.list[CK.sel];
  if(!c){e.innerHTML='<div class="empty">Select a clock</div>';return}
  const kv=(t,rows)=>`<h3>${t}</h3><table class="ckkv">${rows.filter(r=>r[1]!==''&&r[1]!=null).map(([k,v])=>`<tr><td>${k}</td><td class="mono">${esc(v)}</td></tr>`).join('')}</table>`;
  const chain=[];{let x=c;const s=new Set();while(x&&!s.has(x.i)&&chain.length<40){s.add(x.i);chain.unshift(x);x=x.par}}
  const lk=ckLinks(c),fs=ckFS(c);
  let h=`<div class="ckt">${ckBadge(c)}<b class="mono">${esc(c.name)}</b></div><div class="hint" style="margin:2px 0 8px">row ${c.row} in Clock_USER${c.icn?' · initial-clock group '+esc(c.icn)+' ('+esc(c.init)+')':''}</div>
   <div class="ckact"><a href="#" data-showmap="${c.i}">Show in clock map</a>${c.kids.length||c.par?` · <a href="#" data-showtree="${c.i}">Show in clock tree</a>`:''}</div>`;
  h+=`<h3>Source chain and hierarchy boundaries</h3>`+ckChainHtml(chain,c);
  if(c.cgv==='G'&&!c.par)h+=`<div class="hint">Source "${esc(c.src)}" is not a clock of this sheet (pin / port / virtual?)</div>`;
  h+=kv('Frequency and period',[['MHz (spec)',ckN(c.mhz)],['ns (spec)',ckN(c.ns)],['MHz (sta)',ckN(c.mhzs)],['ORG ns',ckN(c.org)],['ns (sta, with BTI)',ckN(c.nss)],['Duty (syn)',c.duty],['Latency inside',c.lat]]);
  h+=kv('Waveform',[['ORG DIV/LIST/EDGE',c.odiv],['DIV/LIST/EDGE',c.div],['Source clock',c.src],['c/g',c.cg],['PrimeTime opt',c.pt],['create_generated_clock',c.gen]]);
  h+=kv('Definition point',[['Definition (gate)',c.defp],['Definition (RTL)',c.defr],['Source pin',c.pin],['Type',c.typ+(c.virt?' (virtual clock)':'')],['External direction',c.ext]]);
  h+=kv('Hierarchy and owner',[['Hier',c.hier],['Hier c/g',c.hcg],['Group',c.group],['Instance name',c.inst],['Net',c.net],['CPG internal clock',c.cpg],['Owner',c.owner],['User mode clock',c.user],['Hard-macro internal',c.hm],['DFT hier',c.dft],['Repeated layout',c.rlay],['Repeated core',c.rcore],['Comment',c.cmt]]);
  if(c.kids.length)h+=`<h3>Generated from this clock (${c.kids.length})</h3><div>${c.kids.slice(0,60).map(x=>`<a href="#" class="chipl" data-i="${x.i}">${esc(x.name)}</a>`).join(' ')}${c.kids.length>60?' …':''}</div>`;
  h+=`<h3>In the chip structure</h3>`+(lk===null?'<div class="hint">Load the master module list to link clocks to units</div>':lk.length?`<div>${lk.map(i=>`<a href="#" class="chipl" data-nd="${i.node.id}" title="${esc(i.path)}">${esc(i.name)} <small>${esc(i.rec.mod)}</small></a>`).join(' ')}</div><div class="hint">Matched by instance names found in the definition path (best guess)</div>`:'<div class="hint">No instance name of the definition path found in the master list</div>');
  h+=`<h3>False paths</h3>`+(fs?`<div>Launch (this clock as source): <b>${fs.r[1]+fs.r[0]}</b> true (${fs.r[1]} T + ${fs.r[0]} blank), <b>${fs.r[2]}</b> false, ${fs.r[3]} setup-false, ${fs.r[4]} hold-false${fs.hasR?'':' (clock not in the False_USER rows)'}</div>
    <div>Capture (this clock as destination): <b>${fs.c[1]+fs.c[0]}</b> true (${fs.c[1]} T + ${fs.c[0]} blank), <b>${fs.c[2]}</b> false, ${fs.c[3]} setup-false, ${fs.c[4]} hold-false${fs.hasC?'':' (clock not in the False_USER columns)'}</div>
    ${fs.rt.length?`<div class="hint">True towards: ${fs.rt.slice(0,25).map(x=>`<span class="pill">${esc(x)}</span>`).join('')}${fs.rt.length>25?' …':''}</div>`:''}`
    :`<div class="hint">${CK.bk&&CK.bk.sheets['False_USER']?'Open the "False paths" view and load the matrix to see true/false partners':'No False_USER sheet'}</div>`);
  const all=CK.d.cols.filter(col=>col.idx!==undefined).map(col=>[esc(col.t),(c.raw[col.idx]||'').trim()]).filter(r=>r[1]&&r[1]!=='-');
  h+=`<details class="ckall"><summary>All ${all.length} filled columns of the sheet</summary><table class="ckkv">${all.map(([k,v])=>`<tr><td>${k}</td><td class="mono">${esc(v)}</td></tr>`).join('')}</table></details>`;
  e.innerHTML=h}
/* ---- false paths ---- */
function ckFalseHtml(){const F=CK.F;
  if(!F)return `<div class="card"><h3>False paths (False_USER)</h3><p>The sheet is a launch × capture matrix of about 5000 × 5000 cells (T = true, F = false, S = false for setup, H = false for hold, blank = true).<br>Reading it takes some seconds and about 30 MB of memory, so it is read only on request.</p><button class="pri" id="ckfalse">Load False_USER matrix</button></div>`;
  let tot=[0,0,0,0,0];for(let i=0;i<F.m.length;i++)tot[F.m[i]]++;
  return `<div style="text-align:right;margin-bottom:8px"><button id="ckfreef" title="Release the 25 MB matrix from the memory of the browser (load it again when needed)">Free the False_USER matrix</button></div><div class="grid kpis"><div class="card kpi"><div class="v">${F.nr}</div><div class="l">launch clocks (rows)</div></div><div class="card kpi"><div class="v">${F.nc}</div><div class="l">capture clocks (columns)</div></div><div class="card kpi"><div class="v">${tot[1]+tot[0]}</div><div class="l">true (T + blank)</div></div><div class="card kpi"><div class="v">${tot[2]}</div><div class="l">false</div></div><div class="card kpi"><div class="v">${tot[3]+tot[4]}</div><div class="l">setup / hold false</div></div></div>
  <div class="card"><h3>Is a transfer true or false?</h3><div class="hint" style="margin-top:0">Type words that are part of the clock names (any case, every word must be found, -word leaves a name out). Several clocks on each side are checked together.</div>
  <div class="tools"><input type="search" id="ckla" placeholder="Launch clock words, e.g. hsosc div20"><input type="search" id="ckca" placeholder="Capture clock words, e.g. iosc"><button id="ckpair" class="pri">Check</button></div>
  <div id="ckmh" class="hint"></div><div id="ckpr"></div></div>
  <div class="card"><h3>Initial-clock groups (clocks that may talk to each other are in one group)</h3><div id="ckicn"></div></div>`}
function ckFalseRes(){const F=CK.F,e=document.getElementById('ckicn');if(!F||!e)return;const g=new Map();for(const c of CK.d.list){if(!c.icn)continue;(g.get(c.icn)||g.set(c.icn,[]).get(c.icn)).push(c)}
  const rows=[...g].sort((a,b)=>b[1].length-a[1].length);e.innerHTML=`<table><thead><tr><th>ICN</th><th>Initial clock</th><th>Clocks</th><th>Examples</th></tr></thead><tbody>${rows.slice(0,200).map(([id,a])=>`<tr><td>${esc(id)}</td><td class="mono">${esc(a[0].init)}</td><td><a href="#" data-icn="${esc(id)}">${a.length}</a></td><td class="mono">${a.slice(0,3).map(c=>esc(c.name)).join(', ')}</td></tr>`).join('')}</tbody></table>${rows.length>200?`<div class="hint">${rows.length-200} more groups</div>`:''}`}
function ckMatch(names,q){const t=ckTerms(q),out=[];if(!t.pos.length)return out;names.forEach((n,i)=>{if(n&&ckHit(n.toLowerCase(),t))out.push(i)});return out}
function ckPairHint(){const F=CK.F,a=document.getElementById('ckla'),b=document.getElementById('ckca'),o=document.getElementById('ckmh');if(!F||!a||!o)return;
  o.textContent=`${ckMatch(F.rn,a.value).length} launch clock(s) and ${ckMatch(F.cn,b.value).length} capture clock(s) match`}
function ckPair(){const F=CK.F,o=document.getElementById('ckpr');const rs=ckMatch(F.rn,document.getElementById('ckla').value),cs=ckMatch(F.cn,document.getElementById('ckca').value);
  if(!rs.length||!cs.length){o.innerHTML=`<div class="hint">No ${!rs.length?'launch':'capture'} clock matches these words.</div>`;return}
  const nm=['blank (= true)','TRUE','FALSE','FALSE (setup only)','FALSE (hold only)'],cnt=[0,0,0,0,0];
  for(const r of rs)for(const c of cs)cnt[F.m[r*F.nc0+c]]++;
  let h=`<div><b>${rs.length}</b> launch × <b>${cs.length}</b> capture = ${rs.length*cs.length} transfers: ${cnt.map((n,i)=>n?`<span class="fc fc${i}">${nm[i]} ${n}</span>`:'').join(' ')}</div>`;
  if(rs.length<=40&&cs.length<=40){h+=`<div class="ckscroll fmwrap"><table class="fm"><thead><tr><th></th>${cs.map(c=>`<th class="v" title="${esc(F.cn[c])}"><span>${esc(F.cn[c])}</span></th>`).join('')}</tr></thead><tbody>${rs.map(r=>`<tr><th class="mono" title="${esc(F.rn[r])}">${esc(F.rn[r])}</th>${cs.map(c=>{const v=F.m[r*F.nc0+c];return `<td class="fc fc${v}" title="${esc(F.rn[r]+' → '+F.cn[c]+': '+nm[v])}">${'·TFSH'[v]}</td>`}).join('')}</tr>`).join('')}</tbody></table></div><div class="hint">Row = launch clock, column = capture clock. T true, F false, S false for setup, H false for hold, · blank = true.</div>`}
  else{const pr=[];for(const r of rs){for(const c of cs){if(F.m[r*F.nc0+c]!==0||pr.length<150)pr.push([r,c,F.m[r*F.nc0+c]]);if(pr.length>=400)break}if(pr.length>=400)break}
    h+=`<div class="hint">Too many for a matrix (more than 40 on a side): the first ${pr.length} transfers (the marked ones first). Add words to narrow it.</div><div class="ckscroll"><table><thead><tr><th>Launch</th><th>Capture</th><th>Result</th></tr></thead><tbody>${pr.sort((a,b)=>b[2]-a[2]).map(([r,c,v])=>`<tr><td class="mono">${esc(F.rn[r])}</td><td class="mono">${esc(F.cn[c])}</td><td class="fc fc${v}">${nm[v]}</td></tr>`).join('')}</tbody></table></div>`}
  o.innerHTML=h}
function ckChkHtml(){const ch=CK.d.chk,ks=Object.keys(ch);if(!ks.length)return '<div class="card empty">No check sheets (Check_Definition, Period-Check …) in this file</div>';if(!ch[CK.chk])CK.chk=ks[0];
  const s=ch[CK.chk],t=ckTerms(CK.chkq);const rows=s.rows.filter(a=>!t.pos.length&&!t.neg.length||ckHit(a.filter(x=>x!=null).join(' ').toLowerCase(),t));
  return `<div class="card"><h3>Checks written by the VBA checkers</h3><div class="tools">${ks.map(k=>`<span class="ckchip ${k===CK.chk?'on':''}" data-ck="${k}">${esc(k)} <em>${ch[k].rows.length}</em></span>`).join('')}<input type="search" id="ckcq" placeholder="Filter words …" value="${esc(CK.chkq)}"></div>
  <div class="hint">${rows.length} of ${s.rows.length} findings shown${s.total!==s.rows.length?` (${s.total} rows in the sheet, only the NG ones kept)`:''}. Click a clock name to open it.</div>
  <div class="ckscroll"><table><thead><tr>${s.head.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.slice(0,400).map(a=>`<tr>${s.head.map((h,i)=>{const v=a[i]||'';const c=CK.d.by.get(String(v).toLowerCase());return `<td${c?` class="mono"><a href="#" data-i="${c.i}">${esc(v)}</a>`:`>${esc(v)}`}</td>`}).join('')}</tr>`).join('')}</tbody></table></div></div>`}
function ckPick(i){CK.sel=i;const c=CK.d.list[i];if(CK.view==='ov'||CK.view==='chk'||CK.view==='false'){CK.view='tree';ckView()}
  if(c&&CK.view==='tree'&&!ckHasF()){let p=c.par;while(p){CK.exp.add(p.i);p=p.par}}
  document.querySelectorAll('#ckres .sel,#ckmap .sel').forEach(x=>x.classList.remove('sel'));
  if(CK.view==='tree'&&c&&c.par&&!document.querySelector(`#ckres [data-i="${i}"]`))ckRes();
  const row=document.querySelector(`#ckres [data-i="${i}"],#ckmap [data-i="${i}"]`);if(row){row.classList.add('sel');if(CK.view!=='map')row.scrollIntoView({block:'nearest'})}ckDet()}
function ckHash(){const m=/[#&]clock=([^&]+)/.exec(location.hash);if(!m||!CK.d)return;const c=CK.d.by.get(decodeURIComponent(m[1]).toLowerCase());if(c){showTab('clock');CK.view='tree';CK.f=ckNewF();ckView();ckPick(c.i)}}
function ckCSV(){const L=CK.d.list.filter(ckPass),cols=CK.d.cols.filter(c=>CK.vis.has(c.k));const q=v=>'"'+String(v??'').replace(/"/g,'""')+'"';
  const t=cols.map(c=>q(c.t)).join(',')+'\n'+L.map(c=>cols.map(col=>q(ckCell(c,col))).join(',')).join('\n');const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['﻿'+t],{type:'text/csv'}));a.download='clocks.csv';a.click()}
function ckColPanel(){const p=document.getElementById('ckcolp');if(!p)return;
  p.innerHTML=`<input class="msq" type="search" placeholder="Search the columns …" id="ckcolq"><div class="msa"><a href="#" data-colp="def">Default</a> · <a href="#" data-colp="all">All filled columns</a> · <a href="#" data-colp="none">Only the name</a></div>
   <div class="msl">${CK.d.cols.map(c=>`<label class="${c.ne?'':'em'}"><input type="checkbox" data-col="${c.k}"${CK.vis.has(c.k)?' checked':''}><span>${esc(c.t)}</span><i>${c.ne}</i></label>`).join('')}</div>`}
function ckSaveVis(){try{localStorage.setItem('ck.vis',JSON.stringify(CK.d.cols.filter(c=>CK.vis.has(c.k)).map(c=>c.t)))}catch(e){}}
/* ---- events ---- */
const ckClosePanels=ex=>document.querySelectorAll('#s-clock .ms.open').forEach(x=>{if(x!==ex)x.classList.remove('open')});
document.addEventListener('click',e=>{const s=e.target.closest('#s-clock');
  if(!s||!e.target.closest('.ms'))ckClosePanels(null);
  if(!s)return;const t=e.target;
  if(t.closest('.cksub button')){CK.view=t.closest('button').dataset.v;CK.lim=300;ckView();return}
  const msb=t.closest('.msb');if(msb){const p=msb.parentNode;const o=p.classList.contains('open');ckClosePanels(p);p.classList.toggle('open',!o);return}
  if(t.closest('#ckcolb')){const p=t.closest('.ms');const o=p.classList.contains('open');ckClosePanels(p);if(!o){ckColPanel();p.classList.add('open')}else p.classList.remove('open');return}
  const cp=t.closest('[data-colp]');if(cp){e.preventDefault();const d=CK.d,m=cp.dataset.colp;CK.vis=new Set(m==='all'?d.cols.filter(c=>c.ne).map(c=>c.k):m==='none'?[d.cols[0].k]:CK_DEF.map(k=>k.startsWith('_')?k:(d.col[k]!==undefined?'c'+d.col[k]:null)).filter(Boolean));ckSaveVis();ckColPanel();ckRes();return}
  const sa=t.closest('[data-msshown]');if(sa){e.preventDefault();const k=sa.dataset.msshown,pn=sa.closest('.msp');pn.querySelectorAll('label').forEach(l=>{if(l.style.display!=='none'){const cb=l.querySelector('input');cb.checked=true;CK.f[k].add(cb.dataset.msv)}});ckMsLabel(k);CK.lim=300;ckRes();return}
  const sc=t.closest('[data-msclr]');if(sc){e.preventDefault();const k=sc.dataset.msclr;CK.f[k].clear();sc.closest('.msp').querySelectorAll('input').forEach(c=>c.checked=false);ckMsLabel(k);CK.lim=300;ckRes();return}
  if(t.closest('.ms'))return;
  const tg=t.closest('[data-tg]');if(tg){const i=+tg.dataset.tg;CK.exp.has(i)?CK.exp.delete(i):CK.exp.add(i);ckRes();return}
  const nd=t.closest('[data-nd]');if(nd){e.preventDefault();sel=nd.dataset.nd;openNode();return}
  const ic=t.closest('[data-icn]');if(ic){e.preventDefault();CK.f=ckNewF();CK.f.icn.add(ic.dataset.icn);CK.view='tab';ckView();return}
  const th=t.closest('th[data-s]');if(th){const k=th.dataset.s;CK.sort=CK.sort.k===k?{k,d:-CK.sort.d}:{k,d:1};ckRes();return}
  const go=t.closest('[data-go]');if(go){CK.view=go.dataset.go;ckView();return}
  const bar=t.closest('.bar[data-f]');if(bar){const [k,...v]=bar.dataset.f.split(':');CK.f=ckNewF();CK.f[k].add(v.join(':'));CK.view='tab';CK.lim=300;ckView();return}
  const ck=t.closest('[data-ck]');if(ck){CK.chk=ck.dataset.ck;ckView();return}
  const mz=t.closest('[data-mz]');if(mz){e.preventDefault();CK.mroot=+mz.dataset.mz;ckMapDraw();return}
  const sm=t.closest('[data-showmap]');if(sm){e.preventDefault();const i=+sm.dataset.showmap;CK.sel=i;CK.mroot=-1;CK.view='map';ckView();return}
  const st=t.closest('[data-showtree]');if(st){e.preventDefault();CK.view='tree';ckView();ckPick(+st.dataset.showtree);return}
  const la=t.closest('[data-lgall]'),ln=t.closest('[data-lgnone]');if(la||ln){e.preventDefault();CK.hid[CK.mcol]=new Set(la?[]:ckLegend().map(x=>x[0]));ckMapDraw();return}
  if(t.id==='ckmore'){CK.lim+=500;ckRes();return}
  if(t.id==='ckclr'){CK.f=ckNewF();CK.hid={};ckView();return}
  if(t.id==='ckcsv'){ckCSV();return}
  if(t.id==='ckfalse'){ckFalse();return}
  if(t.id==='ckfreef'){CK.F=null;ckHdr();ckSt(CK.fname+': False_USER matrix released');ckView();return}
  if(t.id==='ckunload'){CK.d=null;CK.bk=null;CK.F=null;CK.fname='';CK.sel=-1;CK.cm={};CK.hid={};CK.pending=false;ckShow();return}
  if(t.id==='ckpair'){ckPair();return}
  const it=t.closest('[data-i]');if(it){e.preventDefault();ckPick(+it.dataset.i)}});
document.addEventListener('dblclick',e=>{const b=e.target.closest('#ckmap .tmb[data-i]');if(!b)return;const i=+b.dataset.i;if(CK.d.list[i].kids.length){CK.mroot=i;ckMapDraw()}});
function ckMsLabel(k){const b=document.querySelector(`#s-clock .msb[data-ms="${k}"]`);if(!b)return;const s=CK.f[k],n=s.size,lab=b.textContent.split(':')[0];b.textContent=`${lab}: ${(n===0?'all':n===1?[...s][0]:n+' selected').slice(0,24)} ▾`;b.classList.toggle('act',n>0)}
let ckRz=0;addEventListener('resize',()=>{clearTimeout(ckRz);ckRz=setTimeout(()=>{if(CK.d&&CK.view==='map'&&document.getElementById('ckmap'))ckMapDraw()},200)});
let ckQt=0;
document.addEventListener('input',e=>{if(!e.target.closest('#s-clock'))return;const t=e.target;
  if(t.id==='ckq'){CK.f.q=t.value;CK.lim=300;clearTimeout(ckQt);ckQt=setTimeout(ckRes,150);return}      // typing: search 150 ms after the last key
  if(t.id==='ckcq'){CK.chkq=t.value;const p=t.selectionStart;ckView();const n=document.getElementById('ckcq');if(n){n.focus();n.setSelectionRange(p,p)}return}
  if(t.id==='ckla'||t.id==='ckca'){ckPairHint();return}
  if(t.classList.contains('msq')){const q=t.value.toLowerCase();t.parentNode.querySelectorAll('label').forEach(l=>l.style.display=l.textContent.toLowerCase().includes(q)?'':'none')}});
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.target.id==='ckla'||e.target.id==='ckca'))ckPair()});
document.addEventListener('change',e=>{if(!e.target.closest('#s-clock'))return;const t=e.target;
  if(t.id==='ckfile'){const f=t.files[0];t.value='';if(f)ckLoad(f);return}
  if(t.id==='ckmcol'){CK.mcol=t.value;ckMapDraw();return}
  if(t.dataset.lg!==undefined){const s=CK.hid[CK.mcol]||(CK.hid[CK.mcol]=new Set());t.checked?s.delete(t.dataset.lg):s.add(t.dataset.lg);ckMapDraw();return}
  if(t.dataset.mk){const s=CK.f[t.dataset.mk];t.checked?s.add(t.dataset.msv):s.delete(t.dataset.msv);ckMsLabel(t.dataset.mk);CK.lim=300;ckRes();return}
  if(t.dataset.col){t.checked?CK.vis.add(t.dataset.col):CK.vis.delete(t.dataset.col);if(!CK.vis.size)CK.vis.add(CK.d.cols[0].k);ckSaveVis();ckRes()}});
addEventListener('hashchange',ckHash);
/* the clock spec saved by the script (--clock_spec) is loaded when the Clock tab is opened for the first time (not at page start: it is a 10 MB file and ~30 MB of memory) */
async function ckAuto(){if(!CK.pending||CK.d||CK.busy)return;CK.pending=false;ckSt('Loading the clock spec from the dashboard server …');
  try{const r=await fetch('/api/chip/clock');if(r.ok)await ckLoad(new File([await r.blob()],'clock_spec.xlsm'),true);else ckSt('No clock spec on the server (run the script with --clock_spec <file>, restart the server): load the file with the button')}
  catch(e){ckSt('Cannot reach the dashboard server: load the file with the button')}}
/* the master-list reader of the page (readXlsx) builds a DOM node per cell of every sheet it reads (millions of nodes for a big sheet): this reads the same rows by scanning the XML text,
   same result ([row][column] strings), a fraction of the memory */
function ckSheetDense(txt,sst){const rows=[],rr=/<row\b[^>]*?\br="(\d+)"[^>]*?(?:\/>|>([\s\S]*?)<\/row>)/g;let m;
  while((m=rr.exec(txt))){if(!m[2])continue;const arr=[],cr=/<c\b([^>]*?)(?:\/>|>([\s\S]*?)<\/c>)/g;let c;
    while((c=cr.exec(m[2]))){const rf=/\br="([A-Z]+)/.exec(c[1]);if(!rf)continue;const col=ckColNum(rf[1])-1;let v='';
      if(c[2]){const ty=/\bt="(\w+)"/.exec(c[1]),ve=/<v>([\s\S]*?)<\/v>/.exec(c[2]);
        if(ty&&ty[1]==='s')v=ve?(sst[+ve[1]]??''):'';
        else if(ty&&ty[1]==='inlineStr'){for(const t of c[2].matchAll(/<t[^>]*>([\s\S]*?)<\/t>/g))v+=ckUn(t[1])}
        else v=ve?ckUn(ve[1]):''}
      arr[col]=v}
    const d=[];for(let i=0;i<arr.length;i++)d[i]=arr[i]??'';rows[+m[1]-1]=d}
  const out=[];for(let i=0;i<rows.length;i++)out[i]=rows[i]||[];return out}
ckHdr();
