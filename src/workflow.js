'use strict';
// Phase 2 write side: assessment workflow, change requests, audit log. Node built-ins only.
// Auth is still the ?as=<email> stub from server.js: NOT secure until SSO is connected.

class HttpError extends Error { constructor(code, msg) { super(msg); this.code = code; } }
const err = (c, m) => new HttpError(c, m);
const { hasRole } = require('./roles.js');

const NEXT = { Draft: 'SelfEvaluated', SelfEvaluated: 'Reviewed', Reviewed: 'Approved' };
const PREV = { SelfEvaluated: 'Draft', Reviewed: 'SelfEvaluated' };
const STAGE = { Draft: 'self', SelfEvaluated: 'review', Reviewed: 'final' };
// Goal stages (assessment_status.goal_done): 0 = open (engineer sets goals + L&D plan), 2 = in review (reviewer confirms or sends back), 1 = confirmed (self-eval open)
const stageOf = (st, cy) => (st.status === 'Draft' && cy && cy.goal_due ? (st.goal_done === 0 ? 'goal' : st.goal_done === 2 ? 'goal_review' : 'self') : STAGE[st.status]);
const COL = { self: ['self_level', 'self_note'], review: ['reviewer_level', 'reviewer_note'], final: ['final_level', 'final_note'] };
const isLevel = v => Number.isInteger(v) && v >= 1 && v <= 5;

function create(db, { visible }) {
  const all = (s, ...p) => db.prepare(s).all(...p);
  const one = (s, ...p) => db.prepare(s).get(...p);
  const run = (s, ...p) => db.prepare(s).run(...p);
  const stamp = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16).replace('T', ' ');
  const isAdmin = me => hasRole(me, 'Admin');
  const isTestAdmin = me => process.env.SKILL_TEST_MODE === '1' && isAdmin(me);

  function tx(fn) {
    db.exec('BEGIN');
    try { const r = fn(); db.exec('COMMIT'); return r; }
    catch (e) { try { db.exec('ROLLBACK'); } catch (_) { /* ignore */ } throw e; }
  }
  function audit(actor, action, object, before, after) {
    const id = Number(run('INSERT INTO audit_log(ts,actor,action,object,before,after) VALUES (?,?,?,?,?,?)',
      stamp(), actor, action, object, before == null ? null : String(before), after == null ? null : String(after)).lastInsertRowid);
    run('UPDATE audit_log SET version=? WHERE id=?', 'v' + id, id);
    return 'v' + id;
  }

  // ---- who may act (slides 15, 24, 27) ----
  const canReview = (me, e) => me.id === e.reviewer_id && me.id !== e.id;
  function canApprove(me, e) {
    if (me.id === e.id) return false;                                   // nobody approves themselves
    if (e.reviewer_id === e.approver_id) return hasRole(me, 'DeptHead') && (me.department == null || e.department == null || me.department === e.department); // Reviewer = Approver: the head of the engineer's own department approves
    return me.id === e.approver_id || me.id === e.backup_approver_id;
  }
  const personInfo = id => (id ? one('SELECT id, name, email FROM employee WHERE id=? AND active=1', id) : null);
  function approverInfo(e) {
    if (e.reviewer_id === e.approver_id) {
      const heads = all('SELECT id, name, email, role, extra_roles, department FROM employee WHERE active=1').filter(p => p.id !== e.id && hasRole(p, 'DeptHead') && (p.department == null || e.department == null || p.department === e.department));
      return { role: 'Department Head', name: heads.map(h => h.name).join(', ') || 'Department Head', email: heads.map(h => h.email).join(', ') };
    }
    const ap = personInfo(e.approver_id);
    const bk = e.backup_approver_id && e.backup_approver_id !== e.approver_id ? personInfo(e.backup_approver_id) : null;
    const name = ap ? (bk ? ap.name + ' (backup: ' + bk.name + ')' : ap.name) : (bk ? bk.name : 'Approver');
    const email = [ap, bk].filter(Boolean).map(p => p.email).join(', ');
    return { role: 'Approver', name, email };
  }
  function receiverFor(e, stage) {
    if (stage === 'goal') {
      const rev = personInfo(e.reviewer_id);
      return { role: 'Reviewer', name: rev ? rev.name : 'Unassigned reviewer', email: rev ? rev.email : '' };
    }
    if (stage === 'goal_review') return { role: 'Engineer (Self-evaluation)', name: e.name, email: e.email };
    if (stage === 'self') {
      const rev = personInfo(e.reviewer_id);
      return { role: 'Reviewer', name: rev ? rev.name : 'Unassigned reviewer', email: rev ? rev.email : '' };
    }
    if (stage === 'review') return approverInfo(e);
    if (stage === 'final') return { role: 'Engineer', name: e.name, email: e.email };
    return null;
  }
  function rejectReceiver(e, toStatus) {
    if (toStatus === 'Draft') return { role: 'Engineer', name: e.name, email: e.email };
    if (toStatus === 'SelfEvaluated') {
      const rev = personInfo(e.reviewer_id);
      return { role: 'Reviewer', name: rev ? rev.name : 'Unassigned reviewer', email: rev ? rev.email : '' };
    }
    return null;
  }
  const isActor = (stage, me, e) =>
    isAdmin(me) || ((stage === 'self' || stage === 'goal') ? me.id === e.id : (stage === 'review' || stage === 'goal_review') ? canReview(me, e) : stage === 'final' ? canApprove(me, e) : false);

  function ctx(code, year, me) {
    const e = one("SELECT * FROM employee WHERE code=? AND role='Engineer' AND active=1", code);
    if (!e || !visible(me, e)) throw err(404, 'engineer not found or not permitted');
    const cy = one('SELECT * FROM cycle WHERE year=?', year);
    const st = one('SELECT * FROM assessment_status WHERE employee_id=? AND year=?', e.id, year);
    if (!cy || !st) throw err(404, 'no assessment for this year');
    return { e, cy, st, year };
  }
  function gate(x, me) {
    if (x.cy.state !== 'Open') throw err(409, 'cycle ' + x.year + ' is ' + x.cy.state.toLowerCase() + ' and read-only');
    const stage = stageOf(x.st, x.cy);
    if (!stage) throw err(409, 'approved records are locked; use a change request');
    if (!isActor(stage, me, x.e)) throw err(403, 'you cannot edit this record at status ' + x.st.status);
    return stage;
  }
  const activeSkills = year => all('SELECT k.id,k.code,COALESCE(cs.name,k.name) name FROM skill k LEFT JOIN cycle_skill cs ON cs.skill_id=k.id AND cs.year=? WHERE k.active_from<=? AND (k.retired_from IS NULL OR k.retired_from>?) ORDER BY k.sort_order', year, year, year);

  // ---- sub-skills: the skill level is derived (weighted mean of sub-skill levels, rounded half up) ----
  const subsOf = (year, skillId) => all(`SELECT b.id, COALESCE(cb.name,b.name) name, COALESCE(cb.share,b.share) share FROM subskill b LEFT JOIN cycle_subskill cb ON cb.subskill_id=b.id AND cb.year=? WHERE b.skill_id=? AND b.active_from<=?
    AND (b.retired=0 OR b.id IN (SELECT subskill_id FROM sub_assessment WHERE year=?)) ORDER BY b.id`, year, skillId, year, year);
  const wmean = (subs, lv) => { let S = 0, T = 0; subs.forEach((b, i) => { S += b.share * lv[i]; T += b.share; }); return T > 0 ? Math.floor((2 * S + T) / (2 * T)) : null; };
  const hasSubs = (year, code) => { const k = one('SELECT id FROM skill WHERE code=?', code); return !!k && subsOf(year, k.id).length > 0; };
  function derivedLevel(x, k, col) {
    // undefined: the skill has no sub-skills; null: some sub-skill has no level yet
    const subs = subsOf(x.year, k.id); if (!subs.length) return undefined;
    const m = Object.fromEntries(all('SELECT subskill_id id, ' + col + ' lv FROM sub_assessment WHERE employee_id=? AND year=?', x.e.id, x.year).map(r => [r.id, r.lv]));
    const lv = subs.map(b => m[b.id]);
    return lv.some(v => v == null) ? null : wmean(subs, lv);
  }
  function setSkillCol(x, k, col, v) {
    run('INSERT INTO assessment(employee_id,year,skill_id) VALUES (?,?,?) ON CONFLICT(employee_id,year,skill_id) DO NOTHING', x.e.id, x.year, k.id);
    run('UPDATE assessment SET ' + col + '=? WHERE employee_id=? AND year=? AND skill_id=?', v, x.e.id, x.year, k.id);
  }
  const parseLevel = (v, what) => { if (v === null || v === '' || v === undefined) return null; const n = Number(v); if (!isLevel(n)) throw err(400, what + ' must be an integer 1-5'); return n; };

  // goals: per sub-skill (goals: {subId: level}); the skill goal (assessment.target_level) is the weighted mean, or typed directly for a skill without sub-skills
  function goalWrite(x, k, v, subs, c) {
    if (!subs.length) { if ('target' in v) setSkillCol(x, k, 'target_level', parseLevel(v.target, 'goal for ' + c)); return; }
    if (v.goals != null) {
      if (typeof v.goals !== 'object') throw err(400, c + ': goals must be an object');
      const ok = new Set(subs.map(b => String(b.id)));
      for (const [sid, gv] of Object.entries(v.goals)) {
        if (!ok.has(sid)) throw err(400, 'unknown sub-skill ' + sid + ' for ' + c);
        const lv = parseLevel(gv, 'goal for ' + c + ' sub-skill ' + sid);
        run('INSERT INTO sub_assessment(employee_id,year,subskill_id) VALUES (?,?,?) ON CONFLICT(employee_id,year,subskill_id) DO NOTHING', x.e.id, x.year, Number(sid));
        run('UPDATE sub_assessment SET goal_level=? WHERE employee_id=? AND year=? AND subskill_id=?', lv, x.e.id, x.year, Number(sid));
      }
      const m = Object.fromEntries(all('SELECT subskill_id id, goal_level lv FROM sub_assessment WHERE employee_id=? AND year=?', x.e.id, x.year).map(r => [r.id, r.lv]));
      const lvs = subs.map(b => m[b.id]);
      setSkillCol(x, k, 'target_level', lvs.some(q => q == null) ? null : wmean(subs, lvs));
    }
  }
  function writeLevels(x, stage, levels) {
    if (levels == null) return;
    if (typeof levels !== 'object') throw err(400, 'levels must be an object');
    const by = Object.fromEntries(activeSkills(x.year).map(k => [k.code, k]));
    const [lc, nc] = COL[stage] || [null, null];
    for (const [c, v] of Object.entries(levels)) {
      const k = by[c]; if (!k) throw err(400, 'unknown or inactive skill ' + c);
      if (!v || typeof v !== 'object') throw err(400, 'invalid entry for ' + c);
      const subs = subsOf(x.year, k.id);
      if (v.note != null && nc) setSkillCol(x, k, nc, String(v.note).slice(0, 1000));
      const canPlan = stage === 'goal' || (stage === 'self' && !x.cy.goal_due);
      const canActual = stage === 'self';
      for (const [key, col, allow] of [['ldPlan', 'ld_plan', canPlan], ['ldActual', 'ld_actual', canActual]]) {   // L&D plan in goal stage (locked once submitted); L&D actual in self-eval
        if (!allow || v[key] == null) continue;
        run('INSERT OR IGNORE INTO assessment(employee_id,year,skill_id) VALUES (?,?,?)', x.e.id, x.year, k.id);
        run('UPDATE assessment SET ' + col + '=? WHERE employee_id=? AND year=? AND skill_id=?', String(v[key]).trim().slice(0, 500) || null, x.e.id, x.year, k.id);
      }
      if (subs.length) {
        const okSub = new Set(subs.map(b => String(b.id)));
        for (const [skey, scol, allow] of [['subLdPlan', 'ld_plan', canPlan], ['subLdActual', 'ld_actual', canActual]]) {
          if (!allow || !v[skey] || typeof v[skey] !== 'object') continue;
          for (const [sid, txt] of Object.entries(v[skey])) {
            if (!okSub.has(sid)) throw err(400, 'unknown sub-skill ' + sid + ' for ' + c);
            run('INSERT INTO sub_assessment(employee_id,year,subskill_id) VALUES (?,?,?) ON CONFLICT(employee_id,year,subskill_id) DO NOTHING', x.e.id, x.year, Number(sid));
            run('UPDATE sub_assessment SET ' + scol + '=? WHERE employee_id=? AND year=? AND subskill_id=?', String(txt == null ? '' : txt).trim().slice(0, 500) || null, x.e.id, x.year, Number(sid));
          }
        }
      }
      if (stage === 'goal') { goalWrite(x, k, v, subs, c); continue; }
      if ('target' in v && stage === 'self' && !x.cy.goal_due) setSkillCol(x, k, 'target_level', parseLevel(v.target, 'target for ' + c));   // the person's own target level for the skill, set in the self-evaluation
      if (!subs.length) {   // a skill without sub-skills is rated directly
        if ('level' in v) setSkillCol(x, k, lc, parseLevel(v.level, 'level for ' + c));
        continue;
      }
      if (v.subs != null) {
        if (typeof v.subs !== 'object') throw err(400, c + ': subs must be an object');
        const ok = new Set(subs.map(b => String(b.id)));
        for (const [sid, sv] of Object.entries(v.subs)) {
          if (!ok.has(sid)) throw err(400, 'unknown sub-skill ' + sid + ' for ' + c);
          const lv = parseLevel(sv && typeof sv === 'object' ? sv.level : sv, 'level for ' + c + ' sub-skill ' + sid);
          run('INSERT INTO sub_assessment(employee_id,year,subskill_id) VALUES (?,?,?) ON CONFLICT(employee_id,year,subskill_id) DO NOTHING', x.e.id, x.year, Number(sid));
          run('UPDATE sub_assessment SET ' + lc + '=? WHERE employee_id=? AND year=? AND subskill_id=?', lv, x.e.id, x.year, Number(sid));
        }
        setSkillCol(x, k, lc, derivedLevel(x, k, lc));
      }
      if ('level' in v) {   // the skill level is calculated; only the approver may override it (with a comment)
        if (stage !== 'final') throw err(400, c + ': rate its sub-skills; the skill level is calculated');
        const ov = parseLevel(v.level, 'level for ' + c), d = derivedLevel(x, k, lc);
        if (ov === null) setSkillCol(x, k, lc, d);
        else { if (d == null) throw err(400, c + ': rate every sub-skill before overriding the calculated level'); setSkillCol(x, k, lc, ov); }
      }
    }
  }
  const goalSummary = x => all('SELECT k.code c, a.target_level t FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=? ORDER BY k.sort_order', x.e.id, x.year).map(r => r.c + ':' + (r.t == null ? '-' : r.t)).join(' ');
  function needGoals(x) {
    const miss = [];
    for (const k of activeSkills(x.year)) {
      const subs = subsOf(x.year, k.id);
      if (!subs.length) { const a = one('SELECT target_level t FROM assessment WHERE employee_id=? AND year=? AND skill_id=?', x.e.id, x.year, k.id); if (!a || a.t == null) miss.push(k.code); continue; }
      const m = Object.fromEntries(all('SELECT subskill_id id, goal_level lv FROM sub_assessment WHERE employee_id=? AND year=?', x.e.id, x.year).map(r => [r.id, r.lv]));
      if (subs.some(b => m[b.id] == null)) miss.push(k.code);
    }
    if (miss.length) throw err(400, 'missing goal for: ' + miss.join(', '));
  }
  function needComplete(x, stage) {
    const [lc] = COL[stage];
    const rows = all(`SELECT k.code, a.self_level, a.reviewer_level, a.final_level, a.final_note
      FROM skill k LEFT JOIN assessment a ON a.skill_id=k.id AND a.employee_id=? AND a.year=?
      WHERE k.active_from<=? AND (k.retired_from IS NULL OR k.retired_from>?) ORDER BY k.sort_order`, x.e.id, x.year, x.year, x.year);
    const missing = rows.filter(r => r[lc] == null).map(r => r.code);
    if (missing.length) throw err(400, 'missing level for: ' + missing.join(', '));
    if (stage === 'final') {
      const nd = rows.filter(r => r.reviewer_level != null && Math.abs(r.final_level - r.reviewer_level) >= 2 && !String(r.final_note || '').trim()).map(r => r.code);
      if (nd.length) throw err(400, 'final differs from reviewer by 2 or more; add a comment for: ' + nd.join(', '));
      const ov = [];
      for (const k of activeSkills(x.year)) {
        const d = derivedLevel(x, k, 'final_level'), r = rows.find(z => z.code === k.code);
        if (d != null && r && r.final_level !== d && !String(r.final_note || '').trim()) ov.push(k.code);
      }
      if (ov.length) throw err(400, 'final level differs from the calculated value; add a comment for: ' + ov.join(', '));
    }
  }
  function setStatus(x, status, extra = '') {
    run('UPDATE assessment_status SET status=?, updated_at=?' + extra + ' WHERE employee_id=? AND year=?', status, stamp(), x.e.id, x.year);
  }

  // ---- form (what the editor shows) ----
  function formPast(code, year, me, q) {
    const e = one("SELECT * FROM employee WHERE code=? AND role='Engineer'", code);
    if (!e || !visible(me, e)) throw err(404, 'engineer not found or not permitted');
    const from = Number(q.get('from'));
    if (!Number.isInteger(from) || from >= year) throw err(400, 'choose an earlier year');
    const st = one('SELECT status FROM assessment_status WHERE employee_id=? AND year=?', e.id, from);
    if (!st || st.status !== 'Approved') throw err(404, 'no approved record in ' + from);
    const skills = all('SELECT a.final_level, a.target_level, a.ld_plan, a.ld_actual, k.code FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=?', e.id, from).map(a => ({ code: a.code, final: a.final_level ?? null, target: a.target_level ?? null, ldPlan: a.ld_plan ?? '', ldActual: a.ld_actual ?? '' }));
    const subs = Object.fromEntries(all('SELECT subskill_id id, final_level lv FROM sub_assessment WHERE employee_id=? AND year=?', e.id, from).map(s => [s.id, s.lv ?? null]));
    const subGoals = Object.fromEntries(all('SELECT subskill_id id, goal_level lv FROM sub_assessment WHERE employee_id=? AND year=?', e.id, from).map(s => [s.id, s.lv ?? null]));
    const subLdPlan = Object.fromEntries(all('SELECT subskill_id id, ld_plan v FROM sub_assessment WHERE employee_id=? AND year=?', e.id, from).map(s => [s.id, s.v ?? '']));
    const subLdActual = Object.fromEntries(all('SELECT subskill_id id, ld_actual v FROM sub_assessment WHERE employee_id=? AND year=?', e.id, from).map(s => [s.id, s.v ?? '']));
    return { from, skills, subs, subGoals, subLdPlan, subLdActual };
  }
  function form(code, year, me) {
    const x = ctx(code, year, me), { e, cy, st } = x;
    const stage = stageOf(st, cy) || null;
    const edit = cy.state === 'Open' && !!stage && stage !== 'goal_review' && isActor(stage, me, e);
    const canConfirmGoals = cy.state === 'Open' && stage === 'goal_review' && (canReview(me, e) || isAdmin(me));
    if (edit && stage === 'review' && !st.opened) run('UPDATE assessment_status SET opened=1 WHERE employee_id=? AND year=?', e.id, year);
    const hide = me.id === e.id && st.status !== 'Approved' && !isAdmin(me);   // engineer does not see reviewer / final until approved
    const A = Object.fromEntries(all('SELECT a.*, k.code skill FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=?', e.id, year).map(a => [a.skill, a]));
    const SA = Object.fromEntries(all('SELECT * FROM sub_assessment WHERE employee_id=? AND year=?', e.id, year).map(s => [s.subskill_id, s]));
    const objName = e.name + ' ' + year;
    const lw = one("SELECT ts,actor,action,after FROM audit_log WHERE action IN ('Sent back','Submitted goals','Confirmed goals','Submitted self level','Submitted review level') AND object=? ORDER BY id DESC LIMIT 1", objName);
    const nameOf = em => { if (!em) return ''; const r = one('SELECT name FROM employee WHERE lower(email)=?', String(em).toLowerCase()); return r ? r.name : em; };
    let sentBack = null;
    if (lw && lw.action === 'Sent back' && lw.after) {
      if (stage === 'goal' && (lw.after.startsWith('Goal: ') || lw.after.startsWith('Draft: '))) sentBack = { ts: lw.ts, by: lw.actor, byName: nameOf(lw.actor), comment: lw.after.slice(lw.after.indexOf(': ') + 2) };
      else if (stage === 'self' && lw.after.startsWith('Draft: ')) sentBack = { ts: lw.ts, by: lw.actor, byName: nameOf(lw.actor), comment: lw.after.slice(7) };
      else if (stage === 'review' && lw.after.startsWith('SelfEvaluated: ')) sentBack = { ts: lw.ts, by: lw.actor, byName: nameOf(lw.actor), comment: lw.after.slice(15) };
    }
    const gf = one("SELECT ts,actor,action,after FROM audit_log WHERE action IN ('Confirmed goals','Reopened goals','Submitted goals') AND object=? ORDER BY id DESC LIMIT 1", objName);
    const goalFeedback = st.goal_done === 1 && gf && gf.action === 'Confirmed goals' && gf.after && gf.after.startsWith('Confirmed: ') ? { ts: gf.ts, by: gf.actor, byName: nameOf(gf.actor), comment: gf.after.slice(11) } : null;
    const rev = personInfo(e.reviewer_id);
    const apInfo = approverInfo(e);
    const dstatus = st.status === 'Draft'
      ? (cy.goal_due && st.goal_done === 2 ? 'GoalsReview' : cy.goal_due && st.goal_done === 1 && !!one('SELECT 1 x FROM sub_assessment WHERE employee_id=? AND year=? AND goal_level IS NOT NULL', e.id, year) ? 'GoalsSet' : 'Draft')
      : st.status;
    return {
      year, cycleState: cy.state, adminEdit: isAdmin(me), testAdmin: isTestAdmin(me), goalFlow: !!cy.goal_due, goalDue: cy.goal_due || null, pastYears: all("SELECT year FROM assessment_status WHERE employee_id=? AND year<? AND status='Approved' ORDER BY year DESC", e.id, year).map(r => r.year),
      engineer: { code: e.code, name: e.name, section: e.section, status: st.status, dstatus, goalStage: st.status === 'Draft' && st.goal_done === 0 && !!cy.goal_due },
      routing: { reviewer: rev ? { name: rev.name, email: rev.email } : null, approver: apInfo, watcher: apInfo, nextReceiver: receiverFor(e, stage) },
      stage, canEdit: edit, canSubmit: edit && st.status !== 'Reviewed', canConfirmGoals,
      canEditLdPlan: edit && (stage === 'goal' || (stage === 'self' && !cy.goal_due)),
      canEditLdActual: edit && stage === 'self',
      canReject: cy.state === 'Open' && (canConfirmGoals || (edit && st.status !== 'Draft')), canApprove: edit && st.status === 'Reviewed', canReopenGoals: cy.state === 'Open' && !!cy.goal_due && st.status === 'Draft' && (st.goal_done === 1 || st.goal_done === 2) && (me.id === e.id || hasRole(me, 'Admin')),
      sentBack, goalFeedback,
      skills: activeSkills(year).map(k => {
        const a = A[k.code] || {};
        const subs = subsOf(year, k.id).map(b => { const s = SA[b.id] || {};
          return { id: b.id, name: b.name, share: b.share, goal: s.goal_level ?? null, self: s.self_level ?? null, reviewer: hide ? null : s.reviewer_level ?? null, final: hide ? null : s.final_level ?? null, ldPlan: s.ld_plan ?? '', ldActual: s.ld_actual ?? '' }; });
        const dF = subs.length && !hide ? derivedLevel(x, k, 'final_level') : null;
        return { code: k.code, name: k.name, self: a.self_level ?? null, selfNote: a.self_note ?? '',
          reviewer: hide ? null : a.reviewer_level ?? null, reviewerNote: hide ? '' : a.reviewer_note ?? '',
          final: hide ? null : a.final_level ?? null, finalNote: hide ? '' : a.final_note ?? '', ldPlan: a.ld_plan ?? '', ldActual: a.ld_actual ?? '', target: a.target_level ?? null,
          subs, override: dF != null && a.final_level != null && a.final_level !== dF };
      }),
    };
  }
  // ---- workflow actions ----
  const save = (code, year, me, body) => tx(() => {
    const x = ctx(code, year, me), stage = gate(x, me);
    if (stage === 'goal_review') throw err(409, 'goals are in review; confirm them or send them back with feedback');
    writeLevels(x, stage, body.levels);
    return { ok: true, status: x.st.status };
  });
  function _confirmGoals(x, me, body) {
    const comment = String((body && body.comment) || '').trim().slice(0, 500);
    run('UPDATE assessment_status SET goal_done=1, updated_at=? WHERE employee_id=? AND year=?', stamp(), x.e.id, x.year);
    const v = audit(me.email, 'Confirmed goals', x.e.name + ' ' + x.year, 'goals in review', comment ? 'Confirmed: ' + comment : 'Confirmed');
    return { ok: true, status: x.st.status, goalsConfirmed: true, receiver: receiverFor(x.e, 'goal_review'), watcher: approverInfo(x.e), version: v };
  }
  const confirmGoals = (code, year, me, body) => tx(() => {
    const x = ctx(code, year, me), stage = gate(x, me);
    if (stage !== 'goal_review') throw err(409, 'goals are not awaiting confirmation');
    return _confirmGoals(x, me, body);
  });
  const submit = (code, year, me, body) => tx(() => {
    const x = ctx(code, year, me), stage = gate(x, me);
    if (stage === 'goal_review') return _confirmGoals(x, me, body);
    if (x.st.status === 'Reviewed') return _approve(code, year, me, body);
    writeLevels(x, stage, body.levels);
    if (stage === 'goal') {
      needGoals(x);
      run('UPDATE assessment_status SET goal_done=2, updated_at=? WHERE employee_id=? AND year=?', stamp(), x.e.id, x.year);
      return { ok: true, status: x.st.status, goalsSubmitted: true, receiver: receiverFor(x.e, 'goal'), watcher: approverInfo(x.e), version: audit(me.email, 'Submitted goals', x.e.name + ' ' + x.year, 'goals open', goalSummary(x)) };
    }
    needComplete(x, stage);
    const to = NEXT[x.st.status];
    setStatus(x, to, to === 'SelfEvaluated' ? ', opened=0, updated_after_review=0' : to === 'Reviewed' ? ', opened=1' : '');
    const v = audit(me.email, 'Submitted ' + stage + ' level', x.e.name + ' ' + x.year, x.st.status, to);
    return { ok: true, status: to, receiver: receiverFor(x.e, stage), watcher: approverInfo(x.e), version: v };
  });
  const reject = (code, year, me, body) => tx(() => {
    const x = ctx(code, year, me), stage = gate(x, me);
    if (stage === 'goal_review') {
      const comment = String(body.comment || '').trim(); if (!comment) throw err(400, 'a comment is required to send back');
      run('UPDATE assessment_status SET goal_done=0, updated_at=? WHERE employee_id=? AND year=?', stamp(), x.e.id, x.year);
      const v = audit(me.email, 'Sent back', x.e.name + ' ' + x.year, 'GoalsReview', 'Goal: ' + comment.slice(0, 500));
      return { ok: true, status: 'Draft', goalsSentBack: true, receiver: rejectReceiver(x.e, 'Draft'), watcher: approverInfo(x.e), version: v };
    }
    const to = PREV[x.st.status]; if (!to) throw err(409, 'a draft cannot be sent back');
    const comment = String(body.comment || '').trim(); if (!comment) throw err(400, 'a comment is required to send back');
    setStatus(x, to, ', opened=0' + (to === 'Draft' && body.reopenGoals === true && x.cy.goal_due ? ', goal_done=0' : ''));
    const v = audit(me.email, 'Sent back', x.e.name + ' ' + x.year, x.st.status, to + ': ' + comment.slice(0, 500));
    return { ok: true, status: to, receiver: rejectReceiver(x.e, to), watcher: approverInfo(x.e), version: v };
  });
  const reopenGoals = (code, year, me) => tx(() => {
    const x = ctx(code, year, me);
    if (x.cy.state !== 'Open') throw err(409, 'cycle ' + x.year + ' is not open');
    if (!x.cy.goal_due) throw err(409, 'this cycle has no goal step');
    if (me.id !== x.e.id && !hasRole(me, 'Admin')) throw err(403, 'only the engineer can reopen the goals');
    if (x.st.status !== 'Draft') throw err(409, 'the self-evaluation was already submitted: ask the reviewer to send it back and reopen the goals');
    if (x.st.goal_done === 0) throw err(409, 'the goals are already open');
    run('UPDATE assessment_status SET goal_done=0, updated_at=? WHERE employee_id=? AND year=?', stamp(), x.e.id, x.year);
    return { ok: true, version: audit(me.email, 'Reopened goals', x.e.name + ' ' + x.year, goalSummary(x), 'goals open') };
  });
  function _approve(code, year, me, body) {
    const x = ctx(code, year, me); gate(x, me);
    if (x.st.status !== 'Reviewed') throw err(409, 'only reviewed records can be approved');
    if (body && body.levels) writeLevels(x, 'final', body.levels);
    run('UPDATE sub_assessment SET final_level=reviewer_level WHERE employee_id=? AND year=? AND final_level IS NULL AND reviewer_level IS NOT NULL', x.e.id, x.year);
    for (const k of activeSkills(x.year)) {
      const cur = one('SELECT final_level FROM assessment WHERE employee_id=? AND year=? AND skill_id=?', x.e.id, x.year, k.id);
      const d = derivedLevel(x, k, 'final_level');
      if (d != null && (!cur || cur.final_level == null)) setSkillCol(x, k, 'final_level', d);
    }
    run('UPDATE assessment SET final_level=reviewer_level WHERE employee_id=? AND year=? AND final_level IS NULL AND reviewer_level IS NOT NULL', x.e.id, x.year);
    needComplete(x, 'final');
    setStatus(x, 'Approved');
    const v = audit(me.email, 'Approved final level', x.e.name + ' ' + x.year, 'Reviewed', 'Approved');
    return { ok: true, status: 'Approved', receiver: receiverFor(x.e, 'final'), watcher: approverInfo(x.e), version: v };
  }
  const approve = (code, year, me, body) => tx(() => _approve(code, year, me, body));

  // ---- change requests (after approval) ----
  const fieldLabel = f => {
    if (f === 'exp_years') return 'experience';
    const lm = /^ld_(plan|actual):(.+)$/.exec(f); if (lm) return 'L&D ' + lm[1] + ' / ' + lm[2];
    const lms = /^ld_(plan|actual)_sub:(\d+)$/.exec(f);
    if (lms) { const b = one('SELECT b.name, k.code FROM subskill b JOIN skill k ON k.id=b.skill_id WHERE b.id=?', Number(lms[2])); return b ? 'L&D ' + lms[1] + ' / ' + b.code + ' / ' + b.name : f; }
    const m = /^final_sub:(\d+)$/.exec(f);
    if (m) { const b = one('SELECT b.name, k.code FROM subskill b JOIN skill k ON k.id=b.skill_id WHERE b.id=?', Number(m[1])); return b ? b.code + ' / ' + b.name : f; }
    return f.replace('final_level:', '');
  };
  function crCreate(me, year, body) {
    const e = one("SELECT * FROM employee WHERE code=? AND role='Engineer' AND active=1", String(body.code || ''));
    if (!e || !visible(me, e)) throw err(404, 'engineer not found or not permitted');
    const cy = one('SELECT * FROM cycle WHERE year=?', year);
    if (!cy || cy.state !== 'Open') throw err(409, 'cycle ' + year + ' is not open; closed years are read-only');
    const reason = String(body.reason || '').trim(); if (!reason) throw err(400, 'a reason is required');
    const field = String(body.field || '');
    const isLd = /^ld_(plan|actual):/.test(field);
    const nv = isLd ? String(body.newValue == null ? '' : body.newValue).trim().slice(0, 500) : Number(body.newValue);
    const ta = isAdmin(me);
    let oldV; const sm = /^final_sub:(\d+)$/.exec(field);
    if (sm) {
      if (!(me.id === e.id || canReview(me, e) || ta)) throw err(403, 'only the engineer or the assigned reviewer can request an edit');
      if (!isLevel(nv)) throw err(400, 'level must be an integer 1-5');
      const st = one('SELECT status FROM assessment_status WHERE employee_id=? AND year=?', e.id, year);
      const sa = one('SELECT s.final_level lv FROM sub_assessment s WHERE s.employee_id=? AND s.year=? AND s.subskill_id=?', e.id, year, Number(sm[1]));
      if (!sa) throw err(404, 'unknown sub-skill');
      oldV = sa.lv;
    } else if (/^ld_(plan|actual):[A-Za-z0-9_]+$/.test(field)) {
      if (!(me.id === e.id || canReview(me, e) || ta)) throw err(403, 'only the engineer or the assigned reviewer can request a change to the L&D text');
      const la = one('SELECT a.ld_plan lp, a.ld_actual lx FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=? AND k.code=?', e.id, year, field.split(':')[1]);
      if (!la) throw err(404, 'unknown skill');
      oldV = (field.startsWith('ld_plan') ? la.lp : la.lx) ?? '';
    } else if (field === 'exp_years') {
      if (me.id !== e.id && !ta) throw err(403, 'only the person can request a change to their own info');
      if (!Number.isInteger(nv) || nv < 0 || nv > 60) throw err(400, 'experience must be 0-60 years');
      oldV = e.exp_years;
    } else {
      const m = /^final_level:([A-Za-z0-9_]+)$/.exec(field);
      if (!m) throw err(400, 'unsupported field');
      if (!(me.id === e.id || canReview(me, e) || ta)) throw err(403, 'only the engineer or the assigned reviewer can request an edit');
      if (!isLevel(nv)) throw err(400, 'level must be an integer 1-5');
      const st = one('SELECT status FROM assessment_status WHERE employee_id=? AND year=?', e.id, year);
      const a = one('SELECT a.final_level FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=? AND k.code=?', e.id, year, m[1]);
      if (!a) throw err(404, 'unknown skill');
      if (hasSubs(year, m[1])) throw err(409, 'this skill is rated per sub-skill; request an edit on one of its sub-skills'); oldV = a.final_level;
    }
    if ((oldV == null ? '' : String(oldV)) === String(nv)) throw err(400, 'new value equals the current value');
    if (one("SELECT id FROM change_request WHERE employee_id=? AND year=? AND field=? AND decision='Pending'", e.id, year, field)) throw err(409, 'a pending request already exists for this field');
    let chosen = null;
    if (body.approverId != null && body.approverId !== '') {
      const ap = one('SELECT * FROM employee WHERE id=? AND active=1', Number(body.approverId));
      if (!ap || (!ta && (ap.id === me.id || !canApprove(ap, e)))) throw err(400, 'that person cannot approve for this engineer');
      chosen = ap.id;
    }
    const id = Number(run('INSERT INTO change_request(employee_id,year,field,old_value,new_value,reason,evidence,requester_id,created_at,chosen_approver_id) VALUES (?,?,?,?,?,?,?,?,?,?)',
      e.id, year, field, oldV == null ? '' : String(oldV), String(nv), reason.slice(0, 1000), String(body.evidence || '').slice(0, 1000), me.id, stamp(), chosen).lastInsertRowid);
    audit(me.email, 'Requested edit', e.name + ' - ' + fieldLabel(field), oldV, nv + ' (pending)');
    return { ok: true, id };
  }
  function crDecide(me, id, decision, body) {
    const cr = one('SELECT * FROM change_request WHERE id=?', id);
    if (!cr) throw err(404, 'request not found');
    if (cr.decision !== 'Pending') throw err(409, 'request is already ' + cr.decision.toLowerCase());
    const e = one('SELECT * FROM employee WHERE id=?', cr.employee_id);
    const ta = isAdmin(me);
    if (!ta && (me.id === cr.requester_id || !canApprove(me, e))) throw err(403, 'only the approver of this engineer can decide');
    if (!ta && cr.chosen_approver_id != null && cr.chosen_approver_id !== me.id) throw err(403, 'this request was sent to another approver');
    const cy = one('SELECT state FROM cycle WHERE year=?', cr.year);
    if (!cy || cy.state !== 'Open') throw err(409, 'cycle ' + cr.year + ' is not open');
    const comment = String(body.comment || '').trim();
    if (decision === 'Rejected' && !comment) throw err(400, 'a comment is required to reject');
    if (decision === 'Approved') {
      if (/^final_sub:\d+$/.test(cr.field)) {
        const sid = Number(cr.field.split(':')[1]);
        const s = one('SELECT s.final_level lv, b.skill_id FROM sub_assessment s JOIN subskill b ON b.id=s.subskill_id WHERE s.employee_id=? AND s.year=? AND s.subskill_id=?', e.id, cr.year, sid);
        if (!s || (s.lv == null ? '' : String(s.lv)) !== (cr.old_value ?? '')) throw err(409, 'value changed since the request was made');
        run('UPDATE sub_assessment SET final_level=? WHERE employee_id=? AND year=? AND subskill_id=?', Number(cr.new_value), e.id, cr.year, sid);
        const k = one('SELECT id, code FROM skill WHERE id=?', s.skill_id);
        const d = derivedLevel({ e, year: cr.year }, k, 'final_level');
        if (d != null) run('UPDATE assessment SET final_level=?, version=version+1 WHERE employee_id=? AND year=? AND skill_id=?', d, e.id, cr.year, k.id);
      } else if (/^ld_(plan|actual):/.test(cr.field)) {
        const col = cr.field.startsWith('ld_plan') ? 'ld_plan' : 'ld_actual';
        const a = one('SELECT a.id, a.' + col + ' v FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=? AND k.code=?', e.id, cr.year, cr.field.split(':')[1]);
        if (!a || String(a.v ?? '') !== String(cr.old_value ?? '')) throw err(409, 'value changed since the request was made');
        run('UPDATE assessment SET ' + col + '=?, version=version+1 WHERE id=?', cr.new_value, a.id);
      } else if (cr.field === 'exp_years') {
        if ((e.exp_years == null ? '' : String(e.exp_years)) !== (cr.old_value ?? '')) throw err(409, 'value changed since the request was made');
        run('UPDATE employee SET exp_years=? WHERE id=?', Number(cr.new_value), e.id);
      } else {
        const code = cr.field.split(':')[1];
        const a = one('SELECT a.id, a.final_level FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=? AND k.code=?', e.id, cr.year, code);
        if (!a || (a.final_level == null ? '' : String(a.final_level)) !== (cr.old_value ?? '')) throw err(409, 'value changed since the request was made');
        run('UPDATE assessment SET final_level=?, version=version+1 WHERE id=?', Number(cr.new_value), a.id);
      }
    }
    run('UPDATE change_request SET decision=?, decided_by=?, decision_comment=?, decided_at=? WHERE id=?', decision, me.id, comment, stamp(), id);
    const v = audit(me.email, decision === 'Approved' ? 'Approved change request' : 'Rejected change request', e.name + ' - ' + fieldLabel(cr.field), cr.old_value, cr.new_value);
    return { ok: true, decision, version: v };
  }
  function crBatch(me, year, body) {
    const ch = Array.isArray(body.changes) ? body.changes : [];
    if (!ch.length) throw err(400, 'no changes to submit');
    if (ch.length > 50) throw err(400, 'at most 50 changes in one request');
    if (new Set(ch.map(c => String(c && c.field))).size !== ch.length) throw err(400, 'the same cell appears twice');
    const ids = ch.map(c => crCreate(me, year, { code: body.code, field: c.field, newValue: c.newValue, reason: body.reason, evidence: body.evidence, approverId: body.approverId }).id);
    run('UPDATE change_request SET batch_id=? WHERE id IN (' + ids.map(() => '?').join(',') + ')', ids[0], ...ids);
    return { ok: true, batch: ids[0], ids };
  }
  function crDecideBatch(me, bid, decision, body) {
    const rows = all("SELECT id FROM change_request WHERE batch_id=? AND decision='Pending' ORDER BY id", bid);
    if (!rows.length) throw err(404, 'no pending requests in this batch');
    rows.forEach(x => crDecide(me, x.id, decision, body));
    return { ok: true, decision, count: rows.length };
  }
  function crCancel(me, id) {
    const cr = one('SELECT * FROM change_request WHERE id=?', id);
    if (!cr) throw err(404, 'request not found');
    if (cr.requester_id !== me.id) throw err(403, 'only the requester can cancel');
    if (cr.decision !== 'Pending') throw err(409, 'request is already ' + cr.decision.toLowerCase());
    run("UPDATE change_request SET decision='Cancelled', decided_at=? WHERE id=?", stamp(), id);
    const e = one('SELECT name FROM employee WHERE id=?', cr.employee_id);
    audit(me.email, 'Cancelled change request', e.name + ' - ' + fieldLabel(cr.field), cr.old_value, cr.new_value);
    return { ok: true };
  }
  function crList(me) {
    const rows = all(`SELECT c.*, e.code ecode, e.name ename, e.section, e.department, e.reviewer_id, e.approver_id, e.backup_approver_id, r.name rname, w.name wname
      FROM change_request c JOIN employee e ON e.id=c.employee_id JOIN employee r ON r.id=c.requester_id LEFT JOIN employee w ON w.id=c.chosen_approver_id ORDER BY c.id DESC LIMIT 300`);
    const out = [];
    for (const r of rows) {
      const emp = { id: r.employee_id, section: r.section, department: r.department, reviewer_id: r.reviewer_id, approver_id: r.approver_id, backup_approver_id: r.backup_approver_id };
      if (!(visible(me, emp) || me.id === r.requester_id)) continue;
      const pend = r.decision === 'Pending';
      out.push({ id: r.id, year: r.year, engineer: r.ename, code: r.ecode, section: r.section, field: fieldLabel(r.field), oldValue: r.old_value, newValue: r.new_value,
        reason: r.reason, evidence: r.evidence, requester: r.rname, awaiting: r.wname || null, batchId: r.batch_id || null, fieldKey: r.field, canRevise: r.decision === 'Rejected' && me.id === r.requester_id, decision: r.decision, decisionComment: r.decision_comment, createdAt: r.created_at, decidedAt: r.decided_at,
        canDecide: pend && (isAdmin(me) || (me.id !== r.requester_id && canApprove(me, emp) && (r.chosen_approver_id == null || r.chosen_approver_id === me.id))), canCancel: pend && me.id === r.requester_id });
    }
    return { requests: out };
  }
  function cellInfo(me, year, q) {
    const e0 = one("SELECT * FROM employee WHERE code=? AND role='Engineer'", String(q.get('code') || ''));
    const cy0 = one('SELECT state FROM cycle WHERE year=?', year);
    const e = e0 && (e0.active || (hasRole(me, 'Admin') && cy0 && cy0.state === 'Closed')) ? e0 : null;   // Admin can reach people who left, in a past year
    if (!e || !visible(me, e)) throw err(404, 'engineer not found or not permitted');
    const field = String(q.get('field') || '');
    const st = one('SELECT status FROM assessment_status WHERE employee_id=? AND year=?', e.id, year);
    const cy = one('SELECT state FROM cycle WHERE year=?', year);
    const sm = /^final_sub:(\d+)$/.exec(field), km = /^final_level:([A-Za-z0-9_]+)$/.exec(field), lm = /^ld_(plan|actual):([A-Za-z0-9_]+)$/.exec(field), lms = /^ld_(plan|actual)_sub:(\d+)$/.exec(field);
    const mine = me.id === e.id, rev = canReview(me, e), open = !!cy && cy.state === 'Open', approved = !!st && st.status === 'Approved', ta = isAdmin(me);
    let kind = 'level', value = null, lv = null, allowed = false, why = '', goal = null, selfLevel = null, reviewerLevel = null, subName = null;
    const hideRev = mine && !approved && !ta;
    if (sm || km) {
      if (sm) {
        const s = one('SELECT final_level lv, goal_level gl, self_level sl, reviewer_level rl FROM sub_assessment WHERE employee_id=? AND year=? AND subskill_id=?', e.id, year, Number(sm[1]));
        const sb = one('SELECT name FROM subskill WHERE id=?', Number(sm[1]));
        if (!s && !one('SELECT 1 x FROM subskill WHERE id=? AND active_from<=?', Number(sm[1]), year)) throw err(404, 'unknown sub-skill');
        subName = sb ? sb.name : null;
        lv = s ? s.lv : null; goal = s ? (s.gl ?? null) : null; selfLevel = s ? (s.sl ?? null) : null; reviewerLevel = hideRev ? null : (s ? (s.rl ?? null) : null);
      } else {
        const a = one('SELECT a.final_level lv, a.target_level gl, a.self_level sl, a.reviewer_level rl FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=? AND k.code=?', e.id, year, km[1]);
        if (!a && !one('SELECT 1 x FROM skill WHERE code=? AND active_from<=?', km[1], year)) throw err(404, 'unknown skill');
        lv = a ? a.lv : null; goal = a ? (a.gl ?? null) : null; selfLevel = a ? (a.sl ?? null) : null; reviewerLevel = hideRev ? null : (a ? (a.rl ?? null) : null);
      }
      value = lv;
      allowed = (mine || rev || ta) && open && !(km && hasSubs(year, km[1]));
      why = !(mine || rev || ta) ? 'only the engineer or the assigned reviewer can propose a change' : !open ? 'cycle ' + year + ' is not open' : (km && hasSubs(year, km[1])) ? 'rated per sub-skill: propose the change on a sub-skill' : '';
    } else if (lms) {
      kind = 'text';
      const sid = Number(lms[2]);
      const r0 = one('SELECT s.ld_plan lp, s.ld_actual lx, k.code kc, b.name bn FROM subskill b JOIN skill k ON k.id=b.skill_id LEFT JOIN sub_assessment s ON s.subskill_id=b.id AND s.employee_id=? AND s.year=? WHERE b.id=? AND b.active_from<=?', e.id, year, sid, year);
      if (!r0) throw err(404, 'unknown sub-skill');
      value = (lms[1] === 'plan' ? r0.lp : r0.lx) ?? '';
      subName = r0.bn;
      allowed = false;
      why = 'edit sub-skill L&D in the assessment form (or directly as Admin)';
    } else if (lm) {
      kind = 'text';
      const a = one('SELECT a.ld_plan lp, a.ld_actual lx FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=? AND k.code=?', e.id, year, lm[2]);
      if (!a && !one('SELECT 1 x FROM skill WHERE code=? AND active_from<=?', lm[2], year)) throw err(404, 'unknown skill');
      value = a ? ((lm[1] === 'plan' ? a.lp : a.lx) ?? '') : '';
      allowed = (mine || rev || ta) && open;
      why = !(mine || rev || ta) ? 'only the engineer or the assigned reviewer can propose a change' : !open ? 'cycle ' + year + ' is not open' : '';
    } else if (field === 'exp_years') {
      kind = 'number'; value = e.exp_years;
      if (cy && cy.state === 'Closed') { const ce0 = one('SELECT exp_years x FROM cycle_employee WHERE year=? AND employee_id=?', year, e.id); if (ce0) value = ce0.x; }
      allowed = (mine || ta) && open;
      why = !(mine || ta) ? 'only the person can propose a change to their own experience' : !open ? 'cycle ' + year + ' is not open' : '';
    } else throw err(400, 'unsupported field');
    let skCode = km ? km[1] : lm ? lm[2] : null;
    if (sm) { const r0 = one('SELECT k.code c FROM subskill b JOIN skill k ON k.id=b.skill_id WHERE b.id=?', Number(sm[1])); skCode = r0 ? r0.c : null; }
    else if (lms) { const r0 = one('SELECT k.code c FROM subskill b JOIN skill k ON k.id=b.skill_id WHERE b.id=?', Number(lms[2])); skCode = r0 ? r0.c : null; }
    const defs = skCode ? all('SELECT d.level, d.title, d.body, k.code skill, b.name sub FROM level_def d LEFT JOIN skill k ON k.id=d.skill_id LEFT JOIN subskill b ON b.id=d.subskill_id WHERE d.skill_id IS NULL OR (k.code=? AND (d.subskill_id IS NULL OR d.subskill_id=?)) ORDER BY d.level DESC, d.sort_order, d.id', skCode, sm ? Number(sm[1]) : -1) : [];
    const scale = all('SELECT l.level, COALESCE(c.name,l.name) name, COALESCE(c.descriptor,l.descriptor) descriptor, COALESCE(c.evidence,l.evidence) evidence, COALESCE(c.color,l.color) color FROM level_scale l LEFT JOIN cycle_level c ON c.level=l.level AND c.year=? ORDER BY l.level ASC', year);
    const info = lv != null ? (one('SELECT name, descriptor, evidence FROM cycle_level WHERE year=? AND level=?', year, lv) || one('SELECT name, descriptor, evidence FROM level_scale WHERE level=?', lv) || null) : null;
    const pend = one("SELECT c.id, c.new_value nv, c.reason, r.name rname, w.name wname FROM change_request c JOIN employee r ON r.id=c.requester_id LEFT JOIN employee w ON w.id=c.chosen_approver_id WHERE c.employee_id=? AND c.year=? AND c.field=? AND c.decision='Pending'", e.id, year, field);
    const approvers = all("SELECT id, name, email, role, extra_roles FROM employee WHERE active=1 ORDER BY name").filter(p => p.id !== me.id && canApprove(p, e)).map(p => ({ id: p.id, name: p.name, email: p.email }));
    if (ta && me.id > 0 && !approvers.some(p => p.id === me.id)) approvers.unshift({ id: me.id, name: me.name, email: me.email });
    const asg = e.approver_id != null ? one('SELECT name FROM employee WHERE id=?', e.approver_id) : null;
    const def = approvers.find(p => p.id === e.approver_id) || approvers[0] || null;
    return { code: e.code, engineer: e.name, field, label: fieldLabel(field), kind, value, goal, selfLevel, reviewerLevel, subName, status: st ? st.status : null, cycleState: cy ? cy.state : null,
      assignedApprover: asg ? asg.name : null, levelInfo: info, defs, scale, skill: skCode, pending: pend ? { id: pend.id, newValue: pend.nv, reason: pend.reason, requester: pend.rname, awaiting: pend.wname || null } : null,
      canPropose: !!allowed && !pend, formEdit: false, hasSubs: !!(km && hasSubs(year, km[1])), directEdit: hasRole(me, 'Admin') && !!cy && cy.state !== 'Planned', why: pend ? 'a request is already pending for this cell' : why, approvers, defaultApproverId: def ? def.id : null };
  }
  function auditList(me, q) {
    if (!(hasRole(me, 'Admin') || hasRole(me, 'DeptHead'))) throw err(403, 'the audit log is for Admin and the department head');
    const limit = Math.min(500, Math.max(1, Number(q.get('limit')) || 100));
    const where = [], args = [];
    if (q.get('action')) { where.push('action=?'); args.push(q.get('action')); }
    if (q.get('user')) { where.push('actor=?'); args.push(q.get('user')); }
    const rows = all('SELECT ts,actor,action,object,before,after,version FROM audit_log' + (where.length ? ' WHERE ' + where.join(' AND ') : '') + ' ORDER BY ts DESC, id DESC LIMIT ' + limit, ...args);
    return { total: one('SELECT COUNT(*) c FROM audit_log').c, entries: rows };
  }

  // ---- router: returns undefined when the path is not ours ----
  function handle(method, p, q, body, me, year) {
    body = body && typeof body === 'object' ? body : {};
    let m;
    if (method === 'GET') {
      if ((m = p.match(/^\/api\/form\/([^/]+)$/))) return form(decodeURIComponent(m[1]), year, me);
      if ((m = p.match(/^\/api\/form\/([^/]+)\/past$/))) return formPast(decodeURIComponent(m[1]), year, me, q);
      if (p === '/api/cell-info') return cellInfo(me, year, q);
      if (p === '/api/change-requests') return crList(me);
      if (p === '/api/audit') return auditList(me, q);
      return undefined;
    }
    if (method === 'POST') {
      if ((m = p.match(/^\/api\/form\/([^/]+)\/(save|submit|reject|approve|reopen-goals|confirm-goals)$/))) {
        const code = decodeURIComponent(m[1]);
        return { save, submit, reject, approve, 'reopen-goals': reopenGoals, 'confirm-goals': confirmGoals }[m[2]](code, year, me, body);
      }
      if (p === '/api/change-requests/batch') return tx(() => crBatch(me, year, body));
      if ((m = p.match(/^\/api\/change-requests\/batch\/(\d+)\/(approve|reject)$/))) { const bid = Number(m[1]); return tx(() => crDecideBatch(me, bid, m[2] === 'approve' ? 'Approved' : 'Rejected', body)); }
      if (p === '/api/change-requests') return tx(() => crCreate(me, year, body));
      if ((m = p.match(/^\/api\/change-requests\/(\d+)\/(approve|reject|cancel)$/))) {
        const id = Number(m[1]);
        return tx(() => (m[2] === 'cancel' ? crCancel(me, id) : crDecide(me, id, m[2] === 'approve' ? 'Approved' : 'Rejected', body)));
      }
    }
    return undefined;
  }
  return { handle, HttpError };
}

module.exports = create;
module.exports.HttpError = HttpError;