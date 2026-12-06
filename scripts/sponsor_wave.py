# -*- coding: utf-8 -*-
"""Mailbox check -> send list -> publish -> send, in waves, as one process that can be stopped.

  python scripts/sponsor_wave.py [--feed 6000] [--wave 1500] [--workers 6] [--step 300] [--hold-providers a,b]
                                 [--unconfirmed a,b] [--month-cap 47000]

--feed N comes first, once: N new companies from the directory (sortlist_feed.py), then their addresses (the two
searches). Owner, 6 Dec 2026: "Cel putin 4 mii pe zi trimise" - about 6,000 new companies give 2,700 confirmed
mailboxes, so the day's run is: feed, then waves until nobody is left to ask.

Each wave: ask the mail servers about the next companies in the csv that were never asked (sponsor_verify.py
--from-csv), rebuild the send list with the confirmed mailboxes only (sponsor_export.py), commit and push it so the
offers route sees it, wait until the route's queue shows them, then send in checked steps (sponsor_extra.py, which
stops by itself on bounces or spam complaints). Ends when nobody is left to ask, when port 25 is closed, when the
sender's safety rule stops it, or when the stop file exists.

To stop it: create data/.sponsor-wave.stop (looked at before every step) AND end the process by its id. On this PC the
stop tool of a background shell leaves child processes running: on 5 Dec 2026 two "stopped" shell loops went on for
hours, and one of them sent 300 offers. That is why this is a single Python process and not a shell loop.
"""
import datetime, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = os.path.dirname(HERE)
SITE = r'C:\Users\Flo\Downloads\scopebit'
STOP = os.path.join(OPS, 'data', '.sponsor-wave.stop')
LOG = os.path.join(OPS, 'data', 'sponsor-wave.log')
LOCK = os.path.join(OPS, 'data', '.sponsor-wave.lock')
LIST = 'src/data/sponsor-prospects.json'


def log(msg):
    line = f'{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {msg}'
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')
    print(line, flush=True)


def run(args, cwd=OPS, timeout=4 * 3600):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
    return (p.stdout or '') + (p.stderr or '')


def py(script, *args):
    return run([sys.executable, '-X', 'utf8', os.path.join('scripts', script), *args])


def stopped():
    if os.path.exists(STOP):
        log('stop file present: ending')
        return True
    return False


def queue():
    m = re.search(r"'queue': (\d+)", py('sponsor_run.py', '--dry', '--limit', '40000'))
    return int(m.group(1)) if m else -1


def last_line(txt):
    return next((l.strip() for l in reversed(txt.splitlines()) if l.strip()), '')


def feed(n):
    """New companies before the waves. One step at a time: on 5 Dec 2026 two address searches ran at once, the
    name lookups failed under the load and 6,663 sites were recorded as having no address."""
    fetch = str(max(2500, int(n * 1.5)))
    log('feed: ' + last_line(py('sortlist_feed.py', '--daily', str(n)))[:300])
    if stopped(): return
    log('addresses: ' + last_line(py('sponsor_prospects.py', '--max-fetch', fetch, '--workers', '24'))[:400])
    if stopped(): return
    a = last_line(py('sponsor_deep_search.py', '--max', fetch, '--workers', '24'))
    b = last_line(py('sponsor_deep_search.py', '--apply'))
    log(f'addresses, second search: {a[:200]} | {b[:200]}')


def offers_this_month():
    """Sponsor offers since the mail plan's month began (it renews on the 4th), counted from the route's own markers.
    The plan carries 50,000 messages a month; past that the mail service bills each extra thousand, and spending
    money is the owner's decision. -1 when the count cannot be read."""
    import urllib.request
    import sponsor_export
    today = datetime.date.today()
    start = today.replace(day=4) if today.day >= 4 else (today.replace(day=1) - datetime.timedelta(days=1)).replace(day=4)
    try:
        url, key = sponsor_export.supa()
        req = urllib.request.Request(url + f'/rest/v1/leads?select=email&context=eq.sponsor-offer&created_at=gte.{start.isoformat()}',
                                     headers={'apikey': key, 'Authorization': 'Bearer ' + key, 'Prefer': 'count=exact', 'Range-Unit': 'items', 'Range': '0-0'})
        return int(urllib.request.urlopen(req, timeout=30).headers.get('Content-Range', '').split('/')[-1])
    except Exception:
        return -1


def arg(name, default):
    return int(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def main():
    wave, workers, step = arg('--wave', 1500), arg('--workers', 6), arg('--step', 300)
    month_cap = arg('--month-cap', 47000)   # of the plan's 50,000: the rest is for replies, link requests and the product's own mail
    # One run at a time: two would search for addresses, ask mail servers and call the send route at the same moment.
    if os.path.exists(LOCK):
        other = open(LOCK).read().strip()
        if other.isdigit() and other in subprocess.run(['tasklist', '/FI', f'PID eq {other}', '/NH'], capture_output=True, text=True).stdout:
            log(f'another run is in progress (process {other}): nothing done'); return
    open(LOCK, 'w').write(str(os.getpid()))
    import atexit
    atexit.register(lambda: os.path.exists(LOCK) and open(LOCK).read().strip() == str(os.getpid()) and os.remove(LOCK))
    log(f'start: waves of {wave}, {workers} mail servers at a time, sending in steps of {step} (pid {os.getpid()})')
    if arg('--feed', 0) > 0 and not stopped():
        feed(arg('--feed', 0))
    n = 0
    while not stopped():
        n += 1
        v = py('sponsor_verify.py', '--from-csv', '--next', str(wave), '--workers', str(workers))
        vline = ' | '.join(l.strip() for l in v.split('\n') if l.startswith(('in the csv', 'verify:')))
        log(f'wave {n} mailbox check: {vline or v.strip()[-200:]}')
        if 'not possible' in v or 'port 25 closed' in v:
            log('port 25 is closed again: nothing more can be confirmed; ending'); break
        asked = re.search(r'asking (\d+) now', v)
        asked = int(asked.group(1)) if asked else 0
        if stopped(): break
        hold = sys.argv[sys.argv.index('--hold-providers') + 1] if '--hold-providers' in sys.argv else ''
        also = sys.argv[sys.argv.index('--unconfirmed') + 1] if '--unconfirmed' in sys.argv else ''
        e = py('sponsor_export.py', *(['--hold-providers', hold] if hold else []), *(['--unconfirmed', also] if also else []))
        log('send list: ' + ' | '.join(l.strip()[:230] for l in e.split('\n') if l.startswith(('json:', 'not written to yet'))))
        if 'json:' not in e:
            log('export failed: ' + e.strip()[-300:]); break
        run(['git', 'add', '--', LIST], cwd=SITE)
        if run(['git', 'diff', '--cached', '--name-only', '--', LIST], cwd=SITE).strip():
            run(['git', 'commit', '-q', '-m', 'Sponsor send list: more companies with a confirmed mailbox', '--', LIST], cwd=SITE)
            out = run(['git', 'push', '-q', 'origin', 'HEAD'], cwd=SITE)
            log('send list pushed' + (': ' + out.strip()[-160:] if out.strip() else ''))
            before, q = queue(), -1
            for _ in range(24):          # the deploy takes a minute or two; the queue changes when it is live
                time.sleep(15)
                q = queue()
                if q != before and q >= 0:
                    time.sleep(20); q = queue(); break
        else:
            q = queue()
        log(f'live queue: {q}')
        if stopped(): break
        used = offers_this_month()
        room = month_cap - used if used >= 0 else 0
        if q > 0 and room <= 0:
            log(f"nothing sent: {used if used >= 0 else 'an unknown number of'} offers this month against a ceiling of {month_cap} "
                f"(the mail plan carries 50,000 a month; more costs money and that is the owner's decision)"); break
        if q > 0:
            if q > room:
                log(f'{used} offers this month, ceiling {month_cap}: sending {room} of the {q} in the queue'); q = room
            s = py('sponsor_extra.py', '--more', str(q), '--step', str(step), '--no-verify')
            tail = [l.strip() for l in s.split('\n') if l.strip()][-3:]
            log('sent: ' + ' | '.join(t[:260] for t in tail))
            if re.search(r'(?m)^stopped: (this step bounced|.*marked a message as spam|bounces above|another run)', s):
                log('the sender stopped on a safety rule: nothing more goes out until someone has looked'); break
        if asked == 0:
            log('nobody left to ask: done'); break
    log('end')


if __name__ == '__main__':
    main()
