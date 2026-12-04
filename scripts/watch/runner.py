"""The resident watcher, Layer 1 (gw 2.0/UPDATES_AND_WATCH.md Part 2, W1-W4 ruled 2026-11-19). No AI, no cost.

Run every 15 minutes by launchd (scripts/watch/install.sh). Each tick decides what is due:
  - a new commit on master: the full gate on that commit, in the watcher's own copy of the repository
    (~/GroundworkWatch/repo, fetched from this one - never the working tree Rob is editing, never pushed anywhere);
  - once a night: the resident household lives its days (100 a night until it has caught up, then one), and the
    crawler presses every control on every page of a fresh dev server built from master.
What fails is written to ~/GroundworkWatch/findings.json, each with a signature, the commit, and when it was first and
last seen; a finding that passes again is marked resolved. New ones are appended to new.jsonl for Layer 2.

It touches only ~/GroundworkWatch and dev servers on their own temp databases. It never merges, pushes, publishes or
sends anything off this Mac; Layer 2 (a daily Claude task) reads the findings and reports.

    python scripts/watch/runner.py tick        (launchd)
    python scripts/watch/runner.py status      (what is open)
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import random
from datetime import date, datetime, timedelta
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2]
WATCH = Path(os.environ.get('GW_WATCH_HOME', Path.home() / 'GroundworkWatch'))
REPO = WATCH / 'repo'
PY = os.environ.get('GW_WATCH_PYTHON', str(Path.home() / 'gw-engine-venv' / 'bin' / 'python'))
DEV_PORT = 8795
LOG = WATCH / 'runner.log'


def log(msg):
    WATCH.mkdir(parents=True, exist_ok=True)
    with open(LOG, 'a') as f:
        f.write(f'{datetime.now().isoformat(timespec="seconds")} {msg}\n')


def sh(args, cwd=None, timeout=3600, env=None):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    return r.returncode, (r.stdout or '') + (r.stderr or '')


def _state():
    try:
        return json.loads((WATCH / 'runner_state.json').read_text())
    except (OSError, ValueError):
        return {}


def _save_state(st):
    (WATCH / 'runner_state.json').write_text(json.dumps(st, indent=1))


# ── findings ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _findings():
    try:
        return json.loads((WATCH / 'findings.json').read_text())
    except (OSError, ValueError):
        return {}


def record(source, items, commit, scope, resolve=True):
    """`items` [(check, detail)] seen failing in this run of `scope` (gate / resident / crawl / bench / hunt / perf).
    Signatures seen before and not now, in the same scope, are resolved - unless `resolve` is False (a daytime bench
    session tries only some file shapes, so not seeing a finding proves nothing; those close when unseen for a week).
    A resolved finding seen again is REGRESSED (W7): it goes to the top of the next review and the day's email.
    New ones go to new.jsonl for Layer 2."""
    f = _findings()
    now = datetime.now().isoformat(timespec='seconds')
    seen = set()
    for check, detail in items:
        sig = hashlib.sha1(f'{scope}|{check}'.encode()).hexdigest()[:12]
        seen.add(sig)
        cur = f.get(sig)
        if cur is None or cur.get('status') == 'resolved':
            back = cur is not None
            f[sig] = {'scope': scope, 'source': source, 'check': check, 'detail': detail[:2000], 'commit': commit,
                      'first': now, 'last': now, 'count': 1, 'status': 'open'}
            if back:                                   # it was fixed, and it is back
                f[sig].update(regressed=True, fixed_before=cur.get('resolved'), fixed_at_commit=cur.get('resolved_at_commit'),
                              times_regressed=cur.get('times_regressed', 0) + 1)
            with open(WATCH / 'new.jsonl', 'a') as nf:
                nf.write(json.dumps({'sig': sig, **f[sig]}) + '\n')
        else:
            cur.update(last=now, count=cur.get('count', 0) + 1, detail=detail[:2000], commit=commit)
    week_ago = (datetime.now() - timedelta(days=7)).isoformat(timespec='seconds')
    for sig, cur in f.items():
        if cur.get('scope') == scope and cur.get('status') == 'open' and sig not in seen \
                and (resolve or cur.get('last', '') < week_ago):
            cur.update(status='resolved', resolved=now, resolved_at_commit=commit)
    (WATCH / 'findings.json').write_text(json.dumps(f, indent=1))


# ── the watcher's own copy of the code ────────────────────────────────────────────────────────────────────────────
def _sync():
    if not (REPO / '.git').exists():
        sh(['git', 'clone', '--quiet', '--branch', 'master', str(SOURCE), str(REPO)], timeout=1800)
    sh(['git', 'fetch', '--quiet', 'origin', 'master'], cwd=REPO, timeout=600)
    sh(['git', 'reset', '--quiet', '--hard', 'origin/master'], cwd=REPO)
    _, head = sh(['git', 'rev-parse', '--short', 'HEAD'], cwd=REPO)
    return head.strip()


def run_gate(commit):
    # the gate runs as it always does: its own temp database, and in-memory keyrings where it tests the vault - its
    # vault checks expect the default service name, so the watcher's own name is not passed to it
    env = {k: v for k, v in os.environ.items() if k != 'GROUNDWORK_VAULT_SERVICE'}
    code, out = sh([PY, 'smoke_test.py'], cwd=REPO, timeout=3 * 3600, env=env)
    fails = [ln.strip()[6:].strip() for ln in out.splitlines() if ln.lstrip().startswith('FAIL')]
    total = re.search(r'(\d+) passed, (\d+) failed', out)
    if not total:
        fails.append(f'the gate did not finish (exit {code}): ' + out[-600:])
    items = [(re.sub(r'\(.*', '', x)[:160].strip(), x) for x in fails]
    record('gate', items, commit, 'gate')
    log(f'gate {commit}: {total.group(0) if total else "did not finish"}')


def run_resident(commit):
    st = _state()
    behind = (date.today() - date.fromisoformat(st.get('resident_day', '2000-01-01'))).days
    days = 100 if behind > 1 else 1
    env = {**os.environ, 'GW_WATCH_HOME': str(WATCH)}
    code, out = sh([PY, 'scripts/watch/resident.py', '--days', str(days)], cwd=REPO, timeout=3 * 3600, env=env)
    try:
        res = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        res = {'day': None, 'findings': [['resident', f'the resident household did not finish (exit {code}): {out[-600:]}']]}
    uniq = {}
    for check, detail in res.get('findings', []):
        uniq[check] = detail                            # one finding per check, its latest detail
    record('resident', list(uniq.items()), commit, 'resident')
    if res.get('day'):
        st['resident_day'] = res['day']
        _save_state(st)
    log(f'resident to {res.get("day")}: {len(uniq)} findings')


def run_crawl(commit):
    out_dir = WATCH / 'crawl' / date.today().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, 'GW_DEV_PORT': str(DEV_PORT)}
    srv = subprocess.Popen([PY, 'dev_server.py'], cwd=REPO, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    items = []
    try:
        time.sleep(20)
        code, out = sh(['node', 'scripts/release_walk/crawl.mjs', f'http://127.0.0.1:{DEV_PORT}', str(out_dir)],
                       cwd=REPO, timeout=2 * 3600, env={**os.environ, 'CRAWL_PORT': '9333'})
        cj = out_dir / 'crawl.json'
        if not cj.exists():
            items.append(('the crawl did not finish', out[-600:]))
        else:
            for v in json.loads(cj.read_text()):
                if v.get('missing'):
                    items.append((f"page missing: {v['view']}", v['view']))
                    continue
                for r in v.get('log', []):
                    if r.get('ok'):
                        continue
                    where = f"{v['view']}: [{(r.get('text') or '')[:40]}]"
                    for e in (r.get('errors') or []) + (r.get('rejections') or []):
                        items.append((f"{v['view']}: " + re.sub(r'\d+', 'N', (e or '').split('\n')[0])[:140], where))
                    for h in r.get('http') or []:
                        if int(h.get('s') or 0) >= 500:
                            items.append((f"{v['view']}: HTTP {h['s']} {h['m']} {re.sub(r'/[0-9]+', '/N', h['p'].split('?')[0])}",
                                          where + ' ' + (h.get('body') or '')[:300]))
                    if r.get('evalErr'):
                        items.append((f"{v['view']}: page stopped answering", where + ' ' + r['evalErr'][:200]))
    finally:
        srv.terminate()
    uniq = {}
    for check, detail in items:
        uniq.setdefault(check, detail)
    record('crawl', list(uniq.items()), commit, 'crawl')
    log(f'crawl {commit}: {len(uniq)} findings')


def run_script(name, args, scope, commit, resolve=True, timeout=3 * 3600):
    """bench.py / perf.py in the watcher's copy of master; their findings recorded under `scope`."""
    env = {**os.environ, 'GW_WATCH_HOME': str(WATCH), 'GW_WATCH_PYTHON': PY}
    code, out = sh([PY, f'scripts/watch/{name}'] + args, cwd=REPO, timeout=timeout, env=env)
    # the result is the last line that is a JSON object - a warning printed after it (stderr comes back in `out` too)
    # is not "did not finish" (watcher c360f6c06fcb, 2026-11-21: a DeprecationWarning after a clean security run)
    res = None
    for line in reversed(out.strip().splitlines()):
        try:
            got = json.loads(line)
        except ValueError:
            continue
        if isinstance(got, dict):
            res = got
            break
    if res is None:
        res = {'findings': [[f'{scope} did not finish', f'exit {code}: {out[-600:]}']]}
    uniq = {}
    for check, detail in res.get('findings', []):
        uniq[check] = detail
    record(scope, list(uniq.items()), commit, scope, resolve=resolve)
    extra = {k: v for k, v in res.items() if k in ('session', 'words', 'start_s', 'idle_cpu', 'app_mb')}
    log(f'{scope} {commit}: {len(uniq)} findings {json.dumps(extra) if extra else ""}'.strip())
    return res


def free_hours(now):
    """W12 (Rob 2026-11-20): Monday-Friday 09:00-17:00 the watcher can run without getting in Rob's way."""
    return now.weekday() < 5 and 9 <= now.hour < 17


def tick():
    WATCH.mkdir(parents=True, exist_ok=True)
    lock = WATCH / 'tick.lock'
    if lock.exists() and time.time() - lock.stat().st_mtime < 6 * 3600:
        return                                          # a tick is still running
    lock.write_text(str(os.getpid()))
    try:
        st = _state()
        commit = _sync()
        if commit and commit != st.get('gate_commit'):
            run_gate(commit)
            st = _state()
            st['gate_commit'] = commit
            _save_state(st)
        now = datetime.now()
        # W7: the night, 00:00-06:00, once: the gate again on master (every fix re-checked, even with no new
        # commit), the resident household, the crawl, the hunt, and the performance run (W9)
        if st.get('night') != date.today().isoformat() and now.hour < 6:
            if st.get('gate_night') != date.today().isoformat():
                run_gate(commit)
                st = _state()
                st['gate_night'] = date.today().isoformat()
                _save_state(st)
            run_resident(commit)
            run_crawl(commit)
            run_script('bench.py', ['hunt'], 'hunt', commit)
            run_script('perf.py', [], 'perf', commit)
            run_script('security.py', [], 'security', commit, timeout=2 * 3600)    # W11
            st = _state()
            st['night'] = date.today().isoformat()
            _save_state(st)
        # W12 (Rob 2026-11-20): weekdays 09:00-17:00 the Mac is the watcher's - it works harder: a midday deep run (the
        # hunt, the security run, the crawl) on the latest code, and bench sessions every 30-60 minutes
        elif free_hours(now) and now.hour >= 12 and st.get('midday') != date.today().isoformat():
            run_script('bench.py', ['hunt'], 'hunt', commit)
            run_script('security.py', [], 'security', commit, timeout=2 * 3600)
            run_crawl(commit)
            st = _state()
            st['midday'] = date.today().isoformat()
            _save_state(st)
        # W5: the day, 07:00-23:00 - a bench session about every two hours (every 30-60 minutes in the free hours)
        elif 7 <= now.hour < 23 and now.isoformat() >= st.get('bench_next', ''):
            run_script('bench.py', ['session'], 'bench', commit, resolve=False, timeout=3600)
            st = _state()
            gap = random.randint(30, 60) if free_hours(datetime.now()) else random.randint(90, 150)
            st['bench_next'] = (datetime.now() + timedelta(minutes=gap)).isoformat(timespec='seconds')
            _save_state(st)
        # W10: the day's email to Rob, once, after the morning review
        if now.hour >= 8 and st.get('mailed') != date.today().isoformat():
            code, out = sh([PY, 'scripts/watch/mail.py', 'send'], cwd=REPO, timeout=300,
                           env={**os.environ, 'GW_WATCH_HOME': str(WATCH)})
            log(f'mail: {out.strip()[-200:]}')
            if '"sent": true' in out:
                st = _state()
                st['mailed'] = date.today().isoformat()
                _save_state(st)
        # a tick that ran without failing closes the watcher's own earlier failure (2026-11-20: the first day's crawl
        # timeout stayed "open" in every email although every crawl since had finished)
        record('watch', [], commit, 'watch')
    except Exception as e:                              # noqa: BLE001 - the watcher reports its own failure
        record('watch', [('the watcher itself failed', repr(e))], None, 'watch')
        log(f'tick failed: {e!r}')
    finally:
        lock.unlink(missing_ok=True)


def status():
    f = _findings()
    open_ = {k: v for k, v in f.items() if v.get('status') == 'open'}
    print(json.dumps(open_, indent=1) if open_ else 'nothing open')


if __name__ == '__main__':
    {'tick': tick, 'status': status}.get((sys.argv[1:] or ['tick'])[0], tick)()
