'use strict';
// Notification bell (slide 8): To do (drives the badge) and Sent / updates. Uses globals from app.js: $, esc, S, M, api and post (workflow.js).
(function () {
  let N = null, tab = 'todo', open = new URLSearchParams(location.search).get('bell') === 'open', last = '', ticks = 0;
  const show = () => !!(M && M.me && M.me.role !== 'Guest');
  function render() {
    const b = $('#bell'); if (!b) return;
    if (!show()) { b.hidden = true; $('#bellPanel').hidden = true; return; }
    b.hidden = false;
    const n = N ? N.badge : 0, bd = $('#bellBadge'); bd.textContent = n; bd.hidden = !n;
    const p = $('#bellPanel'); p.hidden = !open; if (!open) return;
    if (!N) { p.innerHTML = '<div class="bp-e">Loading...</div>'; return; }
    const list = tab === 'todo' ? N.todo : N.sent;
    p.innerHTML = '<div class="bp-h"><b>Notifications</b><button class="linkbtn" id="bpAll">Mark all read</button></div>' +
      '<div class="bp-tabs"><button class="bp-t' + (tab === 'todo' ? ' on' : '') + '" data-bt="todo">To do &middot; ' + N.todo.length + '</button><button class="bp-t' + (tab === 'sent' ? ' on' : '') + '" data-bt="sent">Sent / updates &middot; ' + N.sent.length + '</button></div>' +
      (list.length ? list.map(i => '<a class="bp-i' + (i.crit ? ' crit' : '') + (i.unread ? ' unread' : '') + '" href="' + esc(i.href) + '"><b>' + esc(i.title) + '</b><span>' + esc(i.text) + '</span><small>' + esc(i.ts || '') + '</small></a>').join('') :
        '<div class="bp-e">' + (tab === 'todo' ? 'Nothing needs your action.' : 'No updates yet.') + '</div>');
  }
  async function refresh() {
    if (!show()) { N = null; return render(); }
    try { N = await api('/api/notifications'); } catch (e) { N = null; }
    render();
  }
  document.addEventListener('click', async e => {
    const inside = e.target.closest && e.target.closest('#bell');
    if (e.target.closest && e.target.closest('#bellBtn')) { open = !open; render(); if (open) refresh(); return; }
    const t = e.target.closest && e.target.closest('[data-bt]');
    if (t) { tab = t.dataset.bt; render(); return; }
    if (e.target.closest && e.target.closest('#bpAll')) { try { await post('/api/notifications/read', { all: true }); } catch (err) { /* ignore */ } await refresh(); return; }
    if (inside && e.target.closest('a.bp-i')) { open = false; render(); return; }
    if (!inside && open) { open = false; render(); }
    if (e.target.closest && e.target.closest('button.btn')) setTimeout(refresh, 1500);
  });
  window.addEventListener('hashchange', refresh);
  window.addEventListener('sd:changed', refresh);
  setInterval(() => {
    const who = show() ? M.me.email + '|' + M.me.role : '';
    if (who !== last) { last = who; N = null; refresh(); } else if (++ticks % 30 === 0) refresh();
  }, 1000);
})();