"""What a built installer carries, written by each build next to its installer (Rob 2026-11-21: "Show the current
version numbers and that a new clean install has the updates already").

    python scripts/build_versions.py <built app folder> <out.json>

Reads the version from the BUILT app - the static/js/app.js PyInstaller put in the bundle, and on macOS the bundle's
Info.plist - not only from the source, so a stale file in the bundle is seen. The Windows installer is compressed
solid (Inno Setup, lzma2), so this record, made from dist/ just before Inno Setup packs it, is how its contents are
known afterwards. Never fails a build: anything it can't read is written as null with the reason.
"""
import json
import plistlib
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def _grab(path, pattern):
    try:
        m = re.search(pattern, Path(path).read_text(encoding='utf-8', errors='replace'), re.M)
        return m.group(1) if m else None
    except OSError:
        return None


def main(built, out):
    built = Path(built)
    rec = {'errors': []}
    rec['source'] = {
        'version': _grab(BASE / 'version.py', r'^VERSION\s*=\s*"([^"]+)"'),
        'gw_version': _grab(BASE / 'server.py', r"^GW_VERSION\s*=\s*'([^']+)'"),
        'base_version': _grab(BASE / 'build_info.py', r"^BASE_VERSION\s*=\s*'([^']+)'"),
    }
    appjs = [p for p in built.rglob('app.js') if p.parent.name == 'js' and p.parent.parent.name == 'static']
    if appjs:
        rec['bundle_gw_version'] = _grab(appjs[0], r"^const GW_VERSION = '([^']+)';")
        rec['bundle_app_js'] = str(appjs[0].relative_to(built))
    else:
        rec['bundle_gw_version'] = None
        rec['errors'].append(f'no static/js/app.js under {built}')
    plist = next(iter(built.rglob('Contents/Info.plist')), None) if built.exists() else None
    if plist:
        try:
            info = plistlib.loads(plist.read_bytes())
            rec['bundle_short_version'] = info.get('CFBundleShortVersionString')
        except Exception as e:                       # noqa: BLE001 - recorded, never raised
            rec['errors'].append(f'Info.plist: {e}')
    Path(out).write_text(json.dumps(rec, indent=1), encoding='utf-8')
    print(json.dumps(rec))


if __name__ == '__main__':
    try:
        main(sys.argv[1], sys.argv[2])
    except Exception as e:                           # noqa: BLE001 - a build is never failed by its record
        Path(sys.argv[2]).write_text(json.dumps({'errors': [f'{type(e).__name__}: {e}']}), encoding='utf-8')
