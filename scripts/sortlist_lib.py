# Shared helpers for sortlist_feed.py: host normalisation, own-site filter, known-domain skip,
# DNS check, page caps, and a locked append to the single output CSV.
# Written on 4 Dec 2026 for a one-off harvest (scratchpad harvest_n3) and moved here the same day so the daily lane
# can keep the sponsor queue fed. Its working files live in data/sortlist/, which is not committed.
import csv, glob, json, os, re, socket, time, unicodedata, html
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data").replace("\\", "/")
BASE = DATA + "/sortlist"
KNOWN_FILE = BASE + "/known-domains.txt"
OUT = DATA + "/sponsor-prospects-dev-country.csv"
LOCK = BASE + "/out.lock"
DNS_CACHE = BASE + "/dns_cache.json"
HEADER = ["page_slug", "company", "website", "partner_status", "why_fit", "contact_name", "contact_email", "found_at", "marketing_signal"]
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
CAP = 250

SLUGS = [
    "website-cost-calculator-usa", "website-cost-calculator-uk", "website-cost-calculator-australia", "website-cost-calculator-germany",
    "website-cost-calculator-netherlands", "website-cost-calculator-ireland", "website-cost-calculator-poland", "website-cost-calculator-romania",
    "website-cost-calculator-india", "website-cost-calculator-pakistan", "website-cost-calculator-europe",
    "app-development-cost-calculator-usa", "app-development-cost-calculator-uk", "app-development-cost-calculator-australia",
    "app-development-cost-calculator-netherlands", "app-development-cost-calculator-india", "app-development-cost-calculator-europe",
    "software-development-cost-calculator", "software-development-cost-calculator-europe", "nearshore-software-development-rates-calculator",
    "offshore-software-development-rates-calculator",
    "ecommerce-website-cost-calculator-usa", "ecommerce-website-cost-calculator-uk", "ecommerce-website-cost-calculator-australia",
    "ecommerce-website-cost-calculator-netherlands", "ecommerce-website-cost-calculator-switzerland", "ecommerce-website-cost-calculator-europe",
    "wordpress-vs-drupal-cost-2026", "wordpress-membership-site-cost-2026", "wp-engine-cost-2026", "website-maintenance-cost-2026",
]

# ---- country -> page mapping -------------------------------------------------
NORDICS = ["Sweden", "Denmark", "Norway", "Finland", "Iceland"]
EU_OTHER = ["France", "Spain", "Italy", "Belgium", "Portugal", "Austria", "Switzerland"] + NORDICS   # the list given in the brief
LATAM = ["Argentina", "Brazil", "Colombia", "Mexico", "Chile", "Uruguay", "Peru", "Costa Rica", "Ecuador", "Bolivia", "Paraguay",
         "Panama", "Guatemala", "Dominican Republic", "El Salvador", "Honduras", "Nicaragua", "Venezuela"]
WEB = {"United States": "usa", "United Kingdom": "uk", "Australia": "australia", "Germany": "germany", "Netherlands": "netherlands",
       "Ireland": "ireland", "Poland": "poland", "Romania": "romania", "India": "india", "Pakistan": "pakistan"}
for c in EU_OTHER: WEB[c] = "europe"
APP = {"United States": "usa", "United Kingdom": "uk", "Australia": "australia", "Netherlands": "netherlands", "India": "india"}
for c in EU_OTHER + ["Germany", "Ireland", "Poland", "Romania"]: APP[c] = "europe"
ECOM = {"United States": "usa", "United Kingdom": "uk", "Australia": "australia", "Netherlands": "netherlands", "Switzerland": "switzerland"}
for c in ["France", "Spain", "Italy", "Belgium", "Portugal", "Austria"] + NORDICS + ["Germany", "Ireland", "Poland", "Romania"]: ECOM[c] = "europe"
SW = {"United States": "software-development-cost-calculator", "Canada": "software-development-cost-calculator"}
for c in ["United Kingdom", "Ireland", "Germany", "Netherlands", "France", "Belgium", "Luxembourg", "Spain", "Italy", "Austria", "Switzerland"] + NORDICS:
    SW[c] = "software-development-cost-calculator-europe"
for c in ["Poland", "Romania", "Ukraine", "Bulgaria", "Portugal"] + LATAM:
    SW[c] = "nearshore-software-development-rates-calculator"
for c in ["India", "Pakistan", "Vietnam", "Philippines"]:
    SW[c] = "offshore-software-development-rates-calculator"

COUNTRY_ALIASES = {
    "usa": "United States", "us": "United States", "u.s.": "United States", "u.s.a.": "United States", "united states of america": "United States",
    "america": "United States", "uk": "United Kingdom", "u.k.": "United Kingdom", "england": "United Kingdom", "scotland": "United Kingdom",
    "wales": "United Kingdom", "northern ireland": "United Kingdom", "great britain": "United Kingdom", "britain": "United Kingdom",
    "the netherlands": "Netherlands", "holland": "Netherlands", "nederland": "Netherlands", "deutschland": "Germany", "españa": "Spain",
    "espana": "Spain", "italia": "Italy", "belgië": "Belgium", "belgique": "Belgium", "schweiz": "Switzerland", "suisse": "Switzerland",
    "österreich": "Austria", "polska": "Poland", "românia": "Romania", "viet nam": "Vietnam", "czechia": "Czech Republic", "brasil": "Brazil",
    "méxico": "Mexico", "republic of ireland": "Ireland", "türkiye": "Turkey",
}
SHORT = {"United States": "USA", "United Kingdom": "UK"}

def norm_country(c):
    c = clean(c)
    return COUNTRY_ALIASES.get(c.lower(), c)

def page_for(cat, country):
    """cat in web/app/ecom/sw -> page slug or None."""
    if cat == "web":
        k = WEB.get(country); return "website-cost-calculator-" + k if k else None
    if cat == "app":
        k = APP.get(country); return "app-development-cost-calculator-" + k if k else None
    if cat == "ecom":
        k = ECOM.get(country); return "ecommerce-website-cost-calculator-" + k if k else None
    if cat == "sw":
        return SW.get(country)
    return None

CAT_LABEL = {"web": "web design agency", "app": "mobile app development agency", "ecom": "ecommerce agency", "sw": "software development company"}

def why(country, label, city=""):
    c = SHORT.get(country, country)
    base = f"{c} {label}".strip()
    city = clean(city)
    if city and city.lower() != country.lower():
        w = f"{base} ({city})"
        if len(w.split()) <= 8: return w
    return " ".join(base.split()[:8])

# ---- host helpers --------------------------------------------------------------
NOT_OWN_SUFFIX = (
    "wix.com", "wixsite.com", "wixstudio.com", "wixstudio.io", "editorx.io", "squarespace.com", "sqsp.com", "bubble.io", "bubbleapps.io",
    "facebook.com", "fb.com", "fb.me", "instagram.com", "linkedin.com", "twitter.com", "x.com", "youtube.com", "youtu.be", "tiktok.com", "pinterest.com",
    "behance.net", "dribbble.com", "github.com", "github.io", "medium.com", "t.me", "wa.me", "whatsapp.com", "threads.net", "threads.com", "bsky.app",
    "linktr.ee", "linktree.com", "bio.link", "beacons.ai", "carrd.co", "about.me", "taplink.cc", "lnk.bio", "bit.ly", "tinyurl.com", "goo.gl", "g.page", "g.co",
    "calendly.com", "cal.com", "tidycal.com", "hubspot.com", "typeform.com", "notion.site", "notion.so", "google.com", "apple.com",
    "upwork.com", "fiverr.com", "freelancer.com", "toptal.com", "99designs.com", "codeable.io", "clutch.co", "goodfirms.co", "designrush.com", "sortlist.com",
    "sortlist.co.uk", "sortlist.fr", "sortlist.be", "sortlist.nl", "sortlist.de", "sortlist.es", "sortlist.it", "sortlist.ch", "sortlist.us",
    "wordpress.com", "wordpress.org", "woocommerce.com", "woo.com", "automattic.com", "shopify.com", "myshopify.com", "webflow.io", "webflow.com",
    "framer.website", "framer.app", "framer.com", "framer.ai",
    "weebly.com", "godaddysites.com", "godaddy.com", "site123.me", "webnode.com", "jimdosite.com", "jimdofree.com", "blogspot.com", "tumblr.com", "substack.com",
    "canva.site", "canva.com", "softr.app", "glideapp.io", "vercel.app", "netlify.app", "herokuapp.com", "pages.dev", "web.app", "firebaseapp.com",
    "mailchi.mp", "gumroad.com", "etsy.com", "amazon.com", "paypal.com", "paypal.me", "stripe.com", "trustpilot.com", "yelp.com", "crunchbase.com", "producthunt.com",
    "zoom.us", "skype.com", "discord.gg", "discord.com", "slack.com", "telegram.me", "vimeo.com", "loom.com", "figma.com", "airtable.com", "zapier.com",
    "contra.com", "malt.fr", "malt.com", "codementor.io", "thumbtack.com", "bark.com", "yellowpages.com",
    "business.site", "mystrikingly.com", "strikingly.com", "webador.com", "ueniweb.com", "odoo.com", "zyrosite.com", "hostingersite.com", "square.site",
    "mailchimpsites.com", "myportfolio.com", "cargo.site", "format.com", "lovable.app", "replit.app", "glide.page", "super.site", "typedream.app", "t.co",
    "wa.link", "msha.ke", "campsite.bio", "solo.to", "flow.page", "stan.store", "tap.bio", "bento.me", "read.cv", "peerlist.io", "forms.gle", "twitch.tv",
    "patreon.com", "ko-fi.com", "buymeacoffee.com", "peopleperhour.com", "guru.com", "dev.to", "hashnode.dev", "gitlab.io", "gitbook.io", "hs-sites.com",
    "systeme.io", "kajabi.com", "mykajabi.com", "teachable.com", "thinkific.com", "podia.com", "bigcartel.com", "ebay.com", "snapchat.com", "reddit.com",
    "quora.com", "vk.com", "line.me", "messenger.com", "m.me", "telegram.org", "microsoft.com", "office.com", "sharepoint.com", "outlook.com", "live.com",
    "yahoo.com", "gmail.com", "proton.me", "icloud.com", "dropbox.com", "wetransfer.com", "issuu.com", "adobe.com", "artstation.com", "flickr.com",
    "wistia.com", "soundcloud.com", "spotify.com", "g2.com", "capterra.com", "glassdoor.com", "indeed.com", "tripadvisor.com", "bbb.org", "houzz.com",
    "angi.com", "upcity.com", "expertise.com", "themanifest.com", "topdevelopers.co", "techbehemoths.com", "semrush.com", "wpcomstaging.com",
    "wpengine.com", "wpenginepowered.com", "kinsta.cloud", "kinsta.com", "pantheonsite.io", "pantheon.io", "acquia.com", "drupal.org", "myshopify.io",
    "ecwid.com", "company.site", "tilda.ws", "jimdo.com", "site.pro", "yolasite.com", "webs.com", "booking.com", "mydurable.com", "durable.co",
    "hubspot.net", "hs-sites-eu1.com", "hubspotpagebuilder.com", "learndash.com", "lifterlms.com", "memberpress.com", "buddyboss.com", "paidmembershipspro.com",
    "elementor.com", "elementor.cloud", "plus.google.com", "maps.app.goo.gl", "apps.apple.com", "play.google.com", "wa.me", "archive.org", "europa.eu",
)
MULTI_TLD = ("co.uk", "org.uk", "com.au", "net.au", "org.au", "co.nz", "co.za", "com.br", "com.mx", "co.in", "com.ar", "com.co", "com.tr", "co.jp", "com.sg",
             "com.hk", "co.il", "com.ua", "com.pl", "co.kr", "com.my", "com.ph", "com.pk", "com.ng", "co.ke", "com.eg", "com.sa", "com.pe", "com.ec", "com.uy",
             "com.py", "com.bo", "com.ve", "com.do", "com.gt", "com.pa", "co.cr", "com.cy", "com.mt", "com.tw", "com.cn", "com.vn", "co.th", "co.id", "com.bd",
             "com.np", "com.lk", "ne.jp", "or.jp", "ac.uk", "me.uk", "ltd.uk", "com.es", "com.pt", "com.gr", "com.ro", "co.at", "or.at", "com.de", "co.com",
             "com.qa", "com.kw", "com.bh", "com.om", "com.jo", "com.lb", "com.gh", "co.ug", "co.tz", "co.zw", "com.et", "com.na", "co.bw", "net.in", "org.in",
             "net.pl", "edu.pl", "net.br", "com.cr", "net.ua", "org.ua", "in.ua", "kiev.ua", "net.pk", "org.pk", "net.ph", "net.vn", "edu.vn", "com.fj", "com.jm")

def host_of(url):
    if not url: return ""
    u = str(url).strip().strip('"\'<>').replace("\\", "/")
    u = re.sub(r"\s+", "", u)
    if not u: return ""
    if u.startswith("//"): u = "https:" + u
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", u): u = "https://" + u
    try: p = urlparse(u)
    except Exception: return ""
    if p.scheme not in ("http", "https"): return ""
    h = (p.hostname or "").lower().strip(".")
    if not h or "." not in h or "@" in h: return ""
    if not re.match(r"^[a-z0-9.-]+$", h):
        try: h = h.encode("idna").decode("ascii")
        except Exception: return ""
    if re.match(r"^\d+\.\d+\.\d+\.\d+$", h): return ""
    tld = h.rsplit(".", 1)[-1]
    if not re.match(r"^([a-z]{2,24}|xn--[a-z0-9-]+)$", tld): return ""
    return h

def domain_key(host): return host[4:] if host.startswith("www.") else host

def is_own_site(host):
    k = domain_key(host)
    for s in NOT_OWN_SUFFIX:
        if k == s or k.endswith("." + s): return False
    return True

def reg_domain(k):
    parts = k.split(".")
    if len(parts) <= 2: return k
    last2 = ".".join(parts[-2:])
    if last2 in MULTI_TLD: return ".".join(parts[-3:])
    return last2

_known = None
def load_known():
    global _known
    if _known is None:
        _known = set()
        if os.path.exists(KNOWN_FILE):
            _known = {l.strip().lower().lstrip(".") for l in open(KNOWN_FILE, encoding="utf-8") if l.strip()}
        # every company the sponsor lane already holds, whichever list it came from (the seed file above is the
        # state of 4 Dec 2026; these files are today's)
        for path in [DATA + "/sponsor-prospects.csv"] + glob.glob(DATA + "/sponsor-prospects-*.csv") + glob.glob(DATA + "/sponsor-directory-*.csv"):
            if os.path.abspath(path) == os.path.abspath(OUT):
                continue  # the output file is checked row by row in read_out()
            try:
                with open(path, encoding="utf-8", newline="") as f:
                    for r in csv.DictReader(f):
                        h = host_of(r.get("website") or "")
                        if h: _known.add(domain_key(h))
            except OSError:
                pass
        _known |= {k[4:] for k in _known if k.startswith("www.")}
    return _known

def is_known(host):
    kn = load_known(); k = domain_key(host)
    return k in kn or reg_domain(k) in kn

# ---- text helpers --------------------------------------------------------------
def clean(s):
    s = html.unescape(str(s or ""))
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()

_EMO = re.compile("[\U0001F000-\U0001FAFF\U00002190-\U000021FF\U00002300-\U000027BF\U00002900-\U00002BFF\U0000FE00-\U0000FE0F\U0000200B-\U0000200F\U000020E3\U00003030\U0000303D\U00003297\U00003299\U000E0020-\U000E007F]")
_DESC = re.compile(r"\b(agency|agentur|agence|agencia|bureau|digital|web|website|marketing|design|development|developer|developers|software|solutions|"
                   r"studio|seo|branding|consult\w*|services|company|experts?|apps?|e-?commerce|shopify|wordpress|technolog\w*|creative|it|ai|online|"
                   r"your|we|the|for|and|in|of|best|top|leading|award|full|custom)\b", re.I)

def clean_name(n):
    n = clean(n)
    n = _EMO.sub("", n)
    n = "".join(ch for ch in n if unicodedata.category(ch) not in ("So", "Sk", "Cs", "Co", "Cn"))
    n = n.replace("®", "").replace("™", "").replace("©", "")
    n = re.sub(r"\s+", " ", n).strip(" -|–—·•:,;/")
    # cut "Name | tagline", "Name - tagline", "Name: tagline" when the tail reads like a description
    for sep in (" | ", " – ", " — ", " - ", " : ", ": ", " • ", " · ", " // ", " / "):
        if sep in n:
            head, tail = n.split(sep, 1)
            head = head.strip(" -|–—·•:,;/")
            if len(head) >= 2 and (_DESC.search(tail) or len(tail.split()) >= 3):
                n = head
    n = re.sub(r"\s+", " ", n).strip(" -|–—·•:,;/")
    return n

def name_ok(n):
    if not n or len(n) < 2 or len(n) > 70: return False
    if re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", n): return False
    if re.search(r"\+?\d[\d\s().-]{7,}\d", n): return False          # phone number in the name
    if not re.search(r"[A-Za-zÀ-ɏ0-9]", n): return False
    return True

# ---- DNS -------------------------------------------------------------------------
_dns = None
def _dns_load():
    global _dns
    if _dns is None:
        try: _dns = json.load(open(DNS_CACHE, encoding="utf-8"))
        except Exception: _dns = {}
    return _dns

def _resolve(h):
    for cand in (h, ("www." + h) if not h.startswith("www.") else h[4:]):
        for attempt in range(2):
            try:
                socket.getaddrinfo(cand, 443, proto=socket.IPPROTO_TCP)
                return h, cand
            except socket.gaierror:
                continue
            except Exception:
                continue
    return h, None

def dns_check(hosts):
    """returns {host: resolved_host_or_None}; cached in-process only for positives."""
    cache = _dns_load()
    todo = sorted({h for h in hosts if h not in cache})
    if todo:
        socket.setdefaulttimeout(8)
        with ThreadPoolExecutor(16) as ex:
            for h, cand in ex.map(_resolve, todo):
                cache[h] = cand
    return {h: cache.get(h) for h in hosts}

def dns_save():
    if _dns is not None:
        tmp = DNS_CACHE + ".tmp"
        json.dump(_dns, open(tmp, "w", encoding="utf-8"))
        os.replace(tmp, DNS_CACHE)

# ---- output ----------------------------------------------------------------------
class Lock:
    def __enter__(self):
        t0 = time.time()
        while True:
            try:
                self.fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self.fd, str(os.getpid()).encode()); return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(LOCK) > 120: os.remove(LOCK); continue
                except OSError: pass
                if time.time() - t0 > 180: raise
                time.sleep(0.2)
    def __exit__(self, *a):
        try: os.close(self.fd)
        finally:
            try: os.remove(LOCK)
            except OSError: pass

def read_out():
    """returns (set of domain keys + registrable domains already written, {slug: count})."""
    keys, counts = set(), {}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                k = domain_key(host_of(r["website"]))
                keys.add(k); keys.add(reg_domain(k))
                counts[r["page_slug"]] = counts.get(r["page_slug"], 0) + 1
    return keys, counts

def counts():
    return read_out()[1]

def pre_filter(name, website):
    """returns (host, reason). host '' when rejected before DNS."""
    nm = clean_name(name)
    if not name_ok(nm): return "", "bad_name"
    h = host_of(website)
    if not h: return "", "no_site"
    if not is_own_site(h): return "", "not_own"
    if is_known(h): return "", "known"
    return h, ""

def append_rows(rows, label="", cap=CAP):
    """rows: list of dicts {slugs:[preferred page slugs in order], company, website, why_fit, found_at}.
    Applies: name/site filter, known skip, global dedupe, DNS check, per-page cap. Appends under a lock."""
    st = {"in": len(rows), "bad_name": 0, "no_site": 0, "not_own": 0, "known": 0, "dup": 0, "dns_fail": 0, "full": 0, "written": 0}
    cand = []
    for r in rows:
        h, why_not = pre_filter(r.get("company"), r.get("website"))
        if not h: st[why_not] += 1; continue
        cand.append((h, r))
    res = dns_check([h for h, _ in cand])
    dns_save()
    with Lock():
        have, cnt = read_out()
        new_file = not os.path.exists(OUT)
        out = []
        for h, r in cand:
            good = res.get(h)
            if not good: st["dns_fail"] += 1; continue
            k = domain_key(good); rd = reg_domain(k)
            k0 = domain_key(h)
            if k in have or rd in have or k0 in have: st["dup"] += 1; continue
            if is_known(good): st["known"] += 1; continue
            slug = None
            for s in r["slugs"]:
                if s and s in SLUGS and cnt.get(s, 0) < cap: slug = s; break
            if not slug: st["full"] += 1; continue
            have.add(k); have.add(rd); have.add(k0)
            cnt[slug] = cnt.get(slug, 0) + 1
            out.append([slug, clean_name(r["company"]), "https://" + good, "", clean(r["why_fit"]), "", "", clean(r["found_at"]), ""])
        with open(OUT, "a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if new_file: w.writerow(HEADER)
            w.writerows(out)
        st["written"] = len(out)
    if label is not None:
        print(label, {k: v for k, v in st.items() if v}, flush=True)
    return st
