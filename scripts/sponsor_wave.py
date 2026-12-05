# -*- coding: utf-8 -*-
"""Mailbox check -> send list -> publish -> send, in waves, as one process that can be stopped.

  python scripts/sponsor_wave.py [--wave 1500] [--workers 6] [--step 300]

Each wave: ask the mail servers about the next companies in the csv that were never asked (sponsor_verify.py
--from-csv), rebuild the send list with the confirmed mailboxes only (sponsor_export.py), commit and push it so the
offers route sees it, wait until the route's queue shows them, then send in checked steps (sponsor_extra.py, which
stops by itself on bounces or spam complaints). Ends when nobody is left to ask, when port 25 is closed, when the
sender's safety rule stops it, or when the stop file exists.

To stop it: create data/.sponsor-wave.stop (looked at before every step) AND end the process by its id. On this PC the
stop tool of a background shell leaves child processes running: on 5 Dec 2026 two "stopped" shell loops went on for
hours, and one of them sent 300 offers. That is why this is a single Python process and not a shell loop.
"""
import datetime, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = os.path.dirname(HERE)
SITE = r'C:\Users\Flo\Downloads\scopebit'
STOP = os.path.join(OPS, 'data', '.sponsor-wave.stop')
LOG = os.path.join(OPS, 'data', 'sponsor-wave.log')
LIST = 'src/data/sponsor-prospects.json'


def log(msg):
    line = f'{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {msg}'
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')
    print(line, flush=True)


def run(args, cwd=OPS, timeout=4 * 3600):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
    return (p.stdout or '') + (p.stderr or '')


def py(script, *args):
    return run([sys.executable, '-X', 'utf8', os.path.join('scripts', script), *args])


def stopped():
    if os.path.exists(STOP):
        log('stop file present: ending')
        return True
    return False


def queue():
    m = re.search(r"'queue': (\d+)", py('sponsor_run.py', '--dry', '--limit', '40000'))
    return int(m.group(1)) if m else -1


def arg(name, default):
    return int(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def main():
    wave, workers, step = arg('--wave', 1500), arg('--workers', 6), arg('--step', 300)
    log(f'start: waves of {wave}, {workers} mail servers at a time, sending in steps of {step} (pid {os.getpid()})')
    n = 0
    while not stopped():
        n += 1
        v = py('sponsor_verify.py', '--from-csv', '--next', str(wave), '--workers', str(workers))
        vline = ' | '.join(l.strip() for l in v.split('\n') if l.startswith(('in the csv', 'verify:')))
        log(f'wave {n} mailbox check: {vline or v.strip()[-200:]}')
        if 'not possible' in v or 'port 25 closed' in v:
            log('port 25 is closed again: nothing more can be confirmed; ending'); break
        asked = re.search(r'asking (\d+) now', v)
        asked = int(asked.group(1)) if asked else 0
        if stopped(): break
        hold = sys.argv[sys.argv.index('--hold-providers') + 1] if '--hold-providers' in sys.argv else ''
        e = py('sponsor_export.py', *(['--hold-providers', hold] if hold else []))
        log('send list: ' + ' | '.join(l.strip()[:230] for l in e.split('\n') if l.startswith(('json:', 'not written to yet'))))
        if 'json:' not in e:
            log('export failed: ' + e.strip()[-300:]); break
        run(['git', 'add', '--', LIST], cwd=SITE)
        if run(['git', 'diff', '--cached', '--name-only', '--', LIST], cwd=SITE).strip():
            run(['git', 'commit', '-q', '-m', 'Sponsor send list: more companies with a confirmed mailbox', '--', LIST], cwd=SITE)
            out = run(['git', 'push', '-q', 'origin', 'HEAD'], cwd=SITE)
            log('send list pushed' + (': ' + out.strip()[-160:] if out.strip() else ''))
            before, q = queue(), -1
            for _ in range(24):          # the deploy takes a minute or two; the queue changes when it is live
                time.sleep(15)
                q = queue()
                if q != before and q >= 0:
                    time.sleep(20); q = queue(); break
        else:
            q = queue()
        log(f'live queue: {q}')
        if stopped(): break
        if q > 0:
            s = py('sponsor_extra.py', '--more', str(q), '--step', str(step), '--no-verify')
            tail = [l.strip() for l in s.split('\n') if l.strip()][-3:]
            log('sent: ' + ' | '.join(t[:260] for t in tail))
            if re.search(r'(?m)^stopped: (this step bounced|.*marked a message as spam|bounces above|another run)', s):
                log('the sender stopped on a safety rule: nothing more goes out until someone has looked'); break
        if asked == 0:
            log('nobody left to ask: done'); break
    log('end')


if __name__ == '__main__':
    main()
