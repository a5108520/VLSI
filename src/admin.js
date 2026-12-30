'use strict';
// Admin console API: skills, cycles, people, targets, level scale. Admin role only. Node built-ins only.
// Auth is still the ?as=<email> stub from server.js: NOT secure until SSO is connected.

const { rolesOf, hasRole, split: splitRoles, sqlHas, ALL: ALL_ROLES } = require('./roles.js');

function create(db, { HttpError, snapshot, mail, teams, auth }) {
  const err = (c, m) => new HttpError(c, m);
  const all = (s, ...p) => db.prepare(s).all(...p);
  const one = (s, ...p) => db.prepare(s).get(...p);
  const run = (s, ...p) => db.prepare(s).run(...p);
  const stamp = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16).replace('T', ' ');
  const r2 = v => Math.round(v * 100) / 100;
  const isDate = s => typeof s === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(s) && !isNaN(Date.parse(s));

  let txDepth = 0;   // re-entrant: the people import calls peopleAdd inside one transaction
  function tx(fn) {
    if (txDepth > 0) return fn();
    db.exec('BEGIN'); txDepth++;
    try { const r = fn(); db.exec('COMMIT'); return r; }
    catch (e) { try { db.exec('ROLLBACK'); } catch (_) { /* ignore */ } throw e; }
    finally { txDepth--; }
  }
  function audit(actor, action, object, before, after) {
    const id = Number(run('INSERT INTO audit_log(ts,actor,action,object,before,after) VALUES (?,?,?,?,?,?)',
      stamp(), actor, action, object, before == null ? null : String(before), after == null ? null : String(after)).lastInsertRowid);
    run('UPDATE audit_log SET version=? WHERE id=?', 'v' + id, id);
  }
  const needAdmin = me => { if (!hasRole(me, 'Admin')) throw err(403, 'Admin only'); };
  const isTestAdmin = me => process.env.SKILL_TEST_MODE === '1' && hasRole(me, 'Admin');
  const DOMAINS = (process.env.SKILL_EMAIL_DOMAINS || 'renesas.com').split(/[\s,;]+/).filter(Boolean).map(x => x.toLowerCase().replace(/^@/, ''));
  const openYear = () => { const r = one("SELECT MAX(year) y FROM cycle WHERE state='Open'"); return r && r.y != null ? r.y : null; };
  const nextYear = () => {
    const o = openYear(); if (o != null) return o + 1;
    const c = one("SELECT MAX(year) y FROM cycle WHERE state<>'Planned'"); if (c && c.y != null) return c.y + 1;
    const p = one('SELECT MIN(year) y FROM cycle'); return p && p.y != null ? p.y : new Date().getFullYear();   // empty database: the planned cycle is the next one
  };
  const activeSkills = y => all('SELECT id,code,name FROM skill WHERE active_from<=? AND (retired_from IS NULL OR retired_from>?) ORDER BY sort_order', y, y);
  const missingAssign = () => process.env.SKILL_TEST_MODE === '1'
    ? all("SELECT code FROM employee WHERE role='Engineer' AND active=1 AND (reviewer_id IS NULL OR approver_id IS NULL OR reviewer_id NOT IN (SELECT id FROM employee WHERE active=1) OR approver_id NOT IN (SELECT id FROM employee WHERE active=1)) ORDER BY code").map(r => r.code)
    : all("SELECT code FROM employee WHERE role='Engineer' AND active=1 AND (reviewer_id IS NULL OR approver_id IS NULL OR reviewer_id=id OR approver_id=id OR reviewer_id NOT IN (SELECT id FROM employee WHERE active=1) OR approver_id NOT IN (SELECT id FROM employee WHERE active=1)) ORDER BY code").map(r => r.code);

  // ---------- overview ----------
  function overview(me) {
    needAdmin(me);
    const sk = all('SELECT weight FROM skill WHERE retired_from IS NULL');
    const oy = openYear();
    return {
      openYear: oy, nextYear: nextYear(),
      skills: sk.length, subskills: one('SELECT COUNT(*) c FROM subskill WHERE retired=0').c,
      weightTotal: r2(sk.reduce((a, k) => a + k.weight, 0)),
      engineers: one("SELECT COUNT(*) c FROM employee WHERE role='Engineer' AND active=1").c,
      sections: one("SELECT COUNT(DISTINCT department || '/' || section) c FROM employee WHERE role='Engineer' AND active=1").c,
      missingAssignments: missingAssign().length,
      cycles: all('SELECT year,state FROM cycle ORDER BY year DESC'),
      pendingRequests: one("SELECT COUNT(*) c FROM change_request WHERE decision='Pending'").c,
      auditEntries: one('SELECT COUNT(*) c FROM audit_log').c,
    };
  }

  // ---------- skills and sub-skills ----------
  function skillsGet(me) {
    needAdmin(me);
    const subs = all('SELECT * FROM subskill ORDER BY id');
    return {
      openYear: openYear(), nextYear: nextYear(),
      skills: all('SELECT * FROM skill ORDER BY sort_order, id').map(k => ({
        id: k.id, code: k.code, name: k.name, weight: k.weight, activeFrom: k.active_from, retiredFrom: k.retired_from, retired: k.retired_from != null,
        subs: subs.filter(s => s.skill_id === k.id).map(s => ({ id: s.id, name: s.name, share: s.share, activeFrom: s.active_from, retired: !!s.retired })),
      })),
    };
  }
  function skillsSave(me, body) {
    needAdmin(me);
    if (!Array.isArray(body.skills) || !body.skills.length) throw err(400, 'skills list required');
    const pyrs = pastYearsOf(body.applyYears); let pastTouched = 0;   // names, weights and shares are also written into the skill tree stored by these closed years
    if (pyrs.length && !String(body.reason || '').trim()) throw err(400, 'a reason is required to change past years');
    const forPast = fn => pyrs.forEach(py => { pastTouched += Number(fn(py).changes); });
    const oy = openYear();
    if (oy != null && body.confirm !== true) throw err(409, 'confirmation required: cycle ' + oy + ' is running');
    const ny = nextYear(), cur = oy != null ? oy : ny - 1;
    const old = new Map(all('SELECT * FROM skill').map(k => [k.id, k]));
    const oldSubs = new Map(all('SELECT * FROM subskill').map(s => [s.id, s]));
    const num = (v, what, lo, hi) => { const n = Number(v); if (v === '' || v == null || !Number.isFinite(n) || n < lo || n > hi) throw err(400, what + ' must be a number between ' + lo + ' and ' + hi); return n; };
    const yearOf = (v, what) => { if (v === '' || v == null) return null; const n = Number(v); if (!Number.isInteger(n) || n < 2000 || n > ny) throw err(400, (what ? what + ': ' : '') + '"active from" must be a year between 2000 and ' + ny); return n; };
    const codes = new Set(); let wsum = 0;
    for (const o of old.values()) {
      if (o.retired_from == null && !body.skills.some(k => Number(k.id) === o.id)) throw err(400, 'skill ' + o.code + ' is missing; retire it instead of deleting');
    }
    body.skills.forEach(k => {
      const name = String(k.name || '').trim();
      if (!name || name.length > 60) throw err(400, 'skill name is required (max 60 characters)');
      const o = k.id != null ? old.get(Number(k.id)) : null;
      if (k.id != null && !o) throw err(404, 'unknown skill id ' + k.id);
      const want = String(k.code || '').trim().toUpperCase();
      const code = o ? (want || o.code) : want;   // Admin may rename the code of an existing skill
      if (!/^[A-Z0-9_]{2,8}$/.test(code)) throw err(400, 'skill code must be 2-8 letters, digits or _');
      if (code === 'AVG') throw err(400, 'AVG is reserved (it is the average column of the targets)');
      if (o && code !== o.code && one('SELECT id FROM skill WHERE code=? AND id<>?', code, o.id)) throw err(409, 'skill code ' + code + ' is already used by another skill (to swap two codes, rename one of them to a temporary code first)');
      if (codes.has(code)) throw err(400, 'duplicate skill code ' + code);
      codes.add(code);
      const retired = !!k.retired;
      if (o && o.retired_from != null && !retired && o.retired_from <= cur) throw err(409, code + ' was retired from cycle ' + o.retired_from + ' and cannot be restored');
      const w = num(k.weight, code + ' weight', 0, 100);
      const afY = yearOf(k.activeFrom, code); if (o && afY != null && afY > o.active_from && body.confirmRaise !== true) throw err(409, code + ': raising "active from" hides its results in earlier years (they stay in the database); confirm to continue');
      if (!retired) wsum += w;
      if (!Array.isArray(k.subs)) k.subs = [];
      let ssum = 0, sn = 0;
      k.subs.forEach(s => {
        const sname = String(s.name || '').trim();
        if (!sname) throw err(400, code + ': sub-skill name is required');
        if (s.id != null && !oldSubs.has(Number(s.id))) throw err(404, 'unknown sub-skill id ' + s.id);
        const sh = num(s.share, code + ' / ' + sname + ' share', 0, 100);
        const sa0 = yearOf(s.activeFrom, code + ' / ' + sname), sold0 = s.id != null ? oldSubs.get(Number(s.id)) : null;
        if (sold0 && sa0 != null && sa0 > sold0.active_from && body.confirmRaise !== true) throw err(409, code + ' / ' + sname + ': raising "active from" hides its results in earlier years (they stay in the database); confirm to continue');
        if (!s.retired) { ssum += sh; sn++; }
      });
      if (!retired && sn && Math.abs(ssum - 100) > 0.01) throw err(400, code + ': sub-skill shares total ' + r2(ssum) + '%, must be 100%');
    });
    if (Math.abs(wsum - 100) > 0.01) throw err(400, 'skill weights total ' + r2(wsum) + '%, must be 100%');

    return tx(() => {
      const changes = [];
      body.skills.forEach((k, i) => {
        const o = k.id != null ? old.get(Number(k.id)) : null;
        const name = String(k.name).trim(), w = Number(k.weight), retired = !!k.retired;
        let id, code;
        if (o) {
          id = o.id; code = o.code;
          const nc = String(k.code || '').trim().toUpperCase();
          if (nc && nc !== o.code) {   // the code is a key in targets and in the field of change requests: change all of them together
            run('UPDATE skill SET code=? WHERE id=?', nc, o.id);
            run('UPDATE target SET skill_code=? WHERE skill_code=?', nc, o.code);
            for (const p of ['final_level:', 'ld_plan:', 'ld_actual:']) run('UPDATE change_request SET field=? WHERE field=?', p + nc, p + o.code);
            changes.push([o.code + ' code', o.code, nc]);
            code = nc;
          }
          if (o.name !== name) { changes.push([code + ' name', o.name, name]); forPast(py => run('UPDATE cycle_skill SET name=? WHERE year=? AND skill_id=?', name, py, o.id)); }
          if (Number(o.weight) !== w) { changes.push([code + ' weight', o.weight + '%', w + '%']); forPast(py => run('UPDATE cycle_skill SET weight=? WHERE year=? AND skill_id=?', w, py, o.id)); }
          const afo = yearOf(k.activeFrom, code); if (afo != null && afo !== o.active_from) { run('UPDATE skill SET active_from=? WHERE id=?', afo, id); changes.push([code + ' active from', o.active_from, afo]); }
          let rf = o.retired_from;
          if (retired && rf == null) { rf = ny; changes.push([code + ' retired', 'active', 'retired from ' + ny]); }
          if (!retired && rf != null) { rf = null; changes.push([code + ' restored', 'retired', 'active']); }
          run('UPDATE skill SET name=?, weight=?, sort_order=?, retired=?, retired_from=? WHERE id=?', name, w, i + 1, rf == null ? 0 : 1, rf, id);
        } else {
          code = String(k.code).trim().toUpperCase();
          const afN = yearOf(k.activeFrom, code); const af = afN != null ? afN : ny;   // a new skill may start in a past year
          id = Number(run('INSERT INTO skill(code,name,weight,active_from,sort_order) VALUES (?,?,?,?,?)', code, name, w, af, i + 1).lastInsertRowid);
          old.set(id, { id, code, active_from: af });
          changes.push([code + ' added', '-', name + ' (' + w + '%, from ' + af + ')']);
        }
        const afN2 = yearOf(k.activeFrom, code); const subFrom = o ? ny : (afN2 != null ? afN2 : ny);
        k.subs.forEach(s => {
          const sn = String(s.name).trim(), sh = Number(s.share), sr = !!s.retired;
          const so = s.id != null ? oldSubs.get(Number(s.id)) : null;
          if (so) {
            if (so.skill_id !== id) throw err(400, 'sub-skill ' + so.name + ' belongs to another skill');
            const lab = code + ' / ' + so.name;
            if (so.name !== sn) { changes.push([lab + ' name', so.name, sn]); forPast(py => run('UPDATE cycle_subskill SET name=? WHERE year=? AND subskill_id=?', sn, py, so.id)); }
            if (Number(so.share) !== sh) { changes.push([lab + ' share', so.share + '%', sh + '%']); forPast(py => run('UPDATE cycle_subskill SET share=? WHERE year=? AND subskill_id=?', sh, py, so.id)); }
            if (!!so.retired !== sr) changes.push([lab + (sr ? ' retired' : ' restored'), sr ? 'active' : 'retired', sr ? 'retired' : 'active']);
            const saf = yearOf(s.activeFrom, lab); if (saf != null && saf !== so.active_from) { run('UPDATE subskill SET active_from=? WHERE id=?', saf, so.id); changes.push([lab + ' active from', so.active_from, saf]); }
            run('UPDATE subskill SET name=?, share=?, retired=? WHERE id=?', sn, sh, sr ? 1 : 0, so.id);
          } else {
            run('INSERT INTO subskill(skill_id,name,share,active_from,retired) VALUES (?,?,?,?,?)', id, sn, sh, (yearOf(s.activeFrom, '') != null ? yearOf(s.activeFrom, '') : subFrom), sr ? 1 : 0);
            changes.push([code + ' / ' + sn + ' added', '-', sh + '%']);
          }
        });
      });
      changes.forEach(c => audit(me.email, 'Changed skill tree', c[0], c[1], c[2]));
      if (pyrs.length && pastTouched) audit(me.email, 'Applied to past years', 'Skill tree', '-', pastTouched + ' stored rows in ' + pyrs.join(', ') + ' (' + String(body.reason).slice(0, 200) + ')');
      all("SELECT year FROM cycle WHERE state='Closed'").forEach(c => fillRows(c.year));   // a skill that now exists in a past year gets its (empty) cells there
      return { ok: true, changes: changes.length, nextYear: ny };
    });
  }

  // ---------- cycles ----------
  function cyclesGet(me) {
    needAdmin(me);
    const st = Object.fromEntries(all("SELECT year, SUM(status='Approved') ap, COUNT(*) n FROM assessment_status GROUP BY year").map(r => [r.year, r]));
    return {
      openYear: openYear(), missingAssignments: missingAssign(),
      cycles: all('SELECT * FROM cycle ORDER BY year DESC').map(c => ({
        year: c.year, state: c.state, goalDue: c.goal_due, selfDue: c.self_due, reviewDue: c.review_due, finalDue: c.final_due,
        approved: st[c.year] ? Number(st[c.year].ap) : 0, total: st[c.year] ? st[c.year].n : 0,
      })),
    };
  }
  function cyclesSave(me, body) {
    needAdmin(me);
    const c = one('SELECT * FROM cycle WHERE year=?', Number(body.year));
    if (!c) throw err(404, 'cycle not found');
    if (c.state === 'Closed') throw err(409, 'closed cycles are read-only');
    const f = { self_due: body.selfDue, review_due: body.reviewDue, final_due: body.finalDue };
    for (const [k, v] of Object.entries(f)) if (!isDate(v)) throw err(400, 'invalid date (use YYYY-MM-DD) for ' + k);
    if (!(f.self_due <= f.review_due && f.review_due <= f.final_due)) throw err(400, 'deadlines must be in order: self <= review <= final');
    const goalDue = body.goalDue === undefined ? (c.goal_due || f.self_due) : String(body.goalDue || '').trim();
    if (!isDate(goalDue)) throw err(400, 'invalid date (use YYYY-MM-DD) for goal_due');
    if (goalDue > f.self_due) throw err(400, 'the goal deadline must be on or before the self-evaluation deadline');
    f.goal_due = goalDue;
    if (c.state === 'Open' && body.confirm !== true) throw err(409, 'confirmation required: cycle ' + c.year + ' is running');
    return tx(() => {
      let n = 0;
      for (const [k, v] of Object.entries(f)) {
        if (c[k] !== v) { audit(me.email, 'Changed deadline', k.replace('_due', ' due') + ' ' + c.year, c[k], v); n++; }
      }
      run('UPDATE cycle SET self_due=?, review_due=?, final_due=?, goal_due=? WHERE year=?', f.self_due, f.review_due, f.final_due, f.goal_due, c.year); if (c.state === 'Open' && !c.goal_due && f.goal_due) { const back = one("SELECT COUNT(*) n FROM assessment_status WHERE year=? AND status='Draft' AND goal_done=1", c.year).n; if (back) { run("UPDATE assessment_status SET goal_done=0 WHERE year=? AND status='Draft' AND goal_done=1", c.year); audit(me.email, 'Goal step added to a running cycle', 'cycle ' + c.year, '-', back + ' engineers in Draft returned to the goal step'); } }
      return { ok: true, changed: n };
    });
  }
  function cyclesPlan(me) {
    needAdmin(me);
    const last = one('SELECT * FROM cycle ORDER BY year DESC LIMIT 1') || { year: new Date().getFullYear() - 1, self_due: null, review_due: null, final_due: null };
    const y = last.year + 1;
    const shift = s => (s ? String(y) + s.slice(4) : null);
    return tx(() => {
      run("INSERT INTO cycle(year,state,self_due,review_due,final_due,goal_due) VALUES (?,'Planned',?,?,?,?)", y, shift(last.self_due), shift(last.review_due), shift(last.final_due), shift(last.goal_due || last.self_due));
      audit(me.email, 'Planned cycle', 'Cycle ' + y, '-', 'Planned (deadlines copied from ' + last.year + ')');
      return { ok: true, year: y };
    });
  }
  function cyclesOpen(me, body) {
    needAdmin(me);
    const y = Number(body.year);
    const c = one('SELECT * FROM cycle WHERE year=?', y);
    if (!c || c.state !== 'Planned') throw err(409, 'only a planned cycle can be opened');
    if (openYear() != null) throw err(409, 'cycle ' + openYear() + ' is still open; close it first');
    if (!c.goal_due || !c.self_due || !c.review_due || !c.final_due) throw err(400, 'set all four deadlines first');
    const miss = missingAssign();
    if (miss.length) throw err(409, 'every engineer needs a reviewer and an approver (not themselves) before a cycle opens: ' + miss.join(', '));
    if (body.confirm !== true) throw err(409, 'confirmation required: opening ' + y + ' creates drafts for all engineers and adds 1 year of experience');
    const prev = one("SELECT MAX(year) y FROM cycle WHERE year<? AND state='Closed'", y).y;
    return tx(() => {
      run("UPDATE cycle SET state='Open' WHERE year=?", y);
      // freeze names, weights, shares and level labels for this cycle: later Admin edits apply from the next cycle
      run('INSERT OR REPLACE INTO cycle_skill(year,skill_id,name,weight) SELECT ?, id, name, weight FROM skill', y);
      run('INSERT OR REPLACE INTO cycle_subskill(year,subskill_id,name,share) SELECT ?, id, name, share FROM subskill', y);
      run('INSERT OR REPLACE INTO cycle_level(year,level,name,descriptor,evidence,color) SELECT ?, level, name, descriptor, evidence, color FROM level_scale', y);
      const engs = all("SELECT id FROM employee WHERE role='Engineer' AND active=1");
      const skills = activeSkills(y);
      const t = stamp();
      for (const e of engs) {
        run("INSERT OR IGNORE INTO assessment_status(employee_id,year,status,opened,updated_after_review,updated_at,goal_done) VALUES (?,?,'Draft',0,0,?,?)", e.id, y, t, c.goal_due ? 0 : 1);
        for (const k of skills) {
          const p = prev == null ? null : one('SELECT final_level, target_level FROM assessment WHERE employee_id=? AND year=? AND skill_id=?', e.id, prev, k.id);
          run('INSERT OR IGNORE INTO assessment(employee_id,year,skill_id,self_level,target_level) VALUES (?,?,?,?,?)', e.id, y, k.id, p && !c.goal_due ? p.final_level : null, p && !c.goal_due ? p.target_level : null);
          const subs = all('SELECT id, share FROM subskill WHERE skill_id=? AND active_from<=? AND retired=0 ORDER BY id', k.id, y);
          if (subs.length) {   // prefill sub-skill levels from last year's finals; the skill level is derived from them
            const lv = subs.map(b => { const q = prev == null || c.goal_due ? null : one('SELECT final_level lv FROM sub_assessment WHERE employee_id=? AND year=? AND subskill_id=?', e.id, prev, b.id); return q ? q.lv : null; });
            subs.forEach((b, i) => run('INSERT OR IGNORE INTO sub_assessment(employee_id,year,subskill_id,self_level) VALUES (?,?,?,?)', e.id, y, b.id, lv[i]));
            let S = 0, T = 0; subs.forEach((b, i) => { S += b.share * (lv[i] || 0); T += b.share; });
            run('UPDATE assessment SET self_level=? WHERE employee_id=? AND year=? AND skill_id=?', lv.some(v => v == null) ? null : Math.floor((2 * S + T) / (2 * T)), e.id, y, k.id);
          }
        }
      }
      run('UPDATE employee SET exp_years=exp_years+1 WHERE active=1 AND exp_years IS NOT NULL');
      if (prev != null && !one('SELECT 1 x FROM target WHERE year=?', y)) {
        run('INSERT INTO target(year,scope,skill_code,value) SELECT ?, scope, skill_code, value FROM target WHERE year=?', y, prev);
      }
      audit(me.email, 'Opened cycle', 'Cycle ' + y, 'Planned', 'Open (' + engs.length + ' engineers)');
      return { ok: true, year: y, engineers: engs.length };
    });
  }
  function cyclesClose(me, body) {
    needAdmin(me);
    const y = Number(body.year);
    const c = one('SELECT * FROM cycle WHERE year=?', y);
    if (!c || c.state !== 'Open') throw err(409, 'only an open cycle can be closed');
    if (String(body.confirmYear) !== String(y)) throw err(400, 'type the year ' + y + ' to confirm');
    return tx(() => {
      const left = one("SELECT COUNT(*) c FROM assessment_status WHERE year=? AND status<>'Approved'", y).c;
      const canc = run("UPDATE change_request SET decision='Cancelled', decided_at=?, decision_comment='Cycle closed' WHERE year=? AND decision='Pending'", stamp(), y).changes;
      run("UPDATE cycle SET state='Closed' WHERE year=?", y);
      // freeze the people data of this year: closed years read only from cycle_employee
      run('INSERT OR REPLACE INTO cycle_employee(year,employee_id,name,email,section,department,manager_email,exp_years,role,extra_roles,reviewer_id,approver_id,backup_approver_id,active) SELECT ?, id, name, email, section, department, manager_email, exp_years, role, extra_roles, reviewer_id, approver_id, backup_approver_id, active FROM employee', y);
      audit(me.email, 'Closed cycle', 'Cycle ' + y, 'Open', 'Closed (' + left + ' not approved, ' + canc + ' requests cancelled)');
      return { ok: true, notApproved: left, cancelledRequests: Number(canc) };
    });
  }

  // ---------- people / assignments ----------
  // body.roles (array) or the old single body.role -> { roles (ordered), role (primary), extra (comma separated) }, or null when neither is given
  const parseRoles = b => {
    let r = b.roles !== undefined ? b.roles : (b.role !== undefined ? [b.role] : null);
    if (r === null) return null;
    if (!Array.isArray(r)) r = [r];
    r = r.map(String);
    if (!r.length || r.some(x => !ALL_ROLES.includes(x))) throw err(400, 'unknown role');
    return splitRoles(r);
  };
  function peopleGet(me) {
    needAdmin(me);
    const pwMap = auth ? auth.statusMap() : new Map();
    const people = all(`SELECT e.*, r.email rev, a.email app, b.email bak FROM employee e
      LEFT JOIN employee r ON r.id=e.reviewer_id LEFT JOIN employee a ON a.id=e.approver_id LEFT JOIN employee b ON b.id=e.backup_approver_id
      WHERE e.active=1 ORDER BY e.section, e.code`).map(e => {
      const pw = pwMap.get(String(e.email || '').toLowerCase());
      const pwStatus = !pw ? 'unset' : pw.lockedUntil ? 'locked' : pw.mustChange ? 'temp' : 'set';
      return {
        code: e.code, name: e.name, email: e.email, role: e.role, roles: rolesOf(e), adminOnly: rolesOf(e).length === 1 && rolesOf(e)[0] === 'Admin', section: e.section, department: e.department || 'Default', exp: e.exp_years,
        reviewer: e.rev, approver: e.app, backup: e.bak,
        pwStatus, lockedUntil: pw && pw.lockedUntil ? pw.lockedUntil : null,
        problem: e.role === 'Engineer' && (!e.rev || !e.app || e.reviewer_id === e.id || e.approver_id === e.id),
        sameReviewerApprover: e.reviewer_id != null && e.reviewer_id === e.approver_id,
      };
    });
    return {
      people,
      authMode: auth ? auth.mode() : 'email',
      allRoles: ALL_ROLES, pastYears: closedYears(), inactive: all('SELECT code,name,email,role,section FROM employee WHERE active=0 ORDER BY name'), placeholderCount: one("SELECT COUNT(*) c FROM employee WHERE active=1 AND lower(email) LIKE '%@example.com'").c, domains: DOMAINS,
      reviewers: isTestAdmin(me)
        ? all('SELECT email,name FROM employee WHERE active=1 ORDER BY name').map(r => r.email)
        : all("SELECT email,name FROM employee WHERE active=1 AND NOT (role='Admin' AND extra_roles='') ORDER BY name").map(r => r.email),
      approvers: isTestAdmin(me)
        ? all("SELECT email,name FROM employee WHERE active=1 AND (" + sqlHas('Approver') + " OR " + sqlHas('DeptHead') + " OR " + sqlHas('Admin') + ") ORDER BY name").map(r => r.email)
        : all("SELECT email,name FROM employee WHERE active=1 AND (" + sqlHas('Approver') + " OR " + sqlHas('DeptHead') + ") ORDER BY name").map(r => r.email),
    };
  }
  function teamScope(me) {
    const isHead = hasRole(me, 'DeptHead');
    const isMgr = hasRole(me, 'Approver') && !!me.section && me.section !== 'All';
    if (!isHead && !isMgr) throw err(403, 'only department heads and section managers can manage their team');
    const dept = me.department || 'Default';
    const section = isHead ? null : me.section;
    const allowedRoles = isHead ? ['Engineer', 'Reviewer', 'Approver'] : ['Engineer', 'Reviewer'];
    const lockedRoles = ALL_ROLES.filter(r => !allowedRoles.includes(r));
    const canManage = emp => {
      if ((emp.department || 'Default') !== dept) return false;
      if (section && emp.section !== section) return false;
      const rr = rolesOf(emp);
      if (rr.includes('Admin')) return false;
      if (!isHead && rr.includes('DeptHead')) return false;
      if (isHead && emp.id !== me.id && rr.includes('DeptHead')) return false;
      return true;
    };
    return { isHead, dept, section, allowedRoles, lockedRoles, canManage };
  }
  function myTeamGet(me) {
    const sc = teamScope(me);
    const people = all(`SELECT e.*, r.email rev, a.email app, b.email bak FROM employee e
      LEFT JOIN employee r ON r.id=e.reviewer_id LEFT JOIN employee a ON a.id=e.approver_id LEFT JOIN employee b ON b.id=e.backup_approver_id
      WHERE e.active=1 ORDER BY e.section, e.code`).filter(sc.canManage).map(e => ({
      code: e.code, name: e.name, email: e.email, role: e.role, roles: rolesOf(e), adminOnly: false, isSelf: e.id === me.id, section: e.section, department: e.department || 'Default', exp: e.exp_years,
      reviewer: e.rev, approver: e.app, backup: e.bak,
      problem: e.role === 'Engineer' && (!e.rev || !e.app || e.reviewer_id === e.id || e.approver_id === e.id),
      sameReviewerApprover: e.reviewer_id != null && e.reviewer_id === e.approver_id,
    }));
    const inactive = all('SELECT * FROM employee WHERE active=0 ORDER BY name').filter(e => {
      if ((e.department || 'Default') !== sc.dept) return false;
      if (sc.section && e.section !== sc.section) return false;
      const rr = rolesOf(e);
      if (rr.includes('Admin')) return false;
      if (!sc.isHead && rr.includes('DeptHead')) return false;
      return true;
    }).map(e => ({ code: e.code, name: e.name, email: e.email, role: e.role, section: e.section, department: e.department || 'Default' }));
    const reviewers = all("SELECT email,name FROM employee WHERE active=1 AND COALESCE(department,'Default')=? AND NOT (role='Admin' AND extra_roles='') ORDER BY name", sc.dept).map(r => r.email);
    const approvers = all("SELECT email,name FROM employee WHERE active=1 AND COALESCE(department,'Default')=? AND (" + sqlHas('Approver') + " OR " + sqlHas('DeptHead') + ") ORDER BY name", sc.dept).map(r => r.email);
    return {
      scope: { isHead: sc.isHead, department: sc.dept, section: sc.section, allowedRoles: sc.allowedRoles, lockedRoles: sc.lockedRoles },
      people, inactive, allRoles: ALL_ROLES, domains: DOMAINS, reviewers, approvers,
    };
  }
  function peopleSave(me, body, opts) {
    const sc = opts && opts.scope ? opts.scope : null;
    if (!sc) needAdmin(me);
    const e = one('SELECT * FROM employee WHERE code=? AND active=1', String(body.code || ''));
    if (!e) throw err(404, 'person not found');
    if (sc && !sc.canManage(e)) throw err(403, 'you can only manage people in your own ' + (sc.section ? 'section' : 'department'));
    if (sc && pastYearsOf(body.applyYears).length) throw err(403, 'only Admin can edit past years');
    // Admin rows: name, role and section can be edited; assignments cannot (checked below)
    const next = { name: e.name, email: e.email, code: e.code, role: e.role, extra_roles: e.extra_roles || '', section: e.section, department: e.department || 'Default', reviewer_id: e.reviewer_id, approver_id: e.approver_id, backup_approver_id: e.backup_approver_id, exp_years: e.exp_years };
    if (body.department !== undefined) { const dp = String(body.department || '').trim(); if (!dp || dp.length > 40) throw err(400, 'department is required (max 40 characters)'); next.department = dp; }
    if (sc && next.department !== sc.dept) throw err(403, 'you can only manage people in department ' + sc.dept);
    const ta = !sc && isTestAdmin(me);
    const find = (email, label, roles) => {
      const v = String(email || '').trim().toLowerCase();
      if (!v) return null;
      const p = one('SELECT * FROM employee WHERE lower(email)=? AND active=1', v);
      if (!p) throw err(400, label + ' ' + v + ' not found');
      if (!ta && p.id === e.id) throw err(400, 'nobody can be their own ' + label);
      if (!(ta && p.id === me.id) && (p.department || 'Default') !== next.department) throw err(400, label + ' must be in department ' + next.department + ' (cross-department review is not allowed)');
      const pr = rolesOf(p);
      if (!(ta && (p.id === me.id || pr.includes('Admin')))) {
        if (pr.length === 1 && pr[0] === 'Admin') throw err(400, 'Admin has no scoring rights and cannot be ' + label + ' (give the person another role too)');
        if (roles && !roles.some(r => pr.includes(r))) throw err(400, label + ' must have role ' + roles.join(' or '));
      }
      return p.id;
    };
    if (body.reviewerEmail !== undefined) next.reviewer_id = find(body.reviewerEmail, 'reviewer');
    if (body.approverEmail !== undefined) next.approver_id = find(body.approverEmail, 'approver', ['Approver', 'DeptHead']);
    if (body.backupEmail !== undefined) next.backup_approver_id = find(body.backupEmail, 'backup approver', ['Approver', 'DeptHead']);
    if (next.backup_approver_id != null && next.backup_approver_id === next.approver_id) throw err(400, 'the backup approver must differ from the approver');
    if (body.expYears !== undefined) {
      if (body.expYears === null || body.expYears === '') next.exp_years = null;
      else { const n = Number(body.expYears); if (!Number.isInteger(n) || n < 0 || n > 60) throw err(400, 'experience must be 0-60 whole years'); next.exp_years = n; }
    }
    const warns = [];
    if (body.email !== undefined) {
      const ne = String(body.email || '').trim().toLowerCase();
      if (ne && ne !== String(e.email).toLowerCase()) {
        if (!/^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$/.test(ne)) throw err(400, 'invalid email');
        if (!DOMAINS.includes(ne.slice(ne.lastIndexOf('@') + 1))) throw err(400, 'email must end with ' + DOMAINS.map(x => '@' + x).join(' or '));
        if (one('SELECT 1 x FROM employee WHERE lower(email)=? AND id<>?', ne, e.id)) throw err(409, 'this email is already used by another person');
        next.email = ne;
      }
    }
    if (body.newCode !== undefined) {
      const nc = String(body.newCode || '').trim().toUpperCase();
      if (nc && nc !== e.code) {
        if (!/^[A-Z0-9_-]{1,12}$/.test(nc)) throw err(400, 'code must be 1-12 letters, digits, _ or -');
        if (one('SELECT 1 x FROM employee WHERE code=? AND id<>?', nc, e.id)) throw err(409, 'this code is already used by another person');
        next.code = nc;
      }
    }
    if (body.name !== undefined) { const nm = String(body.name || '').trim(); if (!nm || nm.length > 60) throw err(400, 'name is required (max 60 characters)'); next.name = nm; }
    const cur = rolesOf(e), pr = parseRoles(body);
    let nroles = cur;
    if (pr) { nroles = pr.roles; next.role = pr.role; next.extra_roles = pr.extra; }
    if (sc && pr) {
      for (const r of sc.lockedRoles) {
        if (nroles.includes(r) !== cur.includes(r)) throw err(403, 'only Admin can grant or remove the ' + r + ' role');
      }
    }
    const rolesChanged = nroles.join(',') !== cur.join(',');
    const qualApp = nroles.includes('Approver') || nroles.includes('DeptHead'), qualRev = nroles.some(r => r !== 'Admin');   // Admin ALONE cannot review or approve
    const adminOnly = nroles.length === 1 && nroles[0] === 'Admin', wasAdminOnly = cur.length === 1 && cur[0] === 'Admin';
    if (rolesChanged) {
      if (me.id === e.id && body.force !== true) throw err(409, 'you cannot change your own roles unless you confirm it');
      const dep = one('SELECT COUNT(*) c FROM employee WHERE active=1 AND id<>? AND (approver_id=? OR backup_approver_id=?)', e.id, e.id, e.id).c;
      const rvc = one('SELECT COUNT(*) c FROM employee WHERE active=1 AND id<>? AND reviewer_id=?', e.id, e.id).c;
      if (!qualApp && dep && body.force !== true) throw err(409, e.name + ' is still the approver or backup of ' + dep + ' people; reassign them before the roles change to ' + nroles.join('+'));
      if (!qualRev && rvc && body.force !== true) throw err(409, e.name + ' is still the reviewer of ' + rvc + ' people; reassign them first (Admin alone has no scoring rights)');
    }
    const glob = nroles.every(r => r === 'DeptHead' || r === 'Admin');   // a section is only dropped when every role is global
    if (glob) next.section = 'All';
    else {
      if (body.section !== undefined) next.section = String(body.section || '').trim().toUpperCase();
      if (sc && sc.section && next.section !== sc.section) throw err(403, 'you can only manage people in section ' + sc.section);
      if ((rolesChanged || next.section !== e.section) && (!/^[A-Z0-9_-]{1,10}$/.test(next.section) || next.section === 'ALL')) throw err(400, 'section is required (letters or digits, max 10)');
    }
    if (nroles.includes('Approver') && (!cur.includes('Approver') || next.section !== e.section || next.department !== e.department) && body.force !== true && one("SELECT id FROM employee WHERE active=1 AND " + sqlHas('Approver') + " AND section=? AND department=? AND id<>?", next.section, next.department, e.id)) throw err(409, 'section ' + next.section + ' of department ' + next.department + ' already has a manager (one per section)');
    if (adminOnly) {
      if (wasAdminOnly && ['reviewerEmail', 'approverEmail', 'backupEmail'].some(k => String(body[k] || '').trim() !== '')) throw err(400, 'admin accounts have no assignments');
      next.reviewer_id = null; next.approver_id = null; next.backup_approver_id = null;
    }
    if (nroles.includes('Engineer') && !cur.includes('Engineer') && (next.reviewer_id == null || next.approver_id == null)) warns.push('set the reviewer and approver before a cycle opens');
    if (nroles.includes('Engineer') && next.section !== e.section && cur.includes('Engineer') && body.reviewerEmail === undefined && body.approverEmail === undefined) warns.push('the section changed: check the reviewer and approver');
    const changed = Object.keys(next).filter(k => next[k] !== e[k]);
    if (!changed.length) return { ok: true, changed: 0 };
    if (changed.some(k => !['exp_years', 'name'].includes(k)) && !String(body.reason || '').trim()) throw err(400, 'a reason is required to change assignments');
    const em = id => (id == null ? null : one('SELECT email FROM employee WHERE id=?', id).email);
    const lab = { name: 'name', email: 'email', code: 'code', role: 'role', section: 'section', department: 'department', reviewer_id: 'reviewer', approver_id: 'approver', backup_approver_id: 'backup approver', exp_years: 'experience' };
    return tx(() => {
      run('UPDATE employee SET name=?, role=?, extra_roles=?, section=?, department=?, reviewer_id=?, approver_id=?, backup_approver_id=?, exp_years=?, email=?, code=? WHERE id=?', next.name, next.role, next.extra_roles, next.section, next.department, next.reviewer_id, next.approver_id, next.backup_approver_id, next.exp_years, next.email, next.code, e.id);
      if (next.email !== e.email) {
        run('UPDATE employee SET manager_email=? WHERE lower(manager_email)=lower(?)', next.email, e.email);
        if (auth) auth.renameEmail(e.email, next.email);
      }
      // apply the same change to the people rows stored by the chosen past years (name, email, department, section, reviewer, approver, backup; role and experience are specific to a year)
      let pastRows = 0; const pyrs = pastYearsOf(body.applyYears);
      if (pyrs.length) {
        if (!String(body.reason || '').trim()) throw err(400, 'a reason is required to change past years');
        const pmap = { name: 'name', email: 'email', department: 'department', section: 'section', reviewer_id: 'reviewer_id', approver_id: 'approver_id', backup_approver_id: 'backup_approver_id' };
        const pcols = Object.keys(pmap).filter(k => changed.includes(k));
        for (const y of pyrs) {
          if (pcols.length) pastRows += Number(run('UPDATE cycle_employee SET ' + pcols.map(k => pmap[k] + '=?').join(', ') + ' WHERE year=? AND employee_id=?', ...pcols.map(k => next[k]), y, e.id).changes);
          if (next.email !== e.email) run('UPDATE cycle_employee SET manager_email=? WHERE year=? AND lower(manager_email)=lower(?)', next.email, y, e.email);
        }
        if (pcols.length) audit(me.email, 'Applied to past years', e.name, pcols.join(', '), pyrs.join(', ') + ' (' + String(body.reason).slice(0, 200) + ')');
      }   // engineers point to their manager by email
      if (rolesChanged) {   // assignments that pointed to this person and no longer fit the new role are removed (the Admin confirmed it)
        let cleared = 0;
        if (!qualApp) cleared += Number(run('UPDATE employee SET approver_id=NULL WHERE approver_id=? AND id<>?', e.id, e.id).changes) + Number(run('UPDATE employee SET backup_approver_id=NULL WHERE backup_approver_id=? AND id<>?', e.id, e.id).changes);
        if (!qualRev) cleared += Number(run('UPDATE employee SET reviewer_id=NULL WHERE reviewer_id=? AND id<>?', e.id, e.id).changes);
        if (cleared) { audit(me.email, 'Cleared assignments', e.name, '-', cleared + ' assignment(s) that pointed to this person were removed (roles ' + cur.join('+') + ' -> ' + nroles.join('+') + ')'); warns.push(cleared + ' assignment(s) now need a new reviewer or approver'); }
      }
      if (rolesChanged || next.section !== e.section) {   // keep each engineer's manager = the manager of the section; closed years keep their own snapshot
        syncManagers();
        if (next.section === 'All') run('UPDATE employee SET manager_email=NULL WHERE id=?', e.id);
        const oy = openYear();
        if (nroles.includes('Engineer') && !cur.includes('Engineer') && oy != null) run("INSERT OR IGNORE INTO assessment_status(employee_id,year,status,opened,updated_after_review,updated_at) VALUES (?,?,'Draft',0,0,?)", e.id, oy, stamp());
      }
      syncManagers();
      if (rolesChanged) audit(me.email, 'Changed role', e.name, cur.join('+'), nroles.join('+') + (body.reason ? ' (' + String(body.reason).slice(0, 200) + ')' : ''));
      changed.filter(k => k !== 'role' && k !== 'extra_roles').forEach(k => {
        const idc = /_id$/.test(k);
        audit(me.email, 'Changed ' + lab[k], e.name, idc ? em(e[k]) : e[k], (idc ? em(next[k]) : next[k]) + (body.reason && idc ? ' (' + String(body.reason).slice(0, 200) + ')' : ''));
      });
      return { ok: true, changed: changed.length, pastRows,
        warning: [next.reviewer_id != null && next.reviewer_id === next.approver_id ? 'Reviewer and approver are the same person; the department head will approve' : null].concat(warns).filter(Boolean).join('. ') || null };
    });
  }

  // ---------- add / deactivate people ----------
  // Bulk edit: the same rules and audit entries as peopleSave for every row, in ONE transaction (all or nothing). One reason for all rows.
function peopleSaveBulk(me, body, opts) {
  const sc = opts && opts.scope ? opts.scope : null;
  if (!sc) needAdmin(me);
  const items = Array.isArray(body.items) ? body.items : null;
  if (!items || !items.length) throw err(400, 'items list required');
  if (items.length > 200) throw err(400, 'too many people (max 200)');
  if (!String(body.reason || '').trim()) throw err(400, 'a reason is required');
  const codes = items.map(i => String((i && i.code) || ''));
  if (new Set(codes).size !== codes.length) throw err(400, 'the same person is listed twice');
  return tx(() => {
    let saved = 0; const warns = [];
    for (const it of items) {
      try {
        const r = peopleSave(me, { ...it, reason: body.reason, force: body.force === true, applyYears: body.applyYears }, opts);
        if (r.changed) saved++;
        if (r.warning) warns.push(it.code + ': ' + r.warning);
      } catch (e) { e.message = String(it.code) + ': ' + e.message; throw e; }
    }
    audit(me.email, 'Bulk edit of people', items.length + ' people', '-', saved + ' changed (' + String(body.reason).slice(0, 200) + ')');
    return { ok: true, saved, warning: warns.join('. ') || null };
  });
}
function peopleAdd(me, body, opts) {
    const sc = opts && opts.scope ? opts.scope : null;
    if (!sc) needAdmin(me);
    const email = String(body.email || '').trim().toLowerCase();
    if (!/^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$/.test(email)) throw err(400, 'invalid email');
    if (!DOMAINS.includes(email.slice(email.lastIndexOf('@') + 1))) throw err(400, 'email must end with ' + DOMAINS.map(x => '@' + x).join(' or '));
    const ex = one('SELECT active FROM employee WHERE lower(email)=?', email);
    if (ex) throw err(409, 'this email already exists' + (ex.active ? '' : ' (inactive: reactivate it instead)'));
    const name = String(body.name || '').trim();
    if (!name || name.length > 60) throw err(400, 'name is required (max 60 characters)');
    const parsed = parseRoles(body) || splitRoles(['Engineer']);
    if (sc) {
      const bad = parsed.roles.find(r => sc.lockedRoles.includes(r));
      if (bad) throw err(403, 'only Admin can assign the ' + bad + ' role');
    }
    const role = parsed.role, isEng = parsed.roles.includes('Engineer');
    const global = parsed.roles.every(r => r === 'DeptHead' || r === 'Admin');
    const department = String(body.department || '').trim() || (sc ? sc.dept : 'Default');
    if (department.length > 40) throw err(400, 'department: max 40 characters');
    if (sc && department !== sc.dept) throw err(403, 'you can only add people in department ' + sc.dept);
    const section = global ? 'All' : (String(body.section || '').trim().toUpperCase() || (sc && sc.section ? sc.section : ''));
    if (sc && sc.section && section !== sc.section) throw err(403, 'you can only add people in section ' + sc.section);
    if (!global && !/^[A-Z0-9_-]{1,10}$/.test(section)) throw err(400, 'section is required (letters or digits, max 10)');
    if (parsed.roles.includes('Approver') && one("SELECT id FROM employee WHERE active=1 AND " + sqlHas('Approver') + " AND section=? AND department=?", section, department)) throw err(409, 'section ' + section + ' of department ' + department + ' already has a manager (one per section)');
    let exp = null;
    if (body.expYears !== undefined && body.expYears !== null && body.expYears !== '') { exp = Number(body.expYears); if (!Number.isInteger(exp) || exp < 0 || exp > 60) throw err(400, 'experience must be 0-60 whole years'); }
    const taAdd = !sc && isTestAdmin(me);
    const findP = (v0, label, roles) => {
      const v = String(v0 || '').trim().toLowerCase(); if (!v) return null;
      const p = one('SELECT * FROM employee WHERE lower(email)=? AND active=1', v);
      if (!p) throw err(400, label + ' ' + v + ' not found (add that person first)');
      if (!(taAdd && p.id === me.id) && (p.department || 'Default') !== department) throw err(400, label + ' must be in department ' + department + ' (cross-department review is not allowed)');
      const pr = rolesOf(p);
      if (!(taAdd && (p.id === me.id || pr.includes('Admin')))) {
        if (pr.length === 1 && pr[0] === 'Admin') throw err(400, 'Admin has no scoring rights and cannot be ' + label + ' (give the person another role too)');
        if (roles && !roles.some(r => pr.includes(r))) throw err(400, label + ' must have role ' + roles.join(' or '));
      }
      return p.id;
    };
    let rev = null, app = null, bak = null; const warn = [];
    if (isEng) {
      rev = findP(body.reviewerEmail, 'reviewer');
      app = findP(body.approverEmail, 'approver', ['Approver', 'DeptHead']);
      if (app == null) { const m = all("SELECT id FROM employee WHERE active=1 AND " + sqlHas('Approver') + " AND section=? AND department=?", section, department); if (m.length === 1) app = m[0].id; }
      const head = one("SELECT id FROM employee WHERE active=1 AND department=? AND " + sqlHas('DeptHead') + " ORDER BY id LIMIT 1", department);
      if (head && head.id !== app) bak = head.id;
      if (rev == null) warn.push('no reviewer set'); if (app == null) warn.push('no approver set');
    }
    const secMgr = one("SELECT email FROM employee WHERE active=1 AND " + sqlHas('Approver') + " AND section=? AND department=?", section, department);
    const appRow = app != null ? one('SELECT email FROM employee WHERE id=?', app) : null;
    const manager = global ? null : (secMgr ? secMgr.email : appRow ? appRow.email : null);
    let base = email.split('@')[0].toUpperCase().replace(/[^A-Z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 12) || 'USER';
    let code = base, i = 1; while (one('SELECT 1 x FROM employee WHERE code=?', code)) code = base.slice(0, 9) + '_' + (++i);
    return tx(() => {
      const id = Number(run('INSERT INTO employee(code,name,email,section,department,manager_email,exp_years,role,extra_roles,reviewer_id,approver_id,backup_approver_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', code, name, email, section, department, manager, exp, role, parsed.extra, rev, app, bak).lastInsertRowid);
      const oy = openYear();
      if (isEng && oy != null) run("INSERT OR IGNORE INTO assessment_status(employee_id,year,status,opened,updated_after_review,updated_at) VALUES (?,?,'Draft',0,0,?)", id, oy, stamp());
      syncManagers();
      audit(me.email, 'Added user', name, '-', parsed.roles.join('+') + ' ' + email + (global ? '' : ', section ' + section));
      return { ok: true, code, warning: warn.length ? warn.join(', ') + '; set them in the table below before a cycle opens' : null };
    });
  }
  // Manager of every active engineer = their assigned approver (a section manager who is also an Engineer therefore reports to whoever approves them, normally the department head). No approver: empty. Nobody is their own manager.
  function syncManagers() {
    run("UPDATE employee SET manager_email=(SELECT a.email FROM employee a WHERE a.id=employee.approver_id) WHERE active=1 AND role='Engineer'");
    run("UPDATE employee SET manager_email=NULL WHERE active=1 AND role='Engineer' AND lower(manager_email)=lower(email)");
  }  // ---------- import people from a CSV file (Admin): preview with apply:false, then apply:true; all or nothing ----------
  function parseCsv(text) {
    text = String(text || '').replace(/^\uFEFF/, '');
    const first = text.split(/\r?\n/, 1)[0] || '';
    const sep = (first.match(/;/g) || []).length > (first.match(/,/g) || []).length ? ';' : ',';   // Excel in some locales writes ;
    const rows = []; let row = [], cur = '', q = false;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (q) { if (c === '"') { if (text[i + 1] === '"') { cur += '"'; i++; } else q = false; } else cur += c; }
      else if (c === '"') q = true;
      else if (c === sep) { row.push(cur); cur = ''; }
      else if (c === '\n' || c === '\r') { if (c === '\r' && text[i + 1] === '\n') i++; row.push(cur); cur = ''; rows.push(row); row = []; }
      else cur += c;
    }
    if (cur !== '' || row.length) { row.push(cur); rows.push(row); }
    return rows.filter(r => r.some(x => String(x).trim() !== ''));
  }
  function peopleImport(me, body) {
    needAdmin(me);
    const rows = parseCsv(body.csv);
    if (rows.length < 2) throw err(400, 'the file needs a header row and at least one person');
    if (rows.length > 501) throw err(400, 'too many rows (max 500 per file)');
    const norm = s => String(s || '').trim().toLowerCase().replace(/[^a-z]/g, '');
    const alias = { email: 'email', mail: 'email', name: 'name', fullname: 'name', role: 'roles', roles: 'roles', section: 'section', sec: 'section', department: 'department', dept: 'department', exp: 'exp', expyears: 'exp', experience: 'exp', reviewer: 'reviewer', revieweremail: 'reviewer', approver: 'approver', approveremail: 'approver' };
    const head = rows[0].map(h => alias[norm(h)] || null);
    if (!head.includes('email') || !head.includes('name')) throw err(400, 'the header row needs the columns email and name (optional: roles, department, section, exp_years, reviewer, approver)');
    const results = []; let added = 0, skipped = 0, failed = 0;
    const stop = {};   // thrown to roll back a preview (or a file with errors); carries the report
    try {
      return tx(() => {
        rows.slice(1).forEach((cells, i) => {
          const o = {}; head.forEach((k, j) => { if (k) o[k] = String(cells[j] == null ? '' : cells[j]).trim(); });
          const email = (o.email || '').toLowerCase(), line = i + 1;
          if (email && one('SELECT 1 x FROM employee WHERE lower(email)=?', email)) { skipped++; results.push({ line, email, status: 'skipped', message: 'already exists' }); return; }
          try {
            const roles = (o.roles || 'Engineer').split(/[+;,|\s]+/).filter(Boolean).map(x => ALL_ROLES.find(a => a.toLowerCase() === x.toLowerCase()) || x);
            const r = peopleAdd(me, { email, name: o.name, roles, section: o.section, department: o.department, expYears: o.exp, reviewerEmail: o.reviewer, approverEmail: o.approver });
            added++; results.push({ line, email, status: 'ok', code: r.code, message: r.warning || '' });
          } catch (e) { failed++; results.push({ line, email, status: 'error', message: e.message }); }
        });
        const rep = { ok: true, added, skipped, failed, results };
        if (body.apply !== true || failed) { stop.rep = { ...rep, applied: false }; throw stop; }
        audit(me.email, 'Imported people', 'CSV import', '-', added + ' added, ' + skipped + ' skipped');
        return { ...rep, applied: true };
      });
    } catch (e) { if (e === stop) return stop.rep; throw e; }
  }
  function autoOptOut(id) {
    run('INSERT OR IGNORE INTO mail_optout(employee_id) VALUES (?)', id);
    run("UPDATE mail_outbox SET status='skipped', last_error='deactivated' WHERE status='queued' AND to_email IN (SELECT lower(email) FROM employee WHERE id=?)", id);
    if (teams) teams.setOptOut(id, true);
  }
  function peopleActive(me, body, opts) {
    const sc = opts && opts.scope ? opts.scope : null;
    if (!sc) needAdmin(me);
    const e = one('SELECT * FROM employee WHERE code=?', String(body.code || ''));
    if (!e) throw err(404, 'person not found');
    if (sc) {
      if ((e.department || 'Default') !== sc.dept || (sc.section && e.section !== sc.section)) throw err(403, 'you can only manage people in your own ' + (sc.section ? 'section' : 'department'));
      const rr = rolesOf(e);
      if (rr.includes('Admin') || (!sc.isHead && rr.includes('DeptHead')) || (sc.isHead && e.id !== me.id && rr.includes('DeptHead'))) throw err(403, 'you cannot change this account');
    }
    const on = body.active === true;
    if (on === !!e.active) return { ok: true, changed: 0 };
    if (sc && !on && e.id === me.id) throw err(409, 'you cannot deactivate yourself');
    if (!on) {
      const n = one('SELECT COUNT(*) c FROM employee WHERE active=1 AND id<>? AND (reviewer_id=? OR approver_id=? OR backup_approver_id=?)', e.id, e.id, e.id, e.id).c;
      if (n) throw err(409, e.name + ' is still the reviewer, approver or backup of ' + n + ' people; reassign them first');
    } else if (hasRole(e, 'Approver') && one("SELECT id FROM employee WHERE active=1 AND " + sqlHas('Approver') + " AND section=? AND department=? AND id<>?", e.section, e.department, e.id)) throw err(409, 'section ' + e.section + ' of department ' + e.department + ' already has a manager (one per section)');
    return tx(() => {
      run('UPDATE employee SET active=? WHERE id=?', on ? 1 : 0, e.id);
      if (!on) { autoOptOut(e.id); if (auth) auth.revokeUser(e.email); }
      syncManagers();
      const oy = openYear();
      if (on && e.role === 'Engineer' && oy != null) run("INSERT OR IGNORE INTO assessment_status(employee_id,year,status,opened,updated_after_review,updated_at) VALUES (?,?,'Draft',0,0,?)", e.id, oy, stamp());
      audit(me.email, on ? 'Reactivated user' : 'Deactivated user', e.name, on ? 'inactive' : 'active', on ? 'active' : 'inactive');
      return { ok: true, changed: 1 };
    });
  }
  function peopleDeactivateDomain(me, body) {
    needAdmin(me);
    const dom = String(body.domain || '').trim().toLowerCase().replace(/^@/, '');
    if (!/^[a-z0-9.-]+\.[a-z]{2,}$/.test(dom)) throw err(400, 'invalid domain');
    if (String(body.confirm || '') !== 'DEACTIVATE ' + dom) throw err(400, 'type "DEACTIVATE ' + dom + '" to confirm');
    if (me.id > 0 && String(me.email).toLowerCase().endsWith('@' + dom)) throw err(409, 'you cannot deactivate your own domain');
    return tx(() => {
      const ids = all('SELECT id, email FROM employee WHERE active=1 AND lower(email) LIKE ?', '%@' + dom);
      const n = Number(run('UPDATE employee SET active=0 WHERE active=1 AND lower(email) LIKE ?', '%@' + dom).changes);
      for (const r of ids) { autoOptOut(r.id); if (auth) auth.revokeUser(r.email); }
      const orphans = one("SELECT COUNT(*) c FROM employee WHERE role='Engineer' AND active=1 AND (reviewer_id IN (SELECT id FROM employee WHERE active=0) OR approver_id IN (SELECT id FROM employee WHERE active=0))").c;
      audit(me.email, 'Deactivated users by domain', '@' + dom, '-', n + ' people');
      return { ok: true, deactivated: n, orphans };
    });
  }
  const targetsGet = (me, year) => { needAdmin(me); return targetsData(year); };
  function targetsData(year) {
    const codes = activeSkills(year).map(k => k.code).concat('AVG');
    // Scopes: Department (all), Dept:<name> for each non-Default department, then each section (plain name in Default, Department/Section elsewhere)
    const ds = all("SELECT DISTINCT department d, section s FROM employee WHERE role='Engineer' AND active=1 ORDER BY department, section");
    const scopes = ['Department'].concat([...new Set(ds.filter(r => r.d !== 'Default').map(r => 'Dept:' + r.d))], ds.map(r => (r.d === 'Default' ? r.s : r.d + '/' + r.s)));
    const cells = {}; scopes.forEach(s => { cells[s] = {}; });
    all('SELECT scope, skill_code, value FROM target WHERE year=?', year).forEach(r => { if (cells[r.scope]) cells[r.scope][r.skill_code] = r.value; });
    const cy = one('SELECT state FROM cycle WHERE year=?', year);
    return { year, state: cy ? cy.state : null, scopes, codes, cells, default: 3.5 };
  }
  // Section managers (Approver) set the target of their own section, the department head sets the Department target: same table as the Admin Targets tab
  const myScopes = me => { const s = [], dp = me.department && me.department !== 'Default' ? me.department : null; if (hasRole(me, 'DeptHead')) s.push(dp ? 'Dept:' + dp : 'Department'); if (hasRole(me, 'Approver') && me.section && me.section !== 'All') s.push(dp ? dp + '/' + me.section : me.section); return s; };
  const myScopesOrThrow = me => { const s = myScopes(me); if (!s.length) throw err(403, 'only section managers and the department head set targets here'); return s; };
  function myTargetsGet(me, year) {
    const sc = myScopesOrThrow(me), d = targetsData(year);
    const parents = { Department: d.cells.Department || {} };
    sc.forEach(s => { if (s.indexOf('/') > 0) { const dk = 'Dept:' + s.slice(0, s.indexOf('/')); if (d.cells[dk]) parents[dk] = d.cells[dk]; } });
    return { ...d, scopes: d.scopes.filter(s => sc.includes(s)), cells: Object.fromEntries(sc.filter(s => d.cells[s]).map(s => [s, d.cells[s]])), department: d.cells.Department || {}, parents, editable: d.state === 'Open' || d.state === 'Planned' };
  }
  function targetsSave(me, year, body, only) {
    if (!only) needAdmin(me);
    const y = Number(body.year) || year;
    const cy = one('SELECT state FROM cycle WHERE year=?', y);
    if (!cy) throw err(404, 'cycle not found');
    if (only && cy.state === 'Closed') throw err(409, 'this year is closed: ask Admin to change its targets');
    // Admin may set the targets of a closed (past) year too
    const g = targetsData(y);
    const pyrs = only ? [] : pastYearsOf(body.applyYears).filter(py => py !== y);   // the same cells are also written into these closed years
    if (pyrs.length && !String(body.reason || '').trim()) throw err(400, 'a reason is required to change past years');
    return tx(() => {
      let n = 0;
      if (body.copyFrom != null) {
        if (only) throw err(403, 'only Admin can copy targets');
        const from = Number(body.copyFrom);
        if (!from || from === y || !one('SELECT 1 x FROM target WHERE year=?', from)) throw err(400, 'nothing to copy from ' + body.copyFrom);
        run('DELETE FROM target WHERE year=?', y);
        n = Number(run('INSERT INTO target(year,scope,skill_code,value) SELECT ?, scope, skill_code, value FROM target WHERE year=?', y, from).changes);
        audit(me.email, 'Copied targets', 'Targets ' + y, '-', 'from ' + from + ' (' + n + ' cells)');
        return { ok: true, changed: n };
      }
      if (!Array.isArray(body.cells)) throw err(400, 'cells list required');
      for (const c of body.cells) {
        if (only && !only.includes(c.scope)) throw err(403, 'you can only set the target of ' + only.join(' and '));
        if (!g.scopes.includes(c.scope)) throw err(400, 'unknown scope ' + c.scope);
        if (!g.codes.includes(c.code)) throw err(400, 'unknown skill ' + c.code);
        const v = c.value === null || c.value === '' || c.value === undefined ? null : Math.round(Number(c.value) * 10) / 10;
        if (v !== null && !(v >= 1 && v <= 5)) throw err(400, 'target must be between 1 and 5');
        if (v === null && c.scope === 'Department' && c.code === 'AVG') throw err(400, 'AVG target on the All departments row is required');
        const before = g.cells[c.scope][c.code];
        if ((before === undefined ? null : before) === v) continue;
        if (v === null) run('DELETE FROM target WHERE year=? AND scope=? AND skill_code=?', y, c.scope, c.code);
        else run('INSERT INTO target(year,scope,skill_code,value) VALUES (?,?,?,?) ON CONFLICT(year,scope,skill_code) DO UPDATE SET value=excluded.value', y, c.scope, c.code, v);
        audit(me.email, 'Changed target', c.scope + ' ' + c.code + ' ' + y, before === undefined ? 'inherit' : before, v === null ? 'inherit' : v);
        for (const py of pyrs) {
          if (v === null) run('DELETE FROM target WHERE year=? AND scope=? AND skill_code=?', py, c.scope, c.code);
          else run('INSERT INTO target(year,scope,skill_code,value) VALUES (?,?,?,?) ON CONFLICT(year,scope,skill_code) DO UPDATE SET value=excluded.value', py, c.scope, c.code, v);
          audit(me.email, 'Changed target', c.scope + ' ' + c.code + ' ' + py, '-', (v === null ? 'inherit' : v) + ' (' + String(body.reason).slice(0, 200) + ')');
        }
        n++;
      }
      return { ok: true, changed: n };
    });
  }

  // ---------- level scale ----------
  const defsList = () => all('SELECT d.id, k.code skill, d.subskill_id subId, b.name sub, d.level, d.title, d.body FROM level_def d LEFT JOIN skill k ON k.id=d.skill_id LEFT JOIN subskill b ON b.id=d.subskill_id ORDER BY d.level DESC, d.sort_order, d.id');
  const scaleGet = me => { needAdmin(me); return { levels: all('SELECT level,name,descriptor,evidence,color FROM level_scale ORDER BY level DESC'), defs: defsList(), skills: all('SELECT code FROM skill WHERE retired_from IS NULL ORDER BY sort_order').map(k => k.code), subs: all('SELECT b.id, k.code skill, b.name FROM subskill b JOIN skill k ON k.id=b.skill_id WHERE b.retired=0 AND k.retired_from IS NULL ORDER BY k.sort_order, b.id') }; };
  // extra definition lines per level, for all skills or for one skill (the Admin sends the complete list: missing lines are deleted)
  function levelDefsSave(me, body) {
    needAdmin(me);
    if (!Array.isArray(body.defs)) throw err(400, 'defs list required');
    if (body.defs.length > 200) throw err(400, 'too many lines (max 200)');
    const skills = Object.fromEntries(all('SELECT id, code FROM skill').map(k => [k.code, k.id]));
    const rows = body.defs.map((d, i) => {
      const lv = Number(d.level); if (!Number.isInteger(lv) || lv < 1 || lv > 5) throw err(400, 'line ' + (i + 1) + ': level must be 1-5');
      const text = String(d.body || '').trim(); if (!text || text.length > 600) throw err(400, 'line ' + (i + 1) + ': text required (max 600 characters)');
      const title = String(d.title || '').trim(); if (title.length > 60) throw err(400, 'line ' + (i + 1) + ': title max 60 characters');
      const sc = String(d.skill || '').trim(); if (sc && !skills[sc]) throw err(400, 'line ' + (i + 1) + ': unknown skill ' + sc);
      const subId = d.subId ? Number(d.subId) : null; let sn = '';
      if (subId != null) { const b = one('SELECT skill_id, name FROM subskill WHERE id=?', subId); if (!sc) throw err(400, 'line ' + (i + 1) + ': choose the skill that the sub-skill belongs to'); if (!b || b.skill_id !== skills[sc]) throw err(400, 'line ' + (i + 1) + ': that sub-skill does not belong to ' + sc); sn = b.name; }
      return { id: d.id ? Number(d.id) : null, sid: sc ? skills[sc] : null, sc, subId, sn, level: lv, title, text, sort: i };
    });
    return tx(() => {
      const old = new Map(all('SELECT d.*, k.code sc, b.name sn FROM level_def d LEFT JOIN skill k ON k.id=d.skill_id LEFT JOIN subskill b ON b.id=d.subskill_id').map(r => [r.id, r]));
      const keep = new Set(); let n = 0;
      const lab = (lv, sc, sn) => 'Level ' + lv + ' (' + (sc ? sc + (sn ? ' / ' + sn : '') : 'all skills') + ')';
      for (const r of rows) {
        const o = r.id != null ? old.get(r.id) : null;
        if (o) {
          keep.add(o.id);
          const same = o.skill_id === r.sid && (o.subskill_id ?? null) === r.subId && o.level === r.level && o.title === r.title && o.body === r.text;
          run('UPDATE level_def SET skill_id=?, subskill_id=?, level=?, title=?, body=?, sort_order=? WHERE id=?', r.sid, r.subId, r.level, r.title, r.text, r.sort, o.id);
          if (!same) { audit(me.email, 'Changed level definition', lab(r.level, r.sc, r.sn), (o.title ? o.title + ': ' : '') + o.body, (r.title ? r.title + ': ' : '') + r.text); n++; }
        } else {
          run('INSERT INTO level_def(skill_id,subskill_id,level,title,body,sort_order) VALUES (?,?,?,?,?,?)', r.sid, r.subId, r.level, r.title, r.text, r.sort);
          audit(me.email, 'Added level definition', lab(r.level, r.sc, r.sn), '-', (r.title ? r.title + ': ' : '') + r.text); n++;
        }
      }
      for (const o of old.values()) if (!keep.has(o.id)) { run('DELETE FROM level_def WHERE id=?', o.id); audit(me.email, 'Deleted level definition', lab(o.level, o.sc, o.sn), (o.title ? o.title + ': ' : '') + o.body, '-'); n++; }
      return { ok: true, changed: n };
    });
  }
  function scaleSave(me, body) {
    needAdmin(me);
    if (!Array.isArray(body.levels) || body.levels.length !== 5) throw err(400, 'all five levels are required');
    const pyrs = pastYearsOf(body.applyYears);   // the same change is also written into the level names stored by these closed years
    if (pyrs.length && !String(body.reason || '').trim()) throw err(400, 'a reason is required to change past years');
    const seen = new Set(), old = Object.fromEntries(all('SELECT * FROM level_scale').map(l => [l.level, l]));
    body.levels.forEach(l => {
      const n = Number(l.level);
      if (!old[n] || seen.has(n)) throw err(400, 'levels must be 1-5, each once');
      seen.add(n);
      if (!String(l.name || '').trim() || String(l.name).length > 30) throw err(400, 'level ' + n + ': name required (max 30 characters)');
      if (!String(l.descriptor || '').trim() || String(l.descriptor).length > 120) throw err(400, 'level ' + n + ': descriptor required (max 120 characters)');
      if (String(l.evidence || '').length > 200) throw err(400, 'level ' + n + ': evidence max 200 characters');
      if (!/^#[0-9a-fA-F]{6}$/.test(String(l.color || ''))) throw err(400, 'level ' + n + ': color must look like #1a7f37');
    });
    return tx(() => {
      let n = 0;
      body.levels.forEach(l => {
        const o = old[Number(l.level)], nv = { name: String(l.name).trim(), descriptor: String(l.descriptor).trim(), evidence: String(l.evidence || '').trim(), color: String(l.color).toLowerCase() };
        for (const k of Object.keys(nv)) if ((o[k] || '') !== nv[k]) { audit(me.email, 'Changed level scale', 'Level ' + o.level + ' ' + k, o[k], nv[k]); n++; }
        run('UPDATE level_scale SET name=?, descriptor=?, evidence=?, color=? WHERE level=?', nv.name, nv.descriptor, nv.evidence, nv.color, o.level);
        for (const k of Object.keys(nv)) if ((o[k] || '') !== nv[k]) for (const py of pyrs) { run('UPDATE cycle_level SET ' + k + '=? WHERE year=? AND level=?', nv[k], py, o.level); audit(me.email, 'Applied to past years', 'Level ' + o.level + ' ' + k + ' ' + py, o[k], nv[k] + ' (' + String(body.reason).slice(0, 200) + ')'); }
      });
      return { ok: true, changed: n };
    });
  }

  // ---------- past years, entered by hand (Admin) ----------
  function fillPerson(y, id, skills) {
    for (const k of (skills || activeSkills(y))) {
      run('INSERT OR IGNORE INTO assessment(employee_id,year,skill_id) VALUES (?,?,?)', id, y, k.id);
      for (const b of all('SELECT id FROM subskill WHERE skill_id=? AND active_from<=? AND retired=0', k.id, y)) run('INSERT OR IGNORE INTO sub_assessment(employee_id,year,subskill_id) VALUES (?,?,?)', id, y, b.id);
    }
  }
  function fillRows(y) {
    const skills = activeSkills(y);
    for (const e of all("SELECT employee_id id FROM cycle_employee WHERE year=? AND role='Engineer'", y)) fillPerson(y, e.id, skills);
  }
  function fillPeople(y) {
    run('INSERT OR IGNORE INTO cycle_employee(year,employee_id,name,email,section,department,manager_email,exp_years,role,extra_roles,reviewer_id,approver_id,backup_approver_id,active) SELECT ?, id, name, email, section, department, manager_email, exp_years, role, extra_roles, reviewer_id, approver_id, backup_approver_id, active FROM employee', y);
    run("INSERT OR IGNORE INTO assessment_status(employee_id,year,status,opened,updated_after_review,updated_at) SELECT id, ?, 'Draft', 0, 0, ? FROM employee WHERE role='Engineer'", y, y + '-12-31 12:00');
  }
  function deriveSkillCol(id, y, skillId, subCol, assCol) {   // weighted mean of entered sub-skill values, rounded half up
    let S = 0, T = 0;
    for (const b of all('SELECT b.id, COALESCE(cb.share,b.share) share FROM subskill b LEFT JOIN cycle_subskill cb ON cb.subskill_id=b.id AND cb.year=? WHERE b.skill_id=? AND b.active_from<=?', y, skillId, y)) {
      const x = one('SELECT ' + subCol + ' lv FROM sub_assessment WHERE employee_id=? AND year=? AND subskill_id=?', id, y, b.id);
      if (x && x.lv != null) { S += b.share * x.lv; T += b.share; }
    }
    run('UPDATE assessment SET ' + assCol + '=?, version=version+1 WHERE employee_id=? AND year=? AND skill_id=?', T > 0 ? Math.floor((2 * S + T) / (2 * T)) : null, id, y, skillId);
  }
  const deriveSkill = (id, y, skillId) => deriveSkillCol(id, y, skillId, 'final_level', 'final_level');
  const deriveGoal = (id, y, skillId) => deriveSkillCol(id, y, skillId, 'goal_level', 'target_level');
  function syncStatus(id, y) {   // a past person counts (Approved) as soon as one final level is entered, and goes back to Draft when none is left
    const n = one('SELECT (SELECT COUNT(*) FROM assessment WHERE employee_id=? AND year=? AND final_level IS NOT NULL) + (SELECT COUNT(*) FROM sub_assessment WHERE employee_id=? AND year=? AND final_level IS NOT NULL) c', id, y, id, y).c;
    run('UPDATE assessment_status SET status=?, updated_at=? WHERE employee_id=? AND year=?', n > 0 ? 'Approved' : 'Draft', y + '-12-31 12:00', id, y);
  }
  function cyclesAddPast(me, body) {
    needAdmin(me);
    const y = Number(body.year);
    if (!Number.isInteger(y) || y < 2000) throw err(400, 'year must be a whole year from 2000');
    if (one('SELECT 1 x FROM cycle WHERE year=?', y)) throw err(409, 'cycle ' + y + ' already exists');
    const m = one("SELECT MIN(year) y FROM cycle WHERE state<>'Closed'");
    const lim = m && m.y != null ? m.y : new Date().getFullYear() + 1;
    if (y >= lim) throw err(409, 'a past year must be earlier than the first running or planned cycle (' + lim + ')');
    return tx(() => {
      run("INSERT INTO cycle(year,state,self_due,review_due,final_due) VALUES (?,'Closed',NULL,NULL,NULL)", y);
      run('INSERT OR REPLACE INTO cycle_skill(year,skill_id,name,weight) SELECT ?, id, name, weight FROM skill', y);
      run('INSERT OR REPLACE INTO cycle_subskill(year,subskill_id,name,share) SELECT ?, id, name, share FROM subskill', y);
      run('INSERT OR REPLACE INTO cycle_level(year,level,name,descriptor,evidence,color) SELECT ?, level, name, descriptor, evidence, color FROM level_scale', y);
      fillPeople(y); fillRows(y);
      const n = one("SELECT COUNT(*) c FROM cycle_employee WHERE year=? AND role='Engineer'", y).c;
      audit(me.email, 'Added past year', 'Cycle ' + y, '-', 'Closed (' + n + ' engineers, entered by hand)');
      return { ok: true, year: y, engineers: n };
    });
  }
  function cyclesSyncPast(me, body) {
    needAdmin(me);
    const y = Number(body.year), c = one('SELECT state FROM cycle WHERE year=?', y);
    if (!c) throw err(404, 'cycle not found');
    if (c.state !== 'Closed') throw err(409, 'only a closed (past) year can be filled');
    return tx(() => {
      const n0 = one("SELECT COUNT(*) c FROM cycle_employee WHERE year=? AND role='Engineer'", y).c;
      fillPeople(y); fillRows(y);
      const n1 = one("SELECT COUNT(*) c FROM cycle_employee WHERE year=? AND role='Engineer'", y).c;
      if (n1 !== n0) audit(me.email, 'Filled past year', 'Cycle ' + y, n0 + ' engineers', n1 + ' engineers');
      return { ok: true, year: y, engineers: n1, addedPeople: n1 - n0 };
    });
  }
  // Admin: add ONE person to a closed (past) year by hand. The person must be an Engineer now. If the year already stores them with another role (for example a section manager), only that row becomes Engineer.
  function cyclesAddPerson(me, body) {
    needAdmin(me);
    const y = Number(body.year), c = one('SELECT state FROM cycle WHERE year=?', y);
    if (!c) throw err(404, 'cycle not found');
    if (c.state !== 'Closed') throw err(409, 'only a closed (past) year can get people added by hand');
    const reason = String(body.reason || '').trim(); if (!reason) throw err(400, 'a reason is required');
    const e = one("SELECT * FROM employee WHERE code=? AND role='Engineer'", String(body.code || ''));
    if (!e) throw err(404, 'person not found, or not an Engineer (give the person the Engineer role in Roles & assignments first)');
    return tx(() => {
      const ex = one('SELECT role FROM cycle_employee WHERE year=? AND employee_id=?', y, e.id);
      if (ex && ex.role === 'Engineer') throw err(409, e.name + ' is already an engineer in ' + y);
      if (ex) run("UPDATE cycle_employee SET role='Engineer', reviewer_id=?, approver_id=?, backup_approver_id=? WHERE year=? AND employee_id=?", e.reviewer_id, e.approver_id, e.backup_approver_id, y, e.id);
      else run('INSERT INTO cycle_employee(year,employee_id,name,email,section,department,manager_email,exp_years,role,extra_roles,reviewer_id,approver_id,backup_approver_id,active) SELECT ?, id, name, email, section, department, manager_email, exp_years, role, extra_roles, reviewer_id, approver_id, backup_approver_id, active FROM employee WHERE id=?', y, e.id);
      run("INSERT OR IGNORE INTO assessment_status(employee_id,year,status,opened,updated_after_review,updated_at) VALUES (?,?,'Draft',0,0,?)", e.id, y, y + '-12-31 12:00');
      fillPerson(y, e.id);
      audit(me.email, 'Added person to past year', e.name + ' ' + y, ex ? ex.role : '-', 'Engineer (' + reason.slice(0, 200) + ')');
      return { ok: true, year: y, code: e.code, name: e.name, wasRole: ex ? ex.role : null };
    });
  }
  // ---------- Admin: the stored people rows of past years, and renaming a department ----------
  const deptName = v => { const s = String(v == null ? '' : v).trim(); if (!s || s.length > 40) throw err(400, 'department is required (max 40 characters)'); return s; };
  const closedYears = () => all("SELECT year FROM cycle WHERE state='Closed' ORDER BY year").map(r => r.year);
  // years chosen for "apply to past years": 'all', one year, a list, or none ('none', empty). A year that is not closed is refused.
  const pastYearsOf = v => {
    const closed = closedYears();
    if (v === 'all') return closed;
    if (v == null || v === '' || v === 'none') return [];
    const list = (Array.isArray(v) ? v : [v]).map(Number);
    const bad = list.filter(y => !closed.includes(y));
    if (bad.length) throw err(400, 'not a closed year: ' + bad.join(', '));
    return [...new Set(list)];
  };
  function pastPeopleGet(me, py) {
    needAdmin(me);
    const ys = closedYears();
    const y = ys.includes(Number(py)) ? Number(py) : (ys.length ? ys[ys.length - 1] : null);
    const people = y == null ? [] : all(`SELECT e.code, c.name, c.email, c.department, c.section, c.role, c.extra_roles, c.manager_email manager, c.active, r.email rev, a.email app, b.email bak
      FROM cycle_employee c JOIN employee e ON e.id=c.employee_id LEFT JOIN employee r ON r.id=c.reviewer_id LEFT JOIN employee a ON a.id=c.approver_id LEFT JOIN employee b ON b.id=c.backup_approver_id
      WHERE c.year=? ORDER BY c.department, c.section, e.code`, y).map(p => ({ code: p.code, name: p.name, email: p.email, department: p.department || 'Default', section: p.section, role: p.role, roles: rolesOf(p), manager: p.manager, active: !!p.active, reviewer: p.rev, approver: p.app, backup: p.bak }));
    const departments = [...new Set(all('SELECT department d FROM employee UNION SELECT department d FROM cycle_employee').map(r => r.d))].sort();
    return { year: y, years: ys, departments, roles: ALL_ROLES, people };
  }
  // Admin: edit the record a closed year stores for one person. Reason required, audited.
  function pastPersonSave(me, body) {
    needAdmin(me);
    const y = Number(body.year), c = one('SELECT state FROM cycle WHERE year=?', y);
    if (!c) throw err(404, 'cycle not found');
    if (c.state !== 'Closed') throw err(409, 'only a closed (past) year is edited here; open years use Roles & assignments');
    const reason = String(body.reason || '').trim(); if (!reason) throw err(400, 'a reason is required');
    const e = one('SELECT id, name FROM employee WHERE code=?', String(body.code || ''));
    if (!e) throw err(404, 'person not found');
    const cur = one('SELECT * FROM cycle_employee WHERE year=? AND employee_id=?', y, e.id);
    if (!cur) throw err(404, 'this person is not stored in ' + y + ' (use Add person in Cycles & deadlines)');
    const next = { name: cur.name, department: cur.department || 'Default', section: cur.section, role: cur.role, extra_roles: cur.extra_roles || '', manager_email: cur.manager_email, reviewer_id: cur.reviewer_id, approver_id: cur.approver_id, backup_approver_id: cur.backup_approver_id };
    if (body.name !== undefined) { const nm = String(body.name || '').trim(); if (!nm || nm.length > 60) throw err(400, 'name is required (max 60 characters)'); next.name = nm; }
    if (body.department !== undefined) next.department = deptName(body.department);
    if (body.section !== undefined) { const s = String(body.section || '').trim().toUpperCase(); if (!/^[A-Z0-9_-]{1,10}$/.test(s)) throw err(400, 'section is required (letters or digits, max 10)'); if (s !== String(cur.section).toUpperCase()) next.section = s; }
    const prl = parseRoles(body); if (prl) { next.role = prl.role; next.extra_roles = prl.extra; }
    if (body.managerEmail !== undefined) next.manager_email = String(body.managerEmail || '').trim().toLowerCase() || null;
    const pid = (v, label) => { const s = String(v || '').trim().toLowerCase(); if (!s) return null; const p = one('SELECT id FROM employee WHERE lower(email)=?', s); if (!p) throw err(400, label + ' ' + s + ' not found'); return p.id; };
    if (body.reviewerEmail !== undefined) next.reviewer_id = pid(body.reviewerEmail, 'reviewer');
    if (body.approverEmail !== undefined) next.approver_id = pid(body.approverEmail, 'approver');
    if (body.backupEmail !== undefined) next.backup_approver_id = pid(body.backupEmail, 'backup approver');
    const lab = { name: 'name', department: 'department', section: 'section', role: 'role', extra_roles: 'extra roles', manager_email: 'manager', reviewer_id: 'reviewer', approver_id: 'approver', backup_approver_id: 'backup approver' };
    const changed = Object.keys(next).filter(k => (next[k] ?? null) !== (cur[k] ?? null) && !(k === 'department' && next[k] === 'Default' && !cur[k]));
    if (!changed.length) return { ok: true, changed: 0 };
    const em = id => (id == null ? null : (one('SELECT email FROM employee WHERE id=?', id) || {}).email);
    return tx(() => {
      run('UPDATE cycle_employee SET name=?, department=?, section=?, role=?, extra_roles=?, manager_email=?, reviewer_id=?, approver_id=?, backup_approver_id=? WHERE year=? AND employee_id=?', next.name, next.department, next.section, next.role, next.extra_roles, next.manager_email, next.reviewer_id, next.approver_id, next.backup_approver_id, y, e.id);
      if (next.role === 'Engineer' && cur.role !== 'Engineer') { run("INSERT OR IGNORE INTO assessment_status(employee_id,year,status,opened,updated_after_review,updated_at) VALUES (?,?,'Draft',0,0,?)", e.id, y, y + '-12-31 12:00'); fillPerson(y, e.id); }
      for (const k of changed) { const idc = /_id$/.test(k); audit(me.email, 'Direct edit (closed year)', e.name + ' - ' + lab[k] + ' ' + y, idc ? em(cur[k]) : cur[k], (idc ? em(next[k]) : next[k]) + ' (' + reason.slice(0, 200) + ')'); }
      return { ok: true, changed: changed.length };
    });
  }
  // Admin: change ONE field for many people at once (department, section, roles, reviewer/approver/backup, experience, active), for the current data and chosen past years.
  // Runs peopleSave / peopleActive for every person in one transaction. apply:false = preview (rolled back); any error = nothing is saved.
  function peopleBulkChange(me, body) {
    needAdmin(me);
    const f = body.filter || {}, field = String(body.field || '');
    if (!['department', 'section', 'roles_add', 'roles_remove', 'reviewer', 'approver', 'backup', 'active', 'exp_add'].includes(field)) throw err(400, 'unknown field');
    const apply = body.apply === true, reason = String(body.reason || '').trim();
    if (apply && !reason) throw err(400, 'a reason is required');
    const from = String(body.from == null ? '' : body.from).trim(), to = String(body.to == null ? '' : body.to).trim();
    if (['department', 'section', 'roles_add', 'roles_remove', 'exp_add', 'active'].includes(field) && !to) throw err(400, 'the new value is required');
    if (field === 'department' && to.length > 40) throw err(400, 'department: max 40 characters');
    if ((field === 'roles_add' || field === 'roles_remove') && !ALL_ROLES.includes(to)) throw err(400, 'unknown role ' + to);
    if (field === 'active' && !['on', 'off'].includes(to)) throw err(400, 'to must be on or off');
    const delta = field === 'exp_add' ? Number(to) : 0;
    if (field === 'exp_add' && (!Number.isInteger(delta) || delta === 0)) throw err(400, 'years to add must be a whole number, not 0');
    const pyrs = pastYearsOf(body.years);
    const want = field === 'active' ? (to === 'on' ? 0 : 1) : (f.status === 'inactive' ? 0 : 1);
    let rows = all('SELECT * FROM employee WHERE active=? ORDER BY department, section, code', want);
    if (f.department && f.department !== 'All') rows = rows.filter(e => (e.department || 'Default') === f.department);
    if (f.section) rows = rows.filter(e => String(e.section).toUpperCase() === String(f.section).trim().toUpperCase());
    if (f.role) rows = rows.filter(e => rolesOf(e).includes(f.role));
    if (Array.isArray(f.codes) && f.codes.length) rows = rows.filter(e => f.codes.includes(e.code));
    const emOf = id => (id == null ? '' : ((one('SELECT email FROM employee WHERE id=?', id) || {}).email || ''));
    const out = [], stop = {};
    try {
      tx(() => {
        for (const e of rows) {
          const cur = rolesOf(e), curDep = e.department || 'Default';
          let patch = null, label = '';
          if (field === 'department') { if ((from && curDep !== from) || curDep === to) continue; patch = { department: to }; label = 'department ' + curDep + ' -> ' + to; }
          else if (field === 'section') { const sec = to.toUpperCase(); if (e.section === 'All' || (from && String(e.section).toUpperCase() !== from.toUpperCase()) || String(e.section).toUpperCase() === sec) continue; patch = { section: sec }; label = 'section ' + e.section + ' -> ' + sec; }
          else if (field === 'roles_add') { if (cur.includes(to)) continue; patch = { roles: cur.concat(to) }; label = 'roles ' + cur.join('+') + ' -> ' + cur.concat(to).join('+'); }
          else if (field === 'roles_remove') { if (!cur.includes(to)) continue; const rest = cur.filter(r => r !== to); if (!rest.length) { out.push({ code: e.code, name: e.name, change: 'remove ' + to, error: 'would leave no role' }); continue; } patch = { roles: rest }; label = 'roles ' + cur.join('+') + ' -> ' + rest.join('+'); }
          else if (field === 'reviewer' || field === 'approver' || field === 'backup') {
            if (!cur.includes('Engineer')) continue;
            const key = field === 'reviewer' ? 'reviewer_id' : field === 'approver' ? 'approver_id' : 'backup_approver_id', ce = emOf(e[key]);
            if ((from && ce.toLowerCase() !== from.toLowerCase()) || ce.toLowerCase() === to.toLowerCase()) continue;
            patch = { [field + 'Email']: to }; label = field + ' ' + (ce || '-') + ' -> ' + (to || '-');
          }
          else if (field === 'exp_add') { if (e.exp_years == null) continue; patch = { expYears: e.exp_years + delta }; label = 'experience ' + e.exp_years + ' -> ' + (e.exp_years + delta); }
          else if (field === 'active') label = to === 'on' ? 'reactivate' : 'deactivate';
          try {
            const r = field === 'active' ? peopleActive(me, { code: e.code, active: to === 'on' })
              : peopleSave(me, Object.assign({ code: e.code }, patch, { reason: reason || 'preview', force: body.force === true, applyYears: pyrs.length ? pyrs : undefined }));
            out.push({ code: e.code, name: e.name, change: label, pastRows: (r && r.pastRows) || 0 });
          } catch (ex) { out.push({ code: e.code, name: e.name, change: label, error: ex.message }); }
        }
        const nerr = out.filter(x => x.error).length;
        const rep = { ok: true, applied: apply && !nerr, matched: rows.length, changed: out.filter(x => !x.error).length, errors: nerr, pastRows: out.reduce((n, x) => n + (x.pastRows || 0), 0), people: out.slice(0, 300) };
        if (rep.applied) audit(me.email, 'Bulk change of people', field + (from ? ' ' + from : '') + ' -> ' + to, '-', rep.changed + ' people' + (pyrs.length ? ', past years ' + pyrs.join(', ') : '') + ' (' + reason.slice(0, 200) + ')');
        if (!rep.applied) { stop.rep = rep; throw stop; }
        stop.rep = rep;
      });
    } catch (e) { if (e !== stop) throw e; }
    return stop.rep;
  }
  // Admin: set one target (or all skills) on many rows at once: all rows, department rows, section rows, or one department with its sections. apply:false = preview.
  function targetsBulk(me, year, body) {
    needAdmin(me);
    const y = Number(body.year) || year;
    if (!one('SELECT 1 x FROM cycle WHERE year=?', y)) throw err(404, 'cycle not found');
    const g = targetsData(y), code = String(body.code || '');
    const codes = code === '*' ? g.codes : [code];
    if (!codes.every(c => g.codes.includes(c))) throw err(400, 'unknown skill ' + code);
    const val = body.value === '' || body.value == null ? null : Math.round(Number(body.value) * 10) / 10;
    if (val !== null && !(val >= 1 && val <= 5)) throw err(400, 'target must be between 1 and 5');
    const sel = String(body.scope || 'all');
    const isDept = s => s === 'Department' || s.startsWith('Dept:');
    const dOf = s => (s.startsWith('Dept:') ? s.slice(5) : s.indexOf('/') > 0 ? s.slice(0, s.indexOf('/')) : 'Default');
    const inSel = s => sel === 'all' || (sel === 'departments' && isDept(s)) || (sel === 'sections' && !isDept(s)) || (sel.startsWith('dept:') && s !== 'Department' && dOf(s) === sel.slice(5));
    const cells = [];
    for (const s of g.scopes) if (inSel(s)) for (const c of codes) { if (s === 'Department' && c === 'AVG' && val === null) continue; cells.push({ scope: s, code: c, value: val }); }
    if (!cells.length) throw err(400, 'nothing selected');
    const pyrs = pastYearsOf(body.years);
    if (body.apply !== true) return { ok: true, applied: false, cells: cells.length, changed: cells.filter(c => (g.cells[c.scope][c.code] ?? null) !== val).length, years: pyrs };
    const r = targetsSave(me, y, { year: y, cells, applyYears: body.years, reason: body.reason });
    return { ok: true, applied: true, cells: cells.length, changed: r.changed, years: pyrs };
  }
  // Admin: rename a department for the current people and/or chosen past years (body.years: 'all', one year, a list, or 'none'). Targets of the old name follow.
  function departmentRename(me, body) {
    needAdmin(me);
    const from = deptName(body.from), to = deptName(body.to);
    if (from === to) throw err(400, 'the new name is the same as the old one');
    const reason = String(body.reason || '').trim(); if (!reason) throw err(400, 'a reason is required');
    const closed = closedYears();
    const yrs = pastYearsOf(body.years);

    const cur = body.current !== false;
    if (!cur && !yrs.length) throw err(400, 'nothing selected: tick the current people or choose a past year');
    const nCur = one('SELECT COUNT(*) c FROM employee WHERE department=?', from).c, nPast = one('SELECT COUNT(*) c FROM cycle_employee WHERE department=?', from).c;
    if (!nCur && !nPast) throw err(404, 'nobody is in department ' + from);
    if (cur) {
      const ap = all('SELECT section, department FROM employee WHERE active=1 AND (department=? OR department=?) AND ' + sqlHas('Approver'), from, to);
      const cnt = {}; ap.forEach(r => { cnt[r.section] = (cnt[r.section] || 0) + 1; });
      const bad = Object.keys(cnt).filter(s => cnt[s] > 1 && ap.some(r => r.section === s && r.department === from));
      if (bad.length) throw err(409, 'renaming ' + from + ' to ' + to + ' would give section ' + bad.join(', ') + ' two Approvers (one per section)');
    }
    const fromSecs = [...new Set(all('SELECT section s FROM employee WHERE department=? UNION SELECT section s FROM cycle_employee WHERE department=?', from, from).map(r => r.s))];
    return tx(() => {
      let people = 0, pastRows = 0, targets = 0;
      if (cur) people = Number(run('UPDATE employee SET department=? WHERE department=?', to, from).changes);
      for (const y of yrs) pastRows += Number(run('UPDATE cycle_employee SET department=? WHERE department=? AND year=?', to, from, y).changes);
      const tyrs = [...new Set(yrs.concat(cur ? all("SELECT year FROM cycle WHERE state<>'Closed'").map(r => r.year) : []))];
      const sco = (dep, s) => (dep === 'Default' ? s : dep + '/' + s);
      for (const y of tyrs) {
        const mv = (a, b) => { targets += Number(run('UPDATE OR IGNORE target SET scope=? WHERE year=? AND scope=?', b, y, a).changes); };
        if (from !== 'Default' && to !== 'Default') mv('Dept:' + from, 'Dept:' + to);
        fromSecs.forEach(s => mv(sco(from, s), sco(to, s)));
      }
      audit(me.email, 'Renamed department', from + ' -> ' + to, '-', people + ' people, ' + pastRows + ' past rows' + (yrs.length ? ' (' + yrs.join(', ') + ')' : '') + ', ' + targets + ' targets (' + reason.slice(0, 200) + ')');
      return { ok: true, people, pastRows, targets, years: yrs };
    });
  }
  function directEdit(me, body) {
    needAdmin(me);
    const y = Number(body.year), c = one('SELECT * FROM cycle WHERE year=?', y);
    if (!c) throw err(404, 'cycle not found');
    if (c.state === 'Planned') throw err(409, 'a planned year has no records yet; open it first');
    const closed = c.state === 'Closed';
    const reason = String(body.reason || '').trim(); if (!reason) throw err(400, 'a reason is required');
    const e = one("SELECT * FROM employee WHERE code=? AND role='Engineer'", String(body.code || '')); if (!e) throw err(404, 'engineer not found');
    const field = String(body.field || ''), raw = body.newValue, blank = raw === null || raw === undefined || String(raw).trim() === '';
    const level = () => { if (blank || Number(raw) === 0) return null; const n = Number(raw); if (!Number.isInteger(n) || n < 1 || n > 5) throw err(400, 'level must be 1-5 (0 or blank clears it)'); return n; };
    return tx(() => {
      run('INSERT OR IGNORE INTO cycle_employee(year,employee_id,name,email,section,department,manager_email,exp_years,role,extra_roles,reviewer_id,approver_id,backup_approver_id,active) SELECT ?, id, name, email, section, department, manager_email, exp_years, role, extra_roles, reviewer_id, approver_id, backup_approver_id, active FROM employee WHERE id=? AND ?=1', y, e.id, closed ? 1 : 0);
      if (closed) run("INSERT OR IGNORE INTO assessment_status(employee_id,year,status,opened,updated_after_review,updated_at) VALUES (?,?,'Draft',0,0,?)", e.id, y, y + '-12-31 12:00');
      fillPerson(y, e.id);
      let old = null, now = null, label = field, lvl = false, m;
      if ((m = /^final_sub:(\d+)$/.exec(field))) {
        const sid = Number(m[1]);
        const row = one('SELECT s.final_level lv, b.skill_id sk, b.name bn, k.code kc FROM sub_assessment s JOIN subskill b ON b.id=s.subskill_id JOIN skill k ON k.id=b.skill_id WHERE s.employee_id=? AND s.year=? AND s.subskill_id=?', e.id, y, sid);
        if (!row) throw err(404, 'that sub-skill does not exist in ' + y + ' (check its "active from" in Skills & sub-skills)');
        now = level(); old = row.lv; label = row.kc + ' / ' + row.bn;
        if (old !== now) { run('UPDATE sub_assessment SET final_level=? WHERE employee_id=? AND year=? AND subskill_id=?', now, e.id, y, sid); deriveSkill(e.id, y, row.sk); lvl = true; }
      } else if ((m = /^final_level:([A-Za-z0-9_]+)$/.exec(field))) {
        const k = one('SELECT id, code FROM skill WHERE code=?', m[1]);
        const row = k && one('SELECT final_level lv FROM assessment WHERE employee_id=? AND year=? AND skill_id=?', e.id, y, k.id);
        if (!row) throw err(404, 'that skill does not exist in ' + y + ' (check its "active from" in Skills & sub-skills)');
        if (one('SELECT 1 x FROM subskill WHERE skill_id=? AND active_from<=? AND retired=0', k.id, y)) throw err(409, k.code + ' is rated per sub-skill: edit a sub-skill (the skill level is calculated)');
        now = level(); old = row.lv; label = k.code;
        if (old !== now) { run('UPDATE assessment SET final_level=?, version=version+1 WHERE employee_id=? AND year=? AND skill_id=?', now, e.id, y, k.id); lvl = true; }
      } else if ((m = /^goal_sub:(\d+)$/.exec(field))) {
        const sid = Number(m[1]);
        const row = one('SELECT s.goal_level lv, b.skill_id sk, b.name bn, k.code kc FROM sub_assessment s JOIN subskill b ON b.id=s.subskill_id JOIN skill k ON k.id=b.skill_id WHERE s.employee_id=? AND s.year=? AND s.subskill_id=?', e.id, y, sid);
        if (!row) throw err(404, 'that sub-skill does not exist in ' + y + ' (check its "active from" in Skills & sub-skills)');
        now = level(); old = row.lv; label = 'Goal ' + row.kc + ' / ' + row.bn;
        if (old !== now) { run('UPDATE sub_assessment SET goal_level=? WHERE employee_id=? AND year=? AND subskill_id=?', now, e.id, y, sid); deriveGoal(e.id, y, row.sk); }
      } else if ((m = /^goal_level:([A-Za-z0-9_]+)$/.exec(field))) {
        const k = one('SELECT id, code FROM skill WHERE code=?', m[1]);
        const row = k && one('SELECT target_level lv FROM assessment WHERE employee_id=? AND year=? AND skill_id=?', e.id, y, k.id);
        if (!row) throw err(404, 'that skill does not exist in ' + y + ' (check its "active from" in Skills & sub-skills)');
        if (one('SELECT 1 x FROM subskill WHERE skill_id=? AND active_from<=? AND retired=0', k.id, y)) throw err(409, k.code + ' has sub-skills: edit a sub-skill personal goal (the skill goal is calculated)');
        now = level(); old = row.lv; label = 'Goal ' + k.code;
        if (old !== now) run('UPDATE assessment SET target_level=?, version=version+1 WHERE employee_id=? AND year=? AND skill_id=?', now, e.id, y, k.id);
      } else if ((m = /^(self|reviewer)_sub:(\d+)$/.exec(field))) {
        const col = m[1] === 'self' ? 'self_level' : 'reviewer_level';
        const sid = Number(m[2]);
        const row = one('SELECT s.' + col + ' lv, b.skill_id sk, b.name bn, k.code kc FROM sub_assessment s JOIN subskill b ON b.id=s.subskill_id JOIN skill k ON k.id=b.skill_id WHERE s.employee_id=? AND s.year=? AND s.subskill_id=?', e.id, y, sid);
        if (!row) throw err(404, 'that sub-skill does not exist in ' + y + ' (check its "active from" in Skills & sub-skills)');
        now = level(); old = row.lv; label = (m[1] === 'self' ? 'Self ' : 'Reviewer ') + row.kc + ' / ' + row.bn;
        if (old !== now) { run('UPDATE sub_assessment SET ' + col + '=? WHERE employee_id=? AND year=? AND subskill_id=?', now, e.id, y, sid); deriveSkillCol(e.id, y, row.sk, col, col); }
      } else if ((m = /^(self|reviewer)_level:([A-Za-z0-9_]+)$/.exec(field))) {
        const col = m[1] === 'self' ? 'self_level' : 'reviewer_level';
        const k = one('SELECT id, code FROM skill WHERE code=?', m[2]);
        const row = k && one('SELECT ' + col + ' lv FROM assessment WHERE employee_id=? AND year=? AND skill_id=?', e.id, y, k.id);
        if (!row) throw err(404, 'that skill does not exist in ' + y + ' (check its "active from" in Skills & sub-skills)');
        if (one('SELECT 1 x FROM subskill WHERE skill_id=? AND active_from<=? AND retired=0', k.id, y)) throw err(409, k.code + ' has sub-skills: edit a sub-skill ' + m[1] + ' level (the skill level is calculated)');
        now = level(); old = row.lv; label = (m[1] === 'self' ? 'Self ' : 'Reviewer ') + k.code;
        if (old !== now) run('UPDATE assessment SET ' + col + '=?, version=version+1 WHERE employee_id=? AND year=? AND skill_id=?', now, e.id, y, k.id);
      } else if ((m = /^ld_(plan|actual)_sub:(\d+)$/.exec(field))) {
        const col = m[1] === 'plan' ? 'ld_plan' : 'ld_actual';
        const sid = Number(m[2]);
        const row = one('SELECT s.' + col + ' v, b.name bn, k.code kc FROM sub_assessment s JOIN subskill b ON b.id=s.subskill_id JOIN skill k ON k.id=b.skill_id WHERE s.employee_id=? AND s.year=? AND s.subskill_id=?', e.id, y, sid);
        if (!row) throw err(404, 'that sub-skill does not exist in ' + y + ' (check its "active from" in Skills & sub-skills)');
        now = blank ? null : String(raw).trim().slice(0, 500); old = row.v; label = 'L&D ' + m[1] + ' ' + row.kc + ' / ' + row.bn;
        if ((old ?? null) !== now) run('UPDATE sub_assessment SET ' + col + '=? WHERE employee_id=? AND year=? AND subskill_id=?', now, e.id, y, sid);
      } else if ((m = /^(reviewer|final)_note:([A-Za-z0-9_]+)$/.exec(field))) {
        const col = m[1] === 'reviewer' ? 'reviewer_note' : 'final_note';
        const k = one('SELECT id, code FROM skill WHERE code=?', m[2]);
        const row = k && one('SELECT ' + col + ' v FROM assessment WHERE employee_id=? AND year=? AND skill_id=?', e.id, y, k.id);
        if (!row) throw err(404, 'that skill does not exist in ' + y + ' (check its "active from" in Skills & sub-skills)');
        now = blank ? null : String(raw).trim().slice(0, 1000); old = row.v; label = (m[1] === 'reviewer' ? 'Reviewer note ' : 'Approver note ') + k.code;
        if ((old ?? null) !== now) run('UPDATE assessment SET ' + col + '=?, version=version+1 WHERE employee_id=? AND year=? AND skill_id=?', now, e.id, y, k.id);
      } else if ((m = /^ld_(plan|actual):([A-Za-z0-9_]+)$/.exec(field))) {
        const col = m[1] === 'plan' ? 'ld_plan' : 'ld_actual';
        const k = one('SELECT id, code FROM skill WHERE code=?', m[2]);
        const row = k && one('SELECT ' + col + ' v FROM assessment WHERE employee_id=? AND year=? AND skill_id=?', e.id, y, k.id);
        if (!row) throw err(404, 'that skill does not exist in ' + y + ' (check its "active from" in Skills & sub-skills)');
        now = blank ? null : String(raw).trim().slice(0, 500); old = row.v; label = 'L&D ' + m[1] + ' ' + k.code;
        if ((old ?? null) !== now) run('UPDATE assessment SET ' + col + '=?, version=version+1 WHERE employee_id=? AND year=? AND skill_id=?', now, e.id, y, k.id);
      } else if (field === 'exp_years') {
        let n = null; if (!blank) { n = Number(raw); if (!Number.isInteger(n) || n < 0 || n > 60) throw err(400, 'experience must be 0-60 whole years'); }
        const cur = one('SELECT exp_years x FROM cycle_employee WHERE year=? AND employee_id=?', y, e.id);
        old = closed ? (cur ? cur.x : null) : e.exp_years; now = n; label = 'experience';
        if ((old ?? null) !== now) { if (closed) run('UPDATE cycle_employee SET exp_years=? WHERE year=? AND employee_id=?', now, y, e.id); else run('UPDATE employee SET exp_years=? WHERE id=?', now, e.id); }
      } else throw err(400, 'unsupported field');
      if ((old ?? null) === (now ?? null)) return { ok: true, changed: 0 };
      if (lvl && closed) syncStatus(e.id, y);
      audit(me.email, closed ? 'Direct edit (closed year)' : 'Direct edit (open year)', e.name + ' - ' + label + ' ' + y, old == null ? '-' : old, (now == null ? '-' : now) + ' (' + reason.slice(0, 200) + ')');
      return { ok: true, changed: 1 };
    });
  }
  // Admin: one level for many cells at once (level cells only). All or nothing; cells that cannot be edited (a skill calculated from sub-skills, a record that does not exist) are skipped and reported.
  function directEditBulk(me, body) {
    needAdmin(me);
    if (!Array.isArray(body.cells) || !body.cells.length) throw err(400, 'cells list required');
    if (body.cells.length > 200) throw err(400, 'too many cells (max 200)');
    const cy = one('SELECT state FROM cycle WHERE year=?', Number(body.year));
    if (!cy) throw err(404, 'cycle not found');
    if (cy.state === 'Planned') throw err(409, 'a planned year has no records yet; open it first');
    const raw = body.newValue;
    if (!(raw === null || raw === undefined || String(raw).trim() === '' || (Number.isInteger(Number(raw)) && Number(raw) >= 0 && Number(raw) <= 5))) throw err(400, 'level must be 1-5 (0 or blank clears it)');
    if (!String(body.reason || '').trim()) throw err(400, 'a reason is required');
    const seen = new Set();
    for (const c of body.cells) {
      if (!/^(final|goal|self|reviewer)_(sub:\d+|level:[A-Za-z0-9_]+)$/.test(String(c.field || ''))) throw err(400, 'bulk edit works on level or goal cells only');
      const k = c.code + '|' + c.field; if (seen.has(k)) throw err(400, 'the same cell is selected twice');
      seen.add(k);
    }
    return tx(() => {
      let changed = 0, unchanged = 0; const skipped = [];
      for (const c of body.cells) {
        try { const r = directEdit(me, { code: c.code, year: body.year, field: c.field, newValue: raw, reason: body.reason }); if (r.changed) changed++; else unchanged++; }
        catch (e) { if (e && (e.code === 404 || e.code === 409)) skipped.push({ code: c.code, field: c.field, message: e.message }); else throw e; }
      }
      audit(me.email, 'Bulk edit', body.cells.length + ' cells ' + body.year, '-', changed + ' changed, ' + unchanged + ' unchanged, ' + skipped.length + ' skipped (' + String(body.reason).trim().slice(0, 200) + ')');
      return { ok: true, changed, unchanged, skipped };
    });
  }
  // Admin: different values for many cells at once (level or personal goal cells). Atomic; 404/409 cells are skipped and reported.
  function directEditBatch(me, body) {
    needAdmin(me);
    if (!Array.isArray(body.edits) || !body.edits.length) throw err(400, 'edits list required');
    if (body.edits.length > 500) throw err(400, 'too many edits (max 500)');
    const cy = one('SELECT state FROM cycle WHERE year=?', Number(body.year));
    if (!cy) throw err(404, 'cycle not found');
    if (cy.state === 'Planned') throw err(409, 'a planned year has no records yet; open it first');
    const reason = String(body.reason || '').trim();
    if (!reason) throw err(400, 'a reason is required');
    const approveEdited = !!body.approveEdited && cy.state === 'Open';
    const seen = new Set();
    for (const c of body.edits) {
      if (!c || !/^(final|goal|self|reviewer)_(sub:\d+|level:[A-Za-z0-9_]+)$/.test(String(c.field || ''))) throw err(400, 'batch edit works on level or goal cells only');
      const raw = c.newValue;
      if (!(raw === null || raw === undefined || String(raw).trim() === '' || (Number.isInteger(Number(raw)) && Number(raw) >= 0 && Number(raw) <= 5))) throw err(400, 'level must be 1-5 (0 or blank clears it)');
      const k = c.code + '|' + c.field; if (seen.has(k)) throw err(400, 'the same cell is selected twice');
      seen.add(k);
    }
    return tx(() => {
      let changed = 0, unchanged = 0, approved = 0; const skipped = [];
      const finCodes = new Set();
      for (const c of body.edits) {
        try {
          const r = directEdit(me, { code: c.code, year: body.year, field: c.field, newValue: c.newValue, reason });
          if (r.changed) changed++; else unchanged++;
          if (/^final_/.test(String(c.field || ''))) finCodes.add(c.code);
        } catch (e) { if (e && (e.code === 404 || e.code === 409)) skipped.push({ code: c.code, field: c.field, message: e.message }); else throw e; }
      }
      if (approveEdited && finCodes.size) {
        const y = Number(body.year), ts = stamp();
        for (const code of finCodes) {
          const e = one("SELECT id FROM employee WHERE code=? AND role='Engineer'", code);
          if (!e) continue;
          const res = run("UPDATE assessment_status SET status='Approved', goal_done=1, updated_at=? WHERE employee_id=? AND year=? AND status<>'Approved'", ts, e.id, y);
          if (res && res.changes > 0) approved++;
        }
      }
      audit(me.email, 'Batch edit', body.edits.length + ' cells ' + body.year, '-', changed + ' changed, ' + unchanged + ' unchanged' + (approved ? ', ' + approved + ' approved' : '') + ', ' + skipped.length + ' skipped (' + reason.slice(0, 200) + ')');
      return { ok: true, changed, unchanged, approved, skipped };
    });
  }
  // Admin: edit an engineer's entire assessment form (Personal goal, Self, Reviewer, Final, Notes, L&D, Status) in one atomic transaction.
  function directEditForm(me, body) {
    needAdmin(me);
    const y = Number(body.year), c = one('SELECT * FROM cycle WHERE year=?', y);
    if (!c) throw err(404, 'cycle not found');
    if (c.state === 'Planned') throw err(409, 'a planned year has no records yet; open it first');
    const closed = c.state === 'Closed';
    const reason = String(body.reason || '').trim(); if (!reason) throw err(400, 'a reason is required');
    const e = one("SELECT * FROM employee WHERE code=? AND role='Engineer'", String(body.code || '')); if (!e) throw err(404, 'engineer not found');
    const DSTATUS_MAP = {
      Draft: ['Draft', 0],
      GoalsReview: ['Draft', 2],
      GoalsSet: ['Draft', 1],
      SelfEvaluated: ['SelfEvaluated', 1],
      Reviewed: ['Reviewed', 1],
      Approved: ['Approved', 1],
    };
    const reqDstatus = body.dstatus != null && String(body.dstatus).trim() !== '' ? String(body.dstatus).trim() : null;
    if (reqDstatus && !DSTATUS_MAP[reqDstatus]) throw err(400, 'invalid status: ' + reqDstatus);
    const parseLv = (raw, what) => {
      if (raw === null || raw === undefined || String(raw).trim() === '' || Number(raw) === 0) return null;
      const n = Number(raw);
      if (!Number.isInteger(n) || n < 1 || n > 5) throw err(400, what + ' must be 1-5 (0 or blank clears it)');
      return n;
    };
    const skillsIn = body.skills && typeof body.skills === 'object' ? body.skills : {};
    return tx(() => {
      run('INSERT OR IGNORE INTO cycle_employee(year,employee_id,name,email,section,department,manager_email,exp_years,role,extra_roles,reviewer_id,approver_id,backup_approver_id,active) SELECT ?, id, name, email, section, department, manager_email, exp_years, role, extra_roles, reviewer_id, approver_id, backup_approver_id, active FROM employee WHERE id=? AND ?=1', y, e.id, closed ? 1 : 0);
      run("INSERT OR IGNORE INTO assessment_status(employee_id,year,status,opened,updated_after_review,updated_at) VALUES (?,?,'Draft',0,0,?)", e.id, y, stamp());
      fillPerson(y, e.id);
      const stBefore = one('SELECT status, goal_done FROM assessment_status WHERE employee_id=? AND year=?', e.id, y);
      const oldStatus = stBefore ? stBefore.status : 'Draft';
      let changed = 0, finChanged = false;
      const actSkills = activeSkills(y);
      const byCode = Object.fromEntries(actSkills.map(k => [k.code, k]));
      for (const [code, sk] of Object.entries(skillsIn)) {
        const k = byCode[code]; if (!k || !sk || typeof sk !== 'object') continue;
        const curA = one('SELECT * FROM assessment WHERE employee_id=? AND year=? AND skill_id=?', e.id, y, k.id) || {};
        let skDirty = false;
        const setTxt = (key, col, max) => {
          if (!(key in sk)) return;
          const nv = sk[key] == null || String(sk[key]).trim() === '' ? null : String(sk[key]).trim().slice(0, max);
          if ((curA[col] ?? null) !== nv) { run('UPDATE assessment SET ' + col + '=? WHERE employee_id=? AND year=? AND skill_id=?', nv, e.id, y, k.id); skDirty = true; changed++; }
        };
        setTxt('reviewerNote', 'reviewer_note', 1000);
        setTxt('finalNote', 'final_note', 1000);
        setTxt('ldPlan', 'ld_plan', 500);
        setTxt('ldActual', 'ld_actual', 500);

        const subs = all('SELECT b.id FROM subskill b WHERE b.skill_id=? AND b.active_from<=? AND (b.retired=0 OR b.id IN (SELECT subskill_id FROM sub_assessment WHERE year=?))', k.id, y, y);
        if (subs.length) {
          const okIds = new Set(subs.map(b => String(b.id)));
          const subsIn = sk.subs && typeof sk.subs === 'object' ? sk.subs : {};
          let sSelf = false, sRev = false, sFin = false, sGoal = false;
          for (const [sidStr, sv] of Object.entries(subsIn)) {
            if (!okIds.has(sidStr) || !sv || typeof sv !== 'object') continue;
            const sid = Number(sidStr);
            const curS = one('SELECT * FROM sub_assessment WHERE employee_id=? AND year=? AND subskill_id=?', e.id, y, sid) || {};
            const updLv = (key, col) => {
              if (!(key in sv)) return false;
              const nv = parseLv(sv[key], code + ' sub ' + sid + ' ' + key);
              if ((curS[col] ?? null) !== nv) {
                run('UPDATE sub_assessment SET ' + col + '=? WHERE employee_id=? AND year=? AND subskill_id=?', nv, e.id, y, sid);
                changed++;
                return true;
              }
              return false;
            };
            if (updLv('self', 'self_level')) sSelf = true;
            if (updLv('reviewer', 'reviewer_level')) sRev = true;
            if (updLv('final', 'final_level')) { sFin = true; finChanged = true; }
            if (updLv('goal', 'goal_level')) sGoal = true;
            for (const [tk, tc] of [['ldPlan', 'ld_plan'], ['ldActual', 'ld_actual']]) {
              if (!(tk in sv)) continue;
              const nv = sv[tk] == null || String(sv[tk]).trim() === '' ? null : String(sv[tk]).trim().slice(0, 500);
              if ((curS[tc] ?? null) !== nv) { run('UPDATE sub_assessment SET ' + tc + '=? WHERE employee_id=? AND year=? AND subskill_id=?', nv, e.id, y, sid); changed++; }
            }
          }
          if (sSelf) deriveSkillCol(e.id, y, k.id, 'self_level', 'self_level');
          if (sRev) deriveSkillCol(e.id, y, k.id, 'reviewer_level', 'reviewer_level');
          if (sGoal) deriveGoal(e.id, y, k.id);
          if ('finalOverride' in sk) {
            const ov = parseLv(sk.finalOverride, code + ' final override');
            if (ov != null) {
              if ((curA.final_level ?? null) !== ov) { run('UPDATE assessment SET final_level=? WHERE employee_id=? AND year=? AND skill_id=?', ov, e.id, y, k.id); skDirty = true; finChanged = true; changed++; }
            } else if (sFin || (curA.final_level != null)) {
              deriveSkill(e.id, y, k.id);
              finChanged = true;
            }
          } else if (sFin) {
            deriveSkill(e.id, y, k.id);
          }
        } else {
          for (const [key, col] of [['self', 'self_level'], ['reviewer', 'reviewer_level'], ['final', 'final_level'], ['target', 'target_level']]) {
            if (!(key in sk)) continue;
            const nv = parseLv(sk[key], code + ' ' + key);
            if ((curA[col] ?? null) !== nv) {
              run('UPDATE assessment SET ' + col + '=? WHERE employee_id=? AND year=? AND skill_id=?', nv, e.id, y, k.id);
              skDirty = true;
              if (col === 'final_level') finChanged = true;
              changed++;
            }
          }
        }
        if (skDirty) run('UPDATE assessment SET version=version+1 WHERE employee_id=? AND year=? AND skill_id=?', e.id, y, k.id);
      }
      let newStatus = oldStatus;
      let newGoalDone = stBefore ? stBefore.goal_done : 1;
      if (reqDstatus) {
        const [st, gd] = DSTATUS_MAP[reqDstatus];
        if (!stBefore || stBefore.status !== st || stBefore.goal_done !== gd) {
          run('UPDATE assessment_status SET status=?, goal_done=?, updated_at=? WHERE employee_id=? AND year=?', st, gd, stamp(), e.id, y);
          changed++;
        }
        newStatus = st; newGoalDone = gd;
      } else if (finChanged && closed) {
        syncStatus(e.id, y);
        const s2 = one('SELECT status, goal_done FROM assessment_status WHERE employee_id=? AND year=?', e.id, y);
        if (s2) { newStatus = s2.status; newGoalDone = s2.goal_done; }
      }
      const outDstatus = reqDstatus || newStatus;
      audit(me.email, 'Admin direct edit form', e.name + ' ' + y, oldStatus, newStatus + ' (' + changed + ' change(s): ' + reason.slice(0, 200) + ')');
      return { ok: true, changed, status: newStatus, goalDone: newGoalDone, dstatus: outDstatus };
    });
  }
  function mailGet(me, q) { needAdmin(me); if (!mail) throw err(409, 'mail module is not loaded'); return mail.status(Number(q && q.get && q.get('limit')) || 50); }
  function mailScan(me) { needAdmin(me); if (!mail) throw err(409, 'mail module is not loaded'); const r = mail.scan(); mail.flush(); return Object.assign({ ok: true }, r); }
  function mailTest(me, body) {
    needAdmin(me);
    const to = String(body.to || '').trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[a-z]{2,}$/.test(to)) throw err(400, 'invalid address');
    if (!mail || mail.mode() === 'off') throw err(409, 'mail is off (SKILL_MAIL=off): set SKILL_MAIL=dry-run or on and restart');
    const n = mail.test(to);
    if (!n) throw err(409, 'that address is not deliverable (a placeholder @example.com address in real mode, an opted-out or inactive person)');
    return { ok: true, queued: n };
  }
  // Teams: personal webhook links. A link is a secret: it is stored, never returned (only "set" / "not set") and never written to the audit log.
  function teamsGet(me) { needAdmin(me); if (!teams) throw err(409, 'teams module is not loaded'); return teams.adminView(); }
  function teamsScan(me) { needAdmin(me); if (!teams) throw err(409, 'teams module is not loaded'); return teams.scan(); }
  function teamsPerson(body) { const e = one('SELECT * FROM employee WHERE code=?', String(body.code || '')); if (!e) throw err(404, 'person not found'); return e; }
  function teamsHook(me, body) {
    needAdmin(me); if (!teams) throw err(409, 'teams module is not loaded');
    const e = teamsPerson(body), url = String(body.url == null ? '' : body.url).trim();
    if (url && !(url.length <= 2000 && /^https:\/\/[\x21-\x7e]+$/.test(url))) throw err(400, 'the webhook must be an https:// link (no spaces, plain ASCII)');
    teams.setHook(e.id, url || null);
    audit(me.email, url ? 'Teams webhook set' : 'Teams webhook removed', e.name, '-', '-');
    return { ok: true, set: !!url };
  }
  function teamsOptout(me, body) {
    needAdmin(me); if (!teams) throw err(409, 'teams module is not loaded');
    const e = teamsPerson(body), on = body.optOut === true;
    teams.setOptOut(e.id, on);
    audit(me.email, on ? 'Teams opt-out' : 'Teams opt-in', e.name, '-', '-');
    return { ok: true, optOut: on };
  }
  function teamsTest(me, body) {
    needAdmin(me); if (!teams) throw err(409, 'teams module is not loaded');
    const n = teams.queueTest(teamsPerson(body));
    if (!n) throw err(409, 'nothing queued: SKILL_TEAMS is not agent, or the person is not deliverable (placeholder @example.com address, opted out)');
    return { ok: true, queued: n };
  }
  function mailOptout(me, body) {
    needAdmin(me);
    const e = one('SELECT * FROM employee WHERE code=?', String(body.code || ''));
    if (!e) throw err(404, 'person not found');
    if (body.optOut === true) run('INSERT OR IGNORE INTO mail_optout(employee_id) VALUES (?)', e.id); else run('DELETE FROM mail_optout WHERE employee_id=?', e.id);
    audit(me.email, body.optOut === true ? 'Mail opt-out' : 'Mail opt-in', e.name, '-', '-');
    return { ok: true };
  }
  function peopleResetPassword(me, body) {
    needAdmin(me);
    if (!auth || auth.mode() !== 'password') throw err(409, 'Password authentication is disabled');
    const e = one('SELECT * FROM employee WHERE code=? AND active=1', String(body.code || ''));
    if (!e) throw err(404, 'person not found');
    if (e.id === me.id || String(e.email || '').toLowerCase() === String(me.email || '').toLowerCase()) {
      throw err(409, 'use the Password button in the top bar to change your own password');
    }
    const rmode = String(body.mode || '').trim().toLowerCase();
    if (rmode !== 'temp' && rmode !== 'clear') throw err(400, 'mode must be temp or clear');
    return tx(() => {
      auth.adminReset(me, e, { mode: rmode, tempPassword: body.tempPassword });
      return { ok: true, mode: rmode, email: e.email };
    });
  }
  function snapshotNow(me) {
    needAdmin(me);
    if (!snapshot || !snapshot.enabled) throw err(409, 'snapshot files are switched off (SKILL_SNAPSHOT=0)');
    try { return Object.assign({ ok: true }, snapshot.write()); } catch (e) { throw err(500, 'snapshot failed: ' + e.message); }
  }

  // ---------- router: returns undefined when the path is not ours ----------
  function handle(method, p, q, body, me, year) {
    if (!p.startsWith('/api/admin/') && !p.startsWith('/api/my-targets') && !p.startsWith('/api/my-team')) return undefined;
    body = body && typeof body === 'object' ? body : {};
    switch (method + ' ' + p) {
      case 'GET /api/admin/overview': return overview(me);
      case 'GET /api/admin/skills': return skillsGet(me);
      case 'POST /api/admin/skills/save': return skillsSave(me, body);
      case 'GET /api/admin/cycles': return cyclesGet(me);
      case 'POST /api/admin/cycles/save': return cyclesSave(me, body);
      case 'POST /api/admin/cycles/plan': return cyclesPlan(me);
      case 'POST /api/admin/cycles/open': return cyclesOpen(me, body);
      case 'POST /api/admin/cycles/close': return cyclesClose(me, body);
      case 'GET /api/admin/people': return peopleGet(me);
      case 'POST /api/admin/people/save': return peopleSave(me, body);
      case 'POST /api/admin/people/add': return peopleAdd(me, body);
      case 'POST /api/admin/people/save-bulk': return peopleSaveBulk(me, body);
      case 'POST /api/admin/people/active': return peopleActive(me, body);
      case 'POST /api/admin/people/import': return peopleImport(me, body);
      case 'POST /api/admin/people/deactivate-domain': return peopleDeactivateDomain(me, body);
      case 'POST /api/admin/people/reset-password': return peopleResetPassword(me, body);
      case 'POST /api/admin/snapshot': return snapshotNow(me);
      case 'POST /api/admin/cycles/addpast': return cyclesAddPast(me, body);
      case 'POST /api/admin/cycles/syncpast': return cyclesSyncPast(me, body);
      case 'POST /api/admin/cycles/addperson': return cyclesAddPerson(me, body);
      case 'POST /api/admin/direct-edit': return directEdit(me, body);
      case 'GET /api/admin/past-people': return pastPeopleGet(me, q.get('py'));
      case 'POST /api/admin/past-people/save': return pastPersonSave(me, body);
      case 'POST /api/admin/departments/rename': return departmentRename(me, body);
      case 'POST /api/admin/people/bulk-change': return peopleBulkChange(me, body);
      case 'POST /api/admin/targets/bulk': return targetsBulk(me, year, body);
      case 'POST /api/admin/direct-edit-bulk': return directEditBulk(me, body);
      case 'POST /api/admin/direct-edit-batch': return directEditBatch(me, body);
      case 'POST /api/admin/direct-edit-form': return directEditForm(me, body);
      case 'GET /api/admin/mail': return mailGet(me, q);
      case 'POST /api/admin/mail/scan': return mailScan(me);
      case 'POST /api/admin/mail/test': return mailTest(me, body);
      case 'POST /api/admin/mail/optout': return mailOptout(me, body);
      case 'GET /api/admin/teams': return teamsGet(me);
      case 'POST /api/admin/teams/scan': return teamsScan(me);
      case 'POST /api/admin/teams/hook': return teamsHook(me, body);
      case 'POST /api/admin/teams/test': return teamsTest(me, body);
      case 'POST /api/admin/teams/optout': return teamsOptout(me, body);
      case 'GET /api/my-targets': return myTargetsGet(me, year);
      case 'POST /api/my-targets/save': return targetsSave(me, year, body, myScopesOrThrow(me));
      case 'GET /api/my-team': return myTeamGet(me);
      case 'POST /api/my-team/save': return peopleSave(me, body, { scope: teamScope(me) });
      case 'POST /api/my-team/save-bulk': return peopleSaveBulk(me, body, { scope: teamScope(me) });
      case 'POST /api/my-team/add': return peopleAdd(me, body, { scope: teamScope(me) });
      case 'POST /api/my-team/active': return peopleActive(me, body, { scope: teamScope(me) });
      case 'GET /api/admin/targets': return targetsGet(me, year);
      case 'POST /api/admin/targets/save': return targetsSave(me, year, body);
      case 'GET /api/admin/scale': return scaleGet(me);
      case 'POST /api/admin/level-defs/save': return levelDefsSave(me, body);
      case 'POST /api/admin/scale/save': return scaleSave(me, body);
      default: return undefined;
    }
  }
  return { handle };
}

module.exports = create;