"""A light touch on people's computers (gw 2.0/UPDATES_AND_WATCH.md W9, Rob 2026-11-20: "figure out how to optimize
the software so we are not pushing users systems hard when we don't need to").

    python scripts/watch/perf.py            (the runner, nightly, on master in ~/GroundworkWatch/repo)

Measures on the bench household (a copy - the bench's own data is never touched), and keeps a history per commit in
~/GroundworkWatch/perf/history.json:
  - every page-data answer (each GET route that takes no argument): median of three, network turned off;
  - how long Groundwork takes to start and answer;
  - what an idle Groundwork costs: CPU time and memory over two minutes of doing nothing, on a dev server, and on
    the installed app on this Mac when it is open;
  - where the time goes in the three slowest answers (cProfile), written to perf/<date>/profile.txt for Layer 2.
Findings: an answer over a second; an answer 50% slower than its usual (the median of its last seven nights); an
idle Groundwork above 1% of one CPU. Prints one JSON line: {"findings": [[check, detail], ...], ...}.
"""
import cProfile
import io
import json
import os
import pstats
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date
from pathlib import Path

WATCH = Path(os.environ.get('GW_WATCH_HOME', Path.home() / 'GroundworkWatch'))
REPO = Path(__file__).resolve().parents[2]
PY = os.environ.get('GW_WATCH_PYTHON', sys.executable)
PORT = 8797
SLOW_S, WORSE, IDLE_CPU, IDLE_MB = 1.0, 1.5, 0.01, 1500
IDLE_SECONDS = 120
# routes that reach outside the computer or start long work: not page data
SKIP = ('update', 'bank-agent', 'egress', 'fare', 'flight', 'hotel', 'portal', 'weather', 'voice', 'speak', 'engine',
        'model', 'llm', 'export', 'download', 'backup', 'print', 'sample', 'stream', 'demo', 'mac-check', 'diagnos')


def _copy_household(tmp):
    src = WATCH / 'bench' / 'data'
    dst = Path(tmp) / 'data'
    if src.exists():
        shutil.copytree(src, dst)
    else:
        dst.mkdir(parents=True)
    return dst


def routes(app):
    out = []
    for rule in app.url_map.iter_rules():
        if 'GET' not in rule.methods or rule.arguments or not rule.rule.startswith('/api/'):
            continue
        if any(s in rule.rule.lower() for s in SKIP):
            continue
        out.append(rule.rule)
    return sorted(set(out))


def time_routes(c, H):
    timings, errors = {}, {}
    for path in routes(c.application):
        runs = []
        for _ in range(3):
            t = time.perf_counter()
            try:
                r = c.get(path, headers=H)
                code = r.status_code
            except Exception as e:                       # noqa: BLE001 - a route that throws is a finding of its own
                code, errors[path] = 599, repr(e)[:200]
            runs.append(time.perf_counter() - t)
            if code >= 500:
                errors.setdefault(path, f'HTTP {code}')
                break
        timings[path] = round(statistics.median(runs), 4)
    return timings, errors


def profile(c, H, path):
    pr = cProfile.Profile()
    pr.enable()
    c.get(path, headers=H)
    pr.disable()
    s = io.StringIO()
    pstats.Stats(pr, stream=s).sort_stats('cumulative').print_stats(25)
    return s.getvalue()


def idle_cost(pid, seconds=IDLE_SECONDS):
    import psutil
    p = psutil.Process(pid)
    procs = [p] + p.children(recursive=True)
    t0 = sum(sum(x.cpu_times()[:2]) for x in procs)
    time.sleep(seconds)
    procs = [x for x in [p] + p.children(recursive=True) if x.is_running()]
    t1 = sum(sum(x.cpu_times()[:2]) for x in procs)
    rss = sum(x.memory_info().rss for x in procs)
    return round((t1 - t0) / seconds, 4), round(rss / 2 ** 20, 1)


def dev_server_cost(data_dir):
    env = {**os.environ, 'GW_DEV_PORT': str(PORT), 'GROUNDWORK_DATA_DIR': str(data_dir),
           'GROUNDWORK_VAULT_SERVICE': 'Groundwork watch', 'GROUNDWORK_EXPORT_DIR': str(Path(data_dir) / 'exports')}
    t = time.perf_counter()
    srv = subprocess.Popen([PY, 'dev_server.py'], cwd=REPO, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    started = None
    try:
        for _ in range(240):
            try:
                urllib.request.urlopen(f'http://127.0.0.1:{PORT}/', timeout=2)
                started = round(time.perf_counter() - t, 2)
                break
            except urllib.error.HTTPError:
                started = round(time.perf_counter() - t, 2)          # it answered (a refusal is an answer)
                break
            except OSError:
                time.sleep(0.5)
        if started is None:
            return None, None, None
        time.sleep(20)                                                 # let start-up work finish; then idle
        cpu, mem = idle_cost(srv.pid)
        return started, cpu, mem
    finally:
        srv.terminate()
        try:
            srv.wait(15)
        except subprocess.TimeoutExpired:
            srv.kill()


def installed_app_cost():
    import psutil
    for p in psutil.process_iter(['exe', 'cmdline']):
        exe = p.info.get('exe') or ''
        if exe.endswith('/Groundwork.app/Contents/MacOS/Groundwork'):
            return idle_cost(p.pid)
    return None, None


def run():
    WATCH.mkdir(parents=True, exist_ok=True)
    out_dir = WATCH / 'perf' / date.today().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    hist_p = WATCH / 'perf' / 'history.json'
    try:
        hist = json.loads(hist_p.read_text())
    except (OSError, ValueError):
        hist = []
    commit = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], cwd=REPO, capture_output=True, text=True).stdout.strip()
    findings = []
    with tempfile.TemporaryDirectory() as tmp:
        data = _copy_household(tmp)
        os.environ.update(GROUNDWORK_DATA_DIR=str(data), GROUNDWORK_VAULT_SERVICE='Groundwork watch',
                          GROUNDWORK_EXPORT_DIR=str(Path(tmp) / 'exports'))
        sys.path.insert(0, str(REPO))
        from core import egress

        def _no_network(*a, **k):
            raise OSError('the performance run never goes online')
        for name in ('get', 'get_json', 'open_stream'):
            setattr(egress, name, _no_network)
        t = time.perf_counter()
        import server
        app = server.create_app()
        create_s = round(time.perf_counter() - t, 2)
        c = app.test_client()
        H = {'X-GW-Token': server._GW_TOKEN}
        timings, errors = time_routes(c, H)
        slow = sorted(timings.items(), key=lambda kv: -kv[1])[:3]
        (out_dir / 'profile.txt').write_text('\n\n'.join(f'== {p} ({s:.3f}s median)\n' + profile(c, H, p) for p, s in slow))
        started, idle_cpu, idle_mem = dev_server_cost(data)
    app_cpu, app_mem = installed_app_cost()

    for p, s in timings.items():
        usual = [h['routes'][p] for h in hist[-7:] if p in h.get('routes', {})]
        if s > SLOW_S:
            findings.append([f'perf: {p} takes over a second', f'{s:.2f}s median on the bench household'])
        elif len(usual) >= 3 and s > WORSE * statistics.median(usual) and s > 0.05:
            findings.append([f'perf: {p} slower than usual', f'{s:.3f}s vs its usual {statistics.median(usual):.3f}s'])
    for p, e in errors.items():
        findings.append([f'perf: {p} failed', e])
    if idle_cpu is not None and idle_cpu > IDLE_CPU:
        findings.append(['perf: an idle Groundwork (dev server) uses CPU', f'{idle_cpu * 100:.2f}% of one CPU over {IDLE_SECONDS}s doing nothing, {idle_mem} MB'])
    if app_cpu is not None and app_cpu > IDLE_CPU:
        findings.append(['perf: the installed Groundwork uses CPU while open and idle',
                         f'{app_cpu * 100:.2f}% of one CPU over {IDLE_SECONDS}s, {app_mem} MB'])
    # memory held while idle (2026-11-20: 2,801 MB with AI on - the model is loaded at start so the first answer is
    # quick, R-a). Reported each night with its size; whether to load it on first use instead is Rob's to decide.
    if app_mem is not None and app_mem > IDLE_MB:
        findings.append(['perf: the installed Groundwork holds a lot of memory while idle',
                         f'{app_mem:,.0f} MB while open and doing nothing (with AI on, the model stays loaded)'])
    if started is None:
        findings.append(['perf: the dev server did not start', 'no answer in two minutes'])
    entry = {'date': date.today().isoformat(), 'commit': commit, 'create_app_s': create_s, 'start_s': started,
             'idle_cpu': idle_cpu, 'idle_mb': idle_mem, 'app_idle_cpu': app_cpu, 'app_mb': app_mem, 'routes': timings,
             'slowest': slow}
    hist.append(entry)
    hist_p.write_text(json.dumps(hist[-60:], indent=1))
    return {'findings': findings, **{k: v for k, v in entry.items() if k != 'routes'}, 'routes_timed': len(timings)}


if __name__ == '__main__':
    print(json.dumps(run()))
