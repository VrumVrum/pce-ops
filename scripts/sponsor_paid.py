# -*- coding: utf-8 -*-
"""Has a sponsor invoice been paid? Looks for PayPal's own "payment received" notices in the owner's mailbox
as Thunderbird keeps it on this PC, and matches them to the open invoices in data/invoices/*.json.

  python scripts/sponsor_paid.py [--days N] [--list]

The owner asked for this on 2026-12-03 ("O sa vezi in thunderbird pe email"): the payment is to be seen in
the mail, not asked from him. Read-only on the mailbox, and narrow on purpose: only messages sent by PayPal
are opened, and only their date, subject, amount and payer are used. Nothing from that mailbox is sent anywhere.
Since 4 Dec 2026 ("Raspunzi autonom") a matched payment also sends the sponsor one short confirmation of
receipt, from hello@projectcostestimator.com, in their own thread, once.

A match needs the invoice amount in the notice and either the payer's name or the invoice number. When it is
found the job file gets `paid_at` and the thread gets one `paid` row. --list prints every PayPal notice of the
last N days (subject and amounts only), for checking the matcher.
"""
import datetime, email, email.utils, glob, html, io, json, os, re, sys
from email.header import decode_header, make_header

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THREADS = os.path.join(ROOT, 'data', 'sponsor-threads.jsonl')
PROFILE = os.path.join(os.environ['APPDATA'], 'Thunderbird', 'Profiles', '3vcu35zk.default-release')
BOXES = [os.path.join(PROFILE, 'ImapMail', 'imap.gmail.com', 'INBOX-1'),
         os.path.join(PROFILE, 'ImapMail', 'imap.gmail.com', '[Gmail].sbd', 'All Mail')]
TAIL = 60 * 1024 * 1024  # new mail is appended; the end of the file is enough
DAYS = int(sys.argv[sys.argv.index('--days') + 1]) if '--days' in sys.argv else 45
LIST = '--list' in sys.argv
cut = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=DAYS)
RECEIVED = re.compile(r"(payment received|you('|’)ve got money|you received a payment|sent you (a payment|money|\$|US\$|\d)|paid (for )?your invoice|ai primit (bani|o plat)|a[țt]i primit (bani|o plat)|plat[ăa] primit[ăa]|[țt]i-a trimis|v-a trimis|notification of payment received)", re.I)


def text_of(m):
    out = []
    for p in m.walk():
        if p.is_multipart() or p.get_filename():
            continue
        if p.get_content_type() in ('text/plain', 'text/html'):
            try:
                t = p.get_payload(decode=True).decode(p.get_content_charset() or 'utf-8', 'replace')
            except Exception:
                continue
            if p.get_content_type() == 'text/html':
                t = html.unescape(re.sub(r'(?s)<[^>]+>', ' ', re.sub(r'(?is)<(script|style).*?</\1>', ' ', t)))
            out.append(t)
    return ' '.join(' '.join(out).split())


def paypal_notices():
    seen = set()
    for box in BOXES:
        if not os.path.exists(box):
            continue
        size = os.path.getsize(box)
        with open(box, 'rb') as f:
            f.seek(max(0, size - TAIL))
            raw = f.read()
        for chunk in re.split(rb'(?m)^From (?:- |\S+@\S+ )', raw)[1:]:
            head = chunk[:6000].lower()
            if b'paypal' not in head:
                continue
            m = email.message_from_bytes(chunk.split(b'\n', 1)[1] if b'\n' in chunk else chunk)
            sender = email.utils.parseaddr(str(m.get('From') or ''))[1].lower()
            if not re.search(r'@([a-z0-9-]+\.)*paypal\.(com|ro|co\.uk)$', sender):
                continue
            try:
                d = email.utils.parsedate_to_datetime(m.get('Date'))
                if d.tzinfo is None:
                    d = d.replace(tzinfo=datetime.timezone.utc)
            except Exception:
                continue
            mid = str(m.get('Message-ID') or '') or (str(d) + sender)
            if d < cut or mid in seen:
                continue
            seen.add(mid)
            subj = ' '.join(str(make_header(decode_header(str(m.get('Subject') or '')))).split())
            yield d, subj, text_of(m)


def amounts(t):
    found = set()
    for a, b in re.findall(r'(?:\$|USD|US\$)\s?(\d{1,3}(?:[.,]\d{3})*|\d+)[.,](\d{2})\b', t) + re.findall(r'\b(\d{1,3}(?:[.,]\d{3})*|\d+)[.,](\d{2})\s?(?:USD|\$)', t):
        found.add(int(re.sub(r'\D', '', a)) * 100 + int(b))
    return found


notices = sorted(paypal_notices(), key=lambda x: x[0])
if LIST:
    for d, subj, t in notices:
        print(d.astimezone().strftime('%d %b %H:%M'), '|', subj[:90], '| USD amounts:', sorted(a / 100 for a in amounts(subj + ' ' + t))[:6], '| reads as money received:', bool(RECEIVED.search(subj + ' ' + t[:1500])))
    print(len(notices), 'PayPal notices in the last', DAYS, 'days')
    sys.exit(0)

open_jobs = []
for path in sorted(glob.glob(os.path.join(ROOT, 'data', 'invoices', '*.json'))):
    job = json.load(open(path, encoding='utf-8'))
    if not job.get('paid_at'):
        open_jobs.append((path, job))
if not open_jobs:
    print('paid check: no open invoices'); sys.exit(0)
def resend_key():
    for p in (os.path.join(os.path.expanduser('~'), 'Downloads', 'scopebit', '.env.local'), os.path.join(os.path.expanduser('~'), 'Downloads', 'scopebit', '.env.vercel')):
        try:
            k = re.search(r'^RESEND_API_KEY="?([^"\r\n]+)"?', open(p, encoding='utf-8').read(), re.M)
            if k:
                return k.group(1).strip()
        except OSError:
            pass
    return ''


def confirm_receipt(job):
    """One short message to the sponsor: the money arrived. In their thread, once. Returns a note for the log."""
    import mailbox, urllib.request
    from pce_signature import with_signature
    rows = [json.loads(l) for l in open(THREADS, encoding='utf-8') if l.strip()]
    if any(e.get('company_key') == job['company_key'] and e.get('stage') == 'receipt' for e in rows):
        return 'receipt already confirmed'
    hit = None
    for m in mailbox.mbox(os.path.join(PROFILE, 'Mail', 'ProjectCostEstimator', 'Inbox'), create=False):
        if job['company_key'] in str(m['From']).lower():
            hit = m
    if hit is None:
        return 'receipt not sent: no message from the sponsor in the project mailbox'
    mid = str(hit['Message-ID']).strip()
    subj = ' '.join(str(make_header(decode_header(str(hit['Subject'])))).split())
    if not subj.lower().startswith('re:'):
        subj = 'Re: ' + subj
    to = email.utils.parseaddr(str(hit['From']))[1]
    stays = (f", and the card stays on the {job['guide']} until {job['until']}" if job.get('guide') and job.get('until')
             else ', and the card stays up for the full term on the invoice')
    body = '\n\n'.join([f"Hi {job['greeting']},",
                        f"The ${job['amount_usd']:,} arrived, thank you. Invoice {job['number']} is paid in full{stays}.",
                        'If you want the wording or the logo changed at any point, write to me here and I will change it the same day.',
                        'Florin Florea\nfounder, Project Cost Estimator'])
    payload = {'from': 'Florin Florea (Project Cost Estimator) <hello@projectcostestimator.com>', 'to': [to], 'bcc': ['hello@projectcostestimator.com'], 'reply_to': 'hello@projectcostestimator.com',
               'subject': subj, 'text': with_signature(body)[0], 'html': with_signature(body)[1], 'headers': {'In-Reply-To': mid, 'References': ' '.join(((hit.get('References') or '') + ' ' + mid).split())},
               'tags': [{'name': 'campaign', 'value': 'sponsor-reply'}]}
    req = urllib.request.Request('https://api.resend.com/emails', data=json.dumps(payload).encode(),
                                 headers={'Authorization': 'Bearer ' + resend_key(), 'Content-Type': 'application/json', 'User-Agent': 'pce-outreach/1.0'}, method='POST')
    try:
        res = json.loads(urllib.request.urlopen(req, timeout=30).read())
    except Exception as ex:  # noqa: BLE001
        return 'receipt not sent: ' + str(ex)[:120]
    with io.open(THREADS, 'a', encoding='utf-8') as f:
        f.write(json.dumps({'dir': 'out', 'company_key': job['company_key'], 'company': job['company'], 'page_slug': job['page_slug'],
                            'message_id': 'out-' + str(res.get('id')), 'subject': subj, 'text': body, 'stage': 'receipt',
                            'ts': datetime.datetime.now(datetime.timezone.utc).isoformat()}, ensure_ascii=False) + '\n')
    return 'receipt confirmed to ' + to


found_any = False
for path, job in open_jobs:
    cents = int(round(job['amount_usd'] * 100))
    names = [w.lower() for w in re.findall(r'[A-Za-z]{3,}', ' '.join(job['bill_to'][:2])) if w.lower() not in ('marketing', 'digital', 'agency', 'the', 'and', 'llc', 'inc')]
    hit = None
    for d, subj, t in notices:
        blob = (subj + ' ' + t).lower()
        if cents in amounts(subj + ' ' + t) and RECEIVED.search(blob[:3000]) and (job['number'].lower() in blob or any(n in blob for n in names)):
            hit = (d, subj); break
    if not hit:
        # Paid from an account under another name: say so, but leave the invoice open for a human look.
        try:
            since = datetime.datetime.strptime(job['date'], '%B %d, %Y').replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            since = cut
        maybe = [(d, s) for d, s, t in notices if d >= since and cents in amounts(s + ' ' + t) and RECEIVED.search((s + ' ' + t)[:3000])]
        if maybe and sum(1 for _p, j in open_jobs if int(round(j['amount_usd'] * 100)) == cents) == 1:
            print(f"paid check: POSSIBLE {job['number']} {job['company']} ${job['amount_usd']:,} - a payment of this amount arrived {maybe[0][0].astimezone():%d %b %H:%M} under another name | {maybe[0][1][:70]}")
        else:
            print(f"paid check: {job['number']} {job['company']} ${job['amount_usd']:,} - not paid yet")
        continue
    found_any = True
    job['paid_at'] = hit[0].isoformat(); job['paid_notice'] = hit[1][:120]
    io.open(path, 'w', encoding='utf-8').write(json.dumps(job, ensure_ascii=False, indent=2) + '\n')
    with io.open(THREADS, 'a', encoding='utf-8') as f:
        f.write(json.dumps({'dir': 'in', 'company_key': job['company_key'], 'company': job['company'], 'page_slug': job['page_slug'],
                            'message_id': 'paid-' + job['number'], 'from': 'PayPal notice', 'subject': hit[1][:120],
                            'text': f"Invoice {job['number']} paid: ${job['amount_usd']:,}", 'stage': 'paid',
                            'ts': datetime.datetime.now(datetime.timezone.utc).isoformat()}, ensure_ascii=False) + '\n')
    print(f"paid check: PAID {job['number']} {job['company']} ${job['amount_usd']:,} on {hit[0].astimezone():%d %b %H:%M} | {hit[1][:80]} | {confirm_receipt(job)}")
sys.exit(0)
