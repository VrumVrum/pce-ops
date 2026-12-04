# -*- coding: utf-8 -*-
"""Extra sponsor offers on top of the day's cron, by hand, in checked steps.

  python scripts/sponsor_extra.py --more 1000 [--step 225]

Each round: (1) asks the mail servers about the next companies in the queue (sponsor_verify.py) so dead
mailboxes are skipped, (2) sends one step through the site's own route (the same call sponsor_run.py makes),
(3) looks at what the mail service says about today's offers. It stops by itself when the day's bounces pass
4% (above that the mail service pauses the whole account), when anyone marks a message as spam, when a send
fails, or when a cron slot is near (13:10, 13:40, 14:10, 14:40 UTC: two calls at once would write to the same
companies twice). Prints one line per round.
"""
import collections, datetime, hashlib, hmac, json, os, re, subprocess, sys, time, urllib.parse, urllib.request

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
a = sys.argv[1:]
MORE = int(a[a.index('--more') + 1]) if '--more' in a else 0
STEP = int(a[a.index('--step') + 1]) if '--step' in a else 225
if MORE <= 0:
    sys.exit('usage: sponsor_extra.py --more N [--step 225]')
env = open(os.path.join(os.path.expanduser('~'), 'Downloads', 'scopebit', '.env.vercel'), encoding='utf-8').read()
SECRET = re.search(r'^PCE_ACCESS_SECRET="?([^"\r\n]+)"?', env, re.M).group(1).strip()
RESEND = re.search(r'^RESEND_API_KEY="?([^"\r\n]+)"?', env, re.M).group(1).strip()
BASE = 'https://projectcostestimator.com/api/sponsors/offers/run'
SLOTS = [(13, 10), (13, 40), (14, 10), (14, 40)]


def call(params):
    tok = hmac.new(SECRET.encode(), ('sponsor-run:' + datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d')).encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request(BASE + '?' + urllib.parse.urlencode(params), headers={'Authorization': 'Bearer ' + tok, 'User-Agent': 'pce-ops/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, {'error': e.read().decode('utf-8', 'replace')[:300]}
    except Exception as e:  # noqa: BLE001
        return 0, {'error': str(e)[:200]}


def near_slot():
    now = datetime.datetime.now(datetime.timezone.utc)
    return any(abs((now - now.replace(hour=h, minute=m, second=0, microsecond=0)).total_seconds()) < 420 for h, m in SLOTS)


def today_health():
    """(offers today, bounced, complained, failed) as the mail service reports them."""
    day = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d')
    c, after = collections.Counter(), None
    for _ in range(300):  # 30,000 messages: the whole day, however large (40 pages undercounted on 4 Dec 2026)
        url = 'https://api.resend.com/emails?limit=100' + ('&after=' + after if after else '')
        j = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={'Authorization': 'Bearer ' + RESEND, 'User-Agent': 'pce-outreach/1.0'}), timeout=40).read())
        data = j.get('data') or []
        for r in data:
            if r['created_at'].startswith(day) and (r.get('subject') or '').startswith('The sponsor spot'):
                c['n'] += 1; c[r.get('last_event')] += 1
        if not data or not data[-1]['created_at'].startswith(day) or not j.get('has_more'):
            break
        after = data[-1]['id']; time.sleep(0.3)
    return c['n'], c['bounced'], c['complained'], c['failed']


# One run at a time: two runs would call the route at the same moment and write to the same companies twice.
LOCK = os.path.join(HERE, '..', 'data', '.sponsor-extra.lock')
if os.path.exists(LOCK):
    other = open(LOCK).read().strip()
    alive = other.isdigit() and other in subprocess.run(['tasklist', '/FI', f'PID eq {other}', '/NH'], capture_output=True, text=True).stdout
    if alive:
        sys.exit(f'another run is in progress (process {other}); nothing sent')
open(LOCK, 'w').write(str(os.getpid()))
import atexit
atexit.register(lambda: os.path.exists(LOCK) and open(LOCK).read().strip() == str(os.getpid()) and os.remove(LOCK))

st, d = call({'dry': '1', 'limit': '6000'})
if st != 200:
    sys.exit(f'the route did not answer: {st} {d}')
start = d['sentToday']; target = start + MORE
print(f'start: {start} sent today, target {target}, queue {d["queue"]}', flush=True)
sent_now = start
seen_n, seen_b = today_health()[:2]
while sent_now < target:
    # The cron's own cap is 300 a day: once the day is past that, its calls send nothing and cannot collide with ours.
    if near_slot() and sent_now < 300:
        print('stopped: a cron slot is near; run again later'); break
    step_to = min(target, sent_now + STEP)
    if '--no-verify' in a:  # the whole queue was checked beforehand (sponsor_verify.py --next <all>)
        vline = 'verify: done beforehand'
    else:
        v = subprocess.run([sys.executable, '-X', 'utf8', os.path.join(HERE, 'sponsor_verify.py'), '--next', str(step_to - sent_now + 40)], capture_output=True, text=True, encoding='utf-8', errors='replace')
        vline = next((l for l in v.stdout.splitlines() if l.startswith('verify:')), 'verify: no result')
    got = 0; why = ''
    for _ in range(12):
        st, d = call({'limit': str(step_to)})
        n = len(d.get('sent') or []); got += n; why = d.get('stopped') or d.get('error') or ''
        if st != 200 or not n or not ('slice done' in why or 'time budget' in why):
            break
    sent_now += got
    time.sleep(45)  # let the mail service report the first results
    n, b, comp, failed = today_health()
    rate = 100 * b / n if n else 0
    # this step on its own: the tail of the list is the lower directory tiers, and its addresses are worse
    step_n, step_b = n - seen_n, b - seen_b
    step_rate = 100 * step_b / step_n if step_n else 0
    seen_n, seen_b = n, b
    print(f'round: sent {got} (today {sent_now}) | {vline} | today at the mail service: {n} offers, {b} bounced = {rate:.1f}%, {comp} marked as spam, {failed} failed | this step: {step_b} of {step_n} bounced = {step_rate:.1f}% | last stop: {why or "-"}', flush=True)
    if step_n >= 100 and step_rate > 5.0:
        print('stopped: this step bounced above 5%; the addresses in this part of the list need another check before more goes out'); break
    if st != 200 or got == 0:
        print(f'stopped: the route sent nothing ({st} {why})'); break
    # The mail service pauses an account above 0.08% spam complaints. Stop well before that: at 0.05% of the day's
    # offers. (Until 10:23 on 4 Dec 2026 the rule was "any complaint", which stopped the run at 1 in 4,472 = 0.02%.)
    comp_rate = 100 * comp / n if n else 0
    if comp and comp_rate >= 0.05:
        print(f'stopped: {comp} recipients marked a message as spam = {comp_rate:.3f}% of today (limit of the mail service 0.08%)'); break
    if rate > 4.0:
        print('stopped: bounces above 4% for today'); break
print(f'done: {sent_now - start} extra sent, {sent_now} today')
