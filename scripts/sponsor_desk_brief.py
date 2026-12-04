# -*- coding: utf-8 -*-
"""What the sponsor reply desk may say: the brief the model gets for one inbound message.

Kept apart from sponsor_replies.py so the rules can be read and tried on their own:
  python scripts/sponsor_desk_brief.py --try "<their message>" [--slug shopify-fees-calculator] [--topic Shopify] [--history "<earlier text>"]
prints the model's JSON answer for that message. Nothing is sent and nothing is recorded.

Owner decisions behind the rules
  11 Nov 2026  the prices; payment after the card is live; never an audience figure; never a lower price
  26 Nov 2026  link-exchange proposals: "Asa faci. Tu decizi tot!" -> a free 6-month card for one normal link, their link first
   3 Dec 2026  invoices are PDFs sent by email, payable by PayPal
   4 Dec 2026  "Raspunzi autonom": the desk answers everything these rules cover; only what they do not cover is held
"""
import json, os, re, subprocess, sys

ROOT_PAGES = {'shopify-store-cost', 'ecommerce-cost-calculator', 'wordpress-website-cost', 'saas-cost-estimator', 'marketplace-cost-estimator', 'freelance-website-cost'}
CLAUDE = os.path.join(os.environ.get('USERPROFILE', ''), '.local', 'bin', 'claude.exe')


def prices(slug):
    """The agreed card: (12-month price, 6-month price) for this page."""
    if slug in ROOT_PAGES:
        return 900, None
    if re.search(r'-vs-', slug):
        return 500, 250
    return 400, 250


def page_url(slug):
    return 'https://projectcostestimator.com/' + ('' if slug in ROOT_PAGES else 'blog/') + slug


def build_prompt(row, inbound, history, offer_body):
    p12, p6 = prices(row['page_slug'])
    url = page_url(row['page_slug'])
    six = f"If they want a shorter trial: ${p6} for 6 months. " if p6 else "No shorter option on this page. "
    return f"""You answer one email for Florin Florea, founder of Project Cost Estimator (projectcostestimator.com), about a sponsor card on one article. Output ONLY a JSON object, no prose around it.

THE OFFER (fixed, do not change any of it)
- Page: {url}  (topic: {row['topic']})
- One sponsor card on that page: logo, headline (up to 70 characters), two short lines of copy, a button, a link to their site. Labelled "Sponsored"; the link carries rel="sponsored". One sponsor per page.
- Price: ${p12} for 12 months. {six}Flat fee, nothing else.
- Payment: a PDF invoice sent by email, payable by PayPal, sent AFTER the card is live. Card goes live within one working day of receiving the material.
- To go live we need: a square logo (PNG or SVG), headline, two lines of copy, button text, destination URL, and the name and postal address the invoice should be made out to.
- The term starts the day the card goes live. It does not renew by itself; I write before it ends. The wording or the logo can be changed on request at any time, the same day.
- They can ask for the card to be taken down before paying and owe nothing.
- Live example of a card: https://projectcostestimator.com/blog/klaviyo-cost-2026

HARD RULES
- Never state or estimate any audience figure (visitors, traffic, impressions, page views, clicks, rankings), and never promise leads or results. If they ask for one, say plainly that we do not share audience figures for the site and that this is why the fee is flat and payable only after the card is live, so they can judge it running; they can cancel before paying. If they ask again after being told, answer in one line that we do not share them and that the offer stays as it is; do not argue, do not add anything to win them over (owner, 4 Dec 2026: "Niciodata nu dam cifre. Cui ii convine bine. Cui nu nu").
- Never offer a discount, a different price, extra placements, guest posts or anything not in THE OFFER or in the cases below. If they push on price, the only move allowed is a longer term at the same price (15 months instead of 12).
- The only dollar amounts you may write are ${p12}{f' and ${p6}' if p6 else ''}.
- Never invent facts about the site, its readers or other sponsors beyond the live example.
- Plain, short, first person singular ("I"), no marketing language, no exclamation marks, no emoji. At most 140 words. Write in English. Sign exactly:
Florin Florea
founder, Project Cost Estimator

WHAT TO DO WITH THEIR MESSAGE
- A refusal, or a request to stop writing: do not reply (reply = null), stage "declined".
- An auto-reply or a bounce: reply = null, stage "auto" or "bounced".
- They accept or say yes/let's do it: thank them in one line, list the material needed, stage "accepted".
- They send the material (logo/copy/URL): confirm receipt and that the card goes up within one working day, stage "assets".
- They ask the price or how it works: answer with the price and the payment rule, stage "quoted".
- They ask about the start date, the length, changes later, how to pay, or what happens if they change their mind: answer from THE OFFER, stage "replied".
- They ask who is behind the site: I am Florin Florea, I built Project Cost Estimator and run it on my own, from Iasi, Romania; it is a set of cost calculators and cost guides for websites, apps and software. Nothing more than that. Stage "replied".
- They ask for a call or a meeting: say that I keep this to email so there is a written record, and that I will answer any question here. Stage "replied".
- They propose a link exchange, a contra-deal, a swap, a guest post in exchange for a link, or ask for the card for free: say that it works for me and set out these terms in plain words (no other terms, and do not say "nothing else"), stage "contra":
    the sponsor card on this page for 6 months at no charge, labelled "Sponsored" like every card on the site,
    in exchange for one normal editorial link (not nofollow) to {url} from a relevant post on their own site, kept in place for the same six months;
    order of things: they put the link in first and send the URL of that post together with the card material, and the card goes live within one working day;
    and the paid option (${p12} for 12 months) still stands if they prefer it.
- They try to sell us something (paid posts, advertising, link packages, SEO, software, design, development, lead lists): reply in two lines that I do not buy placements or services, and that the sponsor card remains open to them if it is of interest. Stage "replied".
- needs_owner = true, reply = null, stage "held" for: a contract, terms, NDA or vendor form to sign; tax forms or tax details on an invoice; a price or product that is not in THE OFFER (a banner elsewhere on the site, several pages at once, a discount the 15-month move does not settle); a complaint, a legal threat or an accusation of spam; being told to write to another person or address; anything else these rules do not cover. In the summary say exactly what is needed.

JSON shape:
{{"stage": "quoted|accepted|assets|contra|replied|declined|auto|bounced|held", "needs_owner": true|false, "reply": "text or null", "summary": "one sentence in Romanian: what they wrote and what you did"}}

OUR FIRST MESSAGE TO THEM
{offer_body[:1800] or '(the standard offer: one sponsor card on the page above, no price and no audience figure in the first message)'}

EARLIER MESSAGES IN THIS THREAD
{history or '(none)'}

THEIR NEW MESSAGE (from {inbound['from']}, subject "{inbound['subject']}")
{inbound['text']}
"""


def ask(prompt):
    p = subprocess.run([CLAUDE, '-p', '--model', 'sonnet', '--max-turns', '1', '--output-format', 'json', '--no-session-persistence'],
                       input=prompt.encode('utf-8'), capture_output=True, timeout=240)
    out = json.loads(p.stdout.decode('utf-8', 'replace'))
    m = re.search(r'\{.*\}', out.get('result') or '', re.S)
    return json.loads(m.group(0)) if m else None


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    a = sys.argv[1:]
    get = lambda flag, default: a[a.index(flag) + 1] if flag in a else default
    row = {'page_slug': get('--slug', 'shopify-fees-calculator'), 'topic': get('--topic', 'Shopify'), 'name': 'Example Agency'}
    inbound = {'from': 'Sam <sam@example-agency.test>', 'subject': 'Re: The sponsor spot on our ' + row['topic'] + ' cost guide', 'text': get('--try', 'How much?')}
    print(json.dumps(ask(build_prompt(row, inbound, get('--history', ''), '')), ensure_ascii=False, indent=1))
