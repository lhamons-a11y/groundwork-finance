"""The watcher's daily email to Rob (gw 2.0/UPDATES_AND_WATCH.md W10, Rob 2026-11-20).

    python scripts/watch/mail.py send       (the runner, once a day at 08:00, after the morning review)
    python scripts/watch/mail.py show       (prints today's digest; sends nothing)

Builds the day's digest from what the watcher recorded - new and regressed findings first, then what is still open,
what was fixed, the bench's day, the night's hunt and performance numbers, and the morning review (Layer 2) if it
wrote one - and hands it to the website's server over one SSH connection. The server's own script
(Website/watch_mail.py) sends it from hello@groundworkfinance.app to rob@groundworkfinance.app; both are fixed there,
and nothing here can send mail anywhere else. The bench's data is made up; no person's data is in it.
"""
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

WATCH = Path(os.environ.get('GW_WATCH_HOME', Path.home() / 'GroundworkWatch'))
SSH = ['ssh', '-i', str(Path.home() / '.ssh' / 'groundwork_do'), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=30',
       'root@68.183.114.132', 'python3 /var/www/groundwork/watch_mail.py']


def _json(p, default):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def digest(today=None):
    today = today or date.today()
    since = (datetime.now() - timedelta(hours=24)).isoformat(timespec='seconds')
    f = _json(WATCH / 'findings.json', {})
    regressed = [v for v in f.values() if v.get('status') == 'open' and v.get('regressed')]
    new = [v for v in f.values() if v.get('status') == 'open' and v.get('first', '') >= since and not v.get('regressed')]
    still = [v for v in f.values() if v.get('status') == 'open' and v not in regressed and v not in new]
    fixed = [v for v in f.values() if v.get('status') == 'resolved' and (v.get('resolved') or '') >= since]
    log = (WATCH / 'runner.log').read_text().splitlines() if (WATCH / 'runner.log').exists() else []
    recent = [ln for ln in log if ln[:19] >= since]
    gate = next((ln[20:] for ln in reversed(log) if ' gate ' in ln[:30] or ln[20:].startswith('gate ')), 'no gate run yet')
    gate_bad = bool(re.search(r'[1-9]\d* failed|did not finish', gate))
    perf = (_json(WATCH / 'perf' / 'history.json', []) or [None])[-1]
    bench = [ln[20:] for ln in recent if ln[20:].startswith(('bench', 'hunt'))]
    review = WATCH / 'review' / f'{today.isoformat()}.md'

    security = [v for v in regressed + new if str(v.get('check', '')).startswith('SECURITY:')]
    urgent = bool(regressed) or gate_bad or bool(security)
    subject = (('ACT NOW - ' if urgent else '') + f'Groundwork watcher, {today.strftime("%b %d")}: '
               f'{len(new)} new, {len(regressed)} regressed, {len(still)} still open, {len(fixed)} fixed')

    def block(title, items, fmt):
        return [f'{title} ({len(items)})'] + ([f'  - {fmt(v)}' for v in items] or ['  none']) + ['']

    one = lambda v: f"[{v.get('scope')}] {v.get('check')}\n      {str(v.get('detail'))[:400]}\n      first {v.get('first')}, seen {v.get('count')}x"
    # U6's weekly cycle (Rob 2026-11-20): the day's place in it, so the email reads in context
    cycle = {5: 'Saturday: collecting - the watcher runs the weekend; fixes start Monday.',
             6: 'Sunday: collecting - Monday is fix day.',
             0: "Monday: fix day - everything open below is this week's work.",
             1: "Tuesday: testing this week's fixes; anything new today gets fixed too.",
             2: "Wednesday: last day of testing before this week's update.",
             3: "Thursday: release day if the week's fixes held (or Friday).",
             4: "Friday: release day if it wasn't Thursday."}[today.weekday()]
    lines = [subject, '=' * min(len(subject), 100), cycle, '']
    if urgent:
        lines += ['Needs you soon: ' + (f'{len(security)} new security finding(s). ' if security else '')
                  + ('a fixed problem came back. ' if regressed else '')
                  + ('the release gate is failing on master.' if gate_bad else ''), '']
    lines += block('Came back after being fixed (regressed)', regressed, one)
    lines += block('New in the last 24 hours', new, one)
    lines += block('Fixed in the last 24 hours', fixed, lambda v: f"[{v.get('scope')}] {v.get('check')}")
    lines += [f'Release gate (latest): {gate}', '']
    if perf:
        lines += ['Performance (last night, on master ' + str(perf.get('commit')) + ')',
                  f"  start-up {perf.get('start_s')}s; idle dev server {round((perf.get('idle_cpu') or 0) * 100, 2)}% of a CPU, "
                  f"{perf.get('idle_mb')} MB",
                  (f"  installed app, open and idle: {round((perf.get('app_idle_cpu') or 0) * 100, 2)}% of a CPU, "
                   f"{perf.get('app_mb')} MB" if perf.get('app_mb') is not None else '  installed app: not open during the run'),
                  '  slowest answers: ' + ', '.join(f'{p} {s * 1000:.0f} ms' for p, s in perf.get('slowest') or []), '']
    lines += ['The bench, last 24 hours'] + ([f'  {b}' for b in bench] or ['  no sessions']) + ['']
    lines += block('Still open from earlier', still, lambda v: f"[{v.get('scope')}] {v.get('check')} (since {v.get('first', '')[:10]})")
    lines += ['Morning review (Claude)', review.read_text()[:20_000] if review.exists() else "  today's review hasn't written a summary yet", '']
    lines += ['--', 'From the resident watcher on the test Mac. Everything it uses is made-up data.',
              'Findings: ~/GroundworkWatch/findings.json   Status: python scripts/watch/runner.py status']
    return subject, '\n'.join(lines), urgent


def send():
    subject, text, _ = digest()
    r = subprocess.run(SSH, input=json.dumps({'subject': subject, 'text': text}), capture_output=True, text=True, timeout=120)
    return r.returncode == 0 and 'sent' in r.stdout, (r.stdout + r.stderr).strip()[-300:]


if __name__ == '__main__':
    cmd = (sys.argv[1:] or ['show'])[0]
    if cmd == 'send':
        ok, out = send()
        print(json.dumps({'sent': ok, 'server': out}))
    else:
        print(digest()[1])
