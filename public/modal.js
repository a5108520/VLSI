'use strict';
// Modal dialogs (replace prompt() / confirm()) and "request an edit" from a cell. Uses globals of app.js and workflow.js: esc, lvCls, post, note.
function mDialog(o) {
  return new Promise(resolve => {
    const fields = o.fields || [];
    const ov = document.createElement('div'); ov.className = 'mov';
    const fh = f => {
      const id = 'mf_' + f.id;
      if (f.type === 'select') return '<select id="' + id + '">' + (f.options || []).map(x => '<option value="' + esc(x.v) + '"' + (f.value != null && String(f.value) === String(x.v) ? ' selected' : '') + '>' + esc(x.l) + '</option>').join('') + '</select>';
      if (f.type === 'textarea') return '<textarea id="' + id + '" rows="3" maxlength="1000" placeholder="' + esc(f.placeholder || '') + '">' + esc(f.value || '') + '</textarea>';
      return '<input id="' + id + '" type="' + (f.type || 'text') + '" value="' + esc(f.value || '') + '" placeholder="' + esc(f.placeholder || '') + '" autocomplete="off">';
    };
    ov.innerHTML = '<div class="mdlg' + (o.html ? ' wide' : '') + '" role="dialog" aria-modal="true"><h3>' + esc(o.title || '') + '</h3>' + (o.text ? '<p class="mtext">' + esc(o.text).replace(/\n/g, '<br>') + '</p>' : '') +
      fields.map(f => '<label class="mf"><span>' + esc(f.label) + (f.required ? ' *' : '') + '</span>' + fh(f) + '</label>').join('') +
      (o.html ? '<div class="mhtml">' + o.html + '</div>' : '') +
      '<div class="merr" hidden></div><div class="mb"><button type="button" class="btn" data-m="cancel">Cancel</button><button type="button" class="btn pri' + (o.danger ? ' danger' : '') + '" data-m="ok">' + esc(o.ok || 'OK') + '</button></div></div>';
    document.body.appendChild(ov);
    if (typeof o.onOpen === 'function') o.onOpen(ov);
    const err = ov.querySelector('.merr'), okB = ov.querySelector('[data-m=ok]');
    const val = f => ov.querySelector('#mf_' + f.id).value;
    function close(v) { document.removeEventListener('keydown', onKey, true); ov.remove(); resolve(v); }
    function showErr(m) { err.textContent = m; err.hidden = !m; }
    async function ok() {
      const v = {};
      for (const f of fields) {
        const x = (f.type === 'select' || f.type === 'password') ? val(f) : val(f).trim();
        if (f.required && (f.type === 'password' ? x.trim() === '' : x === '')) { showErr(f.label + ' is required'); return; }
        if (f.must && x !== f.must) { showErr('Type exactly: ' + f.must); return; }
        v[f.id] = x;
      }
      if (o.submit) { okB.disabled = true; try { await o.submit(v); } catch (e) { okB.disabled = false; showErr(e.message || String(e)); return; } }
      close(v);
    }
    function onKey(e) {
      if (e.key === 'Escape') { e.stopPropagation(); e.preventDefault(); close(null); }
      else if (e.key === 'Enter' && e.target && e.target.tagName === 'INPUT') { e.preventDefault(); ok(); }
    }
    document.addEventListener('keydown', onKey, true);
    ov.addEventListener('mousedown', e => { if (e.target === ov) close(null); });
    ov.addEventListener('click', e => { const b = e.target.closest && e.target.closest('[data-m]'); if (!b) return; if (b.dataset.m === 'cancel') close(null); else ok(); });
    const first = ov.querySelector('input,textarea,select'); (first || okB).focus();
  });
}
async function mConfirm(title, text, ok) { return !!(await mDialog({ title, text, ok: ok || 'OK' })); }

// edit from a cell: an approved final level becomes clickable and opens a "Request an edit" dialog
const ceAttr = (code, field, label, old, tip) => ' data-ce="1" data-ce-code="' + esc(code) + '" data-ce-field="' + esc(field) + '" data-ce-label="' + esc(label) + '" data-ce-old="' + esc(old) + '" data-tip="' + esc(tip || (label + '|Current: ' + (old === '' ? '(empty)' : old) + '|Click to view or propose a change')) + '"';
function fcell(v, code, field, label) { return '<td class="c ' + lvCls(v) + ' ce"' + ceAttr(code, field, label, v == null ? '' : v) + '>' + (v == null ? '-' : v) + '</td>'; }
document.addEventListener('click', e => {
  const c = e.target.closest && e.target.closest('[data-ce]'); if (!c) return;
  e.stopPropagation(); e.preventDefault();
  if ((e.ctrlKey || e.metaKey || e.shiftKey) && typeof selClick === 'function' && selClick(c, e)) return;
  if (typeof openCell === 'function') { openCell(c.dataset.ceCode, c.dataset.ceField, c.dataset.ceLabel); return; }
  const code = c.dataset.ceCode, field = c.dataset.ceField;
  mDialog({
    title: 'Request an edit', text: c.dataset.ceLabel + '\nCurrent final level: ' + c.dataset.ceOld + '. Nothing changes until the approver accepts it.', ok: 'Send request',
    fields: [
      { id: 'nv', label: 'New level', type: 'select', required: true, options: [{ v: '', l: 'Select...' }].concat([5, 4, 3, 2, 1].map(n => ({ v: String(n), l: String(n) }))) },
      { id: 'reason', label: 'Reason', type: 'textarea', required: true },
      { id: 'ev', label: 'Evidence (optional)', type: 'textarea' }],
    submit: v => post('/api/change-requests', { code, field, newValue: Number(v.nv), reason: v.reason, evidence: v.ev }),
  }).then(v => { if (v) note('Change request sent to the approver', true); });
}, true);
// test hook: ?mdemo=1 opens a demo dialog
if (new URLSearchParams(location.search).get('mdemo')) setTimeout(() => mDialog({ title: 'Demo dialog', text: 'Shows every field type.', ok: 'Save', fields: [{ id: 'a', label: 'Text', required: true }, { id: 'b', label: 'Choice', type: 'select', options: [{ v: '1', l: 'One' }] }, { id: 'c', label: 'Notes', type: 'textarea' }] }), 800);