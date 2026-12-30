'use strict';
// Admin console UI (Admin role only). Uses globals from app.js and workflow.js: $, esc, S, M, api, post, note, loadMeta, exportBar.
const AD_TABS = [['overview', 'Overview'], ['skills', 'Skills & sub-skills'], ['cycles', 'Cycles & deadlines'], ['people', 'Roles & assignments'], ['targets', 'Targets'], ['scale', 'Level scale'], ['planning', 'Planning'], ['mail', 'E-mail'], ['teams', 'Teams'], ['past', 'Past years']];
const adTabs = cur => '<div class="tabs">' + AD_TABS.map(t => '<a class="tab ' + (cur === t[0] ? 'on' : '') + '" href="#admin/' + t[0] + '">' + esc(t[1]) + '</a>').join('') + '<a class="tab" href="#audit">Audit log</a></div>';
const r2 = v => Math.round(v * 100) / 100;
// Target scope -> text: Department = everybody, Dept:<name> = one department, <dept>/<section> = a section of another department, plain name = a section of the Default department
const scopeLabel = s => (s === 'Department' ? 'All departments' : s.startsWith('Dept:') ? 'Department ' + esc(s.slice(5)) : s.indexOf('/') > 0 ? 'Department ' + esc(s.slice(0, s.indexOf('/'))) + ' / Section ' + esc(s.slice(s.indexOf('/') + 1)) : 'Section ' + esc(s));
// "Also apply to past years": a multi-select of the closed years and, when something is chosen, a reason dialog. The same change is then written into those years.
const pastSel = () => { const ys = (M.years || []).filter(c => c.state === 'Closed').map(c => c.year); if (!ys.length) return ''; return '<details class="pastsel" id="pyrs"><summary title="The change you save is also written into the closed years you tick (a reason is required)">Also apply to past years: <b id="pyn">none</b></summary><div class="pastbox"><label><input type="checkbox" value="all"> All past years</label>' + ys.map(y => '<label><input type="checkbox" value="' + y + '"> ' + y + '</label>').join('') + '</div></details>'; };
const pastPick = () => { const o = [...document.querySelectorAll('#pyrs input:checked')].map(x => x.value); return o.includes('all') ? 'all' : o.map(Number); };
document.addEventListener('change', e => { const box = e.target.closest && e.target.closest('#pyrs'); if (!box) return; const all = box.querySelector('input[value=all]'); if (e.target === all && all.checked) box.querySelectorAll('input:not([value=all])').forEach(i => { i.checked = false; }); else if (e.target !== all && e.target.checked) all.checked = false; const v = [...box.querySelectorAll('input:checked')].map(i => i.value); box.querySelector('#pyn').textContent = !v.length ? 'none' : v.includes('all') ? 'all' : v.join(', '); });
// Targets: group the scopes by department (Department = everybody first, then each department with its own row and its sections)
const scopeDept = s => (s === 'Department' ? null : s.startsWith('Dept:') ? s.slice(5) : s.indexOf('/') > 0 ? s.slice(0, s.indexOf('/')) : 'Default');
const scopeRowLabel = s => (s === 'Department' ? 'Everybody <small>(default for every row below)</small>' : s.startsWith('Dept:') ? 'Whole department' : 'Section ' + esc(s.indexOf('/') > 0 ? s.slice(s.indexOf('/') + 1) : s));
const scopeSort = list => list.slice().sort((a, b) => { const da = scopeDept(a) || '', db = scopeDept(b) || ''; if (da !== db) return da < db ? -1 : 1; const ra = a.startsWith('Dept:') || a === 'Department' ? 0 : 1, rb = b.startsWith('Dept:') || b === 'Department' ? 0 : 1; return ra - rb || (a < b ? -1 : a > b ? 1 : 0); });
const scopeHead = (list, i, n) => { const g = scopeDept(list[i]); if (i && scopeDept(list[i - 1]) === g) return ''; return '<tr class="dhead"><td class="l" colspan="' + n + '"><b>' + (g == null ? 'All departments' : 'Department ' + esc(g)) + '</b></td></tr>'; };
const parseYears = s => { s = String(s || '').trim().toLowerCase(); if (!s || s === 'none') return 'none'; if (s === 'all') return 'all'; return s.split(/[ ,;]+/).filter(Boolean).map(Number); };
// Bulk change of people: who (filters) + one field + from/to + past years. Preview first (nothing saved), then one reason and apply (all or nothing).
async function bulkChangeDialog(c) {
  const opts = (arr, first) => (first ? [{ v: '', l: first }] : []).concat(arr.map(x => ({ v: x, l: x })));
  const FIELDS = [['department', 'Department: set (or replace From with To)'], ['section', 'Section: set (or replace From with To)'], ['roles_add', 'Roles: add the role in To'], ['roles_remove', 'Roles: remove the role in To'], ['reviewer', 'Reviewer: set To (or replace From with To), email'], ['approver', 'Approver: set To (or replace From with To), email'], ['backup', 'Backup approver: set To (or replace From with To), email'], ['exp_add', 'Experience: add the years in To (for example 1)'], ['active', 'Active: To = off (deactivate) or on (reactivate)']];
  const v = await mDialog({ title: 'Bulk change of people', text: 'Choose who, what and the new value. You see a preview first and nothing is saved until you confirm. To rename a department together with its targets use "Rename a department" on the Past years tab.', ok: 'Preview', fields: [
    { id: 'fd', label: 'Who: department', type: 'select', options: opts(c.departments, 'Any') },
    { id: 'fs', label: 'Who: section (blank = any)' },
    { id: 'fr', label: 'Who: role', type: 'select', options: opts(c.roles, 'Any') },
    { id: 'field', label: 'What to change', type: 'select', options: FIELDS.map(x => ({ v: x[0], l: x[1] })), value: c.preset || 'department' },
    { id: 'from', label: 'From (blank = everybody selected)' },
    { id: 'to', label: 'To (new value)' },
    { id: 'yrs', label: 'Also apply to past years: all, none, or a list like 2024,2025', value: 'none' }] });
  if (!v) return;
  const body = { filter: { department: v.fd, section: v.fs, role: v.fr }, field: v.field, from: v.from, to: v.to, years: parseYears(v.yrs), apply: false };
  let pv;
  try { pv = await post('/api/admin/people/bulk-change', body); } catch (e) { return note(e.message, false); }
  const lines = pv.people.slice(0, 12).map(p => p.code + ': ' + (p.error ? 'ERROR ' + p.error : p.change + (p.pastRows ? ' (+' + p.pastRows + ' past rows)' : ''))).join('\n') + (pv.people.length > 12 ? '\n... ' + (pv.people.length - 12) + ' more' : '');
  const sum = pv.changed + ' of ' + pv.matched + ' people change' + (pv.pastRows ? ', ' + pv.pastRows + ' past-year rows' : '') + (pv.errors ? ', ' + pv.errors + ' with errors' : '') + '.';
  if (pv.errors) { await mConfirm('Cannot apply', sum + '\nNothing was changed.\n' + lines, 'OK'); return; }
  if (!pv.changed) { note('Nothing to change (' + pv.matched + ' people matched)', true); return; }
  let done = null;
  const rv = await mDialog({ title: 'Apply the bulk change?', text: sum + '\n' + lines, ok: 'Apply', fields: [{ id: 'r', label: 'Reason', type: 'textarea', required: true }],
    submit: async x => { done = await post('/api/admin/people/bulk-change', Object.assign({}, body, { apply: true, reason: x.r })); if (!done.applied) throw new Error('Not applied'); } });
  if (!rv) return;
  if (c.done) await c.done('Bulk change: ' + done.changed + ' people changed');
}
// returns {} when no past year is chosen, {applyYears, reason} when one is, null when the reason dialog is cancelled
async function pastReason() {
  const y = pastPick();
  if (Array.isArray(y) && !y.length) return {};
  const v = await mDialog({ title: 'Also apply to past years', text: 'The same change is written into ' + (y === 'all' ? 'ALL closed years' : y.join(', ')) + '. Audited.', ok: 'Save', fields: [{ id: 'r', label: 'Reason', type: 'textarea', required: true }] });
  return v ? { applyYears: y, reason: v.r } : null;
}

async function pageAdmin(tab) {
  tab = tab || 'overview';
  $('#view').oninput = null; $('#view').onchange = null;
  if (!M || !(M.me.roles || [M.me.role]).includes('Admin')) throw new Error('Admin only');
  const fn = { overview: adOverview, skills: adSkills, cycles: adCycles, people: adPeople, targets: adTargets, scale: adScale, planning: adPlanning, mail: adMail, teams: adTeams, past: adPast }[tab];
  if (!fn) { location.hash = '#admin/overview'; return; }
  $('#banner').removeAttribute('style');
  await fn();
}

async function adOverview() {
  const d = await api('/api/admin/overview');
  const c = (href, t, big, sub, cls) => '<a class="kpi ' + (cls || '') + '" href="' + href + '" style="text-decoration:none;color:inherit"><small>' + t + '</small><b>' + big + '</b><em>' + sub + '</em></a>';
  $('#view').innerHTML = '<h2 class="pg">Admin console</h2><p class="lead">Every change here is written to the audit log. Changes to a running cycle ask for confirmation.</p>' + adTabs('overview') +
    '<div class="kpis">' +
    c('#admin/skills', 'Skills', d.skills, d.subskills + ' sub-skills, weights ' + d.weightTotal + '%', Math.abs(d.weightTotal - 100) < 0.01 ? 'ok' : 'bad') +
    c('#admin/cycles', 'Cycles', d.openYear == null ? 'none open' : d.openYear + ' open', d.cycles.map(x => x.year + ' ' + x.state.toLowerCase()).join(', '), d.openYear == null ? 'warn' : 'ok') +
    c('#admin/people', 'People', d.engineers, d.departments + ' departments, ' + d.sections + ' sections', d.missingAssignments ? 'bad' : '') +
    c('#admin/people', 'Missing assignments', d.missingAssignments, 'reviewer or approver', d.missingAssignments ? 'bad' : 'ok') +
    c('#admin/past', 'Past years', d.closedYears, 'closed years: edit people, rename a department') +
    c('#requests', 'Pending requests', d.pendingRequests, d.auditEntries + ' audit entries', d.pendingRequests ? 'warn' : '') + '</div>';
}

async function adSkills() {
  const d = await api('/api/admin/skills');
  const cur = d.openYear != null ? d.openYear : d.nextYear - 1;
  const model = d.skills.map(k => ({ id: k.id, code: k.code, name: k.name, weight: k.weight, retired: k.retired, retiredFrom: k.retiredFrom, activeFrom: k.activeFrom,
    subs: k.subs.map(s => ({ id: s.id, name: s.name, share: s.share, retired: s.retired, activeFrom: s.activeFrom })) }));
  const totals = () => {
    const w = model.filter(k => !k.retired).reduce((a, k) => a + (Number(k.weight) || 0), 0), el = $('#wTot');
    el.textContent = 'Skill weights total ' + r2(w) + '%'; el.className = Math.abs(w - 100) < 0.01 ? 'okc' : 'bad';
    model.forEach((k, i) => {
      const e = document.querySelector('.sTot[data-i="' + i + '"]'); if (!e) return;
      const act = k.subs.filter(s => !s.retired), t = act.reduce((a, s) => a + (Number(s.share) || 0), 0);
      e.textContent = act.length ? 'shares ' + r2(t) + '%' : ''; e.className = 'sTot ' + (!act.length || Math.abs(t - 100) < 0.01 ? 'okc' : 'bad');
    });
  };
  const draw = () => {
    let body = '';
    model.forEach((k, i) => {
      const lock = k.retiredFrom != null && k.retiredFrom <= cur;
      body += '<tr class="sec"><td class="l"><input type="text" class="w" data-i="' + i + '" data-f="name" value="' + esc(k.name) + '"></td>' +
        '<td><input type="text" class="n" data-i="' + i + '" data-f="code" value="' + esc(k.code) + '"' + ' maxlength="8" title="2-8 letters, digits or _. Renaming also updates the targets and pending change requests; results stay with the skill."' + '></td>' +
        '<td><input type="number" class="n" step="0.1" min="0" max="100" data-i="' + i + '" data-f="weight" value="' + esc(k.weight) + '"> %</td>' +
        '<td><input type="number" class="n" min="2000" max="' + d.nextYear + '" placeholder="next cycle" data-i="' + i + '" data-f="activeFrom" value="' + esc(k.activeFrom == null ? '' : k.activeFrom) + '" title="First cycle year in which this skill exists. Lower it to give the skill past years."></td>' +
        '<td><label><input type="checkbox" data-i="' + i + '" data-f="retired"' + (k.retired ? ' checked' : '') + (lock ? ' disabled' : '') + '> retired' + (k.retiredFrom != null ? ' from ' + k.retiredFrom : '') + '</label></td>' +
        '<td><button class="btn" data-addsub="' + i + '">+ Sub-skill</button> <span class="sTot" data-i="' + i + '"></span></td></tr>';
      k.subs.forEach((s, j) => {
        body += '<tr class="sub"><td class="l"><input type="text" class="w" data-i="' + i + '" data-j="' + j + '" data-f="name" value="' + esc(s.name) + '"></td><td></td>' +
          '<td><input type="number" class="n" step="0.1" min="0" max="100" data-i="' + i + '" data-j="' + j + '" data-f="share" value="' + esc(s.share) + '"> %</td><td><input type="number" class="n" min="2000" max="' + d.nextYear + '" placeholder="next cycle" data-i="' + i + '" data-j="' + j + '" data-f="activeFrom" value="' + esc(s.activeFrom == null ? '' : s.activeFrom) + '"></td>' +
          '<td><label><input type="checkbox" data-i="' + i + '" data-j="' + j + '" data-f="retired"' + (s.retired ? ' checked' : '') + '> retired</label></td><td></td></tr>';
      });
    });
    $('#view').innerHTML = '<h2 class="pg">Skills &amp; sub-skills</h2><p class="lead">Weights of active skills must total 100%, and sub-skill shares 100% per skill. Changes apply from cycle ' + d.nextYear + '; closed years keep their skills. Retiring keeps history. A skill code can be renamed (targets and pending requests follow).</p>' + adTabs('skills') +
      '<div class="tabs"><button class="btn" id="bAdd">+ Add skill</button><button class="btn" id="bSave">Save changes</button><span id="wTot"></span> ' + pastSel() + '</div>' +
      '<div class="tblw"><table><thead><tr><th class="l">Skill / sub-skill</th><th>Code</th><th>Weight / share</th><th>Active from</th><th>Status</th><th>Actions</th></tr></thead><tbody>' + body + '</tbody></table></div>';
    document.querySelectorAll('[data-addsub]').forEach(b => { b.onclick = () => { model[+b.dataset.addsub].subs.push({ id: null, name: '', share: 0, retired: false, activeFrom: null }); draw(); }; });
    $('#bAdd').onclick = () => { model.push({ id: null, code: '', name: '', weight: 0, retired: false, retiredFrom: null, activeFrom: null, subs: [] }); draw(); };
    $('#bSave').onclick = async () => {
      const body2 = { skills: model.map(k => ({ id: k.id, code: k.code, name: k.name, weight: Number(k.weight), retired: k.retired, activeFrom: k.activeFrom,
        subs: k.subs.map(s => ({ id: s.id, name: s.name, share: Number(s.share), retired: s.retired, activeFrom: s.activeFrom })) })) };
      const o0 = new Map(); d.skills.forEach(k => { o0.set('k' + k.id, k.activeFrom); k.subs.forEach(s => o0.set('s' + s.id, s.activeFrom)); });
      const up = (v, o) => v !== '' && v != null && o != null && Number(v) > Number(o);
      if (model.some(k => (k.id != null && up(k.activeFrom, o0.get('k' + k.id))) || k.subs.some(s => s.id != null && up(s.activeFrom, o0.get('s' + s.id))))) {
        if (!(await mConfirm('Raise "Active from"', 'This hides the results of the earlier years for that skill (they stay in the database and come back if you lower it again).', 'Raise'))) return;
        body2.confirmRaise = true;
      }
      if (d.openYear != null) { if (!(await mConfirm('Save skill changes', 'Cycle ' + d.openYear + ' is running. Changes apply from cycle ' + d.nextYear + '.', 'Save'))) return; body2.confirm = true; }
      const pa = await pastReason(); if (pa === null) return; Object.assign(body2, pa);
      try { const r = await post('/api/admin/skills/save', body2); await loadMeta(); await adSkills(); note('Saved ' + r.changes + ' change(s), effective from cycle ' + r.nextYear, true); }
      catch (e) { note(e.message, false); }
    };
    totals();
  };
  const onEdit = ev => {
    const t = ev.target; if (!t.dataset || t.dataset.i === undefined || !t.dataset.f) return;
    const k = model[+t.dataset.i], o = t.dataset.j !== undefined ? k.subs[+t.dataset.j] : k;
    o[t.dataset.f] = t.type === 'checkbox' ? t.checked : t.value; totals();
  };
  $('#view').oninput = onEdit; $('#view').onchange = onEdit;
  draw();
}

async function adCycles() {
  const d = await api('/api/admin/cycles');
  const col = { Open: '#059669', Planned: '#f59e0b', Closed: '#94a3b8' };
  const di = (y, f, v, dis) => '<input type="date" data-y="' + y + '" data-f="' + f + '" value="' + esc(v || '') + '"' + (dis ? ' disabled' : '') + '>';
  const miss = d.missingAssignments.length ? '<div class="sent">Missing reviewer or approver (a cycle cannot open until fixed): ' + esc(d.missingAssignments.join(', ')) + '. See Roles &amp; assignments.</div>' : '';
  $('#view').innerHTML = '<h2 class="pg">Cycles &amp; deadlines</h2><p class="lead">Open or close a year and set a deadline per stage. Closing makes every record read-only.</p>' + adTabs('cycles') + miss +
    '<div class="tabs"><button class="btn" id="bPlan">+ Plan next cycle</button><button class="btn" id="bPast">+ Add past year</button></div>' +
    '<div class="tblw"><table><thead><tr><th>Year</th><th>State</th><th title="Mandatory personal goals are due first.">Goal due</th><th>Self-eval due</th><th>Review due</th><th>Final due</th><th>Approved</th><th>Actions</th></tr></thead><tbody>' +
    d.cycles.map(c => { const ro = c.state === 'Closed';
      return '<tr><td class="c">' + c.year + '</td><td><span class="badge" style="background:' + col[c.state] + '">' + c.state + '</span></td><td>' + di(c.year, 'goalDue', c.goalDue, ro) + '</td><td>' + di(c.year, 'selfDue', c.selfDue, ro) + '</td><td>' + di(c.year, 'reviewDue', c.reviewDue, ro) + '</td><td>' + di(c.year, 'finalDue', c.finalDue, ro) + '</td>' +
        '<td>' + c.approved + ' / ' + c.total + '</td><td>' + (ro ? '<button class="btn" data-fill="' + c.year + '" title="Add people and skill cells that were created after this year was added">Fill missing people / cells</button> <button class="btn" data-addp="' + c.year + '" title="Add one person to this past year by hand">Add person</button>' : '<button class="btn" data-save="' + c.year + '">Save deadlines</button> ') +
        (c.state === 'Planned' ? '<button class="btn" data-open="' + c.year + '">Open cycle</button>' : '') + (c.state === 'Open' ? '<button class="btn" data-close="' + c.year + '">Close cycle</button>' : '') + '</td></tr>'; }).join('') + '</tbody></table></div>';
  const vals = y => { const g = f => document.querySelector('input[data-y="' + y + '"][data-f="' + f + '"]').value; return { year: y, goalDue: g('goalDue'), selfDue: g('selfDue'), reviewDue: g('reviewDue'), finalDue: g('finalDue') }; };
  const done = async msg => { await loadMeta(); await adCycles(); note(msg, true); };
  $('#bPlan').onclick = async () => { try { const r = await post('/api/admin/cycles/plan', {}); await done('Planned cycle ' + r.year + ' (deadlines copied from the previous year)'); } catch (e) { note(e.message, false); } };
  $('#bPast').onclick = async () => {
    const first = d.cycles.filter(c => c.state !== 'Closed').reduce((m, c) => Math.min(m, c.year), 9999);
    const v = await mDialog({ title: 'Add a past year', text: 'Creates the year as closed, with every person and skill as they are today. Then choose it in the Year box and click a cell to enter its levels: Admin edits closed years directly (with a reason, no approval, audited). A skill must start in or before that year (Skills & sub-skills > Active from).', ok: 'Add year', fields: [{ id: 'y', label: 'Year (earlier than ' + first + ')', type: 'number', required: true }] });
    if (!v) return;
    try { const r = await post('/api/admin/cycles/addpast', { year: Number(v.y) }); await done('Added past year ' + r.year + ' with ' + r.engineers + ' engineers. Choose it in the Year box and click cells to enter data'); } catch (e) { note(e.message, false); }
  };
  document.querySelectorAll('[data-fill]').forEach(b => { b.onclick = async () => { const y = Number(b.dataset.fill); try { const r = await post('/api/admin/cycles/syncpast', { year: y }); await done('Year ' + y + ': ' + r.addedPeople + ' people added, ' + r.engineers + ' engineers in total'); } catch (e) { note(e.message, false); } }; });
  document.querySelectorAll('[data-addp]').forEach(b => { b.onclick = async () => {
    const y = Number(b.dataset.addp);
    const v = await mDialog({ title: 'Add a person to ' + y, text: 'The person must already be an Engineer (Roles & assignments). Their row for ' + y + ' is created with today\'s name, section and assignments, and their cells are left empty for you to fill. If ' + y + ' already stores them with another role (for example a section manager), only that row becomes Engineer. Audited.', ok: 'Add', fields: [{ id: 'code', label: 'Person code (see Roles & assignments)', required: true }, { id: 'reason', label: 'Reason', type: 'textarea', required: true }] });
    if (!v) return;
    try { const r = await post('/api/admin/cycles/addperson', { year: y, code: v.code.trim().toUpperCase(), reason: v.reason }); await done(r.name + ' added to ' + y + '. Choose ' + y + ' in the Year box and click their cells to enter levels'); } catch (e) { note(e.message, false); }
  }; });
  document.querySelectorAll('[data-save]').forEach(b => { b.onclick = async () => {
    const y = Number(b.dataset.save), body = vals(y), open = d.cycles.find(c => c.year === y).state === 'Open';
    if (open) { if (!(await mConfirm('Save deadlines', 'Cycle ' + y + ' is running. Changing deadlines changes which engineers count as overdue.', 'Save'))) return; body.confirm = true; }
    try { const r = await post('/api/admin/cycles/save', body); await done(r.changed + ' deadline(s) changed'); } catch (e) { note(e.message, false); } }; });
  document.querySelectorAll('[data-open]').forEach(b => { b.onclick = async () => {
    const y = Number(b.dataset.open);
    if (!(await mConfirm('Open cycle ' + y, 'This creates a draft for every engineer, prefills self levels from last year and adds 1 year of experience.', 'Open cycle'))) return;
    try { const r = await post('/api/admin/cycles/open', { year: y, confirm: true }); await done('Cycle ' + y + ' opened for ' + r.engineers + ' engineers'); } catch (e) { note(e.message, false); } }; });
  document.querySelectorAll('[data-close]').forEach(b => { b.onclick = async () => {
    const y = Number(b.dataset.close), cv = await mDialog({ title: 'Close cycle ' + y, text: 'Closing ' + y + ' makes every record read-only and cancels pending change requests.', ok: 'Close cycle', danger: true, fields: [{ id: 't', label: 'Type ' + y + ' to confirm', must: String(y), required: true }] }), t = cv ? cv.t : null;
    if (t == null) return;
    try { const r = await post('/api/admin/cycles/close', { year: y, confirmYear: t }); await done('Cycle ' + y + ' closed (' + r.notApproved + ' not approved, ' + r.cancelledRequests + ' requests cancelled)'); } catch (e) { note(e.message, false); } }; });
}

async function adPeople() {
  const d = await api('/api/admin/people');
  let sec = 'All', dep = 'All';
  let secs = [...new Set(d.people.map(p => p.section))].sort();
  const opts = (list, cur) => { const l = cur && !list.includes(cur) ? list.concat(cur) : list; return '<option value=""></option>' + l.map(e => '<option' + (e === cur ? ' selected' : '') + '>' + esc(e) + '</option>').join(''); };
  const draw = () => {
    if (S.addOpen === undefined) S.addOpen = new URLSearchParams(location.search).get('addu') === '1';
    const refresh = async msg => { const fresh = await api('/api/admin/people'); Object.assign(d, fresh); secs = [...new Set(d.people.map(p => p.section))].sort(); await loadMeta(); draw(); if (msg) note(msg, true); };
    const optE = (list, cur) => '<option value=""></option>' + list.map(e => '<option' + (e === cur ? ' selected' : '') + '>' + esc(e) + '</option>').join('');
    const addPanel = () => {
      let h = '<div class="tabs"><button class="btn" id="bImp">Import CSV</button><input type="file" id="impFile" accept=".csv,text/csv" hidden><button class="btn" id="bAddU">' + (S.addOpen ? 'Close form' : '+ Add user') + '</button>' + (d.placeholderCount ? '<button class="btn" id="bPh">Deactivate placeholder people (' + d.placeholderCount + ')</button>' : '') + '</div>';
      if (S.addOpen) h += '<div class="card addu"><h3>Add user <span>sign-in email domains: ' + esc(d.domains.map(x => '@' + x).join(', ')) + '</span></h3><div class="frm">' +
        '<label>Email<input id="auE" type="text" placeholder="name@renesas.com"></label><label>Name<input id="auN" type="text"></label>' +
        '<label>Roles' + roleBoxes(['Engineer'], 'data-au="1"') + '</label>' +
        '<label>Department<input id="auD" type="text" placeholder="Default"></label><label>Section<input id="auS" type="text" placeholder="A"></label><label>Experience (yrs)<input id="auX" type="number" min="0" max="60"></label>' +
        '<label>Reviewer<select id="auV">' + optE(d.reviewers, '') + '</select></label><label>Approver (blank = section manager)<select id="auA">' + optE(d.approvers, '') + '</select></label>' +
        '<label>&nbsp;<button class="btn pri" id="bAU">Add</button></label></div></div>';
      if (d.inactive.length) h += '<p class="lead">Inactive (kept for history): ' + d.inactive.slice(0, 30).map(x => esc(x.name) + ' <button class="btn" data-on="' + esc(x.code) + '">Reactivate</button>').join(' &middot; ') + (d.inactive.length > 30 ? ' ... ' + (d.inactive.length - 30) + ' more' : '') + '</p>';
      return h;
    };
    const nameIn = p => '<input type="text" maxlength="60" data-p="' + esc(p.code) + '" data-f="name" value="' + esc(p.name) + '">';
    const roleBoxes = (cur, attrs) => '<span class="rolebox">' + (d.allRoles || ['Engineer', 'Approver', 'DeptHead', 'Reviewer', 'Admin']).map(r => '<label><input type="checkbox" ' + attrs + ' value="' + r + '"' + (cur.includes(r) ? ' checked' : '') + '>' + r + '</label>').join('') + '</span>';
    const roleSel = p => roleBoxes(p.roles || [p.role], 'data-p="' + esc(p.code) + '" data-f="roles"');
    const secIn = p => '<input type="text" maxlength="10" style="width:72px" data-p="' + esc(p.code) + '" data-f="section" value="' + esc(p.section) + '">';
    const depIn = p => '<input type="text" maxlength="40" style="width:96px" data-p="' + esc(p.code) + '" data-f="department" value="' + esc(p.department || 'Default') + '">';
    const emIn = p => '<input type="text" style="width:190px" data-p="' + esc(p.code) + '" data-f="email" value="' + esc(p.email) + '">';
    const cdIn = p => '<input type="text" maxlength="12" style="width:84px" data-p="' + esc(p.code) + '" data-f="ecode" value="' + esc(p.code) + '">';
    const deps = [...new Set(d.people.map(p => p.department || 'Default'))].sort();
    const rows = d.people.filter(p => (sec === 'All' || p.section === sec) && (dep === 'All' || (p.department || 'Default') === dep)).sort((a, b) => String(a.department || 'Default').localeCompare(String(b.department || 'Default')) || String(a.section).localeCompare(String(b.section)) || String(a.code).localeCompare(String(b.code)));
    const depHead = ri => { const g = rows[ri].department || 'Default'; if (ri && (rows[ri - 1].department || 'Default') === g) return ''; return '<tr class="dhead"><td class="l" colspan="11"><b>Department ' + esc(g) + '</b> &middot; ' + rows.filter(x => (x.department || 'Default') === g).length + ' people</td></tr>'; };
    const isPw = d.authMode === 'password';
    const pwBadge = p => {
      if (!isPw) return '';
      if (p.pwStatus === 'locked') return ' <span class="pwst lock" title="Locked until ' + esc(p.lockedUntil || '') + '">Locked</span>';
      if (p.pwStatus === 'temp') return ' <span class="pwst tmp" title="Must change temporary password on next sign-in">Temp PW</span>';
      if (p.pwStatus === 'unset') return ' <span class="pwst none" title="No password set yet (first-time setup)">No PW</span>';
      return '';
    };
    const rpwBtn = p => (isPw && String(p.email || '').toLowerCase() !== String(M.me.email || '').toLowerCase() ? ' <button class="btn" data-rpw="' + esc(p.code) + '">Reset PW</button>' : '');
    const genTempPw = () => {
      const ch = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789';
      const arr = new Uint32Array(12); crypto.getRandomValues(arr);
      return Array.from(arr, n => ch[n % ch.length]).join('');
    };
    $('#view').innerHTML = '<h2 class="pg">Roles &amp; assignments</h2><p class="lead">Reviewer, approver and backup per person. Nobody reviews or approves themselves; Admin has no scoring rights. An assignment change needs a reason. Name, email, code, role, section and experience can be edited. A role, section or assignment change needs a reason, and a risky change (taking away approving rights, a second manager in a section, your own role) asks you to confirm.</p>' + adTabs('people') +
      addPanel() + '<div class="flt"><label>Department <select id="fDepA"><option>All</option>' + deps.map(x => '<option' + (x === dep ? ' selected' : '') + '>' + esc(x) + '</option>').join('') + '</select></label><label>Section <select id="fSecA"><option>All</option>' + secs.map(s => '<option' + (s === sec ? ' selected' : '') + '>' + esc(s) + '</option>').join('') + '</select></label><span>' + rows.length + ' people</span> ' + pastSel() + ' <button class="btn" id="bBulk" title="Change one field for many people at once, with a preview">Bulk change...</button> <button class="btn pri" id="bSaveAll" title="Save every edited row at once, with one reason">Save all changes</button></div>' +
      '<div class="tblw"><table><thead><tr><th class="l">User</th><th class="l">Email</th><th>Code</th><th>Role</th><th>Dept</th><th>Sec.</th><th>Exp (yrs)</th><th class="l">Reviewer</th><th class="l">Approver</th><th class="l">Backup approver</th><th></th></tr></thead><tbody>' +
      rows.map((p, ri) => depHead(ri) + (p.adminOnly ? '<tr><td class="l">' + nameIn(p) + pwBadge(p) + '</td><td>' + emIn(p) + '</td><td>' + cdIn(p) + '</td><td>' + roleSel(p) + '</td><td>' + depIn(p) + '</td><td>' + secIn(p) + '</td><td colspan="4" class="nv">no assignments</td><td><button class="btn" data-sv="' + esc(p.code) + '">Save</button>' + rpwBtn(p) + '</td></tr>' :
        '<tr><td class="l ' + (p.problem ? 'bad' : '') + '">' + nameIn(p) + pwBadge(p) + (p.problem ? ' <small>(needs reviewer and approver)</small>' : '') + '</td><td>' + emIn(p) + '</td><td>' + cdIn(p) + '</td><td>' + roleSel(p) + '</td><td>' + depIn(p) + '</td><td>' + secIn(p) + '</td>' +
        '<td><input type="number" class="n" min="0" max="60" data-p="' + esc(p.code) + '" data-f="exp" value="' + (p.exp == null ? '' : p.exp) + '"></td>' +
        '<td><select data-p="' + esc(p.code) + '" data-f="reviewer">' + opts(d.reviewers, p.reviewer) + '</select></td>' +
        '<td><select data-p="' + esc(p.code) + '" data-f="approver">' + opts(d.approvers, p.approver) + '</select></td>' +
        '<td><select data-p="' + esc(p.code) + '" data-f="backup">' + opts(d.approvers, p.backup) + '</select></td>' +
        '<td><button class="btn" data-sv="' + esc(p.code) + '">Save</button>' + rpwBtn(p) + ' <button class="btn" data-off="' + esc(p.code) + '">Deactivate</button></td></tr>')).join('') + '</tbody></table></div>';
    const pyears = pastPick;
    $('#bBulk').onclick = () => bulkChangeDialog({ departments: deps, roles: d.allRoles, done: refresh });
    $('#bSaveAll').onclick = async () => {
      const items = [], names = [];
      for (const p of rows) {
        const code = p.code, q = f => document.querySelector('[data-p="' + code + '"][data-f="' + f + '"]'), g = f => (q(f) ? q(f).value : '');
        const body = { code, name: g('name'), email: g('email'), newCode: g('ecode'), roles: [...document.querySelectorAll('input[data-p="' + code + '"][data-f="roles"]:checked')].map(i => i.value), section: g('section'), department: g('department') };
        if (!body.roles.length) return note('Tick at least one role for ' + p.name, false);
        if (q('reviewer')) { body.reviewerEmail = g('reviewer'); body.approverEmail = g('approver'); body.backupEmail = g('backup'); body.expYears = g('exp'); }
        const changed = body.roles.slice().sort().join() !== (p.roles || [p.role]).slice().sort().join() || body.name.trim() !== p.name || body.section.trim().toUpperCase() !== String(p.section).toUpperCase() || String(body.department || '').trim() !== String(p.department || 'Default') || body.email.trim().toLowerCase() !== String(p.email).toLowerCase() || body.newCode.trim().toUpperCase() !== p.code || (!!q('reviewer') && (body.reviewerEmail !== (p.reviewer || '') || body.approverEmail !== (p.approver || '') || body.backupEmail !== (p.backup || '') || String(body.expYears) !== String(p.exp == null ? '' : p.exp)));
        if (changed) { items.push(body); names.push(p.name); }
      }
      if (!items.length) return note('No changes to save', true);
      const rv = await mDialog({ title: 'Save ' + items.length + ' changed people', text: names.slice(0, 15).join(', ') + (names.length > 15 ? ' ... (' + (names.length - 15) + ' more)' : ''), ok: 'Save all', fields: [{ id: 'r', label: 'Reason (one for all rows)', type: 'textarea', required: true }] });
      if (!rv) return;
      const send = force => post('/api/admin/people/save-bulk', { items, reason: rv.r, force, applyYears: pyears() });
      try {
        let r;
        try { r = await send(false); }
        catch (e) {
          if (!/already has a manager|is still the|cannot change your own/.test(e.message)) throw e;
          if (!(await mConfirm('Confirm these changes', e.message + '\nNothing was saved. Apply all changes anyway?', 'Apply anyway'))) return;
          r = await send(true);
        }
        await refresh();
        note('Saved ' + r.saved + ' of ' + items.length + ' people' + (r.warning ? '. ' + r.warning : ''), true);
      } catch (e) { note(e.message, false); }
    };
    $('#fDepA').onchange = ev => { dep = ev.target.value; draw(); };
    $('#fSecA').onchange = ev => { sec = ev.target.value; draw(); };
    $('#bAddU').onclick = () => { S.addOpen = !S.addOpen; draw(); };
    if ($('#bPh')) $('#bPh').onclick = async () => { const cv = await mDialog({ title: 'Deactivate placeholder people', text: 'This deactivates every @example.com person. They are kept for history, not deleted.', ok: 'Deactivate', danger: true, fields: [{ id: 't', label: 'Type DEACTIVATE example.com to confirm', must: 'DEACTIVATE example.com', required: true }] }); if (!cv) return; const t = cv.t; try { const r = await post('/api/admin/people/deactivate-domain', { domain: 'example.com', confirm: t }); await refresh('Deactivated ' + r.deactivated + ' people' + (r.orphans ? '; ' + r.orphans + ' active engineers still point to a deactivated reviewer or approver' : '')); } catch (e) { note(e.message, false); } };
    $('#bImp').onclick = () => $('#impFile').click();
    $('#impFile').onchange = async ev => {
      const file = ev.target.files[0]; ev.target.value = ''; if (!file) return;
      try {
        const csv = await file.text();
        const pv = await post('/api/admin/people/import', { csv, apply: false });
        const bad = pv.results.filter(x => x.status === 'error').slice(0, 8).map(x => 'line ' + x.line + ' ' + x.email + ': ' + x.message).join('\n');
        const sum = pv.added + ' to add, ' + pv.skipped + ' already exist (skipped), ' + pv.failed + ' with errors.';
        if (pv.failed) { await mConfirm('Import has errors', sum + '\nNothing was imported. Fix the file and try again.\n' + bad, 'OK'); return; }
        if (!pv.added) { await mConfirm('Nothing to import', sum, 'OK'); return; }
        if (!(await mConfirm('Import ' + pv.added + ' people?', sum + '\nColumns: email, name, roles (e.g. Engineer or Reviewer+Admin), department, section, exp_years, reviewer, approver.', 'Import'))) return;
        const r = await post('/api/admin/people/import', { csv, apply: true });
        await refresh('Imported ' + r.added + ' people (' + r.skipped + ' skipped)');
      } catch (e) { note(e.message, false); }
    };
    if ($('#bAU')) $('#bAU').onclick = async () => { const g = id => $('#' + id).value.trim(), nm = g('auN'); try { const r = await post('/api/admin/people/add', { email: g('auE'), name: nm, roles: [...document.querySelectorAll('input[data-au]:checked')].map(i => i.value), section: g('auS'), department: g('auD'), expYears: g('auX'), reviewerEmail: g('auV'), approverEmail: g('auA') }); S.addOpen = false; await refresh('Added ' + nm + ' (code ' + r.code + ')' + (r.warning ? '. ' + r.warning : '')); } catch (e) { note(e.message, false); } };
    document.querySelectorAll('[data-off],[data-on]').forEach(b => { b.onclick = async () => { const on = b.dataset.on !== undefined, code = b.dataset.on || b.dataset.off; if (!on && !(await mConfirm('Deactivate ' + code, 'They can no longer sign in and disappear from the dashboards; history is kept.', 'Deactivate'))) return; try { await post('/api/admin/people/active', { code, active: on }); await refresh((on ? 'Reactivated ' : 'Deactivated ') + code); } catch (e) { note(e.message, false); } }; });
    document.querySelectorAll('[data-rpw]').forEach(b => {
      b.onclick = async () => {
        const code = b.dataset.rpw, p = d.people.find(x => x.code === code);
        if (!p) return;
        const initTemp = genTempPw();
        const rv = await mDialog({
          title: 'Reset password — ' + p.name,
          text: p.email + (p.pwStatus === 'locked' ? '\nAccount is currently locked; resetting will unlock it immediately.' : '\nThis also signs out any active sessions for this user.'),
          ok: 'Reset password',
          fields: [
            { id: 'mode', label: 'Action', type: 'select', value: 'temp', options: [
              { v: 'temp', l: 'Set temporary password (user must change on next sign-in)' },
              { v: 'clear', l: 'Clear password (user sets a new password on next sign-in)' },
            ] },
            { id: 'tempPassword', label: 'Temporary password (min 8 chars)', type: 'text', value: initTemp },
          ],
          onOpen: ov => {
            const ms = ov.querySelector('#mf_mode'), tp = ov.querySelector('#mf_tempPassword'), lbl = tp && tp.closest('label');
            const sync = () => { const isT = ms.value === 'temp'; if (lbl) lbl.hidden = !isT; if (tp) tp.disabled = !isT; };
            ms.addEventListener('change', sync); sync();
          },
          submit: v => {
            if (v.mode === 'temp' && String(v.tempPassword || '').length < 8) throw new Error('Temporary password must be at least 8 characters');
            return post('/api/admin/people/reset-password', { code, mode: v.mode, tempPassword: v.mode === 'temp' ? v.tempPassword : '' });
          },
        });
        if (!rv) return;
        await refresh(rv.mode === 'temp' ? 'Temporary password set for ' + p.name : 'Password cleared for ' + p.name);
        if (rv.mode === 'temp') {
          await mDialog({
            title: 'Temporary password issued',
            text: 'Share this password with ' + p.name + ' (' + p.email + '). They will be prompted to change it on sign-in.',
            html: '<div class="pwbox"><code id="pwOut">' + esc(rv.tempPassword) + '</code><button type="button" class="btn" id="pwCopy">Copy</button></div>',
            ok: 'Done',
            onOpen: ov => {
              const cp = ov.querySelector('#pwCopy');
              if (cp) cp.onclick = async () => { try { await navigator.clipboard.writeText(rv.tempPassword); cp.textContent = 'Copied'; } catch (_) { cp.textContent = 'Select & copy'; } };
            },
          });
        }
      };
    });
    document.querySelectorAll('[data-sv]').forEach(b => { b.onclick = async () => {
      const code = b.dataset.sv, p = d.people.find(x => x.code === code), q = f => document.querySelector('[data-p="' + code + '"][data-f="' + f + '"]'), g = f => (q(f) ? q(f).value : '');
      const body = { code, name: g('name'), email: g('email'), newCode: g('ecode'), roles: [...document.querySelectorAll('input[data-p="' + code + '"][data-f="roles"]:checked')].map(i => i.value), section: g('section'), department: g('department') };
      if (!body.roles.length) return note('Tick at least one role', false);
      if (q('reviewer')) { body.reviewerEmail = g('reviewer'); body.approverEmail = g('approver'); body.backupEmail = g('backup'); body.expYears = g('exp'); }
      const changed = body.roles.slice().sort().join() !== (p.roles || [p.role]).slice().sort().join() || body.section.trim().toUpperCase() !== String(p.section).toUpperCase() || String(body.department || '').trim() !== String(p.department || 'Default') || body.email.trim().toLowerCase() !== String(p.email).toLowerCase() || body.newCode.trim().toUpperCase() !== p.code || (!!q('reviewer') && (body.reviewerEmail !== (p.reviewer || '') || body.approverEmail !== (p.approver || '') || body.backupEmail !== (p.backup || '')));
      { const em = String(p.email).toLowerCase(), roleChg = body.roles.slice().sort().join() !== (p.roles || [p.role]).slice().sort().join(), qualApp = body.roles.some(r => r === 'Approver' || r === 'DeptHead'), qualRev = body.roles.some(r => r !== 'Admin'), msgs = [];
        const dep = d.people.filter(x => x.code !== code && (String(x.approver || '').toLowerCase() === em || String(x.backup || '').toLowerCase() === em)).length, rv0 = d.people.filter(x => x.code !== code && String(x.reviewer || '').toLowerCase() === em).length;
        if (roleChg && !qualApp && dep) msgs.push(dep + ' people have ' + p.name + ' as approver or backup: those assignments will be removed.');
        if (roleChg && !qualRev && rv0) msgs.push(rv0 + ' people have ' + p.name + ' as reviewer: those assignments will be removed.');
        if (roleChg && body.roles.includes('Approver') && d.people.some(x => x.code !== code && (x.roles || [x.role]).includes('Approver') && String(x.section).toUpperCase() === body.section.trim().toUpperCase() && (x.department || 'Default') === String(body.department || '').trim())) msgs.push('Section ' + body.section.trim().toUpperCase() + ' already has a manager: it will have two.');
        if (roleChg && em === String(M.me.email || '').toLowerCase()) msgs.push('You are changing your own roles.');
        if (msgs.length) { if (!(await mConfirm('Confirm this change', msgs.join('\n'), 'Apply anyway'))) return; body.force = true; } }
      if (changed) { const rv = await mDialog({ title: 'Change assignment', text: p.name, ok: 'Save', fields: [{ id: 'r', label: 'Reason', type: 'textarea', required: true }] }); if (!rv) return; body.reason = rv.r; }
      try {
        body.applyYears = pyears(); const r = await post('/api/admin/people/save', body);
        if (M && M.authMode === 'email' && String(p.email).toLowerCase() === String(M.me.email || '').toLowerCase() && body.email.trim()) { S.as = body.email.trim().toLowerCase(); localStorage.setItem('sd_as', S.as); }   // you changed your own address: keep signing in as yourself
        await refresh();
        note(r.changed ? 'Saved ' + r.changed + ' change(s) for ' + p.name + (r.warning ? '. ' + r.warning : '') : 'No changes', true);
      } catch (e) { note(e.message, false); } }; });
  };
  draw();
}

async function adMail() {
  const d = await api('/api/admin/mail');
  const cnt = Object.keys(d.counts).map(k => esc(k) + ' ' + d.counts[k]).join(', ') || 'no mail yet';
  const rows = d.recent.map(m => '<tr><td>' + m.id + '</td><td class="l">' + esc(m.to_email) + '</td><td class="l">' + esc(m.subject) + '</td><td>' + esc(m.status) + '</td><td>' + m.attempts + '</td><td class="l">' + esc(m.last_error || '') + '</td><td>' + esc(m.created_at || '') + '</td><td>' + esc(m.sent_at || '') + '</td></tr>').join('');
  const testBanner = d.testMode ? '<div class="tgtnote" style="background:#fef3c7;border-color:#f59e0b;color:#92400e"><b>Test mode active:</b> all outgoing E-mail notifications are automatically redirected to <code>SKILL_ADMIN_EMAILS</code> only (' + esc((d.testRecipients || []).join(', ') || 'none') + '). No reassignment needed; other users receive nothing.</div>' : '';
  $('#view').innerHTML = '<h2 class="pg">E-mail</h2><p class="lead">Mode <b>' + esc(d.mode) + '</b> (set by SKILL_MAIL: off, dry-run, on or agent). In dry-run every mail is written as a .eml file in ' + esc(d.dir) + ' and nothing is sent. From: ' + esc(d.from) + '. Link base: ' + esc(d.baseUrl || '-') + '. Send command: ' + esc(d.sendmail) + '.' + (d.mode === 'agent' ? ' Agent mode: the server only queues mails, tools/mail_agent.js on another host sends them. Token ' + (d.agentToken ? 'set' : '<b>MISSING</b>') + ', agent last seen ' + esc(d.agentSeen || 'never') + '.' : '') + '</p>' + adTabs('mail') + testBanner +
    '<div class="card"><h3>Outbox <span>' + cnt + '</span></h3><div class="tabs"><button class="btn" id="bScan">Scan now</button> <input type="text" id="mTo" placeholder="test address" style="width:220px"> <button class="btn" id="bTest">Send test mail</button></div></div>' +
    '<div class="card"><h3>Opt-out <span>these people get no mail</span></h3><p class="lead">' + (d.optOut.length ? d.optOut.map(x => esc(x.name) + ' <button class="btn" data-in="' + esc(x.code) + '">Remove</button>').join(' &middot; ') : 'Nobody has opted out.') + '</p>' +
    '<div class="tabs"><input type="text" id="mCode" placeholder="person code" style="width:140px"> <button class="btn" id="bOut">Opt out</button></div></div>' +
    '<h3>Recent mails (' + d.recent.length + ')</h3><div class="tblw"><table><thead><tr><th>#</th><th class="l">To</th><th class="l">Subject</th><th>Status</th><th>Tries</th><th class="l">Last error</th><th>Created</th><th>Sent</th></tr></thead><tbody>' + (rows || '<tr><td colspan="8" class="nv">no mail yet</td></tr>') + '</tbody></table></div>';
  const again = async msg => { await adMail(); if (msg) note(msg, true); };
  $('#bScan').onclick = async () => { try { await post('/api/admin/mail/scan', {}); await again('Scan done'); } catch (e) { note(e.message, false); } };
  $('#bTest').onclick = async () => { try { const r = await post('/api/admin/mail/test', { to: $('#mTo').value.trim() }); await again('Test mail queued (' + r.queued + ')'); } catch (e) { note(e.message, false); } };
  $('#bOut').onclick = async () => { try { await post('/api/admin/mail/optout', { code: $('#mCode').value.trim(), optOut: true }); await again('Opted out'); } catch (e) { note(e.message, false); } };
  document.querySelectorAll('[data-in]').forEach(b => { b.onclick = async () => { try { await post('/api/admin/mail/optout', { code: b.dataset.in, optOut: false }); await again('Opted in'); } catch (e) { note(e.message, false); } }; });
}

async function adTeams() {
  const d = await api('/api/admin/teams');
  const cnt = Object.keys(d.counts).map(k => esc(k) + ' ' + d.counts[k]).join(', ') || 'no messages yet';
  const rows = d.people.map(p => '<tr><td class="l">' + esc(p.name) + '</td><td class="l">' + esc(p.email) + '</td><td>' + (p.hasWebhook ? 'set' : '<span class="nv">not set</span>') + '</td><td>' + (p.optOut ? '<b>opted out</b> <button class="btn" data-oi="' + esc(p.code) + '">Opt in</button>' : '<button class="btn" data-oo="' + esc(p.code) + '">Opt out</button>') + '</td><td class="l"><input type="password" autocomplete="off" data-url="' + esc(p.code) + '" placeholder="paste the Teams webhook link" style="width:300px"> <button class="btn" data-save="' + esc(p.code) + '">Save</button>' + (p.hasWebhook ? ' <button class="btn" data-rm="' + esc(p.code) + '">Remove</button> <button class="btn" data-test="' + esc(p.code) + '">Send test</button>' : '') + '</td></tr>').join('');
  const recent = d.recent.map(m => '<tr><td>' + m.id + '</td><td class="l">' + esc(m.to_email) + '</td><td class="l">' + esc(m.title) + '</td><td>' + esc(m.status) + '</td><td>' + m.attempts + '</td><td class="l">' + esc(m.last_error || '') + '</td><td>' + esc(m.created_at || '') + '</td><td>' + esc(m.sent_at || '') + '</td></tr>').join('');
  const testBanner = d.testMode ? '<div class="tgtnote" style="background:#fef3c7;border-color:#f59e0b;color:#92400e"><b>Test mode active:</b> all outgoing Teams notifications are automatically redirected to <code>SKILL_ADMIN_EMAILS</code> only (' + esc((d.testRecipients || []).join(', ') || 'none') + '). No reassignment needed; other users receive nothing.</div>' : '';
  $('#view').innerHTML = '<h2 class="pg">Teams</h2><p class="lead">Mode <b>' + esc(d.mode) + '</b> (set by SKILL_TEAMS: off or agent). The server only queues the messages; <b>tools/teams_agent.csh</b> on a host that can reach Teams posts them. Agent last seen: ' + esc(d.agentSeen || 'never') + '. Messages: ' + cnt + '. A webhook link works like a password: it is stored in the database, never shown again (only set / not set) and handed only to the agent with the token. People without a link get nothing. Teams queues privacy-safe Adaptive Cards for the same workflow and change-request events as E-mail (cycle open, goal confirmation, review, approval, approved, due in 3 days, overdue, change requests) without exposing skill levels, reasons, or comments. The daily digest is <b>' + (d.digest ? 'on' : 'off') + '</b> (SKILL_TEAMS_DIGEST).</p>' + adTabs('teams') + testBanner +
    '<div class="tabs"><button class="btn" id="bTScan">Scan now</button></div>' +
    '<div class="tblw"><table><thead><tr><th class="l">Person</th><th class="l">Email</th><th>Webhook</th><th>Messages</th><th class="l">Set a new link</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
    '<h3>Recent messages (' + d.recent.length + ')</h3><div class="tblw"><table><thead><tr><th>#</th><th class="l">To</th><th class="l">Message</th><th>Status</th><th>Tries</th><th class="l">Last error</th><th>Created</th><th>Sent</th></tr></thead><tbody>' + (recent || '<tr><td colspan="8" class="nv">no messages yet</td></tr>') + '</tbody></table></div>';
  const again = async msg => { await adTeams(); if (msg) note(msg, true); };
  $('#bTScan').onclick = async () => { try { const r = await post('/api/admin/teams/scan', {}); await again('Scan done (' + r.queued + ' queued)'); } catch (e) { note(e.message, false); } };
  document.querySelectorAll('[data-save]').forEach(b => { b.onclick = async () => { const v = document.querySelector('[data-url="' + b.dataset.save + '"]').value.trim(); if (!v) { note('Paste the link first', false); return; } try { await post('/api/admin/teams/hook', { code: b.dataset.save, url: v }); await again('Webhook saved'); } catch (e) { note(e.message, false); } }; });
  document.querySelectorAll('[data-oo]').forEach(b => { b.onclick = async () => { try { await post('/api/admin/teams/optout', { code: b.dataset.oo, optOut: true }); await again('Opted out of Teams messages'); } catch (e) { note(e.message, false); } }; });
  document.querySelectorAll('[data-oi]').forEach(b => { b.onclick = async () => { try { await post('/api/admin/teams/optout', { code: b.dataset.oi, optOut: false }); await again('Opted in'); } catch (e) { note(e.message, false); } }; });
  document.querySelectorAll('[data-rm]').forEach(b => { b.onclick = async () => { try { await post('/api/admin/teams/hook', { code: b.dataset.rm, url: '' }); await again('Webhook removed'); } catch (e) { note(e.message, false); } }; });
  document.querySelectorAll('[data-test]').forEach(b => { b.onclick = async () => { try { await post('/api/admin/teams/test', { code: b.dataset.test }); await again('Test message queued'); } catch (e) { note(e.message, false); } }; });
}

function tgtInherited(allCells, scope, code, defVal) {
  const fallback = defVal != null ? defVal : 3.5;
  const g = (s, c) => (allCells && allCells[s] && allCells[s][c] != null ? allCells[s][c] : null);
  if (scope === 'Department') return code === 'AVG' ? null : (g('Department', 'AVG') != null ? g('Department', 'AVG') : fallback);
  if (scope.startsWith('Dept:')) {
    if (g('Department', code) != null) return g('Department', code);
    if (code !== 'AVG' && g(scope, 'AVG') != null) return g(scope, 'AVG');
    return g('Department', 'AVG') != null ? g('Department', 'AVG') : fallback;
  }
  const dk = scope.lastIndexOf('/') > 0 ? 'Dept:' + scope.slice(0, scope.lastIndexOf('/')) : null;
  if (dk && g(dk, code) != null) return g(dk, code);
  if (g('Department', code) != null) return g('Department', code);
  if (code !== 'AVG') {
    if (g(scope, 'AVG') != null) return g(scope, 'AVG');
    if (dk && g(dk, 'AVG') != null) return g(dk, 'AVG');
  }
  return g('Department', 'AVG') != null ? g('Department', 'AVG') : fallback;
}
function tgtHeader(c) {
  if (c === 'AVG') return '<th class="th-avg" title="Mandatory overall target (1-5). Individual skill targets are optional and default to AVG if left blank.">AVG <span class="th-req-star">*</span><small class="th-sub th-req">mandatory</small></th>';
  return '<th title="Optional skill target (1-5). Leave blank to inherit parent target or AVG.">' + esc(c) + '<small class="th-sub">optional</small></th>';
}
function tgtInput(s, c, v, inh, ro) {
  const isReq = s === 'Department' && c === 'AVG';
  const ph = isReq ? 'required' : c === 'AVG' ? 'inherit (' + inh + ')' : 'opt. (' + inh + ')';
  const title = isReq
    ? 'Mandatory overall AVG target (1-5). Cannot be left blank.'
    : c === 'AVG'
      ? 'Optional override for AVG. Leave blank to inherit ' + inh + ' from parent.'
      : s === 'Department'
        ? 'Optional skill target. Leave blank to use AVG (' + inh + ').'
        : 'Optional skill target. Leave blank to inherit ' + inh + '.';
  return '<td class="' + (c === 'AVG' ? 'td-avg' : '') + '"><input type="number" class="n' + (isReq ? ' req-in' : '') + '" min="1" max="5" step="0.1" data-s="' + esc(s) + '" data-c="' + esc(c) + '" data-o="' + (v == null ? '' : v) + '" value="' + (v == null ? '' : v) + '" placeholder="' + esc(ph) + '" title="' + esc(title) + '"' + (isReq ? ' required' : '') + (ro ? ' disabled' : '') + '></td>';
}
const tgtGuideHtml = isAdmin => '<div class="tgtnote"><b>AVG * (mandatory)</b> sets the overall target (1&ndash;5)' + (isAdmin ? ' &mdash; required on the <i>All departments</i> row and optionally overridden per department or section' : ' &mdash; optionally overridden for your scope') + '. <b>Individual skill columns (optional)</b> &mdash; leave any skill box blank to inherit from the row above or fall back to <b>AVG</b>. The grey watermark inside each empty box shows the exact target that applies.</div>';

async function adTargets() {
  const d = await api('/api/admin/targets'), ro = d.state == null;
  $('#view').innerHTML = '<h2 class="pg">Targets ' + d.year + '</h2><p class="lead">Target average level per scope and skill. Shown next to Final, never changes Final. ' + (ro ? 'This year is not set up, so it is read-only.' : '') + '</p>' + adTabs('targets') +
    tgtGuideHtml(true) +
    '<div class="tabs">' + (ro ? '' : '<button class="btn" id="bSave">Save changes</button><button class="btn" id="bTBulk" title="Set one target on many rows at once, with a preview">Bulk change...</button><button class="btn" id="bCopy">Copy from ' + (d.year - 1) + '</button> ' + pastSel()) + '</div>' +
    '<div class="tblw"><table class="tgt-tbl"><thead><tr><th class="l">Scope</th>' + d.codes.map(tgtHeader).join('') + '</tr></thead><tbody>' +
    scopeSort(d.scopes).map((s, si, sl) => scopeHead(sl, si, d.codes.length + 1) + '<tr><td class="l">' + scopeRowLabel(s) + '</td>' + d.codes.map(c => tgtInput(s, c, d.cells[s][c], tgtInherited(d.cells, s, c, d.default), ro)).join('') + '</tr>').join('') + '</tbody></table></div>';
  if (ro) return;
  $('#bSave').onclick = async () => {
    const cells = [...document.querySelectorAll('input[data-s]')].filter(i => i.value !== i.dataset.o).map(i => ({ scope: i.dataset.s, code: i.dataset.c, value: i.value }));
    if (!cells.length) return note('No changes', true);
    const pa = await pastReason(); if (pa === null) return;
    try { const r = await post('/api/admin/targets/save', Object.assign({ year: d.year, cells }, pa)); await adTargets(); note('Saved ' + r.changed + ' target(s)', true); } catch (e) { note(e.message, false); }
  };
  $('#bTBulk').onclick = async () => {
    const depts = [...new Set(d.scopes.filter(s => s !== 'Department').map(scopeDept))].sort();
    const v = await mDialog({ title: 'Bulk change of targets ' + d.year, text: 'Sets one target on many rows. You see a preview first.', ok: 'Preview', fields: [
      { id: 'code', label: 'Skill', type: 'select', options: [{ v: '*', l: 'All skills and AVG' }].concat(d.codes.map(c => ({ v: c, l: c }))) },
      { id: 'scope', label: 'Rows', type: 'select', options: [{ v: 'all', l: 'All rows' }, { v: 'departments', l: 'Department rows only' }, { v: 'sections', l: 'Section rows only' }].concat(depts.map(x => ({ v: 'dept:' + x, l: 'Department ' + x + ' and its sections' }))) },
      { id: 'value', label: 'Target 1-5 (blank = optional / inherit; All departments AVG is mandatory)', type: 'number' },
      { id: 'yrs', label: 'Also apply to past years: all, none, or a list like 2024,2025', value: 'none' }] });
    if (!v) return;
    const body = { year: d.year, code: v.code, scope: v.scope, value: v.value, years: parseYears(v.yrs), apply: false };
    let pv; try { pv = await post('/api/admin/targets/bulk', body); } catch (e) { return note(e.message, false); }
    if (!pv.changed) return note('Nothing to change (' + pv.cells + ' cells already have that value)', true);
    const rv = await mDialog({ title: 'Apply the bulk change?', text: pv.changed + ' of ' + pv.cells + ' target cells change in ' + d.year + (pv.years.length ? ' and in ' + pv.years.join(', ') : '') + '.', ok: 'Apply', fields: [{ id: 'r', label: 'Reason', type: 'textarea', required: true }],
      submit: x => post('/api/admin/targets/bulk', Object.assign({}, body, { apply: true, reason: x.r })) });
    if (!rv) return;
    await adTargets(); note('Bulk change applied', true);
  };
  $('#bCopy').onclick = async () => {
    if (!(await mConfirm('Copy targets', 'Replace every target of ' + d.year + ' with the targets of ' + (d.year - 1) + '?', 'Replace'))) return;
    try { const r = await post('/api/admin/targets/save', { year: d.year, copyFrom: d.year - 1 }); await adTargets(); note('Copied ' + r.changed + ' cell(s)', true); } catch (e) { note(e.message, false); }
  };
}

async function adScale() {
  const d = await api('/api/admin/scale');
  $('#view').innerHTML = '<h2 class="pg">Level scale</h2><p class="lead">Names and descriptors shown in forms and legends (5 = highest). The scale has exactly five levels.</p>' + adTabs('scale') +
    '<div class="tabs"><button class="btn" id="bSave">Save changes</button> ' + pastSel() + '</div>' +
    '<div class="tblw"><table><thead><tr><th>Level</th><th class="l">Name</th><th class="l">Descriptor</th><th class="l">Evidence example</th><th>Colour</th></tr></thead><tbody>' +
    d.levels.map(l => '<tr data-l="' + l.level + '"><td class="c">' + l.level + '</td><td><input type="text" class="w" data-f="name" maxlength="30" value="' + esc(l.name) + '"></td><td><input type="text" class="w" data-f="descriptor" maxlength="120" value="' + esc(l.descriptor) + '"></td><td><input type="text" class="w" data-f="evidence" maxlength="200" value="' + esc(l.evidence) + '"></td><td><input type="color" data-f="color" value="' + esc(l.color) + '"></td></tr>').join('') + '</tbody></table></div>';
  const defRow = x => { const cur = (x.skill || '') + '|' + (x.subId || ''); const opt = (v, label) => '<option value="' + esc(v) + '"' + (cur === v ? ' selected' : '') + '>' + label + '</option>'; const scope = opt('|', 'All skills') + (d.skills || []).map(c => opt(c + '|', esc(c) + ' (whole skill)') + (d.subs || []).filter(s => s.skill === c).map(s => opt(c + '|' + s.id, esc(c) + ' &rsaquo; ' + esc(s.name))).join('')).join(''); return '<tr data-d="' + (x.id || '') + '"><td><select data-df="level">' + [5, 4, 3, 2, 1].map(n => '<option' + (n === x.level ? ' selected' : '') + '>' + n + '</option>').join('') + '</select></td><td><select data-df="scope">' + scope + '</select></td><td><input type="text" class="w" data-df="title" maxlength="60" value="' + esc(x.title || '') + '"></td><td><input type="text" class="w" style="width:420px" data-df="body" maxlength="600" value="' + esc(x.body || '') + '"></td><td><button class="btn" data-ddel="1">Delete</button></td></tr>'; };
  $('#view').insertAdjacentHTML('beforeend', '<h3 style="margin-top:18px">Extra level definitions</h3><p class="lead">Extra lines for a level, shown to people while they fill the form and in the cell details. Choose "All skills", one skill (for example AI_ML) or one sub-skill of it. Delete a line and save to remove it.</p><div class="tabs"><button class="btn" id="bDefAdd">+ Add line</button><button class="btn pri" id="bDefSave">Save definitions</button></div><div class="tblw"><table><thead><tr><th>Level</th><th class="l">Applies to</th><th class="l">Title</th><th class="l">Definition</th><th></th></tr></thead><tbody id="defBody">' + (d.defs || []).map(defRow).join('') + '</tbody></table></div>');
  $('#bDefAdd').onclick = () => $('#defBody').insertAdjacentHTML('beforeend', defRow({ level: 3, skill: '' }));
  $('#defBody').onclick = ev => { const b = ev.target.closest('[data-ddel]'); if (b) b.closest('tr').remove(); };
  $('#bDefSave').onclick = async () => {
    const defs = [...document.querySelectorAll('#defBody tr')].map(tr => { const g = f => tr.querySelector('[data-df="' + f + '"]').value, sc = g('scope').split('|'); return { id: tr.dataset.d || null, level: Number(g('level')), skill: sc[0], subId: sc[1] || null, title: g('title'), body: g('body') }; });
    try { const r = await post('/api/admin/level-defs/save', { defs }); await loadMeta(); await adScale(); note('Saved ' + r.changed + ' definition change(s)', true); } catch (e) { note(e.message, false); }
  };
  $('#bSave').onclick = async () => {
    const levels = [...document.querySelectorAll('tr[data-l]')].map(tr => { const g = f => tr.querySelector('[data-f="' + f + '"]').value; return { level: Number(tr.dataset.l), name: g('name'), descriptor: g('descriptor'), evidence: g('evidence'), color: g('color') }; });
    const pa = await pastReason(); if (pa === null) return;
    try { const r = await post('/api/admin/scale/save', Object.assign({ levels }, pa)); await loadMeta(); await adScale(); note('Saved ' + r.changed + ' change(s)', true); } catch (e) { note(e.message, false); }
  };
}

const teamTabs = cur => '<div class="tabs"><a class="tab ' + (cur === 'targets' ? 'on' : '') + '" href="#myteam/targets">Targets</a><a class="tab ' + (cur === 'roles' ? 'on' : '') + '" href="#myteam/roles">Roles &amp; assignments</a></div>';

async function pageMyTargets() {
  const d = await api('/api/my-targets');
  const ro = !d.editable, dep = d.department || {}, allCells = Object.assign({}, d.parents || { Department: dep }, d.cells);
  const rows = scopeSort(d.scopes).map((s, si, sl) => scopeHead(sl, si, d.codes.length + 1) + '<tr><td class="l"><b>' + scopeRowLabel(s) + '</b></td>' + d.codes.map(c => tgtInput(s, c, d.cells[s][c], tgtInherited(allCells, s, c, d.default), ro)).join('') + '</tr>').join('');
  const ref = d.scopes.includes('Department') ? '' : '<tr class="nv"><td class="l">Department (set by the department head)</td>' + d.codes.map(c => '<td>' + (dep[c] == null ? '-' : dep[c]) + '</td>').join('') + '</tr>';
  $('#view').innerHTML = '<h2 class="pg">My team &mdash; Targets ' + d.year + '</h2><p class="lead">Target average level for ' + d.scopes.map(x => scopeLabel(x)).join(' and ') + ', per skill. Admin sees and can adjust the same values in Admin &gt; Targets. ' + (ro ? 'This year is closed: ask Admin to change its targets.' : '') + '</p>' +
    teamTabs('targets') +
    tgtGuideHtml(false) +
    '<div class="tabs">' + (ro ? '' : '<button class="btn pri" id="bMtSave">Save targets</button>') + '</div>' +
    '<div class="tblw"><table class="tgt-tbl"><thead><tr><th class="l">Scope</th>' + d.codes.map(tgtHeader).join('') + '</tr></thead><tbody>' + rows + ref + '</tbody></table></div>';
  if (ro) return;
  $('#bMtSave').onclick = async () => {
    const cells = [...document.querySelectorAll('input[data-s]')].filter(i => i.value !== i.dataset.o).map(i => ({ scope: i.dataset.s, code: i.dataset.c, value: i.value }));
    if (!cells.length) return note('No changes', true);
    try { const r = await post('/api/my-targets/save', { year: d.year, cells }); await pageMyTargets(); note('Saved ' + r.changed + ' target(s)', true); } catch (e) { note(e.message, false); }
  };
}

async function pageMyTeam(sub) {
  if (!sub || sub === 'targets') return pageMyTargets();
  const d = await api('/api/my-team');
  const sc = d.scope;
  let sec = 'All';
  let secs = [...new Set(d.people.map(p => p.section))].sort();
  const opts = (list, cur) => { const l = cur && !list.includes(cur) ? list.concat(cur) : list; return '<option value=""></option>' + l.map(e => '<option' + (e === cur ? ' selected' : '') + '>' + esc(e) + '</option>').join(''); };
  const draw = () => {
    const refresh = async msg => { const fresh = await api('/api/my-team'); Object.assign(d, fresh); secs = [...new Set(d.people.map(p => p.section))].sort(); await loadMeta(); draw(); if (msg) note(msg, true); };
    const scopeTxt = sc.section ? 'Section ' + esc(sc.section) + ' (Department ' + esc(sc.department) + ')' : 'Department ' + esc(sc.department);
    const roleBoxes = (cur, attrs, allowOnly) => '<span class="rolebox">' + (allowOnly ? sc.allowedRoles : d.allRoles).map(r => {
      const locked = sc.lockedRoles.includes(r);
      return '<label><input type="checkbox" ' + attrs + ' value="' + r + '"' + (cur.includes(r) ? ' checked' : '') + (locked ? ' disabled title="Only Admin can grant or remove ' + r + '"' : '') + '>' + r + '</label>';
    }).join('') + '</span>';
    const nameIn = p => '<input type="text" maxlength="60" data-mt="' + esc(p.code) + '" data-f="name" value="' + esc(p.name) + '">';
    const emIn = p => '<input type="text" style="width:190px" data-mt="' + esc(p.code) + '" data-f="email" value="' + esc(p.email) + '">';
    const cdIn = p => '<input type="text" maxlength="12" style="width:84px" data-mt="' + esc(p.code) + '" data-f="ecode" value="' + esc(p.code) + '">';
    const secCell = p => sc.isHead ? '<input type="text" maxlength="10" style="width:72px" data-mt="' + esc(p.code) + '" data-f="section" value="' + esc(p.section) + '">' : '<span>' + esc(p.section) + '</span>';
    const rows = d.people.filter(p => sec === 'All' || p.section === sec).sort((a, b) => String(a.section).localeCompare(String(b.section)) || String(a.code).localeCompare(String(b.code)));
    let addHtml = '<div class="tabs"><button class="btn" id="mtAddBtn">' + (S.mtAddOpen ? 'Close form' : '+ Add user') + '</button></div>';
    if (S.mtAddOpen) {
      addHtml += '<div class="card addu"><h3>Add user in ' + scopeTxt + ' <span>sign-in domains: ' + esc(d.domains.map(x => '@' + x).join(', ')) + '</span></h3><div class="frm">' +
        '<label>Email<input id="mtAuE" type="text" placeholder="name@renesas.com"></label><label>Name<input id="mtAuN" type="text"></label>' +
        '<label>Roles' + roleBoxes(['Engineer'], 'data-mtau="1"', true) + '</label>' +
        '<label>Department<input type="text" value="' + esc(sc.department) + '" disabled></label>' +
        '<label>Section' + (sc.isHead ? '<input id="mtAuS" type="text" placeholder="A">' : '<input id="mtAuS" type="text" value="' + esc(sc.section) + '" disabled>') + '</label>' +
        '<label>Experience (yrs)<input id="mtAuX" type="number" min="0" max="60"></label>' +
        '<label>Reviewer (same dept)<select id="mtAuV">' + opts(d.reviewers, '') + '</select></label>' +
        '<label>Approver (same dept)<select id="mtAuA">' + opts(d.approvers, '') + '</select></label>' +
        '<label>&nbsp;<button class="btn pri" id="mtAuGo">Add</button></label></div></div>';
    }
    if (d.inactive.length) {
      addHtml += '<p class="lead">Inactive in your scope (kept for history): ' + d.inactive.slice(0, 30).map(x => esc(x.name) + ' <button class="btn" data-mton="' + esc(x.code) + '">Reactivate</button>').join(' &middot; ') + (d.inactive.length > 30 ? ' ... ' + (d.inactive.length - 30) + ' more' : '') + '</p>';
    }
    const collectRow = p => {
      const code = p.code, q = f => document.querySelector('[data-mt="' + code + '"][data-f="' + f + '"]'), g = f => (q(f) ? q(f).value : '');
      const body = {
        code, name: g('name'), email: g('email'), newCode: g('ecode'),
        roles: [...document.querySelectorAll('input[data-mt="' + code + '"][data-f="roles"]:checked')].map(i => i.value),
        section: sc.isHead ? g('section') : sc.section,
        department: sc.department,
        reviewerEmail: g('reviewer'), approverEmail: g('approver'), backupEmail: g('backup'), expYears: g('exp'),
      };
      const changed = body.roles.slice().sort().join() !== (p.roles || [p.role]).slice().sort().join() ||
        body.name.trim() !== p.name ||
        body.section.trim().toUpperCase() !== String(p.section).toUpperCase() ||
        body.email.trim().toLowerCase() !== String(p.email).toLowerCase() ||
        body.newCode.trim().toUpperCase() !== p.code ||
        body.reviewerEmail !== (p.reviewer || '') ||
        body.approverEmail !== (p.approver || '') ||
        body.backupEmail !== (p.backup || '') ||
        String(body.expYears) !== String(p.exp == null ? '' : p.exp);
      return { body, changed };
    };
    const secFilter = sc.isHead && secs.length > 1 ? '<label>Section <select id="mtSecF"><option>All</option>' + secs.map(s => '<option' + (s === sec ? ' selected' : '') + '>' + esc(s) + '</option>').join('') + '</select></label>' : '';
    $('#view').innerHTML = '<h2 class="pg">My team &mdash; Roles &amp; assignments</h2>' +
      '<p class="lead">Managing <b>' + scopeTxt + '</b>. Reviewers and approvers must belong to <b>' + esc(sc.department) + '</b> (cross-department review is not allowed). Editable roles: <b>' + esc(sc.allowedRoles.join(', ')) + '</b>. Any role, section, email, code, or assignment change requires a reason and is audited.</p>' +
      teamTabs('roles') + addHtml +
      '<div class="flt">' + secFilter + '<span>' + rows.length + ' people</span> <button class="btn pri" id="mtSaveAll">Save all changes</button></div>' +
      '<div class="tblw"><table><thead><tr><th class="l">User</th><th class="l">Email</th><th>Code</th><th>Role</th><th>Sec.</th><th>Exp (yrs)</th><th class="l">Reviewer</th><th class="l">Approver</th><th class="l">Backup approver</th><th></th></tr></thead><tbody>' +
      rows.map(p => '<tr><td class="l ' + (p.problem ? 'bad' : '') + '">' + nameIn(p) + (p.problem ? ' <small>(needs reviewer and approver)</small>' : '') + '</td>' +
        '<td>' + emIn(p) + '</td><td>' + cdIn(p) + '</td><td>' + roleBoxes(p.roles || [p.role], 'data-mt="' + esc(p.code) + '" data-f="roles"', false) + '</td><td>' + secCell(p) + '</td>' +
        '<td><input type="number" class="n" min="0" max="60" data-mt="' + esc(p.code) + '" data-f="exp" value="' + (p.exp == null ? '' : p.exp) + '"></td>' +
        '<td><select data-mt="' + esc(p.code) + '" data-f="reviewer">' + opts(d.reviewers, p.reviewer) + '</select></td>' +
        '<td><select data-mt="' + esc(p.code) + '" data-f="approver">' + opts(d.approvers, p.approver) + '</select></td>' +
        '<td><select data-mt="' + esc(p.code) + '" data-f="backup">' + opts(d.approvers, p.backup) + '</select></td>' +
        '<td><button class="btn" data-mtsv="' + esc(p.code) + '">Save</button>' + (p.isSelf ? '' : ' <button class="btn" data-mtoff="' + esc(p.code) + '">Deactivate</button>') + '</td></tr>').join('') +
      '</tbody></table></div>';
    if ($('#mtSecF')) $('#mtSecF').onchange = ev => { sec = ev.target.value; draw(); };
    $('#mtAddBtn').onclick = () => { S.mtAddOpen = !S.mtAddOpen; draw(); };
    if ($('#mtAuGo')) $('#mtAuGo').onclick = async () => {
      const g = id => ($('#' + id) ? $('#' + id).value.trim() : ''), nm = g('mtAuN');
      try {
        const r = await post('/api/my-team/add', { email: g('mtAuE'), name: nm, roles: [...document.querySelectorAll('input[data-mtau]:checked')].map(i => i.value), department: sc.department, section: sc.isHead ? g('mtAuS') : sc.section, expYears: g('mtAuX'), reviewerEmail: g('mtAuV'), approverEmail: g('mtAuA') });
        S.mtAddOpen = false;
        await refresh('Added ' + nm + ' (code ' + r.code + ')' + (r.warning ? '. ' + r.warning : ''));
      } catch (e) { note(e.message, false); }
    };
    document.querySelectorAll('[data-mtoff],[data-mton]').forEach(b => {
      b.onclick = async () => {
        const on = b.dataset.mton !== undefined, code = b.dataset.mton || b.dataset.mtoff;
        if (!on && !(await mConfirm('Deactivate ' + code, 'They can no longer sign in and disappear from the dashboards; history is kept.', 'Deactivate'))) return;
        try { await post('/api/my-team/active', { code, active: on }); await refresh((on ? 'Reactivated ' : 'Deactivated ') + code); } catch (e) { note(e.message, false); }
      };
    });
    document.querySelectorAll('[data-mtsv]').forEach(b => {
      b.onclick = async () => {
        const code = b.dataset.mtsv, p = d.people.find(x => x.code === code);
        const { body } = collectRow(p);
        if (!body.roles.length) return note('Tick at least one role', false);
        const needReason = body.roles.slice().sort().join() !== (p.roles || [p.role]).slice().sort().join() || body.section.trim().toUpperCase() !== String(p.section).toUpperCase() || body.email.trim().toLowerCase() !== String(p.email).toLowerCase() || body.newCode.trim().toUpperCase() !== p.code || body.reviewerEmail !== (p.reviewer || '') || body.approverEmail !== (p.approver || '') || body.backupEmail !== (p.backup || '');
        if (needReason) {
          const rv = await mDialog({ title: 'Save changes for ' + p.name, text: 'Reason is required for role, section, email, code, or assignment changes.', ok: 'Save', fields: [{ id: 'r', label: 'Reason', type: 'textarea', required: true }] });
          if (!rv) return; body.reason = rv.r;
        }
        const send = force => post('/api/my-team/save', Object.assign({}, body, { force }));
        try {
          let r;
          try { r = await send(false); }
          catch (e) {
            if (!/already has a manager|is still the|cannot change your own/.test(e.message)) throw e;
            if (!(await mConfirm('Confirm this change', e.message + '\nApply anyway?', 'Apply anyway'))) return;
            r = await send(true);
          }
          if (M && M.authMode === 'email' && String(p.email).toLowerCase() === String(M.me.email || '').toLowerCase() && body.email.trim()) { S.as = body.email.trim().toLowerCase(); localStorage.setItem('sd_as', S.as); }
          await refresh(r.changed ? 'Saved ' + r.changed + ' change(s) for ' + p.name + (r.warning ? '. ' + r.warning : '') : 'No changes');
        } catch (e) { note(e.message, false); }
      };
    });
    $('#mtSaveAll').onclick = async () => {
      const items = [], names = [];
      for (const p of rows) {
        const { body, changed } = collectRow(p);
        if (!body.roles.length) return note('Tick at least one role for ' + p.name, false);
        if (changed) { items.push(body); names.push(p.name); }
      }
      if (!items.length) return note('No changes to save', true);
      const rv = await mDialog({ title: 'Save ' + items.length + ' changed people', text: names.slice(0, 15).join(', ') + (names.length > 15 ? ' ... (' + (names.length - 15) + ' more)' : ''), ok: 'Save all', fields: [{ id: 'r', label: 'Reason (one for all rows)', type: 'textarea', required: true }] });
      if (!rv) return;
      const send = force => post('/api/my-team/save-bulk', { items, reason: rv.r, force });
      try {
        let r;
        try { r = await send(false); }
        catch (e) {
          if (!/already has a manager|is still the|cannot change your own/.test(e.message)) throw e;
          if (!(await mConfirm('Confirm these changes', e.message + '\nNothing was saved. Apply all changes anyway?', 'Apply anyway'))) return;
          r = await send(true);
        }
        await refresh('Saved ' + r.saved + ' of ' + items.length + ' people' + (r.warning ? '. ' + r.warning : ''));
      } catch (e) { note(e.message, false); }
    };
  };
  draw();
}

async function adPast() {
  const d = await api('/api/admin/past-people' + (S.pastYear ? '?py=' + encodeURIComponent(S.pastYear) : ''));
  S.pastYear = d.year;
  const inp = (p, f, v, w) => '<input type="text" style="width:' + w + 'px" data-pp="' + esc(p.code) + '" data-f="' + f + '" value="' + esc(v || '') + '">';
  const rolesel = p => '<span class="rolebox">' + d.roles.map(r => '<label><input type="checkbox" data-pp="' + esc(p.code) + '" data-f="roles" value="' + r + '"' + ((p.roles || [p.role]).includes(r) ? ' checked' : '') + '>' + r + '</label>').join('') + '</span>';
  $('#view').innerHTML = '<h2 class="pg">Past years</h2><p class="lead">The people records a closed year stores (name, department, section, role, manager, reviewer, approver, backup). Edit one person here, or rename a department for the current people and any past years. A reason is required and every change is audited. Levels, L&amp;D and experience of a past year are edited in the Engineers list (click a cell, Edit directly). You can also tick &quot;Also apply to past years&quot; when saving people in Roles &amp; assignments.</p>' + adTabs('past') +
    (d.year == null ? '<p class="lead">There is no closed year yet. Add one in Cycles &amp; deadlines.</p>' :
    '<div class="flt"><label>Year <select id="pyY">' + d.years.map(y => '<option' + (y === d.year ? ' selected' : '') + '>' + y + '</option>').join('') + '</select></label><span>' + d.people.length + ' people stored</span> <button class="btn pri" id="bRen">Rename a department...</button></div>' +
    '<div class="tblw"><table><thead><tr><th class="l">Name</th><th class="l">Email</th><th>Code</th><th>Dept</th><th>Sec.</th><th>Role</th><th class="l">Manager</th><th class="l">Reviewer</th><th class="l">Approver</th><th class="l">Backup</th><th></th></tr></thead><tbody>' +
    d.people.map(p => '<tr><td class="l">' + inp(p, 'name', p.name, 150) + '</td><td class="l">' + esc(p.email) + '</td><td>' + esc(p.code) + '</td><td>' + inp(p, 'department', p.department, 90) + '</td><td>' + inp(p, 'section', p.section, 66) + '</td><td>' + rolesel(p) + '</td><td class="l">' + inp(p, 'managerEmail', p.manager, 170) + '</td><td class="l">' + inp(p, 'reviewerEmail', p.reviewer, 170) + '</td><td class="l">' + inp(p, 'approverEmail', p.approver, 170) + '</td><td class="l">' + inp(p, 'backupEmail', p.backup, 170) + '</td><td><button class="btn" data-ps="' + esc(p.code) + '">Save</button></td></tr>').join('') + '</tbody></table></div>');
  if (d.year == null) return;
  $('#pyY').onchange = ev => { S.pastYear = Number(ev.target.value); adPast(); };
  document.querySelectorAll('[data-ps]').forEach(b => { b.onclick = async () => {
    const code = b.dataset.ps, g = f => { const el = document.querySelector('[data-pp="' + code + '"][data-f="' + f + '"]'); return el ? el.value : ''; };
    const body = { year: d.year, code, name: g('name'), department: g('department'), section: g('section'), roles: [...document.querySelectorAll('input[data-pp="' + code + '"][data-f="roles"]:checked')].map(i => i.value), managerEmail: g('managerEmail'), reviewerEmail: g('reviewerEmail'), approverEmail: g('approverEmail'), backupEmail: g('backupEmail') };
    if (!body.roles.length) return note('Tick at least one role', false);
    const rv = await mDialog({ title: 'Edit ' + code + ' in ' + d.year, text: 'Saved into the record that ' + d.year + ' stores for this person. Audited.', ok: 'Save', fields: [{ id: 'r', label: 'Reason', type: 'textarea', required: true }] });
    if (!rv) return; body.reason = rv.r;
    try { const r = await post('/api/admin/past-people/save', body); await adPast(); note(r.changed ? 'Saved ' + r.changed + ' change(s) for ' + code + ' in ' + d.year : 'No changes', true); } catch (e) { note(e.message, false); } }; });
  $('#bRen').onclick = async () => {
    const opts = [['curall', 'Current people and ALL past years'], ['cur', 'Current people only'], ['cury', 'Current people and ' + d.year], ['all', 'ALL past years only'], ['y', d.year + ' only']].map(x => ({ v: x[0], l: x[1] }));
    const v = await mDialog({ title: 'Rename a department', text: 'Renames the department in the people records you choose. Targets of that department follow the new name. Refused when it would give a section two Approvers.', ok: 'Rename', fields: [{ id: 'from', label: 'Old name', type: 'select', options: d.departments.map(x => ({ v: x, l: x })) }, { id: 'to', label: 'New name', required: true }, { id: 'sc', label: 'Apply to', type: 'select', options: opts }, { id: 'reason', label: 'Reason', type: 'textarea', required: true }] });
    if (!v) return;
    const body = { from: v.from, to: v.to, reason: v.reason, current: v.sc.startsWith('cur'), years: v.sc === 'curall' || v.sc === 'all' ? 'all' : v.sc === 'cury' || v.sc === 'y' ? [d.year] : 'none' };
    try { const r = await post('/api/admin/departments/rename', body); await loadMeta(); await adPast(); note('Renamed: ' + r.people + ' current people, ' + r.pastRows + ' past rows, ' + r.targets + ' targets', true); } catch (e) { note(e.message, false); }
  };
}
async function adPlanning() {
  const d = await api('/api/planning/capacity');
  const HINTS = {
    1: 'Ramp-up / training — needs frequent coaching',
    2: 'Guided — executes with periodic senior review',
    3: 'Baseline independent engineer (1.00x standard)',
    4: 'Expert — fast delivery, mentors juniors',
    5: 'Tech lead / architect — multiplies team output',
  };
  const DEFS = [
    { level: 1, mult: 0.35, mentor_need: 0.25, mentor_cap: 0 },
    { level: 2, mult: 0.65, mentor_need: 0.15, mentor_cap: 0 },
    { level: 3, mult: 1.00, mentor_need: 0.00, mentor_cap: 0 },
    { level: 4, mult: 1.25, mentor_need: 0.00, mentor_cap: 2 },
    { level: 5, mult: 1.40, mentor_need: 0.00, mentor_cap: 3 },
  ];
  const scaleName = lv => { const s = (M && M.scale || []).find(x => x.level === lv); return s ? s.name : 'Level ' + lv; };
  const rows = d.multipliers.slice().sort((a, b) => a.level - b.level).map(m =>
    '<tr>' +
      '<td><span class="ldm-badge l' + m.level + '">L' + m.level + '</span></td>' +
      '<td class="l"><b>' + esc(scaleName(m.level)) + '</b></td>' +
      '<td><input type="number" class="n" step="0.05" min="0.05" max="5" data-adm-m="' + m.level + '" value="' + m.mult.toFixed(2) + '"></td>' +
      '<td><input type="number" class="n" step="0.05" min="0" max="2" data-adm-mn="' + m.level + '" value="' + m.mentor_need.toFixed(2) + '"></td>' +
      '<td><input type="number" class="n" step="1" min="0" max="20" data-adm-mc="' + m.level + '" value="' + m.mentor_cap + '"></td>' +
      '<td class="l nv">' + esc(HINTS[m.level] || '') + '</td>' +
    '</tr>'
  ).join('');
  $('#view').innerHTML =
    '<h2 class="pg">Planning multipliers</h2>' +
    '<p class="lead">Configure skill productivity multipliers and mentoring parameters used by <b>Resource Planning</b> (Capacity &amp; Risk, Project Estimator, and Supply vs. Demand). Changes take effect immediately and are audited.</p>' +
    adTabs('planning') +
    '<div class="card">' +
      '<h3>Productivity &amp; Mentoring Table <span>(L3 = 1.00x baseline)</span></h3>' +
      '<div class="tblw" style="margin-top:8px"><table><thead><tr><th>Level</th><th class="l">Name</th><th>Speed multiplier (x)</th><th>Mentor need (EM/mo)</th><th>Mentor cap (juniors)</th><th class="l">Typical role</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
      '<div id="adPlPrev" class="pl-prevbox"></div>' +
      '<div class="tabs" style="margin-top:12px">' +
        '<button class="btn pri" id="adPlSave">Save multipliers</button>' +
        '<button class="btn" id="adPlReset">Reset to defaults</button>' +
        '<a class="btn" href="#planning/capacity">Open Planning &rarr;</a>' +
      '</div>' +
    '</div>';

  const readRows = () => [1, 2, 3, 4, 5].map(lv => ({
    level: lv,
    mult: Number(document.querySelector('[data-adm-m="' + lv + '"]').value),
    mentor_need: Number(document.querySelector('[data-adm-mn="' + lv + '"]').value),
    mentor_cap: Number(document.querySelector('[data-adm-mc="' + lv + '"]').value),
  }));
  const renderPrev = () => {
    const list = readRows();
    const byLv = Object.fromEntries(list.map(x => [x.level, x]));
    const raw = (byLv[4].mult || 0) + (byLv[3].mult || 0) + (byLv[2].mult || 0);
    const over = (1 > (byLv[4].mentor_cap || 0)) ? (byLv[2].mentor_need || 0) : ((byLv[2].mentor_need || 0) * 0.5);
    const eff = Math.max(0.05, raw - over);
    const est = 6 / eff;
    $('#adPlPrev').innerHTML = '<b>Live preview (example: 1&times;L4 + 1&times;L3 + 1&times;L2 at 100% on a 6 EM task):</b> ' +
      'Raw speed <code>' + raw.toFixed(2) + ' EM/mo</code> &minus; mentor overhead <code>' + over.toFixed(2) + '</code> = net <b>' + eff.toFixed(2) + ' EM/mo</b> &rarr; estimated finish <b>' + est.toFixed(1) + ' months</b>.';
  };
  document.querySelectorAll('[data-adm-m],[data-adm-mn],[data-adm-mc]').forEach(el => { el.oninput = renderPrev; });
  renderPrev();

  $('#adPlReset').onclick = () => {
    DEFS.forEach(m => {
      document.querySelector('[data-adm-m="' + m.level + '"]').value = m.mult.toFixed(2);
      document.querySelector('[data-adm-mn="' + m.level + '"]').value = m.mentor_need.toFixed(2);
      document.querySelector('[data-adm-mc="' + m.level + '"]').value = String(m.mentor_cap);
    });
    renderPrev();
    note('Loaded default values — click Save multipliers to apply.', true);
  };
  $('#adPlSave').onclick = async () => {
    try {
      await post('/api/planning/multipliers', { multipliers: readRows() });
      note('Saved planning multipliers.', true);
      await adPlanning();
    } catch (e) { note(e.message, false); }
  };
}

window.SDX = Object.assign(window.SDX || {}, { admin: pageAdmin, myteam: pageMyTeam, mytargets: () => pageMyTeam('targets') });