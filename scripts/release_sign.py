"""The release script's half of quiet updates (gw 2.0/UPDATES_AND_WATCH.md Part 1, U5 (a) ruled 2026-11-19).

    python scripts/release_sign.py keygen
        Once, by Rob, on the Mac. Makes the Ed25519 release key, keeps the private half in this Mac's keychain
        ("Groundwork release key") and prints it once for the paper / USB backup. Prints the public half to put in
        core/updater.py PUBLIC_KEY (that change ships in a full release - the app trusts nothing until it has it).

    python scripts/release_sign.py patch <to-version> <from-version> [<from-version> ...] --notes "..." [--correction "..."]
                                         [--urgent]   (a security fix shipped at once: U6, Rob 2026-11-20)
        Builds dist/patches/<to>.zip: all of Groundwork's own code (the top-level modules, core/, historian/, static/)
        as the working tree has it, for the installed builds named. Prints its SHA-256 and size.

    python scripts/release_sign.py sign <manifest.json>
        Signs a version.json in place with the keychain key. Run last, after the files it names are on the site
        (the standing rule: version.json goes last).

Nothing here uploads anything. The private key never leaves the keychain except the one printout at keygen.
"""
import base64
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
KEYCHAIN_SERVICE = 'Groundwork release key'
NOT_APP = {'launch.py', 'build_info.py', 'dev_server.py', 'smoke_test.py', 'migrate.py', 'build_icns.py',
           'fetch_model.py', 'diagnose_link.py', 'engine_8gb_test.py', 'llm_model_eval.py', 'llm_runtime_spike.py',
           'delivered_fuel_sim.py', 'jev_category_screen.py'}


def _keychain_get():
    r = subprocess.run(['security', 'find-generic-password', '-s', KEYCHAIN_SERVICE, '-w'], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit('No release key in this keychain. Run: python scripts/release_sign.py keygen')
    return bytes.fromhex(r.stdout.strip())


def keygen():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    r = subprocess.run(['security', 'find-generic-password', '-s', KEYCHAIN_SERVICE], capture_output=True)
    if r.returncode == 0:
        sys.exit('A release key already exists in this keychain - not replaced.')
    sk = Ed25519PrivateKey.generate()
    raw = sk.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    pub = sk.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    subprocess.run(['security', 'add-generic-password', '-s', KEYCHAIN_SERVICE, '-a', 'groundwork', '-w', raw.hex()],
                   check=True)
    print('Private key (write this down or copy it to a USB stick, then keep it somewhere safe - shown once):')
    print('   ', raw.hex())
    print('Public key - set core/updater.py PUBLIC_KEY to this, and ship it in a full release:')
    print('   ', pub.hex())


def _code_files():
    for p in sorted(BASE.glob('*.py')):
        if p.name not in NOT_APP and not p.name.startswith(('build', 'test_')):
            yield p, p.name
    for folder in ('core', 'historian', 'static'):
        for p in sorted((BASE / folder).rglob('*')):
            if p.is_file() and '__pycache__' not in p.parts and p.name != '.DS_Store':
                yield p, str(p.relative_to(BASE))


def patch(to, froms, notes='', corrections=(), urgent=False):
    out = BASE / 'dist' / 'patches'
    out.mkdir(parents=True, exist_ok=True)
    z = out / f'{to}.zip'
    with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as zf:
        for p, arc in _code_files():
            zf.write(p, arc)
    digest = hashlib.sha256(z.read_bytes()).hexdigest()
    entry = {'to': to, 'from': list(froms), 'sha256': digest, 'size': z.stat().st_size,
             # under /static/, which the website already serves, as it serves the installers
             'url': f'https://groundworkfinance.app/static/patches/{to}.zip',
             'notes': notes, 'corrections': list(corrections)}
    if urgent:                         # U6 (Rob 2026-11-20): a security fix, shipped outside the normal schedule, says so
        entry['urgent'] = True
    print(json.dumps({'patch': entry}, indent=1))
    return entry


def sign(path):
    from core.updater import sign_manifest
    p = Path(path)
    m = json.loads(p.read_text('utf-8'))
    p.write_text(json.dumps(sign_manifest(m, _keychain_get()), indent=1), 'utf-8')
    print('signed', p)


if __name__ == '__main__':
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == 'keygen':
        keygen()
    elif a[0] == 'sign' and len(a) == 2:
        sign(a[1])
    elif a[0] == 'patch' and len(a) >= 3:
        args, notes, corr, urgent = [], '', [], False
        it = iter(a[1:])
        for x in it:
            if x == '--notes':
                notes = next(it, '')
            elif x == '--correction':
                corr.append(next(it, ''))
            elif x == '--urgent':
                urgent = True
            else:
                args.append(x)
        patch(args[0], args[1:], notes, corr, urgent)
    else:
        sys.exit(__doc__)
