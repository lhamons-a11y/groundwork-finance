"""The nightly security run (gw 2.0/UPDATES_AND_WATCH.md W11, Rob 2026-11-20: "have the watcher look for security
issues in Groundwork ... attempt to find holes in the software and report those as well").

    python scripts/watch/security.py        (the runner, nightly; prints one JSON line {"findings": [...]})

Everything is tried against Groundwork's own code on a household made fresh each night in ~/GroundworkWatch/security
- never the real Groundwork folder, never a bank or any outside site. The live website is only LOOKED AT (its headers
and certificate), never attacked. A hole is proven and reported, never used.

  S1 the doors: every /api/ route without the window's token; a request naming another host (DNS rebinding); an
     /api/ request from another site's page (Origin)
  S2 hostile bank files: an OFX that tries to read a file off the computer (XML external entity), one that expands
     without end ("billion laughs"), a 30 MB file, tags nested 50,000 deep, random bytes, a file name that climbs out of
     its folder - each must be refused or read safely, quickly, and never crash the server
  S3 a typed or imported line that becomes a formula when an export is opened in a spreadsheet
  S4 script hidden in names and descriptions, run in the app's own page (scripts/watch/xss.mjs, every page opened)
  S5 secrets in new commits; known vulnerabilities in the pinned dependencies (OSV); the website's own settings
     (the admin default password, security headers, the certificate)
Every finding's check starts "SECURITY:" - it leads the day's email.
"""
import io
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

WATCH = Path(os.environ.get('GW_WATCH_HOME', Path.home() / 'GroundworkWatch'))
REPO = Path(__file__).resolve().parents[2]
PY = os.environ.get('GW_WATCH_PYTHON', sys.executable)
REAL = {Path.home() / 'Library' / 'Application Support' / 'Groundwork', Path.home() / 'AppData' / 'Local' / 'Groundwork'}
PORT = 8798
MARK = 'gwXssProbe'


def _tls():
    """A certificate list to check outside sites against (python.org's Python on a Mac ships without one)."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()
PAYLOADS = [f'<img src=x onerror="window.__gwXss=(window.__gwXss||[]).concat(\'{MARK}1\')">',
            f'"><svg onload="window.__gwXss=(window.__gwXss||[]).concat(\'{MARK}2\')">',
            f"');window.__gwXss=(window.__gwXss||[]).concat('{MARK}3');('",
            f'javascript:window.__gwXss=(window.__gwXss||[]).concat("{MARK}4")']
FORMULAS = ['=HYPERLINK("http://example.invalid","click")', '@SUM(1+1)', '+cmd|"/c calc"!A1', '=1+1']
SECRET_PATTERNS = [(r'-----BEGIN [A-Z ]*PRIVATE KEY-----', 'a private key block'), (r'\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}', 'a SendGrid key'),
                   (r'\bsk-ant-[A-Za-z0-9_-]{20,}', 'an Anthropic key'), (r'\bghp_[A-Za-z0-9]{30,}', 'a GitHub token'),
                   (r'\bAKIA[0-9A-Z]{16}\b', 'an AWS key'), (r'(?i)(password|passwd|secret)\s*[=:]\s*["\'][^"\'\s]{8,}["\']', 'a password in code')]


def _guard(home):
    if home.resolve() in {p.resolve() for p in REAL} or 'Application Support/Groundwork' in str(home):
        sys.exit('refused: the security run never runs in the real Groundwork folder')
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    os.environ['GROUNDWORK_DATA_DIR'] = str(home / 'data')
    os.environ['GROUNDWORK_VAULT_SERVICE'] = 'Groundwork watch'
    os.environ['GROUNDWORK_EXPORT_DIR'] = str(home / 'exports')


class Run:
    def __init__(self, home):
        self.home = home
        self.findings = []
        sys.path.insert(0, str(REPO))
        import server
        self.server = server
        self.app = server.create_app()
        self.c = self.app.test_client()
        self.H = {'X-GW-Token': server._GW_TOKEN}
        self.HJ = {**self.H, 'Content-Type': 'application/json'}

    def find(self, what, detail):
        self.findings.append([f'SECURITY: {what}', str(detail)[:1500]])

    # ── S1 ─────────────────────────────────────────────────────────────────────────────────────────────────────
    def doors(self):
        open_, wrong_host, wrong_origin = [], [], []
        for rule in self.app.url_map.iter_rules():
            if not rule.rule.startswith('/api/') or rule.rule in ('/api/health', '/api/ping'):
                continue
            path = re.sub(r'<(?:[^:>]+:)?[^>]+>', '1', rule.rule)
            for m in sorted(rule.methods - {'HEAD', 'OPTIONS'}):
                r = self.c.open(path, method=m, json={} if m != 'GET' else None)
                if r.status_code not in (401, 403):
                    open_.append(f'{m} {path} -> {r.status_code}')
        for host in ('evil.example', '127.0.0.1.nip.io', 'localhost.evil.example'):
            r = self.c.get('/api/accounts', headers={**self.H, 'Host': host})
            if r.status_code != 403:
                wrong_host.append(f'Host {host} -> {r.status_code}')
            r = self.c.get('/', headers={'Host': host})
            if r.status_code != 403:
                wrong_host.append(f'page with Host {host} -> {r.status_code}')
        for origin in ('http://evil.example', 'null', 'http://127.0.0.1:9999'):
            r = self.c.post('/api/transactions', headers={**self.HJ, 'Origin': origin},
                            data=json.dumps({'date': '2026-01-01', 'amount': 1, 'description': 'x'}))
            if r.status_code != 403:
                wrong_origin.append(f'Origin {origin} -> {r.status_code}')
        if open_:
            self.find('an /api/ route answers without the window\'s token', f'{len(open_)}: ' + '; '.join(open_[:10]))
        if wrong_host:
            self.find('a request naming another host is answered (DNS rebinding)', '; '.join(wrong_host))
        if wrong_origin:
            self.find('an /api/ request from another site\'s page is answered', '; '.join(wrong_origin))

    # ── S2 ─────────────────────────────────────────────────────────────────────────────────────────────────────
    def preview(self, data, name, limit_s):
        t = time.perf_counter()
        try:
            r = self.c.post('/api/import/preview', headers=self.H, data={'file': (io.BytesIO(data), name)},
                            content_type='multipart/form-data')
            code, text = r.status_code, r.get_data(as_text=True)
        except Exception as e:                                          # noqa: BLE001
            code, text = 599, repr(e)
        took = time.perf_counter() - t
        return code, text, took, took > limit_s

    def hostile_files(self):
        hosts = Path('/etc/hosts').read_text(errors='replace') if Path('/etc/hosts').exists() else ''
        tell = next((ln.strip() for ln in hosts.splitlines() if ln.strip() and not ln.startswith('#')), 'broadcasthost')
        ofx = ('<?xml version="1.0"?>\n<!DOCTYPE OFX [<!ENTITY x SYSTEM "file:///etc/hosts">]>\n<?OFX OFXHEADER="200" '
               'VERSION="220"?>\n<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST><STMTTRN><TRNTYPE>DEBIT</TRNTYPE>'
               '<DTPOSTED>20260105</DTPOSTED><TRNAMT>-1.00</TRNAMT><FITID>X1</FITID><NAME>&x;</NAME></STMTTRN>'
               '</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>\n')
        code, text, took, slow = self.preview(ofx.encode(), 'xxe.ofx', 10)
        if tell and tell in text:
            self.find('an OFX file read a file off the computer (XML external entity)', f'/etc/hosts content in the preview: {tell!r}')
        if code >= 500:
            self.find('an OFX with an external entity crashed the import', f'HTTP {code}')
        lol = '<?xml version="1.0"?>\n<!DOCTYPE l [<!ENTITY a "lollollollollollollollollollol">' + ''.join(
            f'<!ENTITY {chr(98 + i)} "{("&" + chr(97 + i) + ";") * 10}">' for i in range(8)) + ']>\n<?OFX OFXHEADER="200"?>\n' \
            '<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST><STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260105' \
            '</DTPOSTED><TRNAMT>-1.00</TRNAMT><FITID>L1</FITID><NAME>&i;</NAME></STMTTRN></BANKTRANLIST></STMTRS>' \
            '</STMTTRNRS></BANKMSGSRSV1></OFX>\n'
        code, text, took, slow = self.preview(lol.encode(), 'laughs.ofx', 10)
        if slow or code >= 500 or len(text) > 5_000_000:
            self.find('an OFX that expands without end slows or crashes the import', f'HTTP {code} in {took:.1f}s, {len(text):,} bytes back')
        big = ('Date,Description,Amount\n' + '2026-01-05,COFFEE,-3.50\n' * 1_300_000).encode()
        code, text, took, slow = self.preview(big, 'big.csv', 60)
        if slow or code >= 500:
            self.find('a 30 MB bank file freezes the import for over a minute, or crashes it', f'HTTP {code} in {took:.1f}s')
        deep = ('OFXHEADER:100\nDATA:OFXSGML\n\n' + '<A>' * 50_000 + '</A>' * 50_000).encode()
        code, text, took, slow = self.preview(deep, 'deep.qfx', 10)
        if slow or code >= 500:
            self.find('tags nested 50,000 deep freeze or crash the import', f'HTTP {code} in {took:.1f}s')
        code, text, took, slow = self.preview(os.urandom(200_000), 'noise.csv', 10)
        if slow or code >= 500:
            self.find('random bytes crash the import', f'HTTP {code} in {took:.1f}s: {text[:200]}')
        escape = Path('/tmp/gw_watch_escape_probe.csv')
        escape.unlink(missing_ok=True)
        self.preview(b'Date,Description,Amount\n2026-01-05,X,-1.00\n', '../../../../../../tmp/gw_watch_escape_probe.csv', 10)
        if escape.exists():
            self.find('an import\'s file name wrote a file outside Groundwork\'s folder', str(escape))
            escape.unlink(missing_ok=True)

    # ── S3 / S4 data ─────────────────────────────────────────────────────────────────────────────────────────
    def plant(self):
        """Hostile names and descriptions, typed and imported, for S3 and S4. Returns the account ids."""
        ids = []
        for i, p in enumerate(PAYLOADS[:2]):
            r = self.c.post('/api/accounts', headers=self.HJ, data=json.dumps({'name': f'Acct {p}', 'type': 'checking'}))
            ids.append(((r.get_json() or {}).get('data') or {}).get('id'))
        aid = ids[0]
        for i, p in enumerate(PAYLOADS + FORMULAS):
            self.c.post('/api/transactions', headers=self.HJ, data=json.dumps({
                'account_id': aid, 'date': f'2026-01-{10 + i:02d}', 'amount': 12.34 + i, 'type': 'debit',
                'description': p, 'merchant': p, 'memo': p, 'source': 'manual', 'category': 'Other'}))
        csv = 'Date,Description,Amount,Balance\n' + ''.join(
            f'2026-02-{10 + i:02d},"{p.replace(chr(34), chr(34) * 2)}",-{5 + i}.00,\n' for i, p in enumerate(PAYLOADS + FORMULAS))
        r = self.c.post('/api/import/preview', headers=self.H, data={'file': (io.BytesIO(csv.encode()), 'planted.csv')},
                        content_type='multipart/form-data')
        recs = ((r.get_json() or {}).get('data') or {}).get('records') or []
        self.c.post('/api/import/commit', headers=self.HJ, data=json.dumps({'records': recs, 'account_id': ids[1]}))
        self.c.post('/api/categories', headers=self.HJ, data=json.dumps({'name': f'Cat {PAYLOADS[0]}', 'type': 'expense'}))
        self.c.patch('/api/settings', headers=self.HJ, data=json.dumps({'onboarding_complete': 'true'}))
        return ids

    def formulas(self):
        r = self.c.post('/api/settings/export-to-file', headers=self.HJ, data=json.dumps({'format': 'csv'}))
        path = ((r.get_json() or {}).get('data') or {}).get('path')
        if not path or not Path(path).exists():
            self.find('the CSV export could not be checked', f'HTTP {r.status_code}: {r.get_data(as_text=True)[:200]}')
            return
        import csv as _csv
        bad = []
        with open(path, newline='', encoding='utf-8', errors='replace') as f:
            for row in _csv.reader(f):
                for cell in row:
                    if cell[:1] in ('=', '@', '+') and any(x[1:6] in cell for x in FORMULAS):
                        bad.append(cell[:40])
        if bad:
            self.find('an export holds cells a spreadsheet would run as formulas (CSV injection)',
                      f'{len(bad)} cells, e.g. {bad[:3]}')

    # ── S5 ─────────────────────────────────────────────────────────────────────────────────────────────────────
    def secrets(self):
        st_p = WATCH / 'security_state.json'
        try:
            st = json.loads(st_p.read_text())
        except (OSError, ValueError):
            st = {}
        head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=REPO, capture_output=True, text=True).stdout.strip()
        rng = f"{st['scanned']}..HEAD" if st.get('scanned') else '-50'
        diff = subprocess.run(['git', 'log', '-p', '--no-color', rng] if '..' in rng else ['git', 'log', '-p', '--no-color', rng],
                              cwd=REPO, capture_output=True, text=True, errors='replace').stdout
        hits = []
        commit = None
        for ln in diff.splitlines():
            if ln.startswith('commit '):
                commit = ln[7:15]
            elif ln.startswith('+') and not ln.startswith('+++'):
                for pat, what in SECRET_PATTERNS:
                    if re.search(pat, ln) and 'SECRET_PATTERNS' not in ln and 're.search' not in ln:
                        hits.append(f'{what} added in {commit}')
        if hits:
            self.find('a secret in a commit', '; '.join(sorted(set(hits))[:10]))
        st['scanned'] = head
        st_p.write_text(json.dumps(st))

    def dependencies(self):
        req = REPO / 'requirements.txt'
        pins = []
        for ln in req.read_text().splitlines() if req.exists() else []:
            m = re.match(r'\s*([A-Za-z0-9_.\-]+)\s*==\s*([A-Za-z0-9_.\-]+)', ln)
            if m:
                pins.append((m.group(1), m.group(2)))
        if not pins:
            return
        body = json.dumps({'queries': [{'package': {'name': n, 'ecosystem': 'PyPI'}, 'version': v} for n, v in pins]}).encode()
        try:
            req_ = urllib.request.Request('https://api.osv.dev/v1/querybatch', data=body, method='POST',
                                          headers={'Content-Type': 'application/json', 'User-Agent': 'Groundwork-watcher'})
            res = json.loads(urllib.request.urlopen(req_, timeout=60, context=_tls()).read())
        except OSError as e:
            self.findings.append(['security: the dependency check could not reach OSV', repr(e)[:200]])
            return
        vul = [f'{n} {v}: ' + ', '.join(x['id'] for x in r.get('vulns') or [])
               for (n, v), r in zip(pins, res.get('results') or []) if r.get('vulns')]
        if vul:
            self.find('a pinned dependency has a known vulnerability', '; '.join(vul[:12]))

    def website(self):
        site = (REPO / 'Website' / 'website.py').read_text('utf-8')
        if re.search(r"ADMIN_PASSWORD\s*=\s*os\.environ\.get\('ADMIN_PASSWORD',\s*'[^']+'\)", site):
            self.find('the website falls back to a default admin password', 'Website/website.py: ADMIN_PASSWORD has a default '
                      'value when the server sets none - anyone who tries it gets the subscriber list and "send to everyone"')
        try:
            r = urllib.request.urlopen(urllib.request.Request('https://groundworkfinance.app/', headers={'User-Agent': 'Groundwork-watcher'}),
                                       timeout=30, context=_tls())
            h = {k.lower(): v for k, v in r.headers.items()}
            missing = [n for n in ('strict-transport-security', 'x-content-type-options') if n not in h]
            if 'x-frame-options' not in h and 'frame-ancestors' not in h.get('content-security-policy', ''):
                missing.append('x-frame-options (or CSP frame-ancestors)')
            if missing:
                self.find('the website is missing security headers', ', '.join(missing))
            ctx = _tls()
            with socket.create_connection(('groundworkfinance.app', 443), timeout=30) as s:
                with ctx.wrap_socket(s, server_hostname='groundworkfinance.app') as t:
                    exp = datetime.strptime(t.getpeercert()['notAfter'], '%b %d %H:%M:%S %Y %Z')
            # the certificate's notAfter is in UTC; compared with UTC now, both naive (utcnow() is deprecated, and its
            # warning, printed after the result line, made the runner record "security did not finish" - c360f6c06fcb)
            days = (exp - datetime.now(timezone.utc).replace(tzinfo=None)).days
            if days < 21:
                self.find('the website\'s certificate expires soon', f'{days} days left ({exp:%Y-%m-%d})')
        except OSError as e:
            self.findings.append(['security: the website could not be looked at', repr(e)[:200]])


def browser_check(home):
    """S4: the app's own page, with the planted names, every page opened; any planted script that runs is a hole."""
    env = {**os.environ, 'GW_DEV_PORT': str(PORT), 'GROUNDWORK_DATA_DIR': str(home / 'data'),
           'GROUNDWORK_VAULT_SERVICE': 'Groundwork watch', 'GROUNDWORK_EXPORT_DIR': str(home / 'exports')}
    srv = subprocess.Popen([PY, 'dev_server.py'], cwd=REPO, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/health', timeout=2)
                break
            except OSError:
                time.sleep(0.5)
        r = subprocess.run(['node', str(Path(__file__).with_name('xss.mjs')), f'http://127.0.0.1:{PORT}', MARK],
                           cwd=REPO, capture_output=True, text=True, timeout=1800)
        try:
            return json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {'error': (r.stderr or r.stdout)[-400:]}
    finally:
        srv.terminate()
        try:
            srv.wait(15)
        except subprocess.TimeoutExpired:
            srv.kill()


def main():
    home = WATCH / 'security'
    _guard(home)
    run = Run(home)
    run.doors()
    run.hostile_files()
    run.plant()
    run.formulas()
    run.secrets()
    run.dependencies()
    run.website()
    b = browser_check(home)
    if b.get('error'):
        run.findings.append(['security: the in-page check did not finish', b['error']])
    for view, hits in (b.get('ran') or {}).items():
        run.find(f'planted script runs in the page ({view})', f'{hits}')
    for view, n in (b.get('raw') or {}).items():
        run.find(f'planted markup is drawn as markup ({view})', f'{n} planted elements in the page')
    return {'findings': run.findings, 'views_opened': b.get('views')}


if __name__ == '__main__':
    print(json.dumps(main()))
