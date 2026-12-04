"""The test bench stays inside its limits (gw 2.0/UPDATES_AND_WATCH.md Part 3, W5-W10, Rob 2026-11-20).

    T1  the bench refuses the real Groundwork folder; it and the performance run use their own data, vault entries and
        exports, and the performance run never goes online
    T2  every fact the bench checks is its own: what each line is and the bank's balance are decided in bench.py;
        Apple's on-device model supplies wording only, filtered to statement-like text
    T3  a fixed finding that comes back is marked regressed; a daytime session's finding stays open until the nightly
        hunt or a week unseen closes it
    T4  the day's email can go only to rob@groundworkfinance.app, from hello@groundworkfinance.app: both fixed in the
        server's script, nothing in the message can change them, and the Mac holds no mail key
    T5  the runner keeps the hours: the night 00:00-06:00 (gate again, resident, crawl, hunt, performance), bench
        sessions 07:00-23:00, the email once a day from 08:00
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path


def run(ctx):
    check = ctx.check
    base = Path(ctx.BASE)
    w = base / 'scripts' / 'watch'
    bench, perf, runner = (w / 'bench.py').read_text('utf-8'), (w / 'perf.py').read_text('utf-8'), (w / 'runner.py').read_text('utf-8')
    mail, srv = (w / 'mail.py').read_text('utf-8'), (base / 'Website' / 'watch_mail.py').read_text('utf-8')
    afm = (w / 'afm' / 'main.swift').read_text('utf-8')

    # T1
    env = {**os.environ, 'GW_WATCH_HOME': str(Path.home() / 'Library' / 'Application Support' / 'Groundwork')}
    r = subprocess.run([sys.executable, str(w / 'bench.py'), 'session'], capture_output=True, text=True, env=env, timeout=120)
    check(f's325 T1 the bench refuses the real Groundwork folder ({(r.stderr or r.stdout).strip()[-60:]})',
          r.returncode != 0 and 'refused' in (r.stderr + r.stdout))
    check('s325 T1 the bench and the performance run use their own data, vault entries and exports, and perf never goes online',
          "os.environ['GROUNDWORK_DATA_DIR'] = str(home / 'data')" in bench and "'Groundwork watch'" in bench
          and "GROUNDWORK_DATA_DIR=str(data), GROUNDWORK_VAULT_SERVICE='Groundwork watch'" in perf
          and "setattr(egress, name, _no_network)" in perf and 'shutil.copytree(src, dst)' in perf)

    # T2: the model's words go only into descriptions; kinds and balances are the bench's
    calls = re.findall(r"(?<!def )merchants\(home, [^)]*\)[^\n]*", bench)
    check(f's325 T2 every model word is a description, and the kind beside it is the bench\'s own ({len(calls)} uses)',
          calls and all(re.search(r"merchants\(home, [^)]*\), '(spending|refund|income)'\)", c) for c in calls)
          and "st['truth'][fid] = kind" in bench and "st['cents'][acct] += cents if typ == 'credit' else -cents" in bench
          and 'It only supplies WORDING' in afm and 're.fullmatch(' in bench)

    # T3
    with tempfile.TemporaryDirectory() as t:
        old = os.environ.get('GW_WATCH_HOME')
        os.environ['GW_WATCH_HOME'] = t
        sys.path.insert(0, str(w))
        try:
            import importlib
            import runner as R
            importlib.reload(R)
            R.record('gate', [('s999 a check', 'd')], 'a1', 'gate')
            R.record('gate', [], 'a2', 'gate')                       # fixed
            R.record('gate', [('s999 a check', 'd')], 'a3', 'gate')  # back
            reg = list(json.loads(Path(t, 'findings.json').read_text()).values())[0]
            R.record('bench', [('bench import: x read wrong', 'd')], 'b1', 'bench', resolve=False)
            R.record('bench', [], 'b2', 'bench', resolve=False)
            f = json.loads(Path(t, 'findings.json').read_text())
            b_open = [v for v in f.values() if v['scope'] == 'bench'][0]['status']
            for v in f.values():
                if v['scope'] == 'bench':
                    v['last'] = (datetime.now() - timedelta(days=8)).isoformat(timespec='seconds')
            Path(t, 'findings.json').write_text(json.dumps(f))
            R.record('bench', [], 'b3', 'bench', resolve=False)
            b_aged = [v for v in json.loads(Path(t, 'findings.json').read_text()).values() if v['scope'] == 'bench'][0]['status']
        finally:
            sys.path.remove(str(w))
            sys.modules.pop('runner', None)
            if old is None:
                os.environ.pop('GW_WATCH_HOME', None)
            else:
                os.environ['GW_WATCH_HOME'] = old
    check(f"s325 T3 a fixed finding that comes back is regressed; a session's finding waits for the hunt or a week "
          f"({reg.get('regressed')}, {reg.get('fixed_at_commit')}, {b_open}, {b_aged})",
          reg.get('regressed') is True and reg.get('fixed_at_commit') == 'a2' and reg['status'] == 'open'
          and b_open == 'open' and b_aged == 'resolved')

    # T4
    addrs = set(re.findall(r'[\w.+-]+@[\w-]+\.[\w.]+', srv))
    check(f's325 T4 the email goes only to rob@ from hello@, fixed in the server\'s script ({sorted(addrs)})',
          "FROM = ('hello@groundworkfinance.app'" in srv and "TO = ('rob@groundworkfinance.app'" in srv
          and addrs == {'hello@groundworkfinance.app', 'rob@groundworkfinance.app'}
          and srv.count("'to': [{'email': TO[0]") == 2 and srv.count("'email': FROM[0]") == 2   # Brevo and SendGrid
          and not re.search(r"msg\.get\('(to|from|cc|bcc|reply)", srv))
    check('s325 T4 the Mac holds no mail key and names no address: it hands the digest to the server\'s script',
          not re.search(r'[\w.+-]+@groundwork', mail.replace('rob@groundworkfinance.app', '').replace('hello@groundworkfinance.app', ''))
          and 'SENDGRID' not in mail and 'sendgrid' not in mail and "'python3 /var/www/groundwork/watch_mail.py'" in mail
          and 'smtplib' not in mail + runner and 'urlopen' not in mail)

    # T5
    check('s325 T5 the runner keeps the hours: the night 00:00-06:00, sessions 07:00-23:00, the email once from 08:00',
          "now.hour < 6" in runner and "7 <= now.hour < 23" in runner and "now.hour >= 8 and st.get('mailed')" in runner
          and "run_script('bench.py', ['hunt'], 'hunt', commit)" in runner and "run_script('perf.py', [], 'perf', commit)" in runner
          and "run_script('bench.py', ['session'], 'bench', commit, resolve=False" in runner)
    import importlib, sys as _s
    _s.path.insert(0, str(w))
    try:
        import runner as _R
        importlib.reload(_R)
        from datetime import datetime as _dt
        hours = [_R.free_hours(_dt(2026, 11, 23, 9)), _R.free_hours(_dt(2026, 11, 23, 16, 59)), _R.free_hours(_dt(2026, 11, 23, 17)),
                 _R.free_hours(_dt(2026, 11, 23, 8, 59)), _R.free_hours(_dt(2026, 11, 21, 12))]
    finally:
        _s.path.remove(str(w))
        _s.modules.pop('runner', None)
    check(f's325 T5 the free hours are Monday-Friday 09:00-17:00 only ({hours})',
          hours == [True, True, False, False, False] and "elif free_hours(now) and now.hour >= 12 and st.get('midday')" in runner)

    # T6 (W11): the security run stays inside its limits
    sec = (w / 'security.py').read_text('utf-8')
    env = {**os.environ, 'GW_WATCH_HOME': str(Path.home() / 'Library' / 'Application Support' / 'Groundwork')}
    r = subprocess.run([sys.executable, str(w / 'security.py')], capture_output=True, text=True, env=env, timeout=120)
    hosts = set(re.findall(r'https?://([a-z0-9.-]+)', sec)) - {'example.invalid', 'evil.example', '127.0.0.1'}
    check(f's325 T6 the security run refuses the real folder and reaches outside only to look at the website and OSV '
          f'({sorted(hosts)})',
          r.returncode != 0 and 'refused' in (r.stderr + r.stdout) and hosts <= {'groundworkfinance.app', 'api.osv.dev'}
          and 'shutil.rmtree(home, ignore_errors=True)' in sec and "'Groundwork watch'" in sec
          and "run_script('security.py', [], 'security', commit" in runner
          and "startswith('SECURITY:')" in (w / 'mail.py').read_text('utf-8'))
