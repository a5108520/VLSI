'use strict';
// Phase 2 write side: assessment workflow, change requests, audit log. Node built-ins only.
// Auth is still the ?as=<email> stub from server.js: NOT secure until SSO is connected.

class HttpError extends Error { constructor(code, msg) { super(msg); this.code = code; } }
const err = (c, m) => new HttpError(c, m);

const NEXT = { Draft: 'SelfEvaluated', SelfEvaluated: 'Reviewed', Reviewed: 'FinalJudged' };
const PREV = { SelfEvaluated: 'Draft', Reviewed: 'SelfEvaluated', FinalJudged: 'Reviewed' };
const STAGE = { Draft: 'self', SelfEvaluated: 'review', Reviewed: 'final', FinalJudged: 'final' };
const COL = { self: ['self_level', 'self_note'], review: ['reviewer_level', 'reviewer_note'], final: ['final_level', 'final_note'] };
const isLevel = v => Number.isInteger(v) && v >= 1 && v <= 5;

function create(db, { visible }) {
  const all = (s, ...p) => db.prepare(s).all(...p);
  const one = (s, ...p) => db.prepare(s).get(...p);
  const run = (s, ...p) => db.prepare(s).run(...p);
  const stamp = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16).replace('T', ' ');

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
    if (e.reviewer_id === e.approver_id) return me.role === 'DeptHead'; // Reviewer = Approver: department head approves
    return me.id === e.approver_id || me.id === e.backup_approver_id;
  }
  const isActor = (stage, me, e) =>
    stage === 'self' ? me.id === e.id : stage === 'review' ? canReview(me, e) : stage === 'final' ? canApprove(me, e) : false;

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
    const stage = STAGE[x.st.status];
    if (!stage) throw err(409, 'approved records are locked; use a change request');
    if (!isActor(stage, me, x.e)) throw err(403, 'you cannot edit this record at status ' + x.st.status);
    return stage;
  }
  const activeSkills = year => all('SELECT id,code,name FROM skill WHERE active_from<=? AND (retired_from IS NULL OR retired_from>?) ORDER BY sort_order', year, year);

  function writeLevels(x, stage, levels) {
    if (levels == null) return;
    if (typeof levels !== 'object') throw err(400, 'levels must be an object');
    const by = Object.fromEntries(activeSkills(x.year).map(k => [k.code, k]));
    const [lc, nc] = COL[stage];
    for (const [c, v] of Object.entries(levels)) {
      const k = by[c]; if (!k) throw err(400, 'unknown or inactive skill ' + c);
      const sets = [], args = [];
      if (v && 'level' in v) {
        const lv = v.level === null || v.level === '' ? null : Number(v.level);
        if (lv !== null && !isLevel(lv)) throw err(400, 'level for ' + c + ' must be an integer 1-5');
        sets.push(lc + '=?'); args.push(lv);
      }
      if (v && v.note != null) { sets.push(nc + '=?'); args.push(String(v.note).slice(0, 1000)); }
      if (!sets.length) continue;
      run('INSERT INTO assessment(employee_id,year,skill_id) VALUES (?,?,?) ON CONFLICT(employee_id,year,skill_id) DO NOTHING', x.e.id, x.year, k.id);
      run('UPDATE assessment SET ' + sets.join(',') + ' WHERE employee_id=? AND year=? AND skill_id=?', ...args, x.e.id, x.year, k.id);
    }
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
    }
  }
  function setStatus(x, status, extra = '') {
    run('UPDATE assessment_status SET status=?, updated_at=?' + extra + ' WHERE employee_id=? AND year=?', status, stamp(), x.e.id, x.year);
  }

  // ---- form (what the editor shows) ----
  function form(code, year, me) {
    const x = ctx(code, year, me), { e, cy, st } = x;
    const stage = STAGE[st.status] || null;
    const edit = cy.state === 'Open' && !!stage && isActor(stage, me, e);
    if (edit && stage === 'review' && !st.opened) run('UPDATE assessment_status SET opened=1 WHERE employee_id=? AND year=?', e.id, year);
    const hide = me.id === e.id && st.status !== 'Approved';   // engineer does not see reviewer / final until approved
    const A = Object.fromEntries(all('SELECT a.*, k.code skill FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=?', e.id, year).map(a => [a.skill, a]));
    const lr = one("SELECT ts,actor,after FROM audit_log WHERE action='Sent back' AND object=? ORDER BY id DESC LIMIT 1", e.name + ' ' + year);
    return {
      year, cycleState: cy.state,
      engineer: { code: e.code, name: e.name, section: e.section, status: st.status },
      stage, canEdit: edit, canSubmit: edit && st.status !== 'FinalJudged',
      canReject: edit && st.status !== 'Draft', canApprove: edit && st.status === 'FinalJudged',
      sentBack: lr && lr.after && lr.after.startsWith(st.status + ':') ? { ts: lr.ts, by: lr.actor, comment: lr.after.slice(st.status.length + 2) } : null,
      skills: activeSkills(year).map(k => {
        const a = A[k.code] || {};
        return { code: k.code, name: k.name, self: a.self_level ?? null, selfNote: a.self_note ?? '',
          reviewer: hide ? null : a.reviewer_level ?? null, reviewerNote: hide ? '' : a.reviewer_note ?? '',
          final: hide ? null : a.final_level ?? null, finalNote: hide ? '' : a.final_note ?? '' };
      }),
    };
  }

  // ---- workflow actions ----
  const save = (code, year, me, body) => tx(() => {
    const x = ctx(code, year, me), stage = gate(x, me);
    writeLevels(x, stage, body.levels);
    return { ok: true, status: x.st.status };
  });
  const submit = (code, year, me, body) => tx(() => {
    const x = ctx(code, year, me), stage = gate(x, me);
    if (x.st.status === 'FinalJudged') throw err(409, 'already final judged; use approve');
    writeLevels(x, stage, body.levels);
    needComplete(x, stage);
    const to = NEXT[x.st.status];
    setStatus(x, to, to === 'SelfEvaluated' ? ', opened=0, updated_after_review=0' : to === 'Reviewed' ? ', opened=1' : '');
    const v = audit(me.email, 'Submitted ' + stage + ' level', x.e.name + ' ' + x.year, x.st.status, to);
    return { ok: true, status: to, version: v };
  });
  const reject = (code, year, me, body) => tx(() => {
    const x = ctx(code, year, me); gate(x, me);
    const to = PREV[x.st.status]; if (!to) throw err(409, 'a draft cannot be sent back');
    const comment = String(body.comment || '').trim(); if (!comment) throw err(400, 'a comment is required to send back');
    setStatus(x, to, ', opened=0');
    const v = audit(me.email, 'Sent back', x.e.name + ' ' + x.year, x.st.status, to + ': ' + comment.slice(0, 500));
    return { ok: true, status: to, version: v };
  });
  const approve = (code, year, me) => tx(() => {
    const x = ctx(code, year, me); gate(x, me);
    if (x.st.status !== 'FinalJudged') throw err(409, 'only final judged records can be approved');
    run('UPDATE assessment SET final_level=reviewer_level WHERE employee_id=? AND year=? AND final_level IS NULL AND reviewer_level IS NOT NULL', x.e.id, x.year);
    needComplete(x, 'final');
    setStatus(x, 'Approved');
    const v = audit(me.email, 'Approved final level', x.e.name + ' ' + x.year, 'FinalJudged', 'Approved');
    return { ok: true, status: 'Approved', version: v };
  });

  // ---- change requests (after approval) ----
  const fieldLabel = f => (f === 'exp_years' ? 'experience' : f.replace('final_level:', ''));
  function crCreate(me, year, body) {
    const e = one("SELECT * FROM employee WHERE code=? AND role='Engineer' AND active=1", String(body.code || ''));
    if (!e || !visible(me, e)) throw err(404, 'engineer not found or not permitted');
    const cy = one('SELECT * FROM cycle WHERE year=?', year);
    if (!cy || cy.state !== 'Open') throw err(409, 'cycle ' + year + ' is not open; closed years are read-only');
    const reason = String(body.reason || '').trim(); if (!reason) throw err(400, 'a reason is required');
    const field = String(body.field || ''), nv = Number(body.newValue);
    let oldV;
    if (field === 'exp_years') {
      if (me.id !== e.id) throw err(403, 'only the person can request a change to their own info');
      if (!Number.isInteger(nv) || nv < 0 || nv > 60) throw err(400, 'experience must be 0-60 years');
      oldV = e.exp_years;
    } else {
      const m = /^final_level:([A-Za-z0-9_]+)$/.exec(field);
      if (!m) throw err(400, 'unsupported field');
      if (!(me.id === e.id || canReview(me, e))) throw err(403, 'only the engineer or the assigned reviewer can request an edit');
      if (!isLevel(nv)) throw err(400, 'level must be an integer 1-5');
      const st = one('SELECT status FROM assessment_status WHERE employee_id=? AND year=?', e.id, year);
      if (!st || st.status !== 'Approved') throw err(409, 'only approved records need a change request; edit directly while in progress');
      const a = one('SELECT a.final_level FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=? AND k.code=?', e.id, year, m[1]);
      if (!a) throw err(404, 'unknown skill');
      oldV = a.final_level;
    }
    if (String(oldV) === String(nv)) throw err(400, 'new value equals the current value');
    if (one("SELECT id FROM change_request WHERE employee_id=? AND year=? AND field=? AND decision='Pending'", e.id, year, field)) throw err(409, 'a pending request already exists for this field');
    const id = Number(run('INSERT INTO change_request(employee_id,year,field,old_value,new_value,reason,evidence,requester_id,created_at) VALUES (?,?,?,?,?,?,?,?,?)',
      e.id, year, field, String(oldV), String(nv), reason.slice(0, 1000), String(body.evidence || '').slice(0, 1000), me.id, stamp()).lastInsertRowid);
    audit(me.email, 'Requested edit', e.name + ' - ' + fieldLabel(field), oldV, nv + ' (pending)');
    return { ok: true, id };
  }
  function crDecide(me, id, decision, body) {
    const cr = one('SELECT * FROM change_request WHERE id=?', id);
    if (!cr) throw err(404, 'request not found');
    if (cr.decision !== 'Pending') throw err(409, 'request is already ' + cr.decision.toLowerCase());
    const e = one('SELECT * FROM employee WHERE id=?', cr.employee_id);
    if (me.id === cr.requester_id || !canApprove(me, e)) throw err(403, 'only the approver of this engineer can decide');
    const cy = one('SELECT state FROM cycle WHERE year=?', cr.year);
    if (!cy || cy.state !== 'Open') throw err(409, 'cycle ' + cr.year + ' is not open');
    const comment = String(body.comment || '').trim();
    if (decision === 'Rejected' && !comment) throw err(400, 'a comment is required to reject');
    if (decision === 'Approved') {
      if (cr.field === 'exp_years') {
        if (String(e.exp_years) !== cr.old_value) throw err(409, 'value changed since the request was made');
        run('UPDATE employee SET exp_years=? WHERE id=?', Number(cr.new_value), e.id);
      } else {
        const code = cr.field.split(':')[1];
        const a = one('SELECT a.id, a.final_level FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=? AND k.code=?', e.id, cr.year, code);
        if (!a || String(a.final_level) !== cr.old_value) throw err(409, 'value changed since the request was made');
        run('UPDATE assessment SET final_level=?, version=version+1 WHERE id=?', Number(cr.new_value), a.id);
      }
    }
    run('UPDATE change_request SET decision=?, decided_by=?, decision_comment=?, decided_at=? WHERE id=?', decision, me.id, comment, stamp(), id);
    const v = audit(me.email, decision === 'Approved' ? 'Approved change request' : 'Rejected change request', e.name + ' - ' + fieldLabel(cr.field), cr.old_value, cr.new_value);
    return { ok: true, decision, version: v };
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
    const rows = all(`SELECT c.*, e.code ecode, e.name ename, e.section, e.reviewer_id, e.approver_id, e.backup_approver_id, r.name rname
      FROM change_request c JOIN employee e ON e.id=c.employee_id JOIN employee r ON r.id=c.requester_id ORDER BY c.id DESC LIMIT 300`);
    const out = [];
    for (const r of rows) {
      const emp = { id: r.employee_id, section: r.section, reviewer_id: r.reviewer_id, approver_id: r.approver_id, backup_approver_id: r.backup_approver_id };
      if (!(visible(me, emp) || me.id === r.requester_id)) continue;
      const pend = r.decision === 'Pending';
      out.push({ id: r.id, year: r.year, engineer: r.ename, code: r.ecode, section: r.section, field: fieldLabel(r.field), oldValue: r.old_value, newValue: r.new_value,
        reason: r.reason, evidence: r.evidence, requester: r.rname, decision: r.decision, decisionComment: r.decision_comment, createdAt: r.created_at, decidedAt: r.decided_at,
        canDecide: pend && me.id !== r.requester_id && canApprove(me, emp), canCancel: pend && me.id === r.requester_id });
    }
    return { requests: out };
  }
  function auditList(me, q) {
    if (!['Admin', 'DeptHead'].includes(me.role)) throw err(403, 'the audit log is for Admin and the department head');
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
      if (p === '/api/change-requests') return crList(me);
      if (p === '/api/audit') return auditList(me, q);
      return undefined;
    }
    if (method === 'POST') {
      if ((m = p.match(/^\/api\/form\/([^/]+)\/(save|submit|reject|approve)$/))) {
        const code = decodeURIComponent(m[1]);
        return { save, submit, reject, approve }[m[2]](code, year, me, body);
      }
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