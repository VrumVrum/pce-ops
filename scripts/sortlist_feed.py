# Keeps the sponsor queue fed with agencies from Sortlist's public listing pages (data in __NEXT_DATA__), one request
# every ~1.6 s. A 403 or 429 writes a STOP marker and nothing is fetched again until a person removes it.
#
#   python scripts/sortlist_feed.py --daily 1000     what the daily lane runs: add up to 1000 companies to
#                                                    data/sponsor-prospects-dev-country.csv, first the ones already
#                                                    fetched and left out by the old 250-per-page cap, then new pages
#   python scripts/sortlist_feed.py <plan> [...]     the original goal-driven run (small, big, software, europe)
#   python scripts/sortlist_feed.py --products       agencies listed for one named product, into the partner file
#
# Owner, 4 Dec 2026: "Trimite 300 acum. Zilnic" - the whole list went out that day, so 300 a day needs new companies
# every day. After this: sponsor_prospects.py (addresses), sponsor_export.py (send list) and a deploy.
# Country comes from each agency's own primary address on Sortlist, not from the list heading.
import datetime, json, math, os, re, sys, time
import requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sortlist_lib as lib

RAW = lib.BASE + "/sortlist_raw.jsonl"
STATE = lib.BASE + "/sortlist_state.json"
FEED = lib.BASE + "/feed_state.json"
STOP = lib.BASE + "/sortlist_STOP"
SITEMAP = lib.BASE + "/sl_directory_urls.txt"
PAUSE = 1.6
S = requests.Session(); S.headers.update({"User-Agent": lib.UA, "Accept-Language": "en-US,en;q=0.9"})

SL = {"United States": "united-states-us", "United Kingdom": "united-kingdom-gb", "Australia": "australia-au", "Germany": "germany-de",
      "Netherlands": "netherlands-nl", "Ireland": "ireland-ie", "Poland": "poland-pl", "Romania": "romania-ro", "India": "india-in",
      "Pakistan": "pakistan-pk", "France": "france-fr", "Spain": "spain-es", "Italy": "italy-it", "Belgium": "belgium-be", "Sweden": "sweden-se",
      "Denmark": "denmark-dk", "Norway": "norway-no", "Finland": "finland-fi", "Portugal": "portugal-pt", "Austria": "austria-at",
      "Switzerland": "switzerland-ch", "Canada": "canada-ca", "Ukraine": "ukraine-ua", "Bulgaria": "bulgaria-bg", "Vietnam": "vietnam-vn",
      "Philippines": "philippines-ph", "Argentina": "argentina-ar", "Brazil": "brazil-br", "Colombia": "colombia-co", "Mexico": "mexico-mx",
      "Chile": "chile-cl", "Uruguay": "uruguay-uy", "Peru": "peru-pe", "Costa Rica": "costa-rica-cr"}
TPL = {
    "web": ["web-design/{c}", "s/web-design/{c}", "s/website-creation/{c}", "web-development/{c}", "s/web-development/{c}", "s/wordpress-development/{c}",
            "s/wordpress-design/{c}", "s/website-development/{c}", "s/responsive-web-design/{c}", "s/website-redesign/{c}", "s/webflow-development/{c}"],
    "app": ["app-development/{c}", "s/app-development/{c}", "s/android-app-development/{c}", "s/android-development/{c}", "s/ios-development/{c}",
            "s/react-native-development/{c}", "s/flutter-software-development/{c}", "s/hybrid-mobile-app-development/{c}"],
    "ecom": ["ecommerce/{c}", "s/ecommerce/{c}", "s/ecommerce-development/{c}", "s/shopify-development/{c}", "s/magento-development/{c}",
             "s/woocommerce-development/{c}", "s/webshop-development/{c}", "s/prestashop-development/{c}", "s/woocommerce-integration/{c}",
             "s/ecommerce-design/{c}", "s/shopify/{c}"],
    "sw": ["s/software-development/{c}", "s/web-application/{c}", "s/software-engineering/{c}", "s/it-outsourcing/{c}",
           "s/offshore-software-development/{c}", "s/full-stack-development/{c}", "s/software-architecture/{c}"],
}
HOSTS = {"com": "https://www.sortlist.com/", "uk": "https://www.sortlist.co.uk/"}
SM = {"com": {u.replace("https://www.sortlist.com", "").strip("/") for u in open(SITEMAP, encoding="utf-8").read().split() if u},
      "uk": {u.strip("/") for u in open(lib.BASE + "/sluk_directory_urls.txt", encoding="utf-8").read().split() if u}}

def resolve(tpl, country):
    """-> 'host|path' for the first variant of the template that exists in the public sitemap, else None."""
    c = SL[country]; h = "uk" if country == "United Kingdom" else "com"
    for v in (tpl.format(c=c), "i/" + tpl.format(c=c)):
        if v in SM[h]: return h + "|" + v
    return None

def paths(cat, country, n=99):
    out = []
    for t in TPL[cat]:
        k = resolve(t, country)
        if k and k not in out: out.append(k)
    return out[:n]

# ---- classification ------------------------------------------------------------
REL = {"Website Creation": "web", "Web Application": "webapp", "Mobile App": "app", "E-commerce": "ecom", "Software Development": "sw"}
KW = {
    "web": r"web ?design|webdesign|web ?sites?|web agency|web ?develop|webentwicklung|wordpress|webflow|\bweb\b|\bsites?\b|webbureau|sitios? web|"
           r"sites? internet|siti web|stron\w* internetow|pagini web|webagentur|webbyr",
    "app": r"mobile app|app develop|\bapps?\b|\bios\b|android|flutter|react native|\bmobile\b|app-?entwicklung|aplicaciones m|applications? mobiles?",
    "ecom": r"e-?commerce|shopify|magento|woocommerce|webshops?|web ?winkel|online ?shops?|online stores?|prestashop|shopware|bigcommerce|tienda online",
    "sw": r"software|custom develop|engineering|outsourc|nearshor|offshor|\bit services|\bsaas\b|product develop|digital products?|softwareentwicklung|"
          r"\btech\b|technolog|logiciel|\bit company|\bit solutions|developers\b|programm",
}
KWC = {k: re.compile(v, re.I) for k, v in KW.items()}

def classify(services, name, tagline):
    """-> list of (cat, score) best first, or [] when the agency is not web/app/ecommerce/software focused."""
    sc = {"web": 0.0, "app": 0.0, "ecom": 0.0, "sw": 0.0}
    names = [s.get("expertise_name") for s in services]
    has_wc = "Website Creation" in names
    first_rel = None
    for i, s in enumerate(services):
        cat = REL.get(s.get("expertise_name"))
        if not cat: continue
        if first_rel is None: first_rel = i
        v = max(0, 6 - i) + min(s.get("works_count") or 0, 12) * 0.5
        if cat == "webapp":
            sc["sw"] += v * (0.5 if has_wc else 0.6); sc["web"] += v * (0.5 if has_wc else 0.4)
        else:
            sc[cat] += v
    kw_name = {c for c in sc if KWC[c].search(name or "")}
    kw_tag = {c for c in sc if KWC[c].search(tagline or "")}
    for c in kw_name: sc[c] += 4
    for c in kw_tag: sc[c] += 2.5
    eligible = (first_rel is not None and first_rel <= 2) or bool(kw_name) or (bool(kw_tag) and first_rel is not None)
    if not eligible or max(sc.values()) <= 0: return []
    return sorted([(c, round(v, 2)) for c, v in sc.items() if v > 0], key=lambda x: -x[1])

POOLED = ("-europe", "nearshore-", "offshore-", "software-development-cost-calculator")
def slugs_for(cats, country):
    if not cats: return [], None
    top = cats[0][1]
    opts = []
    for c, v in cats:
        if v < 0.7 * top: continue
        p = lib.page_for(c, country)
        if p: opts.append((1 if (v >= 0.9 * top and not any(x in p for x in POOLED)) else 0, v, p, c))
    opts.sort(key=lambda x: (-x[0], -x[1]))
    return [(o[2], o[3]) for o in opts], cats[0][0]

# ---- fetching ----------------------------------------------------------------
def load_state():
    try: return json.load(open(STATE, encoding="utf-8"))
    except Exception: return {}
def save_state(st):
    tmp = STATE + ".tmp"; json.dump(st, open(tmp, "w", encoding="utf-8")); os.replace(tmp, STATE)

def seen_slugs():
    s = set()
    if os.path.exists(RAW):
        for l in open(RAW, encoding="utf-8"):
            try: s.add(json.loads(l)["slug"])
            except Exception: pass
    return s

class Stop(Exception): pass

def fetch(key, n):
    h, path = key.split("|", 1)
    url = HOSTS[h] + path + (f"?page={n}" if n > 1 else "")
    for attempt in range(2):
        try:
            r = S.get(url, timeout=60)
        except Exception as e:
            print("  net error", type(e).__name__, url, flush=True); time.sleep(6); continue
        if r.status_code in (403, 429):
            open(STOP, "w").write(f"{r.status_code} {url} {time.ctime()}\n"); raise Stop(f"{r.status_code} {url}")
        if r.status_code != 200:
            print("  status", r.status_code, url, flush=True); return url, None
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
        if not m: print("  no data", url, flush=True); return url, None
        try: return url, json.loads(m.group(1))["props"]["pageProps"]
        except Exception: return url, None
    return url, None

def parse(pp, url):
    out = []; records = 0
    data = pp.get("data") or {}
    for grp in ("paidAgencies", "organicAgencies"):
        g = data.get(grp) or {}
        if grp == "organicAgencies":
            records = (((g.get("meta") or {}).get("pagination") or {}).get("records")) or 0
        inc = {x.get("id"): (x.get("attributes") or {}) for x in (g.get("included") or []) if x.get("type") == "agency"}
        for pos in (g.get("data") or []):
            aid = (((pos.get("relationships") or {}).get("agency") or {}).get("data") or {}).get("id")
            at = inc.get(aid)
            if not at: continue
            addr = at.get("address"); addr_en = addr.get("en") if isinstance(addr, dict) else (addr or "")
            others = []
            for a in at.get("addresses") or []:
                x = a.get("address"); others.append(x.get("en") if isinstance(x, dict) else (x or ""))
            out.append({
                "slug": at.get("slug"), "name": at.get("name"), "website": at.get("website") or at.get("website_url"),
                "address": addr_en or "", "addresses": others, "tagline": lib.clean(at.get("tagline")), "team_size": at.get("team_size"),
                "desc": lib.clean(at.get("description"))[:500],
                "services": [{"expertise_name": s.get("expertise_name"), "works_count": s.get("works_count")} for s in ((pos.get("attributes") or {}).get("services") or [])],
                "group": grp, "source_url": url,
            })
    return out, records

def process(agencies, seen, rawf, special=None):
    rows = []; rows_all = []
    for a in agencies:
        if not a["slug"] or a["slug"] in seen: continue
        seen.add(a["slug"]); rows_all.append(1)
        parts = [p.strip() for p in (a["address"] or "").split(",")]
        country = lib.norm_country(parts[-1]) if parts and parts[-1] else ""
        city = parts[0] if len(parts) > 1 else ""
        cats = classify(a["services"], lib.clean_name(a["name"]), a["tagline"])
        opts, top = slugs_for(cats, country)
        a["country"] = country; a["cats"] = cats; a["slugs"] = [o[0] for o in opts]
        rawf.write(json.dumps(a, ensure_ascii=False) + "\n")
        if not opts: continue
        # why_fit names the category of the first choice; append_rows may fall back to a later slug, so emit one row per option in order
        rows.append({"slugs": [o[0] for o in opts], "cat_by_slug": {o[0]: o[1] for o in opts}, "company": a["name"], "website": a["website"],
                     "country": country, "city": city, "found_at": a["source_url"]})
    rawf.flush()
    unseen = len(rows_all)
    if not rows: return 0, unseen
    cnt = lib.counts()
    final = []
    for r in rows:
        slug = next((s for s in r["slugs"] if cnt.get(s, 0) < lib.CAP), None)
        if not slug: continue
        final.append({"slugs": [slug], "company": r["company"], "website": r["website"],
                      "why_fit": lib.why(r["country"], lib.CAT_LABEL[r["cat_by_slug"][slug]], r["city"]), "found_at": r["found_at"]})
    if not final: return 0, unseen
    return lib.append_rows(final, label=None, cap=lib.CAP)["written"], unseen

def run_target(target, groups, max_pages, seen, state, rawf, allow=None, budget=None):
    """groups: list of lists of paths; round-robin inside a group, groups in order. Stops when target page reaches the cap.
    Daily mode: `budget` is {"left": companies this run may still add} and `allow` what this one target may add."""
    took = 0
    for gi, group in enumerate(groups):
        active = [p for p in group if not state.get(p, {}).get("done")]
        while active:
            for p in list(active):
                if lib.counts().get(target, 0) >= lib.CAP:
                    print(f"[{target}] full", flush=True); return
                if budget is not None and (budget["left"] <= 0 or took >= allow):
                    return
                st = state.setdefault(p, {"page": 0})
                n = st["page"] + 1
                if n > max_pages: active.remove(p); continue
                url, pp = fetch(p, n)
                time.sleep(PAUSE)
                if pp is None:
                    st["done"] = True; active.remove(p); save_state(state); continue
                ags, records = parse(pp, url)
                w, unseen = process(ags, seen, rawf)
                took += w
                if budget is not None: budget["left"] -= w
                st["page"] = n; st["records"] = records
                st["stale"] = 0 if unseen else st.get("stale", 0) + 1
                last = max(1, math.ceil(records / 20)) if records else 1
                print(f"[{target}] {p} p{n}/{last} agencies={len(ags)} unseen={unseen} written={w} total={lib.counts().get(target, 0)}", flush=True)
                if n >= last or not ags or st["stale"] >= 2:
                    st["done"] = True; active.remove(p)
                save_state(state)

def plan(name, daily=False):
    P = []  # (target, groups, max_pages)
    def single(target, cat, country, mp=45, n=99):
        P.append((target, [[p] for p in paths(cat, country, n)], mp))
    def pooled(target, cat, countries, mp=12, n=3):
        groups = []
        for t in TPL[cat]:
            g = [k for k in (resolve(t, c) for c in countries) if k]
            if g: groups.append(g)
        groups = groups[:n] if (n and not daily) else groups   # the daily feed reads every listing of the category
        P.append((target, groups, mp))
    if name == "small":
        single("website-cost-calculator-ireland", "web", "Ireland")
        single("website-cost-calculator-romania", "web", "Romania")
        single("website-cost-calculator-poland", "web", "Poland")
        single("website-cost-calculator-pakistan", "web", "Pakistan")
        single("ecommerce-website-cost-calculator-switzerland", "ecom", "Switzerland")
        single("app-development-cost-calculator-netherlands", "app", "Netherlands")
        single("ecommerce-website-cost-calculator-netherlands", "ecom", "Netherlands")
        single("website-cost-calculator-netherlands", "web", "Netherlands")
        single("website-cost-calculator-germany", "web", "Germany")
    elif name == "big":
        for cat, pre in (("web", "website-cost-calculator-"), ("app", "app-development-cost-calculator-"), ("ecom", "ecommerce-website-cost-calculator-")):
            for country, k in (("Australia", "australia"), ("United Kingdom", "uk"), ("United States", "usa")):
                single(pre + k, cat, country)
        single("website-cost-calculator-india", "web", "India")
        single("app-development-cost-calculator-india", "app", "India")
    elif name == "software":
        pooled("software-development-cost-calculator", "sw", ["United States", "Canada"], mp=30, n=4)
        pooled("offshore-software-development-rates-calculator", "sw", ["India", "Pakistan", "Vietnam", "Philippines"], mp=20, n=5)
        pooled("nearshore-software-development-rates-calculator", "sw", ["Poland", "Romania", "Ukraine", "Bulgaria", "Portugal", "Argentina", "Brazil",
                                                                     "Colombia", "Mexico", "Chile", "Uruguay", "Peru", "Costa Rica"], mp=15, n=5)
        pooled("software-development-cost-calculator-europe", "sw", ["United Kingdom", "Germany", "Netherlands", "France", "Belgium", "Spain", "Italy",
                                                                 "Switzerland", "Austria", "Sweden", "Denmark", "Norway", "Finland", "Ireland"], mp=10, n=4)
    elif name == "europe":
        eu = ["France", "Spain", "Italy", "Belgium", "Sweden", "Denmark", "Norway", "Finland", "Portugal", "Austria", "Switzerland"]
        pooled("website-cost-calculator-europe", "web", eu, mp=8, n=3)
        pooled("app-development-cost-calculator-europe", "app", eu + ["Germany", "Ireland", "Poland", "Romania"], mp=8, n=3)
        pooled("ecommerce-website-cost-calculator-europe", "ecom", [c for c in eu if c != "Switzerland"] + ["Germany", "Ireland", "Poland", "Romania"], mp=8, n=5)
    else:
        raise SystemExit("unknown plan " + name)
    return P

def raw_rows(start, limit):
    """Agencies already fetched that fit a page, as rows for append_rows, from line `start` of the raw file."""
    with open(RAW, encoding="utf-8") as f:
        lines = f.read().split("\n")
    rows, i = [], start
    while i < len(lines) and len(rows) < limit:
        l = lines[i]; i += 1
        if not l.strip(): continue
        try: a = json.loads(l)
        except ValueError: continue
        opts, _top = slugs_for([tuple(c) for c in (a.get("cats") or [])], a.get("country") or "")
        if not opts: continue
        parts = [p.strip() for p in (a.get("address") or "").split(",")]
        city = parts[0] if len(parts) > 1 else ""
        rows.append({"slugs": [o[0] for o in opts], "company": a.get("name"), "website": a.get("website"),
                     "why_fit": lib.why(a.get("country") or "", lib.CAT_LABEL[opts[0][1]], city), "found_at": a.get("source_url")})
    return rows, i, len(lines)

def daily(n):
    """Add up to n companies: first the ones on pages already read, then new pages, a share for each target page."""
    lib.CAP = 10 ** 9          # the 250-per-page cap belonged to the first harvest; the send queue deals pages out by itself
    try: feed = json.load(open(FEED, encoding="utf-8"))
    except Exception: feed = {}
    def keep(): json.dump(feed, open(FEED, "w", encoding="utf-8"))
    written = 0
    off = int(feed.get("raw_offset", 0))
    while written < n:
        rows, off, total = raw_rows(off, 300)
        if rows:
            written += lib.append_rows(rows, label=None, cap=lib.CAP)["written"]
        feed["raw_offset"] = off; keep()
        if off >= total: break
    fetched = 0
    if written < n and os.path.exists(STOP):
        print("not fetching: Sortlist refused a request earlier (" + open(STOP).read().strip()
              + "). Nothing is retried until a person has looked and removed data/sortlist/sortlist_STOP.", flush=True)
    elif written < n:
        targets = [t for name in ("small", "big", "software", "europe") for t in plan(name, daily=True)]
        k = datetime.date.today().toordinal() % len(targets)     # a different target page goes first each day
        targets = targets[k:] + targets[:k]
        budget = {"left": n - written}
        allow = max(60, (n - written) // 8)
        state = load_state(); seen = seen_slugs()
        rawf = open(RAW, "a", encoding="utf-8")
        try:
            for target, groups, _mp in targets:
                if budget["left"] <= 0: break
                run_target(target, groups, 10 ** 6, seen, state, rawf, allow=allow, budget=budget)
        except Stop as e:
            print("STOPPED on bot wall / rate limit:", e, flush=True)
        finally:
            save_state(state); rawf.close()
        fetched = (n - written) - budget["left"]
        feed["raw_offset"] = sum(1 for _ in open(RAW, encoding="utf-8"))   # what this run fetched is written already
        keep()
    print(f"sortlist feed: {written + fetched} companies added ({written} from pages already read, {fetched} from new pages)", flush=True)

# ---- product listings ----------------------------------------------------------
# Sortlist also lists agencies by the product they work with ("HubSpot integration", "Odoo ERP"). Those go to the
# product-partner file (data/sponsor-directory-bulk.csv), which sponsor_prospects.py deals across the articles about
# that product, and not to a country calculator. Added on 7 Dec 2026, when the general listings had all been read.
#
#   python scripts/sortlist_feed.py --products      reads every listing below to its last page; a rerun continues
PRODUCTS = {
    "hubspot": ["hubspot-integration"], "salesforce": ["salesforce-consulting", "salesforce-integration"], "zoho": ["zoho-crm-consulting"],
    "dynamics": ["microsoft-dynamics-crm-consulting"], "odoo": ["odoo-erp", "odoo-crm"], "sap": ["sap-implementation"],
    "netsuite": ["netsuite-consulting"], "drupal": ["drupal-development"], "wix": ["wix-development"],
    "bigcommerce": ["bigcommerce-development"], "webflow": ["webflow-development"], "magento": ["magento-development"],
}
BULK = lib.DATA + "/sponsor-directory-bulk.csv"

def products():
    if os.path.exists(STOP): raise SystemExit("STOP marker present: " + open(STOP).read())
    import csv
    state = load_state()
    general = lib.read_out()[0]      # companies the general feed wrote: they keep the page they were given there
    mine, total = set(), {}
    f = open(BULK, "a", encoding="utf-8", newline="")
    w = csv.writer(f)
    try:
        for vendor, listings in PRODUCTS.items():
            for listing in listings:
                key = "com|" + listing
                if listing not in SM["com"]:
                    print(f"[{vendor}] {listing}: not in the public sitemap, skipped", flush=True); continue
                st = state.setdefault(key, {"page": 0})
                while not st.get("done"):
                    n = st["page"] + 1
                    url, pp = fetch(key, n)
                    time.sleep(PAUSE)
                    if pp is None:
                        st["done"] = True; save_state(state); break
                    ags, records = parse(pp, url)
                    cand = []
                    for a in ags:
                        h, _why = lib.pre_filter(a["name"], a["website"])   # name, own site, not already held by the sponsor lane
                        if not h: continue
                        k = lib.domain_key(h)
                        if k in general or lib.reg_domain(k) in general or k in mine: continue
                        cand.append((h, a))
                    res = lib.dns_check([h for h, _ in cand])
                    rows = []
                    for h, a in cand:
                        good = res.get(h)
                        if not good: continue
                        k = lib.domain_key(good)
                        if k in mine or k in general or lib.is_known(good): continue
                        mine.update((k, lib.domain_key(h)))
                        parts = [p.strip() for p in (a["address"] or "").split(",")]
                        country = lib.norm_country(parts[-1]) if parts and parts[-1] else ""
                        rows.append([vendor, lib.clean_name(a["name"]), "https://" + good, "", country, url])
                    w.writerows(rows); f.flush()
                    total[vendor] = total.get(vendor, 0) + len(rows)
                    st["page"] = n; st["records"] = records
                    last = max(1, math.ceil(records / 20)) if records else 1
                    print(f"[{vendor}] {listing} p{n}/{last} agencies={len(ags)} new={len(rows)}", flush=True)
                    if n >= last or not ags: st["done"] = True
                    save_state(state)
    except Stop as e:
        print("STOPPED on bot wall / rate limit:", e, flush=True)
    finally:
        f.close(); lib.dns_save(); save_state(state)
    print("product listings: " + (", ".join(f"{v} {n}" for v, n in total.items()) or "nothing new")
          + f" | {sum(total.values())} companies added to the partner file", flush=True)

if __name__ == "__main__":
    if "--products" in sys.argv:
        products()
        raise SystemExit(0)
    if "--daily" in sys.argv:
        daily(int(sys.argv[sys.argv.index("--daily") + 1]))
        raise SystemExit(0)
    if os.path.exists(STOP): raise SystemExit("STOP marker present: " + open(STOP).read())
    state = load_state(); seen = seen_slugs()
    rawf = open(RAW, "a", encoding="utf-8")
    try:
        for name in sys.argv[1:]:
            for target, groups, mp in plan(name):
                print(f"=== {name} :: {target} :: {sum(len(g) for g in groups)} paths", flush=True)
                run_target(target, groups, mp, seen, state, rawf)
    except Stop as e:
        print("STOPPED on bot wall / rate limit:", e, flush=True)
    finally:
        save_state(state); rawf.close()
        print("counts", json.dumps(lib.counts(), indent=0), flush=True)
