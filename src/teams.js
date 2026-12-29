'use strict';
// Teams notifications (SKILL_TEAMS=agent). The server never posts: it builds Adaptive Cards and queues them in teams_outbox; tools/teams_agent.csh on a host that can
// reach Teams fetches them one by one (token protected), posts each to the personal webhook of the person and reports the result.
// What is sent: privacy-safe Adaptive Cards for the same workflow and change-request events as E-mail (cycle open, goal confirmation, review, approval, approved, due soon in 3 days,
// overdue, change request waiting/approved/rejected) plus an optional daily digest per person (working days, from SKILL_TEAMS_DIGEST_AT, default 08:30, when SKILL_TEAMS_DIGEST=on).
// Cards carry titles, short summaries/counts and a link only: no levels, no old/new values, no reasons or comments.
function create(db, { build, events }) {
  const all = (s, ...p) => db.prepare(s).all(...p);
  const one = (s, ...p) => db.prepare(s).get(...p);
  const run = (s, ...p) => db.prepare(s).run(...p);
  db.exec(`CREATE TABLE IF NOT EXISTS teams_outbox (
    id INTEGER PRIMARY KEY, tkey TEXT NOT NULL UNIQUE, to_email TEXT NOT NULL, title TEXT NOT NULL, card TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, created_at TEXT NOT NULL, sent_at TEXT)`);
  db.exec(`CREATE TABLE IF NOT EXISTS teams_webhook (employee_id INTEGER PRIMARY KEY REFERENCES employee(id), url TEXT NOT NULL, updated_at TEXT NOT NULL)`);   // personal Teams webhook links (secret: never returned by any API, not in the snapshots)
  const mode = () => (String(process.env.SKILL_TEAMS || 'off').toLowerCase() === 'agent' ? 'agent' : 'off');
  const testMode = () => process.env.SKILL_TEST_MODE === '1';
  const testAllow = () => new Set(String(process.env.SKILL_ADMIN_EMAILS || '').split(/[\s,;]+/).filter(Boolean).map(x => x.toLowerCase()));
  const BASE = () => String(process.env.SKILL_BASE_URL || '').replace(/\/+$/, '');
  const now = () => (process.env.SKILL_NOW ? new Date(process.env.SKILL_NOW) : new Date());
  const stamp = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16).replace('T', ' ');
  const pad = n => String(n).padStart(2, '0');
  const ymd = t => t.getFullYear() + '-' + pad(t.getMonth() + 1) + '-' + pad(t.getDate());
  const state = k => { const r = one('SELECT v FROM mail_state WHERE k=?', k); return r ? r.v : null; };
  const setState = (k, v) => run('INSERT OR REPLACE INTO mail_state(k,v) VALUES (?,?)', k, v);
  const every = () => { const raw = process.env.SKILL_TEAMS_SCAN_EVERY, v = Number(raw); return raw !== undefined && raw !== '' && Number.isFinite(v) ? v : 50; };
  let lastScan = null, lastAgent = null;
  db.exec('CREATE TABLE IF NOT EXISTS teams_optout (employee_id INTEGER PRIMARY KEY REFERENCES employee(id))');   // people who get no Teams messages (separate from the e-mail opt-out)
  db.exec('INSERT OR IGNORE INTO teams_optout(employee_id) SELECT id FROM employee WHERE active=0');
  const digestMode = () => String(process.env.SKILL_TEAMS_DIGEST || 'off').toLowerCase() === 'on';   // the daily digest is OFF unless switched on

  function card(heading, lines, href) {
    const body = [{ type: 'TextBlock', text: 'Skill Dashboard', size: 'Medium', weight: 'Bolder', color: 'Accent', wrap: true },
      { type: 'TextBlock', text: heading, weight: 'Bolder', wrap: true }].concat(lines.map(l => ({ type: 'TextBlock', text: l, wrap: true, spacing: 'Small' })));
    const content = { $schema: 'http://adaptivecards.io/schemas/adaptive-card.json', type: 'AdaptiveCard', version: '1.5', body, msteams: { width: 'Full' } };
    if (BASE()) content.actions = [{ type: 'Action.OpenUrl', title: 'Open the dashboard', url: BASE() + '/' + (href || ''), style: 'positive' }];
    return { type: 'message', attachments: [{ contentType: 'application/vnd.microsoft.card.adaptive', contentUrl: null, content }] };
  }
  function digestCard(p, todo) {
    const g = new Map();
    for (const it of todo) { const k = it.title; if (!g.has(k)) g.set(k, { n: 0, text: it.text, kind: it.kind }); g.get(k).n++; }
    const lines = [...g.entries()].map(([title, v]) => '- ' + (v.kind === 'overdue' ? 'Overdue: ' + v.text : title + (v.n > 1 ? ' x' + v.n : '')));
    return card('Hello ' + p.name + ', you have ' + todo.length + ' open item' + (todo.length > 1 ? 's' : '') + ':', lines, '');
  }
  function eventCard(ev) {
    const title = String(ev.subject || '').replace(/[\r\n]+/g, ' ').slice(0, 200);
    const lines = [ev.summary || 'Details are in the dashboard.'];
    return { title, card: card(title, lines, ev.href || '') };
  }
  function reachable(p) {
    if (!p.active) return false;
    const e = String(p.email || '').trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[a-z]{2,}$/.test(e)) return false;
    if (testMode() && !testAllow().has(e)) return false;   // test mode: only SKILL_ADMIN_EMAILS may receive Teams messages
    if (/@example\.com$/.test(e) && process.env.SKILL_TEAMS_ALLOW_EXAMPLE !== '1') return false;   // placeholder people
    if (one('SELECT 1 x FROM teams_optout WHERE employee_id=?', p.id)) return false;
    return true;
  }
  const queue = (key, p, title, cardObj, status) => Number(run('INSERT OR IGNORE INTO teams_outbox(tkey,to_email,title,card,status,created_at) VALUES (?,?,?,?,?,?)',
    key + '|' + String(p.email).trim().toLowerCase(), String(p.email).trim().toLowerCase(), title, JSON.stringify(cardObj), status, stamp()).changes);

  function scan() {
    if (mode() !== 'agent') return { mode: 'off', queued: 0 };
    lastScan = Date.now();
    const tm = testMode();
    const t = now(), day = ymd(t), at = String(process.env.SKILL_TEAMS_DIGEST_AT || '08:30').split(':');
    const digestOn = t.getDay() >= 1 && t.getDay() <= 5 && t.getHours() * 60 + t.getMinutes() >= Number(at[0]) * 60 + Number(at[1] || 0);
    const baseKey = tm ? 'teams_baseline_test' : 'teams_baseline';
    const base = state(baseKey) == null;   // the first scan marks old events as skipped: nobody gets a flood
    const active = all('SELECT * FROM employee WHERE active=1 ORDER BY id');
    const empByEmail = new Map(active.map(p => [String(p.email || '').trim().toLowerCase(), p]));
    let n = 0;
    if (typeof events === 'function') {
      if (tm) {
        const admins = [...testAllow()];
        if (admins.length) {
          for (const ev of events()) {
            const orig = [...new Set((ev.to || []).filter(Boolean).map(x => String(x).trim().toLowerCase()))];
            if (!orig.length) continue;
            const title = String(ev.subject || '').replace(/[\r\n]+/g, ' ').slice(0, 200);
            for (const adm of admins) {
              const p = empByEmail.get(adm);
              if (!p || !reachable(p)) continue;
              const redirected = !orig.includes(adm);
              const lines = [ev.summary || 'Details are in the dashboard.'];
              if (redirected) lines.push('Test mode redirect (originally for: ' + orig.join(', ') + ')');
              n += queue('ev:' + ev.key, p, title, card(title, lines, ev.href || ''), base ? 'skipped' : 'queued');
            }
          }
        }
      } else {
        for (const ev of events()) {
          const ec = eventCard(ev);
          for (const to of new Set((ev.to || []).filter(Boolean).map(x => String(x).trim().toLowerCase()))) {
            const p = empByEmail.get(to);
            if (!p || !reachable(p)) continue;
            n += queue('ev:' + ev.key, p, ec.title, ec.card, base ? 'skipped' : 'queued');
          }
        }
      }
    }
    if (digestOn && digestMode()) {
      for (const p of active) {
        if (!reachable(p)) continue;
        let b; try { b = build(p); } catch (e) { continue; }
        if (b.todo.length) n += queue('digest:' + day, p, 'Daily digest (' + b.todo.length + ')', digestCard(p, b.todo), 'queued');
      }
    }
    if (base) setState(baseKey, stamp());
    return { mode: 'agent', queued: n, baseline: base };
  }
  let tick = null;
  function schedule(ms) {
    lastScan = null;
    if (mode() !== 'agent' || tick) return;
    tick = setTimeout(() => { tick = null; try { scan(); } catch (e) { console.error('teams scan failed: ' + e.message); } }, ms || 2000);
    if (tick.unref) tick.unref();
  }
  function next() {
    lastAgent = stamp();
    if (lastScan == null || Date.now() - lastScan > every() * 1000) scan();
    run("UPDATE teams_outbox SET status='skipped', last_error='opted out' WHERE status='queued' AND (to_email IN (SELECT lower(e.email) FROM teams_optout o JOIN employee e ON e.id=o.employee_id) OR to_email IN (SELECT lower(email) FROM employee WHERE active=0))");
    if (testMode()) {
      const allow = [...testAllow()];
      if (allow.length) run(`UPDATE teams_outbox SET status='skipped', last_error='test mode: admin only' WHERE status='queued' AND to_email NOT IN (${allow.map(() => '?').join(',')})`, ...allow);
      else run("UPDATE teams_outbox SET status='skipped', last_error='test mode: admin only' WHERE status='queued'");
    }
    return one("SELECT t.id, t.to_email, t.title, t.card, (SELECT w.url FROM teams_webhook w JOIN employee e ON e.id=w.employee_id WHERE lower(e.email)=t.to_email) hook FROM teams_outbox t WHERE t.status='queued' ORDER BY t.id LIMIT 1") || null;
  }
  function result(items) {
    lastAgent = stamp();
    let sent = 0, skipped = 0, failed = 0, requeued = 0, ignored = 0;
    for (const it of (Array.isArray(items) ? items.slice(0, 200) : [])) {
      const r = it ? one("SELECT id, attempts FROM teams_outbox WHERE id=? AND status='queued'", Number(it.id)) : null;
      if (!r) { ignored++; continue; }
      if (it.ok === true) { run("UPDATE teams_outbox SET status='sent', sent_at=?, last_error=NULL WHERE id=?", stamp(), r.id); sent++; }
      else if (it.skip === true) { run("UPDATE teams_outbox SET status='skipped', last_error=? WHERE id=?", String(it.error || 'skipped').slice(0, 300), r.id); skipped++; }
      else {
        const dead = r.attempts + 1 >= 5;
        run('UPDATE teams_outbox SET attempts=attempts+1, last_error=?, status=? WHERE id=?', String(it.error || 'failed').slice(0, 300), dead ? 'failed' : 'queued', r.id);
        if (dead) failed++; else requeued++;
      }
    }
    return { ok: true, sent, skipped, failed, requeued, ignored };
  }
  function status() {
    const counts = {}; all('SELECT status, COUNT(*) c FROM teams_outbox GROUP BY status').forEach(r => { counts[r.status] = r.c; });
    return { mode: mode(), agentSeen: lastAgent, counts };
  }
  function adminView() {
    const st = status();
    return { mode: st.mode, testMode: testMode(), testRecipients: testMode() ? [...testAllow()] : null, digest: digestMode(), agentSeen: st.agentSeen, counts: st.counts,
      people: all('SELECT e.code, e.name, e.email, EXISTS(SELECT 1 FROM teams_webhook w WHERE w.employee_id=e.id) has, EXISTS(SELECT 1 FROM teams_optout o WHERE o.employee_id=e.id) oo FROM employee e WHERE e.active=1 ORDER BY e.name').map(p => ({ code: p.code, name: p.name, email: p.email, hasWebhook: !!p.has, optOut: !!p.oo })),
      recent: all('SELECT id, to_email, title, status, attempts, last_error, created_at, sent_at FROM teams_outbox ORDER BY id DESC LIMIT 30') };
  }
  function setHook(id, url) {
    const clean = String(url || '').replace(/\s+/g, '');
    if (clean) run('INSERT OR REPLACE INTO teams_webhook(employee_id,url,updated_at) VALUES (?,?,?)', id, clean, stamp());
    else run('DELETE FROM teams_webhook WHERE employee_id=?', id);
  }
  function setOptOut(id, on) {
    if (on) {
      run('INSERT OR IGNORE INTO teams_optout(employee_id) VALUES (?)', id);
      run("UPDATE teams_outbox SET status='skipped', last_error='opted out' WHERE status='queued' AND to_email IN (SELECT lower(email) FROM employee WHERE id=?)", id);
    } else run('DELETE FROM teams_optout WHERE employee_id=?', id);
  }
  function queueTest(p) {
    if (mode() !== 'agent' || !reachable(p)) return 0;
    return queue('test:' + Date.now() + ':' + Math.random(), p, 'Test message', card('Test message', ['If you can read this, Teams messages from the Skill Dashboard work for you.'], ''), 'queued');
  }
  return { mode, scan, schedule, next, result, status, adminView, setHook, setOptOut, queueTest };
}
module.exports = create;