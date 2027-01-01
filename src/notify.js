'use strict';
// Notifications (slide 8). "To do" = things waiting for me; "Sent / updates" = news about my own requests and records.
// Everything is computed from the data on each request. Only the read marks of "Sent" items are stored (table notif_read).

const { hasRole } = require('./roles.js');

function create(db, { HttpError }) {
  const err = (c, m) => new HttpError(c, m);
  const stmts = new Map();
  const prep = s => { let st = stmts.get(s); if (!st) { st = db.prepare(s); stmts.set(s, st); } return st; };
  const all = (s, ...p) => prep(s).all(...p);
  const one = (s, ...p) => prep(s).get(...p);
  const now = () => (process.env.SKILL_NOW ? new Date(process.env.SKILL_NOW) : new Date());
  const isTestAdmin = me => process.env.SKILL_TEST_MODE === '1' && hasRole(me, 'Admin');
  const isReviewer = (me, e) => isTestAdmin(me) || (me.id === e.reviewer_id && me.id !== e.id);
  const isApprover = (me, e) => isTestAdmin(me) || (me.id !== e.id && (
    e.reviewer_id === e.approver_id
      ? hasRole(me, 'DeptHead') && (me.department == null || e.department == null || me.department === e.department)
      : me.id === e.approver_id
  ));
  const isWatcher = (me, e) => !isTestAdmin(me) && (isApprover(me, e) || (me.id !== e.id && me.id === e.backup_approver_id)) && me.id !== e.reviewer_id;
  const DUE = { Goal: 'goal_due', GoalReview: 'goal_due', Draft: 'self_due', SelfEvaluated: 'review_due', Reviewed: 'final_due' };
  const WHAT = { Goal: 'personal goals', GoalReview: 'personal goal confirmations', Draft: 'self-evaluations', SelfEvaluated: 'reviews', Reviewed: 'final approvals' };
  const ownerOf = (status, e) => (status === 'Draft' || status === 'Goal' ? e.id : status === 'SelfEvaluated' || status === 'GoalReview' ? e.reviewer_id : e.approver_id);
  function label(f, subLabels) {
    if (f === 'exp_years') return 'experience';
    const lm = /^ld_(plan|actual):(.+)$/.exec(f); if (lm) return 'L&D ' + lm[1] + ' / ' + lm[2];
    const m = /^final_sub:(\d+)$/.exec(f);
    if (m) {
      const id = Number(m[1]);
      const b = subLabels ? subLabels.get(id) : one('SELECT b.name, k.code FROM subskill b JOIN skill k ON k.id=b.skill_id WHERE b.id=?', id);
      return b ? b.code + ' / ' + b.name : f;
    }
    return f.replace('final_level:', '');
  }

  function appendPlanningNotifs(me, todo, sent) {
    try {
      const isAdm = hasRole(me, 'Admin') || isTestAdmin(me);
      const isHead = hasRole(me, 'DeptHead');
      const isMgr = hasRole(me, 'Approver') && !!me.section && me.section !== 'All';
      const myDept = me.department || 'Default';
      const mySec = me.section || 'All';
      const rows = all(`SELECT r.*, e.name ename, e.department, e.section FROM plan_alloc_request r JOIN employee e ON e.id=r.employee_id WHERE e.active=1 ORDER BY r.period DESC, r.requested_at DESC`);
      for (const r of rows) {
        if (r.employee_id === me.id) {
          if (r.status === 'Requested' || r.status === 'Rejected') {
            todo.push({
              key: 'palloc:req:' + r.period + ':' + r.status + ':' + (r.decided_at || r.requested_at),
              kind: 'planning',
              crit: r.status === 'Rejected',
              title: r.status === 'Rejected' ? 'Allocation update returned (' + r.period + ')' : 'Allocation update requested (' + r.period + ')',
              text: r.status === 'Rejected'
                ? 'Returned by manager: "' + (r.decision_comment || '') + '". Update and resubmit.'
                : 'Your manager requested your ' + r.period + ' project allocation update.' + (r.note ? ' Note: ' + r.note : ''),
              ts: r.decided_at || r.requested_at || '',
              href: '#planning/allocations/' + r.period,
            });
          } else if (r.status === 'Submitted' || r.status === 'Approved') {
            sent.push({
              key: 'palloc:st:' + r.period + ':' + r.status + ':' + (r.decided_at || r.submitted_at || ''),
              kind: 'planning',
              title: r.status === 'Approved' ? 'Allocation approved (' + r.period + ')' : 'Allocation submitted (' + r.period + ')',
              text: r.status === 'Approved'
                ? 'Your ' + r.period + ' allocation update was approved.' + (r.decision_comment ? ' Comment: ' + r.decision_comment : '')
                : 'Waiting for manager approval.',
              ts: r.decided_at || r.submitted_at || '',
              href: '#planning/allocations/' + r.period,
            });
          }
        }
        const canDecide = r.status === 'Submitted' && (isAdm || (r.employee_id !== me.id && ((isHead && (r.department || 'Default') === myDept) || (isMgr && (r.department || 'Default') === myDept && r.section === mySec))));
        if (canDecide) {
          todo.push({
            key: 'palloc:sub:' + r.employee_id + ':' + r.period + ':' + (r.submitted_at || ''),
            kind: 'planning',
            title: 'Approve allocation update (' + r.ename + ')',
            text: r.period + ': ' + r.ename + ' submitted an allocation update for your review.',
            ts: r.submitted_at || '',
            href: '#planning/allocations/' + r.period,
          });
        }
      }
    } catch (_) { /* table not created in legacy unit tests */ }
    try {
      const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
      const ownerMap = new Map(all('SELECT lower(email) em, name FROM employee').map(x => [x.em, x.name]));
      const assigns = all(`SELECT p.id, p.name, p.subproject, p.scenario, p.period, p.start_month, p.start_part,
          p.duration_months, p.created_by, p.updated_at,
          SUM(r.alloc_pct) pct, GROUP_CONCAT(DISTINCT r.skill_code) skills
        FROM plan_roster r
        JOIN plan_project p ON p.id = r.project_id
        WHERE r.employee_id = ? AND p.status = 'Active' AND p.visibility = 'public' AND r.alloc_pct > 0
        GROUP BY p.id
        ORDER BY p.updated_at DESC, p.id DESC`, me.id);
      for (const p of assigns) {
        const sm = (Number(p.start_month) === 2 || Number(p.start_month) === 3) ? Number(p.start_month) : 1;
        const spRaw = String(p.start_part || '').trim().toUpperCase();
        const sp = spRaw === 'M' || spRaw === 'E' ? spRaw : 'B';
        const qIdx = /^\d{4}-Q([1-4])$/.test(p.period) ? Number(p.period.slice(6)) - 1 : 0;
        const startLbl = p.period + ' · ' + MONTHS[qIdx * 3 + (sm - 1)] + '/' + sp;
        const durNum = Math.round(Math.max(0.25, Number(p.duration_months) || 3) * 10) / 10;
        const durStr = (Number.isInteger(durNum) ? String(durNum) : durNum.toFixed(1)) + 'm';
        const sub = String(p.subproject || '').trim();
        const name = String(p.name || '').trim();
        const label = sub ? name + ' / ' + sub : name;
        const skillsStr = String(p.skills || '').split(',').filter(Boolean).sort().join(', ');
        const pct = Math.round(Number(p.pct) || 0);
        const ownerEmail = String(p.created_by || '').trim();
        const owner = ownerEmail ? (ownerMap.get(ownerEmail.toLowerCase()) || ownerEmail) : '';
        const sig = pct + ':' + p.period + ':' + sm + ':' + sp + ':' + durStr;
        sent.push({
          key: 'passign:' + p.id + ':' + sig,
          kind: 'planning',
          title: 'Assigned to project: ' + label + ' (' + pct + '%)',
          text: startLbl + ' (' + durStr + ')' + (skillsStr ? ' · ' + skillsStr : '') + (owner ? ' · Planned by ' + owner : ''),
          ts: p.updated_at || '',
          href: '#planning/allocations/' + p.period,
        });
      }
    } catch (_) { /* table not created in legacy unit tests */ }
  }

  function build(me) {
    const cy = one("SELECT * FROM cycle WHERE state='Open' ORDER BY year DESC LIMIT 1");
    const todo = [], sent = [];
    if (!cy) {
      appendPlanningNotifs(me, todo, sent);
      const read0 = new Set(all('SELECT nkey FROM notif_read WHERE employee_id=?', me.id).map(r => r.nkey));
      sent.forEach(i => { i.unread = !read0.has(i.key); });
      todo.sort((a, b) => (b.crit ? 1 : 0) - (a.crit ? 1 : 0) || String(b.ts).localeCompare(String(a.ts)));
      sent.sort((a, b) => String(b.ts).localeCompare(String(a.ts)));
      return { year: null, badge: todo.length, unread: sent.filter(i => i.unread).length, todo: todo.slice(0, 50), sent: sent.slice(0, 50) };
    }
    const y = cy.year, t = now();
    const emps = all(`SELECT e.*, s.status, s.goal_done, s.updated_at FROM employee e JOIN assessment_status s ON s.employee_id=e.id AND s.year=?
      WHERE e.role='Engineer' AND e.active=1 ORDER BY e.code`, y);
    const over = {};
    const goalOpen = e => e.status === 'Draft' && e.goal_done === 0 && !!cy.goal_due;
    const goalReview = e => e.status === 'Draft' && e.goal_done === 2 && !!cy.goal_due;
    const clip = s => { s = String(s || '').replace(/\s+/g, ' ').trim(); return s.length > 120 ? s.slice(0, 117) + '...' : s; };
    const notesByEmp = new Map();
    for (const r of all('SELECT a.employee_id id, k.code, a.self_note, a.reviewer_note, a.final_note FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.year=? ORDER BY k.sort_order', y)) {
      let arr = notesByEmp.get(r.id); if (!arr) { arr = []; notesByEmp.set(r.id, arr); }
      arr.push(r);
    }
    const latestGoalAct = new Map();
    const latestSbAct = new Map();
    for (const r of all("SELECT id, object, ts, actor, action, after FROM audit_log WHERE action IN ('Confirmed goals','Reopened goals','Submitted goals','Sent back','Submitted self level','Submitted review level') AND object LIKE ? ORDER BY id DESC", '% ' + y)) {
      if (!latestSbAct.has(r.object)) latestSbAct.set(r.object, r);
      if ((r.action === 'Confirmed goals' || r.action === 'Reopened goals' || r.action === 'Submitted goals') && !latestGoalAct.has(r.object)) latestGoalAct.set(r.object, r);
    }
    const empNameByEmail = new Map(all('SELECT lower(email) em, name FROM employee').map(r => [r.em, r.name]));
    const subLabels = new Map(all('SELECT b.id, b.name, k.code FROM subskill b JOIN skill k ON k.id=b.skill_id').map(b => [Number(b.id), b]));
    const noteList = (id, yr, col, labelTxt) => {
      if (!['self_note', 'reviewer_note', 'final_note'].includes(col)) return '';
      const rows = (notesByEmp.get(id) || []).filter(x => x[col] && x[col].trim());
      return rows.length ? ' ' + labelTxt + ' - ' + rows.map(x => x.code + ': ' + clip(x[col])).join('; ') + '.' : '';
    };
    const notesOf = id => {
      const rows = notesByEmp.get(id) || [];
      const f = rows.filter(x => x.final_note && x.final_note.trim()).map(x => x.code + ': ' + clip(x.final_note));
      const v = rows.filter(x => x.reviewer_note && x.reviewer_note.trim()).map(x => x.code + ': ' + clip(x.reviewer_note));
      return (f.length ? ' Approver comments - ' + f.join('; ') + '.' : '') + (v.length ? ' Reviewer notes - ' + v.join('; ') + '.' : '');
    };
    for (const e of emps) {
      const ts = e.updated_at || '', objKey = e.name + ' ' + y;
      const sb = latestSbAct.get(objKey);
      const isSb = !!(sb && sb.action === 'Sent back' && sb.after);
      const sbComment = isSb ? sb.after.slice(sb.after.indexOf(': ') + 2) : '';
      const sbActor = isSb ? (empNameByEmail.get(String(sb.actor || '').toLowerCase()) || sb.actor) : '';
      const sbForGoal = isSb && goalOpen(e) && (sb.after.startsWith('Goal: ') || sb.after.startsWith('Draft: '));
      const sbForSelf = isSb && e.status === 'Draft' && !goalOpen(e) && !goalReview(e) && sb.after.startsWith('Draft: ');
      const sbForReview = isSb && e.status === 'SelfEvaluated' && sb.after.startsWith('SelfEvaluated: ');
      if (goalOpen(e)) {
        if (sbForGoal && (me.id === e.id || isTestAdmin(me))) {
          todo.push({ key: 'goal:' + y + ':' + e.id + ':sb:' + sb.id, kind: 'sentback', crit: true, title: 'Sent back: Revise personal goals' + (me.id === e.id ? '' : ' (' + e.name + ')'), text: sbActor + ' sent back personal goals for ' + e.name + ': "' + clip(sbComment) + '" (Due ' + cy.goal_due + ').', ts: sb.ts, href: '#form/' + e.code });
        } else if (me.id === e.id) {
          todo.push({ key: 'goal:' + y + ':' + e.id, kind: 'goal', title: 'Set your personal goals', text: 'Cycle ' + y + ': set a goal for every skill and sub-skill, then submit. Due ' + cy.goal_due + '.', ts, href: '#form/' + e.code });
        }
      }
      if (goalReview(e) && isReviewer(me, e)) todo.push({ key: 'grev:' + y + ':' + e.id, kind: 'goal_review', title: 'Confirm personal goals', text: e.name + ' submitted personal goals and L&D plan for your confirmation. Due ' + cy.goal_due + '.', ts, href: '#form/' + e.code });
      if (e.status === 'Draft' && !goalOpen(e) && !goalReview(e)) {
        if (sbForSelf && (me.id === e.id || isTestAdmin(me))) {
          todo.push({ key: 'self:' + y + ':' + e.id + ':sb:' + sb.id, kind: 'sentback', crit: true, title: 'Sent back: Revise self-evaluation' + (me.id === e.id ? '' : ' (' + e.name + ')'), text: sbActor + ' sent back self-evaluation for ' + e.name + ': "' + clip(sbComment) + '" (Due ' + cy.self_due + ').', ts: sb.ts, href: '#form/' + e.code });
        } else if (me.id === e.id) {
          todo.push({ key: 'self:' + y + ':' + e.id, kind: 'self', title: 'Fill your self-evaluation', text: 'Cycle ' + y + ': rate each sub-skill. Due ' + cy.self_due + '.', ts, href: '#form/' + e.code });
        }
      }
      if (e.status === 'SelfEvaluated' && isReviewer(me, e)) {
        if (sbForReview) {
          todo.push({ key: 'rev:' + y + ':' + e.id + ':sb:' + sb.id, kind: 'sentback', crit: true, title: 'Sent back: Revise review (' + e.name + ')', text: sbActor + ' sent back the review for ' + e.name + ': "' + clip(sbComment) + '".' + noteList(e.id, y, 'reviewer_note', 'Reviewer notes'), ts: sb.ts, href: '#form/' + e.code });
        } else {
          todo.push({ key: 'rev:' + y + ':' + e.id, kind: 'review', title: 'Review request', text: e.name + ' submitted the self-evaluation.' + noteList(e.id, y, 'self_note', 'Self-evaluation notes'), ts, href: '#form/' + e.code });
        }
      }
      if (e.status === 'Reviewed' && isApprover(me, e)) todo.push({ key: 'apr:' + y + ':' + e.id, kind: 'approve', title: 'Final approval needed', text: e.name + ': review is done, set final level and approve.' + noteList(e.id, y, 'reviewer_note', 'Reviewer notes'), ts, href: '#form/' + e.code });
      if (e.status === 'Approved' && me.id === e.id) sent.push({ key: 'pub:' + y + ':' + e.id + ':' + ts, kind: 'published', title: 'Final levels approved', text: 'Your final levels for ' + y + ' are published.' + notesOf(e.id), ts, href: '#engineer/' + e.code });
      if (e.status === 'Reviewed' && me.id === e.id) sent.push({ key: 'rvd:' + y + ':' + e.id + ':' + ts, kind: 'reviewed', title: 'Review done', text: 'Your reviewer finished the review. Levels and notes are shown after approval.', ts, href: '#form/' + e.code });
      if (e.status === 'Draft' && e.goal_done === 1 && me.id === e.id && cy.goal_due) {
        const gc = latestGoalAct.get(objKey);
        if (gc && gc.action === 'Confirmed goals') {
          const fb = gc.after && gc.after.startsWith('Confirmed: ') ? ' Feedback: ' + gc.after.slice(11) : '';
          sent.push({ key: 'gok:' + y + ':' + e.id + ':' + gc.ts, kind: 'goals_confirmed', title: 'Personal goals confirmed', text: gc.actor + ' confirmed your personal goals. Self-evaluation is now open.' + fb, ts: gc.ts, href: '#form/' + e.code });
        }
      }
      if (e.status === 'Draft' && me.id === e.id && (sbForGoal || sbForSelf)) {
        const stLbl = sbForGoal ? 'Personal goals' : 'Self-evaluation';
        sent.push({ key: 'sb:' + y + ':' + e.id + ':' + sb.id, kind: 'sentback', title: 'Sent back to you', text: stLbl + ' — ' + sbActor + ': ' + sbComment, ts: sb.ts, href: '#form/' + e.code });
      }
      if (sbForReview && isReviewer(me, e) && !isTestAdmin(me)) {
        sent.push({ key: 'sb:' + y + ':' + e.id + ':' + sb.id, kind: 'sentback', title: 'Sent back to you', text: sbActor + ' sent back ' + e.name + "'s review: " + clip(sbComment), ts: sb.ts, href: '#form/' + e.code });
      }
      if (isWatcher(me, e)) {
        if (goalReview(e)) sent.push({ key: 'watch:grev:' + y + ':' + e.id + ':' + ts, kind: 'watcher', title: 'Watcher: ' + e.name + ' submitted personal goals', text: e.name + ' submitted personal goals and L&D plan for reviewer confirmation.', ts, href: '#form/' + e.code });
        if (e.status === 'Draft' && e.goal_done === 1 && cy.goal_due) {
          const gc = latestGoalAct.get(objKey);
          if (gc && gc.action === 'Confirmed goals') {
            const fb = gc.after && gc.after.startsWith('Confirmed: ') ? ' Feedback: ' + gc.after.slice(11) : '';
            sent.push({ key: 'watch:gok:' + y + ':' + e.id + ':' + gc.ts, kind: 'watcher', title: 'Watcher: ' + e.name + ' personal goals confirmed', text: gc.actor + ' confirmed personal goals for ' + e.name + '. Self-evaluation is now open.' + fb, ts: gc.ts, href: '#form/' + e.code });
          }
        }
        if (e.status === 'SelfEvaluated' && !sbForReview) sent.push({ key: 'watch:self:' + y + ':' + e.id + ':' + ts, kind: 'watcher', title: 'Watcher: ' + e.name + ' submitted self-evaluation', text: e.name + ' submitted the ' + y + ' self-evaluation (waiting for review).' + noteList(e.id, y, 'self_note', 'Self-evaluation notes'), ts, href: '#form/' + e.code });
        if ((sbForGoal || sbForSelf || sbForReview) && me.email !== sb.actor) {
          const stLbl = sbForGoal ? 'personal goals' : sbForSelf ? 'self-evaluation' : 'review';
          sent.push({ key: 'watch:sb:' + y + ':' + e.id + ':' + sb.id, kind: 'watcher', title: 'Watcher: ' + e.name + ' sent back (' + stLbl + ')', text: sbActor + ' sent back ' + e.name + "'s " + stLbl + ': ' + clip(sbComment), ts: sb.ts, href: '#form/' + e.code });
        }
        if (e.status === 'Approved') sent.push({ key: 'watch:pub:' + y + ':' + e.id + ':' + ts, kind: 'watcher', title: 'Watcher: ' + e.name + ' approved', text: e.name + "'s " + y + ' final levels were approved.', ts, href: '#engineer/' + e.code });
      }
      const sk = goalOpen(e) ? 'Goal' : goalReview(e) ? 'GoalReview' : e.status, col = DUE[sk];
      if (col && cy[col] && new Date(cy[col] + 'T23:59:59') < t && (me.id === ownerOf(sk, e) || isApprover(me, e))) (over[sk] = over[sk] || []).push(e);
    }
    for (const [st, list] of Object.entries(over)) {
      todo.push({ key: 'over:' + y + ':' + st, kind: 'overdue', crit: true, title: 'Overdue', text: list.length + ' ' + WHAT[st] + ' past deadline (' + cy[DUE[st]] + ')', ts: cy[DUE[st]], href: list.length === 1 ? '#form/' + list[0].code : '#sections/engineer' });
    }
    {
      const dp = me.department && me.department !== 'Default' ? me.department : null, sc = [];
      if (hasRole(me, 'DeptHead')) sc.push(dp ? 'Dept:' + dp : 'Department');
      if (hasRole(me, 'Approver') && me.section && me.section !== 'All') sc.push(dp ? dp + '/' + me.section : me.section);
      const miss = sc.filter(s => !one('SELECT 1 x FROM target WHERE year=? AND scope=?', y, s));
      const nm = s => (s === 'Department' ? 'the department' : s.startsWith('Dept:') ? 'department ' + s.slice(5) : 'section ' + (s.indexOf('/') > 0 ? s.slice(s.indexOf('/') + 1) : s));
      if (miss.length) todo.push({ key: 'tgt:' + y + ':' + miss.join(','), kind: 'targets', title: 'Set your targets', text: 'No target is set for ' + miss.map(nm).join(' and ') + ' in ' + y + '. Open Team targets.', ts: cy.self_due || '', href: '#mytargets' });
    }
    const rows = all(`SELECT c.*, e.code ecode, e.name ename, e.department, e.reviewer_id, e.approver_id FROM change_request c JOIN employee e ON e.id=c.employee_id ORDER BY c.id DESC LIMIT 200`);
    for (const c of rows) {
      const emp = { id: c.employee_id, department: c.department, reviewer_id: c.reviewer_id, approver_id: c.approver_id };
      const what = c.ename + ' ' + label(c.field, subLabels) + ' ' + c.old_value + ' -> ' + c.new_value;
      if (c.decision === 'Pending' && (isTestAdmin(me) || (c.requester_id !== me.id && isApprover(me, emp) && (c.chosen_approver_id == null || c.chosen_approver_id === me.id)))) todo.push({ key: 'cr:' + c.id, kind: 'approve', title: 'Approval request', text: what + ' (edit request). Reason: ' + clip(c.reason), ts: c.created_at, href: '#requests' });
      if (c.requester_id === me.id) {
        const d = c.decision;
        sent.push({ key: 'crs:' + c.id + ':' + d, kind: 'request', status: d, title: { Pending: 'Request pending', Approved: 'Request approved', Rejected: 'Request rejected', Cancelled: 'Request cancelled' }[d] || d,
          text: 'Your edit: ' + what + (d === 'Pending' ? ' - with approver' : c.decision_comment ? ' - Comment: ' + c.decision_comment : ''), ts: c.decided_at || c.created_at, href: '#requests' });
      }
    }
    appendPlanningNotifs(me, todo, sent);
    const read = new Set(all('SELECT nkey FROM notif_read WHERE employee_id=?', me.id).map(r => r.nkey));
    sent.forEach(i => { i.unread = !read.has(i.key); });
    todo.sort((a, b) => (b.crit ? 1 : 0) - (a.crit ? 1 : 0) || String(b.ts).localeCompare(String(a.ts)));
    sent.sort((a, b) => String(b.ts).localeCompare(String(a.ts)));
    return { year: y, badge: todo.length, unread: sent.filter(i => i.unread).length, todo: todo.slice(0, 50), sent: sent.slice(0, 50) };
  }

  function markRead(me, body) {
    let keys;
    if (body.all === true) keys = build(me).sent.map(i => i.key);
    else {
      if (!Array.isArray(body.keys) || body.keys.length > 200 || body.keys.some(k => typeof k !== 'string' || !k || k.length > 100)) throw err(400, 'keys must be a list of up to 200 short strings');
      keys = body.keys;
    }
    const st = db.prepare('INSERT OR IGNORE INTO notif_read(employee_id,nkey) VALUES (?,?)');
    db.exec('BEGIN');
    try { keys.forEach(k => st.run(me.id, k)); db.exec('COMMIT'); } catch (e) { try { db.exec('ROLLBACK'); } catch (_) { /* ignore */ } throw e; }
    return { ok: true, marked: keys.length };
  }

  function handle(method, p, q, body, me) {
    if (p !== '/api/notifications' && p !== '/api/notifications/read') return undefined;
    if (me.role === 'Guest') throw err(403, 'sign in to see notifications');
    if (method === 'GET' && p === '/api/notifications') return build(me);
    if (method === 'POST' && p === '/api/notifications/read') return markRead(me, body && typeof body === 'object' ? body : {});
    return undefined;
  }
  return { handle, build };
}

module.exports = create;