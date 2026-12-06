# -*- coding: utf-8 -*-
"""Export the sponsor send list for the Vercel cron and keep the two sides in step.
  python scripts/sponsor_export.py            write scopebit/src/data/sponsor-prospects.json, seed markers
  python scripts/sponsor_export.py --no-seed  only write the JSON

Since 12 Nov 2026 the daily sponsor offers are sent by /api/sponsors/offers/run on Vercel, not by this PC.
That route reads src/data/sponsor-prospects.json (bundled at deploy) and keeps its state as marker rows in the
Supabase `leads` table (context 'sponsor-offer'). This script:
  1. writes the JSON from data/sponsor-prospects.csv: every row with an address, in file order (highest partner
     tiers first), fields name, email, market, topic, page_slug, partner_status;
  2. seeds a marker for every company this PC already wrote to (csv `sent` set) that has none, so the cron
     never writes to them again;
  3. pulls the markers back into the csv (`sent` = the marker's date) so the reply desk, which reads the csv,
     knows who was written to by the cron.
After a run that changes the JSON, the site must be deployed for the cron to see the new companies.
"""
import csv, io, json, os, re, sys, urllib.request
sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, '..', 'data') + os.sep
LIST = D + 'sponsor-prospects.csv'
REPO = r'C:\Users\Flo\Downloads\scopebit'
OUT = os.path.join(REPO, 'src', 'data', 'sponsor-prospects.json')


GENERIC = re.compile(r'(?i)\b(web ?developer|web ?designer|freelanc\w*|marketing expert|expert in|specialist in|agency for|services for|we (help|build|create))\b')


def clean_name(name, website):
    """The name a mail can open with ("Hi <name> team,"). Directories carry emojis, taglines and one-line
    descriptions in the name field; when what is left is not a name, the site's own domain label is used."""
    n = ''.join(ch if (ch.isalnum() or ch.isspace() or ch in "&.,'’+/()@!-|–—:") else ' ' for ch in (name or ''))
    n = re.split(r'\s+[|–—:]\s+|\s+-\s+|\s*[|]\s*', n.strip())[0]
    n = ' '.join(n.split()).strip(' .,-!')
    # a street address in the name field ("93 George St, Edinburgh") is not a name either
    if len(n) < 2 or len(n) > 45 or len(n.split()) > 5 or GENERIC.search(n) or re.match(r'^\d+\s', n):
        host = re.sub(r'^https?://(www\.)?', '', (website or '').lower()).split('/')[0]
        label = host.split('.')[0] if host else ''
        n = ' '.join(w.capitalize() for w in label.replace('_', '-').split('-') if w) or n
    return n


def supa():
    e = open(os.path.join(REPO, '.env.local'), encoding='utf-8').read()
    url = re.search(r'^SUPABASE_URL="?([^"\r\n]+)"?', e, re.M).group(1).strip().rstrip('/')
    key = re.search(r'^SUPABASE_SERVICE_ROLE_KEY="?([^"\r\n]+)"?', e, re.M).group(1).strip()
    return url, key


def markers():
    url, key = supa()
    out = {}
    start = 0
    while True:
        req = urllib.request.Request(url + '/rest/v1/leads?select=email,context,created_at&context=in.(sponsor-offer,sponsor-skip)&order=created_at.asc',
                                     headers={'apikey': key, 'Authorization': 'Bearer ' + key, 'Range-Unit': 'items', 'Range': f'{start}-{start + 999}'})
        with urllib.request.urlopen(req, timeout=30) as r:
            rows = json.loads(r.read())
        for x in rows:
            out[(x.get('email') or '').strip().lower()] = (x.get('context'), (x.get('created_at') or '')[:10])
        if len(rows) < 1000:
            break
        start += 1000
    return out


def seed(rows_to_seed):
    url, key = supa()
    payload = [{'email': r['email'].strip().lower(), 'context': 'sponsor-offer', 'source_page': r['page_slug'], 'platform': r['topic'], 'market': r['market'],
                'config_token': json.dumps({'name': r['name'], 'sent_from': 'pc', 'sent': r['sent']})} for r in rows_to_seed]
    if not payload:
        return 0
    req = urllib.request.Request(url + '/rest/v1/leads', data=json.dumps(payload).encode(),
                                 headers={'apikey': key, 'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'Prefer': 'return=minimal'}, method='POST')
    urllib.request.urlopen(req, timeout=30).read()
    return len(payload)


# Which companies not yet written to go into the send list (5 Dec 2026). The offers of 4 Dec ended at 6.2% bounces
# against the mail service's 4% limit, and the mailbox check stopped working the same night (port 25 closed from this
# connection). What the day's 21,365 results say, by the provider of the domain (sponsor_mx.py):
#   mailbox confirmed by the check: 2.6%   |  not confirmed: Microsoft 3.1%, Google 4.3% (3.0% in western Europe, 5.4% in
#   the US), own and small hosts 5-11%, no MX 12.6%, Zoho 58.9%
# Those "not confirmed" figures flatter the providers: on 4 Dec the check had already taken the dead mailboxes out
# before anything was sent. Tried for real on 5 Dec, 150 unconfirmed addresses on Microsoft 365 and on Google outside
# the US and the UK bounced at 6.7%, and 300 with no selection at all at 6.0%. Without the mailbox check no group
# stays under the limit.
# So the default: only a company whose mailbox the check confirmed goes into the send list. Everything else waits in
# the csv (nothing is marked, nothing is lost) until its mailbox can be confirmed.
#   --providers         also unconfirmed addresses on Microsoft 365, or on Google outside the US and the UK (about 6-7%)
#   --hold-worst-only   hold only Zoho, GoDaddy and domains without an MX record (about 6% and more)
#   --no-hold           hold nothing
#   --unconfirmed a,b   also unconfirmed addresses whose provider is one of these (sponsor_mx.py classes). 6 Dec 2026,
#                       owner: "Cel putin 4 mii pe zi trimise". Of the 3,672 unconfirmed addresses in stock, 3,109 are
#                       mail servers that do not answer this PC at all (59 of 60 timed out again over IPv4 with a 25 s
#                       wait), so they cannot be confirmed from here. They go out provider by provider, best first, and
#                       sponsor_extra.py stops the run when a step bounces above 5% or the day passes 4%.
HOLD_PROVIDERS = set(sys.argv[sys.argv.index('--hold-providers') + 1].split(',')) if '--hold-providers' in sys.argv else {'zoho'}
ALSO_UNCONFIRMED = set(sys.argv[sys.argv.index('--unconfirmed') + 1].split(',')) if '--unconfirmed' in sys.argv else set()
SAFE_ANY_MARKET = {'microsoft'}
SAFE_MARKETS = {'google': {'western_europe', 'australia', 'other', 'ireland', 'eastern_europe'}}
WORST = {'zoho', 'godaddy', 'no_mx'}


def may_send(r, verdicts, mx, mode):
    """-> (True, '') or (False, why it is held)."""
    e = r['email'].strip().lower()
    if mode == 'none':
        return True, ''
    c = mx.get(e.split('@')[-1], 'not looked up')
    if (verdicts.get(e) or {}).get('v') == 'ok':
        # --hold-providers a,b : a confirmed mailbox still waits when its provider is named here. 5 Dec 2026: of 300
        # confirmed addresses, the 217 on Google Workspace bounced at 6.0% (hard bounce, no reason given) and the 83
        # elsewhere not at all; on 4 Dec confirmed Google addresses had bounced at 3.3%, Microsoft at 1.5%. Zoho
        # accepts the recipient and then rejects the message as content it does not allow.
        return (c not in HOLD_PROVIDERS), c + ' (confirmed, provider held)'
    if (verdicts.get(e) or {}).get('v') == 'dead':
        return False, c + ' (mailbox does not exist)'
    if c in ALSO_UNCONFIRMED:
        return True, ''
    if mode == 'confirmed':
        return False, c
    if mode == 'worst':
        return (c not in WORST), c
    if c in SAFE_ANY_MARKET or r.get('market') in SAFE_MARKETS.get(c, ()):
        return True, ''
    return False, c + ('' if c != 'google' else ' (US, UK, south Asia)')


def main():
    import collections
    import sponsor_mx
    rows = list(csv.DictReader(open(LIST, encoding='utf-8', newline='')))
    fields = list(rows[0].keys())
    mode = 'none' if '--no-hold' in sys.argv else 'worst' if '--hold-worst-only' in sys.argv else 'safe' if '--providers' in sys.argv else 'confirmed'
    verdicts = json.load(open(D + 'sponsor-verify.json', encoding='utf-8')) if os.path.exists(D + 'sponsor-verify.json') else {}
    mx = {} if mode == 'none' else sponsor_mx.ensure({r['email'].strip().lower().split('@')[-1] for r in rows if r.get('email') and not r.get('sent')})
    out, held, waiting = [], collections.Counter(), 0
    for r in rows:
        if not r.get('email'):
            continue
        if not r.get('sent'):
            ok, why = may_send(r, verdicts, mx, mode)
            if not ok:
                held[why] += 1
                continue
            waiting += 1
        out.append({'name': clean_name(r['name'], r.get('website', '')), 'email': r['email'].strip(), 'market': r['market'], 'topic': r['topic'],
                    'page_slug': r['page_slug'], 'partner_status': r.get('partner_status', '')})
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with io.open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(out, f, ensure_ascii=False, indent=0)
    print(f'json: {len(out)} companies with an address -> {OUT}')
    print(f'not written to yet and in the list: {waiting} | held back, mailbox not confirmed ({sum(held.values())}): {dict(held.most_common())}')
    if '--no-seed' in sys.argv:
        return
    have = markers()
    need = [r for r in rows if r.get('email') and r.get('sent') and r['email'].strip().lower() not in have]
    print('markers in Supabase:', len(have), '| seeded for companies this PC wrote to:', seed(need))
    have = markers()
    changed = 0
    for r in rows:
        m = have.get((r.get('email') or '').strip().lower())
        if m and m[0] == 'sponsor-offer' and not r.get('sent'):
            r['sent'] = m[1]; changed += 1
    if changed:
        with io.open(LIST + '.tmp', 'w', encoding='utf-8', newline='') as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore'); w.writeheader(); w.writerows(rows)
        os.replace(LIST + '.tmp', LIST)
    print('csv rows marked sent from the cron markers:', changed)


if __name__ == '__main__':
    main()
