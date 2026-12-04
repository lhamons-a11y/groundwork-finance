"""Post-release QA (2026-11-11), the lead's own fixes: three years of made-up history entered and every figure
recomputed independently.

    L1  the 401(k) and IRA are counted once: S.netWorth.investments is the combined total, so the boot-time monthly
        snapshot takes brokerage alone, and Retirement Readiness / Withdrawal Sustainability read the total as it is
        (each added the 401(k) and IRA again - snapshots $57,000 high on a $45k 401(k) and $12k IRA)
    L2  a goal's progress: "$1,500 of $3,000" is 50% and 8 months at $200, never "Fully funded" ("a || b > 0" read as
        "a || (b > 0)"); the college fund the same
    L3  the Budget page's What's Left and header follow the goals once they arrive (they missed the goals on first open)
    L4  a sale after a split: 10 AAPL at $150, 2:1 split, sell 5 at $110 -> 15 left at $75, gain +$175; a sale of all
        15 is accepted (it was refused as more than the 10 "held"); deleting the sales gives back all 20
    L5  money set aside in a goal is not cushion for an income drop (item 114 H20 "available")
    L6  the Budget's income-in-the-ledger note uses the page's income rule ("Paycheck / Salary" never matched)
    L7  income change months from the unrounded checks a month: 1,850 every two weeks is $4,008.33, not $4,008.41
    L8  a dev server's exports go to its own folder (GROUNDWORK_EXPORT_DIR), never the real Downloads
"""
from datetime import date, timedelta


def run(ctx):
    check, c, H, app = ctx.check, ctx.c, ctx.H, ctx.app_src
    import server

    # ── L1 ──
    snap = app[app.index('async function autoSnapshotNetWorthIfDue'):]
    snap = snap[:snap.index('\n}\n')]
    check('s300 L1 the boot snapshot takes brokerage alone from the combined investments figure',
          '_nwSum({ portfolio })' in snap                                  # item 119 C7: the page's own sum
          and 'Math.max(0, num(nw.investments) - num(nw.retirement401k) - num(nw.retirementIRA))' in app
          and 'const totalInvestments = investments + totalRetirement;' in app)
    check('s300 L1 no page adds the 401(k) and IRA to the combined investments figure again',
          '(nw.investments||0) + (nw.retirement401k||0)' not in app)

    # ── L2 / L3 / L6 ──
    check('s300 L2 goal progress reads target, saved and monthly once, then compares',
          'fund.target_amount || fund.target > 0' not in app
          and 'const filled = target > 0 && saved >= target;' in app
          and 'Math.ceil(Math.max(0, target - saved) / monthly)' in app
          and 'const onTrack = neededPerMonth !== null && monthly >= neededPerMonth;' in app)
    lsf = app[app.index('async function loadSinkingFunds'):]
    lsf = lsf[:lsf.index('\n}\n')]
    check('s300 L3 the goals arriving bring What\'s Left and the header up to date',
          "if (g('budgetWhatsLeftCard')) _budgetUpdateWhatsLeft();" in lsf)
    note = app[app.index('function _budgetUpdateLedgerIncomeNote'):]
    check('s300 L6 the ledger income note uses the page\'s income rule', '_isIncomeCategory(t.category)' in note[:900])

    # ── L4: a sale after a split ──
    aid = c.post('/api/accounts', json={'name': 's300 Brokerage', 'type': 'brokerage'}, headers=H).get_json()['data']['id']

    def tx(**k):
        r = c.post('/api/investments/transactions', json={'account_id': aid, **k}, headers=H)
        return r.status_code, r.get_json()

    def held():
        ps = [p for p in c.get('/api/investments/positions', headers=H).get_json()['data']['positions']
              if p['account_id'] == aid and p['ticker'] == 'S3QA']
        return (round(ps[0]['total_shares'], 6), round(ps[0]['avg_cost_basis'], 6)) if ps else (0, None)

    tx(type='buy', ticker='S3QA', shares=10, price_per_share=150, date='2024-01-02')
    tx(type='split', ticker='S3QA', date='2024-06-01', meta={'ratio': 2})
    st, _ = tx(type='sell', ticker='S3QA', shares=5, price_per_share=110, date='2025-01-02')
    gains = [l for l in c.get('/api/investments/realized-gains', headers=H).get_json()['data']['lots']
             if l['ticker'] == 'S3QA']
    check(f's300 L4 sell 5 after a 2:1 split: 15 left at $75, gain +$175 (got {held()}, {[g["realized_gain"] for g in gains]})',
          st == 201 and held() == (15.0, 75.0) and [round(g['realized_gain'], 2) for g in gains] == [175.0]
          and gains[0]['shares_sold'] == 5.0 and gains[0]['cost_basis_per_share'] == 75.0)
    st15, _ = tx(type='sell', ticker='S3QA', shares=15, price_per_share=110, date='2025-02-03')
    st1, _ = tx(type='sell', ticker='S3QA', shares=1, price_per_share=110, date='2025-03-03')
    check(f's300 L4 all 15 can be sold, one more cannot ({st15}, {st1})', st15 == 201 and st1 == 400 and held() == (0, None))
    for t in c.get('/api/investments/transactions', headers=H).get_json()['data']:
        if t['ticker'] == 'S3QA' and t['type'] == 'sell':
            c.delete(f"/api/investments/transactions/{t['id']}", headers=H)
    check(f's300 L4 deleting the sales gives back all 20 shares at $75 (got {held()})', held() == (20.0, 75.0))

    # ── L5: goal money is not cushion ──
    from core.database import SinkingFund, db_session
    cid = c.post('/api/accounts', json={'name': 's300 Savings', 'type': 'savings'}, headers=H).get_json()['data']['id']
    real = server._account_balance_facts
    server._account_balance_facts = lambda s, a: (5000.0, None, None, None) if a == cid else (None, None, None, None)
    try:
        with db_session() as s:
            before = server._cash_above_floors(s)
            fund = SinkingFund(name='s300 vacation', target_amount=3000, current_amount=1500.0, account_id=cid,
                               is_active=True)
            s.add(fund)
            s.flush()
            after = server._cash_above_floors(s)
            s.delete(fund)
    finally:
        server._account_balance_facts = real
    check(f's300 L5 $1,500 set aside in a goal comes off a $5,000 cushion ({before} -> {after})',
          before == 5000.0 and after == 3500.0)

    # ── L7 ──
    from core import income_change as ic
    start = date(2026, 1, 2)
    deps = [{'date': start + timedelta(days=14 * i), 'amount': 1850.0, 'payer': 'S300 EMPLOYER', 'account_id': 1}
            for i in range(20)]
    out = ic.detect_pay(deps, {}, {}, start + timedelta(days=14 * 20))
    j = out['payers'][0]
    base = j.get('per_check_before') or j.get('typical') or j.get('ordinary_before') or j.get('ordinary') or 0
    check(f"s300 L7 1,850 every two weeks is $4,008.33 a month (got {base * j.get('per_month_exact', 0):.4f})",
          abs(base * j.get('per_month_exact', 0) - 4008.33) < 0.005)

    # ── L8 ──
    import os
    import tempfile
    from pathlib import Path
    was = os.environ.get('GROUNDWORK_EXPORT_DIR')
    d = tempfile.mkdtemp(prefix='s300_exports_')
    os.environ['GROUNDWORK_EXPORT_DIR'] = d
    try:
        got = server._exports_dir()
    finally:
        if was is None:
            os.environ.pop('GROUNDWORK_EXPORT_DIR', None)
        else:
            os.environ['GROUNDWORK_EXPORT_DIR'] = was
    dev = (ctx.BASE / 'dev_server.py').read_text(encoding='utf-8')
    check('s300 L8 exports follow GROUNDWORK_EXPORT_DIR, and dev_server.py sets it to its own folder',
          Path(got) == Path(d) and "os.environ.setdefault('GROUNDWORK_EXPORT_DIR'" in dev)
