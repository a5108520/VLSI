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
  r = await get('/api/skills?section=A', 'head.dept@example.com'); check('skills table filtered by section A', r.s === 200 && r.j.skills.length === 6 && r.j.skills.every(k => k.sections.length === 1 && k.sections[0].section === 'A'), r.j && r.j.skills && r.j.skills[0].sections);
  r = await get('/api/skills?section=A&manager=manager.b@example.com', 'head.dept@example.com'); check('section A with manager B returns no engineers', r.s === 200 && r.j.skills.every(k => k.n === 0), r.j);
  r = await get('/api/skills?manager=manager.b@example.com', 'guest'); check('manager filter is ignored for guests', r.s === 200 && r.j.skills.every(k => k.sections.length === 3), r.j);
  r = await get('/api/meta', 'boot.admin@renesas.com'); check('bootstrap admin email signs in as Admin', r.s === 200 && r.j.me.role === 'Admin', r);
  r = await get('/api/admin/overview', 'boot.admin@renesas.com'); check('bootstrap admin can open the admin api', r.s === 200, r);
  r = await get('/api/meta', 'other.person@renesas.com'); check('other unlisted renesas email is still rejected', r.s === 401, r);
  r = await get('/api/version'); check('version endpoint needs no sign-in and returns a string', r.s === 200 && typeof r.j.v === 'string' && r.j.v.length > 0, r);
  r = await get('/api/home', 'head.dept@example.com'); check('home has the approved sparkline and +pts vs 7 days', r.s === 200 && Array.isArray(r.j.spark) && r.j.spark.length >= 2 && r.j.spark[r.j.spark.length - 1].n === r.j.kpi.approved && typeof r.j.ptsWeek === 'number' && r.j.ptsWeek > 0, r.j && { spark: r.j.spark, ptsWeek: r.j.ptsWeek });
  r = await get('/api/home', 'head.dept@example.com'); check('home compares with last year: +pts vs same day and a dashed previous-year series', r.s === 200 && r.j.prevYear === 2025 && typeof r.j.ptsYoY === 'number' && r.j.spark.every(x => typeof x.pp === 'number' && typeof x.pct === 'number'), r.j && { prevYear: r.j.prevYear, ptsYoY: r.j.ptsYoY, last: r.j.spark && r.j.spark[r.j.spark.length - 1] });
  r = await get('/api/history/A01', 'head.dept@example.com'); check('history carries L&D plan/actual per skill and year', r.s === 200 && r.j.skills.every(s => Array.isArray(s.ld) && s.ld.length === r.j.years.length) && r.j.skills.some(s => s.ld[s.ld.length - 1] && s.ld[s.ld.length - 1].plan), r.j && r.j.skills && r.j.skills[0]);
  r = await get('/api/home', 'head.dept@example.com');
  const wfKeys = ['Draft', 'GoalsReview', 'GoalsSet', 'SelfEvaluated', 'Reviewed', 'Approved'];
  check('home returns cycle, stageMeta (6 states), pendingCR, and null myStage for dept head',
    r.s === 200 && r.j.cycle && r.j.cycle.state === 'Open' && wfKeys.every(k => r.j.stageMeta && r.j.stageMeta[k] && typeof r.j.stageMeta[k].count === 'number') && typeof r.j.pendingCR === 'number' && r.j.myStage === null,
    r.j && { cycle: r.j.cycle, stageMeta: r.j.stageMeta, pendingCR: r.j.pendingCR, myStage: r.j.myStage });
  r = await get('/api/home', 'eng.a01@example.com');
  check('home returns myStage for signed-in engineer', r.s === 200 && r.j.myStage && r.j.myStage.code === 'A01' && r.j.myStage.status === 'Approved', r.j && r.j.myStage);
  // ---- static ETag / 304 and gzip compression
  const http = require('node:http');
  const rawGet = (p, hdrs = {}) => new Promise((resolve, reject) => {
    const req = http.get(base + p, { headers: hdrs }, res => {
      const chunks = []; res.on('data', c => chunks.push(c));
      res.on('end', () => resolve({ s: res.statusCode, h: res.headers, len: Buffer.concat(chunks).length }));
    });
    req.on('error', reject);
  });
  const st1 = await rawGet('/style.css', { 'Accept-Encoding': 'gzip' });
  check('static asset returns 200, ETag, and gzip encoding', st1.s === 200 && !!st1.h.etag && st1.h['content-encoding'] === 'gzip' && st1.len > 0, { s: st1.s, h: st1.h, len: st1.len });
  const st2 = await rawGet('/style.css', { 'If-None-Match': st1.h.etag, 'Accept-Encoding': 'gzip' });
  check('static asset returns 304 Not Modified on matching ETag', st2.s === 304, { s: st2.s });
  const gzApi = await rawGet('/api/heatmap?as=head.dept%40example.com&year=2026', { 'Accept-Encoding': 'gzip' });
  check('large JSON API returns gzipped response', gzApi.s === 200 && gzApi.h['content-encoding'] === 'gzip' && gzApi.len < 20000, { s: gzApi.s, enc: gzApi.h['content-encoding'], len: gzApi.len });
  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => console.log('TEST CRASH', e));