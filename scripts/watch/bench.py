"""The test bench (gw 2.0/UPDATES_AND_WATCH.md Part 3, W5-W8, Rob 2026-11-20).

    python scripts/watch/bench.py session      a daytime session on the bench household (the runner, ~every 2 hours)
    python scripts/watch/bench.py hunt         the night's hunt: every profile, stranger and larger files, on a
                                               household made fresh for it
    python scripts/watch/bench.py profiles     list the bank-file profiles

The bench decides every line itself - its date, amount, direction, what it truly is (spending, income, a refund, a
move between the person's own accounts) and the bank's balance after it - then writes it in one bank's file shape
(W6), imports it through Groundwork's own preview and commit routes, and checks:
  - the parse: every line's date, amount, direction and description, and the balance where the file carries one;
    a file Groundwork can't read must be refused plainly, never read wrong;
  - what Groundwork kept: a file imported twice adds nothing; an overlapping week adds only what is new;
  - the balance, through the audit page's own route (item 119): Groundwork's figure against the bench's truth;
  - the kind of each line, against what the bench made it.
Merchant wording comes from Apple's on-device model when it is available (scripts/watch/afm, W8), else word lists.
The model supplies words only; every fact the checks use is the bench's own.

Its data lives in ~/GroundworkWatch/bench (the hunt in ~/GroundworkWatch/hunt, wiped each night) - never the real
Groundwork folder, never the real keychain. Prints one JSON line: {"findings": [[check, detail], ...], ...}.
"""
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

WATCH = Path(os.environ.get('GW_WATCH_HOME', Path.home() / 'GroundworkWatch'))
REPO = Path(__file__).resolve().parents[2]
AFM = Path(__file__).resolve().parent / 'afm' / 'afm'
REAL = {Path.home() / 'Library' / 'Application Support' / 'Groundwork', Path.home() / 'AppData' / 'Local' / 'Groundwork'}

FALLBACK = {
    'groceries': ['KROGER #0512 CINCINNATI OH', 'ALDI 72031', 'SQ *FARM STAND MARKET', 'WHOLEFDS MKT 10233',
                  'MEIJER # 245', 'POS DEBIT SAVE A LOT 1180'],
    'restaurants and coffee shops': ['TST* MARIOS PIZZA', 'STARBUCKS STORE 05521', 'SQ *GREEN LEAF CAFE',
                                     'CHIPOTLE 2210', "DUNKIN #341228 Q35", 'PANERA BREAD #601337'],
    'gas stations': ['SHELL OIL 57442110', 'SPEEDWAY 08812', 'BP#9431577 CIRCLE K', 'MARATHON PETRO117'],
    'online shopping and stores': ['AMAZON MKTPL*TQ12K3', 'TARGET T-1123', 'WAL-MART #2114', 'PAYPAL *ETSYINC',
                                   'BEST BUY 00011437'],
}


# ── guard and state ─────────────────────────────────────────────────────────────────────────────────────────────
def _guard(home):
    if home.resolve() in {p.resolve() for p in REAL} or 'Application Support/Groundwork' in str(home):
        sys.exit('refused: the bench never runs in the real Groundwork folder')
    home.mkdir(parents=True, exist_ok=True)
    os.environ['GROUNDWORK_DATA_DIR'] = str(home / 'data')
    os.environ['GROUNDWORK_VAULT_SERVICE'] = 'Groundwork watch'
    os.environ['GROUNDWORK_EXPORT_DIR'] = str(home / 'exports')


def _load(home):
    p = home / 'state.json'
    if p.exists():
        return json.loads(p.read_text())
    return {'seed': 20261120, 'session': 0, 'fitid': 0, 'acct': {}, 'cents': {'chk': 312_455, 'card': 0, 'wallet': 0},
            'last': {'chk': (date.today() - timedelta(days=10)).isoformat(),
                     'card': (date.today() - timedelta(days=10)).isoformat()},
            'truth': {}, 'last_file': None}


def _save(home, st):
    p = home / 'state.json'
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(st))
    os.replace(tmp, p)


# ── W8: wording from the Mac's on-device model, or word lists ──────────────────────────────────────────────────────
def merchants(home, category, r):
    cache = home / 'merchants.json'
    try:
        m = json.loads(cache.read_text())
    except (OSError, ValueError):
        m = {}
    got = m.get(category) or {}
    if not AFM.exists() and AFM.with_name('main.swift').exists() and shutil.which('swiftc'):
        # built here, once, with the command-line tools (the compiled helper isn't kept in git)
        subprocess.run(['swiftc', '-O', '-parse-as-library', str(AFM.with_name('main.swift')), '-o', str(AFM)],
                       capture_output=True, timeout=600)
    if got.get('day') != date.today().isoformat() and AFM.exists():
        try:
            out = subprocess.run([str(AFM)], input=json.dumps({'category': category, 'count': 12}), capture_output=True,
                                 text=True, timeout=90).stdout
            res = json.loads(out.strip().splitlines()[-1])
            lines = [x for x in res.get('lines') or [] if isinstance(x, str) and 3 <= len(x) <= 60
                     and re.fullmatch(r"[A-Za-z0-9 #*&'./,:\-À-ſ]+", x)]
            if res.get('available') and lines:
                got = {'day': date.today().isoformat(), 'lines': lines, 'from': 'apple'}
                m[category] = got
                cache.write_text(json.dumps(m))
        except (OSError, ValueError, subprocess.SubprocessError, IndexError):
            pass
    pool = (got.get('lines') or []) + FALLBACK.get(category, [])
    return r.choice(pool)


# ── the bench's own truth: lines it decides ───────────────────────────────────────────────────────────────────────
def _line(st, acct, d, typ, cents, desc, kind):
    st['fitid'] += 1
    st['cents'][acct] += cents if typ == 'credit' else -cents
    fid = f'B{st["fitid"]:07d}'
    st['truth'][fid] = kind
    return {'fitid': fid, 'date': d.isoformat(), 'description': desc, 'cents': cents, 'type': typ, 'kind': kind,
            'balance': st['cents'][acct]}


def make_week(st, home, r, acct, start, end):
    """The lines one account sees between two dates, decided here."""
    out = []
    d = start
    while d < end:
        d += timedelta(days=1)
        if acct == 'chk':
            if d.weekday() == 4 and d.toordinal() % 14 < 7:
                out.append(_line(st, 'chk', d, 'credit', 198_517, 'ACME CORP DIRECT DEP PAYROLL', 'income'))
            if d.day == 1:
                out.append(_line(st, 'chk', d, 'debit', 138_000, 'OAKRIDGE PROPERTY MGMT RENT', 'spending'))
            if r.random() < 0.25:
                out.append(_line(st, 'chk', d, 'debit', r.randint(1_200, 9_800), merchants(home, 'groceries', r), 'spending'))
            if d.day == 18 and st['cents']['card'] < 0:
                owed = -st['cents']['card']
                out.append(_line(st, 'chk', d, 'debit', owed, 'ONLINE PMT TO CARD ENDING 4471', 'debt_payment'))
                st['_card_payment'] = {'d': d.isoformat(), 'cents': owed}
        else:
            if st.get('_card_payment'):
                p = st.pop('_card_payment')
                out.append(_line(st, 'card', date.fromisoformat(p['d']), 'credit', p['cents'], 'PAYMENT - THANK YOU', 'own_move'))
            for _ in range(r.randint(0, 2)):
                cat = r.choice(['restaurants and coffee shops', 'gas stations', 'online shopping and stores', 'groceries'])
                out.append(_line(st, 'card', d, 'debit', r.randint(450, 14_000), merchants(home, cat, r), 'spending'))
            if r.random() < 0.03:
                out.append(_line(st, 'card', d, 'credit', r.randint(500, 4_000), 'TARGET T-1123 RETURN', 'refund'))
    return out


# ── W6: the profiles - one bank's file shape each ────────────────────────────────────────────────────────────────
def _signed(x, acct, purchase_positive=False):
    v = x['cents'] / 100 if x['type'] == 'credit' else -x['cents'] / 100
    return -v if purchase_positive else v


def _money(v, style):
    if style == 'dollar_parens':
        s = f'${abs(v):,.2f}'
        return f'({s})' if v < 0 else s
    return f'{v:.2f}'


def _csv_cell(s):
    return '"' + s.replace('"', '""') + '"' if any(c in s for c in ',"\'') else s


def p_iso_signed_balance(lines, acct):
    return 'Date,Description,Amount,Balance\n' + ''.join(
        f"{x['date']},{_csv_cell(x['description'])},{_signed(x, acct):.2f},{x['balance'] / 100:.2f}\n" for x in lines), True


def p_us_dates_signed(lines, acct):
    return '"Posting Date","Description","Amount"\n' + ''.join(
        f'"{_us(x["date"])}","{x["description"]}","{_signed(x, acct):.2f}"\n' for x in lines), False


def p_debit_credit_cols(lines, acct):
    rows = []
    for x in lines:
        v = _signed(x, acct)
        debit, credit = (f'{-v:.2f}', '') if v < 0 else ('', f'{v:.2f}')
        rows.append(f"{_us(x['date'])},{_csv_cell(x['description'])},{debit},{credit},{x['balance'] / 100:.2f}")
    return 'Date,Description,Debit,Credit,Balance\n' + '\n'.join(rows) + '\n', True


def p_dollar_parens(lines, acct):
    return 'Date,Description,Amount,Balance\n' + ''.join(
        f"{_us(x['date'])},{_csv_cell(x['description'])},\"{_money(_signed(x, acct), 'dollar_parens')}\","
        f"\"{_money(x['balance'] / 100, 'dollar_parens')}\"\n" for x in lines), True


def p_junk_header_total(lines, acct):
    total = sum(_signed(x, acct) for x in lines)
    return ('Account Name: EVERYDAY CHECKING\nAccount Number: ****4471\nDate Range: ' + lines[0]['date'] + ' to '
            + lines[-1]['date'] + '\n\nDate,Description,Amount,Balance\n'
            + ''.join(f"{x['date']},{_csv_cell(x['description'])},{_signed(x, acct):.2f},{x['balance'] / 100:.2f}\n" for x in lines)
            + f'Total,,{total:.2f},\n'), True


def p_text_dates(lines, acct):
    return 'Date,Description,Amount\n' + ''.join(
        f"\"{date.fromisoformat(x['date']).strftime('%b %d, %Y')}\",{_csv_cell(x['description'])},{_signed(x, acct):.2f}\n"
        for x in lines), False


def p_ofx_sgml(lines, acct):
    tx = ''.join(f"<STMTTRN><TRNTYPE>{'CREDIT' if x['type'] == 'credit' else 'DEBIT'}<DTPOSTED>{x['date'].replace('-', '')}120000"
                 f"<TRNAMT>{_signed(x, acct):.2f}<FITID>{x['fitid']}<NAME>{x['description'][:32]}</STMTTRN>\n" for x in lines)
    last = lines[-1]
    return ('OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\nSECURITY:NONE\nENCODING:USASCII\nCHARSET:1252\nCOMPRESSION:NONE\n'
            'OLDFILEUID:NONE\nNEWFILEUID:NONE\n\n<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>USD<BANKACCTFROM>'
            '<BANKID>042000013<ACCTID>99994471<ACCTTYPE>CHECKING</BANKACCTFROM><BANKTRANLIST>\n' + tx +
            f"</BANKTRANLIST><LEDGERBAL><BALAMT>{last['balance'] / 100:.2f}<DTASOF>{last['date'].replace('-', '')}120000"
            '</LEDGERBAL></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>\n'), 'ledger'


def p_ofx_xml(lines, acct):
    tx = ''.join(f"<STMTTRN><TRNTYPE>{'CREDIT' if x['type'] == 'credit' else 'DEBIT'}</TRNTYPE><DTPOSTED>{x['date'].replace('-', '')}"
                 f"</DTPOSTED><TRNAMT>{_signed(x, acct):.2f}</TRNAMT><FITID>{x['fitid']}</FITID><NAME>"
                 f"{x['description'][:32].replace('&', '&amp;')}</NAME></STMTTRN>\n" for x in lines)
    last = lines[-1]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" '
            'OLDFILEUID="NONE" NEWFILEUID="NONE"?>\n<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>USD</CURDEF>'
            '<BANKTRANLIST>\n' + tx + f"</BANKTRANLIST><LEDGERBAL><BALAMT>{last['balance'] / 100:.2f}</BALAMT><DTASOF>"
            f"{last['date'].replace('-', '')}</DTASOF></LEDGERBAL></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>\n"), 'ledger'


def p_qif(lines, acct):
    return '!Type:Bank\n' + ''.join(f"D{_us(x['date'])}\nT{_signed(x, acct):.2f}\nP{x['description']}\n^\n" for x in lines), False


def p_quoted_accents_cp1252(lines, acct):
    body = 'Date,Description,Amount,Balance\n' + ''.join(
        f"{x['date']},\"{x['description']}, CAFÉ & CO\",{_signed(x, acct):.2f},{x['balance'] / 100:.2f}\n"
        if i % 3 == 0 else f"{x['date']},{_csv_cell(x['description'])},{_signed(x, acct):.2f},{x['balance'] / 100:.2f}\n"
        for i, x in enumerate(lines))
    return body.encode('cp1252', errors='replace'), True


def _us(iso):
    return date.fromisoformat(iso).strftime('%m/%d/%Y')


PROFILES = {
    'iso_signed_balance': p_iso_signed_balance, 'us_dates_signed': p_us_dates_signed,
    'debit_credit_cols': p_debit_credit_cols, 'dollar_parens': p_dollar_parens,
    'junk_header_total': p_junk_header_total, 'text_dates': p_text_dates, 'ofx_sgml': p_ofx_sgml,
    'ofx_xml': p_ofx_xml, 'qif': p_qif, 'quoted_accents_cp1252': p_quoted_accents_cp1252,
}
EXT = {'ofx_sgml': 'qfx', 'ofx_xml': 'ofx', 'qif': 'qif'}


# ── the checks ───────────────────────────────────────────────────────────────────────────────────────────────────
def _norm(s):
    return re.sub(r'[^A-Z0-9]', '', (s or '').upper())


def check_parse(profile, lines, parsed, has_balance):
    """Every line the bench wrote, read back right - or the file refused. Returns finding details."""
    out = []
    if not parsed:
        return [f'{profile}: nothing read from a file of {len(lines)} lines']
    want = {}
    for x in lines:
        want.setdefault((x['date'], x['cents'], x['type']), []).append(x)
    unmatched = []
    for p in parsed:
        try:
            key = (str(p.get('date')), round(float(p.get('amount')) * 100), p.get('type'))
        except (TypeError, ValueError):
            unmatched.append(f'unreadable record {str(p)[:80]}')
            continue
        bucket = want.get(key)
        if not bucket:
            unmatched.append(f"{key[0]} {key[2]} {key[1] / 100:.2f} '{str(p.get('description'))[:30]}'")
            continue
        x = bucket.pop(0)
        if _norm(x['description'])[:10] not in _norm(p.get('description')) and _norm(p.get('description'))[:10] not in _norm(x['description']):
            out.append(f"{profile}: description '{x['description']}' read as '{p.get('description')}'")
        if has_balance is True and p.get('running_balance') is not None and abs(float(p['running_balance']) * 100 - x['balance']) > 0.5:
            out.append(f"{profile}: balance after '{x['description']}' {x['balance'] / 100:.2f} read as {p['running_balance']}")
    missing = [x for b in want.values() for x in b]
    if unmatched or missing:
        out.append(f'{profile}: {len(missing)} of {len(lines)} lines not read as written'
                   + (f"; e.g. wrote {missing[0]['date']} {missing[0]['type']} {missing[0]['cents'] / 100:.2f}" if missing else '')
                   + (f"; read {unmatched[0]}" if unmatched else ''))
    if has_balance is True and parsed and all(p.get('running_balance') is None for p in parsed):
        out.append(f'{profile}: the file carries the bank\'s balance on every line, and none was read')
    return out


class Bench:
    def __init__(self, home):
        _guard(home)
        sys.path.insert(0, str(REPO))
        import server
        self.server = server
        self.c = server.create_app().test_client()
        self.H = {'X-GW-Token': server._GW_TOKEN}
        self.HJ = {**self.H, 'Content-Type': 'application/json'}
        self.home = home
        self.findings = []

    def find(self, check, detail):
        self.findings.append([check, str(detail)[:1500]])

    def accounts(self, st):
        for key, name, typ in (('chk', 'Bench Checking', 'checking'), ('card', 'Bench Visa', 'credit_card'),
                               ('wallet', 'Bench Wallet', 'cash')):
            if not st['acct'].get(key):
                r = self.c.post('/api/accounts', headers=self.HJ, data=json.dumps({'name': name, 'type': typ})).get_json() or {}
                st['acct'][key] = (r.get('data') or {}).get('id')

    def preview(self, data, filename):
        raw = data if isinstance(data, bytes) else data.encode('utf-8')
        r = self.c.post('/api/import/preview', headers=self.H, data={'file': (io.BytesIO(raw), filename)},
                        content_type='multipart/form-data')
        body = r.get_json() or {}
        return r.status_code, (body.get('data') or {}), body

    def commit(self, records, aid, filename):
        body = {'records': records, 'account_id': aid, 'source_file': {'name': filename, 'origin': 'watcher'}}
        r = self.c.post('/api/import/commit', headers=self.HJ, data=json.dumps(body))
        return r.status_code, ((r.get_json() or {}).get('data') or {})

    def bring_in(self, st, acct, lines, profile):
        """One file: written in `profile`'s shape, previewed, checked, committed. Returns (created, held, dup)."""
        if not lines:
            return None
        data, has_balance = PROFILES[profile](lines, acct)
        fn = f'{acct}_{profile}_{lines[0]["date"]}.{EXT.get(profile, "csv")}'
        code, pv, raw = self.preview(data, fn)
        if code >= 500:
            self.find(f'bench import: {profile} preview failed', f'HTTP {code}: {str(raw)[:400]}')
            return None
        if not (pv.get('records') or []):
            # refused rather than read wrong - still a gap (a bank's real export Groundwork can't read); the person then
            # tries another export, and so does the bench, so its truth and the ledger stay the same lines
            self.find(f'bench import: {profile} not read', f'{len(lines)} lines; Groundwork said: {pv.get("warnings") or raw}')
            return self.bring_in(st, acct, lines, 'iso_signed_balance') if profile != 'iso_signed_balance' else None
        for d in check_parse(profile, lines, pv.get('records') or [], has_balance):
            self.find(f'bench import: {profile} read wrong', d)
        code, res = self.commit(pv.get('records') or [], st['acct'][acct], fn)
        if code >= 400:
            self.find(f'bench import: {profile} commit refused', f'HTTP {code}: {str(res)[:400]}')
            return None
        st['last_file'] = {'acct': acct, 'profile': profile, 'data': data if isinstance(data, str) else data.decode('cp1252'),
                           'fn': fn, 'n': len(lines), 'cp1252': isinstance(data, bytes)}
        return res

    def check_balances(self, st):
        """Through the audit page's own route: Groundwork's balance, and what's on top since, against the truth."""
        for key in ('chk', 'card'):
            aid = st['acct'].get(key)
            r = self.c.get(f'/api/accounts/{aid}/audit', headers=self.H).get_json() or {}
            d = r.get('data') or {}
            if d.get('outcome') in (None, 'Nothing to check'):
                continue
            now = d['projected'] if d.get('projected') is not None else d.get('groundwork')
            truth = st['cents'][key] / 100
            if now is None or abs(now - truth) > 0.005:
                self.find(f'bench balance: {key}', f"the bank's balance is {truth:.2f}; Groundwork shows {d.get('groundwork')}"
                                                   f" (+{d.get('since_total')} since {d.get('as_of')}), audit {d.get('outcome')}: {d.get('chain')}")
            elif d.get('outcome') == 'Not verified':
                self.find(f'bench audit: {key} not verified', f"{d.get('chain')}; difference {d.get('difference')}")

    def check_kinds(self, st):
        from core import money_kind
        from core.database import Transaction, db_session
        wrong = []
        with db_session() as s:
            kinds = money_kind.kinds(s)
            for t in s.query(Transaction).filter(Transaction.import_id.like('B%')).all():
                want = st['truth'].get(t.import_id)
                got = (kinds.get(t.id) or {}).get('kind')
                if want and got and got != want and not (want == 'debt_payment' and got == 'own_move'):
                    wrong.append(f'{t.import_id} {t.description[:24]}: {want} -> {got}')
        if wrong:
            self.find('bench kinds', f'{len(wrong)} lines: ' + '; '.join(wrong[:8]))

    def person(self, st, r):
        """What a person does between imports (W5)."""
        aid = st['acct']['wallet']
        cents = r.randint(300, 2_500)
        desc = merchants(self.home, 'restaurants and coffee shops', r)
        res = self.c.post('/api/transactions', headers=self.HJ, data=json.dumps({
            'account_id': aid, 'date': date.today().isoformat(), 'amount': cents / 100, 'type': 'debit',
            'description': desc, 'source': 'manual', 'category': 'Restaurants'}))
        if res.status_code >= 400:
            self.find('bench typed line refused', f'HTTP {res.status_code}: {res.get_data(as_text=True)[:300]}')
        else:
            st['cents']['wallet'] -= cents
        a = self.c.get(f'/api/accounts/{aid}/audit', headers=self.H).get_json() or {}
        d = a.get('data') or {}
        if d.get('groundwork') is not None and abs(d['groundwork'] - st['cents']['wallet'] / 100) > 0.005:
            self.find('bench balance: wallet', f"typed lines come to {st['cents']['wallet'] / 100:.2f}; Groundwork shows {d['groundwork']}")
        # re-file a line under another category, as a person tidying up
        from core.database import Transaction, db_session
        with db_session() as s:
            t = s.query(Transaction).filter(Transaction.account_id == st['acct']['card']).order_by(Transaction.id.desc()).first()
            tid = t.id if t else None
        if tid:
            res = self.c.patch(f'/api/transactions/{tid}', headers=self.HJ, data=json.dumps({'category': 'Groceries'}))
            if res.status_code >= 400:
                self.find('bench re-file refused', f'HTTP {res.status_code}: {res.get_data(as_text=True)[:300]}')

    def again(self, st):
        """The same file brought in twice, as a person does by mistake: nothing new may be added."""
        lf = st.get('last_file')
        if not lf:
            return
        data = lf['data'].encode('cp1252') if lf.get('cp1252') else lf['data']
        _c, pv, _ = self.preview(data, lf['fn'])
        code, res = self.commit(pv.get('records') or [], st['acct'][lf['acct']], lf['fn'])
        if code < 400 and (res.get('created') or 0) > 0:
            self.find(f"bench import: {lf['profile']} imported twice added lines",
                      f"{res.get('created')} of {lf['n']} lines added again (duplicates {res.get('duplicates')}, held "
                      f"{len(res.get('held') or [])})")


def session():
    home = WATCH / 'bench'
    b = Bench(home)
    st = _load(home)
    st['session'] += 1
    r = random.Random(st['seed'] * 1000 + st['session'])
    b.accounts(st)
    today = date.today()
    names = sorted(PROFILES)
    for acct in ('chk', 'card'):
        start = date.fromisoformat(st['last'][acct])
        lines = make_week(st, home, r, acct, start, today)
        if lines:
            profile = names[(st['session'] + (0 if acct == 'chk' else 5)) % len(names)]
            b.bring_in(st, acct, lines, profile)
            st['last'][acct] = today.isoformat()
    if r.random() < 0.5:
        b.person(st, r)
    if r.random() < 0.34:
        b.again(st)
    b.check_balances(st)
    b.check_kinds(st)
    _save(home, st)
    return {'session': st['session'], 'findings': b.findings, 'words': _words_source(home)}


def _words_source(home):
    try:
        m = json.loads((home / 'merchants.json').read_text())
        return 'apple' if any(v.get('from') == 'apple' for v in m.values()) else 'lists'
    except (OSError, ValueError):
        return 'lists'


def hunt():
    """W7's hunt: a household made fresh each night; every profile; a large file; a leap day and a year end; an empty
    file, a header alone and something that isn't a bank file at all (each must be refused, never read wrong); and a
    card file whose purchases are positive, under headers that don't say so."""
    home = WATCH / 'hunt'
    shutil.rmtree(home, ignore_errors=True)
    b = Bench(home)
    st = _load(home)
    st['cents']['chk'] = 51_00
    b.accounts(st)
    r = random.Random(int(date.today().strftime('%Y%m%d')))
    start = date(2023, 12, 20)
    for i, profile in enumerate(sorted(PROFILES)):
        lines = make_week(st, home, r, 'chk', start, start + timedelta(days=21))
        b.bring_in(st, 'chk', lines, profile)
        start += timedelta(days=21)
    b.check_balances(st)
    big = make_week(st, home, r, 'chk', start, start + timedelta(days=700))           # over two year ends, a leap day
    b.bring_in(st, 'chk', big, 'iso_signed_balance')
    b.check_balances(st)
    for name, data in (('empty', ''), ('header only', 'Date,Description,Amount,Balance\n'),
                       ('not a bank file', 'Dear Rob,\nThe minutes of the meeting are attached.\nRegards\n')):
        code, pv, raw = b.preview(data, f'{name}.csv')
        if code >= 500 or (pv.get('records') or []):
            b.find(f'bench hunt: {name}', f'HTTP {code}, {len(pv.get("records") or [])} records: {str(raw)[:300]}')
    card = make_week(st, home, r, 'card', date(2026, 1, 1), date(2026, 1, 20))
    if card:
        data = 'Date,Description,Amount\n' + ''.join(
            f"{x['date']},{_csv_cell(x['description'])},{_signed(x, 'card', purchase_positive=True):.2f}\n" for x in card)
        _c, pv, _ = b.preview(data, 'card_positive.csv')
        recs = pv.get('records') or []
        flipped = sum(1 for p, x in zip(sorted(recs, key=lambda p: (p.get('date'), p.get('amount'))),
                                       sorted(card, key=lambda x: (x['date'], x['cents'] / 100)))
                      if p.get('type') != x['type'])
        if flipped and not (pv.get('warnings') or []):
            b.find('bench hunt: a card file with purchases positive is read backwards without a word',
                   f'{flipped} of {len(card)} lines read the wrong way round and no warning given')
    return {'hunt': date.today().isoformat(), 'findings': b.findings, 'words': _words_source(home)}


if __name__ == '__main__':
    cmd = (sys.argv[1:] or ['session'])[0]
    if cmd == 'profiles':
        print('\n'.join(sorted(PROFILES)))
    else:
        print(json.dumps(session() if cmd == 'session' else hunt()))
