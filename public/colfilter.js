'use strict';
// Excel-style column filters (behaviour of Release_Plan.html in Redmine-HTML): click the arrow in a header, tick several values.
// Aggregate rows (totals, heatmap section rows) always stay; only data rows are filtered. Presets: ?cf=Header~v1|v2;Header2~v
(function () {
  const view = document.getElementById('view');
  const ALLOW = /^#(sections|heatmap|requests|audit)/;
  let CF = {}, routeKey = null, pop = null;
  let pending = null;
  { const q = new URLSearchParams(location.search).get('cf'); if (q) { pending = {}; q.split(';').forEach(p => { const i = p.indexOf('~'); if (i > 0) pending[p.slice(0, i)] = p.slice(i + 1).split('|'); }); } }
  const norm = s => String(s == null ? '' : s).replace(/\s+/g, ' ').trim();
  function tx(n) {
    if (n.nodeType === 3) return n.nodeValue;
    if (n.nodeType !== 1 || n.classList.contains('fl') || n.classList.contains('gmk') || n.classList.contains('gref')) return '';
    if (n.tagName === 'SELECT') return n.value || '-';
    let s = ''; n.childNodes.forEach(c => { s += tx(c); });
    return /^(DIV|P|BR|LI|TR)$/.test(n.tagName) ? ' ' + s + ' ' : s;
  }
  const cellText = td => norm(tx(td)).replace(/^[\u25B8\u25BE]\s*/, '');
  const keyOf = th => cellText(th).replace(/\s*[\u25B8\u25BE\u2191\u2193]+$/, '');
  const obs = new MutationObserver(() => apply());
  function table() { const t = view.querySelector('.tblw table'); return t && t.tHead && [...t.tHead.rows].filter(r => !r.classList.contains('fltrow')).length === 1 && t.tBodies.length ? t : null; }
  function dataRows(t) {
    const n = t.tHead.rows[0].cells.length;
    return [...t.tBodies[0].rows].filter(r => !/\btot\b/.test(r.className) && !r.hasAttribute('data-tog') && r.cells.length === n && ![...r.cells].some(c => c.colSpan > 1));
  }
  function passes(r, skip, cols, sets, cache) {
    for (const k in CF) {
      if (k === skip) continue;
      const i = cols[k]; if (i == null) continue;
      const c = r.cells[i]; if (!c) continue;
      let v = cache.get(c); if (v === undefined) { v = cellText(c); cache.set(c, v); }
      if (!sets[k].has(v)) return false;
    }
    return true;
  }
  function closePop() { if (pop) { pop.remove(); pop = null; } }
  let hadFilter = false;
  function apply() {
    obs.disconnect();
    try {
      closePop();
      document.querySelectorAll('.fcnt').forEach(x => x.remove());
      const t = table(), hash = location.hash || '#home';
      if (!t || !ALLOW.test(hash)) return;
      const rk = hash.split('/').slice(0, 2).join('/');
      if (rk !== routeKey) { routeKey = rk; CF = {}; hadFilter = false; }
      if (pending) { CF = pending; pending = null; }
      const ths = [...t.tHead.rows[0].cells], cols = {};
      ths.forEach((th, i) => { const k = keyOf(th); if (k && !(k in cols)) cols[k] = i; });
      ths.forEach(th => { th.querySelectorAll('.fl').forEach(x => x.remove()); });
      [...t.tHead.rows].filter(r => r.classList.contains('fltrow')).forEach(r => r.remove());
      const thH = t.tHead.rows[0].offsetHeight;
      const fr = t.tHead.insertRow(-1); fr.className = 'fltrow';   // second header row: one "All v" box per column
      ths.forEach(th => {
        const k = keyOf(th), c = document.createElement('th');
        if (th.classList.contains('subh')) c.className = 'subh';
        if (k) {
          const on = !!CF[k], s = document.createElement('span');
          s.className = 'fsel' + (on ? ' on' : '');
          s.textContent = on ? (CF[k].length === 1 ? (CF[k][0] === '' ? '(Blanks)' : CF[k][0]) : CF[k].length + ' selected') : 'All';
          s.title = 'Filter this column (select several values)';
          s.addEventListener('click', e => { e.stopPropagation(); e.preventDefault(); openFilter(k, s, t, cols); });
          c.appendChild(s);
        }
        fr.appendChild(c);
      });
      t.style.setProperty('--hh', thH + 'px');   // the filter row sticks right under the header row
      const hasFilter = Object.keys(CF).length > 0;
      if (hasFilter || hadFilter) {
        const sets = {};
        for (const k in CF) sets[k] = new Set(CF[k]);
        const cache = new WeakMap();
        const rows = dataRows(t); let shown = 0;
        rows.forEach(r => { const ok = hasFilter ? passes(r, null, cols, sets, cache) : true; r.style.display = ok ? '' : 'none'; if (ok) shown++; const nx = r.nextElementSibling; if (nx && nx.classList.contains('subrow')) nx.style.display = ok ? '' : 'none'; });
        if (hasFilter) {
          const p = document.createElement('p'); p.className = 'lead fcnt';
          p.innerHTML = 'Filter active: showing ' + shown + ' of ' + rows.length + ' rows. <button class="linkbtn" id="cfClear">Clear all filters</button>';
          t.closest('.tblw').insertAdjacentElement('afterend', p);
        }
      }
      hadFilter = hasFilter;
    } finally { obs.observe(view, { childList: true }); }
  }
  function openFilter(k, anchor, t, cols) {
    closePop();
    const idx = cols[k], counts = {};
    const sets = {}; for (const fk in CF) sets[fk] = new Set(CF[fk]);
    const cache = new WeakMap();
    dataRows(t).filter(r => passes(r, k, cols, sets, cache)).forEach(r => { const c = r.cells[idx]; let v = cache.get(c); if (v === undefined) { v = cellText(c); cache.set(c, v); } counts[v] = (counts[v] || 0) + 1; });
    const vals = Object.keys(counts).sort((a, b) => (a === '' ? 1 : b === '' ? -1 : a.localeCompare(b, undefined, { numeric: true })));
    const sel = {}; (CF[k] || []).forEach(v => { sel[v] = true; });
    const el = document.createElement('div'); el.className = 'fpop';
    el.innerHTML = '<input type="search" placeholder="Search..."><label class="fall"><input type="checkbox" class="fa"> (Select all)</label><div class="flist"></div>' +
      '<div class="fb"><button class="btn sm" data-a="clear">Clear</button><button class="btn sm" data-a="cancel">Cancel</button><button class="btn sm pri" data-a="ok">OK</button></div>';
    const list = el.querySelector('.flist'), q = el.querySelector('input[type=search]'), fa = el.querySelector('.fa');
    const shownVals = () => { const s = q.value.toLowerCase(); return vals.filter(v => (v === '' ? '(blanks)' : v.toLowerCase()).indexOf(s) >= 0); };
    function paint() {
      const sh = shownVals();
      list.innerHTML = sh.map(v => '<label><input type="checkbox" data-v="' + esc(v) + '"' + (sel[v] ? ' checked' : '') + '> ' + esc(v === '' ? '(Blanks)' : v) + '<span>' + counts[v] + '</span></label>').join('') || '<div class="hint" style="padding:6px">No value</div>';
      fa.checked = sh.length > 0 && sh.every(v => sel[v]);
    }
    q.addEventListener('input', paint);
    q.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); el.querySelector('[data-a=ok]').click(); } if (e.key === 'Escape') closePop(); });
    fa.addEventListener('change', () => { shownVals().forEach(v => { sel[v] = fa.checked; }); paint(); });
    list.addEventListener('change', e => { const c = e.target; if (c.getAttribute('data-v') !== null) { sel[c.getAttribute('data-v')] = c.checked; fa.checked = shownVals().every(v => sel[v]); } });
    el.addEventListener('click', e => {
      const a = e.target.getAttribute && e.target.getAttribute('data-a'); if (!a) return;
      if (a === 'ok') {
        if (!vals.some(v => sel[v]) && q.value.trim()) shownVals().forEach(v => { sel[v] = true; });   // a typed value and nothing ticked: all the values found
        const ch = vals.filter(v => sel[v]);
        if (!ch.length || ch.length === vals.length) delete CF[k]; else CF[k] = ch;
      }
      if (a === 'clear') delete CF[k];
      apply();
    });
    document.body.appendChild(el); pop = el; paint();
    const rc = anchor.getBoundingClientRect();
    el.style.top = Math.max(8, Math.min(window.innerHeight - el.offsetHeight - 10, rc.bottom + 4)) + 'px';
    el.style.left = Math.max(8, Math.min(window.innerWidth - 260, rc.left)) + 'px';
    q.focus();
  }
  document.addEventListener('mousedown', e => { if (pop && !pop.contains(e.target) && !(e.target.closest && e.target.closest('.fl, .fsel'))) closePop(); });
  document.addEventListener('click', e => { if (e.target.id === 'cfClear') { CF = {}; apply(); } });
  obs.observe(view, { childList: true });
})();