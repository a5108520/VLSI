'use strict';
// E-mail notifications. Off by default (SKILL_MAIL=off). dry-run writes each mail as a file in <DATA_DIR>/mail-dryrun/ and sends nothing;
// on sends with the host's sendmail (the same command the Redmine scripts use). Mail is derived from the data (no hooks in the write paths):
// every scan computes the events, and the unique key "event|recipient" in mail_outbox makes sure the same mail is never sent twice.
// The first scan after switching to "on" marks everything that already exists as skipped, so nobody gets a flood of old mail.
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');

const { sqlHas } = require('./roles.js');

function create(db, { dir }) {
  const all = (s, ...p) => db.prepare(s).all(...p);
  const one = (s, ...p) => db.prepare(s).get(...p);
  const run = (s, ...p) => db.prepare(s).run(...p);
  const mode = () => { const m = String(process.env.SKILL_MAIL || 'off').toLowerCase(); return m === 'on' || m === 'dry-run' || m === 'agent' ? m : 'off'; };
  const testMode = () => process.env.SKILL_TEST_MODE === '1';
  const testAllow = () => new Set(String(process.env.SKILL_ADMIN_EMAILS || '').split(/[\s,;]+/).filter(Boolean).map(x => x.toLowerCase()));
  const FROM = () => process.env.SKILL_MAIL_FROM || 'skill-dashboard@renesas.com';
  const BASE = () => String(process.env.SKILL_BASE_URL || '').replace(/\/+$/, '');
  const nowD = () => (process.env.SKILL_NOW ? new Date(process.env.SKILL_NOW) : new Date());
  const stamp = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16).replace('T', ' ');
  const state = k => { const r = one('SELECT v FROM mail_state WHERE k=?', k); return r ? r.v : null; };
  const setState = (k, v) => run('INSERT OR REPLACE INTO mail_state(k,v) VALUES (?,?)', k, v);
  const link = h => (BASE() ? '\n\nOpen the dashboard: ' + BASE() + '/' + h : '');
  const DAYS = 3;

  function deliverable(email) {
    const e = String(email || '').trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[a-z]{2,}$/.test(e)) return false;
    if (testMode() && !testAllow().has(e)) return false;   // test mode: only SKILL_ADMIN_EMAILS may receive outgoing mail
    if (/@example\.com$/.test(e) && !(mode() === 'dry-run' && process.env.SKILL_MAIL_ALLOW_EXAMPLE === '1')) return false;   // placeholder people are never mailed
    const p = one('SELECT id, active FROM employee WHERE lower(email)=?', e);
    if (p && (!p.active || one('SELECT 1 x FROM mail_optout WHERE employee_id=?', p.id))) return false;
    return true;
  }
  function queue(key, to, subject, body, status) {
    const t = String(to || '').trim().toLowerCase();
    if (!deliverable(t)) return 0;
    return Number(run('INSERT OR IGNORE INTO mail_outbox(mkey,to_email,subject,body,status,created_at) VALUES (?,?,?,?,?,?)', key + '|' + t, t, String(subject).replace(/[\r\n]+/g, ' ').slice(0, 200), body, status, stamp()).changes);
  }

  function events() {
    const out = [], t = nowD();
    const empRows = all('SELECT * FROM employee');
    const emp = new Map(empRows.map(e => [e.id, e]));
    const empByEmail = new Map(empRows.map(e => [String(e.email || '').toLowerCase(), e.name]));
    const clip = s => { s = String(s || '').replace(/\s+/g, ' ').trim(); return s.length > 220 ? s.slice(0, 217) + '...' : s; };
    const em = id => (id != null && emp.get(id) ? emp.get(id).email : null);
    const headRows = all("SELECT email, department FROM employee WHERE active=1 AND " + sqlHas('DeptHead'));
    const headsOf = e => headRows.filter(h => e.department == null || h.department == null || h.department === e.department).map(h => h.email);   // the head of the engineer's own department
    const approversOf = e => (e.reviewer_id != null && e.reviewer_id === e.approver_id
      ? (testMode() ? [em(e.approver_id), em(e.backup_approver_id)].concat(headsOf(e)) : headsOf(e))
      : [em(e.approver_id), em(e.backup_approver_id)]);
    for (const c of all("SELECT * FROM cycle WHERE state='Open' ORDER BY year")) {
      const y = c.year, others = new Set();
      const rows = all("SELECT e.*, s.status st, s.goal_done gd, s.updated_at upd FROM employee e JOIN assessment_status s ON s.employee_id=e.id AND s.year=? WHERE e.role='Engineer' AND e.active=1 ORDER BY e.code", y);
      const latestSbAct = new Map();
      for (const r of all("SELECT id, object, ts, actor, action, after FROM audit_log WHERE action IN ('Sent back','Submitted goals','Confirmed goals','Reopened goals','Submitted self level','Submitted review level') AND object LIKE ? ORDER BY id DESC", '% ' + y)) {
        if (!latestSbAct.has(r.object)) latestSbAct.set(r.object, r);
      }
      for (const e of rows) {
        out.push({ key: 'open:' + y, to: [e.email], subject: 'Skill assessment ' + y + ' is open - please complete your self-evaluation',
          href: '#form/' + e.code,
          summary: 'The ' + y + ' skill assessment is open.' + (c.goal_due ? ' Personal goals due ' + c.goal_due + '.' : c.self_due ? ' Self-evaluation due ' + c.self_due + '.' : ''),
          body: 'Hello ' + e.name + ',\n\nThe ' + y + ' skill assessment is open. Please rate each sub-skill and submit your self-evaluation' + (c.self_due ? ' by ' + c.self_due : '') + '.' + link('#form/' + e.code) });
        [em(e.reviewer_id)].concat(approversOf(e)).forEach(x => { if (x) others.add(x); });
      }
      for (const x of others) out.push({ key: 'open:' + y, to: [x], subject: 'Skill assessment ' + y + ' is open',
        href: '#sections/section',
        summary: 'The ' + y + ' skill assessment is open. Review due ' + (c.review_due || '-') + ', final approval due ' + (c.final_due || '-') + '.',
        body: 'Hello,\n\nThe ' + y + ' skill assessment is open. Review deadline: ' + (c.review_due || '-') + ', final approval deadline: ' + (c.final_due || '-') + '. You will get a mail whenever an engineer is waiting for you.' + link('#sections/section') });
      for (const e of rows) {
        const link1 = link('#form/' + e.code);
        const sb = latestSbAct.get(e.name + ' ' + y);
        const isSb = !!(sb && sb.action === 'Sent back' && sb.after);
        const sbComment = isSb ? sb.after.slice(sb.after.indexOf(': ') + 2) : '';
        const sbActor = isSb ? (empByEmail.get(String(sb.actor || '').toLowerCase()) || sb.actor) : '';
        const sbGoal = isSb && e.st === 'Draft' && e.gd === 0 && !!c.goal_due && (sb.after.startsWith('Goal: ') || sb.after.startsWith('Draft: '));
        const sbSelf = isSb && e.st === 'Draft' && e.gd === 1 && sb.after.startsWith('Draft: ');
        const sbRev = isSb && e.st === 'SelfEvaluated' && sb.after.startsWith('SelfEvaluated: ');
        if (sbGoal) out.push({ key: 'sb:' + y + ':' + e.code + ':Goal:' + sb.id, to: [e.email], subject: 'Sent back (Personal goals): ' + e.name,
          href: '#form/' + e.code,
          summary: sbActor + ' sent back ' + e.name + "'s personal goals — Feedback: " + clip(sbComment),
          body: sbActor + ' sent back ' + e.name + "'s " + y + ' personal goals for revision.\n\nFeedback: ' + sbComment + link1 });
        if (sbSelf) out.push({ key: 'sb:' + y + ':' + e.code + ':Self:' + sb.id, to: [e.email], subject: 'Sent back (Self-evaluation): ' + e.name,
          href: '#form/' + e.code,
          summary: sbActor + ' sent back ' + e.name + "'s self-evaluation — Feedback: " + clip(sbComment),
          body: sbActor + ' sent back ' + e.name + "'s " + y + ' self-evaluation for revision.\n\nFeedback: ' + sbComment + link1 });
        if (sbRev) out.push({ key: 'sb:' + y + ':' + e.code + ':Review:' + sb.id, to: [em(e.reviewer_id)], subject: 'Sent back (Review): ' + e.name,
          href: '#form/' + e.code,
          summary: sbActor + ' sent back ' + e.name + "'s review — Feedback: " + clip(sbComment),
          body: sbActor + ' sent back ' + e.name + "'s " + y + ' review for revision.\n\nFeedback: ' + sbComment + link1 });
        if (e.st === 'Draft' && e.gd === 2 && c.goal_due) out.push({ key: 'stage:' + y + ':' + e.code + ':GoalsReview:' + e.upd, to: [em(e.reviewer_id)], subject: 'Goal confirmation needed: ' + e.name,
          href: '#form/' + e.code,
          summary: e.name + ' (section ' + e.section + ') submitted ' + y + ' personal goals and L&D plan for reviewer confirmation.',
          body: e.name + ' (section ' + e.section + ') submitted ' + y + ' personal goals and L&D plan for reviewer confirmation.' + link1 });
        if (e.st === 'SelfEvaluated' && !sbRev) out.push({ key: 'stage:' + y + ':' + e.code + ':' + e.st + ':' + e.upd, to: [em(e.reviewer_id)], subject: 'Review needed: ' + e.name,
          href: '#form/' + e.code,
          summary: e.name + ' (section ' + e.section + ') submitted the ' + y + ' self-evaluation and is waiting for review.',
          body: e.name + ' (section ' + e.section + ') submitted the ' + y + ' self-evaluation and is waiting for your review.' + link1 });
        if (e.st === 'Reviewed') out.push({ key: 'stage:' + y + ':' + e.code + ':' + e.st + ':' + e.upd, to: approversOf(e), subject: 'Approval needed: ' + e.name,
          href: '#form/' + e.code,
          summary: e.name + ' (section ' + e.section + ') is waiting for final approval of the ' + y + ' assessment.',
          body: e.name + ' (section ' + e.section + ') is waiting for final approval of the ' + y + ' levels.' + link1 });
        if (e.st === 'Approved') out.push({ key: 'done:' + y + ':' + e.code + ':' + e.upd, to: [e.email], subject: 'Your ' + y + ' skill levels were approved',
          href: '#engineer/' + e.code,
          summary: 'Your ' + y + ' final skill levels were approved. Details are in the dashboard.',
          body: 'Hello ' + e.name + ',\n\nYour ' + y + ' final skill levels were approved. Later edits go through a change request.' + link1 });
        const goal = e.st === 'Draft' && e.gd === 0 && !!c.goal_due;
        const goalRev = e.st === 'Draft' && e.gd === 2 && !!c.goal_due;
        const due = (goal || goalRev) ? c.goal_due : e.st === 'Draft' ? c.self_due : e.st === 'SelfEvaluated' ? c.review_due : e.st === 'Reviewed' ? c.final_due : null;
        if (due) {
          const dt = new Date(due + 'T23:59:59'), days = (dt - t) / 86400000;
          const what = goal ? 'personal goals' : goalRev ? 'personal goal confirmation' : e.st === 'Draft' ? 'self-evaluation' : e.st === 'SelfEvaluated' ? 'review' : 'final approval';
          const owners = goalRev || e.st === 'SelfEvaluated' ? [em(e.reviewer_id)] : e.st === 'Draft' ? [e.email] : approversOf(e);
          const okey = goalRev ? 'GoalsReview' : e.st;
          if (dt < t) out.push({ key: 'over:' + y + ':' + e.code + ':' + okey + ':' + due, to: owners.concat([e.manager_email]), subject: 'Overdue: ' + what + ' for ' + e.name,
            href: '#form/' + e.code,
            summary: 'The ' + what + ' for ' + e.name + ' (' + y + ') was due on ' + due + ' and is still open.',
            body: 'The ' + what + ' of ' + e.name + ' (' + y + ') was due on ' + due + ' and is still open.' + link1 });
          else if (days <= DAYS) out.push({ key: 'soon:' + y + ':' + e.code + ':' + okey + ':' + due, to: owners, subject: 'Due soon: ' + what + ' for ' + e.name + ' (' + due + ')',
            href: '#form/' + e.code,
            summary: 'The ' + what + ' for ' + e.name + ' (' + y + ') is due on ' + due + '.',
            body: 'The ' + what + ' of ' + e.name + ' (' + y + ') is due on ' + due + '.' + link1 });
        }
      }
    }
    const groups = new Map();
    for (const c of all('SELECT c.*, e.name ename, e.department, e.reviewer_id, e.approver_id, e.backup_approver_id, r.email remail FROM change_request c JOIN employee e ON e.id=c.employee_id JOIN employee r ON r.id=c.requester_id ORDER BY c.id')) {
      const g = (c.batch_id ? 'b' + c.batch_id : 'c' + c.id) + ':' + c.decision;
      if (!groups.has(g)) groups.set(g, []); groups.get(g).push(c);
    }
    for (const [g, list] of groups) {
      const c = list[0], lines = list.map(x => '- ' + x.field + ': ' + (x.old_value == null ? '' : x.old_value) + ' -> ' + (x.new_value == null ? '' : x.new_value)).join('\n');
      const more = list.length > 1 ? ' (' + list.length + ' changes)' : '';
      if (c.decision === 'Pending') out.push({ key: 'cr:' + g, to: c.chosen_approver_id != null ? [em(c.chosen_approver_id)] : approversOf(c), subject: 'Change request waiting for your approval: ' + c.ename + more,
        href: '#requests',
        summary: 'A change request for ' + c.ename + more + ' is waiting for your decision. Open the dashboard for details.',
        body: 'A change request for ' + c.ename + ' is waiting for your decision.\n\n' + lines + '\n\nReason: ' + c.reason + link('#requests') });
      else if (c.decision === 'Approved' || c.decision === 'Rejected') out.push({ key: 'cr:' + g, to: [c.remail], subject: 'Change request ' + c.decision.toLowerCase() + ': ' + c.ename + more,
        href: '#requests',
        summary: 'Your change request for ' + c.ename + more + ' was ' + c.decision.toLowerCase() + '. Open the dashboard for details.',
        body: 'Your change request for ' + c.ename + ' was ' + c.decision.toLowerCase() + '.\n\n' + lines + (c.decision_comment ? '\n\nComment: ' + c.decision_comment : '') + link('#requests') });
    }
    try {
      const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
      const assigns = all(`SELECT p.id, p.name, p.subproject, p.scenario, p.period, p.start_month, p.start_part,
          p.duration_months, p.created_by, p.updated_at,
          r.employee_id, SUM(r.alloc_pct) pct, GROUP_CONCAT(DISTINCT r.skill_code) skills
        FROM plan_roster r
        JOIN plan_project p ON p.id = r.project_id
        JOIN employee e ON e.id = r.employee_id
        WHERE p.status = 'Active' AND p.visibility = 'public' AND e.active = 1 AND r.alloc_pct > 0
        GROUP BY p.id, r.employee_id
        ORDER BY p.id, r.employee_id`);
      for (const row of assigns) {
        const e = emp.get(row.employee_id);
        if (!e || !e.email) continue;
        const ownerEmail = String(row.created_by || '').trim();
        const owner = ownerEmail ? (empByEmail.get(ownerEmail.toLowerCase()) || ownerEmail) : '';
        const sm = (Number(row.start_month) === 2 || Number(row.start_month) === 3) ? Number(row.start_month) : 1;
        const spRaw = String(row.start_part || '').trim().toUpperCase();
        const sp = spRaw === 'M' || spRaw === 'E' ? spRaw : 'B';
        const qIdx = /^\d{4}-Q([1-4])$/.test(row.period) ? Number(row.period.slice(6)) - 1 : 0;
        const startLbl = row.period + ' · ' + MONTHS[qIdx * 3 + (sm - 1)] + '/' + sp;
        const durNum = Math.round(Math.max(0.25, Number(row.duration_months) || 3) * 10) / 10;
        const durStr = (Number.isInteger(durNum) ? String(durNum) : durNum.toFixed(1)) + 'm';
        const sub = String(row.subproject || '').trim();
        const name = String(row.name || '').trim();
        const label = sub ? name + ' / ' + sub : name;
        const skillsStr = String(row.skills || '').split(',').filter(Boolean).sort().join(', ');
        const pct = Math.round(Number(row.pct) || 0);
        const sig = pct + ':' + row.period + ':' + sm + ':' + sp + ':' + durStr;
        const key = 'passign:' + row.id + ':' + e.code + ':' + sig;
        const href = '#planning/allocations/' + row.period;
        const subject = 'Project assignment: ' + label + ' (' + pct + '%, ' + row.period + ')';
        const summary = 'You are assigned to ' + label + ' at ' + pct + '% (' + startLbl + ', ' + durStr + (skillsStr ? ', ' + skillsStr : '') + ')' + (owner ? ' — planned by ' + owner : '') + '. Open My Allocation to review.';
        const body = 'Hello ' + e.name + ',\n\nYou have been assigned to a public active project plan:\n\n' +
          '- Project: ' + label + '\n' +
          '- Allocation: ' + pct + '%\n' +
          '- Schedule: ' + startLbl + ' (' + durStr + ')\n' +
          (skillsStr ? '- Skill(s): ' + skillsStr + '\n' : '') +
          (owner ? '- Plan owner: ' + owner + '\n' : '') +
          link(href);
        out.push({ key, to: [e.email], subject, href, summary, body });
      }
    } catch (_) { /* plan tables absent in minimal DBs */ }
    return out;
  }

  function scan() {
    const m = mode(); if (m === 'off') return { mode: 'off', queued: 0 };
    const tm = testMode();
    const baseKey = tm ? 'baseline_on_test' : 'baseline_on';
    const base = (m === 'on' || m === 'agent') && state(baseKey) == null;
    let n = 0;
    if (tm) {
      const admins = [...testAllow()];
      if (admins.length) {
        for (const ev of events()) {
          const orig = [...new Set((ev.to || []).filter(Boolean).map(x => String(x).trim().toLowerCase()))];
          if (!orig.length) continue;
          for (const adm of admins) {
            const redirected = !orig.includes(adm);
            const body = redirected ? '[Test mode redirect - originally for: ' + orig.join(', ') + ']\n\n' + ev.body : ev.body;
            n += queue(ev.key, adm, ev.subject, body, base ? 'skipped' : 'queued');
          }
        }
      }
    } else {
      for (const ev of events()) for (const to of new Set(ev.to.filter(Boolean).map(x => String(x).toLowerCase()))) n += queue(ev.key, to, ev.subject, ev.body, base ? 'skipped' : 'queued');
    }
    if (base) setState(baseKey, stamp());
    return { mode: m, queued: n, baseline: base };
  }

  const hdr = v => (/^[\x20-\x7e]*$/.test(v) ? v : '=?UTF-8?B?' + Buffer.from(v, 'utf8').toString('base64') + '?=');
  const message = r => ['From: ' + FROM(), 'To: ' + r.to_email, 'Subject: ' + hdr(r.subject), 'MIME-Version: 1.0', 'Content-Type: text/plain; charset=UTF-8', 'Content-Transfer-Encoding: 8bit', '', r.body, ''].join('\n');
  function sendOne(r) {
    return new Promise(resolve => {
      let done = false, tm = null, err = '';
      const fin = (ok, msg) => { if (done) return; done = true; if (tm) clearTimeout(tm); resolve({ ok, msg }); };
      let p;
      try { p = spawn(process.env.SKILL_SENDMAIL || 'sendmail', ['-i', r.to_email], { stdio: ['pipe', 'ignore', 'pipe'] }); } catch (e) { return resolve({ ok: false, msg: e.message }); }
      tm = setTimeout(() => { try { p.kill(); } catch (e) { /* ignore */ } fin(false, 'timeout after 30 s'); }, 30000);
      p.stderr.on('data', d => { err += d; });
      p.on('error', e => fin(false, e.message));
      p.on('close', c => fin(c === 0, c === 0 ? '' : 'exit ' + c + ' ' + err.trim().slice(0, 300)));
      p.stdin.on('error', () => { /* reported by close */ });
      p.stdin.end(message(r));
    });
  }
  function skipBlocked() {
    run("UPDATE mail_outbox SET status='skipped', last_error='opted out' WHERE status='queued' AND to_email IN (SELECT lower(email) FROM employee WHERE active=0 UNION SELECT lower(e.email) FROM mail_optout o JOIN employee e ON e.id=o.employee_id)");
    if (testMode()) {
      const allow = [...testAllow()];
      if (allow.length) run(`UPDATE mail_outbox SET status='skipped', last_error='test mode: admin only' WHERE status='queued' AND to_email NOT IN (${allow.map(() => '?').join(',')})`, ...allow);
      else run("UPDATE mail_outbox SET status='skipped', last_error='test mode: admin only' WHERE status='queued'");
    }
  }
  let busy = false;
  async function flush() {
    if (busy) return; busy = true;
    try {
      const m = mode(); if (m === 'off' || m === 'agent') return;   // agent mode: the queue is left for the agent
      skipBlocked();
      let lastId = 0, batch;
      while ((batch = all("SELECT * FROM mail_outbox WHERE status='queued' AND id>? ORDER BY id LIMIT 50", lastId)).length) for (const r of batch) {
        lastId = r.id;
        if (m === 'dry-run') {
          fs.mkdirSync(dir, { recursive: true });
          fs.writeFileSync(path.join(dir, String(r.id).padStart(5, '0') + '.eml'), message(r));
          run("UPDATE mail_outbox SET status='dry', sent_at=? WHERE id=?", stamp(), r.id);
        } else {
          const res = await sendOne(r);
          if (res.ok) run("UPDATE mail_outbox SET status='sent', sent_at=?, last_error=NULL WHERE id=?", stamp(), r.id);
          else run('UPDATE mail_outbox SET attempts=attempts+1, last_error=?, status=? WHERE id=?', res.msg, r.attempts + 1 >= 5 ? 'failed' : 'queued', r.id);
        }
      }
    } finally { busy = false; }
  }

  // ---- pull agent (SKILL_MAIL=agent): the server never sends; a script on a host that can send fetches the queued mails and reports the outcome
  let lastAgent = null;
  const token = () => {
    if (process.env.SKILL_MAIL_TOKEN) return process.env.SKILL_MAIL_TOKEN.trim();
    const f = process.env.SKILL_MAIL_TOKEN_FILE;
    if (f) { try { return fs.readFileSync(f, 'utf8').trim(); } catch (e) { return ''; } }
    return '';
  };
  function pending(limit) {
    lastAgent = stamp();
    skipBlocked();
    const lim = Math.max(1, Math.min(100, Number(limit) || 20));
    return { from: FROM(), mails: all("SELECT id, to_email, subject, attempts, body FROM mail_outbox WHERE status='queued' ORDER BY id LIMIT ?", lim).map(r => ({ id: r.id, to: r.to_email, subject: r.subject, attempts: r.attempts, raw: message(r) })) };
  }
  function result(items) {
    lastAgent = stamp();
    let sent = 0, failed = 0, requeued = 0, ignored = 0;
    for (const it of (Array.isArray(items) ? items.slice(0, 200) : [])) {
      const r = it ? one("SELECT id, attempts FROM mail_outbox WHERE id=? AND status='queued'", Number(it.id)) : null;
      if (!r) { ignored++; continue; }
      if (it.ok === true) { run("UPDATE mail_outbox SET status='sent', sent_at=?, last_error=NULL WHERE id=?", stamp(), r.id); sent++; }
      else {
        const dead = r.attempts + 1 >= 5;
        run('UPDATE mail_outbox SET attempts=attempts+1, last_error=?, status=? WHERE id=?', String(it.error || 'failed').slice(0, 300), dead ? 'failed' : 'queued', r.id);
        if (dead) failed++; else requeued++;
      }
    }
    return { ok: true, sent, failed, requeued, ignored };
  }

  let tick = null;
  function schedule(ms) {
    if (mode() === 'off' || tick) return;
    tick = setTimeout(async () => { tick = null; try { scan(); await flush(); } catch (e) { console.error('mail failed: ' + e.message); } }, ms || 3000);
    if (tick.unref) tick.unref();
  }
  function start() {
    if (mode() === 'off') return;
    console.log('Mail: ' + mode() + (mode() === 'dry-run' ? ' (files in ' + dir + ')' : mode() === 'agent' ? ' (mails are fetched by tools/mail_agent.js; token ' + (token() ? 'set' : 'MISSING') + ')' : ' (sendmail, from ' + FROM() + ')'));
    schedule(2000);
    const iv = setInterval(() => schedule(1), 60000); if (iv.unref) iv.unref();
  }
  function test(to) {
    const n = queue('test:' + Date.now() + ':' + Math.random(), to, 'Skill Dashboard test mail', 'This is a test mail from the Skill Dashboard (' + stamp() + '). If you can read it, sending works.', 'queued');
    flush();
    return n;
  }
  function status(limit) {
    const lim = Math.max(1, Math.min(500, Number(limit) || 50));
    const counts = {}; all('SELECT status, COUNT(*) c FROM mail_outbox GROUP BY status').forEach(r => { counts[r.status] = r.c; });
    return { mode: mode(), testMode: testMode(), testRecipients: testMode() ? [...testAllow()] : null, agentSeen: lastAgent, agentToken: !!token(), from: FROM(), baseUrl: BASE(), sendmail: process.env.SKILL_SENDMAIL || 'sendmail', dir, counts,
      optOut: all('SELECT e.code, e.name FROM mail_optout o JOIN employee e ON e.id=o.employee_id ORDER BY e.name'),
      recent: all('SELECT id, to_email, subject, status, attempts, last_error, created_at, sent_at FROM mail_outbox ORDER BY id DESC LIMIT ?', lim) };
  }
  return { mode, events, scan, flush, schedule, start, test, status, pending, result, token, dir };
}
module.exports = create;