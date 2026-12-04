"""Approved recommendations 1 and 2 (2026-11-12, "Build all of them"): interest and dividends, and money taken out of
an IRA, are income with a leaf of their own - and an IRA the person tracks in Groundwork is not counted twice.

    I1  "Interest & Dividends" is a leaf under Income (type income), seeded like Retirement Income
    I2  the bank's words for interest or dividends paid to the person ("INTEREST PAID", "INTEREST PAYMENT", "INTEREST
        EARNED", "INT PD", "DIVIDEND(S)", "DIV REINVEST") file there - a savings bank whose name the Debt rule knows
        ("CAPITAL ONE 360 INTEREST PAID") too; an interest CHARGE ("INTEREST CHARGED ON PURCHASES") stays Interest / Fees
    I3  the page's clientAutoCategory files every line of I2 and I4 exactly as the server does (s166 M1 keeps the
        rule tables equal)
    I4  an IRA withdrawal or RMD ("FIDELITY IRA DISTRIBUTION", "VANGUARD RMD", "REQUIRED MINIMUM DISTRIBUTION", "401K
        DISTRIBUTION", "ANNUITY PAYMENT") is Retirement Income - before the brokerage rule that filed every Fidelity /
        Vanguard / Schwab line as Transfer; a payment INTO a brokerage ("FIDELITY IRA CONTRIBUTION", "TRANSFER TO
        VANGUARD") stays Transfer
    I5  money_kind reads every I2 / I4 line as money earned, never a refund, and an interest charge as not earned
    I6  imported: interest and an RMD from an IRA not in Groundwork count as income; when the IRA IS an account in
        Groundwork, the checking side's "FIDELITY IRA DISTRIBUTION" and the IRA's own debit of the same amount are one
        move between the person's accounts (own_move on both sides) - not income on one side and spending on the other
The descriptions are written to look like bank lines; they are not taken from real statements.
"""
import json
import re
import shutil
import subprocess

INTEREST = {'INTEREST PAID': 'Interest & Dividends', 'INTEREST PAYMENT': 'Interest & Dividends',
            'ALLY BANK INTEREST EARNED': 'Interest & Dividends', 'INT PD 0331': 'Interest & Dividends',
            'CAPITAL ONE 360 INTEREST PAID': 'Interest & Dividends', 'SCHWAB DIVIDEND AAPL': 'Interest & Dividends',
            'ORDINARY DIVIDENDS': 'Interest & Dividends', 'DIV REINVEST VTI': 'Interest & Dividends',
            'INTEREST CHARGED ON PURCHASES': 'Interest / Fees', 'PURCHASE INTEREST CHARGE': 'Interest / Fees'}
RETIRE = {'FIDELITY IRA DISTRIBUTION': 'Retirement Income', 'VANGUARD RMD 2026': 'Retirement Income',
          'SCHWAB REQUIRED MINIMUM DISTRIBUTION': 'Retirement Income', 'EMPOWER 401K DISTRIBUTION': 'Retirement Income',
          'JACKSON NATL ANNUITY PAYMENT': 'Retirement Income',
          'FIDELITY IRA CONTRIBUTION': 'Transfer', 'TRANSFER TO VANGUARD': 'Transfer', 'SCHWAB BROKERAGE': 'Transfer'}


def _fn(src, name):
    m = re.search(r'\nfunction ' + name + r'\(.*?\n\}\n', src, re.S)
    return m.group(0) if m else ''


def run(ctx):
    check, c, H = ctx.check, ctx.c, ctx.H
    import bank_importer as bi
    from core import money_kind as mk
    from core.database import CATEGORY_TREE

    check('s303 I1 Interest & Dividends is a leaf under Income',
          any(r[0] == 'Interest & Dividends' and r[1] == 'income' and r[4] == 'Income' for r in CATEGORY_TREE))
    flat = json.dumps(c.get('/api/categories', headers=H).get_json() or {})
    check('s303 I1 the leaf is in the database the app serves', '"Interest & Dividends"' in flat)

    lines = {**INTEREST, **RETIRE}
    got = {d: bi.auto_category(d) for d in lines}
    wrong = {d: (got[d], w) for d, w in INTEREST.items() if got[d] != w}
    check(f's303 I2 interest and dividends file under Interest & Dividends, a charge stays Interest / Fees (wrong: {wrong})',
          wrong == {})
    wrong = {d: (got[d], w) for d, w in RETIRE.items() if got[d] != w}
    check(f's303 I4 an IRA withdrawal / RMD / annuity payment is Retirement Income, money into a brokerage stays Transfer (wrong: {wrong})',
          wrong == {})

    node, client = shutil.which('node'), _fn(ctx.app_src, 'clientAutoCategory')
    if node and client:
        p = subprocess.run([node, '-e', client + 'const L = ' + json.dumps(list(lines)) +
                            ';\nconsole.log(JSON.stringify(Object.fromEntries(L.map(d => [d, clientAutoCategory(d)]))));'],
                           capture_output=True, text=True, encoding='utf-8', timeout=60)
        page = json.loads(p.stdout.strip() or '{}') if p.returncode == 0 else {}
        diff = {d: (page.get(d), got[d]) for d in lines if page.get(d) != got[d]}
        check(f's303 I3 the page files every line as the server does (differs: {diff})', diff == {})

    earned = [d for d, w in lines.items() if w in ('Interest & Dividends', 'Retirement Income')]
    check(f's303 I5 money_kind reads each as money earned (not: {[d for d in earned if not mk.EARNED_RX.search(d)]}), '
          'a charge as not earned',
          all(mk.EARNED_RX.search(d) for d in earned)
          and all(mk.INTEREST_RX.search(d) for d in ('INTEREST CHARGED ON PURCHASES', 'PURCHASE INTEREST CHARGE')))

    # ── I6: imported rows, an IRA that is and one that isn't in Groundwork ──
    def imp(name, atype, rows):
        aid = c.post('/api/accounts', json={'name': name, 'type': atype}, headers=H).get_json()['data']['id']
        body = 'Date,Description,Amount\n' + ''.join(f'{d},{t},{a}\n' for d, t, a in rows)
        pv = c.post('/api/import/preview', data={'account_id': str(aid),
                    'file': (__import__('io').BytesIO(body.encode()), name + '.csv')},
                    headers=H, content_type='multipart/form-data').get_json()
        recs = ((pv or {}).get('data') or pv or {}).get('records') or []
        c.post('/api/import/commit', json={'account_id': aid, 'records': recs}, headers=H)
        return aid
    chk = imp('s303 Checking', 'checking', [('2026-04-01', 'ALLY BANK INTEREST EARNED', '3.17'),
                                            ('2026-04-02', 'VANGUARD RMD 2026', '5400.00'),
                                            ('2026-04-10', 'FIDELITY IRA DISTRIBUTION', '2000.00'),
                                            ('2026-04-15', 'FIDELITY IRA CONTRIBUTION', '-650.00')])
    ira = imp('s303 Fidelity IRA', 'investment', [('2026-04-09', 'IRA DISTRIBUTION TO BANK', '-2000.00')])
    allrows = (c.get('/api/transactions?per_page=500', headers=H).get_json() or {}).get('data', [])
    rows = {(t['account_id'], t['description']): t for t in allrows}
    kinds = (c.get('/api/transactions/kinds', headers=H).get_json() or {}).get('data', {})
    k = lambda a, d: (kinds.get(str(rows[(a, d)]['id'])) or {}).get('kind') if (a, d) in rows else None
    cat = lambda a, d: (rows.get((a, d)) or {}).get('category_name') or (rows.get((a, d)) or {}).get('category')
    check(f"s303 I6 interest and an RMD from an IRA not in Groundwork are income "
          f"({k(chk, 'ALLY BANK INTEREST EARNED')}, {k(chk, 'VANGUARD RMD 2026')}; filed {cat(chk, 'ALLY BANK INTEREST EARNED')})",
          k(chk, 'ALLY BANK INTEREST EARNED') == 'income' and k(chk, 'VANGUARD RMD 2026') == 'income')
    check(f"s303 I6 a withdrawal from an IRA tracked in Groundwork is one move, not income and spending: checking side "
          f"{k(chk, 'FIDELITY IRA DISTRIBUTION')}, IRA side {k(ira, 'IRA DISTRIBUTION TO BANK')}",
          k(chk, 'FIDELITY IRA DISTRIBUTION') == 'own_move' and k(ira, 'IRA DISTRIBUTION TO BANK') == 'own_move')
    check(f"s303 I6 a contribution into the brokerage stays a move ({k(chk, 'FIDELITY IRA CONTRIBUTION')})",
          k(chk, 'FIDELITY IRA CONTRIBUTION') == 'own_move')

