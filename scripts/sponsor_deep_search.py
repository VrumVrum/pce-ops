# -*- coding: utf-8 -*-
"""A second, deeper address search for the companies already on the list without an address.

  python scripts/sponsor_deep_search.py [--max N] [--workers 32]   search; results go to data/sponsor-deep-cache.json
  python scripts/sponsor_deep_search.py --apply                    write the found addresses into sponsor-prospects.csv

sponsor_prospects.py reads the home page and four fixed paths (/contact, /contact-us, /about, /about-us), and a
company that is already in the csv is never looked at again. On 4 Dec 2026 that left 11,950 companies with a site
and no address. Many keep it somewhere else: /kontakt, /contacto, /impressum, /get-in-touch, a legal notice. This
follows the site's own links to such pages (at most 5 per site) and reads the address there.

Same rules as the first search: only an address on the company's own domain, never a support@, careers@ or
privacy@ box (BAD_LOCAL), role addresses first. A site is asked once: the answer, found or not, is cached.
The search writes only its own cache, so it can run while offers are going out; --apply is a separate, short step.
"""
import csv, html, io, json, os, re, sys, urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sponsor_prospects import D, OUT, CACHE, FIELDS, domain, fetch, emails_on  # noqa: E402

sys.stdout.reconfigure(encoding='utf-8')
DEEP = D + 'sponsor-deep-cache.json'
# where a site keeps its address, best first; a privacy page is not followed (it names the privacy@ box)
WANT = (r'contact|kontakt|contatt|contacto|contato|get-?in-?touch|lets-?talk|let-s-talk|talk-to-us|reach-?us|say-?hello|enquir|inquir',
        r'impressum|imprint|legal-?notice|mentions-legales|aviso-legal|colofon',
        r'about|ueber-uns|uber-uns|over-ons|a-propos|chi-siamo|quienes-somos|o-nas|company|team|studio|agency')
TRIED = ('', '/contact', '/contact-us', '/about', '/about-us')
SKIP_EXT = ('.pdf', '.jpg', '.jpeg', '.png', '.gif', '.svg', '.webp', '.zip', '.mp4', '.css', '.js', '.xml', '.ico')


def unhide(page):
    """info [at] site [dot] com and info(at)site.com, as people write them to stop harvesters."""
    page = re.sub(r'\s*[\[\(\{]\s*(?:at|ät)\s*[\]\)\}]\s*', '@', page, flags=re.I)
    return re.sub(r'\s*[\[\(\{]\s*(?:dot|punkt)\s*[\]\)\}]\s*', '.', page, flags=re.I)


def links(home, root, dom):
    out = []
    for href, text in re.findall(r'(?is)<a\b[^>]*?href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', home):
        if href.lower().startswith(('mailto:', 'tel:', 'javascript:')):
            continue
        u = urllib.parse.urljoin(root + '/', href.strip())
        p = urllib.parse.urlparse(u)
        host = p.netloc.lower()
        host = host[4:] if host.startswith('www.') else host
        if p.scheme not in ('http', 'https') or host != dom or p.path.lower().endswith(SKIP_EXT):
            continue
        path = p.path.rstrip('/')
        if path.lower() in TRIED:
            continue
        label = (path + ' ' + re.sub(r'(?s)<[^>]+>', ' ', text)).lower()
        for rank, rx in enumerate(WANT):
            if re.search(rx, label):
                u = f'{p.scheme}://{p.netloc}{path}'
                if all(u != x[1] for x in out):
                    out.append((rank, u))
                break
    out.sort(key=lambda x: (x[0], len(x[1])))
    return [u for _r, u in out[:5]]


def look(dom):
    root = 'https://' + dom
    home = fetch(root)
    if not home:
        return {'email': '', 'found_at': '', 'why': 'home page did not answer'}
    found = emails_on(unhide(home), dom)
    if found:
        return {'email': found[0], 'found_at': root}
    for u in links(home, root, dom):
        pg = fetch(u)
        if not pg:
            continue
        found = emails_on(unhide(pg), dom)
        if found:
            return {'email': found[0], 'found_at': u}
    return {'email': '', 'found_at': '', 'why': 'no address on the pages the site links to'}


def save(obj, path):
    with io.open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(obj, f, indent=0)
    os.replace(path + '.tmp', path)


def main():
    deep = json.load(open(DEEP, encoding='utf-8')) if os.path.exists(DEEP) else {}
    rows = list(csv.DictReader(open(OUT, encoding='utf-8', newline='')))
    if '--apply' in sys.argv:
        taken = {r['email'].lower() for r in rows if r.get('email')}
        n = 0
        for c in deep.values():
            # the same clean-up emails_on does since 4 Dec 2026, for answers cached before it
            e = re.sub(r'^(?:%20|%3[ce]|u003[ce])+', '', (c.get('email') or '').lower(), flags=re.I)
            c['email'] = '' if ('%' in e or re.fullmatch(r'[0-9a-f]{20,}', e.split('@')[0])) else e
        for r in rows:
            c = deep.get(domain(r.get('website') or ''))
            if r.get('email') or not c or not c.get('email') or c['email'].lower() in taken:
                continue
            r['email'], r['found_at'] = c['email'], c['found_at']
            taken.add(c['email'].lower())
            n += 1
        with io.open(OUT + '.tmp', 'w', encoding='utf-8', newline='') as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction='ignore'); w.writeheader(); w.writerows(rows)
        os.replace(OUT + '.tmp', OUT)
        cache = json.load(open(CACHE, encoding='utf-8')) if os.path.exists(CACHE) else {}
        for dom, c in deep.items():
            if c.get('email') and dom in cache and not cache[dom].get('email'):
                cache[dom].update(email=c['email'], found_at=c['found_at'])
        save(cache, CACHE)
        print(f'addresses written into the list: {n} | companies with an address now: {sum(1 for r in rows if r.get("email"))}')
        return
    mx = int(sys.argv[sys.argv.index('--max') + 1]) if '--max' in sys.argv else 10 ** 9
    workers = int(sys.argv[sys.argv.index('--workers') + 1]) if '--workers' in sys.argv else 32
    todo, seen = [], set()
    for r in rows:
        dom = domain(r.get('website') or '')
        if r.get('email') or not dom or dom in deep or dom in seen:
            continue
        seen.add(dom); todo.append(dom)
    todo = todo[:mx]
    print(f'{len(todo)} companies without an address to look at ({len(deep)} already looked at)', flush=True)
    done = hit = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(look, d): d for d in todo}
        for fu in as_completed(futs):
            try:
                res = fu.result()
            except Exception as e:  # one odd page must not end the run
                res = {'email': '', 'found_at': '', 'why': 'error: ' + str(e)[:80]}
            deep[futs[fu]] = res
            done += 1
            hit += 1 if res['email'] else 0
            if done % 500 == 0:
                save(deep, DEEP)
                print(f'{done}/{len(todo)} looked at, {hit} addresses found', flush=True)
    save(deep, DEEP)
    print(f'done: {done} looked at, {hit} addresses found')


if __name__ == '__main__':
    main()
