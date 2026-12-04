# -*- coding: utf-8 -*-
"""Record an unsubscribe that arrived as a reply ("unsubscribe", "remove me", "stop") instead of through the link.

  python scripts/desk_unsub.py someone@firm.com [another@firm.com ...]

Writes the same marker the unsubscribe link writes ({email, context:'unsub'} in the `leads` table), which every
sending lane of the project honours. An address that already has the marker is left alone. Sends nothing.
"""
import json, os, re, sys, urllib.parse, urllib.request

sys.stdout.reconfigure(encoding='utf-8')
e = open(os.path.join(os.path.expanduser('~'), 'Downloads', 'scopebit', '.env.local'), encoding='utf-8').read()
URL = re.search(r'^SUPABASE_URL="?([^"\r\n]+)"?', e, re.M).group(1).strip().rstrip('/')
KEY = re.search(r'^SUPABASE_SERVICE_ROLE_KEY="?([^"\r\n]+)"?', e, re.M).group(1).strip()
H = {'apikey': KEY, 'Authorization': 'Bearer ' + KEY, 'Content-Type': 'application/json', 'Prefer': 'return=minimal'}
for addr in [a.strip().lower() for a in sys.argv[1:] if '@' in a]:
    q = URL + '/rest/v1/leads?select=email&context=eq.unsub&email=eq.' + urllib.parse.quote(addr)
    have = json.loads(urllib.request.urlopen(urllib.request.Request(q, headers=H), timeout=30).read())
    if have:
        print('already unsubscribed:', addr); continue
    req = urllib.request.Request(URL + '/rest/v1/leads', data=json.dumps({'email': addr, 'context': 'unsub', 'source_page': 'reply to hello@'}).encode(), headers=H, method='POST')
    urllib.request.urlopen(req, timeout=30).read()
    print('unsubscribed:', addr)
