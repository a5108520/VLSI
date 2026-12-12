#!/usr/bin/env python3
"""
Helper server that makes the generated Redmine dashboard interactive.

  * serves Summary.html / output/*.html (static files, whitelisted extensions only)
  * GET  /api/meta    -> statuses, priorities, users (+ custom-field allowed values when the account may read them)
  * POST /api/update  -> forwards ticket edits to the Redmine REST API (PUT /issues/<id>.json)

Credentials never reach the HTML pages. Two modes:
  1. fixed account (default): --username/--password (or prompt). Binds to 127.0.0.1, so only this PC can use it.
  2. --per_user: the browser asks each person for their own Redmine login (HTTP Basic) and the server forwards
     it to Redmine, so every edit is made as that person. Use together with --host 0.0.0.0 for a shared host.
     (Basic auth is not encrypted: only use it on a trusted intranet.)

Examples (run from the folder that contains Summary.html):
  python redmine_dashboard_server.py --username a5108520
  python redmine_dashboard_server.py --per_user --host 0.0.0.0 --port 8765
Then open  http://localhost:8765/
"""
import argparse
import base64
import datetime
import email.utils
import getpass
import gzip
import json
import os
import re
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from urllib.parse import urlparse, unquote, parse_qs, quote

import requests
try:
    from bs4 import BeautifulSoup
except ImportError:      # rendered markup is optional: details then fall back to plain text
    BeautifulSoup = None

ALLOWED_EXT = {'.html', '.jpg', '.jpeg', '.png', '.gif', '.svg', '.css', '.js', '.ico'}
MIME = {'.html': 'text/html; charset=utf-8', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
        '.gif': 'image/gif', '.svg': 'image/svg+xml', '.css': 'text/css', '.js': 'application/javascript',
        '.ico': 'image/x-icon'}
COMPRESS_EXT = {'.html', '.svg', '.css', '.js'}      # sent gzip-compressed when the browser accepts it
GZ_CACHE_MAX = 400 * 1024 * 1024                     # compressed pages kept in memory (all cleared when exceeded)
_gz_cache = {}                                       # file path -> (etag, compressed bytes)
_gz_lock = threading.Lock()
MAX_IDS = 200
MAX_UPLOAD = 25 * 1024 * 1024        # largest attachment the server keeps in memory while forwarding it


NTC_TAG = b'<script src="/__ntc.js" defer></script>'     # the notification bell (templates/partials/notify_bell.js), added to every HTML page served
NTC_JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'templates', 'partials', 'notify_bell.js')
ETAG_SFX = '-n1'                                       # part of the page ETag: changes when what is added to the pages changes


def page_bytes(full):
    """bytes of a served file; an HTML page gets the notification bell script before its last </body> (or at its end)."""
    with open(full, 'rb') as f:
        data = f.read()
    if full.lower().endswith('.html') and NTC_TAG not in data:
        i = data.lower().rfind(b'</body>')
        data = data[:i] + NTC_TAG + data[i:] if i >= 0 else data + NTC_TAG
    return data


def gz_body(full, etag):
    """Compressed bytes of a file version (cached by etag)."""
    with _gz_lock:
        hit = _gz_cache.get(full)
    if hit and hit[0] == etag:
        return hit[1]
    body = gzip.compress(page_bytes(full), 6)
    with _gz_lock:
        if sum(len(v[1]) for v in _gz_cache.values()) + len(body) > GZ_CACHE_MAX:
            _gz_cache.clear()
        _gz_cache[full] = (etag, body)
    return body


def prewarm_loop(root):
    """Background: compress every generated page once (and again after a new generation), so nobody waits for the first big page."""
    while True:
        try:
            for dp, dn, fn in os.walk(root):
                dn[:] = [d for d in dn if not d.startswith('.') and d not in ('templates', '__pycache__') and '.new' not in d and not d.endswith('.old')]
                for n in fn:
                    if os.path.splitext(n)[1].lower() in COMPRESS_EXT:
                        full = os.path.join(dp, n)
                        try:
                            st = os.stat(full)
                            if st.st_size > 1400:
                                gz_body(full, '"%x-%x%s"' % (st.st_mtime_ns, st.st_size, ETAG_SFX))
                        except OSError:
                            pass                  # replaced while scanning: seen again on the next pass
                        time.sleep(0.02)          # leave the CPU to the users
        except Exception as e:
            sys.stderr.write('prewarm: %s\n' % e)
        time.sleep(60)


class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    """Same as http.server.ThreadingHTTPServer (Python >= 3.7), but also works on older Python 3."""
    daemon_threads = True


class State:
    base = ''
    root = '.'
    creds = None          # fixed (user, password) or None in --per_user mode
    cf_cache = None       # custom-field allowed values (needs a Redmine account allowed to list custom fields)
    web = {}              # (user, password) -> logged-in web session
    valid = set()         # credentials already accepted by Redmine
    lock = threading.Lock()   # guards review_state.json
    ip_project = ''               # --ip_release_project: default project of the IP release ticket form
    ip_tracker = ''               # --ip_release_tracker: default tracker id of that form
    ds3_project = ''              # --ds3_ticket_project: default project of the "Create a ticket" form of the 3DS change page (else the IP release one)
    ds3_tracker = ''              # --ds3_ticket_tracker: default tracker id of that form
    jira_url = ''                 # the first --jira_url (default site)
    jira_urls = []                  # every --jira_url: the only Jira sites the browser may ask for
    jira_creds = {}                 # --jira_cred / --jira_cred_file: {site (lower case): {user, password} | {token}}
    jira_logins = {}                # typed by each person in the panel ("Log in to Jira"): {(dashboard user, site lower case): {user, password} | {token, user}}; memory only
    jira_user = ''
    jira_token = ''
    jira_clients = {}
    staged = {}           # attachments waiting to be attached: id -> {user, name, type, data, ts}


S = State()
requests.packages.urllib3.disable_warnings()


def load_json(name):
    try:
        with open(os.path.join(S.root, name), 'r') as f:
            return json.load(f)
    except Exception:
        return {}


def redmine(method, path, creds, **kw):
    return requests.request(method, S.base + path, auth=creds, verify=False, timeout=60, **kw)


def get_custom_field_values(creds):
    """{custom_field_id: [allowed values]} - empty when the account may not read /custom_fields.json."""
    if S.cf_cache is not None:
        return S.cf_cache
    out = {}
    try:
        r = redmine('GET', '/custom_fields.json', creds)
        if r.status_code == 200:
            for cf in r.json().get('custom_fields', []):
                vals = [v.get('value') for v in (cf.get('possible_values') or []) if v.get('value')]
                if vals:
                    out[str(cf['id'])] = vals
    except Exception:
        pass
    S.cf_cache = out
    return out


def web_session(creds):
    """Logged-in requests.Session for the Redmine web UI (cached per account); None if login is impossible."""
    if S.web.get(creds) is not None:
        return S.web[creds]
    if time.time() - _web_fail.get(creds, 0) < 120:      # a failed login is retried after 2 minutes (not for every ticket)
        return None
    s = None
    try:
        sess = requests.Session()
        sess.verify = False
        r = sess.get(S.base + '/login', timeout=30)
        tok = BeautifulSoup(r.text, 'html.parser').find('input', {'name': 'authenticity_token'})
        data = {'username': creds[0], 'password': creds[1], 'login': 'Login'}
        if tok:
            data['authenticity_token'] = tok.get('value', '')
        r = sess.post(S.base + '/login', data=data, timeout=30)
        if '/logout' in r.text:
            s = sess
    except Exception:
        s = None
    if s is None:
        _web_fail[creds] = time.time()
        sys.stderr.write('Redmine web login failed for %s: rendered descriptions are not available (plain text is shown)\n' % creds[0])
    else:
        S.web[creds] = s
    return s


_web_fail = {}


def rendered_html(issue_id, creds):
    """(description_html, {journal_id: notes_html}, why) as rendered by Redmine itself; (None, {}, reason) when unavailable."""
    if BeautifulSoup is None:
        return None, {}, 'the python package beautifulsoup4 (bs4) is not installed on the server host'
    s = web_session(creds)
    if s is None:
        return None, {}, 'the server could not log in to the Redmine web page with this account (the web login is needed to read the rendered text)'
    try:
        soup = BeautifulSoup(s.get('%s/issues/%d' % (S.base, issue_id), timeout=60).text, 'html.parser')

        def clean(node):
            if node is None:
                return None
            for t in node.select('a.wiki-anchor, div.contextual'):
                t.decompose()
            for a in node.select('a[href]'):
                if a['href'].startswith('/'):
                    a['href'] = S.base + a['href']
                a['target'] = '_blank'
            for im in node.select('img[src]'):
                if im['src'].startswith('/'):
                    im['src'] = S.base + im['src']
            return node.decode_contents()

        desc = clean(soup.select_one('div.issue div.description div.wiki'))
        notes = {}
        for n in soup.select('div[id^="journal-"][id$="-notes"]'):
            m = re.match(r'journal-(\d+)-notes', n.get('id', ''))
            if m:
                notes[int(m.group(1))] = clean(n)
        return desc, notes, ('' if desc else 'the description block was not found on the Redmine ticket page (a ticket without description, or a different theme)')
    except Exception as e:
        return None, {}, 'reading the Redmine ticket page failed (%s)' % str(e)[:120]


_name_cache = {}
_ATTR_KIND = {'assigned_to_id': 'user', 'author_id': 'user', 'status_id': 'status', 'priority_id': 'priority',
              'tracker_id': 'tracker', 'fixed_version_id': 'version', 'category_id': 'category',
              'project_id': 'project', 'parent_id': 'issue'}


def _list_names(kind, path, key, creds):
    """{id: name} of a Redmine list endpoint (statuses, priorities, trackers), cached."""
    if kind not in _name_cache:
        m = {}
        try:
            r = redmine('GET', path, creds)
            if r.status_code == 200:
                m = {str(x.get('id')): x.get('name', '') for x in r.json().get(key, [])}
        except Exception:
            m = {}
        if m:
            _name_cache[kind] = m           # an empty answer is not cached, so it is retried later
        return m
    return _name_cache[kind]


def _one_name(kind, vid, path, key, creds):
    """Name of a single object (user, version, category, project); cached, '' when Redmine refuses."""
    ck = (kind, vid)
    if ck not in _name_cache:
        name = ''
        try:
            r = redmine('GET', path, creds)
            if r.status_code == 200:
                o = r.json().get(key, {})
                name = o.get('name') or ((o.get('firstname', '') + ' ' + o.get('lastname', '')).strip()) or o.get('login', '')
        except Exception:
            name = ''
        if name:
            _name_cache[ck] = name
        return name
    return _name_cache[ck]


def resolve_change_value(attr, val, creds):
    """Turn the id in a journal change (assignee, status, ...) into the Redmine name; the raw value when unknown."""
    val = str(val or '')
    kind = _ATTR_KIND.get(attr)
    if not kind or not val.isdigit():
        return val
    name = ''
    if kind == 'status':
        name = _list_names('status', '/issue_statuses.json', 'issue_statuses', creds).get(val, '')
    elif kind == 'priority':
        name = _list_names('priority', '/enumerations/issue_priorities.json', 'issue_priorities', creds).get(val, '')
    elif kind == 'tracker':
        name = _list_names('tracker', '/trackers.json', 'trackers', creds).get(val, '')
    elif kind == 'user':
        name = _one_name('user', val, '/users/%s.json' % val, 'user', creds)
        if not name:                                  # a group (or a user hidden from this account)
            name = _one_name('group', val, '/groups/%s.json' % val, 'group', creds)
    elif kind == 'version':
        name = _one_name('version', val, '/versions/%s.json' % val, 'version', creds)
    elif kind == 'project':
        name = _one_name('project', val, '/projects/%s.json' % val, 'project', creds)
    elif kind == 'issue':
        return '#' + val
    return name or ('#' + val if kind == 'category' else val)


def issue_details(issue_id, creds):
    """Description + journals of one ticket (REST for the data, web page for the rendered markup)."""
    r = redmine('GET', '/issues/%d.json?include=journals,attachments,relations,children,checklists' % issue_id, creds)
    if r.status_code != 200:
        return r.status_code, {'error': 'Redmine answered HTTP %s' % r.status_code}
    iss = r.json().get('issue', {})
    cf_names = {}
    for name, cid in load_json('redmine_custom_fields_data.json').items():
        cf_names[cid] = name.strip()
    desc_html, notes_html, why = rendered_html(issue_id, creds)
    if why and iss.get('description'):
        sys.stderr.write('ticket #%s shown as plain text: %s\n' % (issue_id, why))
    journals = []
    for j in iss.get('journals', []):
        changes = []
        for d in j.get('details', []):
            name = str(d.get('name', ''))
            if d.get('property') == 'cf' and name.isdigit():
                name = cf_names.get(int(name), 'CF ' + name)
            if d.get('property') == 'attr':
                attr = name
                name = {'assigned_to_id': 'Assignee', 'status_id': 'Status', 'priority_id': 'Priority', 'tracker_id': 'Tracker',
                        'fixed_version_id': 'Target version', 'category_id': 'Category', 'parent_id': 'Parent task',
                        'project_id': 'Project', 'done_ratio': '% Done', 'start_date': 'Start date', 'due_date': 'Due date',
                        'estimated_hours': 'Estimated time', 'subject': 'Subject', 'description': 'Description',
                        'is_private': 'Private'}.get(attr, name)
                changes.append({'name': name, 'old': resolve_change_value(attr, d.get('old_value'), creds),
                                'new': resolve_change_value(attr, d.get('new_value'), creds)})
                continue
            changes.append({'name': name, 'old': str(d.get('old_value') or ''), 'new': str(d.get('new_value') or '')})
        notes = j.get('notes') or ''
        if notes or changes:
            journals.append({'id': j.get('id'), 'private': bool(j.get('private_notes')),
                             'user': (j.get('user') or {}).get('name', '?'),
                             'date': (j.get('created_on') or '')[:16].replace('T', ' '),
                             'notes': notes, 'changes': changes, 'notes_html': notes_html.get(j.get('id'))})
    atts = [{'name': a.get('filename', ''), 'size': a.get('filesize', 0), 'url': a.get('content_url', ''),
             'by': (a.get('author') or {}).get('name', ''), 'date': (a.get('created_on') or '')[:10]}
            for a in iss.get('attachments', [])]
    for a, src in zip(atts, iss.get('attachments', [])):
        a['id'] = src.get('id')
    cl, cnote = checklist_items(iss), ''
    if not cl:          # the ticket answer has no checklist: ask the list route of the Checklists plugin itself
        try:
            g = redmine('GET', '/issues/%d/checklists.json' % issue_id, creds)
            if g.status_code == 200:
                j = g.json()
                cl = checklist_items({'checklists': (j.get('checklists') or []) if isinstance(j, dict) else j})
            elif 'checklists' not in iss:
                cnote = 'the Checklists plugin answered HTTP %s to its list route (/issues/%d/checklists.json)' % (g.status_code, issue_id)
        except Exception as e:
            cnote = 'the checklist could not be read (%s)' % str(e)[:120]
    out = {'desc': iss.get('description') or '', 'desc_html': desc_html, 'journals': journals, 'attachments': atts, 'checklist': cl, 'checklist_note': cnote, 'status': (iss.get('status') or {}).get('name', ''),
           'upd': iss.get('updated_on') or '', 'render_error': why if (why and iss.get('description')) else ''}
    out.update(issue_extras(issue_id, iss, creds))
    return 200, out


def checklist_items(iss):
    """The Checklists plugin items of an issue (REST answer with include=checklists): [{id, subject, is_done}], in the order of the ticket."""
    return [{'id': c.get('id'), 'subject': str(c.get('subject', '')), 'is_done': bool(c.get('is_done'))}
            for c in sorted((iss.get('checklists') or []), key=lambda c: (c.get('position') or 0, c.get('id') or 0)) if c.get('id') is not None]


def checklist_set(req, creds):
    """POST /api/checklist {id: ticket, item: checklist item id, done: true|false}: tick / untick ONE checklist item as the logged-in person (Redmine checks the permission
    'Done checklist items'). The answer is the checklist read back from Redmine, so the page shows what really happened."""
    iid, item, done = int(req['id']), int(req['item']), bool(req.get('done'))
    r = redmine('PUT', '/checklists/%d.json' % item, creds, json={'checklist': {'is_done': done}})          # REST of the Checklists plugin
    if r.status_code not in (200, 204):
        r2 = redmine('PUT', '/issues/%d.json' % iid, creds, json={'issue': {'checklists_attributes': [{'id': item, 'is_done': done}]}})
        if r2.status_code not in (200, 204):
            why = 'Redmine refused (HTTP %s / %s): you may not have the permission to tick checklist items of this ticket' % (r.status_code, r2.status_code)
            return (403 if 403 in (r.status_code, r2.status_code) else 502), {'error': why}
    g = redmine('GET', '/issues/%d.json?include=checklists' % iid, creds)
    iss = g.json().get('issue', {}) if g.status_code == 200 else {}
    items = checklist_items(iss)
    now = next((c['is_done'] for c in items if c['id'] == item), None)
    if now is not None and now != done:
        return 502, {'error': 'Redmine accepted the request but the item did not change: this Checklists plugin does not allow ticking items through its REST API'}
    live_note_ticket(iid, creds[0])
    return 200, {'ok': True, 'checklist': items}


def redmine_changed_since(issue_id, expected, creds):
    """None when the ticket's updated_on still equals `expected` (what the panel loaded); else {'at', 'by', 'fields'} of the newer changes."""
    r = redmine('GET', '/issues/%d.json?include=journals' % issue_id, creds)
    if r.status_code != 200:
        return None                       # cannot tell: let Redmine decide
    iss = r.json().get('issue', {})
    cur = iss.get('updated_on') or ''
    if not cur or cur == expected:
        return None
    by, names = '', []
    for j in iss.get('journals', []):
        if (j.get('created_on') or '') > expected:
            by = (j.get('user') or {}).get('name', by)
            names += [str(d.get('name', '')) for d in j.get('details', [])] + (['note'] if j.get('notes') else [])
    return {'at': cur[:16].replace('T', ' '), 'by': by or 'someone (or a script)', 'fields': sorted(set(n for n in names if n))}


_act_cache = {}
_REV_REL = {'precedes': 'follows', 'follows': 'precedes', 'blocks': 'blocked', 'blocked': 'blocks', 'duplicates': 'duplicated',
            'duplicated': 'duplicates', 'copied_to': 'copied_from', 'copied_from': 'copied_to', 'relates': 'relates'}
REL_TYPES = ('relates', 'duplicates', 'duplicated', 'blocks', 'blocked', 'precedes', 'follows', 'copied_to', 'copied_from')


def issue_extras(issue_id, iss, creds):
    """Relations, subtasks and spent time of a ticket (each part is skipped quietly when the account may not read it)."""
    out = {'relations': [], 'children': [], 'time_entries': [], 'activities': {}}
    try:
        rels = []
        for x in iss.get('relations', []) or []:
            mine = x.get('issue_id') == issue_id
            rels.append({'id': x.get('id'), 'type': x.get('relation_type') if mine else _REV_REL.get(x.get('relation_type'), x.get('relation_type')),
                         'to': x.get('issue_to_id') if mine else x.get('issue_id'), 'delay': x.get('delay')})
        if rels:
            ids = ','.join(str(x['to']) for x in rels)
            r = redmine('GET', '/issues.json?issue_id=%s&status_id=*&limit=100' % ids, creds)
            if r.status_code == 200:
                by = {i['id']: i for i in r.json().get('issues', [])}
                for x in rels:
                    i = by.get(x['to']) or {}
                    x['subject'] = i.get('subject', '')
                    x['status'] = (i.get('status') or {}).get('name', '')
        out['relations'] = rels
    except Exception:
        pass
    try:
        out['children'] = [{'id': c.get('id'), 'subject': c.get('subject', ''), 'tracker': (c.get('tracker') or {}).get('name', '')}
                           for c in iss.get('children', []) or []]
    except Exception:
        pass
    try:
        r = redmine('GET', '/time_entries.json?issue_id=%d&limit=100' % issue_id, creds)
        if r.status_code == 200:
            out['time_entries'] = [{'id': t.get('id'), 'user': (t.get('user') or {}).get('name', ''), 'hours': t.get('hours'),
                                    'activity': (t.get('activity') or {}).get('name', ''), 'comments': t.get('comments', ''),
                                    'date': t.get('spent_on', '')} for t in r.json().get('time_entries', [])]
        if 'a' not in _act_cache:
            r = redmine('GET', '/enumerations/time_entry_activities.json', creds)
            _act_cache['a'] = {a['name']: a['id'] for a in r.json().get('time_entry_activities', [])} if r.status_code == 200 else {}
        out['activities'] = _act_cache['a']
    except Exception:
        pass
    return out


def rm_action(req, creds):
    """POST /api/rm {action, ...}: relations, subtasks, spent time and attachments of a Redmine ticket (Redmine checks the permissions)."""
    act = str(req.get('action', ''))

    def fail(r):
        try:
            msg = '; '.join(r.json().get('errors', []))
        except Exception:
            msg = ''
        if r.status_code in (401, 403):
            msg = msg or 'Redmine refused: your account may not do this'
        return r.status_code if r.status_code >= 400 else 502, {'error': msg or 'Redmine answered HTTP %s' % r.status_code}
    if act == 'add_relation':
        iid, to = int(req['issue_id']), int(req['to_id'])
        typ = str(req.get('type', 'relates'))
        if typ not in REL_TYPES:
            return 400, {'error': 'bad relation type'}
        rel = {'issue_to_id': to, 'relation_type': typ}
        if typ in ('precedes', 'follows') and str(req.get('delay', '')).strip() != '':
            rel['delay'] = int(req['delay'])
        r = redmine('POST', '/issues/%d/relations.json' % iid, creds, json={'relation': rel})
        return (200, {'ok': True}) if r.status_code in (200, 201) else fail(r)
    if act == 'del_relation':
        r = redmine('DELETE', '/relations/%d.json' % int(req['relation_id']), creds)
        return (200, {'ok': True}) if r.status_code in (200, 204) else fail(r)
    if act == 'add_subtask':
        iid = int(req['issue_id'])
        subj = str(req.get('subject', '')).strip()
        if not subj:
            return 400, {'error': 'the subject must not be empty'}
        pr = redmine('GET', '/issues/%d.json' % iid, creds)
        if pr.status_code != 200:
            return fail(pr)
        p = pr.json().get('issue', {})
        new = {'project_id': (p.get('project') or {}).get('id'), 'parent_issue_id': iid, 'subject': subj[:255],
               'tracker_id': int(req['tracker_id']) if str(req.get('tracker_id', '')).strip() else (p.get('tracker') or {}).get('id')}
        for k in ('assigned_to_id',):
            if str(req.get(k, '')).strip():
                new[k] = int(req[k])
        for k in ('due_date', 'start_date', 'description'):
            if str(req.get(k, '')).strip():
                new[k] = str(req[k])
        r = redmine('POST', '/issues.json', creds, json={'issue': new})
        if r.status_code in (200, 201):
            return 200, {'ok': True, 'id': r.json().get('issue', {}).get('id')}
        return fail(r)
    if act == 'add_time':
        iid = int(req['issue_id'])
        te = {'issue_id': iid, 'hours': float(req['hours']), 'comments': str(req.get('comments', ''))[:255]}
        if str(req.get('activity_id', '')).strip():
            te['activity_id'] = int(req['activity_id'])
        if str(req.get('spent_on', '')).strip():
            te['spent_on'] = str(req['spent_on'])
        r = redmine('POST', '/time_entries.json', creds, json={'time_entry': te})
        return (200, {'ok': True}) if r.status_code in (200, 201) else fail(r)
    if act == 'del_time':
        r = redmine('DELETE', '/time_entries/%d.json' % int(req['time_id']), creds)
        return (200, {'ok': True}) if r.status_code in (200, 204) else fail(r)
    if act == 'del_attachment':
        r = redmine('DELETE', '/attachments/%d.json' % int(req['attachment_id']), creds)
        return (200, {'ok': True}) if r.status_code in (200, 204) else fail(r)
    return 400, {'error': 'unknown action'}


def edit_journal(issue_id, jid, notes, private, creds, expected_notes=None, force=False):
    """Change (or, with empty notes, delete) a journal note the way the Redmine page does: PUT /journals/<id> with the logged-in web
    session (the REST API cannot edit journals). Redmine itself decides whether this account may edit it.
    Returns (http status, {'ok': True, 'upd': new updated_on} or {'error': text})."""
    s = web_session(creds)
    if s is None:
        return 502, {'error': 'the server could not log in to the Redmine web page with this account, so notes cannot be edited'}
    try:
        if expected_notes is not None and not force:        # somebody edited / deleted this note since the panel loaded it?
            pr = redmine('GET', '/issues/%d.json?include=journals' % issue_id, creds)
            if pr.status_code == 200:
                curj = [x for x in pr.json().get('issue', {}).get('journals', []) if x.get('id') == jid]
                norm = lambda t: (t or '').replace('\r\n', '\n').strip()
                if not curj or norm(curj[0].get('notes')) != norm(expected_notes):
                    who = ((curj[0].get('user') or {}).get('name', '') if curj else '')
                    return 409, {'error': 'this note was changed or deleted by someone else since you opened it',
                                 'conflict': {'by': who or 'someone', 'at': '', 'fields': ['note'], 'deleted': not curj}}
        page = s.get('%s/issues/%d' % (S.base, issue_id), timeout=60)
        m = re.search(r'name="csrf-token"\s+content="([^"]+)"', page.text) or re.search(r'content="([^"]+)"\s+name="csrf-token"', page.text)
        tok = m.group(1) if m else ''
        data = {'_method': 'put', 'authenticity_token': tok, 'journal[notes]': notes}
        if private is not None:
            data['journal[private_notes]'] = '1' if private else '0'
        r = s.post('%s/journals/%d' % (S.base, jid), data=data, allow_redirects=False, timeout=60,
                   headers={'X-CSRF-Token': tok, 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'text/javascript, text/html'})
        if r.status_code in (401, 403):
            return 403, {'error': 'Redmine refused: your account may not edit this note'}
        if r.status_code == 404:
            return 404, {'error': 'Redmine does not know this note (already deleted?)'}
        if r.status_code >= 400:
            return 502, {'error': 'Redmine answered HTTP %s' % r.status_code}
        # check the result through the REST API: the note must now read as sent (or be gone when it was emptied)
        rr = redmine('GET', '/issues/%d.json?include=journals' % issue_id, creds)
        if rr.status_code != 200:
            return 502, {'error': 'saved, but the result could not be checked (HTTP %s)' % rr.status_code}
        iss = rr.json().get('issue', {})
        cur = [x for x in iss.get('journals', []) if x.get('id') == jid]
        want = notes.replace('\r\n', '\n').strip()
        if want:
            if not cur or (cur[0].get('notes') or '').replace('\r\n', '\n').strip() != want:
                return 403, {'error': 'Redmine did not change the note (not allowed, or the session was refused)'}
        elif cur and (cur[0].get('notes') or '').strip():
            return 403, {'error': 'Redmine did not delete the note (not allowed, or the session was refused)'}
        return 200, {'ok': True, 'upd': iss.get('updated_on', '')}
    except Exception as e:
        return 502, {'error': 'editing the note failed: %s' % str(e)[:150]}


REVIEW_FILE = 'review_state.json'    # {user: {ticket id: {"upd": updated_on seen when reviewed, "at": when}}}; one set of marks per user


def load_reviews():
    try:
        with open(os.path.join(S.root, REVIEW_FILE), 'r') as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_reviews(data):
    path = os.path.join(S.root, REVIEW_FILE)
    tmp = path + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)            # atomic: the summary script never reads a half-written file


def user_ok(creds):
    """True when Redmine accepts these credentials (cached), so nobody can write marks under a wrong login."""
    if creds in S.valid:
        return True
    try:
        if redmine('GET', '/users/current.json', creds).status_code == 200:
            S.valid.add(creds)
            return True
    except Exception:
        pass
    return False


JIRA_KEY_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]*-\d+$')


def jira_site(site):
    """The Jira site a request is for. It must be one of the --jira_url values: the browser can never make the server
    (and the user's password) talk to another address. Empty = the first --jira_url."""
    site = (site or '').strip().rstrip('/')
    if not site:
        return S.jira_url
    for u in S.jira_urls:
        if u.lower() == site.lower():
            return u
    raise ValueError('the Jira site %s is not served by this helper: start the server with --jira_url "%s" as well' % (site, site))


def jira_client_for(creds, site=''):
    """JiraClient for the current browser user and Jira site (cached). None when no --jira_url was given."""
    if not S.jira_urls:
        return None
    site = jira_site(site)
    mine = S.jira_logins.get((creds[0], site.lower()))              # the login this person typed for this site (panel: "Log in to Jira")
    key = (creds, site, S.jira_user, S.jira_token, json.dumps(mine, sort_keys=True) if mine else '')
    c = S.jira_clients.get(key)
    if c is None:
        from jira_client import JiraClient
        sc = S.jira_creds.get(site.lower())
        if mine:                        # the person's own Jira login wins over everything else
            c = JiraClient(site, token=mine['token'], user=mine.get('user', '')) if mine.get('token') else JiraClient(site, user=mine['user'], password=mine['password'])
        elif sc and sc.get('token'):    # --jira_cred of this site: a shared login, edits are made as that account
            c = JiraClient(site, token=sc['token'])
        elif sc:
            c = JiraClient(site, user=sc['user'], password=sc['password'])
        elif S.jira_token and site == S.jira_url:        # one shared token (it belongs to the first --jira_url): edits are made as its owner
            c = JiraClient(site, token=S.jira_token, user=S.jira_user)
        else:                   # the login typed in the browser (same user / password as for Redmine unless --jira_user)
            c = JiraClient(site, user=S.jira_user or creds[0], password=creds[1])
        S.jira_clients[key] = c
    return c


def jira_details(key, creds, site=''):
    """Description + comments + change history of a Jira issue, in the same shape as the Redmine details."""
    from jira_client import issue_details
    return issue_details(jira_client_for(creds, site).issue(key), jira_site(site))


def jira_transitions(key, creds, site=''):
    return [{'id': t.get('id'), 'name': t.get('name', ''), 'to': (t.get('to') or {}).get('name', '')}
            for t in jira_client_for(creds, site).transitions(key)]


def jira_rm_action(req, creds, site=''):
    """POST /api/jrm {action, key, ...}: comments, issue links, sub-tasks, worklog and attachments of a Jira issue (Jira checks the permissions)."""
    c = jira_client_for(creds, site)
    act = str(req.get('action', ''))
    key = str(req.get('key', ''))
    if act != 'meta' and not JIRA_KEY_RE.match(key) and act not in ('del_link', 'del_attachment'):
        return 400, {'error': 'bad Jira key'}
    if act == 'meta':
        out = {'link_types': [], 'subtask_types': []}
        try:
            out['link_types'] = c.link_types()
        except Exception:
            pass
        try:
            out['subtask_types'] = c.subtask_types()
        except Exception:
            pass
        return 200, out
    if act == 'edit_comment':
        body = str(req.get('body', ''))
        if not body.strip():
            return 400, {'error': 'the comment must not be empty (use Delete)'}
        c.edit_comment(key, str(int(req['comment_id'])), body)
    elif act == 'del_comment':
        c.delete_comment(key, str(int(req['comment_id'])))
    elif act == 'add_link':
        other = str(req.get('other', '')).strip().upper()
        if not JIRA_KEY_RE.match(other):
            return 400, {'error': 'give the key of the other issue, like ABC-123'}
        c.add_link(key, other, str(req.get('type', '')), 'inward' if req.get('direction') == 'inward' else 'outward')
    elif act == 'del_link':
        c.delete_link(str(int(req['link_id'])))
    elif act == 'add_subtask':
        summ = str(req.get('summary', '')).strip()
        if not summ:
            return 400, {'error': 'the summary must not be empty'}
        project = str(req.get('project', '')) or key.split('-')[0]
        tn = str(req.get('type', '')).strip()
        if not tn:
            tt = c.subtask_types()
            tn = tt[0] if tt else 'Sub-task'
        d = c.add_subtask(key, project, summ[:255], tn, str(req.get('assignee', '')).strip())
        return 200, {'ok': True, 'id': d.get('key', '')}
    elif act == 'add_worklog':
        secs = int(round(float(req['hours']) * 3600))
        if secs <= 0:
            return 400, {'error': 'give the hours spent'}
        started = ''
        if str(req.get('date', '')).strip():
            started = '%sT09:00:00.000+0000' % str(req['date']).strip()
        c.add_worklog(key, secs, started, str(req.get('comment', ''))[:500])
    elif act == 'del_worklog':
        c.delete_worklog(key, str(int(req['worklog_id'])))
    elif act == 'del_attachment':
        c.delete_attachment(str(int(req['attachment_id'])))
    else:
        return 400, {'error': 'unknown action'}
    out = {'ok': True}
    try:
        if JIRA_KEY_RE.match(key):
            out['upd'] = (c.issue(key, expand='').get('fields') or {}).get('updated', '')
    except Exception:
        pass
    return 200, out


def jira_update(keys, ch, creds, files=(), site='', expected=None, force=False):
    """Apply the changes to every key; one result per key (a failure on one ticket never stops the others).
    expected = the 'updated' value of the issue when the panel loaded it: a changed issue is reported as a conflict unless force."""
    c = jira_client_for(creds, site)
    results = []
    overwrites = bool(ch.get('fields') or ch.get('priority') or ch.get('assignee') or 'due_date' in ch)
    for key in keys:
        try:
            if expected and not force and len(keys) == 1 and overwrites:
                cf = c.changed_since(key, expected)
                if cf:
                    results.append({'id': key, 'ok': False, 'conflict': cf,
                                    'error': 'changed by %s at %s since you opened it' % (cf['by'], cf['at'])})
                    continue
            fields = {}
            if ch.get('priority'):
                fields['priority'] = {'name': ch['priority']}
            if 'due_date' in ch:
                fields['duedate'] = ch['due_date'] or None
            for fid, val in (ch.get('fields') or {}).items():      # summary, description, labels, components, versions, custom fields
                if re.match(r'^[A-Za-z0-9_]+$', str(fid)):
                    fields[str(fid)] = val
            if fields:
                c.update_fields(key, fields)
            if ch.get('assignee'):
                c.assign(key, ch['assignee'])
            tr_id = ch.get('transition')
            if not tr_id and (ch.get('transition_name') or '').strip():     # bulk edit: pick the transition by name / target status
                want = ch['transition_name'].strip().lower()
                hits = [t for t in c.transitions(key)
                        if (t.get('name') or '').lower() == want or ((t.get('to') or {}).get('name') or '').lower() == want]
                if not hits:
                    raise RuntimeError('no transition "%s" is possible from the current status' % ch['transition_name'].strip())
                tr_id = hits[0]['id']
            if tr_id:
                c.do_transition(key, tr_id)
            if (ch.get('comment') or '').strip():
                c.comment(key, ch['comment'])
            for f in files:
                c.attach(key, f['name'], f['data'], f['type'])
            res = {'id': key, 'ok': True}
            try:
                res['upd'] = (c.issue(key, expand='').get('fields') or {}).get('updated', '')
            except Exception:
                pass
            results.append(res)
        except Exception as e:
            results.append({'id': key, 'ok': False, 'error': str(e)})
        sys.stderr.write('jira update %s by %s: %s\n' % (key, creds[0], results[-1]))
    return results


def take_staged(ids, user):
    """The staged files with these ids that belong to `user` (a missing id means the upload expired)."""
    with S.lock:
        files = [S.staged[i] for i in ids if i in S.staged and S.staged[i]['user'] == user]
    if len(files) != len(ids):
        raise ValueError('an attachment is no longer on the server: choose the files again')
    return files


def drop_staged(ids, user):
    with S.lock:
        for i in ids:
            if i in S.staged and S.staged[i]['user'] == user:
                S.staged.pop(i, None)


def redmine_upload(f, creds):
    """Upload one staged file to Redmine and return its token (a token can be attached to one ticket only)."""
    r = redmine('POST', '/uploads.json?filename=%s' % quote(f['name']), creds, data=f['data'],
                headers={'Content-Type': 'application/octet-stream'})
    if r.status_code not in (200, 201):
        raise RuntimeError('upload of %s: HTTP %s' % (f['name'], r.status_code))
    return r.json()['upload']['token']


MANUAL_FILE = 'manual_classification.json'    # {"tickets": {ticket id: {"hiers": [...], "by": user, "at": when}}}; shared by everyone


def load_manual():
    try:
        with open(os.path.join(S.root, MANUAL_FILE), 'r') as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_manual(data):
    path = os.path.join(S.root, MANUAL_FILE)
    tmp = path + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


# ---- My_Task page: the user's own task list (Bug / SCR / Requirement / Action, like the Activity Log of the GPC workbook) ----
TASKS_FILE = 'my_tasks.json'          # {"users": {user: {"seq": {"BUG": 3, ...}, "tasks": {"BUG-001": {...}}}}}
TASK_PREFIX = {'Bug': 'BUG', 'SCR': 'SCR', 'Requirement': 'REQ', 'Action': 'ACT', 'Redmine': 'RED'}
TASK_ENUMS = {
    'status': ['New', 'In Review', 'Approved', 'In Progress', 'Blocked', 'Resolved', 'Closed', 'Cancelled'],
    'priority': ['Critical', 'High', 'Medium', 'Low'],
    'severity': ['S0 - Blocker', 'S1 - Critical', 'S2 - Major', 'S3 - Minor', 'S4 - Trivial'],
    'source': ['Customer', 'Architecture', 'Verification', 'Software', 'Hardware', 'Program', 'Supplier', 'Internal Review'],
}
TASK_SHORT = ('ip_id', 'ip_name', 'hier', 'team', 'leader', 'receptionist', 'owner', 'reference')      # one line texts (max 500)
TASK_LONG = ('title', 'description', 'decision', 'notes')                                         # longer texts
TASK_DATES = ('raised', 'due')
MAX_TASKS = 5000


BUILTIN_MILESTONES = ['DF1', 'DF2', 'CF']
MILESTONES_FILE = 'milestones.json'       # {"list": [names added by the users]}: shared by everybody, names are never removed
PLAN_ENUMS = {
    'milestone': list(BUILTIN_MILESTONES),      # the page gets BUILTIN + the names in MILESTONES_FILE (see plan_enums)
    'status': ['Not started', 'In Progress', 'At risk', 'Delayed', 'Released', 'Cancelled'],
}


def milestone_list():
    """Built-in milestones followed by the ones the users added (in the order they were added)."""
    try:
        with open(os.path.join(S.root, MILESTONES_FILE), 'r') as fh:
            extra = [str(x) for x in (json.load(fh).get('list') or [])]
    except Exception:
        extra = []
    return BUILTIN_MILESTONES + [x for x in extra if x not in BUILTIN_MILESTONES]


def plan_enums():
    return dict(PLAN_ENUMS, milestone=milestone_list())


def clean_milestone(v):
    """Free style name (max 40 characters, no line breaks); an existing name is matched ignoring case so 'df3' and 'DF3' are one milestone."""
    v = re.sub(r'\s+', ' ', str(v or '')).strip()[:40]
    if not v or re.search(r'[\x00-\x1f<>]', v):
        raise ValueError('the milestone name is required (max 40 characters, no < or >)')
    return next((m for m in milestone_list() if m.lower() == v.lower()), v)


def register_milestone(name):
    """Remember a new milestone name for everybody (call with S.lock held)."""
    if name in milestone_list():
        return
    path = os.path.join(S.root, MILESTONES_FILE)
    extra = [m for m in milestone_list() if m not in BUILTIN_MILESTONES] + [name]
    tmp = path + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump({'list': extra}, fh, indent=1)
    os.replace(tmp, path)
PLAN_SHORT = ('ip_id', 'ip_name', 'hier', 'team', 'leader', 'receptionist', 'owner', 'reference', 'exit')
PLAN_LONG = ('notes',)
PLAN_DATES = ('start', 'eta', 'actual')
MAX_PLANS = 10000


def clean_plan(req):
    """Validated release plan entry from a request (raises ValueError with a message the page shows)."""
    p = {}
    for k in PLAN_SHORT:
        p[k] = str(req.get(k) or '').strip()[:500]
    for k in PLAN_LONG:
        p[k] = str(req.get(k) or '').strip()[:5000]
    for k in PLAN_DATES:
        v = str(req.get(k) or '').strip()
        if v and not re.match(r'^\d{4}-\d{2}-\d{2}$', v):
            raise ValueError('%s must be a date like 2026-12-31' % k)
        p[k] = v
    p['milestone'] = clean_milestone(req.get('milestone'))
    v = str(req.get('status') or '').strip() or 'Not started'
    if v not in PLAN_ENUMS['status']:
        raise ValueError('status "%s" is not one of: %s' % (v, ', '.join(PLAN_ENUMS['status'])))
    p['status'] = v
    try:
        p['progress'] = max(0, min(100, int(float(req.get('progress') or 0))))
    except (TypeError, ValueError):
        raise ValueError('progress must be a number from 0 to 100')
    if not (p['ip_id'] or p['ip_name']):
        raise ValueError('the IP (ID or name) is required')
    return p


VIEWS_FILE = 'saved_views.json'      # {user: {page: {view name: {"view": {...filters, search, sort...}, "default": bool}}}}: saved filters of the ticket pages
MAX_VIEWS = 50


def load_views():
    try:
        with open(os.path.join(S.root, VIEWS_FILE), 'r') as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_views(data):
    path = os.path.join(S.root, VIEWS_FILE)
    tmp = path + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


def views_action(user, req):
    """POST /api/views {action: save|delete|default, page, name, view}: change the saved filters of one user for one page."""
    page = str(req.get('page', ''))[:200]
    name = str(req.get('name', '')).strip()[:60]
    act = str(req.get('action', ''))
    if not page or (act != 'default' and not name) or act not in ('save', 'delete', 'default'):
        raise ValueError('page, name and a valid action are required')
    with S.lock:
        data = load_views()
        mine = data.setdefault(user, {}).setdefault(page, {})
        if act == 'save':
            view = req.get('view')
            if not isinstance(view, dict) or len(json.dumps(view)) > 40000:
                raise ValueError('bad view')
            if name not in mine and len(mine) >= MAX_VIEWS:
                raise ValueError('too many saved views (max %d)' % MAX_VIEWS)
            mine[name] = {'view': view, 'default': bool((mine.get(name) or {}).get('default'))}
        elif act == 'delete':
            mine.pop(name, None)
        else:                      # default: this view opens automatically ('' = none)
            for n, v in mine.items():
                v['default'] = bool(name) and n == name
        save_views(data)
        return mine


def load_tasks():
    try:
        with open(os.path.join(S.root, TASKS_FILE), 'r') as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_tasks(data):
    path = os.path.join(S.root, TASKS_FILE)
    tmp = path + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


def clean_task(req, ttype):
    """Validated task fields from a request (raises ValueError with a message the page shows)."""
    t = {'type': ttype}
    for k in TASK_SHORT:
        t[k] = str(req.get(k) or '').strip()[:500]
    for k in TASK_LONG:
        t[k] = str(req.get(k) or '').strip()[:300 if k == 'title' else 5000]
    for k in TASK_DATES:
        v = str(req.get(k) or '').strip()
        if v and not re.match(r'^\d{4}-\d{2}-\d{2}$', v):
            raise ValueError('%s must be a date like 2026-12-31' % k)
        t[k] = v
    for k, allowed in TASK_ENUMS.items():
        v = str(req.get(k) or '').strip()
        if v and v not in allowed:
            raise ValueError('%s "%s" is not one of: %s' % (k, v, ', '.join(allowed)))
        t[k] = v
    if not t['title']:
        raise ValueError('the title is required')
    t['status'] = t['status'] or 'New'
    return t


CLOSED_NAMES = {'closed', 'aborted', 'stopped', 'approved&closed', 'resolved', 'rejected', 'done', 'cancelled', 'canceled'}
_rm_closed = {}


def redmine_closed_map(creds):
    """Redmine status name (lower case) -> is_closed, from /issue_statuses.json (cached); {} when it cannot be read."""
    if not _rm_closed:
        try:
            r = redmine('GET', '/issue_statuses.json', creds)
            if r.status_code == 200:
                for s in r.json().get('issue_statuses', []):
                    _rm_closed[str(s.get('name', '')).lower()] = bool(s.get('is_closed'))
        except Exception:
            pass
    return _rm_closed


def ticket_info(tid, creds, site=''):
    """Live data of one Redmine ticket (digits) or Jira issue (KEY-123) for the My_Task page; never raises."""
    try:
        if tid.isdigit():
            r = redmine('GET', '/issues/%s.json' % tid, creds)
            if r.status_code != 200:
                return {'error': 'Redmine HTTP %s' % r.status_code}
            i = r.json().get('issue', {})
            sname = (i.get('status') or {}).get('name', '')
            cm = redmine_closed_map(creds)
            closed = cm.get(sname.lower(), sname.lower() in CLOSED_NAMES)
            return {'system': 'redmine', 'closed': closed, 'subject': i.get('subject', ''), 'status': sname,
                    'assignee': (i.get('assigned_to') or {}).get('name', ''), 'due': i.get('due_date') or '',
                    'start': i.get('start_date') or '', 'priority': (i.get('priority') or {}).get('name', ''),
                    'tracker': (i.get('tracker') or {}).get('name', ''), 'done': i.get('done_ratio'),
                    'upd': i.get('updated_on') or '',      # raw value: the same string the review marks of the dashboard keep
                    'updated': (i.get('updated_on') or '')[:16].replace('T', ' '), 'url': '%s/issues/%s' % (S.base, tid)}
        c = jira_client_for(creds, site)
        if c is None:
            return {'error': 'Jira is not configured on the server'}
        d = c._req('GET', '/rest/api/2/issue/%s' % tid, params={'fields': 'summary,status,assignee,duedate,updated,priority,issuetype'})
        f = d.get('fields') or {}
        js = f.get('status') or {}
        jclosed = (js.get('statusCategory') or {}).get('key') == 'done' or str(js.get('name', '')).lower() in CLOSED_NAMES
        return {'system': 'jira', 'closed': jclosed, 'subject': f.get('summary', ''), 'status': js.get('name', ''),
                'assignee': (f.get('assignee') or {}).get('displayName', ''), 'due': f.get('duedate') or '',
                'priority': (f.get('priority') or {}).get('name', ''), 'tracker': (f.get('issuetype') or {}).get('name', ''),
                'upd': f.get('updated') or '',
                'updated': (f.get('updated') or '')[:16].replace('T', ' '), 'url': '%s/browse/%s' % (jira_site(site), tid)}
    except Exception as e:
        return {'error': str(e)[:200]}


_VERIFY = (('assigned_to_id', 'Assignee', lambda s: (s.get('assigned_to') or {}).get('id')),
           ('status_id', 'Status', lambda s: (s.get('status') or {}).get('id')),
           ('priority_id', 'Priority', lambda s: (s.get('priority') or {}).get('id')),
           ('tracker_id', 'Tracker', lambda s: (s.get('tracker') or {}).get('id')),
           ('fixed_version_id', 'Target version', lambda s: (s.get('fixed_version') or {}).get('id')),
           ('category_id', 'Category', lambda s: (s.get('category') or {}).get('id')),
           ('parent_issue_id', 'Parent task', lambda s: (s.get('parent') or {}).get('id')),
           ('due_date', 'Due date', lambda s: s.get('due_date')),
           ('start_date', 'Start date', lambda s: s.get('start_date')),
           ('subject', 'Subject', lambda s: s.get('subject')),
           ('done_ratio', '% done', lambda s: s.get('done_ratio')),
           ('estimated_hours', 'Estimated time', lambda s: s.get('estimated_hours')))


def not_applied(issue_now, payload):
    """Names of the fields that the dashboard asked to change but that Redmine did not change. Redmine answers 'OK' to a save even when it silently drops a field
    (a field that is read-only for your role in the workflow of the ticket's status, for example), so the ticket is read again and compared."""
    bad = []
    for key, label, getter in _VERIFY:
        if key not in payload:
            continue
        want, got = payload[key], getter(issue_now)
        if want in ('', None):
            ok = got in ('', None)
        elif key in ('estimated_hours',):
            try:
                ok = got is not None and abs(float(got) - float(want)) < 0.005
            except (TypeError, ValueError):
                ok = True
        elif isinstance(want, int):
            try:
                ok = got is not None and int(got) == want
            except (TypeError, ValueError):
                ok = False
        else:
            ok = str(got or '') == str(want)
        if not ok:
            bad.append(label)
    return bad


def build_issue(ch):
    """Translate the dashboard's change set into a Redmine issue payload (only fields that changed)."""
    issue = {}
    for k in ('status_id', 'priority_id', 'assigned_to_id', 'tracker_id'):
        if ch.get(k) not in (None, ''):
            issue[k] = int(ch[k])
    for k in ('fixed_version_id', 'category_id', 'parent_issue_id'):      # '' = clear the value
        if k in ch:
            issue[k] = int(ch[k]) if str(ch[k]).strip() != '' else ''
    for k in ('due_date', 'start_date'):
        if k in ch:
            issue[k] = ch[k] or ''                     # '' clears the date
    if 'subject' in ch:
        subj = str(ch['subject']).strip()
        if not subj:
            raise ValueError('the subject must not be empty')
        issue['subject'] = subj[:255]
    if 'description' in ch:
        issue['description'] = str(ch['description'])
    if ch.get('done_ratio') not in (None, ''):
        pct = int(ch['done_ratio'])
        if not 0 <= pct <= 100:
            raise ValueError('% done must be between 0 and 100')
        issue['done_ratio'] = pct
    if 'estimated_hours' in ch:
        issue['estimated_hours'] = float(ch['estimated_hours']) if str(ch['estimated_hours']).strip() != '' else ''
    cfs = []
    for c in ch.get('custom_fields') or []:
        cfs.append({'id': int(c['id']), 'value': c.get('value', '')})      # a list = a multi-value field
    if cfs:
        issue['custom_fields'] = cfs
    if (ch.get('notes') or '').strip():
        issue['notes'] = ch['notes']
        if ch.get('private_notes'):
            issue['private_notes'] = True
    return issue


def redmine_editmeta(iid, creds):
    """What the 'More fields' editor needs for ONE ticket: current values + the choices Redmine offers for its project."""
    r = redmine('GET', '/issues/%d.json' % iid, creds)
    if r.status_code != 200:
        return r.status_code, {'error': 'Redmine answered HTTP %s' % r.status_code}
    iss = r.json().get('issue', {})
    pid = (iss.get('project') or {}).get('id')

    def listing(path, key):
        try:
            rr = redmine('GET', path, creds)
            return rr.json().get(key, []) if rr.status_code == 200 else []
        except Exception:
            return []
    cur_ver = (iss.get('fixed_version') or {}).get('id')
    versions = [{'id': v['id'], 'name': v.get('name', ''), 'status': v.get('status', '')}
                for v in listing('/projects/%s/versions.json' % pid, 'versions')
                if v.get('status') != 'closed' or v.get('id') == cur_ver]
    categories = [{'id': c['id'], 'name': c.get('name', '')} for c in listing('/projects/%s/issue_categories.json' % pid, 'issue_categories')]
    allowed = get_custom_field_values(creds)
    cfs = [{'id': c['id'], 'name': c.get('name', ''), 'value': c.get('value'), 'multiple': bool(c.get('multiple')),
            'allowed': allowed.get(str(c['id']), [])} for c in iss.get('custom_fields', [])]
    return 200, {'subject': iss.get('subject', ''), 'description': iss.get('description') or '',
                 'tracker_id': (iss.get('tracker') or {}).get('id'), 'done_ratio': iss.get('done_ratio', 0),
                 'start_date': iss.get('start_date') or '', 'estimated_hours': iss.get('estimated_hours'),
                 'fixed_version_id': cur_ver, 'category_id': (iss.get('category') or {}).get('id'),
                 'parent_id': (iss.get('parent') or {}).get('id'),
                 'trackers': [{'id': v, 'name': k} for k, v in load_json('redmine_tracker_data.json').items()],
                 'versions': versions, 'categories': categories, 'custom_fields': cfs}


IP_FLAGS = ['RTL', 'IO', 'BBOX', 'Port list', 'META FLOP', 'DRC', 'SDC', 'TMR', 'Filelist', 'DFT spec',
            'MASTER_TIMING (SDC)', 'SYN_CONSTRAINTS', 'MASTER_LAYOUT']      # the standard "Updates" items of an IP release ticket (users can add more in the form)
IP_FLAGS_FILE = 'ip_release_flags.json'       # {"custom": [...]}: the Yes/No items that users added in the form; shared by everyone, offered to the next person


def ip_flag_clean(v):
    """A Yes/No item name: no separator of the Updates list (, ; / |), one line, 40 characters."""
    return re.sub(r'[|,;/\r\n]+', ' ', str(v or '')).strip()[:40]


def ip_all_flags():
    with S.lock:
        custom = [ip_flag_clean(x) for x in (load_json(IP_FLAGS_FILE).get('custom') or [])]
    return IP_FLAGS + [c for c in custom if c and c not in IP_FLAGS]


def ip_remember_flags(used):
    """Keep the new Yes/No items of a created ticket for the next form (all users)."""
    new = [x for x in used if x and x not in ip_all_flags()]
    if not new:
        return
    with S.lock:
        data = load_json(IP_FLAGS_FILE)
        cur = [ip_flag_clean(x) for x in (data.get('custom') or []) if ip_flag_clean(x)]
        data['custom'] = (cur + [x for x in new if x not in cur])[:100]
        try:
            tmp = os.path.join(S.root, IP_FLAGS_FILE + '.tmp')
            with open(tmp, 'w') as f:
                json.dump(data, f)
            os.replace(tmp, os.path.join(S.root, IP_FLAGS_FILE))
        except OSError as e:
            sys.stderr.write('cannot save %s: %s\n' % (IP_FLAGS_FILE, e))


# ---- editing a BOM file in SVN from the dashboard (BOM page) ------------------------------------------------------------------------------------------------
# The helper server runs the `svn` command line client with the LOGGED-IN person's login (SVN checks the permissions, the commit is made in their name).
BOM_EDIT_FILE = 'bom_edit_allowed.txt'      # optional: one SVN URL prefix per line (# = comment); only files below one of them can be edited. Without prefixes: the host of the Redmine address only


def svn_bin():
    import shutil
    return shutil.which('svn') or ''


def bom_edit_prefixes():
    out = []
    for d in (S.root, os.path.dirname(os.path.abspath(__file__))):
        p = os.path.join(d, BOM_EDIT_FILE)
        if os.path.isfile(p):
            try:
                with open(p, 'r', encoding='utf-8', errors='replace') as f:
                    out = [ln.split('#', 1)[0].strip() for ln in f if ln.split('#', 1)[0].strip()]
            except OSError:
                pass
            break
    return out


def bom_url_ok(url):
    """'' when the BOM file URL may be edited, else the reason."""
    u = str(url or '').strip()
    p = urlparse(u)
    if p.scheme not in ('http', 'https') or not p.netloc:
        return 'the BOM file must have an http(s) SVN address'
    if not re.search(r'\.(bom|csh)$', p.path, re.I) or '..' in p.path or any(c in u for c in ('"', "'", '`', '$', ';', '|', '&', '<', '>', chr(92))) or any(c.isspace() or ord(c) < 32 for c in u):
        return 'only .bom and .csh files can be edited (no special characters in the address)'
    pre = bom_edit_prefixes()
    if pre:
        return '' if any(u.startswith(x) for x in pre) else 'this SVN address is not listed in %s' % BOM_EDIT_FILE
    return '' if p.netloc.lower() == urlparse(S.base).netloc.lower() else 'editing is limited to the Redmine host: list the SVN address prefix in %s' % BOM_EDIT_FILE


def svn_run(args, creds, cwd=None, timeout=120):
    """(returncode, stdout, stderr) of one svn command; the password goes through stdin (never on the command line)."""
    import subprocess
    cmd = [svn_bin()] + args + ['--non-interactive', '--no-auth-cache', '--username', creds[0], '--password-from-stdin']
    if os.environ.get('DASHBOARD_SVN_TRUST_CERT') == '1':
        cmd += ['--trust-server-cert-failures', 'unknown-ca,cn-mismatch,expired,not-yet-valid,other']
    r = subprocess.run(cmd, input=(creds[1] + '\n').encode('utf-8'), capture_output=True, cwd=cwd, timeout=timeout)
    return r.returncode, r.stdout.decode('utf-8', 'replace'), r.stderr.decode('utf-8', 'replace')


def svn_commit_watch(args, creds, url, base, timeout=600):
    """svn commit that does not wait for a client that hangs AFTER the commit reached the repository (e.g. a slow post-commit hook): every 5 s (after the first 20 s)
    the last-changed revision of the file is looked at; when it is newer than `base` the client is stopped and the commit counts as done. Same return as svn_run."""
    import subprocess
    cmd = [svn_bin()] + args + ['--non-interactive', '--no-auth-cache', '--username', creds[0], '--password-from-stdin']
    if os.environ.get('DASHBOARD_SVN_TRUST_CERT') == '1':
        cmd += ['--trust-server-cert-failures', 'unknown-ca,cn-mismatch,expired,not-yet-valid,other']
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    t0, first = time.time(), True
    while True:
        try:
            out, err = p.communicate(input=((creds[1] + '\n').encode('utf-8') if first else None), timeout=5 if not first or time.time() - t0 > 20 else 20)
            return p.returncode, out.decode('utf-8', 'replace'), err.decode('utf-8', 'replace')
        except subprocess.TimeoutExpired:
            first = False
            if time.time() - t0 > 20:
                try:
                    rc2, o2, _e2 = svn_run(['info', '--show-item', 'last-changed-revision', url], creds, timeout=30)
                except Exception:
                    rc2, o2 = 1, ''
                if not rc2 and o2.strip().isdigit() and int(o2.strip()) > base:
                    p.kill()
                    p.communicate()
                    return 0, 'Committed revision %s.\n' % o2.strip(), ''
            if time.time() - t0 > timeout:
                p.kill()
                p.communicate()
                raise subprocess.TimeoutExpired(cmd, timeout)


def _svn_err(e):
    e = (e or '').strip().splitlines()
    return ' | '.join(x.strip() for x in e[-3:])[:400] or 'svn failed'


def bom_read(req, creds):
    """POST /api/bom/read {url}: the current text of the file and the revision where it last changed (the base of the edit)."""
    if not svn_bin():
        return 501, {'error': 'the svn command is not installed on the machine that runs the dashboard server'}
    url = str(req.get('url') or '').strip()
    why = bom_url_ok(url)
    if why:
        return 400, {'error': why}
    rc, out, err = svn_run(['info', '--show-item', 'last-changed-revision', url], creds)
    if rc:
        return 502, {'error': _svn_err(err)}
    rev = out.strip()
    rc, out, err = svn_run(['cat', '-r', rev, url], creds)
    if rc:
        return 502, {'error': _svn_err(err)}
    return 200, {'ok': True, 'rev': int(rev), 'text': out}


LIVE_FILE = 'live_overrides.json'      # {"bom": {url: {"rev": svn revision of the commit, "ts": time, "by": user, "ips": {ip (lower case): revision listed in Section 1 or null for HEAD}}}}
_live_lock = threading.Lock()


def live_note_bom(url, rev, text, user):
    """After a commit of a .bom file: remember what Section 1 lists, so the pages show it at once (the next run of the summary script reads SVN afresh and drops the entry)."""
    ips, sec = {}, 0
    for ln in text.replace('\r\n', '\n').split('\n'):
        t = ln.split('#', 1)[0].strip()
        if not t:
            continue
        if t.startswith('!'):
            m = re.match(r'(?i)!\s*section\s*(\d+)', t)
            sec = int(m.group(1)) if m else -1
            continue
        if sec != 1:
            continue
        tk = t.split()
        rv = None
        if len(tk) > 1:
            x = tk[1][1:] if tk[1][:1] in 'rR' else tk[1]
            rv = int(x) if x.isdigit() else None
        ips[tk[0].lower()] = rv
    with _live_lock:
        path = os.path.join(S.root, LIVE_FILE)
        try:
            with open(path) as fh:
                lv = json.load(fh)
        except Exception:
            lv = {}
        lv.setdefault('bom', {})[url] = {'rev': rev, 'ts': time.time(), 'by': user, 'ips': ips}
        with open(path + '.tmp', 'w') as fh:
            json.dump(lv, fh)
        os.replace(path + '.tmp', path)


def live_note_ticket(tid, user):
    """A ticket was edited through the dashboard (fields or checklist): the pages re-read its status and checklist from Redmine until the next run of the summary script."""
    try:
        with _live_lock:
            path = os.path.join(S.root, LIVE_FILE)
            try:
                with open(path) as fh:
                    lv = json.load(fh)
            except Exception:
                lv = {}
            t = lv.setdefault('tickets', {})
            t[str(tid)] = {'ts': time.time(), 'by': user}
            if len(t) > 500:                                       # keep the newest 500
                for k in sorted(t, key=lambda k: t[k].get('ts', 0))[:len(t) - 500]:
                    del t[k]
            with open(path + '.tmp', 'w') as fh:
                json.dump(lv, fh)
            os.replace(path + '.tmp', path)
    except Exception:
        pass


def live_get():
    try:
        with open(os.path.join(S.root, LIVE_FILE)) as fh:
            return json.load(fh)
    except Exception:
        return {'bom': {}}


def bom_commit(req, creds):
    """POST /api/bom/commit {url, base_rev, text, message}: commit the new text of ONE BOM file as the logged-in person. Refused when the file changed in SVN since it was opened
    (base_rev is not its last-changed revision any more) or when the text is unchanged."""
    import shutil
    import tempfile
    if not svn_bin():
        return 501, {'error': 'the svn command is not installed on the machine that runs the dashboard server'}
    url = str(req.get('url') or '').strip()
    why = bom_url_ok(url)
    if why:
        return 400, {'error': why}
    text, msg = str(req.get('text') or ''), ' '.join(str(req.get('message') or '').split())[:400]
    base = int(req.get('base_rev'))
    if not msg:
        return 400, {'error': 'write a commit message'}
    if len(text) > 1000000 or not text.strip():
        return 400, {'error': 'the file is empty or too large'}
    if url.lower().endswith('.bom'):
        first = next((ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith('#')), '')
        if not re.match(r'(?i)!\s*section\s*[12]\b', first):
            return 400, {'error': 'a .bom file must start with "!Section1 List_of_BoMs" (every line must be under a section header)'}
    rc, out, err = svn_run(['info', '--show-item', 'last-changed-revision', url], creds)
    if rc:
        return 502, {'error': _svn_err(err)}
    cur = int(out.strip())
    if cur != base:
        return 409, {'error': 'the file changed in SVN (r%d, you opened r%d): close this box and open it again' % (cur, base), 'rev': cur}
    tmp = tempfile.mkdtemp(prefix='bomedit_')
    try:
        wc, name = os.path.join(tmp, 'wc'), url.rstrip('/').rsplit('/', 1)[-1]
        rc, out, err = svn_run(['checkout', '--depth', 'empty', url.rsplit('/', 1)[0], wc], creds)
        if rc:
            return 502, {'error': _svn_err(err)}
        rc, out, err = svn_run(['update', os.path.join(wc, name)], creds)
        if rc:
            return 502, {'error': _svn_err(err)}
        path = os.path.join(wc, name)
        with open(path, 'rb') as f:
            old = f.read().decode('utf-8', 'replace')
        nl = '\r\n' if '\r\n' in old else '\n'                      # keep the line ending style of the file
        new = nl.join(text.replace('\r\n', '\n').split('\n')).rstrip('\r\n') + nl
        if new == old:
            return 400, {'error': 'no change: the text is the same as in SVN'}
        with open(path, 'wb') as f:
            f.write(new.encode('utf-8'))
        mf = os.path.join(tmp, 'msg.txt')
        with open(mf, 'wb') as f:
            f.write(msg.encode('utf-8'))
        import subprocess
        try:
            rc, out, err = svn_commit_watch(['commit', '-F', mf, '--encoding', 'UTF-8', path], creds, url, base, int(os.environ.get('DASHBOARD_SVN_COMMIT_TIMEOUT', '600')))
        except subprocess.TimeoutExpired:
            # the svn client was killed: the commit may still have reached the repository (a slow pre-commit hook), so look before answering
            rc2, out2, _e2 = svn_run(['info', '--show-item', 'last-changed-revision', url], creds, timeout=60)
            if not rc2 and out2.strip().isdigit() and int(out2.strip()) > base:
                try:
                    live_note_bom(url, int(out2.strip()), new, creds[0])
                except Exception:
                    pass
                return 200, {'ok': True, 'rev': int(out2.strip()), 'url': url, 'note': 'svn was slow, but the commit reached the repository'}
            return 504, {'error': 'svn did not finish the commit in time (the repository or its pre-commit hook is slow or blocked); nothing was committed. '
                                  'Try again; the wait can be raised with DASHBOARD_SVN_COMMIT_TIMEOUT (seconds) before starting the server.'}
        if rc:
            return 502, {'error': 'commit refused: ' + _svn_err(err)}
        m = re.search(r'Committed revision (\d+)', out)
        try:
            live_note_bom(url, int(m.group(1)) if m else None, new, creds[0])
        except Exception:
            pass                                      # the commit is done; only the quick refresh of the pages is lost
        return 200, {'ok': True, 'rev': int(m.group(1)) if m else None, 'url': url}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def ip_release_meta(creds):
    """GET /api/ip_release/meta: who is logged in (the default designer), the projects and trackers to choose from, the server defaults."""
    r = redmine('GET', '/users/current.json', creds)
    if r.status_code != 200:
        return r.status_code if r.status_code >= 400 else 502, {'error': 'Redmine answered HTTP %s' % r.status_code}
    me = r.json().get('user', {})
    projects, offset = [], 0
    while offset < 1000:                                 # all the projects this account can see
        pr = redmine('GET', '/projects.json?limit=100&offset=%d' % offset, creds)
        if pr.status_code != 200:
            break
        part = pr.json().get('projects', [])
        projects += [{'id': p.get('id'), 'identifier': p.get('identifier', ''), 'name': p.get('name', '')} for p in part]
        if len(part) < 100:
            break
        offset += 100
    trackers = []
    tr = redmine('GET', '/trackers.json', creds)
    if tr.status_code == 200:
        trackers = [{'id': t.get('id'), 'name': t.get('name', '')} for t in tr.json().get('trackers', [])]
    return 200, {'user': {'login': me.get('login', ''), 'name': ('%s %s' % (me.get('firstname', ''), me.get('lastname', ''))).strip(), 'mail': me.get('mail', '')},
                 'projects': projects, 'trackers': trackers, 'default_project': S.ip_project, 'default_tracker': S.ip_tracker, 'flags': ip_all_flags()}


def ip_release_members(creds, project):
    """GET /api/ip_release/members?project=<id or identifier>: the members (people and groups) of the project, for the Assignee list. The list can be empty
    when the account may not see the memberships: the form then just leaves the assignee to Redmine."""
    project = re.sub(r'[^A-Za-z0-9_\-]', '', str(project))
    if not project:
        return 400, {'error': 'project missing'}
    out, offset = [], 0
    while offset < 1000:
        r = redmine('GET', '/projects/%s/memberships.json?limit=100&offset=%d' % (project, offset), creds)
        if r.status_code != 200:
            if offset == 0:
                return 200, {'members': [], 'note': 'Redmine answered HTTP %s for the members of this project' % r.status_code}
            break
        part = r.json().get('memberships', [])
        for m in part:
            u = m.get('user') or m.get('group')
            if u and u.get('id') is not None:
                out.append({'id': u['id'], 'name': u.get('name', ''), 'group': 'group' in m and 'user' not in m})
        if len(part) < 100:
            break
        offset += 100
    out.sort(key=lambda x: x['name'].lower())
    return 200, {'members': out}


HIER_LEADERS_FILE = 'hier_leaders.txt'       # "<hierarchy> | <e-mail> [/ <e-mail>]" per line; searched in the data folder, then next to this script


def hier_norm(h):
    """02_VIO / VIO / vio -> VIO ; 12_HSC_UCI -> HSCUCI (leading number, _, - and spaces dropped)."""
    return re.sub(r'[^A-Z0-9]', '', re.sub(r'^\d+[_\-\s]*', '', str(h).strip()).upper())


def hier_leaders():
    """{normalised hierarchy: [e-mails]} read from hier_leaders.txt (edit that file when a lead changes)."""
    out = {}
    for d in (S.root, os.path.dirname(os.path.abspath(__file__))):
        p = os.path.join(d, HIER_LEADERS_FILE)
        if os.path.isfile(p):
            try:
                with open(p, 'r', encoding='utf-8', errors='replace') as f:
                    for ln in f:
                        ln = ln.split('#', 1)[0].strip()
                        if '|' not in ln:
                            continue
                        h, m = ln.split('|', 1)
                        mails = [x.strip().lower() for x in re.split(r'[/,;\s]+', m) if '@' in x]
                        if hier_norm(h):
                            out.setdefault(hier_norm(h), [])
                            out[hier_norm(h)] += [x for x in mails if x not in out[hier_norm(h)]]
            except OSError as e:
                sys.stderr.write('cannot read %s: %s\n' % (p, e))
            break
    return out


def resolve_user_ids(mails, creds, members):
    """e-mail -> Redmine user id: 1) redmine_email_data.json 2) /users.json?name=<mail> (administrators only) 3) the project member whose name has the first and last name of
    the e-mail (an.nguyen.vz -> "an" and "nguyen"; only when exactly one member fits). Returns ({mail: id}, [mails that could not be resolved])."""
    known = {k.lower(): v for k, v in load_json('redmine_email_data.json').items()}
    got, bad = {}, []
    for m in mails:
        uid = known.get(m)
        if uid is None:
            r = redmine('GET', '/users.json?name=%s&limit=5' % quote(m), creds)
            if r.status_code == 200:
                for u in r.json().get('users', []):
                    if str(u.get('mail', '')).lower() == m:
                        uid = u.get('id')
        if uid is None and members:
            toks = [t for t in re.split(r'[.\-]', m.split('@')[0]) if t][:-1]      # the last piece is the 2-letter site code
            toks = [t for t in toks if len(t) > 1] or toks
            fit = [x for x in members if not x.get('group') and all(t in re.sub(r'[^a-z]', ' ', x['name'].lower()).split() or t in x['name'].lower() for t in toks)]
            if toks and len(fit) == 1:
                uid = fit[0]['id']
        if uid is None:
            bad.append(m)
        else:
            got[m] = int(uid)
    return got, bad


def ip_release_text(req, designer, requester):
    """(subject, description, checklist items) of an IP release ticket: ONE plain Textile table, one row per BOM file, sorted by hierarchy; one checklist item per hierarchy."""
    def cell(v):
        return re.sub(r'\s+', ' ', str(v if v is not None else '')).replace('|', '/').strip() or '-'
    rows = sorted(req['rows'], key=lambda r: (str(r['hier']).upper(), str(r['ip']).lower(), str(r['file']).lower()))
    ips = req.get('ips') or {}
    head = ['Hierarchy', 'IP Name', 'IP Release No.', 'BOM file', 'BOM file path', 'IP TOP RTL name', 'BOM file revision', 'DFT spec file (revision)', 'Updates',
            'Design bugs fixed', 'Design bugs open', 'UT verification', 'Designer']
    lines = ['|' + '|'.join('_. %s ' % h for h in head) + '|']
    for r in rows:
        d = ips.get(r['ip']) or {}
        ups = list(dict.fromkeys(ip_flag_clean(u) for u in (d.get('updates') or []) if ip_flag_clean(u)))      # the standard items and the ones users added
        rev = int(r['rev'])
        cells = [str(r['hier']).upper(), r['ip'], d.get('rel', ''), r['file'], r['url'], r.get('top', ''), '"r%d":%s?p=%d' % (rev, r['url'], rev), r.get('dft') or '-',
                 ', '.join(ups) or 'None', d.get('fixed') or 'None', d.get('open') or 'None', d.get('ut') or 'None', d.get('designer') or designer]
        lines.append('| ' + ' | '.join(cell(c) for c in cells) + ' |')
    project = str(req.get('project_label') or req.get('project') or '').strip()[:80]
    names = sorted({str(r['ip']) for r in rows}, key=str.lower)
    subject = ('IP release for %s >> %s' % (project, ', '.join(names)))[:255]
    desc = '*Project:* %s | *Release date:* %s | *Requested by:* %s\n\n%s\n' % (project, datetime.date.today().isoformat(), requester, '\n'.join(lines))
    leads = req.get('leads') or {}
    items = []
    for h in sorted({str(r['hier']).upper() for r in rows}):
        lead = str(leads.get(h) or '').strip()
        items.append(('%s: lead%s has grabbed this release' % (h, ' (%s)' % lead if lead else ''))[:255])
    if isinstance(req.get('checklist'), list):        # the person edited the checklist in the form: use exactly those items
        items = [re.sub(r'\s+', ' ', str(s)).strip()[:255] for s in req['checklist'][:100] if str(s).strip()]
    return subject, desc, items


def ip_release_create(req, creds):
    """POST /api/ip_release: create ONE IP release ticket for the selected BOM files, as the logged-in person (Redmine checks the permissions), then the checklist
    (one item per hierarchy: the hierarchy lead ticks it when they have grabbed the release). Returns (http status, {'ok': True, 'id', 'url', 'checklist'} | {'error'})."""
    rows = req.get('rows') or []
    if not rows or len(rows) > 400:
        return 400, {'error': 'select 1 to 400 BOM files'}
    ips = req.get('ips') or {}
    for r in rows:
        for k in ('hier', 'ip', 'file', 'url'):
            if not str(r.get(k, '')).strip():
                return 400, {'error': 'every row needs the %s (row of %s)' % (k, r.get('file', '?'))}
        if not str(r['url']).startswith('http'):
            return 400, {'error': 'the BOM path of %s is not a web address' % r['file']}
        try:
            int(r['rev'])
        except (TypeError, ValueError):
            return 400, {'error': 'the BOM revision of %s is missing' % r['file']}
        if not str((ips.get(r['ip']) or {}).get('rel', '')).strip():
            return 400, {'error': 'the IP release number of "%s" is missing' % r['ip']}
    project = str(req.get('project') or '').strip()
    if not project:
        return 400, {'error': 'choose the project of the ticket'}
    try:
        tracker = int(req.get('tracker_id'))
    except (TypeError, ValueError):
        return 400, {'error': 'choose the tracker of the ticket'}
    mr = redmine('GET', '/users/current.json', creds)
    me = mr.json().get('user', {}) if mr.status_code == 200 else {}
    requester = ('%s %s' % (me.get('firstname', ''), me.get('lastname', ''))).strip() or creds[0]
    if me.get('mail'):
        requester += ' (%s)' % me['mail']
    subject, desc, items = ip_release_text(req, ('%s %s' % (me.get('firstname', ''), me.get('lastname', ''))).strip() or creds[0], requester)
    issue = {'project_id': int(project) if project.isdigit() else project, 'tracker_id': tracker, 'subject': subject, 'description': desc,
             'checklists_attributes': [{'subject': s, 'is_done': False} for s in items]}      # accepted by the Checklists plugin; checked and repaired below
    who = []                                       # what is said to the user about assignee / watchers
    asg = str(req.get('assigned_to_id', '')).strip()
    lead_ids, lead_first, auto_fields = [], None, False
    if asg == 'auto' or req.get('watch_leads'):
        # the leads of the hierarchies of this ticket (hier_leaders.txt): the first one (by hierarchy) is the assignee, all of them are watchers
        table = hier_leaders()
        order = sorted({hier_norm(r['hier']) for r in rows})
        mem = ip_release_members(creds, project)[1].get('members', [])
        mails = [m for h in order for m in table.get(h, [])]
        ids, bad = resolve_user_ids(list(dict.fromkeys(mails)), creds, mem)
        member_ids = {x['id'] for x in mem}
        for h in order:
            if h not in table or not table[h]:
                who.append('no lead known for %s (add it to %s)' % (h, HIER_LEADERS_FILE))
        if bad:
            who.append('not found in Redmine (add them by hand): ' + ', '.join(bad))
        for h in order:
            for m in table.get(h, []):
                i = ids.get(m)
                if i is None or i in lead_ids:
                    continue
                if member_ids and i not in member_ids:
                    who.append('%s is not a member of the project: not added' % m)
                    continue
                lead_ids.append(i)
                if lead_first is None:
                    lead_first = i
    if asg.isdigit():                              # chosen in the form
        issue['assigned_to_id'] = int(asg)
    elif asg == 'auto' and lead_first is not None:
        issue['assigned_to_id'] = lead_first
        auto_fields = True
    if req.get('watch_leads') and lead_ids:
        issue['watcher_user_ids'] = lead_ids
        auto_fields = True
    r = redmine('POST', '/issues.json', creds, json={'issue': issue})
    if r.status_code not in (200, 201) and auto_fields:       # the leads are a bonus: never lose the ticket because of them
        who.append('Redmine refused the assignee / watchers, the ticket was created without them')
        issue.pop('watcher_user_ids', None)
        if asg == 'auto':
            issue.pop('assigned_to_id', None)
        r = redmine('POST', '/issues.json', creds, json={'issue': issue})
    if r.status_code not in (200, 201):
        try:
            msg = '; '.join(r.json().get('errors', []))
        except Exception:
            msg = ''
        return (r.status_code if r.status_code >= 400 else 502), {'error': msg or 'Redmine answered HTTP %s' % r.status_code}
    iid = r.json().get('issue', {}).get('id')
    try:
        ip_remember_flags([ip_flag_clean(u) for v in ips.values() for u in (v.get('updates') or [])])      # new Yes/No items are offered to everyone from now on
    except Exception as e:
        sys.stderr.write('ip release flags: %s\n' % e)
    note = ''
    try:
        # The items were sent WITH the ticket. They are only checked here; an item is added afterwards ONLY when the ticket answers with a checklist list that lacks it
        # (adding blindly made every item twice when the list could not be read back).
        g = redmine('GET', '/issues/%d.json?include=checklists' % iid, creds)
        iss = g.json().get('issue', {}) if g.status_code == 200 else {}
        if 'checklists' not in iss:
            note = '%d items were sent with the ticket; Redmine did not list them back, so check the checklist of the ticket (add or delete items by hand if needed)' % len(items)
        else:
            have = [str(c.get('subject', '')).strip() for c in (iss.get('checklists') or [])]
            added = 0
            for s in items:
                if s.strip() in have:
                    continue
                cr = redmine('POST', '/issues/%d/checklists.json' % iid, creds, json={'checklist': {'subject': s, 'is_done': False}})
                added += cr.status_code in (200, 201)
            total = len([s for s in items if s.strip() in have]) + added
            note = '%d of %d checklist items' % (total, len(items))
            if total < len(items):
                note += ' (the Checklists plugin did not accept the rest: add the items by hand: %s)' % '; '.join(s for s in items if s.strip() not in have)[:300]
    except Exception as e:
        note = 'the checklist could not be checked (%s): look at the checklist of the ticket' % str(e)[:120]
    return 200, {'ok': True, 'id': iid, 'url': '%s/issues/%s' % (S.base, iid), 'checklist': note, 'subject': subject, 'who': who,
                 'assignee_id': issue.get('assigned_to_id'), 'watchers': len(issue.get('watcher_user_ids') or [])}


# ---- 3DS change page (output/3DS_Changes.html): the Redmine tickets of a 3DS item (requirement / comment; one ticket per ECR#, so an item can have several) ----
DS3_TICKETS_FILE = 'ds3_tickets.json'      # {"links": {"<object id>|<item id>|<ticket>": {oid, id, ids, name, title, spec, tid, ecr, subject, src: dashboard|manual|none, by, at, noted: [change keys]}}}
_ds3_lock = threading.Lock()                # src "none" = a "not this ticket" marker of one item (the ticket came by name / title from another item); shared by everyone


def ds3_load():
    d = load_json(DS3_TICKETS_FILE)
    if not isinstance(d.get('links'), dict):
        d['links'] = {}
    return d


def ds3_save(d):
    path = os.path.join(S.root, DS3_TICKETS_FILE)
    with open(path + '.tmp', 'w', encoding='utf-8') as fh:
        json.dump(d, fh, indent=1, sort_keys=True, ensure_ascii=False)
    os.replace(path + '.tmp', path)


def _ds3_norm(s):
    return re.sub(r'\s+', ' ', str(s or '')).strip().lower()


def _ds3_ecr(v):
    """1 / ecr1 / ECR#0001 -> ECR0001 (as the page does)."""
    v = re.sub(r'^ECR[#_\s-]*', '', str(v or '').strip().upper())
    return ('ECR' + (v.zfill(4) if v.isdigit() else v)) if v else ''


def _ds3_ecr_of(subject):
    m = re.search(r'\[\s*(ECR[^\]]*)\]', str(subject or ''), re.I)
    return _ds3_ecr(m.group(1)) if m else ''


def _ds3_has_id(x, ids):
    return str(x.get('id')) in ids or any(str(i) in ids for i in (x.get('ids') or []))


def _ds3_key_of(links, x):
    return next((k for k, v in links.items() if v is x), None)


def ds3_find(links, oid, ids, name, title):
    """The tickets of a 3DS item (a list, newest last), always inside the same specification: the links with 1) one of the ids of the item (or an id the ticket was
    used for before), else 2) the same name (the Name column = the requirement id), else 3) the same title. So an item whose id changed but whose name / title stayed
    keeps its tickets. "Not this ticket" markers of the item leave a ticket out. The same rule is used by the page (tkFindIt) and the summary script (_ds3_tk_find)."""
    ids = [str(i) for i in (ids if isinstance(ids, (list, tuple, set)) else [ids])]
    same = [x for x in links.values() if str(x.get('oid')) == str(oid)]
    marks = [x for x in same if x.get('src') == 'none' and _ds3_has_id(x, ids)]
    excl_all = any(not x.get('tid') for x in marks)                           # an older "no ticket" marker: no ticket by name / title
    excl = {str(x.get('tid')) for x in marks if x.get('tid')}
    real = [x for x in same if x.get('tid') and x.get('src') != 'none' and str(x.get('tid')) not in excl]
    res = [x for x in real if _ds3_has_id(x, ids)]
    if not res and not excl_all:
        for key, val in (('name', name), ('title', title)):
            v = _ds3_norm(val)
            res = [x for x in real if v and _ds3_norm(x.get(key)) == v]
            if res:
                break
    out = {}
    for x in sorted(res, key=lambda x: str(x.get('at', ''))):                 # one link per ticket (the newest)
        out[str(x.get('tid'))] = x
    return list(out.values())


def _ds3_unmark(links, it, ids, tid):
    """A ticket linked / created again for this item: its "not this ticket" marker goes."""
    for k in [k for k, v in links.items() if v.get('src') == 'none' and str(v.get('oid')) == it['oid'] and _ds3_has_id(v, ids) and str(v.get('tid')) in (str(tid), 'None', '')]:
        links.pop(k, None)


def _ds3_item(req):
    it = {k: re.sub(r'\s+', ' ', str(req.get(k) or '')).strip()[:300] for k in ('oid', 'id', 'name', 'title', 'spec')}
    if not it['oid'] or not it['id']:
        raise ValueError('the 3DS item (specification / item id) is missing')
    return it


def _ds3_ids(req, it):
    """Every id the item had (the page sends them: an item whose id changed in 3DS)."""
    return list(dict.fromkeys([it['id']] + [str(i)[:300] for i in (req.get('ids') or [])[:50] if str(i).strip()]))


def _ds3_keys(req):
    return [str(k)[:120] for k in (req.get('keys') or [])[:500] if str(k).strip()]


# the mandatory part of the description of a 3DS ticket: these headers and [tags] must stay (the values are filled by the person; Map2TS_number = the requirement id)
DS3_TEMPLATE = [('h2. Progress', []),
                ('h3. RTL', ['Input_spec_status', 'Impl_spec', 'RTL_release_info', 'Impact_hier', 'CTsim_target', 'Map2TS_number', 'RTL_PIC']),
                ('h3. How to verify', ['UT_vms', 'UT_item_name', 'UT_number_of_item', 'UT_status', 'CT_vms', 'CT_item_name', 'CT_number_of_item', 'CT_status', 'VER_PIC'])]
DS3_SUBJECT_MARK = '[02_01_Doc]_TS >> '      # [<project>][<IP>][02_01_Doc]_TS >> <milestone> >> <IP> >> [<ECR#>] <title>


def ds3_template_missing(desc):
    """The headers / [tags] of DS3_TEMPLATE that the description lacks (a header must start a line; a tag must start a line and be followed by ':')."""
    miss = []
    for head, tags in DS3_TEMPLATE:
        if not re.search(r'(?m)^\s*' + re.escape(head) + r'\s*$', desc):
            miss.append(head)
        miss += ['[%s]' % t for t in tags if not re.search(r'(?m)^\s*\[' + re.escape(t) + r'\]\s*:', desc)]
    return miss


def ds3_meta(creds):
    """GET /api/ds3/meta: the lists of the ticket form (same as the IP release form) with the defaults of --ds3_ticket_project / --ds3_ticket_tracker,
    the milestones (as on the Release plan page) and the mandatory template of the description."""
    code, obj = ip_release_meta(creds)
    if code == 200:
        obj['default_project'], obj['default_tracker'] = S.ds3_project or S.ip_project, S.ds3_tracker or S.ip_tracker
        obj['milestones'] = milestone_list()
        obj['template'] = [{'head': h, 'tags': t} for h, t in DS3_TEMPLATE]
    return code, obj


DS3_ENDED = {'aborted', 'stopped', 'suspended', 'rejected', 'duplicated', 'cancelled', 'canceled'}      # ended but NOT closed: never overdue, never reopened by a 3DS change
_ds3_closed_ids = {'at': 0, 'ids': set()}


def ds3_state(name, status_id, closed_ids):
    """open / closed / ended of a status: ended = DS3_ENDED (aborted, stopped, suspended ...), closed = a Redmine "is closed" status that is not ended, else open."""
    n = str(name or '').strip().lower()
    if n in DS3_ENDED:
        return 'ended'
    if status_id in closed_ids or (not closed_ids and n in ('closed', 'approved&closed')):
        return 'closed'
    return 'open'


def ds3_infos(tids, creds):
    """{ticket id: {subject, status, status_id, priority_id, assignee_id, due, cf, cfn, state, overdue}} of the tickets of the 3DS items (100 per request, as the
    logged-in person): the Status column (overdue = open and the due date is past) and the data of the shared edit panel (ticket_panel.html)."""
    if time.time() - _ds3_closed_ids['at'] > 600:                  # the "is closed" statuses, read again every 10 minutes
        try:
            r = redmine('GET', '/issue_statuses.json', creds)
            if r.status_code == 200:
                _ds3_closed_ids.update(at=time.time(), ids={s.get('id') for s in r.json().get('issue_statuses', []) if s.get('is_closed')})
        except Exception as e:
            sys.stderr.write('3DS issue statuses: %s\n' % e)
    today = datetime.date.today().isoformat()
    out, tids = {}, sorted({str(t) for t in tids if str(t).isdigit()}, key=int)
    for i in range(0, len(tids), 100):
        try:
            r = redmine('GET', '/issues.json?status_id=*&limit=100&issue_id=' + ','.join(tids[i:i + 100]), creds)
            if r.status_code != 200:
                continue
            for x in r.json().get('issues', []):
                st = x.get('status') or {}
                state = ds3_state(st.get('name'), st.get('id'), _ds3_closed_ids['ids'])
                due = x.get('due_date') or ''
                cfs = [c for c in (x.get('custom_fields') or []) if c.get('id') is not None]
                out[str(x['id'])] = {'subject': x.get('subject', ''), 'status': st.get('name', ''), 'status_id': st.get('id'), 'priority_id': (x.get('priority') or {}).get('id'),
                                     'assignee_id': (x.get('assigned_to') or {}).get('id'), 'assignee': (x.get('assigned_to') or {}).get('name', ''), 'due': due,
                                     'cf': {str(c['id']): ', '.join(map(str, c['value'])) if isinstance(c.get('value'), list) else str(c.get('value') or '') for c in cfs},
                                     'cfn': {str(c['id']): str(c.get('name', '')) for c in cfs},
                                     'state': state, 'overdue': bool(state == 'open' and due and due < today)}
        except Exception as e:
            sys.stderr.write('3DS ticket statuses: %s\n' % e)
    return out


def ds3_action(req, creds):
    """POST /api/ds3/ticket, action =
       create : a new ticket for the item (one per ECR#: refused when the item has a ticket with the same ECR# already) - as the logged-in person
       link   : the item gets one more EXISTING ticket (#12345) that the person knows
       unlink : the item loses the link to ticket `tid` (the ticket itself is not touched)
       note   : the change(s) of the item are added to ticket `tid` of the item as a note
    Returns (http status, {'ok': True, 'link': {...}, ...} | {'error'})."""
    act = str(req.get('action', ''))
    it = _ds3_item(req)
    ids = _ds3_ids(req, it)
    now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    with _ds3_lock:                                  # held during the Redmine call: two people pressing Create at the same time make ONE ticket
        d = ds3_load()
        links = d['links']
        cur = ds3_find(links, it['oid'], ids, it['name'], it['title'])          # the tickets of the item now
        try:
            tid = int(str(req.get('tid', '')).strip().lstrip('#')) if str(req.get('tid', '')).strip() else None
        except ValueError:
            return 400, {'error': 'type a ticket number, e.g. #12345'}
        mine = [x for x in cur if tid is not None and str(x.get('tid')) == str(tid)]
        if act == 'create':
            ecr = _ds3_ecr(req.get('ecr'))
            if not ecr:
                return 400, {'error': 'the ECR# is missing'}
            same = [x for x in cur if _ds3_ecr(x.get('ecr') or _ds3_ecr_of(x.get('subject'))) == ecr]
            if same:
                return 409, {'error': 'this 3DS item has a ticket for %s already: #%s' % (ecr, same[0].get('tid')), 'link': same[0]}
            project = str(req.get('project') or '').strip()
            if not project:
                return 400, {'error': 'choose the project of the ticket'}
            try:
                tracker = int(req.get('tracker_id'))
            except (TypeError, ValueError):
                return 400, {'error': 'choose the tracker of the ticket'}
            subject = re.sub(r'\s+', ' ', str(req.get('subject') or '')).strip()[:255]
            if DS3_SUBJECT_MARK not in subject:
                return 400, {'error': 'the subject must follow [<project>][<IP>][02_01_Doc]_TS >> <milestone> >> <IP> >> [<ECR#>] <title>'}
            desc = str(req.get('description') or '')[:60000]
            miss = ds3_template_missing(desc)
            if miss:
                return 400, {'error': 'the description lacks the mandatory part: ' + ', '.join(miss)}
            issue = {'project_id': int(project) if project.isdigit() else project, 'tracker_id': tracker, 'subject': subject, 'description': desc}
            asg = str(req.get('assigned_to_id', '')).strip()
            if asg.isdigit():
                issue['assigned_to_id'] = int(asg)
            r = redmine('POST', '/issues.json', creds, json={'issue': issue})
            if r.status_code not in (200, 201):
                try:
                    msg = '; '.join(r.json().get('errors', []))
                except Exception:
                    msg = ''
                return (r.status_code if r.status_code >= 400 else 502), {'error': msg or 'Redmine answered HTTP %s' % r.status_code}
            ntid = r.json().get('issue', {}).get('id')
            _ds3_unmark(links, it, ids, ntid)
            link = dict(it, tid=ntid, ecr=ecr, subject=subject, src='dashboard', by=creds[0], at=now, noted=_ds3_keys(req))
            links['%s|%s|%s' % (it['oid'], it['id'], ntid)] = link
            ds3_save(d)
            return 200, {'ok': True, 'link': link, 'url': '%s/issues/%s' % (S.base, ntid)}
        if act == 'link':
            if tid is None:
                return 400, {'error': 'type a ticket number, e.g. #12345'}
            if mine:
                return 409, {'error': 'ticket #%d is a ticket of this item already' % tid, 'link': mine[0]}
            r = redmine('GET', '/issues/%d.json' % tid, creds)          # the ticket must exist and be visible to this person
            if r.status_code != 200:
                return (404 if r.status_code == 404 else r.status_code if r.status_code >= 400 else 502), {'error': 'ticket #%d: Redmine answered HTTP %s' % (tid, r.status_code)}
            subject = r.json().get('issue', {}).get('subject', '')
            _ds3_unmark(links, it, ids, tid)
            link = dict(it, tid=tid, ecr=_ds3_ecr(req.get('ecr')) or _ds3_ecr_of(subject), subject=subject, src='manual', by=creds[0], at=now, noted=[])
            links['%s|%s|%s' % (it['oid'], it['id'], tid)] = link
            ds3_save(d)
            return 200, {'ok': True, 'link': link, 'url': '%s/issues/%s' % (S.base, tid)}
        if act == 'unlink':
            if not mine:
                return 404, {'error': 'ticket #%s is not a ticket of this item' % tid}
            x = mine[0]
            if _ds3_has_id(x, ids):                  # the link of THIS item: removed (or only the earlier id of this item when the link is the item's under another id)
                if str(x.get('id')) in ids:
                    links.pop(_ds3_key_of(links, x), None)
                else:
                    x['ids'] = [i for i in (x.get('ids') or []) if str(i) not in ids]
            if any(str(y.get('tid')) == str(tid) for y in ds3_find(links, it['oid'], ids, it['name'], it['title'])):
                # the ticket comes by name / title from another item (that item keeps it): a "not this ticket" marker for THIS item only
                links['%s|%s|-%s' % (it['oid'], it['id'], tid)] = dict(it, tid=tid, subject='', src='none', by=creds[0], at=now, noted=[])
            ds3_save(d)
            return 200, {'ok': True, 'removed': tid}
        if act == 'note':
            if not mine:
                return 404, {'error': 'ticket #%s is not a ticket of this item' % tid}
            notes = str(req.get('notes') or '').strip()[:60000]
            if not notes:
                return 400, {'error': 'the note is empty'}
            r = redmine('PUT', '/issues/%d.json' % tid, creds, json={'issue': {'notes': notes}})
            if r.status_code not in (200, 204):
                try:
                    msg = '; '.join(r.json().get('errors', []))
                except Exception:
                    msg = ''
                return (r.status_code if r.status_code >= 400 else 502), {'error': msg or 'Redmine answered HTTP %s' % r.status_code}
            x = mine[0]
            x['noted'] = list(dict.fromkeys((x.get('noted') or []) + _ds3_keys(req)))[-3000:]
            if not _ds3_has_id(x, ids):
                x.setdefault('ids', []).append(it['id'])     # found by name / title: this id belongs to the ticket from now on
            ds3_save(d)
            return 200, {'ok': True, 'link': x}
    return 400, {'error': 'unknown action %r' % act}


# ---- IP Central Shelf (--ip_dev_sum pages): approval of an exact IP version, DRAFT -> PENDING -> PUBLIC (designer requests, leader decides) ----
IPDEV_APPROVALS_FILE = 'ip_dev_approvals.json'   # in --dir: {"versions": {"<IP>|<line>|<version>": {"state": draft|pending|public|rejected, "history": [{act, by, login, at, note}]}}}
IPDEV_INDEX_FILE = 'ip_dev_index.json'           # in --dir, written by the summary script: the versions of its last run (quality, approver ...)
IPDEV_LEADERS_FILE = 'ip_dev_leaders.txt'        # in --dir, optional: "login" = may decide for every IP; "IPNAME: login1, login2" = delegates of one IP (# = comment)
_ipdev_lock = threading.Lock()
_me_cache = {}                                   # creds -> (time, {login, name, mail})


def _ipdev_path(name):
    return os.path.join(S.root, name)


def ipdev_load():
    try:
        with open(_ipdev_path(IPDEV_APPROVALS_FILE), encoding='utf-8') as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = {}
    d.setdefault('versions', {})
    return d


def ipdev_save(d):
    p = _ipdev_path(IPDEV_APPROVALS_FILE)
    with open(p + '.tmp', 'w', encoding='utf-8') as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(p + '.tmp', p)


def ipdev_index():
    try:
        with open(_ipdev_path(IPDEV_INDEX_FILE), encoding='utf-8') as fh:
            return (json.load(fh) or {}).get('versions') or {}
    except (OSError, ValueError):
        return {}


def _ipdev_norm(s):
    return re.sub(r'[^a-z0-9]', '', str(s or '').lower())


def ipdev_me(creds):
    """{login, name, mail} of the logged-in person (Redmine /users/current.json, cached 10 minutes)."""
    hit = _me_cache.get(creds)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    me = {'login': creds[0], 'name': creds[0], 'mail': ''}
    try:
        r = redmine('GET', '/users/current.json', creds)
        if r.status_code == 200:
            u = r.json().get('user', {})
            me = {'login': u.get('login') or creds[0], 'name': ('%s %s' % (u.get('firstname', ''), u.get('lastname', ''))).strip() or creds[0], 'mail': u.get('mail', '')}
    except Exception:
        pass
    _me_cache[creds] = (time.time(), me)
    return me


def ipdev_leaders():
    """(global deciders, {ip name lower: deciders}) from ip_dev_leaders.txt."""
    glob_, per = set(), {}
    try:
        with open(_ipdev_path(IPDEV_LEADERS_FILE), encoding='utf-8') as fh:
            for ln in fh:
                ln = ln.split('#', 1)[0].strip()
                if not ln:
                    continue
                if ':' in ln:
                    ip, who = ln.split(':', 1)
                    per.setdefault(ip.strip().lower(), set()).update(_ipdev_norm(w) for w in re.split(r'[,;\s]+', who) if w.strip())
                else:
                    glob_.update(_ipdev_norm(w) for w in re.split(r'[,;\s]+', ln) if w.strip())
    except OSError:
        pass
    return glob_, per


def ipdev_can_decide(me, ent, leaders=None):
    """True when the person is the approver of the manifest (login, name, e-mail or its first part; several approvers separated by , ;) or a delegate."""
    mine = {_ipdev_norm(me.get('login')), _ipdev_norm(me.get('name')), _ipdev_norm(me.get('mail')), _ipdev_norm((me.get('mail') or '').split('@')[0])} - {''}
    appr = {_ipdev_norm(a) for a in re.split(r'[,;]+', str(ent.get('approver') or '')) if a.strip()}
    glob_, per = leaders if leaders is not None else ipdev_leaders()
    return bool(mine & (appr | glob_ | per.get(str(ent.get('name') or '').lower(), set())))


def ipdev_get(creds):
    me = ipdev_me(creds)
    idx, lead = ipdev_index(), ipdev_leaders()
    with _ipdev_lock:
        vs = ipdev_load()['versions']
    return {'versions': vs, 'me': me, 'can': {k: ipdev_can_decide(me, e, lead) for k, e in idx.items()}}


def ipdev_action(req, creds):
    """POST /api/ipdev/approval {action: request | approve | reject | withdraw | revoke, key: "<IP>|<line>|<version>", note}."""
    act = str(req.get('action') or '').strip().lower()
    key = str(req.get('key') or '').strip()
    note = str(req.get('note') or '').strip()[:2000]
    ent = ipdev_index().get(key)
    if not ent:
        return 404, {'error': 'unknown IP version %r (not in %s of the last run of the summary script)' % (key, IPDEV_INDEX_FILE)}
    if not user_ok(creds):
        return 401, {'error': 'Redmine did not accept this login'}
    me = ipdev_me(creds)
    can = ipdev_can_decide(me, ent)
    with _ipdev_lock:
        d = ipdev_load()
        rec = d['versions'].setdefault(key, {'state': 'draft', 'history': []})
        st = rec.get('state') or 'draft'
        if act == 'request':
            if st not in ('draft', 'rejected'):
                return 409, {'error': 'the version is %s already' % st.upper()}
            if ent.get('quality') not in ('QUALIFIED', 'IN REVIEW'):
                return 409, {'error': 'quality is %s: only a QUALIFIED or IN REVIEW version can be requested' % ent.get('quality')}
            new = 'pending'
        elif act in ('approve', 'reject'):
            if st != 'pending':
                return 409, {'error': 'the version is %s, not PENDING' % st.upper()}
            if not can:
                return 403, {'error': 'only the approver of the manifest (%s) or a delegate in %s can decide' % (ent.get('approver') or '-', IPDEV_LEADERS_FILE)}
            if act == 'reject' and not note:
                return 400, {'error': 'a rejection needs a comment'}
            if act == 'approve' and ent.get('quality') == 'IN REVIEW' and not note:
                return 400, {'error': 'approving an IN REVIEW version needs a note'}
            if act == 'approve' and ent.get('quality') not in ('QUALIFIED', 'IN REVIEW'):
                return 409, {'error': 'quality is %s now (last run): it cannot be made public' % ent.get('quality')}
            new = 'public' if act == 'approve' else 'rejected'
        elif act == 'withdraw':
            if st != 'pending':
                return 409, {'error': 'only a PENDING request can be withdrawn'}
            req_by = next((h.get('login') for h in reversed(rec.get('history') or []) if h.get('act') == 'request'), '')
            if not can and _ipdev_norm(req_by) != _ipdev_norm(me.get('login')):
                return 403, {'error': 'only the person who requested it or the approver can withdraw it'}
            new = 'draft'
        elif act == 'revoke':
            if st != 'public':
                return 409, {'error': 'only a PUBLIC version can be revoked'}
            if not can:
                return 403, {'error': 'only the approver or a delegate can revoke'}
            if not note:
                return 400, {'error': 'revoking needs a comment'}
            new = 'draft'
        else:
            return 400, {'error': 'unknown action %r' % act}
        rec['state'] = new
        rec.setdefault('history', []).append({'act': act, 'by': me.get('name') or me.get('login'), 'login': me.get('login'), 'at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
                                              'note': note, 'quality': ent.get('quality'), 'progress': ent.get('progress')})
        rec['history'] = rec['history'][-200:]
        ipdev_save(d)
        out = {key: rec}
    return 200, {'ok': True, 'key': key, 'versions': out}


# ---------------------------------------------------------------------------------------------------------------
# Notification center of the main dashboard (bell in the header of Summary.html): GET /api/notify, POST /api/notify/seen
#   - Redmine tickets assigned to the logged-in person: OVERDUE (open, due date passed), DUE SOON (3 days), NEW ASSIGNMENT
#   - IP Central Shelf approvals: versions waiting for YOUR decision (approver / delegate); YOUR requests: waiting, approved, rejected,
#     withdrawn, revoked (also for the designer of the version)
#   - My Tasks (My_Work page): own tasks overdue / due soon
# Read marks and the tickets already known are kept per Redmine login in notify_state.json (data folder).
# ---------------------------------------------------------------------------------------------------------------
NOTIFY_FILE = 'notify_state.json'      # {login: {"seen": {item id: when read}, "known": [ticket ids], "new": {ticket id: first seen}}}
NOTIFY_SOON_DAYS = 3                   # "due soon" = due within this many days
NOTIFY_NEW_DAYS = 14                   # a new assignment / a decision stays in the list this many days (read or not)
_notify_lock = threading.Lock()
_notify_cache = {}                     # creds -> (time, payload): Redmine is asked at most once a minute per person


def notify_load():
    try:
        with open(os.path.join(S.root, NOTIFY_FILE), encoding='utf-8') as fh:
            return json.load(fh) or {}
    except (OSError, ValueError):
        return {}


def notify_save(d):
    path = os.path.join(S.root, NOTIFY_FILE)
    with open(path + '.tmp', 'w', encoding='utf-8') as fh:
        json.dump(d, fh, indent=1, sort_keys=True)
    os.replace(path + '.tmp', path)


def _nt_d(s):
    return datetime.datetime.strptime(str(s)[:10], '%Y-%m-%d').date()


def _nt_days(a, b):
    """days from date a to date b ('YYYY-MM-DD')."""
    try:
        return (_nt_d(b) - _nt_d(a)).days
    except ValueError:
        return 0


def _nt_redmine(creds, st, today, now):
    """items of the open Redmine tickets assigned to the person; updates st['known'] / st['new']."""
    issues, err = [], ''
    try:
        for off in (0, 100, 200, 300, 400):
            r = redmine('GET', '/issues.json', creds, params={'assigned_to_id': 'me', 'status_id': 'open', 'limit': 100, 'offset': off, 'sort': 'due_date:asc'})
            if r.status_code != 200:
                err = 'Redmine answered %s' % r.status_code
                break
            js = r.json()
            issues += js.get('issues') or []
            if off + 100 >= int(js.get('total_count') or 0):
                break
    except Exception as e:
        err = 'Redmine cannot be reached (%s)' % str(e)[:100]
    if err and not issues:
        return [], err
    first = 'known' not in st                       # first visit: the tickets of today are the baseline (only the last 2 days count as new)
    known, new = set(st.get('known') or []), st.setdefault('new', {})
    soon = (_nt_d(today) + datetime.timedelta(days=NOTIFY_SOON_DAYS)).isoformat()
    out, cur = [], set()
    for i in issues:
        sname = (i.get('status') or {}).get('name', '')
        if sname.strip().lower() in DS3_ENDED:      # Aborted / Stopped / Suspended ...: ended, never overdue
            continue
        tid = str(i.get('id'))
        cur.add(tid)
        subj, proj, due = i.get('subject', ''), (i.get('project') or {}).get('name', ''), i.get('due_date') or ''
        base = {'ticket': tid, 'url': '%s/issues/%s' % (S.base, tid), 'title': '#%s %s' % (tid, subj),
                'sub': ' · '.join(x for x in (proj, sname, (i.get('tracker') or {}).get('name', '')) if x)}
        if due and due < today:
            n = _nt_days(due, today)
            out.append(dict(base, id='od:%s:%s' % (tid, due), kind='overdue', sev='critical', when=due,
                            text='Overdue %d day%s (due %s)' % (n, '' if n == 1 else 's', due)))
        elif due and due <= soon:
            n = _nt_days(today, due)
            out.append(dict(base, id='ds:%s:%s' % (tid, due), kind='due_soon', sev='warning', when=due,
                            text='Due ' + ('today' if n == 0 else 'tomorrow' if n == 1 else 'in %d days' % n) + ' (%s)' % due))
        if tid not in known and tid not in new and (not first or _nt_days((i.get('created_on') or '')[:10] or today, today) <= 2):
            new[tid] = now
        if tid in new:
            out.append(dict(base, id='as:%s' % tid, kind='assigned', sev='info', when=new[tid],
                            text='Assigned to you' + (' · due %s' % due if due else '') + ' · ' + (i.get('priority') or {}).get('name', '')))
    st['known'] = sorted(cur)
    for tid in list(new):                           # no longer assigned, or older than NOTIFY_NEW_DAYS: out of the list
        if tid not in cur or _nt_days(new[tid], today) > NOTIFY_NEW_DAYS:
            del new[tid]
    return out, err


def _nt_ipdev(me, today):
    """IP Central Shelf: versions waiting for my decision, and the requests I made (or of the versions I design)."""
    idx, lead = ipdev_index(), ipdev_leaders()
    with _ipdev_lock:
        vs = ipdev_load()['versions']
    mine = {_ipdev_norm(me.get('login')), _ipdev_norm(me.get('name')), _ipdev_norm(me.get('mail')), _ipdev_norm((me.get('mail') or '').split('@')[0])} - {''}
    out = []
    for key, rec in vs.items():
        ent, hist, state = idx.get(key) or {}, rec.get('history') or [], rec.get('state') or 'draft'
        name, line, ver = (key.split('|') + ['', '', ''])[:3]
        label = '%s %s / %s' % (name, line, ver)
        url = (ent.get('page') or '') + '#ip=%s&v=%s' % (quote(name), quote(line + '/' + ver)) if ent.get('page') else ''
        sub = ' · '.join(x for x in (ent.get('sheet', ''), ent.get('quality', ''), ('progress %s%%' % ent['progress']) if ent.get('progress') is not None else '') if x)
        reqs = [k for k, h in enumerate(hist) if h.get('act') == 'request']
        last = hist[reqs[-1]] if reqs else {}
        if state == 'pending' and ent and ipdev_can_decide(me, ent, lead) and _ipdev_norm(last.get('login')) not in mine:
            out.append({'id': 'ad:%s:%s' % (key, last.get('at', '')), 'kind': 'decide', 'sev': 'warning', 'when': last.get('at', ''), 'url': url, 'sub': sub,
                        'title': 'Approval needed: ' + label,
                        'text': 'Requested by %s on %s' % (last.get('by') or last.get('login') or '?', last.get('at', '')) + (': ' + last['note'][:160] if last.get('note') else '')})
        own = reqs and _ipdev_norm(last.get('login')) in mine
        designer = ent and _ipdev_norm(ent.get('designer')) in mine
        if not (own or designer):
            continue
        if own and state == 'pending':
            out.append({'id': 'aw:%s:%s' % (key, last.get('at', '')), 'kind': 'waiting', 'sev': 'info', 'when': last.get('at', ''), 'url': url, 'sub': sub,
                        'title': 'Your request: ' + label, 'text': 'Waiting for the leader (approver: %s) since %s' % (ent.get('approver') or '?', last.get('at', ''))})
        for h in hist[(reqs[-1] + 1) if reqs else 0:]:  # the decisions after the last request (or all, for the designer)
            act = h.get('act')
            if act not in ('approve', 'reject', 'revoke', 'withdraw') or _ipdev_norm(h.get('login')) in mine or _nt_days(h.get('at', '') or today, today) > NOTIFY_NEW_DAYS:
                continue
            word = {'approve': 'approved (PUBLIC)', 'reject': 'rejected', 'revoke': 'revoked (back to DRAFT)', 'withdraw': 'withdrawn'}[act]
            out.append({'id': 'dc:%s:%s:%s' % (key, act, h.get('at', '')), 'kind': 'decided', 'sev': 'good' if act == 'approve' else 'critical' if act in ('reject', 'revoke') else 'info',
                        'when': h.get('at', ''), 'url': url, 'sub': sub, 'title': '%s %s' % (label, word),
                        'text': 'by %s on %s' % (h.get('by') or h.get('login') or '?', h.get('at', '')) + (': ' + h['note'][:160] if h.get('note') else '')})
    return out


def _nt_tasks(login, today):
    """my own tasks (My_Work page) that are overdue or due soon."""
    with S.lock:
        mine = (load_tasks().get('users') or {}).get(login) or {}
    soon = (_nt_d(today) + datetime.timedelta(days=NOTIFY_SOON_DAYS)).isoformat()
    out = []
    for t in (mine.get('tasks') or {}).values():
        due, stt = str(t.get('due') or '')[:10], t.get('status') or ''
        if not due or stt in ('Resolved', 'Closed', 'Cancelled'):
            continue
        if due < today or due <= soon:
            od = due < today
            n = _nt_days(due, today) if od else _nt_days(today, due)
            out.append({'id': 'tk:%s:%s' % (t.get('id', ''), due), 'kind': 'task_overdue' if od else 'task_soon', 'sev': 'critical' if od else 'warning', 'when': due,
                        'url': 'My_Work.html', 'title': 'Task %s %s' % (t.get('id', ''), t.get('title') or ''), 'sub': ' · '.join(x for x in (stt, t.get('ip_name', ''), t.get('priority', '')) if x),
                        'text': ('Overdue %d day%s' % (n, '' if n == 1 else 's') if od else 'Due ' + ('today' if n == 0 else 'tomorrow' if n == 1 else 'in %d days' % n)) + ' (%s)' % due})
    return out


NOTIFY_ORDER = {'decide': 0, 'overdue': 1, 'task_overdue': 2, 'decided': 3, 'assigned': 4, 'due_soon': 5, 'task_soon': 6, 'waiting': 7}


def notify_get(creds, refresh=False):
    hit = _notify_cache.get(creds)
    if hit and not refresh and time.time() - hit[0] < 60:
        payload = hit[1]
    else:
        me = ipdev_me(creds)
        now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
        today = now[:10]
        with _notify_lock:
            st = (notify_load().get(creds[0]) or {})
        items, err = _nt_redmine(creds, st, today, now)
        for f, a in ((_nt_ipdev, (me, today)), (_nt_tasks, (creds[0], today))):
            try:
                items += f(*a)
            except Exception as e:                  # one broken source never hides the others
                err = (err + '; ' if err else '') + '%s failed (%s)' % (f.__name__.strip('_'), str(e)[:100])
        items.sort(key=lambda x: (NOTIFY_ORDER.get(x['kind'], 9), x.get('when') or ''))
        with _notify_lock:
            allst = notify_load()
            old = allst.get(creds[0]) or {}
            ids = {x['id'] for x in items}
            st['seen'] = {k: v for k, v in (old.get('seen') or {}).items() if k in ids}     # read marks of the items still in the list
            allst[creds[0]] = st
            try:
                notify_save(allst)
            except OSError:
                pass
        payload = {'user': creds[0], 'name': me.get('name', ''), 'items': items, 'error': err, 'at': now, 'shared': bool(S.creds)}
        _notify_cache[creds] = (time.time(), payload)
    with _notify_lock:
        seen = (notify_load().get(creds[0]) or {}).get('seen') or {}
    items = [dict(x, read=x['id'] in seen) for x in payload['items']]
    return dict(payload, items=items, unread=sum(1 for x in items if not x['read']))


def notify_seen(creds, req):
    """POST /api/notify/seen {ids: [...]} or {all: true}: mark items read (per login)."""
    hit = _notify_cache.get(creds)
    cur = {x['id'] for x in (hit[1]['items'] if hit else [])}
    ids = cur if req.get('all') else {str(i)[:300] for i in (req.get('ids') or [])[:500]}
    now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    with _notify_lock:
        allst = notify_load()
        st = allst.setdefault(creds[0], {})
        seen = st.setdefault('seen', {})
        for i in ids:
            if req.get('unread'):
                seen.pop(i, None)
            else:
                seen.setdefault(i, now)
        notify_save(allst)
    return 200, {'ok': True, 'marked': len(ids)}



class Handler(BaseHTTPRequestHandler):
    server_version = 'RedmineDashboard/1.0'

    def log_message(self, fmt, *args):
        sys.stderr.write('[%s] %s\n' % (self.log_date_time_string(), fmt % args))

    # ---- helpers ----
    def _creds(self):
        if S.creds:
            return S.creds
        h = self.headers.get('Authorization', '')
        if h.startswith('Basic '):
            try:
                u, p = base64.b64decode(h[6:]).decode('utf-8').split(':', 1)
                return (u, p)
            except Exception:
                return None
        return None

    def _send(self, code, body=b'', ctype='application/json', extra=None):
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj))

    def _need_auth(self):
        self._send(401, json.dumps({'error': 'login required'}),
                   extra={'WWW-Authenticate': 'Basic realm="Redmine login (your own account)"'})

    # ---- routes ----
    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        creds = self._creds()
        if not creds:
            return self._need_auth()
        if path == '/api/meta':
            return self._meta(creds)
        if path == '/api/live':                  # what was committed through the dashboard since the last run of the summary script
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            return self._json(200, live_get())
        if path == '/api/bom/meta':              # can BOM files be edited here? (the svn command must exist on this machine)
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            return self._json(200, {'svn': bool(svn_bin()), 'user': creds[0]})
        if path == '/api/ip_release/meta':       # the form "Create an IP release ticket" of the BOM page
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            try:
                code, obj = ip_release_meta(creds)
            except Exception as e:
                code, obj = 502, {'error': 'cannot reach Redmine: %s' % e}
            return self._json(code, obj)
        if path in ('/api/ds3/tickets', '/api/ds3/meta'):     # 3DS change page: the ticket links of the 3DS items / the lists of the "Create a ticket" form
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            if path.endswith('tickets'):
                with _ds3_lock:
                    links = list(ds3_load()['links'].values())
                st = ds3_infos([x.get('tid') for x in links if x.get('tid') and x.get('src') != 'none'], creds)      # the status column (+ overdue) and the edit panel data, live
                return self._json(200, {'links': links, 'status': st, 'base': S.base, 'user': creds[0]})
            try:
                code, obj = ds3_meta(creds)
            except Exception as e:
                code, obj = 502, {'error': 'cannot reach Redmine: %s' % e}
            return self._json(code, obj)
        if path == '/api/notify':                # notification center of the main page (bell): overdue / due soon / new assignments, IP approvals, My Tasks
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            if not user_ok(creds):
                return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
            return self._json(200, notify_get(creds, refresh=bool(parse_qs(urlparse(self.path).query).get('refresh'))))
        if path == '/api/ipdev/approvals':       # IP Central Shelf pages: the approval state of every IP version + which ones this person may decide
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            if not user_ok(creds):
                return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
            return self._json(200, ipdev_get(creds))
        if path == '/api/ip_release/members':    # who can be the assignee of a ticket of this project
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            try:
                code, obj = ip_release_members(creds, (parse_qs(urlparse(self.path).query).get('project') or [''])[0])
            except Exception as e:
                code, obj = 502, {'error': 'cannot reach Redmine: %s' % e}
            return self._json(code, obj)
        if path == '/api/classify':      # hierarchies chosen by hand (shared by everyone)
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            if not user_ok(creds):
                return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
            with S.lock:
                tk = load_manual().get('tickets') or {}
            return self._json(200, {'user': creds[0], 'tickets': {t: (v or {}).get('hiers', []) for t, v in tk.items()}})
        if path == '/api/review':        # the review marks (New / Updated / Reviewed) of the logged-in user
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            if not user_ok(creds):
                return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
            with S.lock:
                allr = load_reviews()
            mine = allr.get(creds[0]) or {}
            others = {}                      # what the OTHER people reviewed: ticket id -> [[user, updated_on they saw, when, note]] (everybody sees who reviewed what)
            for u, d in allr.items():
                if u == creds[0]:
                    continue
                for t, v in (d or {}).items():
                    others.setdefault(t, []).append([u, (v or {}).get('upd', ''), (v or {}).get('at', ''), str((v or {}).get('note', ''))[:300]])
            return self._json(200, {'user': creds[0], 'reviewed': {t: (v or {}).get('upd', '') for t, v in mine.items()},
                                    'info': {t: {'note': (v or {}).get('note', ''), 'at': (v or {}).get('at', '')} for t, v in mine.items()},
                                    'others': others})
        if path == '/api/views':         # the saved filters of the logged-in user for one page
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            if not user_ok(creds):
                return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
            page = (parse_qs(urlparse(self.path).query).get('page') or [''])[0]
            with S.lock:
                mine = (load_views().get(creds[0]) or {}).get(page) or {}
            return self._json(200, {'user': creds[0], 'views': mine})
        if path.startswith('/api/jira/'):
            return self._jira_get(path, creds)
        if path in ('/api/chip/master', '/api/chip/status', '/api/chip/bugs', '/api/chip/clock'):      # Chip_Explorer.html: the master module list workbook, the status of the IPs and the bug counts per hierarchy, all written by the summary script
            fn = {'master': 'master_mod_list.xlsx', 'status': 'chip_status.json', 'bugs': 'chip_bugs.json', 'clock': 'clock_spec.xlsm'}[path.rsplit('/', 1)[1]]
            full = os.path.join(S.root, fn)
            try:
                with open(full, 'rb') as fh:
                    body = fh.read()
            except OSError:
                return self._json(404, {'error': '%s not found: run the summary script with --master_mod_list_url (and --bom_sum for the status, --clock_spec for the clock spec)' % fn})
            return self._send(200, body, ctype='application/octet-stream' if fn.endswith(('xlsx', 'xlsm')) else 'application/json')
        if path in ('/api/tasks', '/api/plans', '/api/ips', '/api/ticketinfo'):          # My_Task / Release_Plan / Overview pages
            return self._tasks_get(path, creds)
        if path.startswith('/api/watchers/'):      # current watchers of a Redmine ticket
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            try:
                iid = int(path.rsplit('/', 1)[1])
                r = redmine('GET', '/issues/%d.json?include=watchers' % iid, creds)
            except Exception as e:
                return self._json(502, {'error': 'cannot reach Redmine: %s' % e})
            if r.status_code != 200:
                return self._json(r.status_code, {'error': 'Redmine answered HTTP %s' % r.status_code})
            ws = r.json().get('issue', {}).get('watchers', [])
            return self._json(200, {'watchers': [{'id': w.get('id'), 'name': w.get('name', '')} for w in ws]})
        if path.startswith('/api/editmeta/'):          # current values + choices for the 'More fields' editor of one ticket
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            try:
                code, obj = redmine_editmeta(int(path.rsplit('/', 1)[1]), creds)
            except ValueError:
                code, obj = 400, {'error': 'bad ticket id'}
            except Exception as e:
                code, obj = 502, {'error': 'cannot reach Redmine: %s' % e}
            return self._json(code, obj)
        if path.startswith('/api/issue/'):
            if self.headers.get('X-Requested-By') != 'dashboard':
                return self._json(403, {'error': 'missing X-Requested-By header'})
            try:
                iid = int(path.rsplit('/', 1)[1])
            except ValueError:
                return self._json(400, {'error': 'bad ticket id'})
            try:
                code, obj = issue_details(iid, creds)
            except Exception as e:
                code, obj = 502, {'error': 'cannot reach Redmine: %s' % e}
            return self._json(code, obj)
        if path == '/':
            return self._send(302, b'', extra={'Location': '/Summary.html'})
        if path == '/__ntc.js':                   # the notification bell added to every page (from the code folder, not the data folder)
            try:
                with open(NTC_JS, 'rb') as f:
                    return self._send(200, f.read(), ctype='application/javascript; charset=utf-8')
            except OSError:
                return self._send(404, b'', ctype='application/javascript')
        return self._static(path)

    def _meta(self, creds):
        try:
            r = redmine('GET', '/users/current.json', creds)
        except Exception as e:
            return self._json(502, {'error': 'cannot reach Redmine: %s' % e})
        if r.status_code == 401:
            return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
        if r.status_code != 200:
            return self._json(502, {'error': 'Redmine answered HTTP %s' % r.status_code})
        me = r.json().get('user', {})
        self._json(200, {
            'user': me.get('login', ''),
            'statuses': load_json('redmine_status_data.json'),
            'priorities': load_json('redmine_priority_data.json'),
            'trackers': load_json('redmine_tracker_data.json'),
            'users': load_json('redmine_user_data.json'),
            'emails': load_json('redmine_email_data.json'),
            'cf_values': get_custom_field_values(creds),
        })

    def _tasks_get(self, path, creds):
        """GET /api/tasks (my tasks + the allowed values) | /api/ips (IPs of the master module list) | /api/ticketinfo?ids=123,ABC-4"""
        if self.headers.get('X-Requested-By') != 'dashboard':
            return self._json(403, {'error': 'missing X-Requested-By header'})
        if not user_ok(creds):
            return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
        if path == '/api/tasks':
            with S.lock:
                mine = (load_tasks().get('users') or {}).get(creds[0]) or {}
            tasks = sorted((mine.get('tasks') or {}).values(), key=lambda t: t.get('id', ''))
            return self._json(200, {'user': creds[0], 'tasks': tasks, 'enums': TASK_ENUMS, 'types': list(TASK_PREFIX),
                                    'base_redmine_url': S.base, 'jira_url': S.jira_url})
        if path == '/api/plans':
            with S.lock:
                mine = (load_tasks().get('users') or {}).get(creds[0]) or {}
            plans = sorted((mine.get('plans') or {}).values(), key=lambda p: p.get('id', ''))
            return self._json(200, {'user': creds[0], 'plans': plans, 'enums': plan_enums(),
                                    'base_redmine_url': S.base, 'jira_url': S.jira_url})
        if path == '/api/ips':
            ips = load_json('master_ip_list.json')
            if not ips.get('modules'):
                return self._json(200, {'modules': [], 'generated': '', 'note': 'master_ip_list.json not found: run the summary script with --master_mod_list_url'})
            return self._json(200, ips)
        q = parse_qs(urlparse(self.path).query)
        ids = [i.strip() for i in (q.get('ids') or [''])[0].split(',') if i.strip()][:40]
        try:
            site = jira_site((q.get('site') or [''])[0])
        except ValueError as e:
            return self._json(400, {'error': str(e)})
        ok = [i for i in ids if i.isdigit() or JIRA_KEY_RE.match(i)]
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=6) as ex:
            infos = list(ex.map(lambda i: ticket_info(i, creds, site), ok))
        return self._json(200, {'tickets': dict(zip(ok, infos))})

    def _post_tasks(self, creds):
        """POST /api/tasks {action: add|update|delete, task: {...}, id}: change the task list of the logged-in user."""
        if not user_ok(creds):
            return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            req = json.loads(self.rfile.read(length) or b'{}')
            action = req.get('action')
            body = req.get('task') or {}
            tid = str(req.get('id') or body.get('id') or '')
        except Exception as e:
            return self._json(400, {'error': 'bad request: %s' % e})
        now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
        try:
            with S.lock:
                data = load_tasks()
                mine = data.setdefault('users', {}).setdefault(creds[0], {'seq': {}, 'tasks': {}})
                tasks = mine.setdefault('tasks', {})
                if action == 'add':
                    ttype = str(body.get('type') or '')
                    if ttype not in TASK_PREFIX:
                        raise ValueError('type must be one of: %s' % ', '.join(TASK_PREFIX))
                    if len(tasks) >= MAX_TASKS:
                        raise ValueError('too many tasks (max %d)' % MAX_TASKS)
                    t = clean_task(body, ttype)
                    pre = TASK_PREFIX[ttype]
                    n = int(mine.setdefault('seq', {}).get(pre, 0)) + 1
                    while '%s-%03d' % (pre, n) in tasks:
                        n += 1
                    mine['seq'][pre] = n
                    t['id'] = '%s-%03d' % (pre, n)
                    t['created'] = t['updated'] = now
                    tasks[t['id']] = t
                    result = t
                elif action == 'update':
                    old = tasks.get(tid)
                    if old is None:
                        raise ValueError('task %s not found' % tid)
                    ttype = str(body.get('type') or old['type'])
                    if ttype not in TASK_PREFIX:
                        raise ValueError('type must be one of: %s' % ', '.join(TASK_PREFIX))
                    t = clean_task(body, ttype)
                    if ttype != old['type']:                   # another type -> another ID prefix: the task gets a new ID
                        pre = TASK_PREFIX[ttype]
                        n = int(mine.setdefault('seq', {}).get(pre, 0)) + 1
                        while '%s-%03d' % (pre, n) in tasks:
                            n += 1
                        mine['seq'][pre] = n
                        tasks.pop(tid, None)
                        t['previous_id'] = tid
                        tid = '%s-%03d' % (pre, n)
                    t['id'], t['created'], t['updated'] = tid, old.get('created', now), now
                    tasks[tid] = t
                    result = t
                elif action == 'delete':
                    if tasks.pop(tid, None) is None:
                        raise ValueError('task %s not found' % tid)
                    result = {'id': tid}
                else:
                    raise ValueError('action must be add, update or delete')
                save_tasks(data)
        except ValueError as e:
            return self._json(400, {'error': str(e)})
        sys.stderr.write('task %s %s by %s\n' % (action, result.get('id'), creds[0]))
        return self._json(200, {'ok': True, 'task': result})

    def _post_plans(self, creds):
        """POST /api/plans {action: add|add_many|update|delete, plan: {...}, plans: [...], id}: release plan entries of the logged-in user
        (one entry = one IP + one milestone: owner, start, ETA (target), actual, status, progress, exit criteria, linked tickets)."""
        if not user_ok(creds):
            return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            req = json.loads(self.rfile.read(length) or b'{}')
            action = req.get('action')
            pid = str(req.get('id') or '')
        except Exception as e:
            return self._json(400, {'error': 'bad request: %s' % e})
        now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
        try:
            with S.lock:
                data = load_tasks()
                mine = data.setdefault('users', {}).setdefault(creds[0], {'seq': {}, 'tasks': {}})
                plans = mine.setdefault('plans', {})

                def new_id():
                    n = int(mine.setdefault('seq', {}).get('RP', 0)) + 1
                    while 'RP-%03d' % n in plans:
                        n += 1
                    mine['seq']['RP'] = n
                    return 'RP-%03d' % n

                if action in ('add', 'add_many'):
                    items = [req.get('plan') or {}] if action == 'add' else list(req.get('plans') or [])[:1000]
                    if len(plans) + len(items) > MAX_PLANS:
                        raise ValueError('too many release plan entries (max %d)' % MAX_PLANS)
                    out = []
                    for it in items:
                        p = clean_plan(it)
                        register_milestone(p['milestone'])
                        p['id'] = new_id()
                        p['created'] = p['updated'] = now
                        plans[p['id']] = p
                        out.append(p)
                    result = out[0] if action == 'add' else {'count': len(out), 'plans': out}
                elif action == 'update':
                    old = plans.get(pid)
                    if old is None:
                        raise ValueError('release plan entry %s not found' % pid)
                    p = clean_plan(req.get('plan') or {})
                    register_milestone(p['milestone'])
                    p['id'], p['created'], p['updated'] = pid, old.get('created', now), now
                    plans[pid] = p
                    result = p
                elif action == 'add_milestone':
                    name = clean_milestone(req.get('name'))
                    register_milestone(name)
                    result = {'name': name, 'milestones': milestone_list()}
                elif action == 'delete':
                    ids = [pid] if pid else [str(i) for i in (req.get('ids') or [])]
                    gone = [i for i in ids if plans.pop(i, None) is not None]
                    if not gone:
                        raise ValueError('release plan entry %s not found' % (pid or ids))
                    result = {'id': pid, 'ids': gone}
                else:
                    raise ValueError('action must be add, add_many, update or delete')
                save_tasks(data)
        except ValueError as e:
            return self._json(400, {'error': str(e)})
        sys.stderr.write('plan %s %s by %s\n' % (action, result.get('id') or result.get('count'), creds[0]))
        return self._json(200, {'ok': True, 'plan': result})

    def _jira_get(self, path, creds):
        """GET /api/jira/meta | /api/jira/issue/<KEY> | /api/jira/transitions/<KEY>"""
        if self.headers.get('X-Requested-By') != 'dashboard':
            return self._json(403, {'error': 'missing X-Requested-By header'})
        if not S.jira_urls:
            return self._json(404, {'error': 'Jira is not configured (start the server with --jira_url)'})
        try:
            site = jira_site((parse_qs(urlparse(self.path).query).get('site') or [''])[0])   # ?site=<Jira url> of the ticket
            if path == '/api/jira/meta':
                c = jira_client_for(creds, site)
                me = c.myself()
                return self._json(200, {'user': me.get('displayName') or me.get('name') or creds[0], 'site': site,
                                        'priorities': [p.get('name') for p in c.priorities()], 'cloud': c.is_cloud()})
            key = path.rsplit('/', 1)[1]
            if not JIRA_KEY_RE.match(key):
                return self._json(400, {'error': 'bad Jira key'})
            if path.startswith('/api/jira/issue/'):
                return self._json(200, jira_details(key, creds, site))
            if path.startswith('/api/jira/editmeta/'):
                return self._json(200, {'fields': jira_client_for(creds, site).editmeta(key)})
            if path.startswith('/api/jira/transitions/'):
                return self._json(200, {'transitions': jira_transitions(key, creds, site)})
            return self._json(404, {'error': 'not found'})
        except Exception as e:
            return self._json(502, {'error': str(e)})

    def _post_jira_update(self, creds):
        if not S.jira_urls:
            return self._json(404, {'error': 'Jira is not configured (start the server with --jira_url)'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            req = json.loads(self.rfile.read(length) or b'{}')
            keys = [str(k) for k in req.get('ids', [])]
            ch = req.get('changes') or {}
            site = jira_site(str(req.get('site') or ''))
        except Exception as e:
            return self._json(400, {'error': 'bad request: %s' % e})
        if not keys or len(keys) > MAX_IDS or not all(JIRA_KEY_RE.match(k) for k in keys):
            return self._json(400, {'error': 'give 1..%d Jira keys like ABC-123' % MAX_IDS})
        attach = [str(a) for a in ch.get('attach', [])]
        if not any(ch.get(k) for k in ('transition', 'transition_name', 'priority', 'assignee', 'comment', 'fields')) \
                and 'due_date' not in ch and not attach:
            return self._json(400, {'error': 'nothing to update'})
        try:
            files = take_staged(attach, creds[0])
        except ValueError as e:
            return self._json(400, {'error': str(e)})
        results = jira_update(keys, ch, creds, files, site, expected=str(req.get('expected_upd') or ''), force=bool(req.get('force')))
        if not any(x.get('conflict') for x in results):
            drop_staged(attach, creds[0])
        return self._json(200, {'results': results})

    def _post_classify(self, creds):
        """POST /api/classify {ids: [...], hiers: [...]}: set the hierarchies of tickets by hand ([] = back to automatic)."""
        if not user_ok(creds):
            return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            req = json.loads(self.rfile.read(length) or b'{}')
            ids = []
            for t in req.get('ids', []):
                t = str(t)
                if not (t.isdigit() or JIRA_KEY_RE.match(t)):
                    raise ValueError('bad ticket id %r' % t)
                ids.append(t)
            hiers = []
            for h in req.get('hiers', []):
                h = re.sub(r'[^A-Z0-9_]+', '_', str(h).upper()).strip('_')
                if h and h != 'UNKNOWN' and h not in hiers:
                    hiers.append(h)
        except Exception as e:
            return self._json(400, {'error': 'bad request: %s' % e})
        if not ids or len(ids) > 5000:
            return self._json(400, {'error': 'give 1..5000 ticket ids'})
        now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        with S.lock:
            data = load_manual()
            tk = data.setdefault('tickets', {})
            for t in ids:
                if hiers:
                    tk[t] = {'hiers': hiers, 'by': creds[0], 'at': now}
                else:
                    tk.pop(t, None)
            save_manual(data)
        sys.stderr.write('classify by %s: %d ticket(s) -> %s\n' % (creds[0], len(ids), hiers or 'automatic'))
        return self._json(200, {'ok': True, 'count': len(ids), 'hiers': hiers})

    def _stage(self, creds):
        """POST /api/stage?filename=x with the raw file as body: keep it in memory until an update attaches it."""
        name = os.path.basename((parse_qs(urlparse(self.path).query).get('filename') or ['file'])[0]) or 'file'
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_UPLOAD:
            return self._json(413, {'error': 'the file must be between 1 byte and %d MB' % (MAX_UPLOAD // 1048576)})
        data = self.rfile.read(length)
        now = time.time()
        with S.lock:
            for k in [k for k, v in S.staged.items() if now - v['ts'] > 3600]:
                S.staged.pop(k, None)                  # forget files that were never attached
            if sum(len(v['data']) for v in S.staged.values()) + len(data) > 4 * MAX_UPLOAD:
                return self._json(507, {'error': 'too many files waiting on the server: save or retry later'})
            sid = uuid.uuid4().hex
            S.staged[sid] = {'user': creds[0], 'name': name, 'data': data, 'ts': now,
                             'type': self.headers.get('Content-Type') or 'application/octet-stream'}
        return self._json(200, {'id': sid, 'name': name, 'size': len(data)})

    def _post_review(self, creds):
        """POST /api/review {action: mark|unmark, items: [{id, upd}]}: update the marks of the logged-in user."""
        if not user_ok(creds):
            return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            req = json.loads(self.rfile.read(length) or b'{}')
            action = req.get('action')
            items = []
            for it in req.get('items', []):
                tid = str(it['id'])
                if not (tid.isdigit() or JIRA_KEY_RE.match(tid)):      # Redmine id (123) or Jira key (ABC-123)
                    raise ValueError('bad ticket id %r' % tid)
                note = it.get('note')                 # None = keep the existing note
                items.append((tid, str(it.get('upd', '')), None if note is None else str(note)[:2000]))
        except Exception as e:
            return self._json(400, {'error': 'bad request: %s' % e})
        if action not in ('mark', 'unmark', 'note') or not items or len(items) > 5000:
            return self._json(400, {'error': 'action must be mark/unmark/note with 1..5000 items'})
        now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        with S.lock:
            data = load_reviews()
            mine = data.setdefault(creds[0], {})
            for tid, upd, note in items:
                if action == 'mark':          # reviewed now; the note (if given) replaces the old one
                    old = mine.get(tid) or {}
                    mine[tid] = {'upd': upd, 'at': now, 'note': old.get('note', '') if note is None else note}
                elif action == 'note':        # only edit the note of a ticket that already has a mark
                    if tid in mine:
                        mine[tid]['note'] = note or ''
                else:
                    mine.pop(tid, None)
            save_reviews(data)
        sys.stderr.write('review %s by %s: %d ticket(s)\n' % (action, creds[0], len(items)))
        return self._json(200, {'ok': True, 'count': len(items)})

    def do_POST(self):
        post_path = urlparse(self.path).path
        if post_path not in ('/api/update', '/api/review', '/api/jira/update', '/api/stage', '/api/classify', '/api/tasks', '/api/plans', '/api/journal', '/api/rm', '/api/views', '/api/jrm', '/api/jira/login', '/api/ip_release', '/api/bom/read', '/api/bom/commit', '/api/checklist', '/api/ds3/ticket', '/api/ipdev/approval', '/api/notify/seen'):
            return self._json(404, {'error': 'not found'})
        creds = self._creds()
        if not creds:
            return self._need_auth()
        # CSRF protection: a custom header cannot be sent cross-origin without a preflight, which we never grant
        if self.headers.get('X-Requested-By') != 'dashboard':
            return self._json(403, {'error': 'missing X-Requested-By header'})
        origin = self.headers.get('Origin')
        if origin and urlparse(origin).netloc != self.headers.get('Host'):
            return self._json(403, {'error': 'cross-origin request refused'})
        if post_path == '/api/review':
            return self._post_review(creds)
        if post_path == '/api/checklist':            # tick / untick one checklist item of a ticket (hierarchy leads confirm their release)
            try:
                length = int(self.headers.get('Content-Length', '0'))
                req = json.loads(self.rfile.read(length) or b'{}')
                code, res = checklist_set(req, creds)
            except (KeyError, ValueError, TypeError) as e:
                return self._json(400, {'error': 'bad request: %s' % e})
            except Exception as e:
                return self._json(502, {'error': str(e)[:300]})
            sys.stderr.write('checklist item %s of #%s set to %s by %s: %s\n' % (req.get('item'), req.get('id'), req.get('done'), creds[0], code))
            return self._json(code, res)
        if post_path in ('/api/bom/read', '/api/bom/commit'):    # edit a BOM file in SVN as the logged-in person (the svn command on this machine)
            try:
                length = int(self.headers.get('Content-Length', '0'))
                req = json.loads(self.rfile.read(length) or b'{}')
                code, res = (bom_read if post_path.endswith('read') else bom_commit)(req, creds)
            except (KeyError, ValueError, TypeError) as e:
                return self._json(400, {'error': 'bad request: %s' % e})
            except Exception as e:
                return self._json(502, {'error': str(e)[:300]})
            if post_path.endswith('commit'):
                sys.stderr.write('BOM commit by %s: %s -> %s %s\n' % (creds[0], res.get('url', req.get('url', '')), code, res.get('rev') or res.get('error', '')))
            return self._json(code, res)
        if post_path == '/api/ip_release':           # create an IP release ticket (as the logged-in person) from the BOM page
            try:
                length = int(self.headers.get('Content-Length', '0'))
                req = json.loads(self.rfile.read(length) or b'{}')
                code, res = ip_release_create(req, creds)
            except (KeyError, ValueError, TypeError) as e:
                return self._json(400, {'error': 'bad request: %s' % e})
            except Exception as e:
                return self._json(502, {'error': str(e)[:300]})
            sys.stderr.write('ip release ticket by %s: %s\n' % (creds[0], {k: v for k, v in res.items() if k != 'subject'}))
            return self._json(code, res)
        if post_path == '/api/notify/seen':           # notification center of the main page: mark items read / unread (per login)
            if not user_ok(creds):
                return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                code, res = notify_seen(creds, json.loads(self.rfile.read(length) or b'{}'))
            except (KeyError, ValueError, TypeError) as e:
                return self._json(400, {'error': 'bad request: %s' % e})
            return self._json(code, res)
        if post_path == '/api/ipdev/approval':        # IP Central Shelf: request / approve / reject / withdraw / revoke the approval of an exact IP version
            try:
                length = int(self.headers.get('Content-Length', '0'))
                req = json.loads(self.rfile.read(length) or b'{}')
                code, res = ipdev_action(req, creds)
                _notify_cache.clear()           # the bells of the requester / approver show it at once
            except (KeyError, ValueError, TypeError) as e:
                return self._json(400, {'error': 'bad request: %s' % e})
            except Exception as e:
                return self._json(502, {'error': str(e)[:300]})
            sys.stderr.write('IP approval %s of %s by %s: %s %s\n' % (req.get('action'), req.get('key'), creds[0], code, res.get('error', '')))
            return self._json(code, res)
        if post_path == '/api/ds3/ticket':            # 3DS change page: create / link / unlink the ticket of a 3DS item, or add a change to it as a note
            try:
                length = int(self.headers.get('Content-Length', '0'))
                req = json.loads(self.rfile.read(length) or b'{}')
                code, res = ds3_action(req, creds)
            except (KeyError, ValueError, TypeError) as e:
                return self._json(400, {'error': 'bad request: %s' % e})
            except Exception as e:
                return self._json(502, {'error': str(e)[:300]})
            sys.stderr.write('3DS ticket %s by %s: item %s|%s -> %s %s\n' % (req.get('action'), creds[0], req.get('oid'), req.get('id'), code,
                                                                          (res.get('link') or {}).get('tid') or res.get('removed') or res.get('error', '')))
            return self._json(code, res)
        if post_path == '/api/jira/login':       # a person types the login of a Jira site once; kept in the server memory only (never on disk, never logged)
            if not S.jira_urls:
                return self._json(404, {'error': 'Jira is not configured (start the server with --jira_url)'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                req = json.loads(self.rfile.read(length) or b'{}')
                site = jira_site(str(req.get('site') or ''))
                mode = 'token' if req.get('mode') == 'token' else 'password'
                secret, user = str(req.get('secret') or ''), str(req.get('user') or '').strip()
                if not secret or (mode == 'password' and not user):
                    raise ValueError('the user name and the password (or a personal access token) are required')
            except (ValueError, TypeError) as e:
                return self._json(400, {'error': str(e)})
            try:
                from jira_client import JiraClient
                c = JiraClient(site, token=secret, user=user) if mode == 'token' else JiraClient(site, user=user, password=secret)
                me = c.myself()                   # Jira must accept it before it is kept
            except Exception as e:
                return self._json(401, {'error': 'Jira refused this login: ' + str(e)[:250]})
            with S.lock:
                S.jira_logins[(creds[0], site.lower())] = {'token': secret, 'user': user} if mode == 'token' else {'user': user, 'password': secret}
            sys.stderr.write('Jira login of %s accepted on %s (%s)\n' % (creds[0], site, mode))
            return self._json(200, {'ok': True, 'name': me.get('displayName') or me.get('name') or user})
        if post_path == '/api/jrm':
            if not S.jira_urls:
                return self._json(404, {'error': 'Jira is not configured (start the server with --jira_url)'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                req = json.loads(self.rfile.read(length) or b'{}')
                code, res = jira_rm_action(req, creds, jira_site(str(req.get('site') or '')))
            except (KeyError, ValueError, TypeError) as e:
                return self._json(400, {'error': 'bad request: %s' % e})
            except Exception as e:
                return self._json(502, {'error': str(e)[:300]})
            sys.stderr.write('jira rm %s %s by %s: %s\n' % (req.get('action'), req.get('key', ''), creds[0], res))
            return self._json(code, res)
        if post_path == '/api/views':
            if not user_ok(creds):
                return self._need_auth() if not S.creds else self._json(401, {'error': 'Redmine rejected the configured account'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                req = json.loads(self.rfile.read(length) or b'{}')
                mine = views_action(creds[0], req)
            except (ValueError, TypeError, KeyError) as e:
                return self._json(400, {'error': str(e)})
            return self._json(200, {'views': mine})
        if post_path == '/api/rm':
            try:
                length = int(self.headers.get('Content-Length', '0'))
                req = json.loads(self.rfile.read(length) or b'{}')
                code, res = rm_action(req, creds)
            except (KeyError, ValueError, TypeError) as e:
                return self._json(400, {'error': 'bad request: %s' % e})
            except Exception as e:
                return self._json(502, {'error': str(e)[:200]})
            sys.stderr.write('rm %s by %s: %s\n' % (req.get('action'), creds[0], res))
            return self._json(code, res)
        if post_path == '/api/journal':
            try:
                length = int(self.headers.get('Content-Length', '0'))
                req = json.loads(self.rfile.read(length) or b'{}')
                iid, jid, notes = int(req['issue_id']), int(req['id']), str(req.get('notes', ''))
                priv = req.get('private_notes')
            except Exception as e:
                return self._json(400, {'error': 'bad request: %s' % e})
            exp = req.get('expected_notes')
            code, res = edit_journal(iid, jid, notes, None if priv is None else bool(priv), creds,
                                     None if exp is None else str(exp), bool(req.get('force')))
            sys.stderr.write('journal #%d of ticket #%d by %s: %s\n' % (jid, iid, creds[0], res))
            return self._json(code, res)
        if post_path == '/api/jira/update':
            return self._post_jira_update(creds)
        if post_path == '/api/stage':
            return self._stage(creds)
        if post_path == '/api/classify':
            return self._post_classify(creds)
        if post_path == '/api/tasks':
            _notify_cache.pop(creds, None)          # the bell re-reads My Tasks
            return self._post_tasks(creds)
        if post_path == '/api/plans':
            return self._post_plans(creds)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            req = json.loads(self.rfile.read(length) or b'{}')
            ids = [int(i) for i in req.get('ids', [])]
            changes = req.get('changes') or {}
            issue = build_issue(changes)
            w_add = [int(x) for x in changes.get('watchers_add', [])]       # user ids to add as watchers
            w_rem = [int(x) for x in changes.get('watchers_remove', [])]    # user ids to remove from the watchers
            attach = [str(a) for a in changes.get('attach', [])]            # staged files to attach to every ticket
            expected = str(req.get('expected_upd') or '')                   # updated_on the panel loaded: a newer one = someone else edited
            force = bool(req.get('force'))
        except Exception as e:
            return self._json(400, {'error': 'bad request: %s' % e})
        if not ids or not (issue or w_add or w_rem or attach):
            return self._json(400, {'error': 'nothing to update'})
        try:
            files = take_staged(attach, creds[0])
        except ValueError as e:
            return self._json(400, {'error': str(e)})
        if len(ids) > MAX_IDS:
            return self._json(400, {'error': 'too many tickets (max %d)' % MAX_IDS})
        results = []
        for i in ids:
            try:
                errs = []
                payload = dict(issue)
                if expected and not force and len(ids) == 1 and any(k not in ('notes', 'private_notes') for k in issue):
                    cf = redmine_changed_since(i, expected, creds)      # fields / texts would overwrite what somebody else saved
                    if cf:
                        results.append({'id': i, 'ok': False, 'conflict': cf,
                                        'error': 'changed by %s at %s since you opened it' % (cf['by'], cf['at'])})
                        sys.stderr.write('update #%d by %s: conflict %s\n' % (i, creds[0], cf))
                        continue
                if files:       # every ticket needs its own upload token
                    payload['uploads'] = [{'token': redmine_upload(f, creds), 'filename': f['name'], 'content_type': f['type']}
                                          for f in files]
                if payload:
                    r = redmine('PUT', '/issues/%d.json' % i, creds, json={'issue': payload})
                    if r.status_code not in (200, 204):
                        try:
                            errs.append('; '.join(r.json().get('errors', [])) or ('HTTP %s' % r.status_code))
                        except Exception:
                            errs.append('HTTP %s' % r.status_code)
                for uid in w_add:        # POST /issues/<id>/watchers.json
                    r = redmine('POST', '/issues/%d/watchers.json' % i, creds, json={'user_id': uid})
                    if r.status_code not in (200, 201, 204):
                        errs.append('add watcher %d: HTTP %s' % (uid, r.status_code))
                for uid in w_rem:        # DELETE /issues/<id>/watchers/<user id>.json (404 = already not watching)
                    r = redmine('DELETE', '/issues/%d/watchers/%d.json' % (i, uid), creds)
                    if r.status_code not in (200, 204, 404):
                        errs.append('remove watcher %d: HTTP %s' % (uid, r.status_code))
                res = {'id': i, 'ok': True} if not errs else {'id': i, 'ok': False, 'error': '; '.join(errs)}
                if not errs:
                    live_note_ticket(i, creds[0])
                if not errs:        # the new updated_on: the page keeps the Review mark of an edited ticket in step with it
                    try:
                        rr = redmine('GET', '/issues/%d.json' % i, creds)
                        if rr.status_code == 200:
                            now_iss = rr.json().get('issue', {})
                            res['upd'] = now_iss.get('updated_on', '')
                            bad = not_applied(now_iss, payload)
                            if bad:          # Redmine said OK but the ticket still has the old value: do not tell the page that it changed
                                res = {'id': i, 'ok': False, 'upd': res['upd'],
                                       'error': 'Redmine accepted the save but did NOT change: %s. Usually the field is read-only for your role in the workflow of this '
                                                'ticket (Administration > Workflow > Fields permissions) or the value is not allowed (an assignee must be a member of the '
                                                'project with a role that can be assigned tickets)' % ', '.join(bad)}
                    except Exception:
                        pass
                results.append(res)
            except Exception as e:
                results.append({'id': i, 'ok': False, 'error': str(e)})
            sys.stderr.write('update #%d by %s: %s\n' % (i, creds[0], results[-1]))
        if not any(x.get('conflict') for x in results):      # on a conflict the staged files stay for the 'save anyway' retry
            drop_staged(attach, creds[0])
        self._json(200, {'results': results})

    def _static(self, path):
        rel = path.lstrip('/')
        full = os.path.realpath(os.path.join(S.root, rel))
        root = os.path.realpath(S.root)
        ext = os.path.splitext(full)[1].lower()
        inside = full == root or full.startswith(root + os.sep)
        hidden = any(part.startswith('.') for part in rel.split('/') if part)
        if not inside or hidden or ext not in ALLOWED_EXT or not os.path.isfile(full):
            return self._send(404, b'Not found', ctype='text/plain')
        try:
            st = os.stat(full)
        except OSError:
            return self._send(404, b'Not found', ctype='text/plain')
        # Big generated pages: ETag + 304 (an unchanged page is not sent again) and gzip (HTML shrinks about 10 times; compressed once per file version)
        etag = '"%x-%x%s"' % (st.st_mtime_ns, st.st_size, ETAG_SFX)
        base_hdr = {'ETag': etag, 'Cache-Control': 'no-cache', 'Vary': 'Accept-Encoding',
                    'Last-Modified': email.utils.formatdate(st.st_mtime, usegmt=True)}
        if self.headers.get('If-None-Match') == etag:
            self.send_response(304)
            for k, v in base_hdr.items():
                self.send_header(k, v)
            self.end_headers()
            return
        gz = ext in COMPRESS_EXT and st.st_size > 1400 and 'gzip' in (self.headers.get('Accept-Encoding') or '').lower()
        try:
            if gz:
                body = gz_body(full, etag)
            else:
                body = page_bytes(full)
        except OSError:                 # the file was replaced by a new generation while it was read: the browser retries
            return self._send(503, b'The page is being regenerated, reload in a few seconds', ctype='text/plain', extra={'Retry-After': '3'})
        self.send_response(200)
        self.send_header('Content-Type', MIME[ext])
        self.send_header('Content-Length', str(len(body)))
        if gz:
            self.send_header('Content-Encoding', 'gzip')
        for k, v in base_hdr.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)


def main():
    ap = argparse.ArgumentParser(description='Helper server for the interactive Redmine dashboard')
    ap.add_argument('--base_redmine_url', default='http://masl002.eda.renesas.com')
    ap.add_argument('--username', default='')
    ap.add_argument('--password', default='')
    ap.add_argument('--per_user', action='store_true', help='each browser user logs in with their own Redmine account')
    ap.add_argument('--host', default='127.0.0.1', help='127.0.0.1 = this PC only; 0.0.0.0 = reachable by others')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--jira_url', action='append', default=[],
                    help='base URL of Jira (enables Jira details + editing in the dashboard); repeat it for several Jira sites '
                         '(the first one is the default; a shared --jira_token belongs to the first one)')
    ap.add_argument('--jira_cred', action='append', default=[],
                    help='login of ONE Jira site, repeatable: "<jira url>=<user>:<password>" or "<jira url>=token:<token>" '
                         '(that site is then edited as this account for everybody; other sites use each person login)')
    ap.add_argument('--jira_cred_file', default='', help='text file with one --jira_cred value per line (# = comment)')
    ap.add_argument('--jira_user', default='', help='Jira user (default: the browser login); with --jira_token = e-mail of a Cloud API token')
    ap.add_argument('--jira_token', default='', help='Jira personal access token (Server/DC) or API token (Cloud). One shared token = every Jira edit is made as its owner; leave empty to use each person login')
    ap.add_argument('--ip_release_project', default='', help='default project (identifier or id) of the form "Create an IP release ticket" of the BOM page')
    ap.add_argument('--ip_release_tracker', default='', help='default tracker id of that form')
    ap.add_argument('--ds3_ticket_project', default='', help='default project (identifier or id) of the "Create a ticket" form of the 3DS change page (default: --ip_release_project)')
    ap.add_argument('--ds3_ticket_tracker', default='', help='default tracker id of that form (default: --ip_release_tracker)')
    ap.add_argument('--dir', default='.', help='folder containing Summary.html, output/ and templates/ (default: current)')
    a = ap.parse_args()

    S.base = a.base_redmine_url.rstrip('/')
    S.ip_project, S.ip_tracker = a.ip_release_project.strip(), a.ip_release_tracker.strip()
    S.ds3_project, S.ds3_tracker = a.ds3_ticket_project.strip(), a.ds3_ticket_tracker.strip()
    S.root = a.dir
    S.jira_urls = [u.strip().rstrip('/') for item in a.jira_url for u in re.split(r'[;,\s]+', item) if u.strip()]
    S.jira_url = S.jira_urls[0] if S.jira_urls else ''
    try:
        from jira_client import parse_jira_creds
        S.jira_creds = parse_jira_creds(a.jira_cred, a.jira_cred_file)
    except Exception as e:
        sys.exit('ERROR: %s' % e)
    S.jira_user = a.jira_user
    S.jira_token = a.jira_token or os.environ.get('JIRA_TOKEN', '')
    if not a.per_user:
        user = a.username or input('Redmine username: ')
        pw = a.password or getpass.getpass('Redmine password: ')
        S.creds = (user, pw)
        if a.host != '127.0.0.1':
            print('WARNING: fixed-account mode on a non-local address: everyone who can reach this port edits as %s. '
                  'Use --per_user instead.' % user)
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    threading.Thread(target=prewarm_loop, args=(S.root,), daemon=True).start()       # gzip every page once in the background
    if a.host == '0.0.0.0':
        import socket
        shown = socket.getfqdn() or socket.gethostname()
        ip = ''
        try:      # the address this host uses to reach the network (no data is sent)
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(('10.255.255.255', 1))
            ip = s.getsockname()[0]
            s.close()
        except Exception:
            pass
        if ip:
            print('Open from your PC:  http://%s:%d/   <-- IP address, works when the host name does not resolve' % (ip, a.port))
        print('Or by name:         http://%s:%d/   (Ctrl+C to stop)' % (shown, a.port))
    else:
        print('Dashboard: http://%s:%d/   (Ctrl+C to stop)' % ('localhost' if a.host == '127.0.0.1' else a.host, a.port))
    sys.stdout.flush()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
