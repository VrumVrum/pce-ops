# -*- coding: utf-8 -*-
"""What in the project mailbox still needs a person (or the owner's session): one short list.

  python scripts/desk_attention.py                 the list; prints "attention: nothing" when it is empty
  python scripts/desk_attention.py --ack <id> ...  mark items as handled (the id printed at the start of each line)

Owner, 4 Dec 2026: "Verifici la fiecare 10 minute daca primesti mailuri. Raspunzi autonom." The reply desk
(sponsor_replies.py, every 10 minutes) answers what its rules cover. This lists the rest:
  HELD      a sponsor thread the desk would not answer (contract, tax form, odd request, another contact named)
  ACTIVATE  a sponsor sent the material: the card has to go up, then "it is live", then the invoice
  INVOICE   a card is live and no invoice has gone out
  MAIL      a message to hello@ from someone who is not a sponsor prospect (last 3 days)
Reads the project mailbox only (Thunderbird, Mail/ProjectCostEstimator/Inbox). Sends nothing.
"""
import csv, datetime, email, email.utils, hashlib, io, json, os, re, sys
from email.header import decode_header, make_header

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THREADS = os.path.join(ROOT, 'data', 'sponsor-threads.jsonl')
LIST = os.path.join(ROOT, 'data', 'sponsor-prospects.csv')
STATE = os.path.join(ROOT, 'data', 'desk-attention.json')
BOX = os.path.join(os.environ['APPDATA'], 'Thunderbird', 'Profiles', '3vcu35zk.default-release', 'Mail', 'ProjectCostEstimator', 'Inbox')
NOISE = re.compile(r'(?i)(mailer-daemon|postmaster|no-?reply|noreply|notifications?@|out of (the )?office|automatic reply|auto-?reply|delivery status|undeliver)')

MACHINE = re.compile(r"(?i)(\bticket\b|\bsolicitud\b|bevestiging ontvangst|palvelupyynt|pedido .{0,60}recebido|request (has been |was )?(received|created|opened)|"
                     r"(service|support) request|we(.ve| have) received your|thank you for (contacting|reaching out to)|thanks for getting in touch|"
                     r"automatic reply|auto-?reply|automatische antwort|respuesta autom|out of (the )?office|abwesenheit|couldn.t be created|user activation|"
                     r"am primit mesajul|recebemos (seu|sua)|vi har mottatt|casenummer|\bcase \d{5,}|in goede orde ontvangen|"
                     r"reply above this line|grazie per averci scritto|abbiamo ricevuto)")
state = json.load(open(STATE, encoding='utf-8')) if os.path.exists(STATE) else {'acked': []}
if '--ack' in sys.argv:
    ids = sys.argv[sys.argv.index('--ack') + 1:]
    state['acked'] = sorted(set(state['acked']) | set(ids))
    io.open(STATE, 'w', encoding='utf-8', newline='\n').write(json.dumps(state, ensure_ascii=False, indent=0))
    print('acked:', ' '.join(ids)); sys.exit(0)
acked = set(state['acked'])
short = lambda s: hashlib.sha1(s.encode('utf-8', 'replace')).hexdigest()[:8]
one = lambda s, n=150: ' '.join(str(s or '').split())[:n]
items = []

# 1. sponsor threads
rows = [json.loads(l) for l in open(THREADS, encoding='utf-8') if l.strip()]
by = {}
for e in rows:
    by.setdefault(e.get('company_key'), []).append(e)
status = {}
for r in csv.DictReader(open(LIST, encoding='utf-8', newline='')):
    if r.get('email') and r.get('status'):
        status[r['email'].split('@')[1].lower()] = (r['status'], r.get('note', ''))
for ck, es in by.items():
    stages = [e.get('stage') for e in es if e.get('stage')]
    last_in = next((e for e in reversed(es) if e.get('dir') == 'in' and e.get('from') != 'PayPal notice'), None)
    st, note = status.get(ck, ('', ''))
    name = es[0].get('company')
    if st == 'held' and last_in and not any(e.get('dir') == 'out' and e.get('ts', '') > last_in.get('ts', '') for e in es):
        items.append(('HELD', short('held' + str(last_in.get('message_id'))), f"{name} <{ck}> | {es[0].get('page_slug')} | {one(note, 200)} | they wrote: {one(last_in.get('text'), 260)}"))
    if 'assets' in stages and 'live' not in stages:
        items.append(('ACTIVATE', short('activate' + ck), f"{name} <{ck}> | {es[0].get('page_slug')} | material received, card not live yet"))
    if 'live' in stages and 'invoice' not in stages and 'contra' not in stages and 'free-card' not in stages:  # swaps and free cards have no invoice
        items.append(('INVOICE', short('invoice' + ck), f"{name} <{ck}> | {es[0].get('page_slug')} | card live, no invoice sent"))

# 2. other mail to the project address
known = {e.get('message_id') for e in rows}
cut = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=3)
size = os.path.getsize(BOX)
with open(BOX, 'rb') as f:
    f.seek(max(0, size - 30 * 1024 * 1024)); data = f.read()
for raw in re.split(rb'\r?\n(?=From - )', data)[1:]:
    try:
        m = email.message_from_bytes(raw)
        d = email.utils.parsedate_to_datetime(m.get('Date', ''))
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.timezone.utc)
    except Exception:
        continue
    mid = (m.get('Message-ID') or '').strip()
    frm = str(make_header(decode_header(m.get('From', '')))) if m.get('From') else ''
    subj = str(make_header(decode_header(m.get('Subject', '')))) if m.get('Subject') else ''
    addr = email.utils.parseaddr(frm)[1].lower()
    if d < cut or not mid or mid in known or addr.endswith('@projectcostestimator.com') or NOISE.search(frm + ' ' + subj):
        continue
    body = ''
    for part in m.walk():
        if part.get_content_type() == 'text/plain':
            try:
                body = part.get_payload(decode=True).decode(part.get_content_charset() or 'utf-8', 'replace')
            except Exception:
                body = ''
            break
    # help-desk receipts and other machine answers to our own mail need nobody (dozens a day at 4 Dec 2026 volumes)
    if MACHINE.search(subj) or MACHINE.search(one(body, 400)):
        continue
    items.append(('MAIL', short('mail' + mid), f"{d.astimezone():%d %b %H:%M} | {one(frm, 60)} | {one(subj, 70)} | {one(body, 220)}"))

todo = [(k, i, t) for k, i, t in items if i not in acked]
if not todo:
    print('attention: nothing'); sys.exit(0)
print(f'attention: {len(todo)}')
for k, i, t in todo:
    print(f'{i} {k:8s} {t}')
