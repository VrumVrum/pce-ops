# -*- coding: utf-8 -*-
"""One door for mail sent from this PC (desk replies, invoices, receipts).

Until 31 Dec 2026 every script posted to Resend on its own. Resend suspended the account on
11 Dec 2026 and the desk could not answer anyone for three weeks. send() takes the payload the
scripts always built (Resend's shape: from, to, bcc, reply_to, subject, text, html, headers,
attachments) and sends it through Brevo when BREVO_API_KEY is present in scopebit/.env.local,
scopebit/.env.vercel or ~/.secrets/brevo.env. Without that key it posts to Resend as before.

Replies and product mail only. Cold mail (sponsor offers, link requests) is never routed here:
it is what got the first account suspended.
"""
import json
import os
import re
import urllib.error
import urllib.request

RESEND_URL = 'https://api.resend.com/emails'
BREVO_URL = 'https://api.brevo.com/v3/smtp/email'
HOME = os.path.expanduser('~')
ENV_FILES = (
    os.path.join(HOME, 'Downloads', 'scopebit', '.env.local'),
    os.path.join(HOME, 'Downloads', 'scopebit', '.env.vercel'),
    os.path.join(HOME, '.secrets', 'brevo.env'),
)


def env_key(name):
    """First non-empty value of NAME in the environment or the env files; '' when absent."""
    if os.environ.get(name):
        return os.environ[name].strip()
    pat = re.compile('^' + re.escape(name) + '="?([^"\r\n]+)"?', re.M)
    for p in ENV_FILES:
        try:
            with open(p, encoding='utf-8') as f:
                m = pat.search(f.read())
        except OSError:
            continue
        if m and m.group(1).strip():
            return m.group(1).strip()
    return ''


def provider():
    return 'brevo' if env_key('BREVO_API_KEY') else 'resend'


def _addr(value):
    """'Name <a@b.c>' or 'a@b.c' -> {'email': ..., 'name': ...}; None when there is no address."""
    if not isinstance(value, str):
        return None
    s = value.strip()
    m = re.match(r'^(.*)<([^<>\s]+@[^<>\s]+)>$', s)
    if m:
        name = m.group(1).strip().strip('"')
        return {'email': m.group(2), 'name': name} if name else {'email': m.group(2)}
    return {'email': s} if '@' in s else None


def _addrs(value):
    items = value if isinstance(value, (list, tuple)) else ([] if value is None else [value])
    return [a for a in (_addr(v) for v in items) if a]


# Brevo's free plan sends every <a href> through its click-tracking domain and that cannot be switched off
# (seen 31 Dec 2026 on the first test). A link whose visible text is the address itself would then show one
# address and open another, which mail programs flag as a scam. Such links go out as plain text instead;
# the reader's mail program makes them clickable by itself.
BARE_LINK = re.compile(r'<a\s+href="(https?://[^"]+)"[^>]*>\s*\1\s*</a>', re.I)


def to_brevo(p):
    """Resend's /emails payload -> Brevo's /v3/smtp/email payload."""
    out = {'sender': _addr(p.get('from')) or {'email': 'hello@projectcostestimator.com', 'name': 'Project Cost Estimator'},
           'to': _addrs(p.get('to')), 'subject': p.get('subject') or ''}
    if p.get('html'):
        out['htmlContent'] = BARE_LINK.sub(r'\1', p['html'])
    if p.get('text'):
        out['textContent'] = p['text']
    for src, dst in (('cc', 'cc'), ('bcc', 'bcc')):
        lst = _addrs(p.get(src))
        if lst:
            out[dst] = lst
    reply = _addrs(p.get('reply_to') or p.get('replyTo'))
    if reply:
        out['replyTo'] = reply[0]
    headers = {k: v for k, v in (p.get('headers') or {}).items() if isinstance(v, str) and v}
    if headers:
        out['headers'] = headers
    att = []
    for a in p.get('attachments') or []:
        if a.get('content'):
            att.append({'name': a.get('filename') or 'attachment', 'content': a['content']})
        elif a.get('path'):
            att.append({'name': a['filename'], 'url': a['path']} if a.get('filename') else {'url': a['path']})
    if att:
        out['attachment'] = att
    tags = [t.get('value') or t.get('name') for t in (p.get('tags') or []) if isinstance(t, dict) and (t.get('value') or t.get('name'))]
    if tags:
        out['tags'] = tags
    return out


def send(payload, timeout=30, user_agent='pce-desk/1.0'):
    """Send one message. Returns {'id': <provider message id>, 'provider': ...}; raises RuntimeError with the provider's answer."""
    brevo = env_key('BREVO_API_KEY')
    if brevo:
        body = to_brevo(payload)
        if not body['to']:
            raise RuntimeError('no recipient')
        req = urllib.request.Request(BREVO_URL, data=json.dumps(body).encode('utf-8'), method='POST',
                                     headers={'api-key': brevo, 'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': user_agent})
        id_field, name = 'messageId', 'brevo'
    else:
        req = urllib.request.Request(RESEND_URL, data=json.dumps(payload).encode('utf-8'), method='POST',
                                     headers={'Authorization': 'Bearer ' + env_key('RESEND_API_KEY'), 'Content-Type': 'application/json', 'User-Agent': user_agent})
        id_field, name = 'id', 'resend'
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            res = json.loads(r.read().decode('utf-8') or '{}')
    except urllib.error.HTTPError as ex:
        raise RuntimeError('%s HTTP %s %s' % (name, ex.code, ex.read().decode('utf-8', 'replace')[:300]))
    except Exception as ex:
        raise RuntimeError('%s %s' % (name, ex))
    return {'id': res.get(id_field), 'provider': name}
