#!/usr/bin/env python3
"""
Minimal Jira REST client shared by run_python_redmine_summarize_subtickets.py (reading) and
redmine_dashboard_server.py (reading details + editing). Works with Jira Server / Data Center and Jira Cloud.

Authentication (first match wins):
  token + user : basic auth with e-mail + API token          (Jira Cloud)
  token        : 'Authorization: Bearer <token>'             (Server / Data Center personal access token)
  user         : basic auth with user + password             (Server / Data Center, password login allowed)

Cloud vs Server is detected from /rest/api/2/serverInfo (deploymentType), falling back to the host name.
"""
import re
import requests


class JiraError(Exception):
    pass


class JiraClient:
    def __init__(self, base_url, token='', user='', password=''):
        self.base = (base_url or '').rstrip('/')
        self.s = requests.Session()
        self.s.verify = False
        self.s.headers['Accept'] = 'application/json'
        if token and user:
            self.s.auth = (user, token)
        elif token:
            self.s.headers['Authorization'] = 'Bearer ' + token
        elif user:
            self.s.auth = (user, password)
        self.cloud = None
        try:
            requests.packages.urllib3.disable_warnings()
        except Exception:
            pass

    def _req(self, method, path, **kw):
        r = self.s.request(method, self.base + path, timeout=60, **kw)
        if r.status_code >= 400:
            msg = ''
            try:
                j = r.json()
                msg = '; '.join(list(j.get('errorMessages', [])) + [str(v) for v in (j.get('errors') or {}).values()])
            except Exception:
                msg = (r.text or '')[:200]
            if r.status_code in (401, 403):      # Jira says why it refused the login in these headers / this text
                why = ' | '.join('%s: %s' % (h, r.headers[h]) for h in
                                 ('X-Seraph-LoginReason', 'X-Authentication-Denied-Reason', 'WWW-Authenticate') if h in r.headers)
                msg = (msg + ' ' + why).strip() + ((' | ' + (r.text or '')[:150].strip().replace('\n', ' ')) if not msg else '')
            raise JiraError('Jira HTTP %s on %s %s' % (r.status_code, path, msg))
        if not r.content:
            return {}
        try:
            return r.json()
        except ValueError:
            raise JiraError('Jira returned a non-JSON answer for %s (login page or wrong URL?)' % path)

    def is_cloud(self):
        if self.cloud is None:
            try:
                self.cloud = (self._req('GET', '/rest/api/2/serverInfo').get('deploymentType') == 'Cloud')
            except Exception:
                self.cloud = '.atlassian.net' in self.base
        return self.cloud

    # ---- reading ----
    def search(self, jql, fields, limit=2000, expand=''):
        """Issues matching a JQL query (all pages, at most `limit`). With expand='names' the display names of the
        fields (customfield_10123 -> 'Device Version') are collected in self.names."""
        out = []
        flds = ','.join(fields)
        self.total = None
        if not hasattr(self, 'names'):
            self.names = {}
        if self.is_cloud():          # the old /search endpoint is gone on Cloud: token based paging
            token = None
            while len(out) < limit:
                params = {'jql': jql, 'fields': flds, 'maxResults': 100}
                if expand:
                    params['expand'] = expand
                if token:
                    params['nextPageToken'] = token
                d = self._req('GET', '/rest/api/2/search/jql', params=params)
                self.names.update(d.get('names') or {})
                self.total = d.get('total', self.total)
                out += d.get('issues', [])
                token = d.get('nextPageToken')
                if not token or not d.get('issues'):
                    break
        else:
            start = 0
            while len(out) < limit:
                params = {'jql': jql, 'fields': flds, 'startAt': start, 'maxResults': 100}
                if expand:
                    params['expand'] = expand
                d = self._req('GET', '/rest/api/2/search', params=params)
                self.names.update(d.get('names') or {})
                self.total = d.get('total', self.total)
                issues = d.get('issues', [])
                out += issues
                start += len(issues)
                if not issues or start >= d.get('total', 0):
                    break
        return out[:limit]

    def issue(self, key, expand='renderedFields,changelog'):
        return self._req('GET', '/rest/api/2/issue/%s' % key, params={'expand': expand})

    def transitions(self, key):
        return self._req('GET', '/rest/api/2/issue/%s/transitions' % key).get('transitions', [])

    def priorities(self):
        return self._req('GET', '/rest/api/2/priority')

    def myself(self):
        return self._req('GET', '/rest/api/2/myself')

    # ---- writing (REST v2 also works on Cloud and takes plain text bodies) ----
    def update_fields(self, key, fields):
        return self._req('PUT', '/rest/api/2/issue/%s' % key, json={'fields': fields})

    def do_transition(self, key, transition_id):
        return self._req('POST', '/rest/api/2/issue/%s/transitions' % key, json={'transition': {'id': str(transition_id)}})

    def comment(self, key, text):
        return self._req('POST', '/rest/api/2/issue/%s/comment' % key, json={'body': text})

    def assign(self, key, who):
        """who: 'me', '' / '-' (unassign), or a user name (Server/DC) / account id (Cloud)."""
        field = 'accountId' if self.is_cloud() else 'name'
        w = (who or '').strip()
        if w.lower() == 'me':
            me = self.myself()
            w = me.get('accountId') if self.is_cloud() else (me.get('name') or me.get('key'))
        payload = {field: (None if w in ('', '-', 'unassigned') else w)}
        return self._req('PUT', '/rest/api/2/issue/%s/assignee' % key, json=payload)


def _abs_urls(html, base):
    """Rendered Jira HTML uses site-relative links / images: make them absolute."""
    return re.sub(r'(src|href)="/(?!/)', lambda m: '%s="%s/' % (m.group(1), base), html or '')


def issue_details(d, base):
    """Description + comments + change history of an issue fetched with expand=renderedFields,changelog,
    in the shape the dashboard side panel uses: {'desc', 'desc_html', 'journals': [...]}."""
    f = d.get('fields') or {}
    rf = d.get('renderedFields') or {}
    journals = []
    comments = (f.get('comment') or {}).get('comments') or []
    rendered = ((rf.get('comment') or {}).get('comments')) or []
    for n, cm in enumerate(comments):
        journals.append({'id': cm.get('id'), 'user': (cm.get('author') or {}).get('displayName', '?'),
                         'date': (cm.get('created') or '')[:16].replace('T', ' '),
                         'notes': cm.get('body') or '',
                         'notes_html': _abs_urls(rendered[n].get('body'), base) if n < len(rendered) else None,
                         'changes': []})
    for h in ((d.get('changelog') or {}).get('histories') or []):
        ch = [{'name': it.get('field', ''), 'old': it.get('fromString') or '', 'new': it.get('toString') or ''}
              for it in (h.get('items') or [])]
        if ch:
            journals.append({'user': (h.get('author') or {}).get('displayName', '?'),
                             'date': (h.get('created') or '')[:16].replace('T', ' '),
                             'notes': '', 'notes_html': None, 'changes': ch})
    journals.sort(key=lambda j: j['date'])
    atts = [{'id': a.get('id'), 'name': a.get('filename', ''), 'size': a.get('size', 0), 'url': a.get('content', ''),
             'by': (a.get('author') or {}).get('displayName', ''), 'date': (a.get('created') or '')[:10]}
            for a in (f.get('attachment') or [])]
    links = []
    for l in (f.get('issuelinks') or []):
        other, label = (l.get('outwardIssue'), (l.get('type') or {}).get('outward')) if l.get('outwardIssue') else \
                       (l.get('inwardIssue'), (l.get('type') or {}).get('inward'))
        if other:
            of = other.get('fields') or {}
            links.append({'id': l.get('id'), 'type': label or '', 'key': other.get('key', ''), 'subject': of.get('summary', ''),
                          'status': (of.get('status') or {}).get('name', '')})
    kids = [{'key': k.get('key', ''), 'subject': (k.get('fields') or {}).get('summary', ''),
             'status': ((k.get('fields') or {}).get('status') or {}).get('name', '')} for k in (f.get('subtasks') or [])]
    wl = [{'id': w.get('id'), 'user': (w.get('author') or {}).get('displayName', ''), 'time': w.get('timeSpent', ''),
           'seconds': w.get('timeSpentSeconds', 0), 'date': (w.get('started') or '')[:10], 'comments': w.get('comment') or ''}
          for w in ((f.get('worklog') or {}).get('worklogs') or [])]
    return {'desc': f.get('description') or '', 'desc_html': _abs_urls(rf.get('description'), base),
            'journals': journals, 'attachments': atts, 'upd': f.get('updated') or '',
            'jlinks': links, 'jsubtasks': kids, 'jworklog': wl, 'project': (f.get('project') or {}).get('key', '')}


def _attach(self, key, filename, data, content_type='application/octet-stream'):
    """Attach a file to an issue (multipart upload; Jira requires the X-Atlassian-Token header)."""
    r = self.s.post(self.base + '/rest/api/2/issue/%s/attachments' % key, files={'file': (filename, data, content_type)},
                    headers={'X-Atlassian-Token': 'no-check'}, timeout=300)
    if r.status_code >= 400:
        raise JiraError('Jira HTTP %s attaching %s to %s: %s' % (r.status_code, filename, key, (r.text or '')[:200]))
    return r.json() if r.content else {}


JiraClient.attach = _attach


# ---- more of what the Redmine side can do: comments, issue links, sub-tasks, worklog, attachments, conflict check ----
def _edit_comment(self, key, cid, text):
    return self._req('PUT', '/rest/api/2/issue/%s/comment/%s' % (key, cid), json={'body': text})


def _delete_comment(self, key, cid):
    return self._req('DELETE', '/rest/api/2/issue/%s/comment/%s' % (key, cid))


def _link_types(self):
    """[{'name', 'outward', 'inward'}]: the kinds of issue link of this Jira."""
    return [{'name': t.get('name', ''), 'outward': t.get('outward', ''), 'inward': t.get('inward', '')}
            for t in (self._req('GET', '/rest/api/2/issueLinkType') or {}).get('issueLinkTypes', [])]


def _add_link(self, key, other, type_name, direction):
    """direction 'outward': key <outward text> other (e.g. key blocks other); 'inward': key <inward text> other."""
    a, b = (key, other) if direction == 'outward' else (other, key)       # a = outward issue, b = inward issue
    return self._req('POST', '/rest/api/2/issueLink', json={'type': {'name': type_name}, 'outwardIssue': {'key': a}, 'inwardIssue': {'key': b}})


def _delete_link(self, link_id):
    return self._req('DELETE', '/rest/api/2/issueLink/%s' % link_id)


def _subtask_types(self):
    return [t.get('name', '') for t in (self._req('GET', '/rest/api/2/issuetype') or []) if t.get('subtask')]


def _add_subtask(self, parent, project, summary, type_name, assignee=''):
    fields = {'project': {'key': project}, 'parent': {'key': parent}, 'summary': summary, 'issuetype': {'name': type_name}}
    d = self._req('POST', '/rest/api/2/issue', json={'fields': fields})
    if assignee:
        self.assign(d.get('key'), assignee)
    return d


def _add_worklog(self, key, seconds, started, comment):
    body = {'timeSpentSeconds': int(seconds), 'comment': comment or ''}
    if started:
        body['started'] = started
    return self._req('POST', '/rest/api/2/issue/%s/worklog' % key, json=body)


def _delete_worklog(self, key, wid):
    return self._req('DELETE', '/rest/api/2/issue/%s/worklog/%s' % (key, wid))


def _delete_attachment(self, att_id):
    return self._req('DELETE', '/rest/api/2/attachment/%s' % att_id)


def _changed_since(self, key, expected):
    """None when the issue was not changed since `expected` (its 'updated' value the page loaded); else {'at', 'by', 'fields'}."""
    d = self._req('GET', '/rest/api/2/issue/%s' % key, params={'fields': 'updated', 'expand': 'changelog'})
    cur = (d.get('fields') or {}).get('updated') or ''
    if not expected or cur == expected:
        return None
    by, names = '', []
    for h in ((d.get('changelog') or {}).get('histories') or []):
        if (h.get('created') or '') > expected:
            by = (h.get('author') or {}).get('displayName', by)
            names += [it.get('field', '') for it in (h.get('items') or [])]
    return {'at': cur[:16].replace('T', ' '), 'by': by or 'someone', 'fields': sorted(set(n for n in names if n))}


JiraClient.edit_comment = _edit_comment
JiraClient.delete_comment = _delete_comment
JiraClient.link_types = _link_types
JiraClient.add_link = _add_link
JiraClient.delete_link = _delete_link
JiraClient.subtask_types = _subtask_types
JiraClient.add_subtask = _add_subtask
JiraClient.add_worklog = _add_worklog
JiraClient.delete_worklog = _delete_worklog
JiraClient.delete_attachment = _delete_attachment
JiraClient.changed_since = _changed_since


def parse_jira_creds(items, path=''):
    """Per-site Jira logins: {site url (lower case, no trailing /): {'user': .., 'password': .., 'token': ..}}.
    Every item (a --jira_cred value, or a line of the --jira_cred_file file, '#' = comment) is
        <jira url>=<user>:<password>        login with user name + password
        <jira url>=token:<access token>     personal access token (Server / Data Center)
    The password may contain any character (only the first ':' separates it from the user)."""
    lines = list(items or [])
    if path:
        with open(path, 'r') as fh:
            lines += [l.strip() for l in fh if l.strip() and not l.lstrip().startswith('#')]
    out = {}
    for item in lines:
        url, sep, rest = str(item).strip().partition('=')
        if not sep or not rest or not re.match(r'^https?://', url.strip(), re.I):
            raise ValueError("bad Jira login (the part before = must be the Jira url starting with http): use <jira url>=<user>:<password> or <jira url>=token:<token>")
        who, sep2, secret = rest.partition(':')
        if not sep2:
            raise ValueError('bad Jira login for %s: use <user>:<password> or token:<token>' % url)
        key = url.strip().rstrip('/').lower()
        out[key] = {'token': secret} if who == 'token' else {'user': who, 'password': secret}
    return out


# fields the dashboard edits with its own controls (or that cannot be edited as plain values)
_EDIT_SKIP = {'priority', 'assignee', 'duedate', 'attachment', 'comment', 'issuelinks', 'timetracking', 'worklog', 'reporter',
              'project', 'issuetype', 'parent', 'security', 'subtasks', 'votes', 'watches', 'progress', 'lastViewed'}


def _editmeta(self, key):
    """The fields of an issue that this login may edit, in a simple form for the dashboard:
    [{'id', 'name', 'kind', 'required', 'allowed': [{'id', 'label'}], 'value'}], kind = text | textarea | number | date |
    select (one of the allowed values) | multi (several allowed values) | labels (comma separated words).
    Summary and description come first."""
    meta = (self._req('GET', '/rest/api/2/issue/%s/editmeta' % key) or {}).get('fields') or {}
    cur = (self._req('GET', '/rest/api/2/issue/%s' % key, params={'fields': '*all'}) or {}).get('fields') or {}
    out = []
    for fid, f in meta.items():
        if fid in _EDIT_SKIP or 'set' not in (f.get('operations') or ['set']):
            continue
        sch = f.get('schema') or {}
        typ, items, custom = sch.get('type'), sch.get('items'), sch.get('custom') or ''
        allowed = [v for v in (f.get('allowedValues') or []) if isinstance(v, dict)]
        if any('children' in v for v in allowed):          # cascading selects are not supported
            continue
        av = [{'id': str(v.get('id') or v.get('value') or v.get('name') or ''), 'label': str(v.get('value') or v.get('name') or '')}
              for v in allowed[:500]]
        v = cur.get(fid)
        if typ == 'string':
            kind = 'textarea' if (fid in ('description', 'environment') or 'textarea' in custom) else 'text'
            val = v if isinstance(v, str) else ''
        elif typ == 'number':
            kind, val = 'number', ('' if v is None else str(v))
        elif typ == 'date':
            kind, val = 'date', (v or '')
        elif typ == 'array' and items == 'string':
            kind, val = 'labels', ', '.join(str(x) for x in (v or []))
        elif typ == 'array' and av:
            kind, val = 'multi', [str(x.get('id') or x.get('value') or x.get('name') or '') for x in (v or []) if isinstance(x, dict)]
        elif av and typ in ('option', 'version', 'component', 'resolution'):
            kind, val = 'select', (str((v or {}).get('id') or '') if isinstance(v, dict) else '')
        else:
            continue
        out.append({'id': fid, 'name': f.get('name') or fid, 'kind': kind, 'required': bool(f.get('required')),
                    'allowed': av, 'value': val})
    first = {'summary': 0, 'description': 1}
    out.sort(key=lambda x: (first.get(x['id'], 2), x['name'].lower()))
    return out


JiraClient.editmeta = _editmeta
