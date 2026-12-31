# -*- coding: utf-8 -*-
"""Sponsor inquiries that come from the site (the form on /sponsorships).

  python scripts/sponsor_inbound.py --check    read-only: what each new inquiry in the project Inbox would become
Run with anything else, or with nothing, it prints this text and does nothing.

Owner, 31 Dec 2026: no cold offers any more ("Fara mail la rece"). The pages say their sponsor spot is open, a
company fills in the form, and the reply desk answers. The form's route (scopebit, src/app/api/sponsors/inquiry)
writes a marker row in `leads` (context "sponsor-inquiry") and mails the project address:
    From:     our own address
    Reply-To: the address the company typed
    Subject:  Sponsor spot: <page path> | <company>
The desk (sponsor_replies.py) only knows companies that are rows of data/sponsor-prospects.csv with a `sent` date.
take_in() makes each inquiry such a row, so the desk's loop answers it like any reply to an offer: the agreed
prices for that page, no audience figure, everything else held for the owner. What is refused here:
  - an address on our own domain (a row for it would make the desk answer its own copies);
  - a message without the form's marker row (anyone can type that subject into a mail program);
  - nothing else: a page without an agreed price becomes a row whose note starts with MANUAL, which the desk
    holds, and the owner's mail says it has to be priced by hand.
"""
import csv, datetime, email, email.utils, json, os, re, sys, urllib.parse, urllib.request
from email.header import decode_header, make_header

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, '..', 'data') + os.sep
LIST = D + 'sponsor-prospects.csv'
THREADS = D + 'sponsor-threads.jsonl'
PROF = os.path.join(os.environ.get('APPDATA', ''), 'Thunderbird', 'Profiles', '3vcu35zk.default-release')
BOX = os.path.join(PROF, 'Mail', 'ProjectCostEstimator', 'Inbox')
PROJECT = 'hello@projectcostestimator.com'
OWN_DOMAIN = 'projectcostestimator.com'
SITE = 'https://projectcostestimator.com/'
SUBJECT = re.compile(r'^Sponsor spot: (\S+) \| (.+)$')
PATH = re.compile(r'^[a-z0-9][a-z0-9/-]{0,118}$')
ADDRESS = re.compile(r'^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,24}$')
FREE = ('gmail.com', 'outlook.com', 'yahoo.com', 'hotmail.com', 'icloud.com')
# the pages the desk prices as main calculator pages (the same set as in sponsor_desk_brief.py)
ROOT_PAGES = {'shopify-store-cost', 'ecommerce-cost-calculator', 'wordpress-website-cost', 'saas-cost-estimator', 'marketplace-cost-estimator', 'freelance-website-cost'}
# what the model reads in place of "our first message to them"
NO_OFFER = ('(none: we did not write to this company. They wrote first, through the form on ' + SITE + 'sponsorships, about the sponsor '
            'spot on the page above. The form sends their request from our own address, with their company, address and page at the top. '
            'Answer with the price for that page and how it works.)')
# Message-ID -> the company's address, for the inquiries take_in() accepted in this run
ACCEPTED = {}


def dec(v):
    try:
        return str(make_header(decode_header(v))) if v else ''
    except Exception:
        return v or ''


def body_of(m):
    for part in m.walk():
        if part.get_content_type() == 'text/plain':
            try:
                return part.get_payload(decode=True).decode(part.get_content_charset() or 'utf-8', 'replace')
            except Exception:
                return ''
    for part in m.walk():
        if part.get_content_type() == 'text/html':
            try:
                h = part.get_payload(decode=True).decode(part.get_content_charset() or 'utf-8', 'replace')
                return re.sub(r'\s+\n', '\n', re.sub(r'<[^>]+>', ' ', re.sub(r'(?i)<br\s*/?>|</p>', '\n', h)))
            except Exception:
                return ''
    return ''


def inquiry(m):
    """A message from the form -> what it asks, or None when the message is anything else."""
    if email.utils.parseaddr(dec(m.get('From', '')))[1].lower() != PROJECT:
        return None
    hit = SUBJECT.match(' '.join(dec(m.get('Subject', '')).split()))
    if not hit:
        return None
    path, company = hit.group(1).strip('/').lower(), hit.group(2).strip()[:100]
    asker_addr = email.utils.parseaddr(dec(m.get('Reply-To', '')))[1].strip().lower()
    mid = (m.get('Message-ID') or '').strip()
    if not mid or not PATH.match(path) or not ADDRESS.match(asker_addr) or not company:
        return None
    try:
        d = email.utils.parsedate_to_datetime(m.get('Date', ''))
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.timezone.utc)
    except Exception:
        return None
    if path.startswith('blog/') and '/' not in path[5:]:
        slug, priced = path[5:], True
    elif path in ROOT_PAGES:
        slug, priced = path, True
    else:
        slug, priced = path, False
    return {'mid': mid, 'email': asker_addr, 'company': company, 'path': path, 'page_slug': slug, 'priced': priced,
            'day': d.astimezone(datetime.timezone.utc).strftime('%Y-%m-%d'), 'text': body_of(m).replace('\r', '').strip()[:4000]}


def marker_exists(addr):
    """Did this address really come through the form? The route writes the marker before it mails us."""
    import sponsor_export
    url, key = sponsor_export.supa()
    q = urllib.parse.urlencode({'select': 'email', 'context': 'eq.sponsor-inquiry', 'email': 'eq.' + addr, 'limit': '1'})
    req = urllib.request.Request(url + '/rest/v1/leads?' + q, headers={'apikey': key, 'Authorization': 'Bearer ' + key})
    with urllib.request.urlopen(req, timeout=30) as r:
        return bool(json.loads(r.read()))


def new_messages(seen):
    if not os.path.exists(BOX):
        return
    size = os.path.getsize(BOX)
    with open(BOX, 'rb') as f:
        f.seek(max(0, size - 40 * 1024 * 1024))
        data = f.read()
    for raw in re.split(rb'\r?\n(?=From - )', data)[1:]:
        try:
            m = email.message_from_bytes(raw)
        except Exception:
            continue
        q = inquiry(m)
        if q and q['mid'] not in seen:
            yield q


def append_row(row, fields):
    with open(LIST, 'rb') as f:
        f.seek(-1, os.SEEK_END)
        ends_clean = f.read(1) == b'\n'
    with open(LIST, 'a', encoding='utf-8', newline='') as f:
        if not ends_clean:
            f.write('\r\n')
        csv.DictWriter(f, fieldnames=fields, extrasaction='ignore').writerow(row)


def take_in(rows, fields, seen, dry=False, check_marker=marker_exists):
    """Make a row for each new inquiry (in `rows`, and in the csv unless dry). Returns one dict per inquiry taken
    in: company, page, how (what the desk will do with it), owner_lines (the owner's mail, in Romanian)."""
    out = []
    handled = set()
    for q in new_messages(seen):
        if q['mid'] in handled:
            continue
        handled.add(q['mid'])
        addr = q['email']
        dom = addr.split('@')[1]
        if dom == OWN_DOMAIN or dom.endswith('.' + OWN_DOMAIN):
            continue
        if not check_marker(addr):
            continue
        url = SITE + q['path']
        lines = [f"Companie: {q['company']} <{addr}>", f"Pagina: {url}", '', 'Ce au scris in formular:', q['text'][:1500], '']
        # "known" means a company we wrote to: only those rows are recognised by the desk on later messages
        known = next((r for r in rows if r.get('sent') and (r.get('email') or '').strip().lower() == addr), None)
        if not known and dom not in FREE:
            known = next((r for r in rows if r.get('sent') and (r.get('email') or '').lower().endswith('@' + dom)), None)
        if known:
            how = 'known company, answered in its thread'
            lines.append(f"Firma e deja in lista (pagina din lista: {known.get('page_slug', '')}); biroul raspunde in firul acela.")
        else:
            row = {c: '' for c in fields}
            row.update({'name': q['company'], 'email': addr, 'topic': q['page_slug'].replace('-', ' ').replace('/', ' ')[:60], 'page_slug': q['page_slug'],
                        'found_at': 'form on /sponsorships', 'sent': q['day'],
                        'note': 'inbound: asked through the site form' if q['priced'] else 'MANUAL inbound: this page has no agreed price, answer by hand'})
            rows.append(row)
            if not dry:
                append_row(row, fields)
            if q['priced']:
                how = 'new company, the desk answers with the price of the page'
                lines.append('Biroul le raspunde singur cu pretul stabilit pentru pagina aceea.')
            else:
                how = 'new company, held: the page has no agreed price'
                lines.append('Pagina nu e articol si nu e una dintre cele sase pagini-calculator, deci nu are pret stabilit: biroul NU raspunde, e de raspuns de mana.')
        ACCEPTED[q['mid']] = addr
        out.append({'company': q['company'], 'page': q['path'], 'how': how, 'owner_lines': lines})
    return out


def asker(mid, addr):
    """The address the desk should treat as the sender: the company's, for an inquiry taken in during this run."""
    return ACCEPTED.get(mid, addr)


def _check():
    sys.stdout.reconfigure(encoding='utf-8')
    seen = set()
    if os.path.exists(THREADS):
        for line in open(THREADS, encoding='utf-8'):
            try:
                seen.add(json.loads(line).get('message_id'))
            except ValueError:
                pass
    rows = list(csv.DictReader(open(LIST, encoding='utf-8', newline='')))
    fields = list(rows[0].keys()) if rows else []
    n = 0
    for q in new_messages(seen):
        n += 1
        try:
            mark = 'form record found' if marker_exists(q['email']) else 'NO form record: would be ignored'
        except Exception as e:  # noqa: BLE001
            mark = 'form record not checked: ' + str(e)[:80]
        hidden = re.sub(r'^[^@]+', '***', q['email'])
        print(f"{q['day']} | {q['company']} | {hidden} | {q['path']} | {'priced' if q['priced'] else 'by hand'} | {mark}")
    print('new inquiries in the Inbox:', n, '| rows in the list:', len(rows), '| columns:', len(fields))


if __name__ == '__main__':
    if sys.argv[1:] == ['--check']:
        _check()
    else:
        print(__doc__)
