"""Quiet updates (gw 2.0/UPDATES_AND_WATCH.md Part 1, approved 2026-11-19: U1-U5 (a)).

A PATCH is a signed zip of Groundwork's own code - server.py and the other top-level modules, core/, static/ - for one
or more installed builds. It is downloaded and checked in the background while Groundwork is open, and kept in the
data folder; it takes effect only the next time Groundwork starts (launch.py, before the server is imported), so
nothing changes under a person while they are working. If the patched app fails to start, launch.py rolls back to
what ran before, marks the patch bad, and says so next time. Nothing is ever applied that Rob's key didn't sign.

A FULL RELEASE (a new runtime, engine or model) is downloaded and checked the same way, and installed when Groundwork
quits: the per-user installer runs silently on Windows; on the Mac a script replaces the app once Groundwork has
exited, after the new app's own code signature checks out.

The one rule that cannot bend: the manifest (version.json) carries an Ed25519 signature over everything else in it,
made by the release script with a key only Rob holds; the public half is PUBLIC_KEY below. The manifest names each
file's SHA-256, so a file is trusted only through a signed manifest. Versions only go forward. Nothing about the
household is ever sent - the check is one GET of a public file, as before.

Everything here is plain functions over a data folder, so the gate drives it with a test key and a temp folder.
"""
import base64
import hashlib
import json
import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

# U5 (a): the public half of Rob's release key, made 2026-11-19 (scripts/release_sign.py keygen; the private half is in
# the Mac's keychain as "Groundwork release key" and on Rob's backup). Nothing is ever applied that it didn't sign.
PUBLIC_KEY = '1afa0c1ae336e5dfcc9a4313efdf001f9beedbc6d0fb9832cf1ceb5caaac1b7d'

STATE = 'state.json'
KEEP = 2                                   # U: the last two versions are kept, so a rollback never needs a download
MAX_PATCH_BYTES = 64 * 1024 * 1024


# ── signatures ────────────────────────────────────────────────────────────────────────────────────────────────────
def canonical(manifest):
    """The bytes the signature covers: the manifest without its own signature, keys sorted, no spaces."""
    body = {k: v for k, v in manifest.items() if k != 'sig'}
    return json.dumps(body, sort_keys=True, separators=(',', ':')).encode('utf-8')


def verify_manifest(manifest, public_key=None):
    """True only when the manifest carries a valid Ed25519 signature by the release key."""
    key = public_key if public_key is not None else PUBLIC_KEY
    if not key or not isinstance(manifest, dict) or not manifest.get('sig'):
        return False
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        pk = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key))
        pk.verify(base64.b64decode(manifest['sig']), canonical(manifest))
        return True
    except Exception:                       # noqa: BLE001 - any failure is "not signed by us"
        return False


def sign_manifest(manifest, private_key_bytes):
    """For the release script and the gate only - the app never holds a private key."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    sk = Ed25519PrivateKey.from_private_bytes(private_key_bytes)
    body = {k: v for k, v in manifest.items() if k != 'sig'}
    return {**body, 'sig': base64.b64encode(sk.sign(canonical(body))).decode('ascii')}


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def newer(a, b):
    """Is version string a later than b? 'YYYYMMDD-R.F.W' compares as text (the date leads, zero-padded)."""
    return bool(a) and (not b or str(a) > str(b))


# ── state ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def root(data_dir):
    p = Path(data_dir) / 'updates'
    p.mkdir(parents=True, exist_ok=True)
    return p


def state(data_dir):
    try:
        return json.loads((root(data_dir) / STATE).read_text('utf-8'))
    except (OSError, ValueError):
        return {}


def _save(data_dir, st):
    p = root(data_dir) / STATE
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(st, indent=1), 'utf-8')
    os.replace(tmp, p)


# ── staging (while the app is open: download, check, keep - never apply) ───────────────────────────────────────
def patch_for(manifest, base_version, running_version):
    """The manifest's patch, when it is for this installed build and newer than what is running; else None."""
    p = (manifest or {}).get('patch')
    if not isinstance(p, dict) or not p.get('to') or not p.get('sha256') or not p.get('url'):
        return None
    if base_version not in (p.get('from') or []):
        return None
    if not newer(p['to'], running_version):
        return None
    return p


def stage_patch(data_dir, manifest, base_version, running_version, fetch, public_key=None, official_prefix=None):
    """Download and check the manifest's patch; keep it in updates/staged/. Returns the version staged, or None.
    `fetch(url) -> bytes`. Refuses an unsigned manifest, a file whose hash isn't the signed one, a patch for another
    build, an older version, a version already marked bad, and any URL off the official site."""
    if not verify_manifest(manifest, public_key):
        return None
    p = patch_for(manifest, base_version, running_version)
    if not p:
        return None
    st = state(data_dir)
    if p['to'] in (st.get('bad') or []):
        return None
    if official_prefix and not str(p['url']).startswith(official_prefix):
        return None
    staged = root(data_dir) / 'staged'
    staged.mkdir(exist_ok=True)
    target = staged / f"{p['to']}.zip"
    if target.exists() and sha256(target) == p['sha256']:
        return p['to']
    data = fetch(p['url'])
    if not data or len(data) > MAX_PATCH_BYTES or hashlib.sha256(data).hexdigest() != p['sha256']:
        return None
    tmp = target.with_suffix('.part')
    tmp.write_bytes(data)
    os.replace(tmp, target)
    st['staged'] = {'to': p['to'], 'sha256': p['sha256'], 'notes': str(p.get('notes') or '')[:600],
                    'urgent': p.get('urgent') is True,                 # U6: an urgent security fix says so
                    'corrections': p.get('corrections') or [], 'at': datetime.now().isoformat(timespec='seconds')}
    _save(data_dir, st)
    return p['to']


# ── at start (launch.py, before the server is imported) ─────────────────────────────────────────────────────────
def _safe_extract(zf, dest):
    dest = Path(dest).resolve()
    for m in zf.infolist():
        out = (dest / m.filename).resolve()
        if dest not in out.parents and out != dest:
            raise ValueError('a patch file outside its folder: ' + m.filename)
    zf.extractall(dest)


def apply_staged(data_dir):
    """Unpack a staged patch (its hash checked again) into updates/patches/<version>/ and make it the one to run.
    Returns the version applied, or None."""
    st = state(data_dir)
    sg = st.get('staged')
    if not sg:
        return None
    z = root(data_dir) / 'staged' / f"{sg['to']}.zip"
    if not z.exists() or sha256(z) != sg.get('sha256'):
        st.pop('staged', None)
        _save(data_dir, st)
        return None
    dest = root(data_dir) / 'patches' / sg['to']
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    with zipfile.ZipFile(z) as zf:
        _safe_extract(zf, dest)
    st['previous'] = st.get('current')
    st['current'] = sg['to']
    st['just_applied'] = {'from': st.get('previous'), 'to': sg['to'], 'notes': sg.get('notes', ''), 'urgent': bool(sg.get('urgent')),
                          'corrections': sg.get('corrections') or [], 'at': datetime.now().isoformat(timespec='seconds')}
    st.pop('staged', None)
    st['pending_check'] = sg['to']
    _save(data_dir, st)
    z.unlink(missing_ok=True)
    _prune(data_dir, st)
    return sg['to']


def _prune(data_dir, st):
    keep = {st.get('current'), st.get('previous')}
    pd = root(data_dir) / 'patches'
    for d in sorted(pd.iterdir()) if pd.exists() else []:
        if d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)


def active_patch(data_dir):
    """The folder of the patch to run, or None (the build as installed)."""
    cur = state(data_dir).get('current')
    if not cur:
        return None
    d = root(data_dir) / 'patches' / cur
    return d if d.exists() else None


def started_ok(data_dir):
    """launch.py, once the patched server answered: the patch passed its startup check."""
    st = state(data_dir)
    if st.pop('pending_check', None):
        _save(data_dir, st)


def roll_back(data_dir, why):
    """The patched app failed its startup check: back to what ran before, the patch marked never to apply again."""
    st = state(data_dir)
    bad = st.get('current')
    st['current'] = st.get('previous')
    st['previous'] = None
    st.pop('pending_check', None)
    if bad:
        st['bad'] = sorted(set((st.get('bad') or []) + [bad]))
        st['rolled_back'] = {'version': bad, 'why': str(why)[:300], 'at': datetime.now().isoformat(timespec='seconds')}
    st.pop('just_applied', None)
    _save(data_dir, st)
    return bad


def news(data_dir, clear=False):
    """What the first open after an update says (U3): what was applied, or rolled back. Cleared once read."""
    st = state(data_dir)
    out = {k: st[k] for k in ('just_applied', 'rolled_back') if st.get(k)}
    if clear and out:
        for k in out:
            st.pop(k, None)
        _save(data_dir, st)
    return out


# ── the import hook: patched modules ahead of the build's own ──────────────────────────────────────────────────────
def install_import_hook(patch_dir):
    """Put the patch's Python ahead of the build's (PyInstaller's archive is searched first otherwise). Only modules
    the patch contains are taken from it; everything else comes from the build as installed."""
    import importlib.machinery
    import sys
    patch_dir = str(patch_dir)

    class _PatchFinder:
        @classmethod
        def find_spec(cls, name, path=None, target=None):
            spec = importlib.machinery.PathFinder.find_spec(name, [patch_dir] if '.' not in name else
                                                            [os.path.join(patch_dir, *name.split('.')[:-1])])
            if spec is not None and spec.submodule_search_locations is not None:
                # a package in the patch: its modules first, then the build's, so one the patch leaves out still loads
                for f in sys.meta_path:
                    if f is cls or not hasattr(f, 'find_spec'):
                        continue
                    try:
                        other = f.find_spec(name, path, target)
                    except Exception:               # noqa: BLE001
                        other = None
                    if other is not None and other.submodule_search_locations:
                        for loc in other.submodule_search_locations:
                            if loc not in spec.submodule_search_locations:
                                spec.submodule_search_locations.append(loc)
                        break
            return spec

    sys.meta_path.insert(0, _PatchFinder)          # the finder alone serves the patch (not on sys.path), so the
    return _PatchFinder                             # build's own copy of a package is still found behind it


# ── full releases: downloaded and checked like a patch, installed when Groundwork quits ──────────────────────────
def release_for(manifest, platform, running_version):
    r = ((manifest or {}).get('release') or {}).get('platforms', {}).get(platform)
    if not isinstance(r, dict) or not r.get('version') or not r.get('url') or not r.get('sha256'):
        return None
    return r if newer(r['version'], running_version) else None


def stage_release(data_dir, manifest, platform, running_version, download, public_key=None, official_prefix=None):
    """`download(url, path)` streams the file to `path` (a full release is gigabytes - never held in memory)."""
    if not verify_manifest(manifest, public_key):
        return None
    r = release_for(manifest, platform, running_version)
    if not r or (official_prefix and not str(r['url']).startswith(official_prefix)):
        return None
    st = state(data_dir)
    if r['version'] in (st.get('bad') or []):
        return None
    d = root(data_dir) / 'release'
    d.mkdir(exist_ok=True)
    ext = '.exe' if platform == 'windows' else '.zip'
    target = d / f"{r['version']}{ext}"
    if not (target.exists() and sha256(target) == r['sha256']):
        tmp = target.with_suffix('.part')
        download(r['url'], tmp)
        if not tmp.exists() or sha256(tmp) != r['sha256']:
            tmp.unlink(missing_ok=True)
            return None
        os.replace(tmp, target)
    st['release_staged'] = {'version': r['version'], 'file': str(target), 'sha256': r['sha256'],
                            'notes': str(r.get('notes') or '')[:600]}
    _save(data_dir, st)
    return r['version']


def mac_app_writable(app_path):
    app = Path(app_path)
    return os.access(app, os.W_OK) and os.access(app.parent, os.W_OK)


def install_on_quit(data_dir, platform, app_path=None, run=None):
    """At quit: run the staged release. Windows - the per-user installer, silently. Mac - check the new app's code
    signature and team against the running one's, then a detached script swaps it in once this process has exited.
    `run(argv, script=None)` is injectable for the gate. Returns what was started, or why not."""
    import subprocess
    import sys
    st = state(data_dir)
    rs = st.get('release_staged')
    if not rs or not Path(rs['file']).exists() or sha256(rs['file']) != rs.get('sha256'):
        return None
    run = run or (lambda argv, script=None: subprocess.Popen(argv, start_new_session=True, close_fds=True,
                                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    if platform == 'windows':
        run([rs['file'], '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CLOSEAPPLICATIONS'])
        started = 'windows installer'
    elif platform == 'macos':
        if not app_path or not mac_app_writable(app_path):
            st['release_needs_permission'] = rs['version']          # asked once, in plain words, on the next open
            _save(data_dir, st)
            return 'needs permission'
        work = root(data_dir) / 'release' / f"{rs['version']}-app"
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        subprocess.run(['/usr/bin/ditto', '-x', '-k', rs['file'], str(work)], check=True)
        new = next(work.glob('*.app'), None)
        if new is None or not _same_signer(str(new), str(app_path)):
            st['bad'] = sorted(set((st.get('bad') or []) + [rs['version']]))
            st.pop('release_staged', None)
            _save(data_dir, st)
            return 'refused: signature'
        old = root(data_dir) / 'release' / 'previous.app'
        script = root(data_dir) / 'release' / 'swap.sh'
        script.write_text('\n'.join([
            '#!/bin/sh',
            f'while kill -0 {os.getpid()} 2>/dev/null; do sleep 1; done',
            f'rm -rf "{old}"',
            f'mv "{app_path}" "{old}" && /usr/bin/ditto "{new}" "{app_path}" || mv "{old}" "{app_path}"',
            '']), 'utf-8')
        os.chmod(script, 0o700)
        run(['/bin/sh', str(script)], script=str(script))
        started = 'mac swap'
    else:
        return None
    st['release_installing'] = {'version': rs['version'], 'at': datetime.now().isoformat(timespec='seconds'),
                                'notes': rs.get('notes', '')}
    st.pop('release_staged', None)
    _save(data_dir, st)
    return started


def _same_signer(new_app, running_app):
    """The new app's code signature is valid, it is the same app (bundle identifier), and it is signed by the same
    team as the app running now - an ad hoc build (no team, as Groundwork's Mac builds are today) matching an ad hoc
    one. What makes the download trustworthy is the release key's signature over its SHA-256 (verified before it was
    kept); this check is that the bundle arrived whole and is the app it should be."""
    import re
    import subprocess

    def info(app):
        r = subprocess.run(['/usr/bin/codesign', '-dv', '--verbose=2', app], capture_output=True, text=True)
        t = re.search(r'TeamIdentifier=(\S+)', r.stderr or '')
        i = re.search(r'^Identifier=(\S+)', r.stderr or '', re.M)
        team = t.group(1) if t and t.group(1) != 'not' else None
        return (i.group(1) if i else None), team
    ok = subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', new_app], capture_output=True).returncode == 0
    (id_new, team_new), (id_run, team_run) = info(new_app), info(running_app)
    return ok and id_new is not None and id_new == id_run and team_new == team_run
