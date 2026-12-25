#!/usr/bin/env node
'use strict';
// Skill Dashboard mail agent. Run it on a host that CAN send mail (the dashboard server must not send). It asks the dashboard for the queued
// mails, sends each one with the host's sendmail and reports the result back. Needs Node 18+ (fetch), no packages.
// Cron, every 5 minutes (no output unless something was sent or failed):
//   */5 * * * * SKILL_URL=http://mlsl006.eda.renesas.com:8766 /path/to/node /path/to/tools/mail_agent.js >> $HOME/skill_mail_agent.log 2>&1
// Settings (environment): SKILL_URL (required), SKILL_MAIL_TOKEN or SKILL_MAIL_TOKEN_FILE (default ~/.skill_mail_token, chmod 600),
// SKILL_SENDMAIL (default sendmail). The dashboard must run with SKILL_MAIL=agent and the same token.
// --dry-run: list the pending mails, send nothing, report nothing (they stay queued).
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');

const URLB = String(process.env.SKILL_URL || '').replace(/\/+$/, '');
const DRY = process.argv.includes('--dry-run');
const SENDMAIL = process.env.SKILL_SENDMAIL || 'sendmail';
const ts = () => new Date().toISOString().slice(0, 19).replace('T', ' ');
const log = m => console.log(ts() + ' ' + m);
const die = m => { console.error(ts() + ' ERROR ' + m); process.exit(1); };
const sleep = ms => new Promise(r => setTimeout(r, ms));

function token() {
  if (process.env.SKILL_MAIL_TOKEN) return process.env.SKILL_MAIL_TOKEN.trim();
  const f = process.env.SKILL_MAIL_TOKEN_FILE || path.join(os.homedir(), '.skill_mail_token');
  try {
    if (process.platform !== 'win32' && (fs.statSync(f).mode & 0o077)) console.error(ts() + ' WARNING ' + f + ' is readable by others: chmod 600 it');
    return fs.readFileSync(f, 'utf8').trim();
  } catch (e) { return ''; }
}

// One run at a time: a lock directory (a lock older than 10 minutes is treated as stale).
const LOCK = path.join(os.tmpdir(), 'skill_mail_agent_' + (os.userInfo().username || 'user') + '.lock');
function lock() {
  try { fs.mkdirSync(LOCK); } catch (e) {
    if (e.code !== 'EEXIST') die('lock: ' + e.message);
    let age = 0; try { age = Date.now() - fs.statSync(LOCK).mtimeMs; } catch (x) { /* gone */ }
    if (age < 10 * 60000) return false;
    try { fs.rmdirSync(LOCK); fs.mkdirSync(LOCK); } catch (x) { return false; }
  }
  process.on('exit', () => { try { fs.rmdirSync(LOCK); } catch (x) { /* ignore */ } });
  return true;
}

let TOK = '';
async function call(method, p, body) {
  const r = await fetch(URLB + p, { method, headers: Object.assign({ Authorization: 'Bearer ' + TOK }, body ? { 'Content-Type': 'application/json' } : {}), body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(30000) });
  let j = null; try { j = await r.json(); } catch (e) { /* not JSON */ }
  if (!r.ok) throw new Error(method + ' ' + p + ' -> ' + r.status + ' ' + ((j && j.error) || ''));
  return j;
}

function sendOne(m) {
  return new Promise(resolve => {
    let done = false, tm = null, err = '';
    const fin = (ok, msg) => { if (done) return; done = true; if (tm) clearTimeout(tm); resolve({ ok, msg }); };
    let p;
    try { p = spawn(SENDMAIL, ['-i', m.to], { stdio: ['pipe', 'ignore', 'pipe'] }); } catch (e) { return resolve({ ok: false, msg: e.message }); }
    tm = setTimeout(() => { try { p.kill(); } catch (e) { /* ignore */ } fin(false, 'timeout after 30 s'); }, 30000);
    p.stderr.on('data', d => { err += d; });
    p.on('error', e => fin(false, e.message));
    p.on('close', c => fin(c === 0, c === 0 ? '' : 'exit ' + c + ' ' + err.trim().slice(0, 300)));
    p.stdin.on('error', () => { /* reported by close */ });
    p.stdin.end(m.raw);
  });
}

(async () => {
  if (!URLB) die('SKILL_URL is not set (for example http://mlsl006.eda.renesas.com:8766)');
  TOK = token();
  if (!TOK) die('no token: set SKILL_MAIL_TOKEN or put it in ~/.skill_mail_token (or SKILL_MAIL_TOKEN_FILE)');
  if (!lock()) return;   // the previous run is still working
  let sent = 0, failed = 0;
  for (let round = 0; round < 10; round++) {
    const d = await call('GET', '/api/mail/pending?limit=20');
    if (!d.mails.length) break;
    if (DRY) { d.mails.forEach(m => log('pending #' + m.id + ' to ' + m.to + ': ' + m.subject)); break; }
    const results = [];
    for (const m of d.mails) {
      const r = await sendOne(m);
      results.push({ id: m.id, ok: r.ok, error: r.ok ? undefined : r.msg });
      if (r.ok) sent++; else { failed++; log('FAILED #' + m.id + ' to ' + m.to + ': ' + r.msg); }
    }
    try { await call('POST', '/api/mail/result', { results }); } catch (e) {
      await sleep(3000);
      try { await call('POST', '/api/mail/result', { results }); } catch (e2) { die('mails #' + results.map(x => x.id).join(',#') + ' were handled but the result could not be reported (' + e2.message + '): they may be sent twice'); }
    }
    if (results.some(x => !x.ok)) break;   // do not hammer a failing sendmail; the next run retries (5 attempts, then failed)
  }
  if (sent || failed) log('sent ' + sent + ', failed ' + failed);
})().catch(e => die(e.message));