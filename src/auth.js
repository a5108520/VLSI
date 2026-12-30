'use strict';
// Zero-dependency password + HttpOnly session authentication using Node built-in node:crypto and SQLite.
const crypto = require('node:crypto');

const COOKIE_NAME = 'sd_session';
const MIN_PW = 8;
const MAX_PW = 128;
const MAX_FAILS = 5;
const LOCK_MS = 15 * 60 * 1000;
const SCRYPT_N = 16384;
const SCRYPT_R = 8;
const SCRYPT_P = 1;
const SCRYPT_KEYLEN = 64;

function create(db, { HttpError, resolveEmail, nowD, audit }) {
  const err = (c, m) => new HttpError(c, m);
  const one = (s, ...p) => db.prepare(s).get(...p);
  const all = (s, ...p) => db.prepare(s).all(...p);
  const run = (s, ...p) => db.prepare(s).run(...p);

  const mode = () => (String(process.env.SKILL_AUTH || 'password').trim().toLowerCase() === 'email' ? 'email' : 'password');
  const sessionDays = () => {
    const n = Number(process.env.SKILL_SESSION_DAYS);
    return Number.isFinite(n) && n > 0 ? Math.max(1, Math.min(90, Math.floor(n))) : 7;
  };
  const nowIso = () => nowD().toISOString();

  function hashPassword(pw) {
    const salt = crypto.randomBytes(16).toString('hex');
    const derived = crypto.scryptSync(pw, salt, SCRYPT_KEYLEN, { N: SCRYPT_N, r: SCRYPT_R, p: SCRYPT_P }).toString('hex');
    return `scrypt$${SCRYPT_N}$${SCRYPT_R}$${SCRYPT_P}$${salt}$${derived}`;
  }

  function verifyPassword(pw, stored) {
    if (typeof pw !== 'string' || typeof stored !== 'string') return false;
    const parts = stored.split('$');
    if (parts.length !== 6 || parts[0] !== 'scrypt') return false;
    const N = Number(parts[1]), r = Number(parts[2]), p = Number(parts[3]);
    const salt = parts[4], hashHex = parts[5];
    if (!Number.isInteger(N) || !Number.isInteger(r) || !Number.isInteger(p) || !salt || !hashHex) return false;
    try {
      const expected = Buffer.from(hashHex, 'hex');
      const actual = crypto.scryptSync(pw, salt, expected.length, { N, r, p });
      return expected.length === actual.length && crypto.timingSafeEqual(expected, actual);
    } catch (_) {
      return false;
    }
  }

  function validatePassword(pw) {
    if (typeof pw !== 'string') throw err(400, 'Password is required');
    if (pw.length < MIN_PW) throw err(400, `Password must be at least ${MIN_PW} characters`);
    if (pw.length > MAX_PW) throw err(400, `Password must be at most ${MAX_PW} characters`);
    if (pw.trim().length === 0) throw err(400, 'Password cannot be only spaces');
    return pw;
  }

  function isHttps(req) {
    if (String(process.env.SKILL_BASE_URL || '').toLowerCase().startsWith('https://')) return true;
    if (req && req.socket && req.socket.encrypted) return true;
    const xfp = req && req.headers ? String(req.headers['x-forwarded-proto'] || '').split(',')[0].trim().toLowerCase() : '';
    return xfp === 'https';
  }

  function parseCookie(req, name) {
    const raw = req && req.headers ? req.headers.cookie : '';
    if (!raw) return '';
    for (const part of String(raw).split(';')) {
      const eq = part.indexOf('=');
      if (eq < 0) continue;
      const k = part.slice(0, eq).trim();
      if (k === name) return decodeURIComponent(part.slice(eq + 1).trim());
    }
    return '';
  }

  function setCookieHeader(token, maxAgeSec, req) {
    const base = `${COOKIE_NAME}=${encodeURIComponent(token)}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${maxAgeSec}`;
    return isHttps(req) ? `${base}; Secure` : base;
  }

  function clearCookieHeader(req) {
    const base = `${COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0`;
    return isHttps(req) ? `${base}; Secure` : base;
  }

  const hashToken = raw => crypto.createHash('sha256').update(String(raw)).digest('hex');

  function createSession(email, req) {
    const now = nowD();
    const nowS = now.toISOString();
    const days = sessionDays();
    const expiresAt = new Date(now.getTime() + days * 86400000).toISOString();
    const token = crypto.randomBytes(32).toString('base64url');
    const tokenHash = hashToken(token);
    run('DELETE FROM user_session WHERE expires_at<=?', nowS);
    run('INSERT INTO user_session(token_hash,email,created_at,expires_at,last_seen) VALUES (?,?,?,?,?)',
      tokenHash, email, nowS, expiresAt, nowS);
    return { cookie: setCookieHeader(token, days * 86400, req), expiresAt };
  }

  // READ-ONLY on valid sessions so GET requests do not bump SQLite mtimeMs / trigger browser live-refresh reloads.
  function readSession(req) {
    const raw = parseCookie(req, COOKIE_NAME);
    if (!raw) return null;
    const tokenHash = hashToken(raw);
    const row = one('SELECT token_hash, email, expires_at FROM user_session WHERE token_hash=?', tokenHash);
    if (!row) return null;
    if (row.expires_at <= nowIso()) {
      try { run('DELETE FROM user_session WHERE token_hash=?', tokenHash); } catch (_) {}
      return null;
    }
    return { email: row.email, tokenHash: row.token_hash };
  }

  function deleteSession(req) {
    const raw = parseCookie(req, COOKIE_NAME);
    if (raw) {
      const tokenHash = hashToken(raw);
      run('DELETE FROM user_session WHERE token_hash=?', tokenHash);
    }
    return clearCookieHeader(req);
  }

  function revokeUser(email) {
    const em = String(email || '').trim().toLowerCase();
    if (em) run('DELETE FROM user_session WHERE email=?', em);
  }

  function renameEmail(oldEmail, newEmail) {
    const o = String(oldEmail || '').trim().toLowerCase();
    const n = String(newEmail || '').trim().toLowerCase();
    if (!o || !n || o === n) return;
    run('UPDATE user_auth SET email=? WHERE email=?', n, o);
    run('UPDATE user_session SET email=? WHERE email=?', n, o);
  }

  function statusMap() {
    const nowS = nowIso();
    const m = new Map();
    for (const r of all('SELECT email, must_change, locked_until FROM user_auth')) {
      const locked = !!(r.locked_until && r.locked_until > nowS);
      m.set(r.email, { hasPassword: true, mustChange: !!r.must_change, lockedUntil: locked ? r.locked_until : null });
    }
    return m;
  }

  function mustChangeFor(email) {
    const em = String(email || '').trim().toLowerCase();
    if (!em) return false;
    const row = one('SELECT must_change FROM user_auth WHERE email=?', em);
    return !!(row && row.must_change);
  }

  function lockMessage(lockedUntil) {
    const ms = Math.max(0, Date.parse(lockedUntil) - nowD().getTime());
    const mins = Math.max(1, Math.ceil(ms / 60000));
    return `Account temporarily locked after too many failed attempts. Try again in ${mins} minute(s), or ask Admin to reset your password.`;
  }

  function adminReset(me, targetEmp, { mode: rmode, tempPassword }) {
    const em = String(targetEmp.email || '').trim().toLowerCase();
    if (rmode === 'temp') {
      const pw = validatePassword(tempPassword);
      const pwHash = hashPassword(pw);
      const ts = nowIso();
      run(`INSERT INTO user_auth(email,pw_hash,must_change,failed_count,locked_until,updated_at)
           VALUES (?,?,1,0,NULL,?)
           ON CONFLICT(email) DO UPDATE SET pw_hash=excluded.pw_hash, must_change=1, failed_count=0, locked_until=NULL, updated_at=excluded.updated_at`,
        em, pwHash, ts);
      revokeUser(em);
      audit(me.email, 'Reset password', targetEmp.name, '-', 'temporary password issued (must change on sign-in)');
      return;
    }
    if (rmode === 'clear') {
      run('DELETE FROM user_auth WHERE email=?', em);
      revokeUser(em);
      audit(me.email, 'Cleared password', targetEmp.name, '-', 'cleared for first-time setup');
      return;
    }
    throw err(400, 'mode must be temp or clear');
  }

  function handle(method, p, body, req, me) {
    if (!p.startsWith('/api/auth/')) return undefined;
    body = body && typeof body === 'object' ? body : {};
    if (method !== 'POST') throw err(405, 'method not allowed');

    if (p === '/api/auth/logout') {
      const clear = deleteSession(req);
      return { body: { ok: true }, setCookie: clear };
    }

    if (p === '/api/auth/check') {
      const email = String(body.email || '').trim().toLowerCase();
      const res = resolveEmail(email);
      if (res.reject) throw err(401, res.reject);
      if (mode() === 'email') return { body: { status: 'email', email, name: res.user.name } };
      const ua = one('SELECT must_change, locked_until FROM user_auth WHERE email=?', email);
      if (!ua) return { body: { status: 'setup', email, name: res.user.name } };
      if (ua.locked_until && ua.locked_until > nowIso()) throw err(429, lockMessage(ua.locked_until));
      return { body: { status: 'password', email, name: res.user.name, mustChange: !!ua.must_change } };
    }

    if (p === '/api/auth/setup') {
      if (mode() !== 'password') throw err(409, 'Password authentication is disabled');
      const email = String(body.email || '').trim().toLowerCase();
      const res = resolveEmail(email);
      if (res.reject) throw err(401, res.reject);
      const exists = one('SELECT 1 x FROM user_auth WHERE email=?', email);
      if (exists) throw err(409, 'Password is already set; sign in with your password');
      const pw = validatePassword(body.password);
      run('INSERT INTO user_auth(email,pw_hash,must_change,failed_count,locked_until,updated_at) VALUES (?,?,0,0,NULL,?)',
        email, hashPassword(pw), nowIso());
      audit(email, 'Set initial password', res.user.name, '-', 'password set');
      const sess = createSession(email, req);
      return { body: { ok: true, email, name: res.user.name, mustChange: false }, setCookie: sess.cookie };
    }

    if (p === '/api/auth/login') {
      if (mode() !== 'password') throw err(409, 'Password authentication is disabled');
      const email = String(body.email || '').trim().toLowerCase();
      const res = resolveEmail(email);
      if (res.reject) throw err(401, res.reject);
      const ua = one('SELECT pw_hash, must_change, failed_count, locked_until FROM user_auth WHERE email=?', email);
      if (!ua) throw err(409, 'No password set yet; complete first-time password setup');
      const nowS = nowIso();
      if (ua.locked_until && ua.locked_until > nowS) throw err(429, lockMessage(ua.locked_until));
      const ok = verifyPassword(String(body.password == null ? '' : body.password), ua.pw_hash);
      if (!ok) {
        const baseFails = ua.locked_until && ua.locked_until <= nowS ? 0 : (ua.failed_count || 0);
        const nextFails = baseFails + 1;
        if (nextFails >= MAX_FAILS) {
          const until = new Date(nowD().getTime() + LOCK_MS).toISOString();
          run('UPDATE user_auth SET failed_count=?, locked_until=?, updated_at=? WHERE email=?', nextFails, until, nowS, email);
          audit(email, 'Account locked', res.user.name, '-', `${MAX_FAILS} failed sign-in attempts`);
          throw err(429, 'Too many failed attempts. Account locked for 15 minutes (or ask Admin to reset your password).');
        }
        run('UPDATE user_auth SET failed_count=?, locked_until=NULL, updated_at=? WHERE email=?', nextFails, nowS, email);
        throw err(401, `Incorrect password (${MAX_FAILS - nextFails} attempt(s) left)`);
      }
      run('UPDATE user_auth SET failed_count=0, locked_until=NULL, updated_at=? WHERE email=?', nowS, email);
      const sess = createSession(email, req);
      return { body: { ok: true, email, name: res.user.name, mustChange: !!ua.must_change }, setCookie: sess.cookie };
    }

    if (p === '/api/auth/change-password') {
      if (mode() !== 'password') throw err(409, 'Password authentication is disabled');
      if (!me || me.reject || me.role === 'Guest' || !me.email) throw err(401, 'Sign in required');
      const email = String(me.email).trim().toLowerCase();
      const ua = one('SELECT pw_hash FROM user_auth WHERE email=?', email);
      if (!ua) throw err(409, 'No password record found for this account');
      const curPw = String(body.currentPassword == null ? '' : body.currentPassword);
      if (!verifyPassword(curPw, ua.pw_hash)) throw err(401, 'Current password is incorrect');
      const newPw = validatePassword(body.newPassword);
      if (newPw === curPw) throw err(400, 'New password must be different from your current password');
      run('UPDATE user_auth SET pw_hash=?, must_change=0, failed_count=0, locked_until=NULL, updated_at=? WHERE email=?',
        hashPassword(newPw), nowIso(), email);
      revokeUser(email);
      const sess = createSession(email, req);
      audit(me.email, 'Changed password', me.name, '-', 'password updated');
      return { body: { ok: true }, setCookie: sess.cookie };
    }

    return undefined;
  }

  return {
    COOKIE_NAME,
    mode,
    sessionDays,
    readSession,
    createSession,
    deleteSession,
    clearCookieHeader,
    revokeUser,
    renameEmail,
    statusMap,
    mustChangeFor,
    adminReset,
    handle,
  };
}

module.exports = create;
