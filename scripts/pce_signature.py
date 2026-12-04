# -*- coding: utf-8 -*-
"""The signature every mail from hello@projectcostestimator.com ends with, and the HTML version of a plain-text body.

  from pce_signature import with_signature
  text, html = with_signature(body)      # body = the message as written, ending "Florin Florea / founder, Project Cost Estimator"

Owner, 4 Dec 2026: "fa si tu o semnatura profesionista, nu mizeria de acum", then picked the design himself from
three ("2 · Card cu buton"): a bordered card with the logo, name and role, one line on what the site is, a button
to the site, the address underneath. The HTML of the card is in pce_signature.html next to this file; the same
block is in scopebit/src/lib/sponsorSignature.ts for the offers. Keep the two in step.
Table layout and inline styles only, because that is what mail programs render.

  python scripts/pce_signature.py --preview out.html     writes a sample message to look at in a browser
"""
import html as _html, os, re, sys

PLAIN_SIG = re.compile(r'\s*Florin Florea\s*\n\s*founder, Project Cost Estimator\s*$', re.I)
SIG_TEXT = 'Florin Florea\nFounder, Project Cost Estimator\nprojectcostestimator.com'
FONT = "font-family:Arial,Helvetica,sans-serif"
SIG_HTML = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pce_signature.html'), encoding='utf-8').read().strip()
URL = re.compile(r'(https?://[^\s<>"]+[^\s<>".,;:!?)])')


def _paragraphs(text):
    out = []
    for block in re.split(r'\n\s*\n', text.strip()):
        esc = _html.escape(block, quote=False)
        esc = URL.sub(lambda m: f'<a href="{m.group(1)}" style="color:#4f46e5;">{m.group(1)}</a>', esc)
        out.append(f'<p style="margin:0 0 14px 0;">{esc.replace(chr(10), "<br>")}</p>')
    return '\n'.join(out)


def with_signature(body):
    """-> (plain text, html). A body without the standard two-line ending is sent as it is, with the signature added."""
    main = PLAIN_SIG.sub('', body.rstrip())
    text = main + '\n\n' + SIG_TEXT + '\n'
    html = (f'<div style="{FONT};font-size:14px;line-height:22px;color:#1f2937;max-width:600px;">\n'
            f'{_paragraphs(main)}\n{SIG_HTML}\n</div>')
    return text, html


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sample = ("Hi Orsi,\n\nThanks for confirming. The price is $500 for 12 months, a flat fee with nothing else. If you prefer a shorter trial, it is $250 for 6 months.\n\n"
              "A live example of a card is here: https://projectcostestimator.com/blog/klaviyo-cost-2026\n\nFlorin Florea\nfounder, Project Cost Estimator")
    t, h = with_signature(sample)
    if '--preview' in sys.argv:
        open(sys.argv[sys.argv.index('--preview') + 1], 'w', encoding='utf-8').write('<!doctype html><meta charset="utf-8"><body style="margin:24px;background:#ffffff;">' + h + '</body>')
    print(t)
