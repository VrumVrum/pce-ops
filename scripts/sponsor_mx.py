# -*- coding: utf-8 -*-
"""Which mail provider a company's domain uses. DNS only: no mail server is contacted, nothing is sent.

  python scripts/sponsor_mx.py              look up every domain of the send list that is not in the cache yet
  python scripts/sponsor_mx.py --one x.com  one domain, class printed

Why (5 Dec 2026). The mailbox check (sponsor_verify.py) asks each mail server on port 25, and that port was closed
from this connection overnight. The 21,365 offers of 4 Dec ended at 6.2% bounces, above the mail service's 4% limit,
and the provider of the domain turned out to say most of what the mailbox check said:
    Microsoft 365   about 2%      Google Workspace   about 3.5%     own or small hosts   5-8%
    no MX record    6-13%         GoDaddy            about 17%      Zoho                 58%
(Zoho-hosted domains came almost entirely from the Zoho partner directory, on the CRM calculator page.)
sponsor_export.py uses the class to decide which unconfirmed addresses may be written to. Classes are kept in
data/sponsor-mx.json, one lookup per domain.
"""
import concurrent.futures, csv, io, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, '..', 'data') + os.sep
CACHE = D + 'sponsor-mx.json'
CLASSES = (
    ('google', r'google\.com$|googlemail\.com$'),
    ('microsoft', r'outlook\.com$|office365|protection\.outlook'),
    ('zoho', r'zoho\.(com|eu|in|com\.au)$|zohomail'),
    ('filter', r'pphosted|ppe-hosted|mimecast|barracuda|messagelabs|trendmicro|sophos|forcepoint'),
    ('eu_host', r'ionos|kundenserver|1and1|ovh\.net|strato|rzone'),
    ('godaddy', r'secureserver\.net'),
    ('shared_host', r'privateemail|registrar-servers|hostinger|titan\.email|bluehost|hostgator|siteground|dreamhost|a2hosting'),
    ('yandex_mailru', r'yandex|mail\.ru'),
    ('proton_fastmail', r'protonmail|fastmail|messagingengine'),
    ('forwarder', r'improvmx|forwardemail|mailgun|sendgrid|cloudflare\.net'),
)


def lookup(dom):
    """-> class name; 'no_mx' when the domain publishes none, 'lookup_failed' when DNS did not answer."""
    try:
        p = subprocess.run(['nslookup', '-type=mx', dom], capture_output=True, text=True, timeout=12)
        out = (p.stdout or '') + '\n' + (p.stderr or '')
    except Exception:
        return 'lookup_failed'
    hosts = [h.rstrip('.').lower() for _p, h in sorted(re.findall(r'MX preference = (\d+), mail exchanger = (\S+)', out), key=lambda x: int(x[0]))]
    if not hosts:
        # "no MX" only when DNS really said so (the name does not exist, or it exists and has no MX: the answer then
        # carries the zone's SOA). A resolver that timed out or refused says nothing about the domain: on 5 Dec 2026
        # two searches ran at once, the router's DNS gave up, and 1,900 healthy domains were written down as no_mx.
        if re.search(r'(?i)non-existent domain|primary name server', out) and not re.search(r'(?i)timed out|server failed|refused|no response', out):
            return 'no_mx'
        return 'lookup_failed'
    for name, rx in CLASSES:
        if re.search(rx, hosts[0]):
            return name
    return 'own' if hosts[0].endswith(dom) else 'other_host'


def load():
    return json.load(open(CACHE, encoding='utf-8')) if os.path.exists(CACHE) else {}


def save(cache):
    tmp = f'{CACHE}.{os.getpid()}.tmp'   # its own temporary file: two runs at once must not write into each other's
    with io.open(tmp, 'w', encoding='utf-8') as f:
        json.dump(cache, f, indent=0, sort_keys=True)
    os.replace(tmp, CACHE)


def ensure(domains, cache=None, workers=32):
    """Classes for these domains, looking up the ones the cache does not hold. A failed lookup is not cached."""
    cache = load() if cache is None else cache
    todo = sorted({d.strip().lower() for d in domains if d and d.strip()} - set(cache))
    if todo:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            for i, (d, c) in enumerate(zip(todo, ex.map(lookup, todo))):
                if c != 'lookup_failed':
                    cache[d] = c
                if i % 2000 == 1999:
                    save(cache)
        save(cache)
    return cache


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    if '--one' in sys.argv:
        print(lookup(sys.argv[sys.argv.index('--one') + 1].lower())); return
    rows = csv.DictReader(open(D + 'sponsor-prospects.csv', encoding='utf-8', newline=''))
    doms = {r['email'].split('@')[-1] for r in rows if r.get('email') and not r.get('sent')}
    before = len(load())
    cache = ensure(doms)
    print(f'unsent companies: {len(doms)} domains | looked up now: {len(cache) - before} | in the cache: {len(cache)}')


if __name__ == '__main__':
    main()
