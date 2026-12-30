'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { DatabaseSync } = require('node:sqlite');

const base = process.argv[2];
let pass = 0, fail = 0;
const check = (n, c, x) => { if (c) { pass++; console.log('PASS', n); } else { fail++; console.log('FAIL', n, JSON.stringify(x)); } };

async function req(method, p, { cookie, body, qs } = {}) {
  const sep = p.includes('?') ? '&' : '?';
  const url = base + p + sep + 'year=2026' + (qs ? '&' + qs : '');
  const headers = {};
  if (cookie) headers.Cookie = cookie;
  if (method === 'POST') headers['Content-Type'] = 'application/json';
  const r = await fetch(url, {
    method,
    headers,
    body: method === 'POST' ? JSON.stringify(body || {}) : undefined,
  });
  let j = null;
  try { j = await r.json(); } catch (_) {}
  const setCookie = r.headers.get('set-cookie') || '';
  const cookiePair = setCookie ? setCookie.split(';')[0] : '';
  return { s: r.status, j, setCookie, cookiePair };
}
const get = (p, opts) => req('GET', p, opts);
const post = (p, body, opts) => req('POST', p, { ...(opts || {}), body });

(async () => {
  // 1. Guest & ?as= spoofing blocked
  let r = await get('/api/meta');
  check('unauthenticated /api/meta = Guest in password mode (7d)',
    r.s === 200 && r.j.me.role === 'Guest' && r.j.authMode === 'password' && r.j.sessionDays === 7, r);

  r = await get('/api/home');
  check('guest can view /api/home', r.s === 200 && r.j.kpi.engineers === 48, r.s);

  r = await get('/api/engineers');
  check('guest blocked from /api/engineers -> 403', r.s === 403, r);

  r = await get('/api/meta', { qs: 'as=admin.1@example.com' });
  check('?as=admin.1@example.com spoof blocked -> 401', r.s === 401, r);

  r = await get('/api/meta', { qs: 'as=boot.admin@renesas.com' });
  check('?as=boot.admin@renesas.com spoof blocked -> 401', r.s === 401, r);

  r = await get('/api/meta', { qs: 'as=guest' });
  check('?as=guest still allowed as guest', r.s === 200 && r.j.me.role === 'Guest', r);

  // 2. First-time password setup (employee + bootstrap admin)
  r = await post('/api/auth/check', { email: 'nobody@gmail.com' });
  check('check rejects wrong domain -> 401', r.s === 401, r);

  r = await post('/api/auth/check', { email: 'nobody@example.com' });
  check('check rejects unlisted email -> 401', r.s === 401, r);

  r = await post('/api/auth/check', { email: ' Eng.A01@Example.com ' });
  check('check for new employee returns setup', r.s === 200 && r.j.status === 'setup' && r.j.email === 'eng.a01@example.com', r);

  r = await post('/api/auth/check', { email: 'boot.admin@renesas.com' });
  check('check for bootstrap admin returns setup', r.s === 200 && r.j.status === 'setup' && r.j.email === 'boot.admin@renesas.com', r);

  r = await post('/api/auth/setup', { email: 'eng.a01@example.com', password: 'short' });
  check('setup rejects short password -> 400', r.s === 400, r);

  r = await post('/api/auth/setup', { email: 'eng.a01@example.com', password: '   ' });
  check('setup rejects whitespace password -> 400', r.s === 400, r);

  r = await post('/api/auth/setup', { email: 'eng.a01@example.com', password: 'Password123!' });
  const engCookie = r.cookiePair;
  check('setup succeeds and sets HttpOnly SameSite=Lax Max-Age=604800 cookie (no Secure on HTTP)',
    r.s === 200 && r.j.ok === true &&
    /^sd_session=/.test(r.setCookie) &&
    /HttpOnly/i.test(r.setCookie) &&
    /SameSite=Lax/i.test(r.setCookie) &&
    /Max-Age=604800/i.test(r.setCookie) &&
    !/;\s*Secure/i.test(r.setCookie), r);

  r = await post('/api/auth/setup', { email: 'eng.a01@example.com', password: 'AnotherPassword1!' });
  check('setup cannot overwrite existing password -> 409', r.s === 409, r);

  r = await get('/api/meta', { cookie: engCookie });
  check('authenticated /api/meta returns engineer', r.s === 200 && r.j.me.email === 'eng.a01@example.com' && r.j.me.mustChange === false, r);

  r = await get('/api/engineers', { cookie: engCookie });
  check('authenticated engineer sees own row', r.s === 200 && r.j.engineers.length === 1, r);

  r = await get('/api/meta', { cookie: engCookie, qs: 'as=head.dept@example.com' });
  check('?as= spoof blocked even with valid session cookie -> 401', r.s === 401, r);

  // 3. Login, lockout (5 failures -> 15 min), and logout
  r = await post('/api/auth/check', { email: 'eng.a01@example.com' });
  check('check after setup returns password', r.s === 200 && r.j.status === 'password', r);

  for (let i = 1; i <= 4; i++) {
    r = await post('/api/auth/login', { email: 'eng.a01@example.com', password: 'wrong-' + i });
    check('wrong password attempt ' + i + ' -> 401', r.s === 401 && new RegExp((5 - i) + ' attempt').test(r.j.error), r);
  }
  r = await post('/api/auth/login', { email: 'eng.a01@example.com', password: 'wrong-5' });
  check('5th wrong password locks account -> 429', r.s === 429, r);

  r = await post('/api/auth/check', { email: 'eng.a01@example.com' });
  check('check while locked -> 429', r.s === 429, r);

  r = await post('/api/auth/login', { email: 'eng.a01@example.com', password: 'Password123!' });
  check('correct password rejected while locked -> 429', r.s === 429, r);

  r = await post('/api/auth/logout', {}, { cookie: engCookie });
  check('logout clears cookie (Max-Age=0)', r.s === 200 && /Max-Age=0/i.test(r.setCookie), r);

  r = await get('/api/engineers', { cookie: engCookie });
  check('logged-out cookie invalidated server-side -> 403', r.s === 403, r);

  // 4. Bootstrap Admin setup, Admin reset (temp + unlock + forced change)
  r = await post('/api/auth/setup', { email: 'boot.admin@renesas.com', password: 'AdminPassword1!' });
  const adminCookie = r.cookiePair;
  check('bootstrap admin sets initial password', r.s === 200 && /^sd_session=/.test(adminCookie), r);

  r = await get('/api/admin/people', { cookie: adminCookie });
  const a01 = r.j && r.j.people.find(p => p.code === 'A01');
  check('admin people reports authMode=password and A01 locked', r.s === 200 && r.j.authMode === 'password' && a01 && a01.pwStatus === 'locked', { s: r.s, a01 });

  r = await post('/api/admin/people/reset-password', { code: 'A01', mode: 'temp', tempPassword: 'TempPassword1!' }, { cookie: engCookie });
  check('non-admin cannot reset password -> 403 (or 401/403)', r.s === 403, r);

  // Also test regular engineer with active session cannot call reset-password
  r = await post('/api/auth/setup', { email: 'eng.a02@example.com', password: 'Eng2Password1!' });
  const eng2Cookie = r.cookiePair;
  r = await post('/api/admin/people/reset-password', { code: 'A01', mode: 'temp', tempPassword: 'TempPassword1!' }, { cookie: eng2Cookie });
  check('signed-in engineer cannot reset password -> 403', r.s === 403, r);

  // Test Admin cannot reset self (using seeded admin.1@example.com)
  r = await post('/api/auth/setup', { email: 'admin.1@example.com', password: 'Admin1Password!' });
  const adm1Cookie = r.cookiePair;
  const adm1People = await get('/api/admin/people', { cookie: adm1Cookie });
  const adm1Row = adm1People.j.people.find(p => p.email.toLowerCase() === 'admin.1@example.com');
  r = await post('/api/admin/people/reset-password', { code: adm1Row.code, mode: 'clear' }, { cookie: adm1Cookie });
  check('admin cannot reset own password via admin endpoint -> 409', r.s === 409, r);

  r = await post('/api/admin/people/reset-password', { code: 'A01', mode: 'temp', tempPassword: 'TempPassword1!' }, { cookie: adminCookie });
  check('admin resets locked A01 with temp password', r.s === 200 && r.j.mode === 'temp', r);

  r = await post('/api/auth/check', { email: 'eng.a01@example.com' });
  check('A01 unlocked and mustChange=true after temp reset', r.s === 200 && r.j.status === 'password' && r.j.mustChange === true, r);

  r = await post('/api/auth/login', { email: 'eng.a01@example.com', password: 'TempPassword1!' });
  const tempCookie = r.cookiePair;
  check('A01 signs in with temp password (mustChange=true)', r.s === 200 && r.j.mustChange === true && /^sd_session=/.test(tempCookie), r);

  r = await get('/api/meta', { cookie: tempCookie });
  check('meta reports me.mustChange === true', r.s === 200 && r.j.me.mustChange === true, r);

  r = await get('/api/engineers', { cookie: tempCookie });
  check('mustChange blocks /api/engineers -> 403', r.s === 403 && r.j.mustChange === true, r);

  r = await post('/api/auth/change-password', { currentPassword: 'wrong', newPassword: 'NewPassword99!' }, { cookie: tempCookie });
  check('change-password rejects wrong current password -> 401', r.s === 401, r);

  r = await post('/api/auth/change-password', { currentPassword: 'TempPassword1!', newPassword: 'TempPassword1!' }, { cookie: tempCookie });
  check('change-password rejects same password -> 400', r.s === 400, r);

  r = await post('/api/auth/change-password', { currentPassword: 'TempPassword1!', newPassword: 'NewPassword99!' }, { cookie: tempCookie });
  const newEngCookie = r.cookiePair;
  check('change-password succeeds and rotates session cookie', r.s === 200 && /^sd_session=/.test(newEngCookie) && newEngCookie !== tempCookie, r);

  r = await get('/api/engineers', { cookie: tempCookie });
  check('old session cookie invalidated after password change -> 403', r.s === 403, r);

  r = await get('/api/meta', { cookie: newEngCookie });
  check('new session clears mustChange flag', r.s === 200 && r.j.me.mustChange === false, r);

  r = await get('/api/engineers', { cookie: newEngCookie });
  check('A01 can access /api/engineers after password change', r.s === 200 && r.j.engineers.length === 1, r);

  // 5. Admin clear password (mode: 'clear')
  r = await post('/api/admin/people/reset-password', { code: 'A01', mode: 'clear' }, { cookie: adminCookie });
  check('admin clears A01 password', r.s === 200 && r.j.mode === 'clear', r);

  r = await get('/api/engineers', { cookie: newEngCookie });
  check('clear password revokes A01 sessions -> 403', r.s === 403, r);

  r = await post('/api/auth/check', { email: 'eng.a01@example.com' });
  check('after clear password check returns setup', r.s === 200 && r.j.status === 'setup', r);

  // 6. Email rename preserves password & active session; deactivation invalidates session
  r = await post('/api/admin/people/save', { code: 'A02', email: 'eng.a02.renamed@example.com', reason: 'test rename' }, { cookie: adminCookie });
  check('admin renames A02 email', r.s === 200 && r.j.changed >= 1, r);

  r = await get('/api/meta', { cookie: eng2Cookie });
  check('renamed user keeps active session under new email', r.s === 200 && r.j.me.email === 'eng.a02.renamed@example.com', r);

  r = await post('/api/auth/check', { email: 'eng.a02.renamed@example.com' });
  check('renamed user keeps existing password', r.s === 200 && r.j.status === 'password', r);

  r = await post('/api/admin/people/active', { code: 'A02', active: false }, { cookie: adminCookie });
  check('admin deactivates A02', r.s === 200, r);

  r = await get('/api/engineers', { cookie: eng2Cookie });
  check('deactivated user session is revoked -> 403', r.s === 403, r);

  r = await post('/api/auth/check', { email: 'eng.a02.renamed@example.com' });
  check('deactivated user cannot sign in -> 401', r.s === 401, r);

  // 7. Backup sanitization strips user_session and user_auth
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'skill-auth-san-'));
  try {
    const srcDb = path.join(tmp, 'src.db');
    const dstDb = path.join(tmp, 'dst.db');
    process.env.SKILL_DB = srcDb;
    const dbMod = require('../src/db.js');
    const d = dbMod.open();
    d.prepare("INSERT INTO user_auth(email,pw_hash,must_change,failed_count,locked_until,updated_at) VALUES ('a@renesas.com','scrypt$x',0,0,NULL,'2026-12-23T00:00:00Z')").run();
    d.prepare("INSERT INTO user_session(token_hash,email,created_at,expires_at,last_seen) VALUES ('tokhash','a@renesas.com','2026-12-23T00:00:00Z','2026-12-30T00:00:00Z','2026-12-23T00:00:00Z')").run();
    d.close();
    dbMod.cloneSanitizedDb(srcDb, dstDb);
    const checkDb = new DatabaseSync(dstDb, { readOnly: true });
    const nAuth = checkDb.prepare('SELECT COUNT(*) c FROM user_auth').get().c;
    const nSess = checkDb.prepare('SELECT COUNT(*) c FROM user_session').get().c;
    checkDb.close();
    check('cloneSanitizedDb strips user_auth and user_session', nAuth === 0 && nSess === 0, { nAuth, nSess });
  } finally {
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) {}
  }

  console.log('RESULT pass=' + pass + ' fail=' + fail);
  process.exit(fail ? 1 : 0);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
