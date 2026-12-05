# -*- coding: utf-8 -*-
"""Does the mailbox exist? Asks each company's own mail server before the sponsor offer goes out, so dead
addresses stop turning into bounces (4.7% of the offers bounced in Nov 2026; the mail service pauses an
account above 4%).

  python scripts/sponsor_verify.py [--next N] [--dry]     check the next N unsent companies (default 150)
  python scripts/sponsor_verify.py --one someone@firm.com  one address, verdict printed, nothing recorded
  ... --strict-pages a,b,c | --strict-all                 on those pages (or all) only a confirmed mailbox stays in the queue

How: the address is offered to the domain's mail server as a recipient (SMTP RCPT TO) and the connection is
closed before any message is sent. Nothing is delivered to anyone.
  dead     the server says this mailbox does not exist  -> a `sponsor-skip` marker, the cron never writes to it
  ok       the server accepts the recipient
  unknown  no clear answer (blocked, greylisted, timeout, accepts everything): left in the queue
Only a plain "no such mailbox" answer counts as dead; anything that reads like a block on the caller is unknown.
Verdicts are kept in data/sponsor-verify.json so an address is asked once.
"""
import concurrent.futures, datetime, io, json, os, re, smtplib, socket, subprocess, sys, urllib.request

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, '..', 'data') + os.sep
REPO = r'C:\Users\Flo\Downloads\scopebit'
LIST = os.path.join(REPO, 'src', 'data', 'sponsor-prospects.json')
STATE = D + 'sponsor-verify.json'
HELO = 'projectcostestimator.com'
MAIL_FROM = 'hello@projectcostestimator.com'

NO_MAILBOX = re.compile(r"5\.1\.1\b|5\.1\.10\b|user unknown|unknown user|no such user|no such recipient|no such mailbox|does not exist|doesn'?t exist|"
                        r"not exist|mailbox not found|recipient not found|unknown recipient|invalid recipient|invalid mailbox|unknown mailbox|"
                        r"mailbox unavailable|no mailbox here|unrouteable address|undeliverable address|address unknown|not a valid mailbox|"
                        r"user not found|account (is )?(disabled|inactive)|is disabled|no longer (available|exists)", re.I)
# Microsoft 365 answers an unknown recipient with 5.4.1 "Recipient address rejected: Access denied".
M365_NO_MAILBOX = re.compile(r'5\.4\.1\b.*recipient address rejected', re.I | re.S)
ABOUT_THE_CALLER = re.compile(r'spamhaus|blocked|block ?list|blacklist|\bpbl\b|\brbl\b|dnsbl|reputation|\bspf\b|policy|relay|banned|client host|'
                              r'your ip|ip address|sender|greylist|grey-?list|try again|temporar|rate limit|too many|not permitted|not allowed|'
                              r'authentication|5\.7\.\d+', re.I)


def mx_hosts(domain):
    try:
        out = subprocess.run(['nslookup', '-type=mx', domain], capture_output=True, text=True, timeout=12).stdout
    except Exception:
        return None
    found = re.findall(r'MX preference = (\d+), mail exchanger = (\S+)', out)
    return [h.rstrip('.') for _p, h in sorted(found, key=lambda x: int(x[0]))]


def probe(address):
    """-> (verdict, detail)"""
    address = address.strip().lower()
    domain = address.rsplit('@', 1)[-1]
    hosts = mx_hosts(domain)
    if hosts is None:
        return 'unknown', 'mx lookup failed'
    if not hosts:
        return 'unknown', 'no mx record'  # the cron's own check decides this case
    last = ''
    for host in hosts[:2]:
        try:
            s = smtplib.SMTP(timeout=9)
            s.connect(host, 25)
            s.ehlo(HELO)
            code, msg = s.mail(MAIL_FROM)
            if code >= 400:
                try: s.quit()
                except Exception: pass
                return 'unknown', f'MAIL FROM {code} {msg.decode("utf-8", "replace")[:120]}'
            code, msg = s.rcpt(address)
            text = msg.decode('utf-8', 'replace')
            try:
                s.rset(); s.quit()
            except Exception:
                pass
            short = ' '.join(text.split())[:160]
            if 200 <= code < 300:
                return 'ok', f'{code}'
            if 500 <= code < 600:
                if M365_NO_MAILBOX.search(text):
                    return 'dead', f'{code} {short}'
                if ABOUT_THE_CALLER.search(text):
                    return 'unknown', f'{code} {short}'
                if NO_MAILBOX.search(text):
                    return 'dead', f'{code} {short}'
                return 'unknown', f'{code} {short}'
            return 'unknown', f'{code} {short}'
        except (socket.timeout, OSError, smtplib.SMTPException) as ex:
            last = f'{type(ex).__name__}: {str(ex)[:100]}'
    return 'unknown', last or 'no answer'


def supa():
    e = open(os.path.join(REPO, '.env.local'), encoding='utf-8').read()
    url = re.search(r'^SUPABASE_URL="?([^"\r\n]+)"?', e, re.M).group(1).strip().rstrip('/')
    key = re.search(r'^SUPABASE_SERVICE_ROLE_KEY="?([^"\r\n]+)"?', e, re.M).group(1).strip()
    return url, key


def done_addresses():
    """Everyone the cron will not write to: already written to, skipped or unsubscribed."""
    url, key = supa()
    out, start = set(), 0
    while True:
        req = urllib.request.Request(url + '/rest/v1/leads?select=email&context=in.(sponsor-offer,sponsor-skip,unsub)&order=created_at.asc',
                                     headers={'apikey': key, 'Authorization': 'Bearer ' + key, 'Range-Unit': 'items', 'Range': f'{start}-{start + 999}'})
        with urllib.request.urlopen(req, timeout=30) as r:
            rows = json.loads(r.read())
        out.update((x.get('email') or '').strip().lower() for x in rows)
        if len(rows) < 1000:
            return out
        start += 1000


def skip_markers(rows):
    if not rows:
        return
    url, key = supa()
    payload = [{'email': r['email'].strip().lower(), 'context': 'sponsor-skip', 'source_page': r['page_slug'],
                'config_token': json.dumps({'name': r['name'], 'why': 'mailbox does not exist (asked the mail server)'})} for r in rows]
    req = urllib.request.Request(url + '/rest/v1/leads', data=json.dumps(payload).encode(),
                                 headers={'apikey': key, 'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'Prefer': 'return=minimal'}, method='POST')
    urllib.request.urlopen(req, timeout=30).read()


def cron_order(prospects, done):
    """The order the cron sends in: one company per article first, then the second of each."""
    by_page, seen = {}, set()
    for p in prospects:
        e = (p.get('email') or '').strip().lower()
        if not e or e in done or e in seen:
            continue
        seen.add(e); by_page.setdefault(p['page_slug'], []).append(p)
    queue, rnd = [], 0
    while True:
        row = [lst[rnd] for lst in by_page.values() if len(lst) > rnd]
        if not row:
            return queue
        queue += row; rnd += 1


def port_25_open():
    """Can this PC reach other people's mail servers at all? Three large ones are tried; one answer is enough.
    On 5 Dec 2026 port 25 was closed from this connection overnight (the day before, about 25,000 mailboxes had
    been asked from it). Every address then came back 'unknown', and with --strict-all 372 good companies were
    marked as skipped before anyone noticed. So: no reachable mail server, no verdicts and no markers."""
    for host in ('gmail-smtp-in.l.google.com', 'mx1.improvmx.com', 'mx00.ionos.com'):
        try:
            socket.create_connection((host, 25), timeout=8).close()
            return True
        except OSError:
            continue
    return False


def main():
    a = sys.argv[1:]
    if not port_25_open():
        print('verify: not possible - port 25 is closed from this connection; nothing asked, nothing marked')
        return
    if '--one' in a:
        print(probe(a[a.index('--one') + 1])); return
    n = int(a[a.index('--next') + 1]) if '--next' in a else 150
    dry = '--dry' in a
    # --workers N : how many mail servers are asked at once (24 by default). 24 at once, about 25,000 in a day, is
    # what got port 25 closed on this connection on 4 Dec 2026; after that day the big runs use 6.
    workers = int(a[a.index('--workers') + 1]) if '--workers' in a else 24
    state = json.load(open(STATE, encoding='utf-8')) if os.path.exists(STATE) else {}
    if '--from-csv' in a:
        # Since 5 Dec 2026 the send list holds only confirmed mailboxes (sponsor_export.py), so the companies still
        # to be asked are not in it: they are taken from the csv, in file order. Verdicts only; no markers are
        # written, because an unconfirmed address simply never reaches the send list.
        import csv
        rows = [r for r in csv.DictReader(open(D + 'sponsor-prospects.csv', encoding='utf-8', newline='')) if r.get('email') and not r.get('sent')]
        waiting = [r for r in rows if r['email'].strip().lower() not in state]
        todo = waiting[:n]
        print(f'in the csv, not written to: {len(rows)} | never asked: {len(waiting)} | asking {len(todo)} now, {workers} at a time')
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            results = list(ex.map(lambda r: probe(r['email']), todo))
        if results and not any(d.isdigit() or d[:1].isdigit() for _v, d in results[:200] if d) and not port_25_open():
            print('verify: port 25 closed during the run; these answers are not recorded'); return
        today = datetime.date.today().isoformat()
        for r, (verdict, detail) in zip(todo, results):
            state[r['email'].strip().lower()] = {'v': verdict, 'd': detail, 'on': today}
        print('verify:', ' | '.join(f'{k} {sum(1 for x in results if x[0] == k)}' for k in ('ok', 'dead', 'unknown')))
        if not dry:
            with io.open(STATE, 'w', encoding='utf-8', newline='\n') as f:
                json.dump(state, f, ensure_ascii=False, indent=0, sort_keys=True)
        return
    queue = cron_order(json.load(open(LIST, encoding='utf-8')), done_addresses())
    todo = [p for p in queue[:n] if p['email'].strip().lower() not in state]
    print(f'queue: {len(queue)} | looking at the next {n} | not asked yet: {len(todo)}')
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(lambda p: probe(p['email']), todo))
    today = datetime.date.today().isoformat()
    dead = []
    for p, (verdict, detail) in zip(todo, results):
        state[p['email'].strip().lower()] = {'v': verdict, 'd': detail, 'on': today}
        if verdict == 'dead':
            dead.append(p); print('  dead:', p['email'], '|', p['name'], '|', detail[:110])
    tally = {v: sum(1 for r in results if r[0] == v) for v in ('ok', 'dead', 'unknown')}
    print('verify:', ' | '.join(f'{k} {v}' for k, v in tally.items()))
    # --strict-pages a,b,c : on these pages only a mailbox the server confirmed gets the offer. For pages whose
    # list bounces far above the rest (4 Dec 2026: the India, Pakistan and offshore pages at 9-13% against 1-3%).
    strict = set((a[a.index('--strict-pages') + 1]).split(',')) if '--strict-pages' in a else set()
    # --strict-all : the same on every page. 4 Dec 2026, 1,000 offers: unconfirmed mailboxes bounced at 10%, confirmed
    # ones at 3.7%, with the account at 3.6% against a 4% limit. The daily lane runs with it.
    strict_all = '--strict-all' in a
    unconfirmed = [p for p in queue[:n] if (strict_all or p['page_slug'] in strict) and state.get(p['email'].strip().lower(), {}).get('v') != 'ok' and p not in dead]
    if strict or strict_all:
        print(f'strict pages: {len(unconfirmed)} addresses not confirmed by their mail server, left out')
        dead += unconfirmed
    if dry:
        print('dry run: nothing recorded'); return
    skip_markers(dead)
    with io.open(STATE, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(state, f, ensure_ascii=False, indent=0, sort_keys=True)
    print(f'skip markers written: {len(dead)}')


if __name__ == '__main__':
    main()
