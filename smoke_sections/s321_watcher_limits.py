"""The resident watcher stays inside its limits (gw 2.0/UPDATES_AND_WATCH.md Part 2, W1-W4 ruled 2026-11-19).

    W1  the resident household refuses the real Groundwork folder, and runs with its own vault entries and exports
    W2  the runner works only in ~/GroundworkWatch: its own copy of master, fetched from this repository; it never
        pushes, merges, publishes or sends anything off the Mac, and starts dev servers only (never server.py/launch.py)
    W3  a finding is recorded once, resolved when it passes again, and new ones are handed to Layer 2
    W4  the resident household lives through Groundwork's own import routes and checks what it made against the
        audit engine, with every line's true kind decided by the household itself
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def run(ctx):
    check = ctx.check
    base = Path(ctx.BASE)
    res = (base / 'scripts' / 'watch' / 'resident.py').read_text(encoding='utf-8')
    run_src = (base / 'scripts' / 'watch' / 'runner.py').read_text(encoding='utf-8')
    inst = (base / 'scripts' / 'watch' / 'install.sh').read_text(encoding='utf-8')

    env = {**os.environ, 'GW_WATCH_HOME': str(Path.home() / 'Library' / 'Application Support' / 'Groundwork')}
    r = subprocess.run([sys.executable, str(base / 'scripts' / 'watch' / 'resident.py'), '--days', '0'],
                       capture_output=True, text=True, env=env, timeout=120)
    check(f's321 W1 the resident household refuses the real Groundwork folder ({(r.stderr or r.stdout).strip()[-80:]})',
          r.returncode != 0 and 'refused' in (r.stderr + r.stdout))
    check('s321 W1 it runs with its own data folder, vault entries and exports',
          "os.environ['GROUNDWORK_DATA_DIR'] = str(HOME / 'data')" in res
          and "os.environ['GROUNDWORK_VAULT_SERVICE'] = 'Groundwork watch'" in res
          and "os.environ['GROUNDWORK_EXPORT_DIR']" in res)

    code = '\n'.join(ln for ln in run_src.splitlines() if not ln.lstrip().startswith('#') and '"""' not in ln)
    banned = [w for w in ("'push'", "'merge'", 'gh ', "'server.py'", "'launch.py'", 'urlopen', 'requests.', 'smtplib')
              if w in code]
    check(f's321 W2 the runner never pushes, merges, publishes or sends, and starts dev servers only ({banned})',
          not banned and "'dev_server.py'" in run_src and "git', 'clone', '--quiet', '--branch', 'master', str(SOURCE)" in run_src
          and "WATCH = Path(os.environ.get('GW_WATCH_HOME', Path.home() / 'GroundworkWatch'))" in run_src)
    check('s321 W2 the launchd job runs the runner only, with the watcher\'s vault service',
          '<string>$REPO/scripts/watch/runner.py</string><string>tick</string>' in inst
          and '<string>Groundwork watch</string>' in inst and 'StartInterval' in inst)

    # W3: record / resolve / hand over, in a temp watch folder
    with tempfile.TemporaryDirectory() as t:
        env_home = os.environ.get('GW_WATCH_HOME')
        os.environ['GW_WATCH_HOME'] = t
        sys.path.insert(0, str(base / 'scripts' / 'watch'))
        try:
            import importlib
            import runner as R
            importlib.reload(R)
            R.record('gate', [('s999 a check', 'detail 1')], 'abc', 'gate')
            R.record('gate', [('s999 a check', 'detail 2')], 'abd', 'gate')
            f1 = json.loads(Path(t, 'findings.json').read_text())
            new1 = Path(t, 'new.jsonl').read_text().splitlines()
            R.record('gate', [], 'abe', 'gate')
            f2 = json.loads(Path(t, 'findings.json').read_text())
        finally:
            sys.path.remove(str(base / 'scripts' / 'watch'))
            sys.modules.pop('runner', None)
            if env_home is None:
                os.environ.pop('GW_WATCH_HOME', None)
            else:
                os.environ['GW_WATCH_HOME'] = env_home
    v1, v2 = list(f1.values())[0], list(f2.values())[0]
    check(f"s321 W3 a finding is recorded once, counted, handed to Layer 2 once, and resolved when it passes again "
          f"({v1['count']}, {len(new1)}, {v2['status']})",
          v1['count'] == 2 and v1['status'] == 'open' and len(new1) == 1 and v2['status'] == 'resolved'
          and v2.get('resolved_at_commit') == 'abe')
    check('s321 W4 the resident household imports through Groundwork\'s own routes and checks against the audit engine',
          "c.post('/api/import/preview'" in res and "c.post('/api/import/commit'" in res
          and 'E.account_balance(lines, gw)' in res and 'money_kind.kinds(s)' in res and "st['truth'][fid] = kind" in res)
