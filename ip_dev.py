"""IP development progress (--ip_dev_sum of run_python_redmine_summarize_subtickets.py), after IP_Central_Shelf_Proposal.pptx.

Pure logic, no network / no files: read one ip_manifest.yaml (one record per EXACT IP release), check it against the manifest schema, and judge it
against the maturity schema:
  * check score   : 100 passed, 50 in review, 20 failed, 0 NY (not yet run); a number in % is kept as it is
  * progress      : average of the check scores (RTL, IO, BBOX, VCS, XRUN, DRC, CDC + any other check the manifest gives)
  * maturity      : the highest level (alpha / beta / ga) whose criteria are ALL met (design_status + docs declared in the manifest, check / coverage minimums,
                    blocking bugs)
  * quality       : judged against the minimums of the level the manifest aims at (the highest level whose design_status + docs are declared):
                    DEVELOPING = a check failed or NY, QUALIFIED = every check and coverage meets the minimums, else IN REVIEW
  * update        : PATCH / MINOR / MAJOR (version jump in the same compatibility line), NEW LINE (first version of a new line), BASELINE (first one)
The status DRAFT / PENDING / PUBLIC is NOT in the manifest: it is the approval (designer requests, leader decides) kept by the dashboard server.
"""
import re

try:                                   # PyYAML when it is installed; else the small reader below (enough for the manifest format)
    import yaml as _yaml
except Exception:                      # pragma: no cover
    _yaml = None

CHECKS = ['rtl', 'io', 'bbox', 'vcs', 'xrun', 'drc', 'cdc']
COVERAGE = ['code', 'func', 'trace']
QUALITIES = ['QUALIFIED', 'IN REVIEW', 'DEVELOPING']

# maturity_schema.yaml of the deck (slide 11 / 12): replaced by --ip_maturity_schema when given
DEFAULT_SCHEMA = {
    'schema_version': '1.3',
    'maturity': {
        'alpha': {'design_status': {'spec': 'frozen', 'interface': 'open'},
                  'checks_min': {'default': 100, 'drc': 70, 'cdc': 70},
                  'coverage_min': {'code': 70, 'func': 50, 'trace': 70},
                  'docs': ['release_notes'], 'blocking_bugs': 'any'},
        'beta': {'design_status': {'spec': 'frozen', 'interface': 'frozen'},
                 'checks_min': {'default': 100, 'cdc': 90},
                 'coverage_min': {'code': 85, 'func': 80, 'trace': 90},
                 'docs': ['release_notes', 'integration_guide'], 'blocking_bugs': 0},
        'ga': {'design_status': {'spec': 'frozen', 'interface': 'frozen', 'compat': True},
               'checks_min': {'default': 100},
               'coverage_min': {'code': 95, 'func': 95, 'trace': 100},
               'docs': ['release_notes', 'integration_guide'], 'blocking_bugs': 0},
    },
    'quality': {'basis': ['checks_min', 'coverage_min']},
    'resolve': 'highest_level_all_met',
}


# ===================================================================================================================================== YAML
def parse_yaml(text):
    """dict of a YAML text (PyYAML safe_load when installed, else a small reader: block maps / lists, flow {..} [..] also on several lines,
    quoted strings, | and > blocks, # comments, true / false / null / numbers)."""
    text = (text or '').lstrip('\ufeff')
    if _yaml is not None:
        return _yaml.safe_load(text) or {}
    return _mini_yaml(text) or {}


def _strip_comment(line):
    out, q = [], ''
    for i, c in enumerate(line):
        if q:
            if c == q:
                q = ''
        elif c in '"\'':
            q = c
        elif c == '#' and (i == 0 or line[i - 1] in ' \t'):
            break
        out.append(c)
    return ''.join(out).rstrip()


def _depth(s):
    d, q = 0, ''
    for c in s:
        if q:
            if c == q:
                q = ''
        elif c in '"\'':
            q = c
        elif c in '{[':
            d += 1
        elif c in '}]':
            d -= 1
    return d


def _mini_yaml(text):
    raw = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    lines, i = [], 0
    while i < len(raw):                                   # (indent, content); a flow value open on several lines is joined
        ln = raw[i]
        st = ln.strip()
        if st in ('---', '...') or not st or st.startswith('#'):
            i += 1
            continue
        m = re.match(r'^(\s*)(.*?)\s*([|>])[-+]?\s*$', ln)
        if m and (m.group(2).endswith(':') or m.group(2) == '-'):      # "key: |" / "key: >" / "- |"
            ind = len(m.group(1))                        # block scalar: the following more-indented lines
            body, j = [], i + 1
            while j < len(raw) and (not raw[j].strip() or len(raw[j]) - len(raw[j].lstrip()) > ind):
                body.append(raw[j])
                j += 1
            nonempty = [b for b in body if b.strip()]
            cut = min((len(b) - len(b.lstrip()) for b in nonempty), default=0)
            val = [b[cut:] for b in body]
            s = '\n'.join(val).rstrip('\n') + '\n' if m.group(3) == '|' else ' '.join(v.strip() for v in val if v.strip())
            lines.append((ind, m.group(2) + ' ' + _quote(s)))
            i = j
            continue
        c = _strip_comment(ln)
        while _depth(c) > 0 and i + 1 < len(raw):
            i += 1
            c += ' ' + _strip_comment(raw[i]).strip()
        lines.append((len(c) - len(c.lstrip()), c.strip()))
        i += 1
    val, _ = _block(lines, 0, lines[0][0] if lines else 0)
    return val


def _quote(s):
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n') + '"'


def _split_kv(c):
    """'key: value' -> (key, value); None when the line is not a mapping entry."""
    q = ''
    for i, ch in enumerate(c):
        if q:
            if ch == q:
                q = ''
        elif ch in '"\'':
            q = ch
        elif ch in '{[':
            return None
        elif ch == ':' and (i + 1 == len(c) or c[i + 1] in ' \t'):
            k = c[:i].strip()
            if len(k) >= 2 and k[0] == k[-1] and k[0] in '"\'':
                k = k[1:-1]
            return k, c[i + 1:].strip()
    return None


def _block(lines, i, ind):
    if i >= len(lines):
        return None, i
    if lines[i][1].startswith('- ') or lines[i][1] == '-':
        out = []
        while i < len(lines) and lines[i][0] == ind and (lines[i][1].startswith('- ') or lines[i][1] == '-'):
            rest = lines[i][1][1:].strip()
            if not rest:
                v, i = _block(lines, i + 1, lines[i + 1][0]) if i + 1 < len(lines) and lines[i + 1][0] > ind else (None, i + 1)
                out.append(v)
                continue
            if _split_kv(rest) is not None:              # "- key: v" = a map whose first key is on the dash line
                sub = [(ind + 2, rest)]
                j = i + 1
                while j < len(lines) and lines[j][0] > ind:
                    sub.append(lines[j])
                    j += 1
                v, _ = _block(sub, 0, ind + 2)
                out.append(v)
                i = j
                continue
            out.append(_scalar(rest))
            i += 1
        return out, i
    out = {}
    while i < len(lines) and lines[i][0] == ind:
        kv = _split_kv(lines[i][1])
        if kv is None:
            return (_scalar(lines[i][1]) if not out else out), i + 1
        k, v = kv
        i += 1
        if v == '':
            if i < len(lines) and (lines[i][0] > ind or (lines[i][0] == ind and lines[i][1].startswith('-'))):
                out[k], i = _block(lines, i, lines[i][0])
            else:
                out[k] = None
        else:
            out[k] = _scalar(v)
    return out, i


def _scalar(s):
    s = s.strip()
    if not s:
        return None
    if s[0] in '{[':
        v, _ = _flow(s, 0)
        return v
    if len(s) >= 2 and s[0] == s[-1] == '"':
        return re.sub(r'\\(.)', lambda m: {'n': '\n', 't': '\t'}.get(m.group(1), m.group(1)), s[1:-1])
    if len(s) >= 2 and s[0] == s[-1] == "'":
        return s[1:-1].replace("''", "'")
    lo = s.lower()
    if lo in ('true', 'yes', 'on'):
        return True
    if lo in ('false', 'no', 'off'):
        return False
    if lo in ('null', '~'):
        return None
    if re.match(r'^[-+]?\d+$', s):
        return int(s)
    if re.match(r'^[-+]?(\d+\.\d*|\.\d+)([eE][-+]?\d+)?$', s):
        return float(s)
    return s


def _flow(s, p):
    while p < len(s) and s[p] == ' ':
        p += 1
    if p < len(s) and s[p] in '{[':
        close, isd = ('}', True) if s[p] == '{' else (']', False)
        out = {} if isd else []
        p += 1
        while p < len(s):
            while p < len(s) and s[p] in ' ,':
                p += 1
            if p < len(s) and s[p] == close:
                return out, p + 1
            if isd:
                kq, k = '', []
                while p < len(s):
                    ch = s[p]
                    if kq:
                        if ch == kq:
                            kq = ''
                        else:
                            k.append(ch)
                    elif ch in '"\'':
                        kq = ch
                    elif ch == ':' or ch in ',' + close:
                        break
                    else:
                        k.append(ch)
                    p += 1
                key = ''.join(k).strip()
                if p < len(s) and s[p] == ':':
                    v, p = _flow(s, p + 1)
                else:
                    v = None
                out[key] = v
            else:
                v, p = _flow(s, p)
                out.append(v)
        return out, p
    q, buf = '', []
    while p < len(s):
        ch = s[p]
        if q:
            buf.append(ch)
            if ch == q:
                q = ''
        elif ch in '"\'':
            q = ch
            buf.append(ch)
        elif ch in ',}]':
            break
        else:
            buf.append(ch)
        p += 1
    return _scalar(''.join(buf)), p


# ===================================================================================================================================== manifest
def _s(v):
    return '' if v is None else (('%g' % v) if isinstance(v, float) else str(v)).strip()


def score(v):
    """check / coverage value -> % (None = not given). passed 100, in review 50, failed 20, NY 0; numbers are % ('85%' = 85)."""
    if isinstance(v, dict):
        v = v.get('score', v.get('value', v.get('status', v.get('result'))))
    if v is None:
        return None
    if isinstance(v, bool):
        return 100.0 if v else 20.0
    if isinstance(v, (int, float)):
        return float(max(0, min(100, v)))
    t = str(v).strip().lower().rstrip('%').strip()
    try:
        return float(max(0, min(100, float(t))))
    except ValueError:
        pass
    if t in ('passed', 'pass', 'ok', 'done', 'clean', 'green', 'yes'):
        return 100.0
    if t in ('in review', 'in_review', 'review', 'inreview', 'reviewing', 'waived', 'waiver'):
        return 50.0
    if t in ('failed', 'fail', 'ng', 'error', 'red', 'no'):
        return 20.0
    return 0.0                               # ny, not yet, -, todo, anything else


def _url(v):
    if isinstance(v, dict):
        return _s(v.get('url') or v.get('report') or v.get('link'))
    return ''


def vkey(v):
    """sort key of a version string: '1.10.0' > '1.9.2'."""
    return [(0, int(x)) if x.isdigit() else (1, x) for x in re.split(r'[.\-_]', _s(v)) if x != '']


def collateral_url(repo, path, rev):
    """root + relative path (+ the immutable revision when the root is an http(s) SVN): the browser link of a deliverable; '' when no http link is possible."""
    path = _s(path)
    if re.match(r'^https?://', path):
        base = path
    else:
        root = _s((repo or {}).get('root'))
        if not re.match(r'^https?://', root):
            return ''
        base = root.rstrip('/') + '/' + path.lstrip('/') if path else root
    if rev not in (None, '') and _s((repo or {}).get('type')).lower() == 'svn' and '?' not in base:
        base += '?p=' + _s(rev)
    return base


def load_manifest(data, src='', results=None):
    """normalized record of one manifest (dict from parse_yaml); results = the dict of an ip_results.yaml next to it (checks / coverage / issues /
    evidence; it overrides the same sections of the manifest). rec['problems'] = [(level 'error'|'warn', text)] of the manifest schema check."""
    data = data if isinstance(data, dict) else {}
    res = results if isinstance(results, dict) else {}
    ip = data.get('ip') if isinstance(data.get('ip'), dict) else {}
    probs = []

    def need(v, what, lvl='error'):
        if _s(v) == '':
            probs.append((lvl, 'missing ' + what))
        return _s(v)
    rec = {'src': src, 'schema_version': need(data.get('schema_version'), 'schema_version'),
           'name': need(ip.get('name'), 'ip.name'), 'function': _s(ip.get('function')),
           'line': need(ip.get('compatibility_line', ip.get('line')), 'ip.compatibility_line'),
           'version': need(ip.get('version'), 'ip.version'),
           'owner_team': need(ip.get('owner_team'), 'ip.owner_team'), 'designer': need(ip.get('designer'), 'ip.designer'),
           'approver': need(', '.join(_s(x) for x in ip['approver']) if isinstance(ip.get('approver'), list) else ip.get('approver'), 'ip.approver')}   # several: "a, b" or [a, b]
    lib = ip.get('library', data.get('library'))
    nodes = []
    for x in (lib if isinstance(lib, list) else [lib]):
        if isinstance(x, dict):
            n = x.get('node', x.get('nodes'))
            nodes += [_s(y) for y in (n if isinstance(n, list) else [n]) if _s(y)]
        elif _s(x):
            nodes.append(_s(x))
    rec['nodes'] = nodes
    ds = data.get('design_status', ip.get('design_status'))
    ds = ds if isinstance(ds, dict) else {}
    rec['design_status'] = {'spec': _s(ds.get('spec')).lower(), 'interface': _s(ds.get('interface')).lower(), 'compat': ds.get('compat') is True or _s(ds.get('compat')).lower() in ('true', 'yes')}
    for k in ('spec', 'interface'):
        if not rec['design_status'][k]:
            probs.append(('error', 'missing design_status.' + k))
    repos = data.get('repositories') if isinstance(data.get('repositories'), dict) else {}
    rec['repos'] = {k: {'type': _s((v or {}).get('type')), 'root': _s((v or {}).get('root'))} for k, v in repos.items() if isinstance(v, dict)}
    cols = []
    craw = data.get('collaterals') if isinstance(data.get('collaterals'), dict) else {}
    for k, v in craw.items():
        v = v if isinstance(v, dict) else {}
        req = v.get('required')
        c = {'key': k, 'required': req is True or _s(req).lower() in ('true', 'yes'), 'repo': _s(v.get('repo')), 'path': _s(v.get('path')),
             'revision': _s(v.get('revision', v.get('version', v.get('item_id')))), 'problems': []}
        if req is None:
            c['problems'].append('required true/false not declared')
        if c['required']:
            if not c['path']:
                c['problems'].append('no path')
            if not c['revision']:
                c['problems'].append('no revision (not reproducible)')
        if c['repo'] and c['repo'] not in rec['repos']:
            c['problems'].append('repo "%s" is not in repositories' % c['repo'])
        elif not c['repo'] and c['path'] and not re.match(r'^https?://', c['path']):
            c['problems'].append('no repo')
        c['url'] = collateral_url(rec['repos'].get(c['repo']), c['path'], c['revision'])
        c['where'] = ((rec['repos'].get(c['repo']) or {}).get('root', '').rstrip('/') + '/' + c['path'].lstrip('/')) if c['repo'] else c['path']
        for p in c['problems']:
            probs.append(('error' if 'required' in p or 'no path' in p or 'not in repositories' in p else 'warn', '%s: %s' % (k, p)))
        cols.append(c)
    rec['collaterals'] = cols
    rn = data.get('release_notes') if isinstance(data.get('release_notes'), dict) else {}
    feats = []
    for f in (rn.get('features') or []):
        if isinstance(f, dict):
            feats.append({'text': _s(f.get('text')), 'ig_ref': _s(f.get('ig_ref'))})
        elif _s(f):
            feats.append({'text': _s(f), 'ig_ref': ''})
    chg = []
    for f in (rn.get('changes') or []):
        if isinstance(f, dict):
            chg.append({'type': _s(f.get('type')).lower() or 'changed', 'text': _s(f.get('text'))})
        elif _s(f):
            chg.append({'type': 'changed', 'text': _s(f)})
    rec['notes'] = {'impact': _s(rn.get('impact')).lower().replace('_', ' '), 'features': feats, 'changes': chg, 'given': bool(rn)}
    if not rn:
        probs.append(('error', 'missing release_notes'))
    elif rec['notes']['impact'] not in ('patch', 'minor', 'major', 'new line', 'newline', 'baseline', 'initial'):
        probs.append(('warn', 'release_notes.impact should be patch / minor / major / new_line (is "%s")' % rec['notes']['impact']))
    # ---- results (database facts for now given in the manifest or in ip_results.yaml next to it) ----
    def sec(k):
        v = res.get(k, data.get(k))
        return v if isinstance(v, (dict, list)) else {}
    chk = sec('checks')
    rec['checks'] = {}
    rec['check_urls'] = {}
    for k, v in (chk.items() if isinstance(chk, dict) else []):
        kk = re.sub(r'[^a-z0-9_]', '', _s(k).lower())
        rec['checks'][kk] = score(v)
        if _url(v):
            rec['check_urls'][kk] = _url(v)
    cov = sec('coverage')
    rec['coverage'] = {re.sub(r'[^a-z0-9_]', '', _s(k).lower()).replace('functional', 'func').replace('traceability', 'trace'): score(v)
                       for k, v in (cov.items() if isinstance(cov, dict) else [])}
    iss = res.get('issues', data.get('issues'))
    items, n_open, n_block = [], None, None
    if isinstance(iss, dict):
        n_open = iss.get('open')
        n_block = iss.get('blocking')
        for x in (iss.get('items') or []):
            if isinstance(x, dict):
                items.append({'id': _s(x.get('id')), 'title': _s(x.get('title', x.get('text'))), 'blocking': x.get('blocking') is True,
                              'state': _s(x.get('state', 'open')).lower() or 'open'})
    elif isinstance(iss, list):
        for x in iss:
            if isinstance(x, dict):
                items.append({'id': _s(x.get('id')), 'title': _s(x.get('title', x.get('text'))), 'blocking': x.get('blocking') is True,
                              'state': _s(x.get('state', 'open')).lower() or 'open'})
            elif _s(x):
                items.append({'id': '', 'title': _s(x), 'blocking': False, 'state': 'open'})
    op = [x for x in items if x['state'] not in ('closed', 'done', 'fixed', 'resolved', 'rejected')]
    rec['issues'] = {'items': items,
                     'open': int(n_open) if isinstance(n_open, (int, float)) else len(op),
                     'blocking': int(n_block) if isinstance(n_block, (int, float)) else sum(1 for x in op if x['blocking'])}
    ev = res.get('evidence', data.get('evidence', data.get('links')))
    rec['evidence'] = {_s(k): _s(v) for k, v in (ev.items() if isinstance(ev, dict) else []) if _s(v)}
    rec['results_given'] = bool(chk or cov or iss)
    rec['problems'] = probs
    rec['key'] = '%s|%s|%s' % (rec['name'], rec['line'], rec['version'])
    return rec


# ===================================================================================================================================== judging
def _num(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _ds_ok(want, ds):
    for k, w in (want or {}).items():
        have = ds.get(k)
        if isinstance(w, bool):
            if bool(have) != w and w:
                return False
        elif _s(w).lower() in ('open', 'any', ''):
            continue                                       # alpha: the interface may still change (open or frozen both fine)
        elif _s(have).lower() != _s(w).lower():
            return False
    return True


def _docs_ok(docs, rec):
    for d in (docs or []):
        d = _s(d).lower()
        if d == 'release_notes':
            if not rec['notes']['given']:
                return False
        elif not any(c['key'].lower() == d and c['path'] for c in rec['collaterals']):
            return False
    return True


def judge(rec, schema=None, check_list=None):
    """adds to rec: checks_all (every check in order, missing = NY 0), progress, target (level aimed at), maturity ('' = none met), quality, below
    (the checks / coverage under the minimums of the target level), level_detail {level: {criterion: True/False}}."""
    schema = schema or DEFAULT_SCHEMA
    levels = list((schema.get('maturity') or {}).items())
    order = list(check_list or CHECKS) + [k for k in rec['checks'] if k not in (check_list or CHECKS)]
    rec['checks_all'] = [(k, rec['checks'].get(k) if rec['checks'].get(k) is not None else 0.0) for k in order]
    rec['progress'] = round(sum(v for _, v in rec['checks_all']) / len(rec['checks_all'])) if rec['checks_all'] else 0
    covs = {k: (rec['coverage'].get(k) if rec['coverage'].get(k) is not None else 0.0) for k in COVERAGE}
    covs.update({k: v for k, v in rec['coverage'].items() if k not in covs and v is not None})
    rec['coverage_all'] = covs
    detail, man_ok, all_ok = {}, [], []
    for name, lv in levels:
        lv = lv or {}
        cm, vm = lv.get('checks_min') or {}, lv.get('coverage_min') or {}
        bb = lv.get('blocking_bugs', 'any')
        d = {'design_status': _ds_ok(lv.get('design_status'), rec['design_status']),
             'docs': _docs_ok(lv.get('docs'), rec),
             'checks': all(v >= _num(cm.get(k, cm.get('default', 0))) for k, v in rec['checks_all']),
             'coverage': all(covs.get(k, 0) >= _num(v) for k, v in vm.items()),
             'bugs': True if _s(bb).lower() in ('any', '') else rec['issues']['blocking'] <= _num(bb)}
        detail[name] = d
        if d['design_status'] and d['docs']:
            man_ok.append(name)
        if all(d.values()):
            all_ok.append(name)
    rec['level_detail'] = detail
    rec['maturity'] = all_ok[-1] if all_ok else ''
    rec['target'] = man_ok[-1] if man_ok else (levels[0][0] if levels else '')
    lv = dict(levels).get(rec['target']) or {}
    cm, vm = lv.get('checks_min') or {}, lv.get('coverage_min') or {}
    below = []
    for k, v in rec['checks_all']:
        mn = _num(cm.get(k, cm.get('default', 0)))
        if v < mn:
            below.append({'what': k, 'kind': 'check', 'score': v, 'min': mn})
    for k, mn in vm.items():
        if covs.get(k, 0) < _num(mn):
            below.append({'what': k, 'kind': 'coverage', 'score': covs.get(k, 0), 'min': _num(mn)})
    rec['below'] = below
    rec['mins'] = {k: _num(cm.get(k, cm.get('default', 0))) for k, _ in rec['checks_all']}
    rec['cov_mins'] = {k: _num(v) for k, v in vm.items()}
    if any(v < 50 for _, v in rec['checks_all']):          # a check failed (20%) or not yet run (0%)
        rec['quality'] = 'DEVELOPING'
    elif not below:
        rec['quality'] = 'QUALIFIED'
    else:
        rec['quality'] = 'IN REVIEW'
    return rec


def classify_updates(recs):
    """rec['update'] = BASELINE | NEW LINE | MAJOR | MINOR | PATCH and rec['prev'] = key of the version it is compared with (same IP name)."""
    by = {}
    for r in recs:
        by.setdefault(r['name'].lower(), []).append(r)
    for rs in by.values():
        rs.sort(key=lambda r: (vkey(r['version']), r['line']))
        seen_lines = set()
        for r in rs:
            same = [x for x in rs if x['line'] == r['line'] and vkey(x['version']) < vkey(r['version'])]
            if same:
                p = max(same, key=lambda x: vkey(x['version']))
                a, b = vkey(p['version']), vkey(r['version'])
                pos = next((i for i in range(max(len(a), len(b))) if (a[i] if i < len(a) else (0, 0)) != (b[i] if i < len(b) else (0, 0))), 2)
                r['update'] = 'MAJOR' if pos == 0 else ('MINOR' if pos == 1 else 'PATCH')
                r['prev'] = p['key']
            else:
                older = [x for x in rs if x['line'] != r['line'] and x['line'] in seen_lines]
                r['update'] = 'NEW LINE' if older else 'BASELINE'
                r['prev'] = max(older, key=lambda x: vkey(x['version']))['key'] if older else ''
            seen_lines.add(r['line'])
            imp = r['notes']['impact']
            want = {'PATCH': 'patch', 'MINOR': 'minor', 'MAJOR': 'major', 'NEW LINE': 'new line'}.get(r['update'])
            if want and imp and imp.replace('newline', 'new line') != want:
                r['problems'].append(('warn', 'release_notes.impact is "%s" but the version jump from %s is %s' % (imp, r['prev'].split('|', 1)[-1].replace('|', ' / '), r['update'])))
    return recs


def latest(recs):
    """per IP name: the record shown on the catalog row (highest line letter / number, then highest version)."""
    best = {}
    for r in recs:
        k = r['name'].lower()
        if k not in best or (vkey(r['line']), vkey(r['version'])) > (vkey(best[k]['line']), vkey(best[k]['version'])):
            best[k] = r
    return best


# ---------------------------------------------------------------------------------------------------------------
# Monitor: every run compares each version (one manifest = one exact release) with what it was at the last run.
#   content  = the release record itself (people, design_status, nodes, repositories, collaterals + revisions, release notes):
#              per the deck it is immutable once released, so a change of a PENDING / PUBLIC version is flagged
#   evidence = check scores, coverage, issues, report links (they are expected to move while the IP is qualified)
# ---------------------------------------------------------------------------------------------------------------
def snapshot(rec):
    """the monitored facts of one version, as plain json (stored in ip_dev_watch.json)."""
    cols = {c['key']: {'required': c['required'], 'repo': c['repo'], 'path': c['path'], 'revision': c['revision']} for c in rec.get('collaterals', [])}
    return {'content': {'function': rec.get('function', ''), 'owner_team': rec.get('owner_team', ''), 'designer': rec.get('designer', ''),
                        'approver': rec.get('approver', ''), 'design_status': rec.get('design_status', {}), 'nodes': list(rec.get('nodes') or []),
                        'repos': rec.get('repos', {}), 'collaterals': cols,
                        'impact': rec.get('notes', {}).get('impact', ''),
                        'features': [f['text'] for f in rec.get('notes', {}).get('features', [])],
                        'changes': [c['type'] + ': ' + c['text'] for c in rec.get('notes', {}).get('changes', [])]},
            'evidence': {'checks': {k: round(float(v), 1) for k, v in (rec.get('checks') or {}).items()},
                         'coverage': {k: round(float(v), 1) for k, v in (rec.get('coverage') or {}).items()},
                         'issues_open': rec.get('issues', {}).get('open', 0), 'issues_blocking': rec.get('issues', {}).get('blocking', 0),
                         'evidence': rec.get('evidence', {})}}


def _short(v):
    s = ', '.join(str(x) for x in v) if isinstance(v, list) else str(v)
    return (s[:60] + '...') if len(s) > 63 else (s if s != '' else '(empty)')


def diff_snapshot(old, new):
    """[(kind 'content'|'evidence', text)] of what changed from old to new (two snapshot() results)."""
    out = []
    oc, nc = (old or {}).get('content', {}), new.get('content', {})
    for k in ('function', 'owner_team', 'designer', 'approver', 'impact'):
        if oc.get(k, '') != nc.get(k, ''):
            out.append(('content', '%s: %s -> %s' % (k.replace('_', ' '), _short(oc.get(k, '')), _short(nc.get(k, '')))))
    for k in ('spec', 'interface', 'compat'):
        a, b = (oc.get('design_status') or {}).get(k, ''), (nc.get('design_status') or {}).get(k, '')
        if a != b:
            out.append(('content', 'design_status.%s: %s -> %s' % (k, _short(a), _short(b))))
    if sorted(oc.get('nodes') or []) != sorted(nc.get('nodes') or []):
        out.append(('content', 'process node: %s -> %s' % (_short(oc.get('nodes') or []), _short(nc.get('nodes') or []))))
    if (oc.get('repos') or {}) != (nc.get('repos') or {}):
        out.append(('content', 'repositories changed'))
    a, b = oc.get('collaterals') or {}, nc.get('collaterals') or {}
    for k in sorted(set(a) | set(b)):
        if k not in a:
            out.append(('content', 'collateral %s added (revision %s)' % (k, b[k].get('revision') or '-')))
        elif k not in b:
            out.append(('content', 'collateral %s removed' % k))
        else:
            for f in ('revision', 'path', 'repo', 'required'):
                if a[k].get(f) != b[k].get(f):
                    out.append(('content', 'collateral %s %s: %s -> %s' % (k, f, _short(a[k].get(f, '')), _short(b[k].get(f, '')))))
    for k, lbl in (('features', 'release notes: features'), ('changes', 'release notes: changes')):
        x, y = oc.get(k) or [], nc.get(k) or []
        if x != y:
            add, rem = [t for t in y if t not in x], [t for t in x if t not in y]
            n = ' '.join(([('+%d' % len(add))] if add else []) + ([('-%d' % len(rem))] if rem else []))
            out.append(('content', lbl + (' changed (%s)' % n if n else ' reordered')))
    oe, ne = (old or {}).get('evidence', {}), new.get('evidence', {})
    for grp, lbl in (('checks', ''), ('coverage', 'coverage ')):
        a, b = oe.get(grp) or {}, ne.get(grp) or {}
        for k in sorted(set(a) | set(b)):
            if a.get(k) != b.get(k):
                f = lambda v: '-' if v is None else ('NY' if not v else '%g%%' % v)
                out.append(('evidence', '%s%s: %s -> %s' % (lbl, k.upper() if grp == 'checks' else k, f(a.get(k)), f(b.get(k)))))
    for k, lbl in (('issues_open', 'open issues'), ('issues_blocking', 'blocking issues')):
        if oe.get(k, 0) != ne.get(k, 0):
            out.append(('evidence', '%s: %s -> %s' % (lbl, oe.get(k, 0), ne.get(k, 0))))
    if (oe.get('evidence') or {}) != (ne.get('evidence') or {}):
        out.append(('evidence', 'report links changed'))
    return out


def watch(recs, store, today, keep=60):
    """compare recs with store (= {key: {'first', 'snap', 'log': [{'d', 'kind', 'what': [...], 'state'}], 'gone'}}, one sheet) and update it.
    Sets rec['watch'] = {'first', 'log', 'new'} on every rec. Returns the keys of the store that were not found in this run (gone)."""
    baseline = not store                       # the first run with the monitor: everything is the baseline, nothing is "new"
    for r in recs:
        snap = snapshot(r)
        w = store.get(r['key'])
        if w is None:
            w = store[r['key']] = {'first': today, 'snap': snap, 'log': [] if baseline else [{'d': today, 'kind': 'new', 'what': ['first seen on the shelf'], 'state': r.get('state', 'draft')}]}
        else:
            d = diff_snapshot(w.get('snap'), snap)
            for kind in ('content', 'evidence'):
                what = [t for k, t in d if k == kind]
                if what:
                    w.setdefault('log', []).append({'d': today, 'kind': kind, 'what': what, 'state': r.get('state', 'draft')})
            if w.get('gone'):
                w['log'].append({'d': today, 'kind': 'back', 'what': ['found again (was not found since %s)' % w['gone']], 'state': r.get('state', 'draft')})
                w.pop('gone', None)
            w['snap'] = snap
            w['log'] = w.get('log', [])[-keep:]
        r['watch'] = {'first': w['first'], 'log': w.get('log', []), 'new': w['first'] == today and not baseline}
    seen = {r['key'] for r in recs}
    gone = []
    for k, w in store.items():
        if k not in seen:
            w.setdefault('gone', today)
            gone.append(k)
    return gone
