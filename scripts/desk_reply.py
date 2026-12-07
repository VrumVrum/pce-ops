# -*- coding: utf-8 -*-
"""One hand-written reply from hello@projectcostestimator.com, in the sender's own thread.

  python scripts/desk_reply.py --from <address or domain> --body <text file> [--stage <stage>] [--company "<name>"]
                               [--slug <page slug>] [--dry]

Takes the newest message from that address or domain in the project mailbox, replies to it (In-Reply-To /
References, same subject) through Resend, and records both the message answered and the reply in
data/sponsor-threads.jsonl, so the reply desk does not answer the same message a second time.
--dry prints who it would go to and the text; nothing is sent or recorded.
The text file is the whole message, signature included. For the owner's session: the cases the desk holds.
"""
import datetime, email.utils, io, json, mailbox, os, re, sys, urllib.request
from email.header import decode_header, make_header

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THREADS = os.path.join(ROOT, 'data', 'sponsor-threads.jsonl')
BOX = os.path.join(os.environ['APPDATA'], 'Thunderbird', 'Profiles', '3vcu35zk.default-release', 'Mail', 'ProjectCostEstimator', 'Inbox')
SENDER = 'Florin Florea (Project Cost Estimator) <hello@projectcostestimator.com>'
a = sys.argv[1:]
get = lambda flag, default='': a[a.index(flag) + 1] if flag in a else default
who, DRY = get('--from').lower(), '--dry' in a
body = open(get('--body'), encoding='utf-8').read().strip() + '\n'
if not who or not body.strip():
    sys.exit('need --from and --body')
if not body.rstrip().endswith('founder, Project Cost Estimator'):
    sys.exit('the text must end with the signature "Florin Florea / founder, Project Cost Estimator"; nothing sent')

hit, earlier = None, []
for m in mailbox.mbox(BOX, create=False):
    addr = email.utils.parseaddr(str(m['From'] or ''))[1].lower()
    if addr == who or addr.endswith('@' + who) or addr.endswith('.' + who):
        if hit is not None:
            earlier.append(hit)
        hit = m
if hit is None:
    sys.exit('no message from ' + who + ' in the project mailbox; nothing sent')
mid = str(hit['Message-ID']).strip()
to = email.utils.parseaddr(str(hit['From']))[1]
dom = to.split('@')[1].lower()
subj = ' '.join(str(make_header(decode_header(str(hit['Subject'])))).split())
if not subj.lower().startswith('re:'):
    subj = 'Re: ' + subj
entries = [json.loads(l) for l in open(THREADS, encoding='utf-8') if l.strip()]
mine = [e for e in entries if e.get('company_key') == dom]
# --again: a reminder on a message that already has an answer (one follow-up to a company that received the
# price and went silent). Without it a second message on the same inbound is refused, so nothing goes out twice.
if '--again' not in a and any(e.get('dir') == 'out' and e.get('in_reply_to') == mid for e in mine):
    sys.exit('this message was already answered; nothing sent (a reminder needs --again)')
company = get('--company') or (mine[0].get('company') if mine else dom)
slug = get('--slug') or (mine[0].get('page_slug') if mine else '')
print('to:', to, '| subject:', subj, '| answering the message of', hit['Date'], '| company:', company)
if DRY:
    print(body); sys.exit(0)

their = ''
for part in hit.walk():
    if part.get_content_type() == 'text/plain':
        try:
            their = part.get_payload(decode=True).decode(part.get_content_charset() or 'utf-8', 'replace')
        except Exception:
            their = ''
        break
# their own words only: the quoted part of a reply can carry addresses that do not belong in this record
fresh = []
for line in their.replace('\r', '').split('\n'):
    if line.startswith('>') or re.match(r'^On .{5,90} wrote:$', line.strip()):
        break
    fresh.append(line)
their = '\n'.join(fresh).strip()[:3000]

key = ''
for p in (os.path.join(os.path.expanduser('~'), 'Downloads', 'scopebit', '.env.local'), os.path.join(os.path.expanduser('~'), 'Downloads', 'scopebit', '.env.vercel')):
    try:
        k = re.search(r'^RESEND_API_KEY="?([^"\r\n]+)"?', open(p, encoding='utf-8').read(), re.M)
        if k:
            key = k.group(1).strip(); break
    except OSError:
        pass
now = lambda: datetime.datetime.now(datetime.timezone.utc).isoformat()
# Every older message from this sender counts as answered by this reply. On 4 Dec 2026 only the newest was
# recorded, the company was then added to the prospect list, and the desk answered its first message a second time.
with io.open(THREADS, 'a', encoding='utf-8') as f:
    for old in earlier:
        omid = str(old['Message-ID'] or '').strip()
        if omid and omid not in {e.get('message_id') for e in entries}:
            f.write(json.dumps({'dir': 'in', 'company_key': dom, 'company': company, 'page_slug': slug, 'message_id': omid, 'from': str(old['From']),
                                'subject': ' '.join(str(make_header(decode_header(str(old['Subject'] or '')))).split()), 'text': '(earlier message, covered by the reply to the newest one)', 'ts': now()}, ensure_ascii=False) + '\n')
if mid not in {e.get('message_id') for e in entries}:
    with io.open(THREADS, 'a', encoding='utf-8') as f:
        f.write(json.dumps({'dir': 'in', 'company_key': dom, 'company': company, 'page_slug': slug, 'message_id': mid, 'from': str(hit['From']),
                            'subject': subj, 'text': their, 'ts': now()}, ensure_ascii=False) + '\n')
from pce_signature import with_signature  # the designed signature goes on the HTML part; the record keeps the text as written
text_part, html_part = with_signature(body)
payload = {'from': SENDER, 'to': [to], 'bcc': ['hello@projectcostestimator.com'], 'reply_to': 'hello@projectcostestimator.com', 'subject': subj, 'text': text_part, 'html': html_part,
           'headers': {'In-Reply-To': mid, 'References': ' '.join(((hit.get('References') or '') + ' ' + mid).split())},
           'tags': [{'name': 'campaign', 'value': 'desk-reply'}]}
req = urllib.request.Request('https://api.resend.com/emails', data=json.dumps(payload).encode(),
                             headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'User-Agent': 'pce-outreach/1.0'}, method='POST')
try:
    res = json.loads(urllib.request.urlopen(req, timeout=30).read())
except Exception as ex:
    detail = ex.read().decode('utf-8', 'replace')[:300] if hasattr(ex, 'read') else ''
    sys.exit(f'SEND FAILED: {ex} {detail}')
with io.open(THREADS, 'a', encoding='utf-8') as f:
    f.write(json.dumps({'dir': 'out', 'company_key': dom, 'company': company, 'page_slug': slug, 'message_id': 'out-' + str(res.get('id')),
                        'in_reply_to': mid, 'subject': subj, 'text': body, 'stage': get('--stage', 'replied'), 'ts': now()}, ensure_ascii=False) + '\n')
print('sent:', res.get('id'))
