'use strict';
// Test runner: seeds a fresh temp database, then for each suite copies it, starts the server on a free port and runs the suite.
// Never touches data/skill.db. Usage: node tests/run.js   (or npm test)
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');

const root = path.join(__dirname, '..');
const [maj, min] = process.versions.node.split('.').map(Number);
const flags = maj === 22 && min < 13 ? ['--experimental-sqlite'] : [];   // node:sqlite is unflagged from 22.13
const suites = ['guest', 'workflow', 'admin', 'notify', 'empty', 'mail', 'dept', 'agent', 'teams', 'testmode', 'auth', 'planning'];

const freePort = () => new Promise((res, rej) => {
  const s = net.createServer(); s.on('error', rej);
  s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); });
});
async function waitUp(base, ms) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try { const r = await fetch(base + '/api/meta'); if (r.ok) return true; } catch (e) { /* not up yet */ }
    await new Promise(r => setTimeout(r, 200));
  }
  return false;
}

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'skill-test-'));
  const template = path.join(tmp, 'template.db');
  const seed = spawnSync(process.execPath, [...flags, 'src/seed.js'], { cwd: root, env: { ...process.env, SKILL_DB: template }, encoding: 'utf8' });
  if (seed.status !== 0) { console.log('SEED FAILED\n' + seed.stdout + seed.stderr); process.exit(1); }
  const emptyTemplate = path.join(tmp, 'empty-template.db');
  const seed2 = spawnSync(process.execPath, [...flags, 'src/seed.js', '--empty'], { cwd: root, env: { ...process.env, SKILL_DB: emptyTemplate }, encoding: 'utf8' });
  if (seed2.status !== 0) { console.log('EMPTY SEED FAILED\n' + seed2.stdout + seed2.stderr); process.exit(1); }
  let failed = false;
  { const m = spawnSync(process.execPath, [...flags, path.join(__dirname, 'migrate.test.js')], { encoding: 'utf8', timeout: 60000 }); const mo = (m.stdout || '') + (m.stderr || ''); const mm = /RESULT pass=(\d+) fail=(\d+)/.exec(mo);
    if (!mm || mm[2] !== '0') { failed = true; console.log('migrate: ' + (mm ? mm[0] : 'NO RESULT')); mo.split('\n').filter(l => /^FAIL|CRASH/.test(l)).forEach(l => console.log('  ' + l)); } else console.log('migrate: ' + mm[0]); }
  for (const name of suites) {
    const db = path.join(tmp, name + '.db'); fs.copyFileSync(name === 'empty' ? emptyTemplate : template, db);
    const port = await freePort(), base = 'http://127.0.0.1:' + port;
    const srv = spawn(process.execPath, [...flags, 'src/server.js'], { cwd: root, env: { ...process.env, SKILL_DB: db, PORT: String(port), HOST: '127.0.0.1', SKILL_NOW: '2026-12-23T12:00:00', SKILL_EMAIL_DOMAINS: 'renesas.com,example.com', SKILL_AUTH: name === 'auth' ? 'password' : 'email', SKILL_SESSION_DAYS: '7', SKILL_ADMIN_EMAILS: name === 'testmode' ? 'boot.admin@renesas.com,admin.1@example.com' : 'boot.admin@renesas.com', SKILL_TEST_MODE: name === 'testmode' ? '1' : '0', SKILL_MAIL: name === 'mail' || name === 'testmode' ? 'dry-run' : name === 'agent' ? 'agent' : 'off', SKILL_MAIL_TOKEN: 'test-token-123', SKILL_TEAMS: name === 'teams' || name === 'testmode' ? 'agent' : 'off', SKILL_TEAMS_DIGEST: name === 'teams' ? 'on' : 'off', SKILL_TEAMS_ALLOW_EXAMPLE: '1', SKILL_MAIL_ALLOW_EXAMPLE: '1' }, stdio: ['ignore', 'pipe', 'pipe'] });
    let err = ''; srv.stderr.on('data', d => { err += d; });
    let line = name + ': ';
    if (!(await waitUp(base, 15000))) { console.log(line + 'SERVER DID NOT START\n' + err); failed = true; srv.kill(); continue; }
    const t = spawnSync(process.execPath, [path.join(__dirname, name + '.test.js'), base], { encoding: 'utf8', timeout: 90000 });
    srv.kill();
    const out = (t.stdout || '') + (t.stderr || '');
    const m = /RESULT pass=(\d+) fail=(\d+)/.exec(out);
    const bad = out.split('\n').filter(l => /^FAIL|CRASH/.test(l));
    if (!m || m[2] !== '0' || bad.length) { failed = true; console.log(line + (m ? m[0] : 'NO RESULT')); bad.forEach(l => console.log('  ' + l)); if (err.trim()) console.log('  server stderr: ' + err.trim()); }
    else console.log(line + m[0]);
  }
  try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) { /* ignore */ }
  console.log(failed ? 'SOME SUITES FAILED' : 'ALL SUITES PASSED');
  process.exit(failed ? 1 : 0);
})();