/* Notification bell of the dashboard (like MS Teams / Facebook): added to EVERY page served by redmine_dashboard_server.py
   (the server inserts <script src="/__ntc.js" defer></script> before </body>). Shown only when GET /api/notify answers.
   Placement: inside the element with id="ntcBellHost" when the page has one (Summary.html header, IP Central Shelf top bar), else a round
   button fixed at the top-right corner. Panel = the list of notifications (overdue, due soon, new assignments, IP approvals, My Tasks). */
(function () {
  if (window.__ntcLoaded || location.protocol === 'file:') return;
  window.__ntcLoaded = true;
  const CSS = `
.ntc-bellbtn{position:relative;width:40px;height:40px;border-radius:50%;border:1px solid #dbe3f1;background:#fff;color:#16256b;display:inline-flex;align-items:center;justify-content:center;cursor:pointer;box-shadow:0 4px 12px rgba(22,37,107,.14);transition:background .15s,transform .15s;padding:0;flex:0 0 auto}
.ntc-bellbtn:hover{background:#eef3fd;transform:translateY(-1px)}.ntc-bellbtn.on{background:#16256b;color:#fff;border-color:#16256b}
.ntc-bellbtn svg{width:20px;height:20px}
.ntc-bellbtn.ntc-float{position:fixed;top:12px;right:16px;z-index:1300}
.ntc-bellbtn .ntc-n{position:absolute;top:-5px;right:-5px;min-width:19px;height:19px;padding:0 5px;border-radius:10px;background:#e41e3f;color:#fff;font:800 11px/19px Inter,Segoe UI,Arial,sans-serif;text-align:center;box-shadow:0 0 0 2px #fff;box-sizing:border-box}
.ntc-bellbtn.ntc-crit svg{animation:ntcRing 1.2s ease-in-out 2}@keyframes ntcRing{0%,100%{transform:rotate(0)}15%{transform:rotate(14deg)}30%{transform:rotate(-12deg)}45%{transform:rotate(8deg)}60%{transform:rotate(-5deg)}75%{transform:rotate(2deg)}}
  .ntc-bell{position:relative}.ntc-bell .ntc-n{position:absolute;top:-6px;right:-6px;min-width:18px;height:18px;padding:0 5px;border-radius:9px;background:#ef5b6b;color:#fff;font-size:.68rem;font-weight:800;line-height:18px;text-align:center;box-shadow:0 0 0 2px #fff}
  .ntc-bell.ntc-crit .ntc-n{animation:ntcPulse 1.6s ease-in-out 3}@keyframes ntcPulse{50%{transform:scale(1.25)}}
  #ntcBack{position:fixed;inset:0;background:rgba(13,26,82,.18);z-index:1200;display:none}#ntcBack.on{display:block}
  #ntcPanel{position:fixed;top:0;right:0;bottom:0;width:min(440px,100vw);background:#f7f9fd;z-index:1201;box-shadow:-12px 0 32px rgba(13,26,82,.18);transform:translateX(105%);transition:transform .22s ease;display:flex;flex-direction:column;font-size:.85rem;color:#1e2a4a}
  #ntcPanel.on{transform:none}
  .ntc-head{background:linear-gradient(135deg,#16256b,#0d1a52);color:#fff;padding:16px 18px 12px}.ntc-head h3{margin:0;font-size:1.05rem;display:flex;align-items:center;gap:8px}.ntc-head .ntc-who{opacity:.75;font-size:.75rem;margin-top:3px}
  .ntc-head .ntc-x{margin-left:auto;background:none;border:0;color:#fff;font-size:1.3rem;cursor:pointer;line-height:1}
  .ntc-tools{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}.ntc-tools button{border:0;border-radius:999px;padding:4px 11px;font:inherit;font-size:.72rem;font-weight:700;cursor:pointer;background:rgba(255,255,255,.14);color:#fff}.ntc-tools button.on{background:#fff;color:#16256b}
  .ntc-tools .ntc-act{margin-left:auto}
  .ntc-body{overflow-y:auto;padding:6px 14px 18px;flex:1}
  .ntc-sec{margin:14px 2px 6px;font-size:.7rem;font-weight:800;letter-spacing:.06em;text-transform:uppercase;color:#5b6a91;display:flex;gap:6px;align-items:center}.ntc-sec span{background:#e3e9f6;border-radius:999px;padding:0 7px;color:#16256b}
  .ntc-it{display:block;position:relative;background:#fff;border-radius:12px;padding:9px 12px 9px 14px;margin:6px 0;box-shadow:0 2px 8px rgba(150,166,196,.25);border-left:4px solid #94a3b8;text-decoration:none;color:inherit;cursor:pointer}
  .ntc-it:hover{box-shadow:0 4px 14px rgba(47,111,220,.22)}.ntc-it.read{opacity:.62;box-shadow:none;background:#f1f4fa}
  .ntc-it.critical{border-left-color:#ef5b6b}.ntc-it.warning{border-left-color:#f5a524}.ntc-it.good{border-left-color:#22b07d}.ntc-it.info{border-left-color:#2f6fdc}
  .ntc-it .t{font-weight:700;padding-right:56px;word-break:break-word}.ntc-it .x{margin-top:2px}.ntc-it .s{color:#7b88a6;font-size:.74rem;margin-top:2px}
  .ntc-it .dot{position:absolute;top:12px;right:12px;width:8px;height:8px;border-radius:50%;background:#2f6fdc}.ntc-it.read .dot{display:none}
  .ntc-it .mk{position:absolute;top:26px;right:8px;border:0;background:none;color:#7b88a6;font-size:.68rem;cursor:pointer;text-decoration:underline}
  .ntc-tag{display:inline-block;font-size:.64rem;font-weight:800;border-radius:6px;padding:0 6px;margin-right:6px;vertical-align:1px}
  .ntc-tag.critical{background:#ffe4e6;color:#be123c}.ntc-tag.warning{background:#fff4dc;color:#b45309}.ntc-tag.good{background:#dcfce7;color:#166534}.ntc-tag.info{background:#e3edfd;color:#1d4ed8}
  .ntc-none{color:#7b88a6;text-align:center;padding:36px 10px}.ntc-warn{background:#fff4dc;color:#8a5300;border-radius:10px;padding:8px 10px;margin:10px 0 0;font-size:.76rem}
#ntcPanel,#ntcPanel *{box-sizing:border-box;font-family:Inter,Segoe UI,Arial,sans-serif}`;
  const st = document.createElement('style'); st.id = 'ntc-style'; st.textContent = CSS; document.head.appendChild(st);
  const BELL = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>';
  const bell = document.createElement('button');
  bell.type = 'button'; bell.className = 'ntc-bellbtn'; bell.id = 'ntcBell'; bell.setAttribute('aria-label', 'Notifications'); bell.title = 'Notifications';
  bell.innerHTML = BELL + '<span class="ntc-n" style="display:none">0</span>'; bell.style.display = 'none';
  const host = document.getElementById('ntcBellHost');
  if (host) host.appendChild(bell); else { bell.classList.add('ntc-float'); document.body.appendChild(bell); }
  const wrap = document.createElement('div');
  wrap.innerHTML = '<div id="ntcBack"></div><aside id="ntcPanel" aria-hidden="true" aria-label="Notifications"><div class="ntc-head">'
    + '<h3>Notifications <span id="ntcCount" style="font-weight:600;opacity:.8;font-size:.8rem"></span><button class="ntc-x" id="ntcClose" title="Close (Esc)">&times;</button></h3>'
    + '<div class="ntc-who" id="ntcWho"></div><div class="ntc-tools" id="ntcFilt">'
    + '<button data-f="all" class="on">All</button><button data-f="unread">Unread</button><button data-f="tickets">Tickets</button><button data-f="approvals">Approvals</button><button data-f="tasks">My Tasks</button>'
    + '<button class="ntc-act" id="ntcAll" title="Mark every item as read">Mark all read</button><button id="ntcRef" title="Ask Redmine again now">&#8635;</button></div></div>'
    + '<div class="ntc-body" id="ntcBody"><div class="ntc-none">Loading...</div></div></aside>';
  while (wrap.firstChild) document.body.appendChild(wrap.firstChild);
  const H = { 'X-Requested-By': 'dashboard' };
  const SECS = [['decide', 'Needs your decision'], ['overdue', 'Overdue'], ['decided', 'Decisions on your requests'], ['assigned', 'New assignments'], ['due_soon', 'Due soon'], ['waiting', 'Your pending requests']];
  const SEC_OF = { decide: 'decide', overdue: 'overdue', task_overdue: 'overdue', decided: 'decided', assigned: 'assigned', due_soon: 'due_soon', task_soon: 'due_soon', waiting: 'waiting' };
  const GRP = k => ['decide', 'decided', 'waiting'].includes(k) ? 'approvals' : k.indexOf('task_') === 0 ? 'tasks' : 'tickets';
  const TAG = { decide: 'DECIDE', overdue: 'OVERDUE', task_overdue: 'TASK OVERDUE', decided: 'DECISION', assigned: 'NEW', due_soon: 'DUE SOON', task_soon: 'TASK DUE', waiting: 'WAITING' };
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const $ = id => document.getElementById(id);
  let DATA = null, F = 'all', T0 = document.title;
  function badge() {
    const n = DATA ? DATA.unread : 0, crit = DATA && DATA.items.some(x => !x.read && x.sev === 'critical');
    const b = bell.querySelector('.ntc-n'); b.textContent = n > 99 ? '99+' : n; b.style.display = n ? '' : 'none';
    bell.classList.toggle('ntc-crit', !!crit);
    bell.title = n ? n + ' unread notification' + (n === 1 ? '' : 's') : 'Notifications';
    document.title = (n ? '(' + n + ') ' : '') + T0;
  }
  function render() {
    if (!DATA) return;
    const it = DATA.items.filter(x => F === 'all' || (F === 'unread' ? !x.read : GRP(x.kind) === F));
    $('ntcCount').textContent = DATA.unread ? DATA.unread + ' unread' : '';
    $('ntcWho').textContent = 'for ' + (DATA.name || DATA.user) + ' (' + DATA.user + ') · checked ' + DATA.at;
    let h = '';
    if (DATA.shared) h += '<div class="ntc-warn">The server uses ONE shared Redmine account for everybody: these are the notifications of that account. Start the server with --per_user so that each person logs in and sees their own.</div>';
    if (DATA.error) h += '<div class="ntc-warn">' + esc(DATA.error) + '</div>';
    SECS.forEach(([k, lbl]) => {
      const xs = it.filter(x => SEC_OF[x.kind] === k);
      if (!xs.length) return;
      h += '<div class="ntc-sec">' + esc(lbl) + ' <span>' + xs.length + '</span></div>';
      const href = u => !u || /^(https?:|\/|#)/.test(u) ? u : '/' + u;     // relative to the site root: works from every sub page
      h += xs.map(x => '<a class="ntc-it ' + esc(x.sev) + (x.read ? ' read' : '') + '" data-id="' + esc(x.id) + '"' + (x.url ? ' href="' + esc(href(x.url)) + '"' + (/^https?:/.test(x.url) ? ' target="_blank" rel="noopener"' : '') : '') + '>'
        + '<span class="dot"></span><button class="mk" data-mk="' + esc(x.id) + '">' + (x.read ? 'unread' : 'read') + '</button>'
        + '<div class="t"><span class="ntc-tag ' + esc(x.sev) + '">' + esc(TAG[x.kind] || x.kind) + '</span>' + esc(x.title) + '</div>'
        + '<div class="x">' + esc(x.text) + '</div>' + (x.sub ? '<div class="s">' + esc(x.sub) + '</div>' : '') + '</a>').join('');
    });
    if (!it.length) h += '<div class="ntc-none">' + (F === 'all' ? 'Nothing for you right now: no overdue or new ticket, no approval waiting.' : 'Nothing in this view.') + '</div>';
    $('ntcBody').innerHTML = h;
    $('ntcBody').querySelectorAll('.ntc-it').forEach(a => a.addEventListener('click', e => {
      const mk = e.target.closest('.mk');
      if (mk) { e.preventDefault(); e.stopPropagation(); const x = DATA.items.find(y => y.id === mk.dataset.mk); mark([x.id], x.read); return; }
      const x = DATA.items.find(y => y.id === a.dataset.id); if (x && !x.read) mark([x.id], false);
      if (!a.getAttribute('href')) e.preventDefault();
    }));
  }
  function mark(ids, unread) {
    DATA.items.forEach(x => { if (ids === 'all' || ids.includes(x.id)) x.read = !unread; });
    DATA.unread = DATA.items.filter(x => !x.read).length; badge(); render();
    fetch('/api/notify/seen', { method: 'POST', headers: Object.assign({ 'Content-Type': 'application/json' }, H), body: JSON.stringify(ids === 'all' ? { all: true } : { ids: ids, unread: !!unread }) }).catch(() => {});
  }
  function load(refresh) {
    return fetch('/api/notify' + (refresh ? '?refresh=1' : ''), { headers: H, credentials: 'same-origin' }).then(r => r.ok ? r.json() : null).then(j => {
      if (!j) return; DATA = j; bell.style.display = ''; badge(); render();
    }).catch(() => {});
  }
  function open(o) { bell.classList.toggle('on', o); $('ntcPanel').classList.toggle('on', o); $('ntcBack').classList.toggle('on', o); $('ntcPanel').setAttribute('aria-hidden', o ? 'false' : 'true'); if (o) render(); }
  bell.addEventListener('click', () => open(!$('ntcPanel').classList.contains('on')));
  $('ntcClose').onclick = $('ntcBack').onclick = () => open(false);
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && $('ntcPanel').classList.contains('on')) open(false); });
  $('ntcFilt').querySelectorAll('button[data-f]').forEach(b => b.onclick = () => { F = b.dataset.f; $('ntcFilt').querySelectorAll('button[data-f]').forEach(x => x.classList.toggle('on', x === b)); render(); });
  $('ntcAll').onclick = () => mark('all', false);
  $('ntcRef').onclick = () => { $('ntcBody').innerHTML = '<div class="ntc-none">Asking Redmine...</div>'; load(true); };
  load(false);
  setInterval(() => { if (!document.hidden) load(false); }, 5 * 60 * 1000);       // every 5 minutes while the page is visible
  document.addEventListener('visibilitychange', () => { if (!document.hidden) load(false); });
})();
