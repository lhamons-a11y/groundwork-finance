"""The holes the watcher's first security run found (UPDATES_AND_WATCH.md W11, 2026-11-20), held shut.

    C1  no exported cell runs as a formula: a text cell starting = + - @ or a tab gets a leading apostrophe, a number
        keeps its sign; through the real Settings export. The proof: the plain csv writer put back fails C1.
    C2  the import preview refuses what it can't read plainly - random bytes are a 400 with no internal error text;
        a file with bare carriage returns is read; a file over 20 MB is refused (413) without being read
    C3  the website: no default admin password (admin locked until one is set), a wrong guess compared in constant
        time, and HSTS, nosniff and SAMEORIGIN framing on every page
"""
import csv
import io
import json
import os
import sys
from pathlib import Path


def run(ctx):
    check = ctx.check
    from core import csv_safe
    import server

    # ── C1 ──
    cells = ['=1+1', '+cmd|"/c calc"!A1', '@SUM(1+1)', '-HYPERLINK("x")', '\tTAB', '-12.34', '+5', '1,234.56', 'COFFEE']
    want = ["'=1+1", '\'+cmd|"/c calc"!A1', "'@SUM(1+1)", '\'-HYPERLINK("x")', "'\tTAB", '-12.34', '+5', '1,234.56', 'COFFEE']
    got = [csv_safe.cell(c) for c in cells]
    check(f's326 C1 a formula-like text cell is made text; a number keeps its sign ({got})', got == want)

    a = ctx.c.post('/api/accounts', headers=ctx.HJ, data=json.dumps({'name': 's326 Wallet', 'type': 'cash'}))
    aid = ((a.get_json() or {}).get('data') or {}).get('id')

    def export_cells():
        r = ctx.c.post('/api/transactions', headers=ctx.HJ, data=json.dumps({
            'account_id': aid, 'date': '2026-01-05', 'amount': 3.21, 'type': 'debit',
            'description': '=HYPERLINK("http://example.invalid","x")', 'source': 'manual', 'category': 'Other'}))
        tid = ((r.get_json() or {}).get('data') or {}).get('id')
        e = ctx.c.post('/api/settings/export-to-file', headers=ctx.HJ, data=json.dumps({'format': 'csv'}))
        path = ((e.get_json() or {}).get('data') or {}).get('path')
        rows = list(csv.reader(open(path, newline='', encoding='utf-8'))) if path and Path(path).exists() else []
        if tid:
            ctx.c.delete(f'/api/transactions/{tid}', headers=ctx.H)
        if path:
            Path(path).unlink(missing_ok=True)
        return [c for row in rows for c in row if 'HYPERLINK' in c]

    real = export_cells()
    check(f's326 C1 the Settings export writes the planted formula as text ({real})', real and all(c.startswith("'=") for c in real))
    orig = csv_safe.writer
    try:
        csv_safe.writer = csv.writer                                     # the hole put back
        caught = export_cells()
    finally:
        csv_safe.writer = orig
    check(f's326 C1 the proof: the plain csv writer put back writes a live formula ({caught})',
          caught and any(c.startswith('=') for c in caught))
    if aid:
        ctx.c.delete(f'/api/accounts/{aid}', headers=ctx.H)

    # ── C2 ──
    def preview(data, name='f.csv'):
        r = ctx.c.post('/api/import/preview', headers=ctx.H, data={'file': (io.BytesIO(data), name)},
                       content_type='multipart/form-data')
        return r.status_code, r.get_data(as_text=True), (r.get_json() or {})
    code, text, _ = preview(bytes(range(256)) * 400)
    check(f's326 C2 random bytes: refused plainly, no internal error text ({code}: {text[:90]})',
          code < 500 and 'Traceback' not in text and 'new-line character' not in text and 'Preview failed' not in text)
    code, text, body = preview(b'Date,Description,Amount\r2026-01-05,COFFEE,-3.50\r2026-01-06,TEA,-2.00\r')
    n = len((body.get('data') or {}).get('records') or [])
    check(f's326 C2 a file with bare carriage returns is read ({code}, {n} lines)', code == 200 and n == 2)
    code, text, _ = preview(b'Date,Description,Amount\n' + b'2026-01-05,COFFEE,-3.50\n' * 900_000)
    check(f's326 C2 a file over 20 MB is refused without being read ({code})', code == 413 and '20 MB' in text)

    # ── C3 ──
    import tempfile
    site_dir = tempfile.mkdtemp()
    old_env = {k: os.environ.get(k) for k in ('GW_SITE_DATA', 'ADMIN_PASSWORD')}
    os.environ['GW_SITE_DATA'] = site_dir
    os.environ.pop('ADMIN_PASSWORD', None)
    sys.path.insert(0, str(ctx.BASE / 'Website'))
    try:
        import importlib
        import website as W
        importlib.reload(W)
        wc = W.app.test_client()
        r = wc.get('/admin')
        locked = r.status_code == 503 and 'locked' in r.get_data(as_text=True)
        r2 = wc.post('/admin', data={'password': 'changeme'})
        no_default = r2.status_code == 503 and not W.ADMIN_PASSWORD
        h = wc.get('/').headers
        hdrs = (h.get('Strict-Transport-Security', '').startswith('max-age=') and h.get('X-Content-Type-Options') == 'nosniff'
                and h.get('X-Frame-Options') == 'SAMEORIGIN')
        src = (ctx.BASE / 'Website' / 'website.py').read_text('utf-8')
    finally:
        sys.path.remove(str(ctx.BASE / 'Website'))
        sys.modules.pop('website', None)
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    check(f's326 C3 the website has no default admin password: locked until one is set ({locked}, {no_default})',
          locked and no_default and "os.environ.get('ADMIN_PASSWORD', '')" in src and 'hmac.compare_digest(' in src)
    check('s326 C3 every page carries HSTS, nosniff and SAMEORIGIN framing', hdrs)
