"""A quiet patch from a tested commit to every 2.1.47 copy, start to finish (Rob 2026-11-21: "fixes that pass that are not
a security fix should get pushed to silent update on Thursday. Security fixes should be pushed as soon as testing
passes"). The steps are the ones 2.1.47.3 was published with by hand; the scheduled fix tasks run this, not a list of
commands, so the order and the checks can't drift.

    python scripts/release_patch.py prepare (--security | --weekly) --headline "..." --notes "..."
                                    [--fixed "..."]... [--improved "..."]... [--added "..."]...
        The next patch version (2.1.47.3 -> 2.1.47.4, dated today) in every stamp, and its changelog entry.
        --security marks the changelog entry and the patch urgent (U6). Prints the version. Then: run the full gate,
        and commit what this changed.

    python scripts/release_patch.py build
        The patch zip from HEAD as committed - a clean `git archive` copy, never the working tree, so nothing
        uncommitted ships - into dist/patches/, and its entry in Website/version.json (unsigned). Refuses unless HEAD
        carries the version `prepare` stamped and those stamps are committed. Then: commit Website/version.json.

    python scripts/release_patch.py publish [--dry-run]
        Uploads and checks, in the order that keeps users safe: the zip (its hash checked on the server), the
        changelog, then version.json signed with the keychain key and uploaded last; then reads the live site back
        (signature, patch version, the zip's hash, and the changelog page showing the new version and headline). One SSH login is tried once: a refused login stops everything,
        because repeated refusals get this Mac blocked by the server. --dry-run does the checks and changes nothing
        on the server. Then: commit the signed Website/version.json.

Nothing here pushes to git, tags, or builds installers.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
SERVER = 'root@68.183.114.132'
SITE_DIR = '/var/www/groundwork'
KEY = Path.home() / '.ssh' / 'groundwork_do'
# ServerAlive: a connection that stalls gives up within a minute instead of hanging (2026-11-21: a 240 KB upload
# hung for minutes on a stalled connection)
SSH_OPTS = ['-i', str(KEY), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=30', '-o', 'StrictHostKeyChecking=yes',
            '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=4']
SITE = 'https://groundworkfinance.app'


def _read(rel):
    return (BASE / rel).read_text(encoding='utf-8')


def _sub_once(rel, pattern, repl):
    """Replace exactly one match, or stop: a stamp that moved must be noticed, not skipped."""
    src = _read(rel)
    new, n = re.subn(pattern, repl, src, flags=re.M)
    if n != 1:
        sys.exit(f'{rel}: expected one match for {pattern!r}, found {n} - not changed')
    (BASE / rel).write_text(new, encoding='utf-8')


def current():
    """(label, gw) the code carries now: ('2.1.47.3', '20261121-2.1.47.3')."""
    label = re.search(r'^VERSION\s*=\s*"([^"]+)"', _read('version.py'), re.M).group(1)
    gw = re.search(r"^GW_VERSION\s*=\s*'([^']+)'", _read('server.py'), re.M).group(1)
    return label, gw


def base_version():
    return re.search(r"^BASE_VERSION\s*=\s*'([^']+)'", _read('build_info.py'), re.M).group(1)


def _git(*args, cwd=BASE):
    return subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


# ── prepare ──────────────────────────────────────────────────────────────────────────────────────────────────────
def prepare(security, headline, notes, fixed, improved, added):
    label, gw = current()
    parts = label.split('.')
    nxt = '.'.join(parts[:3] + [str(int(parts[3]) + 1 if len(parts) > 3 else 1)])
    new_gw = f"{date.today():%Y%m%d}-{nxt}"
    if not headline.startswith(f'Groundwork {nxt}: '):
        sys.exit(f'the headline must start "Groundwork {nxt}: " (the changelog and the site check it)')
    if not (fixed or improved or added):
        sys.exit('say what changed: at least one --fixed, --improved or --added')
    _sub_once('version.py', r'^VERSION\s*=\s*"[^"]+"', f'VERSION       = "{nxt}"')
    _sub_once('server.py', r"^GW_VERSION\s*=\s*'[^']+'", f"GW_VERSION     = '{new_gw}'")
    _sub_once('server.py', r"^(\s+)VERSION = '" + re.escape(label) + "'$", rf"\g<1>VERSION = '{nxt}'")
    _sub_once('static/js/app.js', r"^const GW_VERSION = '[^']+';", f"const GW_VERSION = '{new_gw}';")
    _sub_once('static/index.html', r'<span id="aboutVersion">v[^<]+</span>', f'<span id="aboutVersion">v{nxt}</span>')
    _sub_once('static/index.html', r'app\.js\?v=[^"]+"', f'app.js?v={new_gw}"')
    # the installers' own version strings, so Friday's installers (release_installers.py) say the patch's version
    _sub_once('groundwork.iss', r'^#define AppVersion "[^"]+"', f'#define AppVersion "{nxt}"')
    _sub_once('groundwork_store.iss', r'^#define AppVersion "[^"]+"', f'#define AppVersion "{nxt}"')
    _sub_once('groundwork_macos.spec', r"'CFBundleShortVersionString': '[^']+',",
              f"'CFBundleShortVersionString': '{nxt}',")
    entry = {'version': new_gw, 'date': date.today().isoformat(), 'label': nxt}
    if security:
        entry['urgent'] = True
    entry.update(headline=headline, added=list(added), improved=list(improved), fixed=list(fixed))
    # inserted as text, so the rest of the file keeps its own formatting (a re-dump rewrote all 545 lines once)
    p = BASE / 'Website' / 'changelog.json'
    src = p.read_text('utf-8')
    if not src.startswith('[\n  {'):
        sys.exit('Website/changelog.json does not start as expected - not changed')
    text = '\n'.join('  ' + ln for ln in json.dumps(entry, indent=2, ensure_ascii='\\u' in src).splitlines())
    p.write_text('[\n' + text + ',\n' + src[2:], 'utf-8')
    json.loads(p.read_text('utf-8'))
    (BASE / 'dist').mkdir(exist_ok=True)
    (BASE / 'dist' / 'next_patch.json').write_text(json.dumps(
        {'to': new_gw, 'label': nxt, 'from_label': label, 'security': security, 'notes': notes}, indent=1), 'utf-8')
    print(json.dumps({'prepared': new_gw, 'was': gw, 'security': security, 'commit_these': list(STAMPED)}))


# every file prepare changes - commit exactly these (build refuses while any differs from HEAD)
STAMPED = ('version.py', 'server.py', 'static/js/app.js', 'static/index.html', 'groundwork.iss', 'groundwork_store.iss',
           'groundwork_macos.spec', 'Website/changelog.json')


# ── build ────────────────────────────────────────────────────────────────────────────────────────────────────────
def build():
    nxt = json.loads((BASE / 'dist' / 'next_patch.json').read_text('utf-8'))
    _, gw = current()
    if gw != nxt['to']:
        sys.exit(f"the working tree carries {gw}, not {nxt['to']} - run prepare first")
    # only the stamps must be committed: the zip is made from HEAD, so other uncommitted work never ships
    dirty = _git('status', '--porcelain', '--', *STAMPED)
    if dirty:
        sys.exit('commit the release stamps first (these differ from HEAD):\n' + dirty)
    head = _git('rev-parse', '--short', 'HEAD')
    sys.path.insert(0, str(BASE / 'scripts'))
    import release_sign as rs
    with tempfile.TemporaryDirectory(prefix='gw-patch-') as tmp:
        tar = Path(tmp) / 'head.tar'
        subprocess.run(['git', 'archive', '--format=tar', '-o', str(tar), 'HEAD'], cwd=BASE, check=True)
        clean = Path(tmp) / 'src'
        clean.mkdir()
        with tarfile.open(tar) as t:
            t.extractall(clean, filter='data')
        rs.BASE = clean                                  # the release tool zips what HEAD holds, nothing else
        entry = rs.patch(nxt['to'], [base_version()], nxt['notes'], (), bool(nxt['security']))
        made = clean / 'dist' / 'patches' / f"{nxt['to']}.zip"
        out = BASE / 'dist' / 'patches'
        out.mkdir(parents=True, exist_ok=True)
        (out / made.name).write_bytes(made.read_bytes())
    if hashlib.sha256((out / made.name).read_bytes()).hexdigest() != entry['sha256']:
        sys.exit('the copied zip does not match its own hash')
    vp = BASE / 'Website' / 'version.json'
    m = json.loads(vp.read_text('utf-8'))
    m['patch'] = entry
    m.pop('sig', None)                                   # signed at publish, after the files are up
    vp.write_text(json.dumps(m, indent=1), 'utf-8')
    print(json.dumps({'built': nxt['to'], 'from_commit': head, 'sha256': entry['sha256'], 'size': entry['size'],
                      'urgent': bool(nxt['security'])}))


# ── publish ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _ssh(cmd):
    return subprocess.run(['ssh', *SSH_OPTS, SERVER, cmd], capture_output=True, text=True, timeout=300)


def _scp(local, remote):
    r = subprocess.run(['scp', *SSH_OPTS, str(local), f'{SERVER}:{remote}'], capture_output=True, text=True,
                       timeout=1800)
    if r.returncode != 0:
        sys.exit(f'upload of {local} failed - stopping (not retried):\n{r.stderr.strip()}')


def _live(path):
    import certifi
    import ssl
    import urllib.request
    ctx = ssl.create_default_context(cafile=certifi.where())
    req = urllib.request.Request(SITE + path, headers={'User-Agent': 'Groundwork', 'Cache-Control': 'no-cache'})
    return urllib.request.urlopen(req, timeout=60, context=ctx).read()


def publish(dry_run):
    from core.updater import verify_manifest
    vp = BASE / 'Website' / 'version.json'
    m = json.loads(vp.read_text('utf-8'))
    p = m.get('patch') or {}
    z = BASE / 'dist' / 'patches' / f"{p.get('to')}.zip"
    _, gw = current()
    if p.get('to') != gw:
        sys.exit(f"version.json's patch is {p.get('to')}, the code is {gw} - run build first")
    if not z.exists() or hashlib.sha256(z.read_bytes()).hexdigest() != p.get('sha256'):
        sys.exit(f'{z} is missing or does not match version.json')
    if _git('status', '--porcelain', '--', 'Website/version.json', 'Website/changelog.json'):
        sys.exit('commit Website/version.json and Website/changelog.json first')
    if not KEY.exists():
        sys.exit(f'no SSH key at {KEY}')
    r = _ssh(f'test -d {SITE_DIR}/static/patches && df -Pk {SITE_DIR} | tail -1')
    if r.returncode != 0:
        sys.exit('the server refused or did not answer the one login tried - stopping, not retrying '
                 '(repeated refusals get this Mac blocked):\n' + r.stderr.strip())
    free_kb = int(r.stdout.split()[3])
    if free_kb < 200_000:
        sys.exit(f'the server has only {free_kb // 1024} MB free')
    if dry_run:
        print(json.dumps({'dry_run': True, 'would_publish': p['to'], 'server_free_mb': free_kb // 1024,
                          'urgent': bool(p.get('urgent'))}))
        return
    remote_zip = f"{SITE_DIR}/static/patches/{z.name}"
    _scp(z, remote_zip)
    r = _ssh(f'chmod 644 {remote_zip} && sha256sum {remote_zip}')
    if r.returncode != 0 or r.stdout.split()[:1] != [p['sha256']]:
        sys.exit(f'the zip on the server does not match ({r.stdout.strip()} {r.stderr.strip()}) - '
                 'version.json NOT uploaded, users unaffected')
    _scp(BASE / 'Website' / 'changelog.json', f'{SITE_DIR}/changelog.json')
    subprocess.run([sys.executable, str(BASE / 'scripts' / 'release_sign.py'), 'sign', str(vp)], check=True)
    signed = json.loads(vp.read_text('utf-8'))
    if not verify_manifest(signed):
        sys.exit('the signed version.json does not verify - NOT uploaded, users unaffected')
    _scp(vp, f'{SITE_DIR}/version.json')                 # last: the files it names are already up
    live = json.loads(_live('/version.json'))
    ok_zip = hashlib.sha256(_live(f"/static/patches/{z.name}")).hexdigest() == p['sha256']
    # Rob 2026-11-21: "always check the change log even when we push the silent updates" - the page people read
    # must name the version they were just given, with its headline
    entry = json.loads((BASE / 'Website' / 'changelog.json').read_text('utf-8'))[0]
    page = _live('/changelog').decode('utf-8', 'replace')
    import html as _html
    ok_log = (entry.get('version') == p['to'] and entry.get('label', '') in page
              and _html.escape(entry.get('headline', ''), quote=True)[:60] in page)
    result = {'published': p['to'], 'live_signature_valid': verify_manifest(live),
              'live_patch': (live.get('patch') or {}).get('to'), 'live_zip_matches': ok_zip,
              'live_changelog_shows_it': ok_log, 'urgent': bool(p.get('urgent'))}
    if not (result['live_signature_valid'] and result['live_patch'] == p['to'] and ok_zip and ok_log):
        print(json.dumps(result))
        sys.exit('the live site does not show the release as expected - look before anything else')
    # Rob 2026-11-21: nothing old left on the server. version.json names only the newest patch; the one before it is
    # kept a release longer for a copy that was mid-download when this went up. Only after the live checks passed.
    names = _ssh(f'ls -1 {SITE_DIR}/static/patches').stdout.split()
    dated = sorted((n for n in names if re.fullmatch(r'\d{8}-[\d.]+\.zip', n)),
                   key=lambda n: [int(x) for x in re.findall(r'\d+', n)])
    old = [n for n in dated[:-2] if n != z.name]
    if old:
        _ssh('rm -f ' + ' '.join(f'{SITE_DIR}/static/patches/{n}' for n in old))
    result['removed_old_patches'] = old
    print(json.dumps(result))


if __name__ == '__main__':
    sys.path.insert(0, str(BASE))
    os.chdir(BASE)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    pr = sub.add_parser('prepare')
    kind = pr.add_mutually_exclusive_group(required=True)
    kind.add_argument('--security', action='store_true')
    kind.add_argument('--weekly', action='store_true')
    pr.add_argument('--headline', required=True)
    pr.add_argument('--notes', required=True)
    pr.add_argument('--fixed', action='append', default=[])
    pr.add_argument('--improved', action='append', default=[])
    pr.add_argument('--added', action='append', default=[])
    sub.add_parser('build')
    pu = sub.add_parser('publish')
    pu.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    if a.cmd == 'prepare':
        prepare(a.security, a.headline, a.notes, a.fixed, a.improved, a.added)
    elif a.cmd == 'build':
        build()
    else:
        publish(a.dry_run)
