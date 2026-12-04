"""Post-release QA round 2 (2026-11-12): households of three to five years made up for the kinds of people who use
Groundwork, every figure recomputed.

    R1  a CSV in a layout Groundwork has no signature for keeps the bank's balance column: "Posting Date, Description,
        Withdrawals, Deposits, Running Balance" - the account read -$59,000 (the file's activity alone) against the
        bank's $36,000. "Balance" / "Running Balance" / "Ledger Balance" are read; an "Available Balance" is not (holds
        move it).
    R2  a retiree's income is income: Social Security ("SSA TREAS 310 XXSOC SEC"), a pension, an annuity file as
        Retirement Income (a new leaf under Income) and are never read as refunds, nor is "INTEREST PAYMENT" - income
        read $0 and the year's spending below zero
    R3  a property tax bill is Property Taxes, a carrier's homeowners line is Homeowner's Insurance (not an HOA's
        dues), a Medicare supplement or Part D premium is Health Insurance, an ambulance is Doctor / Co-pays
    R4  a split is one event per ticker and date: recorded in two accounts, 10 and 20 NVDA at $150 become 100 and 200
        at $15 (they became 1,000 and 2,000 at $1.50); a split with no usable ratio is refused, not saved as nothing
    R5  a reinvested dividend's basis is the dollars reinvested, not the cut-short shares x price
    R6  a brokerage with the year's investment activity is not "nothing imported" in the year-end packet
    R7  money in a written CSV shows its cents (42344.4 was written for $42,344.40)
    R8  "Save snapshot now" on a month that has one says so and asks before replacing it (it said "Snapshot saved")
    R9  a gig platform's payout (Uber, DoorDash) is Side Income and money earned - it was filed Rideshare / Fast Food
        and read as a refund: a driver's 1099 pay missing from the tax packet; a ride or a meal stays spending;
        "UBER *EATS" is takeout; a past-due fee is a fee; rent to "OAKWOOD APTS" is rent
    R10 the data export keeps the net worth history (every snapshot was skipped: total_assets is not a column)
    R11 money arriving in Other from a payee never bought from is not a refund (a contractor's client payments read
        as refunds: income $0, spending below zero); money back from a store bought from still is; "DIR DEP" is pay
    R12 a card's own payment line pairs with the checking side however it was filed - "CITI AUTOPAY PAYMENT" counted
        as spending and every purchase on the card counted twice
    R13 the page loads every transaction, a page at a time (it asked for 5,000 and lost the older years); the trip
        planner finds charges in the shipped "Vacation / Travel" leaf
    R14 regressions of round 1's fixes: the pay guard lets a site's billing menus through ("Billing & Payments",
        "Bills & Payments") and still refuses every pay button; the page's payoff runs to 600 months like the engine
        (a 30-year mortgage read "Never"); What's Left's goal row keeps its label; a $0 card is never the plan's target
    R15 a purchase some of whose shares were sold can't be deleted on its own (its sales stayed in realized gains with
        no shares behind them); once the sale is deleted, it can be
    R16 (round 3) a tracked IRA / 401(k) account is not added beside a typed 401(k) / IRA figure - named instead, with how
        to count it - so the same money is never counted twice in net worth
"""


def run(ctx):
    check, c, H = ctx.check, ctx.c, ctx.H
    import bank_importer as bi

    csv_text = ('"Posting Date","Description","Withdrawals","Deposits","Running Balance"\n'
                '"2021-11-20","TRANSFER FROM CHECKING 7702","","500.00","95500.00"\n'
                '"2024-06-03","TRANSFER TO CHECKING 7702","60000.00","","35500.00"\n'
                '"2026-10-20","TRANSFER FROM CHECKING 7702","","500.00","36000.00"\n')
    recs = bi.detect_and_parse(csv_text)[0]
    check(f's301 R1 a generic CSV\'s Running Balance column is read on every line (got {[r.get("running_balance") for r in recs]})',
          [r.get('running_balance') for r in recs] == [95500.0, 35500.0, 36000.0])

    avail = bi.detect_and_parse('Date,Description,Debit,Credit,Available Balance\n'
                                '2026-10-01,COFFEE,4.50,,1995.50\n')[0]
    check('s301 R1 an "Available Balance" column is not taken for the bank\'s balance',
          avail and 'running_balance' not in avail[0])

    # end to end: the account's balance is the bank's, not the file's activity
    aid = c.post('/api/accounts', json={'name': 's301 Savings', 'type': 'savings'}, headers=H).get_json()['data']['id']
    pv = c.post('/api/import/preview', data={'account_id': str(aid),
                                             'file': (__import__('io').BytesIO(csv_text.encode()), 's301.csv')},
                headers=H, content_type='multipart/form-data').get_json()
    pdata = (pv or {}).get('data') or pv or {}
    records = pdata.get('records') or []
    cm = c.post('/api/import/commit', json={'account_id': aid, 'records': records}, headers=H).get_json()
    bal = next((a for a in (c.get('/api/accounts/with-balances', headers=H).get_json() or {}).get('data', [])
                if a.get('id') == aid), {})
    check(f's301 R1 imported, the account reads the bank\'s $36,000.00 (got {bal.get("balance")})',
          len(records) == 3 and (cm or {}).get('ok') is not False and bal.get('balance') == 36000.0)

    # ── R2 / R3 ──
    from core import money_kind as mk
    from core.database import CATEGORY_TREE
    want = {'SSA TREAS 310 XXSOC SEC ROBERT': 'Retirement Income', 'STATE TEACHERS RET SYS PENSION': 'Retirement Income',
            'COUNTY TREASURER PROPERTY TAX': 'Property Taxes', 'STATE FARM HOMEOWNERS ANNUAL': "Homeowner's Insurance",
            'HOMEOWNERS ASSN DUES': 'Other', 'STATE FARM 1234': 'Auto Insurance', 'MUTUAL OF OMAHA MEDSUPP': 'Health Insurance',
            'WELLCARE PART D PREMIUM': 'Health Insurance', 'AMR AMBULANCE SVC': 'Doctor / Co-pays',
            'MR COOPER MORTGAGE PMT': 'Rent / Mortgage', 'ACME CORP PAYROLL': 'Paycheck / Salary'}
    got = {d: bi.auto_category(d) for d in want}
    check(f's301 R2/R3 the importer files a retiree\'s lines where they belong (wrong: {[(d, got[d]) for d in want if got[d] != want[d]]})',
          got == want)
    check('s301 R2 Retirement Income is a leaf under Income',
          any(r[0] == 'Retirement Income' and r[1] == 'income' and r[4] == 'Income' for r in CATEGORY_TREE))
    check('s301 R2 Social Security, a pension and "INTEREST PAYMENT" read as money earned, never a refund',
          all(mk.EARNED_RX.search(t) for t in ('SSA TREAS 310 XXSOC SEC', 'STATE RET SYS PENSION', 'INTEREST PAYMENT'))
          and not mk.EARNED_RX.search('INTEREST CHARGED ON PURCHASES'))

    # ── R4: splits ──
    def acct(n):
        return c.post('/api/accounts', json={'name': n, 'type': 'brokerage'}, headers=H).get_json()['data']['id']
    a1, a2 = acct('s301 Brokerage'), acct('s301 Rollover IRA')
    def tx(aid, **k):
        return c.post('/api/investments/transactions', json={'account_id': aid, **k}, headers=H)
    tx(a1, type='buy', ticker='S301N', shares=10, price_per_share=150, date='2024-01-05')
    tx(a2, type='buy', ticker='S301N', shares=20, price_per_share=150, date='2024-01-05')
    tx(a1, type='split', ticker='S301N', date='2024-06-10', meta={'ratio': 10})
    tx(a2, type='split', ticker='S301N', date='2024-06-10', meta={'ratio': 10})
    pos = {p['account_id']: (round(p['total_shares'], 6), round(p['avg_cost_basis'], 6))
           for p in c.get('/api/investments/positions', headers=H).get_json()['data']['positions'] if p['ticker'] == 'S301N'}
    check(f's301 R4 one split recorded in two accounts is applied once (got {pos})',
          pos == {a1: (100.0, 15.0), a2: (200.0, 15.0)})
    bad = [tx(a1, type='split', ticker='S301N', date='2025-01-02', meta=m).status_code for m in ({'ratio': '2:1'}, {}, {'ratio': 0})]
    check(f's301 R4 a split with no usable ratio is refused ({bad})', bad == [400, 400, 400])

    # ── R5 ──
    r = tx(a1, type='reinvested_dividend', ticker='S301D', shares=0.333, price_per_share=30, total_amount=10.00,
           date='2025-03-01')
    lot = [l for p in c.get('/api/investments/positions', headers=H).get_json()['data']['positions']
           if p['ticker'] == 'S301D' for l in p['lots']]
    check(f's301 R5 a reinvested dividend carries the $10.00 reinvested as its basis (got {lot})',
          r.status_code == 201 and lot and abs(lot[0]['shares'] * lot[0]['cost_basis'] - 10.00) < 0.005)

    # ── R6 ──
    ye = (c.get('/api/year-end?year=2025', headers=H).get_json() or {}).get('data') or {}
    check(f"s301 R6 a brokerage with 2025 activity is not 'nothing imported' ({[g['account'] for g in ye.get('account_gaps', [])]})",
          'account_gaps' in ye and 's301 Brokerage' not in [g['account'] for g in ye['account_gaps']])

    # ── R7 ──
    import server
    check('s301 R7 money in a written CSV has its cents',
          server._cents(42344.4) == '42344.40' and server._cents(18000) == '18000.00' and server._cents('n/a') == 'n/a'
          and server._csv_money_row({'date': '2025-01-02', 'amount': 45.1, 'id': 7}) == ['2025-01-02', '45.10', 7])

    # ── R8 ──
    snap = ctx.app_src[ctx.app_src.index('async function saveNWSnapshot'):]
    snap = snap[:snap.index('\n}\n')]
    check('s301 R8 "Save snapshot now" asks before replacing the month\'s snapshot, never says saved when it was kept',
          "res.taken === false && !force" in snap and "saveNWSnapshot(true)" in snap
          and snap.index("res.taken === false") < snap.index("'Snapshot saved'"))

    # ── R9 ──
    w9 = {'UBER USA 6787 EDI PYMNTS': 'Side Income', 'DOORDASH INC DASHER PAY': 'Side Income',
          'UBER *TRIP HELP.UBER.COM': 'Rideshare / Transit', 'LYFT *RIDE TUE': 'Rideshare / Transit',
          'DOORDASH*THAI SPICE': 'Fast Food / Takeout', 'UBER *EATS PENDING': 'Fast Food / Takeout',
          'PAST DUE FEE': 'Interest / Fees', 'OAKWOOD APTS ONLINE PMT': 'Rent / Mortgage'}
    g9 = {d: bi.auto_category(d) for d in w9}
    check(f's301 R9 gig payouts are income, rides and meals are spending (wrong: {[(d, g9[d]) for d in w9 if g9[d] != w9[d]]})',
          g9 == w9)
    check('s301 R9 a gig payout is money earned, a ride is not',
          mk.EARNED_RX.search('UBER USA 6787 EDI PYMNTS') and mk.EARNED_RX.search('DOORDASH INC DASHER PAY')
          and not mk.EARNED_RX.search('UBER *TRIP HELP.UBER.COM'))

    # ── R10 ──
    import os
    import tempfile
    was = os.environ.get('GROUNDWORK_EXPORT_DIR')
    os.environ['GROUNDWORK_EXPORT_DIR'] = tempfile.mkdtemp(prefix='s301_exports_')   # never the real Downloads
    try:
        c.post('/api/net-worth/snapshot', json={'force': True, 'assets': 12345.67, 'liabilities': 2345.67}, headers=H)
        ex = (c.post('/api/settings/export-to-file', json={'format': 'csv'}, headers=H).get_json() or {})
    finally:
        if was is None:
            os.environ.pop('GROUNDWORK_EXPORT_DIR', None)
        else:
            os.environ['GROUNDWORK_EXPORT_DIR'] = was
    exd = ex.get('data') or ex
    check(f"s301 R10 the export keeps every net worth snapshot (skipped {exd.get('skipped')})",
          ex.get('ok') is not False and not exd.get('skipped'))

    # ── R11 / R12: kinds on imported rows ──
    def imp(name, atype, lines):
        aid = c.post('/api/accounts', json={'name': name, 'type': atype}, headers=H).get_json()['data']['id']
        body = 'Date,Description,Amount\n' + ''.join(f'{d},{t},{a}\n' for d, t, a in lines)
        pv = c.post('/api/import/preview', data={'account_id': str(aid),
                    'file': (__import__('io').BytesIO(body.encode()), name + '.csv')},
                    headers=H, content_type='multipart/form-data').get_json()
        recs = ((pv or {}).get('data') or pv or {}).get('records') or []
        c.post('/api/import/commit', json={'account_id': aid, 'records': recs}, headers=H)
        return aid
    chk = imp('s301 Biz Checking', 'checking', [('2026-03-02', 'ACME BUILDERS LLC ACH PMT', '12500.00'),
                                                ('2026-03-03', 'BEST BUY 00123', '-899.99'),
                                                ('2026-03-09', 'BEST BUY 00123', '899.99'),
                                                ('2026-03-12', 'CONTOSO HEALTH DIR DEP', '2400.00'),
                                                ('2026-03-20', 'CITI AUTOPAY PAYMENT 0320', '-612.40')])
    card = imp('s301 Citi Card', 'credit_card', [('2026-03-05', 'KROGER #412', '-612.40'),
                                                 ('2026-03-21', 'AUTOPAY PAYMENT RECEIVED', '612.40')])
    rows = {(t['account_id'], t['description']): t for t in
            (c.get('/api/transactions?per_page=500', headers=H).get_json() or {}).get('data', [])}
    kinds = (c.get('/api/transactions/kinds', headers=H).get_json() or {}).get('data', {})
    k = lambda a, d: (kinds.get(str(rows[(a, d)]['id'])) or {}).get('kind') if (a, d) in rows else None
    allrows = (c.get('/api/transactions?per_page=500', headers=H).get_json() or {}).get('data', [])
    bb_back = [kinds.get(str(t['id']), {}).get('kind') for t in allrows
               if t['account_id'] == chk and t['description'] == 'BEST BUY 00123' and t['type'] == 'credit']
    check(f"s301 R11 a client's payment is not a refund ({k(chk, 'ACME BUILDERS LLC ACH PMT')}); a store's money back "
          f"is ({bb_back}); DIR DEP is pay",
          k(chk, 'ACME BUILDERS LLC ACH PMT') not in ('refund', None) and bb_back == ['refund']
          and bi.auto_category('CONTOSO HEALTH DIR DEP') == 'Paycheck / Salary')
    check(f"s301 R12 the card payment pairs: checking side {k(chk, 'CITI AUTOPAY PAYMENT 0320')}, card side {k(card, 'AUTOPAY PAYMENT RECEIVED')}",
          k(chk, 'CITI AUTOPAY PAYMENT 0320') in ('own_move', 'debt_payment')
          and k(card, 'AUTOPAY PAYMENT RECEIVED') in ('own_move', 'debt_payment'))

    # ── R13 ──
    app = ctx.app_src
    check('s301 R13 the page fetches every transaction page, never one capped request',
          'per_page=5000\'' not in app and app.count('_gwAllTransactions()') >= 4
          and 'if (rows.length < PER) break;' in app)
    trips_src = (ctx.BASE / 'core' / 'trips.py').read_text(encoding='utf-8')
    check('s301 R13 the trip planner looks in the shipped "Vacation / Travel" leaf', "'Vacation / Travel'" in trips_src)

    # ── R14 ──
    import bank_agent_window as baw
    nav = ['Billing & Payments', 'Bills & Payments', 'Billing and payment history', 'Payoff quote', 'Bill Pay', 'Payments']
    pays = ['Pay Now →', 'Confirm & Pay', 'Make a Payment ›', 'Pay $142.37', 'AutoPay', 'Transfer & Pay']
    check(f"s301 R14 billing menus pass, pay buttons don't (passed wrongly {[n for n in pays if not baw.pays_name(n)]}, "
          f"refused wrongly {[n for n in nav if baw.pays_name(n)]})",
          not any(baw.pays_name(n) for n in nav) and all(baw.pays_name(n) for n in pays))
    pp = app[app.index('function _projectPayoff'):]
    pp = pp[:pp.index('\n}\n')]
    check("s301 R14 the page's payoff runs to the engine's 600 months", 'month < 600' in pp and 'month < 360' not in pp)
    check("s301 R14 What's Left's goal row is always drawn with its label",
          '<div id="wl-sinking" style="display:none"></div>' not in app)
    check('s301 R14 the plan\'s target is a debt still owed', 'sortedByApr.filter(owed)' in app)

    # ── R15 ──
    a3 = acct('s301 R15 Brokerage')
    b = tx(a3, type='buy', ticker='S301Q', shares=10, price_per_share=50, date='2024-02-01').get_json()['data']['id']
    sl = tx(a3, type='sell', ticker='S301Q', shares=4, price_per_share=60, date='2025-02-03').get_json()['data']['id']
    first = c.delete(f'/api/investments/transactions/{b}', headers=H).status_code
    c.delete(f'/api/investments/transactions/{sl}', headers=H)
    then = c.delete(f'/api/investments/transactions/{b}', headers=H).status_code
    check(f's301 R15 a partly sold purchase is refused ({first}), then deleted once its sale is gone ({then})',
          first == 409 and then == 200)

    # ── R16 ──
    inv = app[app.index('function _nwInvestAccounts'):]
    inv = inv[:inv.index('\n}\n')]
    note = app[app.index('function _nwInvestAcctNote'):]
    note = note[:note.index('\n}\n')]
    check('s301 R16 a tracked IRA / 401(k) account is never added beside a typed figure, and the page says so',
          'const rows = all.filter(a => !typedFor(a));' in inv and "(t === 'ira' && typedIRA)" in inv
          and 'o.typedOverlap' in note and 'Clear the typed figure to count the account instead.' in note)
