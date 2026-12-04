# -*- coding: utf-8 -*-
"""Invoice for a sold sponsor card: fills templates/sponsor-invoice.html, renders the PDF, and sends it
in the sponsor's own thread from hello@projectcostestimator.com.

  python scripts/sponsor_invoice.py data/invoices/<number>.json [--dry]

--dry renders the PDF into the system temp folder and prints the email; nothing is sent or recorded.

The owner asked for this on 2026-12-03: a PDF invoice, paid by PayPal to his own account. The PayPal
address is never written in this repo. The owner sets it himself, once:  setx PCE_PAYPAL_EMAIL "<address>"
and the script reads that variable (from the process, or from where setx stores it when the calling
program was started before the variable existed).

Run only after the card is live and seen on the live page. One invoice per job file: a second run stops.
"""
import base64, datetime, email.utils, html, io, json, mailbox, os, re, subprocess, sys, tempfile, urllib.request
from email.header import decode_header, make_header

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THREADS = os.path.join(ROOT, 'data', 'sponsor-threads.jsonl')
TEMPLATE = os.path.join(ROOT, 'templates', 'sponsor-invoice.html')
RENDER = os.path.join(os.path.expanduser('~'), '.claude', 'skills', 'brosura-print', 'scripts', 'render.py')
KEEP = os.path.join(os.path.expanduser('~'), 'Downloads', 'PDFs')  # where the owner keeps his invoices
BOX = os.path.join(os.environ['APPDATA'], 'Thunderbird', 'Profiles', '3vcu35zk.default-release', 'Mail', 'ProjectCostEstimator', 'Inbox')
SENDER = 'Florin Florea (Project Cost Estimator) <hello@projectcostestimator.com>'
DRY = '--dry' in sys.argv
job = json.load(open([a for a in sys.argv[1:] if not a.startswith('--')][0], encoding='utf-8'))


def paypal_address():
    v = (os.environ.get('PCE_PAYPAL_EMAIL') or '').strip()
    if not v:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment') as k:
                v = str(winreg.QueryValueEx(k, 'PCE_PAYPAL_EMAIL')[0]).strip()
        except OSError:
            v = ''
    return v


pay = paypal_address()
if not pay and not DRY:
    sys.exit('PCE_PAYPAL_EMAIL is not set; nothing rendered, nothing sent. The owner sets it once with setx.')
if pay and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[a-z]{2,}', pay, re.I):
    sys.exit('PCE_PAYPAL_EMAIL does not look like an email address; nothing sent.')
shown = pay or 'PAYPAL ADDRESS NOT SET (dry run)'

number, amount = job['number'], '${:,.2f}'.format(job['amount_usd'])
entries = [json.loads(l) for l in open(THREADS, encoding='utf-8') if l.strip()]
if not DRY and any(e.get('company_key') == job['company_key'] and e.get('stage') == 'invoice' for e in entries):
    sys.exit('an invoice was already sent in this thread; nothing sent')

# 1. the PDF
bill = job['bill_to']
fill = {
    '{{NUMBER}}': html.escape(number), '{{DATE}}': html.escape(job['date']), '{{AMOUNT}}': amount, '{{PAYPAL}}': html.escape(shown),
    '{{BILL_TO}}': '<b>' + html.escape(bill[0]) + '</b><br>\n    ' + '<br>\n    '.join(html.escape(x) for x in bill[1:]),
    '{{ITEM}}': html.escape(job['item']),
    '{{ITEM_LINES}}': '\n          '.join('<small>' + html.escape(x) + '</small>' for x in job.get('item_lines', [])),
}
page = open(TEMPLATE, encoding='utf-8').read()
for k, v in fill.items():
    assert k in page, k
    page = page.replace(k, v)
assert '{{' not in page, re.findall(r'\{\{[^}]*\}\}', page)
work = tempfile.mkdtemp(prefix='pce-invoice-')
src = os.path.join(work, 'invoice.html'); pdf = os.path.join(work, 'invoice.pdf')
io.open(src, 'w', encoding='utf-8').write(page)
r = subprocess.run([sys.executable, RENDER, src, '--out', pdf, '--dpi', '110'], capture_output=True, text=True)
if r.returncode != 0 or not os.path.exists(pdf):
    sys.exit('render failed: ' + (r.stderr or r.stdout)[-400:])
import fitz
doc = fitz.open(pdf); text = doc[0].get_text()
ok = len(doc) == 1 and all(x in text for x in (number, amount + ' USD', bill[0], shown))
doc.close()
if not ok:
    sys.exit('the rendered invoice is missing its number, amount, client or PayPal line; nothing sent')
print('invoice rendered:', pdf, '| proof:', os.path.join(work, 'invoice_p01.png'))

# 2. the email, in the sponsor's thread
hit = None
for m in mailbox.mbox(BOX, create=False):
    if job['company_key'] in str(m['From']).lower():
        hit = m
if hit is None:
    sys.exit('no message from this sponsor in the project mailbox; nothing sent')
mid = str(hit['Message-ID']).strip()
refs = ' '.join(((hit.get('References') or '') + ' ' + mid).split())
subj = ' '.join(str(make_header(decode_header(str(hit['Subject'])))).split())
if not subj.lower().startswith('re:'):
    subj = 'Re: ' + subj
to = email.utils.parseaddr(str(hit['From']))[1]
body = (f"Hi {job['greeting']},\n\nThe invoice for {job['what']} is attached as a PDF: ${job['amount_usd']:,}, payable by PayPal to {shown}. "
        "That settles my earlier question, so there is nothing else you need to send me.\n\nFlorin Florea\nfounder, Project Cost Estimator")
print('to:', to, '| subject:', subj, '| attachment: Invoice-' + number + '.pdf', os.path.getsize(pdf), 'bytes')
if DRY:
    print(body.replace(shown, '<paypal address>') if pay else body)
    sys.exit(0)

os.makedirs(KEEP, exist_ok=True)
kept = os.path.join(KEEP, 'Invoice ' + number + '.pdf')
data = open(pdf, 'rb').read()
io.open(kept, 'wb').write(data)
key = ''
for p in (r'C:\Users\Flo\Downloads\scopebit\.env.local', r'C:\Users\Flo\Downloads\scopebit\.env.vercel'):
    try:
        k = re.search(r'^RESEND_API_KEY="?([^"\r\n]+)"?', open(p, encoding='utf-8').read(), re.M)
        if k:
            key = k.group(1).strip(); break
    except OSError:
        pass
from pce_signature import with_signature
text_part, html_part = with_signature(body)
payload = {'from': SENDER, 'to': [to], 'bcc': ['hello@projectcostestimator.com'], 'reply_to': 'hello@projectcostestimator.com', 'subject': subj, 'text': text_part, 'html': html_part,
           'headers': {'In-Reply-To': mid, 'References': refs}, 'tags': [{'name': 'campaign', 'value': 'sponsor-invoice'}],
           'attachments': [{'filename': 'Invoice-' + number + '.pdf', 'content': base64.b64encode(data).decode()}]}
req = urllib.request.Request('https://api.resend.com/emails', data=json.dumps(payload).encode(),
                             headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'User-Agent': 'pce-outreach/1.0'}, method='POST')
try:
    res = json.loads(urllib.request.urlopen(req, timeout=45).read())
except Exception as ex:
    detail = ex.read().decode('utf-8', 'replace')[:300] if hasattr(ex, 'read') else ''
    sys.exit(f'SEND FAILED: {ex} {detail}')
with io.open(THREADS, 'a', encoding='utf-8') as f:
    f.write(json.dumps({'dir': 'out', 'company_key': job['company_key'], 'company': job['company'], 'page_slug': job['page_slug'],
                        'message_id': 'out-' + str(res.get('id')), 'subject': subj,
                        'text': body.replace(shown, '<paypal address>') + f'\n[attached: Invoice-{number}.pdf, {amount} USD]', 'stage': 'invoice',
                        'ts': datetime.datetime.now(datetime.timezone.utc).isoformat()}, ensure_ascii=False) + '\n')
print('sent:', res.get('id'), '| kept:', kept)
