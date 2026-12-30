'use strict';
// Automated Git backup of sanitized skill.db + complete snapshot/ CSVs to a sibling branch (default: Skill_Dashboard_Data).
// Zero npm dependencies. Strips teams_webhook secrets and transient outbox tables and VACUUMs the copy before committing.
// Never uses $HOME for worktrees or logs; defaults worktree to <DATA_DIR>/.git_backup_wt.
// Usage: node tools/git_backup.js --once [--dry-run] [--allow-test]
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { DatabaseSync } = require('node:sqlite');

const ROOT = path.join(__dirname, '..');
const args = new Set(process.argv.slice(2));
const DRY = args.has('--dry-run');
const ALLOW_TEST = args.has('--allow-test');
const ts = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16).replace('T', ' ');
const log = msg => console.log('[' + ts() + '] git_backup: ' + msg);

if (process.env.SKILL_TEST_MODE === '1' && !ALLOW_TEST) {
  log('Skipped because SKILL_TEST_MODE=1 (sandbox test data is never backed up).');
  process.exit(0);
}

const DB_PATH = process.env.SKILL_DB || (process.env.SKILL_DATA_DIR
  ? path.join(process.env.SKILL_DATA_DIR, 'skill.db')
  : path.join(ROOT, 'data', 'skill.db'));

if (!fs.existsSync(DB_PATH)) {
  log('Database not found at ' + DB_PATH + ' — skipped.');
  process.exit(0);
}

const BRANCH = (process.env.SKILL_GIT_BACKUP_BRANCH || 'Skill_Dashboard_Data').trim();
const WT = process.env.SKILL_GIT_BACKUP_WT || path.join(path.dirname(DB_PATH), '.git_backup_wt');

const AUTH_RE = /could not read Username|Authentication failed|terminal prompts disabled|Permission denied|Repository not found/i;

function git(cwd, argv, opts = {}) {
  const { env: optEnv, ...rest } = opts;
  const r = spawnSync('git', argv, {
    cwd,
    encoding: 'utf8',
    maxBuffer: 10 * 1024 * 1024,
    stdio: ['ignore', 'pipe', 'pipe'],
    env: { ...process.env, GIT_TERMINAL_PROMPT: '0', GCM_INTERACTIVE: 'never', ...(optEnv || {}) },
    ...rest,
  });
  return { ok: r.status === 0, status: r.status, stdout: (r.stdout || '').trim(), stderr: (r.stderr || '').trim() };
}
function gitOrThrow(cwd, argv, label) {
  const r = git(cwd, argv);
  if (!r.ok) throw new Error((label || ('git ' + argv.join(' '))) + ' failed (exit ' + r.status + '): ' + (r.stderr || r.stdout));
  return r;
}

const REMOTE_URL = (process.env.SKILL_GIT_BACKUP_URL || git(ROOT, ['remote', 'get-url', 'origin']).stdout || '').trim();
if (!REMOTE_URL) {
  console.error('[' + ts() + '] git_backup: No remote URL found (set SKILL_GIT_BACKUP_URL or git remote origin).');
  process.exit(1);
}

const repoUserName = git(ROOT, ['config', 'user.name']).stdout || 'Skill Dashboard Backup';
const repoUserEmail = git(ROOT, ['config', 'user.email']).stdout || 'skill-dashboard@renesas.com';

// Temporarily ensure cloneSanitizedDb sees explicit SKILL_DB and SKILL_SNAPSHOT is on
process.env.SKILL_DB = DB_PATH;
process.env.SKILL_SNAPSHOT = '1';
const { cloneSanitizedDb } = require(path.join(ROOT, 'src', 'db.js'));
const createSnapshot = require(path.join(ROOT, 'src', 'snapshot.js'));

const BACKUP_README = [
  '# Skill Dashboard — Automated Data Backup',
  '',
  'This branch holds automated, **sanitized** backups of the Skill Dashboard database (`skill.db`) and readable CSV snapshots (`snapshot/`).',
  '',
  '- **Secrets excluded:** `teams_webhook`, `mail_outbox`, `teams_outbox`, and `mail_state` are purged and physically removed via `VACUUM` before every commit.',
  '- **Inspect history:** `git log -p -- snapshot/` shows human-readable line-by-line diffs of skills, levels, goals, notes, targets, and assignments.',
  '- **Restore `skill.db`:** Stop the dashboard server, copy `skill.db` from any commit on this branch to `<DATA_DIR>/skill.db`, restart, and re-enter personal Teams webhook URLs in **Admin > Teams**.',
  '',
].join('\n');

try {
  fs.mkdirSync(WT, { recursive: true });
  if (!fs.existsSync(path.join(WT, '.git'))) {
    gitOrThrow(WT, ['init'], 'git init');
    gitOrThrow(WT, ['remote', 'add', 'origin', REMOTE_URL], 'git remote add');
    git(WT, ['config', 'user.name', repoUserName]);
    git(WT, ['config', 'user.email', repoUserEmail]);
  } else {
    gitOrThrow(WT, ['remote', 'set-url', 'origin', REMOTE_URL], 'git remote set-url');
  }

  // Fetch remote backup branch if it already exists
  const fetched = git(WT, ['fetch', '--depth=1', 'origin', BRANCH]);
  if (!fetched.ok && AUTH_RE.test(fetched.stderr)) {
    throw new Error('git fetch failed (authentication required): ' + fetched.stderr);
  }
  if (fetched.ok) {
    gitOrThrow(WT, ['checkout', '-B', BRANCH, 'origin/' + BRANCH], 'git checkout remote branch');
    git(WT, ['clean', '-fd']);
  } else {
    const hasBranch = git(WT, ['show-ref', '--verify', '--quiet', 'refs/heads/' + BRANCH]).ok;
    if (!hasBranch) {
      gitOrThrow(WT, ['checkout', '--orphan', BRANCH], 'git checkout --orphan');
      git(WT, ['rm', '-rf', '--ignore-unmatch', '.']);
      git(WT, ['clean', '-fd']);
    } else {
      gitOrThrow(WT, ['checkout', BRANCH], 'git checkout local branch');
    }
  }

  // Build sanitized hot-copy in temp file first
  const tmpDb = path.join(WT, '.skill_tmp.db');
  try { fs.rmSync(tmpDb, { force: true }); } catch (_) {}
  try { fs.rmSync(tmpDb + '-journal', { force: true }); } catch (_) {}
  cloneSanitizedDb(DB_PATH, tmpDb);

  // Generate readable CSV snapshots from the sanitized copy
  const snapDir = path.join(WT, 'snapshot');
  let summary = '';
  const conn = new DatabaseSync(tmpDb, { readOnly: true });
  try {
    createSnapshot(conn, { dir: snapDir }).write();
    const empCnt = (conn.prepare('SELECT COUNT(*) c FROM employee').get() || {}).c || 0;
    const assCnt = (conn.prepare('SELECT COUNT(*) c FROM assessment').get() || {}).c || 0;
    const lastAud = conn.prepare('SELECT action, object FROM audit_log ORDER BY id DESC LIMIT 1').get();
    summary = empCnt + ' people, ' + assCnt + ' assessments' + (lastAud ? '; last: ' + lastAud.action + (lastAud.object ? ' ' + lastAud.object : '') : '');
  } finally {
    conn.close();
  }

  // Only commit when CSV snapshots actually changed (avoids redundant binary commits when only written_at or outboxes moved)
  const hasHead = git(WT, ['rev-parse', '--verify', 'HEAD']).ok;
  const hasDbInHead = hasHead && git(WT, ['cat-file', '-e', 'HEAD:skill.db']).ok;
  let dataChanged = !hasHead || !hasDbInHead;
  if (!dataChanged) {
    const st = gitOrThrow(WT, ['status', '--porcelain', '--', 'snapshot/'], 'git status snapshot');
    const changed = st.stdout ? st.stdout.split(/\r?\n/).filter(l => l.trim() && !/snapshot\/manifest\.json$/.test(l.trim())) : [];
    dataChanged = changed.length > 0;
  }

  if (!dataChanged) {
    try { fs.rmSync(tmpDb, { force: true }); } catch (_) {}
    git(WT, ['checkout', '--', 'snapshot/manifest.json']);
    log('No data changes since last backup on ' + BRANCH + ' — skipped.');
    process.exit(0);
  }

  const destDb = path.join(WT, 'skill.db');
  if (DRY) {
    try { fs.rmSync(tmpDb, { force: true }); } catch (_) {}
    log('[dry-run] Would commit and push to ' + BRANCH + ' (' + summary + ').');
    process.exit(0);
  }

  try { fs.rmSync(destDb + '-journal', { force: true }); } catch (_) {}
  fs.renameSync(tmpDb, destDb);
  fs.writeFileSync(path.join(WT, 'README.md'), BACKUP_README);

  gitOrThrow(WT, ['add', '-A'], 'git add');
  const msg = 'Data backup ' + ts() + ' (' + summary.replace(/[\r\n]+/g, ' ').slice(0, 120) + ')';
  gitOrThrow(WT, ['commit', '-m', msg], 'git commit');
  gitOrThrow(WT, ['push', 'origin', 'HEAD:refs/heads/' + BRANCH], 'git push');
  log('Backed up and pushed to ' + BRANCH + ' — ' + msg);
} catch (e) {
  try { fs.rmSync(path.join(WT, '.skill_tmp.db'), { force: true }); } catch (_) {}
  const msg = e && e.message ? e.message : String(e);
  console.error('[' + ts() + '] git_backup ERROR: ' + msg);
  if (AUTH_RE.test(msg)) {
    console.error('[' + ts() + '] git_backup Hint: save GitHub credentials once on this Linux host: git config --global credential.helper store && git fetch origin (enter username + PAT), then chmod 600 ~/.git-credentials (or set GIT_BACKUP = 0 in run_skill_dashboard.csh).');
  }
  process.exit(1);
}
