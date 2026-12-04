"""The three installers brought up to the quiet patch's version (Rob 2026-11-21: "on Friday let's always update the
installers to match the version that the silent update has for all three versions"). The builds are GitHub's
(windows-build.yml, macos-build.yml, linux-build.yml, started by a v* tag); this fetches them, checks them, and puts
them on the site the way 2.1.47.3 went up by hand.

    python scripts/release_installers.py status
        The newest quiet patch (patch-<version> tag) and whether installers were already made for it (v<version>).

    python scripts/release_installers.py start
        Tags the newest patch's release commit v<version> and pushes only that tag: GitHub builds all three
        installers from it (about 30 minutes). Refuses when there is no newer patch than the last installers.

    python scripts/release_installers.py retry [--master]
        Builds them again under the next tag v<version>-r2, -r3 ...: from the patch's own commit (a build that failed for
        a reason outside the code), or with --master from origin/master after a fix to how they are BUILT - refused
        when the app's code there is not the quiet update's (Rob 2026-11-24: fix, test, retry Thursday, then Friday).
        wait / fetch / verify follow the newest build tag; status says "published" only once an upload passed.

    python scripts/release_installers.py wait
        Waits for the three builds on that tag; stops on any failure.

    python scripts/release_installers.py fetch
        Downloads the three draft releases' parts by asset id (drafts can't be fetched by tag name), joins them, and
        checks each against the .sha256 its build wrote. Into ~/Library/Caches/gw-installers-<version>/.

    python scripts/release_installers.py verify
        The current version numbers, and proof a clean install starts up to date: the version each installer runs (read
        from inside the macOS zip and the Linux tar.gz; from the build's .versions.json, written by
        scripts/build_versions.py, for the solid-compressed Windows installer) is the quiet patch's, on the base every
        patch names, and the live update feed offers it nothing newer; the live feed and changelog show the version.

    python scripts/release_installers.py upload [--dry-run]
        One installer at a time: free space checked, uploaded to static/download/.incoming/, its hash checked on the
        server, then moved over the live file (a rename, so a download never sees half a file); then the live size
        read back over HTTPS. One SSH login is tried per step and a refused one stops everything (repeated refusals
        get this Mac blocked). --dry-run checks and uploads nothing.

    python scripts/release_installers.py clean
        Deletes the local download folder once the upload has been checked.

Nothing here changes version.json, the changelog or the website's code: the installers carry the same base
(build_info.BASE_VERSION) as before, so every later quiet patch still reaches them.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
# The private repository's name lives off GitHub (the public copy shouldn't name it): GW_PRIVATE_REPO, or one line in
# ~/.config/groundwork/private_repo.
_REPO_FILE = Path.home() / '.config' / 'groundwork' / 'private_repo'
REPO = os.environ.get('GW_PRIVATE_REPO') or (_REPO_FILE.read_text(encoding='utf-8').strip()
                                             if _REPO_FILE.exists() else '')
if not REPO:
    sys.exit(f'Set GW_PRIVATE_REPO or put the private repository (owner/name) in {_REPO_FILE}.')
SERVER = 'root@68.183.114.132'
DL = '/var/www/groundwork/static/download'
KEY = Path.home() / '.ssh' / 'groundwork_do'
# ServerAlive: a connection that stalls gives up within a minute instead of hanging (2026-11-21: a 240 KB upload
# hung for minutes on a stalled connection)
SSH_OPTS = ['-i', str(KEY), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=30', '-o', 'StrictHostKeyChecking=yes',
            '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=4']
SITE = 'https://groundworkfinance.app'
FILES = {'windows': 'Groundwork_Setup.exe', 'macos': 'Groundwork-macos.zip',
         'linux': 'Groundwork-linux-x86_64.tar.gz'}
WORKFLOWS = {'windows': 'Windows Build', 'macos': 'macOS Build', 'linux': 'Linux Build'}


def _run(*argv, cwd=BASE, check=True, timeout=600):
    r = subprocess.run(list(argv), cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        sys.exit(f"{' '.join(argv[:3])}... failed:\n{(r.stderr or r.stdout).strip()[-800:]}")
    return r.stdout.strip()


def _tags(pattern):
    return [t for t in _run('git', 'tag', '--list', pattern, '--sort=-creatordate').splitlines() if t]


def newest():
    """(version, release commit) of the newest quiet patch, and whether its installers were made."""
    _run('git', 'fetch', '--quiet', '--tags', 'origin')
    patches = _tags('patch-*')
    if not patches:
        return None, None, True
    v = patches[0][len('patch-'):]
    commit = _run('git', 'rev-list', '-n', '1', patches[0])
    return v, commit, bool(_tags(f'v{v}'))


def build_tag(v):
    """The newest build started for version v: v<v>, or a retry v<v>-r2, -r3 ... - and the commit it builds."""
    tags = [t for t in _tags(f'v{v}*') if t == f'v{v}' or re.fullmatch(re.escape(f'v{v}') + r'-r\d+', t)]
    tags.sort(key=lambda t: int(t.rsplit('-r', 1)[1]) if '-r' in t else 1, reverse=True)
    return (tags[0], _run('git', 'rev-list', '-n', '1', tags[0])) if tags else (None, None)


# Rob 2026-11-24: Thursday's installers go up when they pass; if not, the error is fixed and they are built again,
# and Friday tries again - so "done" is only an upload that passed verify, recorded here, not a build started
PUBLISHED = Path.home() / 'GroundworkWatch' / 'installers_published.json'


def _published():
    try:
        return json.loads(PUBLISHED.read_text())
    except (OSError, ValueError):
        return {}


def _dir(v):
    return Path.home() / 'Library' / 'Caches' / f'gw-installers-{v}'


def status():
    v, commit, made = newest()
    tag, tag_commit = build_tag(v) if v else (None, None)
    pub = _published().get(v) if v else None
    print(json.dumps({'newest_patch': v, 'commit': commit and commit[:7], 'installers_started': made,
                      'latest_build_tag': tag, 'build_commit': tag_commit and tag_commit[:7],
                      'published': bool(pub) or not v, 'published_at': (pub or {}).get('at')}))


def _app_files_differ(a, b):
    """Whether the app's own code differs between two commits - what a quiet patch carries, plus the launcher. A
    retried installer may change how it is BUILT (workflows, specs, build scripts), never what it RUNS, or it would no
    longer be the quiet update's version."""
    sys.path.insert(0, str(BASE / 'scripts'))
    import release_sign as rs
    files = sorted({arc for _, arc in rs._code_files()} | {'launch.py'})
    tops = [f for f in files if '/' not in f] + ['core', 'historian', 'static']
    return subprocess.run(['git', 'diff', '--quiet', a, b, '--', *tops], cwd=BASE).returncode != 0


def retry(from_master):
    """Build the installers again for the newest patch, under the next tag v<v>-rN: from the patch's own commit (a
    build that failed for a reason outside the code - a runner, the network), or with --master from origin/master
    after a fix to how they are built, only when the app's code there is still the quiet update's."""
    v, commit, made = newest()
    if not v or not made:
        sys.exit('nothing started yet: use start')
    if _published().get(v):
        sys.exit(f'the installers for {v} are already on the site')
    target = commit
    if from_master:
        target = _run('git', 'rev-parse', 'origin/master')
        if _app_files_differ(commit, target):
            sys.exit(f"origin/master's app code differs from the quiet update {v}'s ({commit[:7]}): installers built "
                     'from it would not be that version - the fix needs a new quiet update first; nothing started')
    n = max([int(t.rsplit('-r', 1)[1]) for t in _tags(f'v{v}-r*') if re.search(r'-r\d+$', t)] + [1]) + 1
    tag = f'v{v}-r{n}'
    _run('git', 'tag', '-a', tag, '-m', f'{v}: installers, build {n}', target)
    _run('git', 'push', 'origin', tag)
    print(json.dumps({'started': tag, 'commit': target[:7], 'from': 'origin/master' if from_master else 'the patch'}))


def start():
    v, commit, made = newest()
    if not v:
        sys.exit('no patch-* tag yet: nothing to build installers for')
    if made:
        sys.exit(f'v{v} already exists: the installers for {v} were started already')
    # the commit must be on origin/master - GitHub builds what it has
    if subprocess.run(['git', 'merge-base', '--is-ancestor', commit, 'origin/master'], cwd=BASE).returncode != 0:
        sys.exit(f'{commit[:7]} is not on origin/master')
    _run('git', 'tag', '-a', f'v{v}', '-m', f'{v}: installers for the quiet patch', commit)
    _run('git', 'push', 'origin', f'v{v}')
    print(json.dumps({'started': f'v{v}', 'commit': commit[:7]}))


def _runs(tag):
    out = _run('gh', 'run', 'list', '-R', REPO, '--branch', tag, '--limit', '20', '--json',
               'databaseId,workflowName,status,conclusion')
    runs = {}
    for r in json.loads(out):
        for plat, name in WORKFLOWS.items():
            if r['workflowName'] == name and plat not in runs:
                runs[plat] = r
    return runs


def wait(limit_min=90):
    v, _, made = newest()
    if not made:
        sys.exit(f'v{v} has not been started')
    tag, _ = build_tag(v)
    deadline = time.time() + limit_min * 60
    while True:
        runs = _runs(tag)
        done = {p: r for p, r in runs.items() if r['status'] == 'completed'}
        bad = {p: r['conclusion'] for p, r in done.items() if r['conclusion'] != 'success'}
        if bad:
            sys.exit(f'build failed on {tag}: {bad} (runs {[r["databaseId"] for r in done.values()]}) - read '
                     f'`gh run view <id> --log-failed -R {REPO}`; nothing fetched or uploaded')
        if len(done) == 3:
            print(json.dumps({'built': tag, 'runs': {p: r['databaseId'] for p, r in done.items()}}))
            return
        if time.time() > deadline:
            sys.exit(f'builds not finished after {limit_min} min: {[(p, r["status"]) for p, r in runs.items()]}')
        time.sleep(60)


def _release(plat, commit):
    """The draft release its build made for this commit (by name: drafts have no tag to look up)."""
    for attempt in range(5):                             # a dropped connection to GitHub isn't a reason to stop
        r = subprocess.run(['gh', 'api', f'repos/{REPO}/releases?per_page=50'], capture_output=True, text=True,
                           timeout=120)
        if r.returncode == 0:
            break
        time.sleep(30 * (attempt + 1))
    else:
        sys.exit(f'GitHub did not answer after 5 tries: {r.stderr.strip()[-300:]}')
    rels = json.loads(r.stdout)
    want = f"{ {'windows': 'Windows', 'macos': 'macOS', 'linux': 'Linux'}[plat]} build {commit[:7]}"
    for r in rels:
        if r['name'] == want:
            return r
    sys.exit(f'no draft release named {want!r}')


def download(asset_id, size, target, attempts=8):
    """One release file, resumed where it stopped until it is the size GitHub lists (2026-11-21: two 2 GB parts broke
    off with 'connection reset' and 'PROTOCOL_ERROR'; a plain download then joined half a file). The token goes to
    curl on stdin, never on its command line."""
    token = _run('gh', 'auth', 'token')
    url = f'https://api.github.com/repos/{REPO}/releases/assets/{asset_id}'
    for _ in range(attempts):
        if target.exists() and target.stat().st_size == size:
            return
        if target.exists() and target.stat().st_size > size:
            target.unlink()
        cfg = f'header = "Authorization: Bearer {token}"\nheader = "Accept: application/octet-stream"\n'
        # -L follows GitHub's redirect to its file host; curl drops the Authorization header there, as it must
        subprocess.run(['curl', '-sS', '-L', '--fail', '--retry', '5', '--retry-all-errors', '--connect-timeout', '30',
                        '-C', '-', '-o', str(target), '-K', '-', url], input=cfg, text=True, timeout=7200)
    got = target.stat().st_size if target.exists() else 0
    if got != size:
        sys.exit(f'{target.name}: {got} of {size} bytes after {attempts} tries - not joined, nothing uploaded')


def fetch():
    v, _, made = newest()
    if not made:
        sys.exit(f'v{v} has not been started')
    tag, commit = build_tag(v)                           # the newest build: v<v>, or a retry v<v>-rN
    root = _dir(v)
    shutil.rmtree(root, ignore_errors=True)              # never mix one build's files with another's
    root.mkdir(parents=True, exist_ok=True)
    out = {}
    for plat, name in FILES.items():
        d = root / plat
        d.mkdir(exist_ok=True)
        rel = _release(plat, commit)
        assets = {a['name']: a['id'] for a in rel['assets']}
        parts = sorted(n for n in assets if n.startswith(name + '.part'))
        if not parts or name + '.sha256' not in assets:
            sys.exit(f'{plat}: the release is missing its parts or .sha256 ({sorted(assets)})')
        sizes = {a['name']: a['size'] for a in rel['assets']}
        extra = [name + '.versions.json'] if name + '.versions.json' in assets else []    # builds from 2026-11-22 on
        for n in parts + [name + '.sha256'] + extra:
            download(assets[n], sizes[n], d / n)
        joined = d / name
        h = hashlib.sha256()
        with open(joined, 'wb') as f:
            for n in parts:
                with open(d / n, 'rb') as p:
                    while chunk := p.read(1 << 24):
                        f.write(chunk)
                        h.update(chunk)
                (d / n).unlink()
        expected = (d / (name + '.sha256')).read_text().split()[0]
        if h.hexdigest() != expected:
            sys.exit(f'{plat}: joined file does not match its build\'s .sha256 - not uploaded')
        out[plat] = {'file': str(joined), 'sha256': expected, 'size': joined.stat().st_size}
    (root / 'checked.json').write_text(json.dumps(out, indent=1))
    print(json.dumps({'fetched': v, **{p: {'size': o['size'], 'sha256': o['sha256'][:12]} for p, o in out.items()}}))


def _inside(plat, file, d):
    """The version a fresh install of this file runs: read from the file itself where it can be opened (the macOS zip,
    the Linux tar.gz), and from the build's own record for the solid-compressed Windows installer."""
    import tarfile
    import zipfile
    import plistlib
    grab = lambda text: (re.search(r"^const GW_VERSION = '([^']+)';", text, re.M) or [None, None])[1]
    rec = {}
    try:
        rec['build_record'] = json.loads((d / (FILES[plat] + '.versions.json')).read_text())
    except (OSError, ValueError):
        rec['build_record'] = None
    if plat == 'macos':
        with zipfile.ZipFile(file) as z:
            names = z.namelist()
            js = next((n for n in names if n.endswith('static/js/app.js') and not n.startswith('__MACOSX')), None)
            pl = next((n for n in names if n.endswith('.app/Contents/Info.plist') and n.count('/') == 2), None)
            rec['gw_version'] = grab(z.read(js).decode('utf-8', 'replace')) if js else None
            rec['short_version'] = plistlib.loads(z.read(pl)).get('CFBundleShortVersionString') if pl else None
            rec['read_from'] = 'the zip itself'
    elif plat == 'linux':
        with tarfile.open(file, 'r:gz') as t:
            for m in t:
                if m.name.endswith('static/js/app.js'):
                    rec['gw_version'] = grab(t.extractfile(m).read().decode('utf-8', 'replace'))
                    break
            rec['read_from'] = 'the tar.gz itself'
    else:
        br = rec['build_record'] or {}
        rec['gw_version'] = br.get('bundle_gw_version')
        rec['read_from'] = "the build's record (the installer is compressed solid)"
    br = rec['build_record'] or {}
    rec['base_version'] = (br.get('source') or {}).get('base_version')
    return rec


def verify():
    """Rob 2026-11-21: "Show the current version numbers and that a new clean install has the updates already."
    Each installer must run the newest quiet patch's version, carry the base every patch names, and the live update
    feed must have nothing newer for it - so a clean install starts up to date. Prints the report; upload refuses
    until this has passed."""
    import certifi
    import ssl
    import urllib.request
    sys.path.insert(0, str(BASE))
    from core.updater import patch_for, verify_manifest
    v, commit, made = newest()
    root = _dir(v)
    try:
        checked = json.loads((root / 'checked.json').read_text())
    except OSError:
        sys.exit('run fetch first')
    ctx = ssl.create_default_context(cafile=certifi.where())
    get = lambda p: urllib.request.urlopen(urllib.request.Request(SITE + p, headers={'User-Agent': 'Groundwork'}),
                                           timeout=60, context=ctx).read()
    live = json.loads(get('/version.json'))
    page = get('/changelog').decode('utf-8', 'replace')
    base_at_tag = re.search(r"^BASE_VERSION\s*=\s*'([^']+)'", _run('git', 'show', f'v{v}:build_info.py'), re.M).group(1)
    lp = live.get('patch') or {}
    report = {'version': v, 'commit': commit[:7],
              'live_update_feed': {'signed': verify_manifest(live), 'latest_download_notice': live.get('latest'),
                                   'quiet_patch': lp.get('to'), 'patch_is_for_base': lp.get('from')},
              'changelog_page_shows_it': f'>{v}<' in page or f' {v}:' in page or v in page,
              'installers': {}}
    ok = report['live_update_feed']['signed'] and str(lp.get('to', '')).endswith('-' + v) \
        and report['changelog_page_shows_it']
    for plat, o in checked.items():
        ins = _inside(plat, o['file'], root / plat)
        gw = ins.get('gw_version') or ''
        base = ins.get('base_version') or base_at_tag
        needs_patch = bool(patch_for(live, base, gw)) if gw else None
        good = gw.endswith('-' + v) and base == base_at_tag and needs_patch is False \
            and (plat != 'macos' or ins.get('short_version') == v)
        report['installers'][plat] = {'runs_version': gw or None, 'base': base, 'read_from': ins['read_from'],
                                      **({'mac_bundle_version': ins.get('short_version')} if plat == 'macos' else {}),
                                      'clean_install_needs_an_update': needs_patch, 'ok': good}
        ok = ok and good
    report['all_ok'] = ok
    if ok:
        checked['_verified'] = v
        (root / 'checked.json').write_text(json.dumps(checked, indent=1))
    print(json.dumps(report, indent=1))
    if not ok:
        sys.exit('the installers are not all at the quiet update\'s version, or the live feed or changelog is off - '
                 'nothing uploaded')


def _ssh(cmd):
    r = subprocess.run(['ssh', *SSH_OPTS, SERVER, cmd], capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        sys.exit('the server refused or did not answer - stopping, not retrying (repeated refusals get this Mac '
                 f'blocked):\n{r.stderr.strip()}')
    return r.stdout.strip()


def _live_size(name):
    import certifi
    import ssl
    import urllib.request
    ctx = ssl.create_default_context(cafile=certifi.where())
    req = urllib.request.Request(f'{SITE}/static/download/{name}', method='HEAD', headers={'User-Agent': 'Groundwork'})
    return int(urllib.request.urlopen(req, timeout=60, context=ctx).headers['Content-Length'])


def upload(dry_run):
    v, _, _ = newest()
    root = _dir(v)
    try:
        checked = json.loads((root / 'checked.json').read_text())
    except OSError:
        sys.exit('run fetch first')
    if checked.pop('_verified', None) != v:
        sys.exit('run verify first: each installer must be shown to start at the quiet update\'s version')
    for plat, o in checked.items():
        f = Path(o['file'])
        if not f.exists() or f.stat().st_size != o['size']:
            sys.exit(f'{plat}: {f} is missing or changed since fetch')
    done = {}
    for plat, o in checked.items():
        name = FILES[plat]
        free_kb = int(_ssh(f'df -Pk {DL} | tail -1').split()[3])
        if free_kb * 1024 < o['size'] + 500 * 1024 * 1024:
            sys.exit(f'{plat}: the server has {free_kb // 1024} MB free, not enough for {o["size"] // 2**20} MB - '
                     f'stopped; uploaded so far: {list(done)}')
        if dry_run:
            done[plat] = 'would upload'
            continue
        r = subprocess.run(['scp', *SSH_OPTS, o['file'], f'{SERVER}:{DL}/.incoming/{name}'],
                           capture_output=True, text=True, timeout=7200)
        if r.returncode != 0:
            sys.exit(f'{plat}: upload failed - stopped, not retried; uploaded so far: {list(done)}\n{r.stderr.strip()}')
        got = _ssh(f'sha256sum {DL}/.incoming/{name}').split()[0]
        if got != o['sha256']:
            _ssh(f'rm -f {DL}/.incoming/{name}')
            sys.exit(f'{plat}: the uploaded file does not match - removed, the live download unchanged')
        _ssh(f'chmod 644 {DL}/.incoming/{name} && mv -f {DL}/.incoming/{name} {DL}/{name}')
        live = _live_size(name)
        if live != o['size']:
            sys.exit(f'{plat}: the site serves {live} bytes, expected {o["size"]} - look at it')
        done[plat] = {'live_bytes': live, 'sha256': o['sha256'][:12]}
    removed = [] if dry_run else prune_server()
    if not dry_run:
        pub = _published()
        pub[v] = {'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'build_tag': build_tag(v)[0],
                  'installers': {p: d for p, d in done.items()}}
        PUBLISHED.parent.mkdir(parents=True, exist_ok=True)
        PUBLISHED.write_text(json.dumps(pub, indent=1))
    print(json.dumps({'version': v, 'dry_run': dry_run, 'installers': done, 'removed_from_server': removed}))


def _linked_downloads():
    """Download files the website itself still links to (e.g. V11_FILE, 'the last 1.1 stays downloadable')."""
    src = (BASE / 'Website' / 'website.py').read_text(encoding='utf-8')
    names = set(re.findall(r"/static/download/([A-Za-z0-9_.\-]+\.(?:exe|zip|tar\.gz|dmg))", src))
    names |= set(re.findall(r"^[A-Z0-9_]+\s*=\s*'([A-Za-z0-9_.\-]+\.(?:exe|zip|tar\.gz|dmg))'", src, re.M))
    return names


def prune_server():
    """Rob 2026-11-21: "make sure we don't leave old installers on the server". After the three are live: the
    .incoming folder emptied, and any installer file that is neither one of the three nor linked from the website
    removed. A file the website links to is kept until the page stops linking it (removing it would break the link)."""
    keep = set(FILES.values()) | _linked_downloads()
    listing = _ssh(f"find {DL} -maxdepth 2 -type f -printf '%P\\n'").splitlines()
    gone = [n for n in listing if n.startswith('.incoming/') or ('/' not in n and n not in keep)]
    for n in gone:
        _ssh(f"rm -f '{DL}/{n}'")
    return gone


def clean():
    v, _, _ = newest()
    root = _dir(v)
    if root.exists():
        shutil.rmtree(root)
    print(json.dumps({'removed': str(root)}))


if __name__ == '__main__':
    cmd = (sys.argv[1:] or ['status'])[0]
    {'status': status, 'start': start, 'wait': wait, 'fetch': fetch, 'verify': verify, 'clean': clean,
     'upload': lambda: upload('--dry-run' in sys.argv),
     'retry': lambda: retry('--master' in sys.argv)}.get(cmd, lambda: sys.exit(__doc__))()
