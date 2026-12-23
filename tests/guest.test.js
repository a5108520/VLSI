const base = process.argv[2]; let pass = 0, fail = 0;
const get = async (p, as) => { const r = await fetch(base + p + (p.includes('?') ? '&' : '?') + 'year=2026' + (as === undefined ? '' : '&as=' + encodeURIComponent(as))); let j = null; try { j = await r.json(); } catch (e) {} return { s: r.status, j }; };
const post = async (p, as) => { const r = await fetch(base + p + '?year=2026' + (as === undefined ? '' : '&as=' + encodeURIComponent(as)), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); let j = null; try { j = await r.json(); } catch (e) {} return { s: r.status, j }; };
const check = (n, c, x) => { if (c) { pass++; console.log('PASS', n); } else { fail++; console.log('FAIL', n, JSON.stringify(x)); } };
(async () => {
  let r = await get('/api/meta');
  check('no identity = guest', r.s === 200 && r.j.me.role === 'Guest' && r.j.me.name === 'Guest', r);
  check('guest meta has no user list and no manager emails', r.j.users === undefined && r.j.managers.length === 0, r.j.managers);
  r = await get('/api/meta', 'GUEST'); check('as=GUEST (any case) = guest', r.j.me.role === 'Guest', r.j && r.j.me);
  r = await get('/api/home'); check('guest sees the home summary (48 engineers, 20 approved)', r.s === 200 && r.j.kpi.engineers === 48 && r.j.kpi.approved === 20, r.j && r.j.kpi);
  r = await get('/api/sections'); check('guest sections table works, manager emails hidden', r.s === 200 && r.j.sections.length === 3 && r.j.sections.every(x => x.manager === null) && r.j.total.manager === null, r.j);
  r = await get('/api/skills'); check('guest skill table works', r.s === 200 && r.j.skills.length === 6, r.s);
  for (const p of ['/api/engineers', '/api/heatmap', '/api/engineer/A01', '/api/history/A01', '/api/form/A01', '/api/change-requests', '/api/audit', '/api/admin/overview']) { r = await get(p); check('guest blocked from ' + p + ' -> 403', r.s === 403, r); }
  r = await post('/api/change-requests'); check('guest cannot POST -> 403', r.s === 403, r);
  r = await post('/api/form/A18/submit'); check('guest cannot submit a form -> 403', r.s === 403, r);
  r = await get('/api/meta', 'nobody@example.com'); check('unknown email in an allowed domain -> 401', r.s === 401 && /not in the department list/.test(r.j.error), r);
  r = await get('/api/engineers', 'nobody@example.com'); check('unknown email cannot read data -> 401', r.s === 401, r);
  r = await get('/api/meta', ' Eng.A01@Example.com '); check('email is trimmed and case-insensitive', r.s === 200 && r.j.me.role === 'Engineer', r);
  r = await get('/api/engineers', 'eng.a01@example.com'); check('engineer sees only own row', r.s === 200 && r.j.engineers.length === 1, r.j && r.j.engineers.length);
  r = await get('/api/engineers', 'head.dept@example.com'); check('dept head sees all 48', r.s === 200 && r.j.engineers.length === 48, r.j && r.j.engineers.length);
  r = await get('/api/admin/overview', 'admin.1@example.com'); check('admin api still works for Admin', r.s === 200, r);
    r = await get('/api/meta', 'someone@gmail.com'); check('non-company email -> 401 with a reason', r.s === 401 && /only @/.test(r.j.error), r);
  r = await get('/api/engineers', 'someone@gmail.com'); check('non-company email cannot read engineer data -> 401', r.s === 401, r);
  r = await get('/api/meta', 'eng.a01@gmail.com'); check('right name, wrong domain -> 401', r.s === 401, r);
  r = await get('/api/meta', 'new.person@example.com'); check('allowed domain but not in the list -> 401', r.s === 401 && /not in the department list/.test(r.j.error), r);
  r = await get('/api/meta', 'eng.a01@example.com'); check('listed email of an allowed domain signs in', r.j.me.role === 'Engineer', r.j && r.j.me);
  r = await get('/api/home'); check('home sections carry per-skill averages and level counts', r.j.sections.length === 3 && r.j.sections.every(s => s.levels.length === 5 && Object.keys(s.skills).length === 6 && s.levels.reduce((x, y) => x + y, 0) === s.approved), r.j.sections);
  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => console.log('TEST CRASH', e));