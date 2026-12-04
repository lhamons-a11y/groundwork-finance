"""U6 (UPDATES_AND_WATCH.md, Rob 2026-11-20): an urgent security fix tells people it is one - shipped right away,
outside the normal update schedule - in the same words wherever they see it. An ordinary patch never says so.

    U1  the release tool marks a patch built with --urgent, and only then
    U2  the updater carries the mark from the signed manifest to the first-open note (staged -> just_applied)
    U3  the app's note leads with "Urgent security fix" and the sentence, only for an urgent patch
    U4  the changelog page shows the badge and the sentence for an entry marked urgent, and for no other; the app and
        the website say the same sentence; 2.1.47.2 is marked
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def run(ctx):
    check = ctx.check
    base = Path(ctx.BASE)
    sign = (base / 'scripts' / 'release_sign.py').read_text('utf-8')
    check('s327 U1 the release tool marks a patch urgent only when built with --urgent',
          "elif x == '--urgent':" in sign and "if urgent:" in sign and "entry['urgent'] = True" in sign)

    # U2: through the real updater, with a manifest signed by a throwaway key
    from core import updater
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    sk = Ed25519PrivateKey.generate()
    raw = sk.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    pub = sk.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    got = {}
    for urgent in (True, False):
        d = Path(tempfile.mkdtemp())
        z = d / 'p.zip'
        with zipfile.ZipFile(z, 'w') as zf:
            zf.writestr('version.py', 'VERSION = "9"\n')
        data = z.read_bytes()
        import hashlib
        p = {'to': '20991231-9.9.9', 'from': ['20000101-1.0'], 'sha256': hashlib.sha256(data).hexdigest(),
             'url': 'https://groundworkfinance.app/static/patches/x.zip', 'notes': 'n', 'corrections': []}
        if urgent:
            p['urgent'] = True
        m = updater.sign_manifest({'latest': '20000101-1.0', 'patch': p}, raw)
        updater.stage_patch(d, m, '20000101-1.0', '20000101-1.0', lambda u: data, public_key=pub,
                            official_prefix='https://groundworkfinance.app/')
        updater.apply_staged(d)
        got[urgent] = updater.state(d).get('just_applied', {}).get('urgent')
        shutil.rmtree(d, ignore_errors=True)
    check(f's327 U2 the mark reaches the first-open note, and an ordinary patch has none ({got})',
          got.get(True) is True and got.get(False) is False)

    # U3
    app = ctx.app_src
    fn = app[app.index('function _quietUpdateHTML(st) {'):app.index('async function _quietUpdateSeen()')]
    line = app.split('const _GW_URGENT_LINE = "')[1].split('";')[0] if 'const _GW_URGENT_LINE = "' in app else ''
    check('s327 U3 the app\'s note leads with "Urgent security fix" and the sentence, only when the patch is urgent',
          'const urgent = a.urgent ?' in fn and 'Urgent security fix' in fn and '${urgent}<strong>' in fn
          and "outside Groundwork's normal update schedule" in line)

    # U4: the changelog page, rendered
    site_dir = tempfile.mkdtemp()
    log = json.loads((base / 'Website' / 'changelog.json').read_text('utf-8'))
    shutil.copy(base / 'Website' / 'changelog.json', Path(site_dir) / 'changelog.json')
    old = os.environ.get('GW_SITE_DATA')
    os.environ['GW_SITE_DATA'] = site_dir
    sys.path.insert(0, str(base / 'Website'))
    try:
        import importlib
        import website as W
        importlib.reload(W)
        page = W.app.test_client().get('/changelog').get_data(as_text=True)
        same = W.URGENT_LINE == line
    finally:
        sys.path.remove(str(base / 'Website'))
        sys.modules.pop('website', None)
        if old is None:
            os.environ.pop('GW_SITE_DATA', None)
        else:
            os.environ['GW_SITE_DATA'] = old
        shutil.rmtree(site_dir, ignore_errors=True)
    urgent_n = sum(1 for e in log if e.get('urgent'))
    marked = next((e for e in log if e.get('label') == '2.1.47.2'), {}).get('urgent') is True
    check(f's327 U4 the changelog shows the badge once per urgent entry ({page.count(">Urgent security fix<")} of {urgent_n}), '
          f'the app and website say the same sentence ({same}), and 2.1.47.2 is marked ({marked})',
          page.count('>Urgent security fix<') == urgent_n >= 1 and same and marked)
