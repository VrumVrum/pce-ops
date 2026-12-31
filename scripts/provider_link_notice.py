# -*- coding: utf-8 -*-
"""One-time notice to every listed provider about the link rule of 2026-12-02: the link from a profile
to the provider's site is nofollow unless the provider's own site links to projectcostestimator.com.

Sends a small batch per run so the notice fits inside the Resend daily quota next to the daily lanes;
stops at the first refused send; never writes to the same listing twice (data/provider-link-notice.json).
Skips providers whose site already links to us (the `sys:provlinks` map) and addresses that unsubscribed.

  python provider_link_notice.py [--dry] [--max N]      default N = 15
"""
import datetime, io, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, 'data', 'provider-link-notice.json')
# This script sends when it is run with no arguments, so an argument it does not know stops it.
# On 31 Dec 2026 it was started with "--help" to read its usage and it mailed 15 listings instead.
_unknown = [a for a in sys.argv[1:] if a.startswith('-') and a not in ('--dry', '--max')]
if _unknown:
    sys.exit('unknown option ' + ' '.join(_unknown) + '. Usage: python provider_link_notice.py [--dry] [--max N]. Nothing was sent.')
DRY = '--dry' in sys.argv
MAX = int(sys.argv[sys.argv.index('--max') + 1]) if '--max' in sys.argv else 15
# The notice describes a change ("until today the link was a normal link"). That is only true for listings
# that existed before the rule; a listing approved from this day on reads the rule in its approval email.
RULE_DATE = '2026-12-02'
env = open('C:/Users/Flo/Downloads/scopebit/.env.vercel', encoding='utf-8').read()


def var(name):
    m = re.search(r'^' + name + r'="?([^"\r\n]+)"?', env, re.M)
    return m.group(1).strip() if m else ''


SB, SBKEY, RESEND = var('SUPABASE_URL').rstrip('/'), var('SUPABASE_SERVICE_ROLE_KEY'), var('RESEND_API_KEY')
SENDER = 'Florin Florea (Project Cost Estimator) <hello@projectcostestimator.com>'
SUBJECT = 'A change to your listing on Project Cost Estimator'


def rest(table, params):
    req = urllib.request.Request(SB + '/rest/v1/' + table + '?' + urllib.parse.urlencode(params),
                                 headers={'apikey': SBKEY, 'Authorization': 'Bearer ' + SBKEY})
    return json.loads(urllib.request.urlopen(req, timeout=40).read())


def body_for(p):
    profile = 'https://projectcostestimator.com/agencies/' + p['slug'] if p.get('slug') else 'https://projectcostestimator.com/agencies'
    host = re.sub(r'^https?://(www\.)?', '', p['website'].split('?')[0]).rstrip('/')
    confirm = 'https://projectcostestimator.com/api/providers/backlink?site=' + urllib.parse.quote(p['website'].split('?')[0], safe='')
    return f"""Hello,

This is about the {p['name']} listing on Project Cost Estimator:
{profile}

Until today the link from your profile to {host} was a normal link for every listing. From today it is nofollow by default, and a normal link for providers whose own site links to projectcostestimator.com.

To have the normal link:

1. Add a link to us anywhere on your site: the footer, a partners page, an about page. For example:
<a href="https://projectcostestimator.com/">Listed on Project Cost Estimator</a>
Any normal link to projectcostestimator.com counts; the wording is yours.

2. If the link is on your homepage, that is all: we check every listed site once a day. If it is on another page, confirm it here and your profile link switches at once:
{confirm}

Nothing else about the listing changes. It stays free, your card stays on the results pages that match your platforms and markets, and quote requests keep reaching you by email. If you would rather have the listing removed, reply to this email and it comes down the same day.

Florin Florea
founder, Project Cost Estimator
Project Cost Estimator, Aleea Tudor Neculai 90A, Iasi, Romania
"""


state = json.load(open(STATE, encoding='utf-8')) if os.path.exists(STATE) else {'sent': {}}
providers = rest('providers', {'select': 'id,slug,name,website,contact_email,verified_at', 'active': 'eq.true',
                               'application_status': 'eq.approved', 'order': 'verified_at.asc'})
latest = rest('leads', {'select': 'user_agent', 'context': 'eq.sys:provlinks', 'order': 'created_at.desc', 'limit': '1'})
linking = set(json.loads(latest[0]['user_agent']).keys()) if latest and latest[0].get('user_agent') else set()
unsub = {(r.get('email') or '').strip().lower() for r in rest('leads', {'select': 'email', 'context': 'eq.unsub', 'limit': '5000'})}



def same_inbox_same_site(p):
    return ((p.get('contact_email') or '').strip().lower(),
            re.sub(r'^https?://(www\.)?', '', (p.get('website') or '').split('?')[0]).rstrip('/').lower())


# A provider listed twice with the same address and the same site gets the notice once.
told = {same_inbox_same_site(p) for p in providers if p['id'] in state['sent']}
todo = []
for p in providers:
    if (p.get('verified_at') or '') >= RULE_DATE:
        continue
    if (p['id'] in state['sent'] or p['id'] in linking or '@' not in (p.get('contact_email') or '')
            or (p.get('contact_email') or '').strip().lower() in unsub or same_inbox_same_site(p) in told):
        continue
    told.add(same_inbox_same_site(p)); todo.append(p)
print(f"listed: {len(providers)} | already told: {len(state['sent'])} | site links to us: {len(linking)} | to tell: {len(todo)} | this run: {min(MAX, len(todo))}")

sent = 0
for p in todo[:MAX]:
    text = body_for(p)
    if DRY:
        print('WOULD SEND to listing:', p['name'])
        if sent == 0:
            print('-' * 60); print(text); print('-' * 60)
        sent += 1
        continue
    payload = {'from': SENDER, 'to': [p['contact_email'].strip()], 'reply_to': 'hello@projectcostestimator.com', 'subject': SUBJECT,
               'text': text, 'tags': [{'name': 'campaign', 'value': 'provider-link-rule'}]}
    # A notice to agencies already listed on the site (they applied themselves): product mail, so it goes
    # through the one mail helper (Brevo since 31 Dec 2026; see pce_mail.py).
    import pce_mail
    try:
        res = pce_mail.send(payload, user_agent='pce-outreach/1.0')
    except RuntimeError as e:  # refused or network trouble: try again on the next run
        print('send failed, stopping this run:', str(e)[:200]); break
    state['sent'][p['id']] = {'name': p['name'], 'at': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'resend_id': res.get('id')}
    with io.open(STATE, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    sent += 1
    print('sent:', p['name'])
    time.sleep(1.2)
print(f"done: {sent} {'would be ' if DRY else ''}sent, {max(0, len(todo) - sent)} left")
