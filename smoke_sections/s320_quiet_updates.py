"""Quiet updates (gw 2.0/UPDATES_AND_WATCH.md Part 1, approved 2026-11-19: U1-U5 (a)) - with a test key, in a temp folder.

    Q1  only what the release key signed is ever staged: unsigned, tampered, another key's - all refused
    Q2  a patch for another build, an older version, one marked bad, one off the official site, a file whose hash
        isn't the signed one - all refused
    Q3  nothing is applied while Groundwork is open: staging changes nothing that runs; the next start applies it
    Q4  a patch's modules load ahead of the build's (the import hook), packages included
    Q5  a patch that fails its startup check rolls back by itself, is never applied again, and is said
    Q6  the first open says what was applied and the figures it moved (U3), once
    Q7  the Settings switch turns it off (U1), and the check sends nothing of the household - one GET of the manifest
    Q8  a full release goes in at quit: silently on Windows, by a checked swap on the Mac, or asked for once
    Q9  launch.py applies before the server is imported, rolls back on a failed start, installs a release at quit
"""
import base64
import hashlib
import json
import sys
import tempfile
import zipfile
from pathlib import Path


def _key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    sk = Ed25519PrivateKey.generate()
    raw = sk.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    pub = sk.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    return raw, pub


def _zip(files):
    import io
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return b.getvalue()


def run(ctx):
    check = ctx.check
    from core import updater as U
    raw, pub = _key()
    raw2, pub2 = _key()
    PREFIX = 'https://groundworkfinance.app/'
    base_v, run_v, to_v = '20261113-2.1.46', '20261113-2.1.46', '20261120-2.1.47'
    payload = _zip({'s320probe.py': 'X = 2\n', 's320pkg/__init__.py': '', 's320pkg/inner.py': 'Y = "patched"\n',
                    'static/js/s320.js': 'var s320 = 1;\n'})
    digest = hashlib.sha256(payload).hexdigest()
    url = PREFIX + f'patches/{to_v}.zip'

    def manifest(**over):
        p = {'to': to_v, 'from': [base_v], 'sha256': digest, 'url': url, 'notes': 'Fixes to net worth.',
             'corrections': ['Net worth: a card in credit no longer counts as debt.']}
        p.update(over)
        return {'latest': to_v, 'url': PREFIX + 'download', 'patch': p}

    asked = []

    def fetch(u):
        asked.append(u)
        return payload

    with tempfile.TemporaryDirectory() as dd:
        signed = U.sign_manifest(manifest(), raw)
        tampered = dict(signed, patch=dict(signed['patch'], url=PREFIX + 'evil.zip'))
        other = U.sign_manifest(manifest(), raw2)
        unsigned = manifest()
        r = [U.stage_patch(dd, m, base_v, run_v, fetch, pub, PREFIX) for m in (unsigned, tampered, other)]
        check(f's320 Q1 unsigned, tampered and another key\'s manifests are refused, and nothing is fetched ({r}, {asked})',
              r == [None, None, None] and not asked)
        cases = {
            'another build': U.sign_manifest(manifest(**{'from': ['20250101-1.0.0']}), raw),
            'older version': U.sign_manifest(manifest(to='20261101-2.1.40'), raw),
            'off the site': U.sign_manifest(manifest(url='https://example.com/p.zip'), raw),
            'wrong hash': U.sign_manifest(manifest(sha256='0' * 64), raw),
        }
        got = {k: U.stage_patch(dd, m, base_v, run_v, fetch, pub, PREFIX) for k, m in cases.items()}
        check(f's320 Q2 another build, an older version, off the official site and a wrong hash are refused ({got})',
              all(v is None for v in got.values()))

        asked.clear()
        staged = U.stage_patch(dd, signed, base_v, run_v, fetch, pub, PREFIX)
        before = (U.active_patch(dd), U.state(dd).get('current'))
        check(f's320 Q3 a signed patch is staged and nothing runs from it yet ({staged}; running {before})',
              staged == to_v and before == (None, None) and asked == [url])
        applied = U.apply_staged(dd)
        pdir = U.active_patch(dd)
        check(f's320 Q3 the next start applies it ({applied}; {pdir and pdir.name})',
              applied == to_v and pdir is not None and (pdir / 's320probe.py').exists() and (pdir / 'static/js/s320.js').exists())

        # Q4: the import hook - a build module and a package, overridden by the patch
        with tempfile.TemporaryDirectory() as build:
            Path(build, 's320probe.py').write_text('X = 1\n')
            Path(build, 's320pkg').mkdir()
            Path(build, 's320pkg', '__init__.py').write_text('')
            Path(build, 's320pkg', 'inner.py').write_text('Y = "build"\n')
            Path(build, 's320pkg', 'other.py').write_text('Z = "build only"\n')
            sys.path.insert(0, build)
            finder = None
            try:
                finder = U.install_import_hook(pdir)
                for m in ('s320probe', 's320pkg', 's320pkg.inner', 's320pkg.other'):
                    sys.modules.pop(m, None)
                import s320probe
                import s320pkg.inner
                import s320pkg.other
                got = (s320probe.X, s320pkg.inner.Y, s320pkg.other.Z)
            finally:
                if finder in sys.meta_path:
                    sys.meta_path.remove(finder)
                for p in (build, str(pdir)):
                    while p in sys.path:
                        sys.path.remove(p)
                for m in ('s320probe', 's320pkg', 's320pkg.inner', 's320pkg.other'):
                    sys.modules.pop(m, None)
        check(f's320 Q4 the patch\'s modules load ahead of the build\'s, packages too ({got})',
              got == (2, 'patched', 'build only'))

        news = U.news(dd)
        check(f"s320 Q6 the first open says what was applied and the figures it moved ({news.get('just_applied', {}).get('corrections')})",
              news.get('just_applied', {}).get('to') == to_v and news['just_applied']['corrections'])
        U.news(dd, clear=True)
        check('s320 Q6 and only once', U.news(dd) == {})

        bad = U.roll_back(dd, 'the server did not start')
        again = U.stage_patch(dd, signed, base_v, run_v, fetch, pub, PREFIX)
        st = U.state(dd)
        check(f"s320 Q5 a failed start rolls back by itself, is never applied again, and is said ({bad}; current "
              f"{st.get('current')}; again {again}; {U.news(dd).get('rolled_back', {}).get('version')})",
              bad == to_v and st.get('current') is None and again is None and U.active_patch(dd) is None
              and U.news(dd).get('rolled_back', {}).get('version') == to_v)

        # Q8: full releases at quit
        rel_bytes = b'installer'
        rel = {'release': {'platforms': {'windows': {'version': '20261201-2.2.0', 'url': PREFIX + 'Groundwork-2.2.0.exe',
                                                     'sha256': hashlib.sha256(rel_bytes).hexdigest()},
                                         'macos': {'version': '20261201-2.2.0', 'url': PREFIX + 'Groundwork-2.2.0.zip',
                                                   'sha256': hashlib.sha256(rel_bytes).hexdigest()}}}}
        rsigned = U.sign_manifest(rel, raw)
        dl = lambda u, path: Path(path).write_bytes(rel_bytes)
        with tempfile.TemporaryDirectory() as d2:
            v = U.stage_release(d2, rsigned, 'windows', run_v, dl, pub, PREFIX)
            ran = []
            started = U.install_on_quit(d2, 'windows', run=lambda argv, script=None: ran.append(argv))
            check(f's320 Q8 Windows: the release runs silently at quit ({v}; {ran and ran[0][1:]})',
                  v == '20261201-2.2.0' and started == 'windows installer' and ran
                  and ran[0][1:4] == ['/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'])
        with tempfile.TemporaryDirectory() as d3:
            U.stage_release(d3, rsigned, 'macos', run_v, dl, pub, PREFIX)
            locked = Path(d3, 'Locked', 'Groundwork.app')
            locked.mkdir(parents=True)
            locked.parent.chmod(0o500)
            try:
                started = U.install_on_quit(d3, 'macos', str(locked), run=lambda argv, script=None: None)
            finally:
                locked.parent.chmod(0o700)
            check(f"s320 Q8 Mac: where Groundwork can't replace itself it asks once, never forces ({started}; "
                  f"{U.state(d3).get('release_needs_permission')})",
                  started == 'needs permission' and U.state(d3).get('release_needs_permission') == '20261201-2.2.0')

    # Q7: the server's tick - off by the switch; on, it asks for the manifest and nothing else, with no household data
    import server
    from core.database import AppSetting, db_session
    with db_session() as s:
        row = s.query(AppSetting).filter_by(key='auto_update').first()
        was = row.value if row else None
        if row is None:
            row = AppSetting(key='auto_update', value='off')
            s.add(row)
        else:
            row.value = 'off'
        s.commit()
    asked.clear()
    off = server.quiet_update_tick(fetch=lambda u: asked.append(u) or b'{}', public_key=pub)
    with db_session() as s:
        s.query(AppSetting).filter_by(key='auto_update').first().value = 'on'
        s.commit()
    signed_m = json.dumps(U.sign_manifest({'latest': '20261113-2.1.46'}, raw)).encode()
    on = server.quiet_update_tick(fetch=lambda u: asked.append(u) or signed_m, public_key=pub)
    with db_session() as s:
        r2 = s.query(AppSetting).filter_by(key='auto_update').first()
        if was is None:
            s.delete(r2)
        else:
            r2.value = was
        s.commit()
    status = (ctx.c.get('/api/update-status', headers=ctx.H).get_json() or {}).get('data') or {}
    check(f's320 Q7 the Settings switch turns it off; on, the check is one GET of the manifest with nothing of the '
          f'household in it ({off}; {on}; asked {asked})',
          off == {'off': True} and on.get('signed') is True and asked == [server.UPDATE_MANIFEST_URL]
          and '?' not in asked[0] and 'on' in status and 'signed_updates' in status)
    html = (Path(ctx.BASE) / 'static' / 'index.html').read_text(encoding='utf-8')
    check('s320 Q7 the switch is in Settings, on by default, and the Dashboard says what an update did (U3)',
          'id="settingsAutoUpdate" checked' in html and 'Update Groundwork by itself when it is closed' in html
          and "updated itself to ${esc(a.to)} while it was closed" in ctx.app_src
          and "st && st.on && st.signed_updates && !st.needs_permission" in ctx.app_src)

    # Q9: launch.py's order
    lp = (Path(ctx.BASE) / 'launch.py').read_text(encoding='utf-8')
    main = lp[lp.index('def main():'):]
    check('s320 Q9 launch.py applies a patch before the server is imported, rolls back on a failed start, and '
          'installs a release only after the window has closed',
          main.index('_apply_quiet_update()') < main.index("target=_start_server")
          and "_roll_back_and_restart('the server did not start" in main
          # 2026-11-21: the close-time steps live in _shut_down(), which macOS Quit runs too (webview.start() never
          # returns on Quit); main() calls it once the window loop ends
          and main.index('webview.start(debug=False)') < main.index('_shut_down()')
          and (sd := lp[lp.index('def _shut_down():'):lp.index('def _close_on_app_quit():')]).index('_stop_engine()')
          < sd.index('_install_release_on_quit()')
          and "if _PATCH['dir'] is not None and (_PATCH['dir'] / 'static').is_dir():" in lp)
    import build_info
    check(f's320 the installed build\'s version is never ahead of the running code ({build_info.BASE_VERSION} / '
          f'{server.GW_VERSION}); with no release key nothing is ever applied',
          build_info.BASE_VERSION <= server.GW_VERSION and not U.verify_manifest(U.sign_manifest({'a': 1}, raw), None)
          if U.PUBLIC_KEY is None else build_info.BASE_VERSION <= server.GW_VERSION)
