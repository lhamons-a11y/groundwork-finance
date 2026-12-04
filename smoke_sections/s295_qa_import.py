"""QA 2026-11-11, fix group A: what the post-release QA found in the importer and in the money kinds, each fixed and held.

    A1  a card's "AUTOMATIC PAYMENT - THANK YOU" is filed Debt (server and page), and on a card a payment credit
        filed Other is a debt payment, not a refund - spending is not lowered by the card payments; a merchant's
        money back on a purchase stays a refund
    A2  interest paid, dividends and an IRS tax refund are income, never a refund
    A3  Home Depot / Lowe's / Menards are Home Improvement, not Rent / Mortgage (server and page)
    A4  a multi-account OFX reads only the first account, with its own balance, and says which accounts were left out
    A5  generic CSV "Debit Amount" / "Credit Amount" columns are read as debit and credit, not as one signed amount
    A6  Discover's export (purchases positive, payments negative) is read the right way round
    A7  a negative number in a Credit column (Citi's payments) is a credit, not dropped
    A8  OFX text is unescaped (AT&amp;T), and a MEMO note does not replace the payee in NAME
    A9  a QIF opening with !Option:AutoSwitch / !Account is read; several accounts: the first, and a warning
    A10 a trailing minus ("45.10-") is a negative amount, not a skipped row
    A11 a Windows-1252 upload keeps its accented letters
    A12 PNC's Balance and Bank of America's Running Bal. columns are read
The descriptions below are written to look like bank lines; they are not taken from real statements.
"""
import io
import json
import re
import shutil
import subprocess
from datetime import date, timedelta
from types import SimpleNamespace as N

CHK, VISA, SAV = 1, 2, 3
ACCT = {CHK: 'checking', VISA: 'credit', SAV: 'savings'}
CATS = {10: ('Other', 'expense'), 11: ('Shopping', 'expense'), 12: ('Debt', 'expense'), 13: ('Groceries', 'expense')}


def _row(i, d, amount, acct, desc, cat, kind='debit', merchant=''):
    return N(id=i, date=d, amount=amount, account_id=acct, type=kind, category_id=cat, description=desc, merchant=merchant)


def _fn(src, name):
    m = re.search(r'\nfunction ' + name + r'\(.*?\n\}\n', src, re.S)
    return m.group(0) if m else ''


def run(ctx):
    check, c, H, app = ctx.check, ctx.c, ctx.H, ctx.app_src
    import bank_importer as bi
    from core import money_kind as mk
    P = bi.detect_and_parse

    # ── A1 / A3: where the importer files the lines, server and page alike ─────────────────────────────────────────
    lines = {'AUTOMATIC PAYMENT - THANK YOU': 'Debt', 'ONLINE PAYMENT THANK YOU': 'Debt',
             'PAYMENT THANK YOU-MOBILE': 'Debt', 'THE HOME DEPOT #1234': 'Home Improvement',
             "LOWE'S #0456": 'Home Improvement', 'MENARDS 3011': 'Home Improvement',
             'MORTGAGE PMT ACME BANK': 'Rent / Mortgage'}
    got = {d: bi.auto_category(d) for d in lines}
    check(f's295 A1/A3 the server files the card payment as Debt and the home stores as Home Improvement ({got})', got == lines)
    node, client = shutil.which('node'), _fn(app, 'clientAutoCategory')
    if node and client:
        p = subprocess.run([node, '-e', client + 'const L = ' + json.dumps(list(lines)) +
                            ';\nconsole.log(JSON.stringify(Object.fromEntries(L.map(d => [d, clientAutoCategory(d)]))));'],
                           capture_output=True, text=True, encoding='utf-8', timeout=60)
        page = json.loads(p.stdout.strip() or '{}') if p.returncode == 0 else {}
        check(f's295 A1/A3 the page files them the same way ({page})', page == lines)

    # ── A1 / A2: the kinds ─────────────────────────────────────────────────────────────────────────────────────────
    cats = {i: N(id=i, name=n, type=t, parent_id=None) for i, (n, t) in CATS.items()}
    D = date(2026, 10, 1)
    rows = [
        _row(1, D, 900.00, VISA, 'AMAZON MKTPLACE', 11, merchant='Amazon'),
        _row(2, D + timedelta(days=20), 900.00, VISA, 'AUTOMATIC PAYMENT - THANK YOU', 10, 'credit'),   # filed Other
        _row(3, D + timedelta(days=21), 500.00, VISA, 'AUTOPAY PAYMENT RECEIVED', 10, 'credit'),        # filed Other
        _row(4, D + timedelta(days=5), 40.00, VISA, 'BEST BUY REFUND', 11, 'credit', 'Best Buy'),        # a refund
        _row(5, D + timedelta(days=2), 60.00, VISA, 'KROGER #12', 13, merchant='Kroger'),
        _row(6, D + timedelta(days=6), 15.00, VISA, 'KROGER #12', 13, 'credit', 'Kroger'),               # money back
        _row(7, D + timedelta(days=9), 3.12, SAV, 'INTEREST PAID', 10, 'credit'),
        _row(8, D + timedelta(days=9), 8.40, SAV, 'DIVIDEND DEPOSIT', 10, 'credit'),
        _row(9, D + timedelta(days=12), 1204.00, CHK, 'IRS TREAS 310 TAX REF', 10, 'credit'),
    ]
    k = mk.classify(rows, cats, ACCT)
    kinds = {i: k[i]['kind'] for i in k}
    check(f's295 A1 a card payment filed Other is a debt payment; a merchant\'s money back stays a refund ({kinds})',
          kinds[2] == 'debt_payment' and kinds[3] == 'debt_payment' and kinds[4] == 'refund' and kinds[6] == 'refund')
    spent, _ = mk.spending_of(rows, k)
    check(f's295 A1 spending is the purchases less the refunds, not less the card payments (spent {spent})',
          spent == round(900 + 60 - 40 - 15, 2))
    check(f's295 A2 interest, a dividend and a tax refund are income, never a refund ({kinds})',
          kinds[7] == kinds[8] == kinds[9] == 'income')

    # ── A4 / A8: OFX ───────────────────────────────────────────────────────────────────────────────────────────────
    ofx = ('OFXHEADER:100\nDATA:OFXSGML\n<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKACCTFROM><ACCTID>000111</BANKACCTFROM>'
           '<BANKTRANLIST>\n<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261101<TRNAMT>-45.10<FITID>A1<NAME>AT&amp;T WIRELESS'
           '<MEMO>POS PURCHASE</STMTTRN>\n<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261102<TRNAMT>-9.99<FITID>A2<NAME>BARNES '
           '&amp; NOBLE #22<MEMO>BARNES &amp; NOBLE #2234 NEW YORK NY</STMTTRN>\n</BANKTRANLIST><LEDGERBAL><BALAMT>1000.00'
           '</LEDGERBAL></STMTRS></STMTTRNRS></BANKMSGSRSV1>\n<CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS><CCACCTFROM>'
           '<ACCTID>4111222233334444</CCACCTFROM><BANKTRANLIST>\n<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261103<TRNAMT>-20.00'
           '<FITID>A1<NAME>SHELL OIL</STMTTRN>\n</BANKTRANLIST><LEDGERBAL><BALAMT>-500.00</LEDGERBAL></CCSTMTRS>'
           '</CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>')
    r, _, w = P(ofx, 'multi.ofx')
    check(f's295 A4 a two-account OFX reads the first account with its own balance, and names the other ({w})',
          [x['fitid'] for x in r] == ['A1', 'A2'] and r[-1].get('running_balance') == 1000.00
          and any('2 accounts' in x and '0111' in x and '4444' in x for x in w))
    check(f's295 A8 OFX text is unescaped; a MEMO note keeps NAME as the payee, a fuller MEMO is the description ({r})',
          r[0]['description'] == 'AT&T WIRELESS' and r[0].get('memo') == 'POS PURCHASE'
          and r[1]['description'] == 'BARNES & NOBLE #2234 NEW YORK NY' and not r[1].get('memo'))

    # ── A5 / A6 / A7 / A10 / A12: CSV ──────────────────────────────────────────────────────────────────────────────
    def kv(text, name):
        rr, bank, ww = P(text, name)
        return [(x['description'], x['type'], x['amount']) for x in rr], bank, ww, rr
    got, _, _, _ = kv('Date,Description,Debit Amount,Credit Amount\n11/01/2026,KROGER,45.10,\n11/02/2026,PAYROLL,,2000.00\n', 'a.csv')
    check(f's295 A5 Debit Amount / Credit Amount columns are a debit and a credit ({got})',
          got == [('KROGER', 'debit', 45.10), ('PAYROLL', 'credit', 2000.00)])
    got, bank, _, _ = kv('Trans. Date,Post Date,Description,Amount,Category\n11/01/2026,11/02/2026,KROGER,45.10,Supermarkets\n'
                         '11/03/2026,11/03/2026,INTERNET PAYMENT - THANK YOU,-500.00,Payments and Credits\n', 'discover.csv')
    check(f's295 A6 Discover: a purchase is a debit, a payment a credit ({bank} {got})',
          bank == 'Discover' and got == [('KROGER', 'debit', 45.10), ('INTERNET PAYMENT - THANK YOU', 'credit', 500.00)])
    got, bank, _, _ = kv('Status,Date,Description,Debit,Credit\nCleared,11/01/2026,PAYMENT,,-300.00\nCleared,11/02/2026,STARBUCKS,5.25,\n', 'citi.csv')
    check(f's295 A7 Citi: a negative Credit is a credit, not dropped ({bank} {got})',
          bank == 'Citi' and got == [('PAYMENT', 'credit', 300.00), ('STARBUCKS', 'debit', 5.25)])
    got, _, w, _ = kv('Date,Description,Amount\n11/01/2026,KROGER,45.10-\n11/02/2026,PAY,"$1,234.56"\n', 't.csv')
    check(f's295 A10 a trailing minus is a debit ({got} {w})', got == [('KROGER', 'debit', 45.10), ('PAY', 'credit', 1234.56)] and not w)
    _, b1, _, r1 = kv('Date,Description,Amount,Balance\n11/01/2026,KROGER,-45.10,954.90\n', 'pnc.csv')
    _, b2, _, r2 = kv('Date,Description,Amount,Running Bal.\n11/01/2026,KROGER,-45.10,954.90\n', 'bofa.csv')
    check(f's295 A12 PNC\'s Balance and Bank of America\'s Running Bal. are read ({b1} {r1[0].get("running_balance")}; '
          f'{b2} {r2[0].get("running_balance")})',
          b1 == 'PNC' and b2 == 'Bank of America' and r1[0].get('running_balance') == 954.90 and r2[0].get('running_balance') == 954.90)

    # ── A9: QIF ────────────────────────────────────────────────────────────────────────────────────────────────────
    qif = ('!Option:AutoSwitch\n!Account\nNChecking\nTBank\n^\n!Type:Bank\nD11/01/26\nT-45.10\nPKROGER\n^\n'
           '!Account\nNVisa\nTCCard\n^\n!Type:CCard\nD11/02/26\nT-20.00\nPSHELL\n^\n')
    r, bank, w = P(qif, 'all.qif')
    check(f's295 A9 an AutoSwitch QIF is read: the first account, and a warning naming both ({bank} {w})',
          bank == 'Quicken QIF' and [x['description'] for x in r] == ['KROGER']
          and any('2 accounts' in x and 'Checking' in x and 'Visa' in x for x in w))
    r, bank, w = P('!Account\nNChecking\nTBank\n^\n!Type:Bank\nD11/01/26\nT-45.10\nPKROGER\n^\n', 'one.qif')
    check(f's295 A9 a QIF opening with !Account is read ({bank} {w})', bank == 'Quicken QIF' and len(r) == 1 and not w)

    # ── A11: the upload's encoding ─────────────────────────────────────────────────────────────────────────────────
    raw = 'Date,Description,Amount\n11/01/2026,CAFÉ S295,-4.50\n'.encode('cp1252')
    res = c.post('/api/import/preview', headers=H, data={'file': (io.BytesIO(raw), 's295.csv')},
                 content_type='multipart/form-data')
    recs = (((res.get_json() or {}).get('data') or {}).get('records') or []) if res.status_code == 200 else []
    check(f's295 A11 a Windows-1252 upload keeps its accented letters ({[x.get("description") for x in recs]})',
          [x.get('description') for x in recs] == ['CAFÉ S295'])
