"""QA round 2 (2026-11-12), the debt-crisis household: balances an import or a link must not move, the Debt page's sums.

    D1  an OLD statement file never un-pays a card: a May 2025 OFX on a card at $0 with statements to Oct 2026 leaves
        it at $0, and the saved May 2025 statement keeps its balance, payment, minimum and interest (it became
        3,388.12 / 400 / 0.00 / 61.40); a current file still sets the balance
    D2  linking a payment the import already counted never subtracts it again: the card's own row (WF 6,325.21 became
        6,130.93), or checking's payment when the card's import holds it; deleting such a link moves nothing back
    D3  the Debt page hero and Month Tracker "% eliminated / $ paid" sum every debt, paid-off ones included
    D4  Debt Progress per-card "Payoff:" says it is at the minimum only (the plan's dates are elsewhere)
    D5  freed minimums keep their cents ($197.23/month, $2,366.76/year), and the footer reads "Started January 2026"
    D6  a paid-off card never shows "↓ −$0.00/mo avg": the arrow follows the same 3-month rate, $0 says "paid off"
    D7  avg payment shows real cents ($212.59, not "$213.00")
    D8  Before You Buy adds a monthly cost to DTI only for a loan, lease or financed purchase - never a subscription
    D9  due reminders skip a debt at $0 - the dashboard and the Debt page's "due in 3d"
    D10 an overpaid card's bank balance is read as a credit (calculated_balance -25.00), not $25 owed
    D11 "Is it paid off?" dates the zero by the bank balance's date or the $0 statement, not today
    D14 a recurring payment sent with day_of_month (not this API's field) is a 400, not a silent 201
    D15 a linked account with rows but no running balance never says "No transactions imported"
    D16 a second active debt of the same name is refused (409): it shared the first one's account
    I4  (item 4) a debt records when its balance was typed (create, and a PATCH that changes it - not one that resends
        it); an import with no running balance moves it only by rows dated after that, first import included
"""
import io
import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path


def _fn(src, name):
    m = re.search(r'\nfunction ' + name + r'\(.*?\n\}\n', src, re.S)
    return m.group(0) if m else ''


def _node(js):
    node = shutil.which('node')
    if not node:
        return None
    p = subprocess.run([node, '-e', js], capture_output=True, text=True, encoding='utf-8', timeout=60)
    if p.returncode != 0:
        print('        node: ' + p.stderr.strip()[:300])
        return None
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


def _ofx(acctid, rows, bal, asof):
    t = ''.join(f'<STMTTRN><TRNTYPE>{"CREDIT" if a > 0 else "DEBIT"}<DTPOSTED>{d.replace("-", "")}<TRNAMT>{a:.2f}'
                f'<FITID>{acctid}{d}{i}<NAME>{n}</STMTTRN>\n' for i, (d, a, n) in enumerate(rows))
    return ('OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\n\n<OFX><CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS><CURDEF>USD'
            f'<CCACCTFROM><ACCTID>{acctid}</CCACCTFROM><BANKTRANLIST>\n{t}</BANKTRANLIST><LEDGERBAL><BALAMT>{bal:.2f}'
            f'<DTASOF>{asof}</LEDGERBAL></CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>')


def run(ctx):
    """The checks, then the debts they made set aside: the gate shares one database, and a later section's payoff
    engine read these test debts as the household's (s45's funding plan came back empty)."""
    from core.database import DebtAccount
    with ctx.dbs() as s:
        before = {d.id for d in s.query(DebtAccount).all()}
    try:
        _run(ctx)
    finally:
        with ctx.dbs() as s:
            for d in s.query(DebtAccount).filter(~DebtAccount.id.in_(before) if before else True).all():
                d.is_active = False
            s.commit()


def _run(ctx):
    check, c, H, HJ = ctx.check, ctx.c, ctx.H, ctx.HJ
    from core.database import DebtAccount, DebtBalanceHistory, Transaction, db_session

    def data(r):
        j = r.get_json(silent=True) or {}
        return j.get('data', j)

    def imp(aid, name, text):
        pv = data(c.post('/api/import/preview', headers=H, content_type='multipart/form-data',
                         data={'file': (io.BytesIO(text.encode()), name)}))
        recs = pv.get('records') or pv.get('sample_records') or []
        return data(c.post('/api/import/commit', headers=HJ, data=json.dumps(
            {'records': recs, 'account_id': aid, 'account_name': 'x', 'source_file': name})))

    def card(name, bal):
        d = data(c.post('/api/debt', headers=HJ, data=json.dumps({'name': name, 'current_balance': bal,
                                                                   'minimum_payment': 40, 'interest_rate': 20})))
        return d['id'], d['linked_account_id']

    def owed(debt_id):
        with db_session() as s:
            return s.get(DebtAccount, debt_id).current_balance

    def serial(debt_id):
        return next(d for d in data(c.get('/api/debt', headers=H)) if d['id'] == debt_id)

    # ── D1 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    did, aid = card('S302 Citi', 0.0)
    with db_session() as s:
        s.add(DebtBalanceHistory(debt_id=did, month='2025-05', balance=5736.50, payment=162.78, min_payment=162.78,
                                 apr=21.99, interest_charged=103.79, statement_period_end='2025-05-25'))
        for m in ('2026-08', '2026-09', '2026-10'):
            s.add(DebtBalanceHistory(debt_id=did, month=m, balance=0.0, payment=0.0, min_payment=0.0, apr=21.99))
        s.commit()
    imp(aid, 'citi_may2025.qfx', _ofx('5524', [('2025-05-03', 400.00, 'ONLINE PAYMENT'),
                                              ('2025-05-20', -61.40, 'INTEREST CHARGED')], -3388.12, '20250525'))
    with db_session() as s:
        h = s.query(DebtBalanceHistory).filter_by(debt_id=did, month='2025-05').one()
        row = (h.balance, h.payment, h.min_payment, h.interest_charged)
    check(f's302 D1 an old May 2025 file leaves a card paid off since Aug 2026 at $0 ({owed(did)})', owed(did) == 0.0)
    check(f's302 D1 the saved May 2025 statement keeps 5,736.50 / 162.78 / min 162.78 / int 103.79 ({row})',
          row == (5736.50, 162.78, 162.78, 103.79))
    did_n, aid_n = card('S302 Current', 900.0)
    with db_session() as s:
        s.add(DebtBalanceHistory(debt_id=did_n, month='2026-09', balance=900.0, payment=50.0, min_payment=40.0,
                                 apr=20.0))
        s.commit()
    imp(aid_n, 'cur.qfx', _ofx('6611', [('2026-10-05', 50.00, 'PAYMENT'), ('2026-10-20', -12.0, 'INTEREST CHARGE')],
                               -862.0, '20261025'))
    check(f's302 D1 a current file still sets the balance (900 -> 862: {owed(did_n)})', owed(did_n) == 862.0)

    # ── D2 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    wid, waid = card('S302 WF Reflect', 6500.0)
    imp(waid, 'wf.qfx', _ofx('4417', [('2026-10-05', 194.28, 'ONLINE PAYMENT THANK YOU'),
                                      ('2026-10-25', -129.09, 'INTEREST CHARGE ON PURCHASES')], -6325.21, '20261025'))
    before = owed(wid)
    own = next(t for t in data(c.get(f'/api/debt/{wid}/linkable-transactions', headers=H)) if t['amount'] == 194.28)
    r = c.post(f'/api/debt/{wid}/ledger', headers=HJ, data=json.dumps(
        {'entry_type': 'payment', 'amount': 194.28, 'entry_date': '2026-10-05', 'linked_checking_transaction_id': own['id']}))
    eid = data(r).get('id')
    check(f"s302 D2 linking the card's own imported payment leaves the bank's 6,325.21 ({before} -> {owed(wid)})",
          r.status_code == 201 and before == 6325.21 and owed(wid) == 6325.21)
    c.delete(f'/api/debt/ledger/{eid}', headers=H)
    check(f's302 D2 deleting that link moves nothing back ({owed(wid)})', owed(wid) == 6325.21)

    disc, daid = card('S302 Discover', 3410.02)
    with db_session() as s:          # typed from the Oct 25 statement (item 4: November's rows are after it)
        from datetime import datetime as _dt0
        s.get(DebtAccount, disc).current_balance_set_at = _dt0(2026, 10, 26, 8, 0)
        s.commit()
    csv = 'Trans. Date,Post Date,Description,Amount,Category\n10/25/2026,10/25/2026,KROGER,10.00,Supermarkets\n'
    imp(daid, 'disc1.csv', csv)
    csv2 = ('Trans. Date,Post Date,Description,Amount,Category\n11/02/2026,11/02/2026,SHELL OIL,45.00,Gasoline\n'
            '11/06/2026,11/06/2026,INTERNET PAYMENT - THANK YOU,-500.00,Payments and Credits\n')
    imp(daid, 'disc2.csv', csv2)
    dbefore = owed(disc)
    with db_session() as s:
        from core.database import Account
        chk = Account(name='S302 Checking', type='checking', institution='', is_active=True)
        s.add(chk)
        s.flush()
        chk_id = chk.id
        t = Transaction(account_id=chk.id, date=date(2026, 11, 6), amount=500.0, type='debit',
                        description='DISCOVER E-PAYMENT 8812', merchant='DISCOVER')
        s.add(t)
        s.commit()
        tid = t.id
    r = c.post(f'/api/debt/{disc}/ledger', headers=HJ, data=json.dumps(
        {'entry_type': 'payment', 'amount': 500, 'entry_date': '2026-11-06', 'linked_checking_transaction_id': tid}))
    check(f"s302 D2 checking's $500 linked when Discover's own import holds it is not subtracted again "
          f"({dbefore} -> {owed(disc)})", r.status_code == 201 and abs(dbefore - 2955.02) < 0.005 and owed(disc) == dbefore)
    plain, _pa = card('S302 Plain', 1000.0)
    with db_session() as s:
        t2 = Transaction(account_id=chk_id, date=date(2026, 11, 7), amount=100.0, type='debit',
                         description='PAY PLAIN')
        s.add(t2)
        s.commit()
        t2id = t2.id
    c.post(f'/api/debt/{plain}/ledger', headers=HJ, data=json.dumps(
        {'entry_type': 'payment', 'amount': 100, 'entry_date': '2026-11-07', 'linked_checking_transaction_id': t2id}))
    check(f's302 D2 a linked payment the card has not counted still moves the balance (1000 -> {owed(plain)})',
          owed(plain) == 900.0)

    # ── D10 / D11 ───────────────────────────────────────────────────────────────────────────────────────────────
    amex, amaid = card('S302 Amex', 0.0)
    imp(amaid, 'amex.qfx', _ofx('3009', [('2026-10-10', -15.00, 'COFFEE'), ('2026-10-14', 40.00, 'REFUND TARGET')],
                                25.00, '20261025'))
    sa = serial(amex)
    check(f"s302 D10 an overpaid card's +25.00 OFX balance is a credit, calculated -25.0 ({sa['calculated_balance']})",
          sa['calculated_balance'] == -25.0)
    sc = serial(did)
    check(f"s302 D11 \"Is it paid off?\" dates the zero by the $0 statement, not today ({sc['zero_since']})",
          sc['zero_since'] == '2026-08-01')

    # ── D14 / D16 ───────────────────────────────────────────────────────────────────────────────────────────────
    r = c.post(f'/api/debt/{wid}/recurring', headers=HJ, data=json.dumps(
        {'amount': 194.28, 'day_of_month': 15, 'frequency': 'monthly'}))
    r2 = c.post(f'/api/debt/{wid}/recurring', headers=HJ, data=json.dumps(
        {'amount': 194.28, 'scheduled_date_of_month': 15, 'frequency': 'monthly'}))
    check(f's302 D14 day_of_month is a 400, scheduled_date_of_month still 201 ({r.status_code}, {r2.status_code})',
          r.status_code == 400 and r2.status_code == 201)
    r = c.post('/api/debt', headers=HJ, data=json.dumps({'name': ' s302 wf reflect ', 'current_balance': 10}))
    check(f's302 D16 a second active debt with the same name is refused with 409 ({r.status_code})', r.status_code == 409)

    # ── I4: when the balance was typed ──────────────────────────────────────────────────────────────────────────
    from datetime import datetime as _dt
    i4, i4a = card('S302 Typed', 1000.0)
    with db_session() as s:
        made = s.get(DebtAccount, i4).current_balance_set_at
    c.patch(f'/api/debt/{i4}', headers=HJ, data=json.dumps({'current_balance': 1000.0, 'due_day': 9}))
    with db_session() as s:
        same = s.get(DebtAccount, i4).current_balance_set_at
        s.get(DebtAccount, i4).current_balance_set_at = _dt(2026, 10, 10, 9, 0)
        s.commit()
    check(f's302 I4 create records when the balance was typed; a PATCH resending the same balance keeps it ({made}, {same})',
          made is not None and same == made)
    imp(i4a, 'typed.csv', 'Trans. Date,Post Date,Description,Amount,Category\n'
        '10/05/2026,10/05/2026,BEFORE TYPED,50.00,Merchandise\n10/15/2026,10/15/2026,AFTER TYPED,30.00,Merchandise\n')
    check(f"s302 I4 a no-balance import moves the typed balance only by rows after it was typed, first import included "
          f"(1000 + 30 = {owed(i4)})", owed(i4) == 1030.0)
    c.patch(f'/api/debt/{i4}', headers=HJ, data=json.dumps({'current_balance': 1100.0}))
    with db_session() as s:
        moved = s.get(DebtAccount, i4).current_balance_set_at
    check(f's302 I4 a PATCH that changes the balance records the new time ({moved})',
          moved is not None and moved > _dt(2026, 10, 10, 9, 0))
    nul, nula = card('S302 Untimed', 500.0)
    with db_session() as s:
        s.get(DebtAccount, nul).current_balance_set_at = None
        s.commit()
    imp(nula, 'untimed.csv', 'Trans. Date,Post Date,Description,Amount,Category\n10/05/2026,10/05/2026,OLD ROW,50.00,Merchandise\n')
    check(f"s302 I4 with no time recorded, B2's rule stands: a first import moves nothing ({owed(nul)})", owed(nul) == 500.0)

    # ── the Debt page, dashboard and Before You Buy (static/js) ─────────────────────────────────────────────────
    app = ctx.app_src
    dash = (Path(ctx.BASE) / 'static' / 'js' / 'teaching' / 'dashboard.js').read_text(encoding='utf-8')
    base = ''.join(_fn(app, n) for n in ('fmt', 'fmtWhole', '_localISODate', '_cardBal', '_activeDebtCards', '_debtEnded'))   # item 119 R13
    got = _node(base + _fn(app, '_debtEliminatedAll') + """
      var S = {debtCards: [{id:1, beginBal:'10000', currentBal:'0', paidInFull:true},
                           {id:2, beginBal:'5000', currentBal:'2000'}]};
      console.log(JSON.stringify(_debtEliminatedAll()));""")
    check(f's302 D3 "% eliminated / $ paid" sums every debt, paid-off ones included (87% / $13,000: {got})',
          bool(got) and got['pct'] == 87 and abs(got['elim'] - 13000) < 0.01
          and app.count('= _debtEliminatedAll();') == 2)
    check('s302 D4 Debt Progress per-card payoff says it is at the minimum only',
          'Payoff at the minimum only:</span>' in app and '<span style="color:var(--slate-2)">Payoff:</span>' not in app)
    got = _node(base + _fn(app, '_freedMinimums') + """
      var y = String(new Date().getFullYear());
      var S = {debtCards: [{_dbId: 7, id: 7, minimum: '100', currentBal: '900', rate: '20', debtType: 'credit'}]};
      var _debtHistoryCache = {'7': [{month: y + '-03', min_payment: 150}, {month: y + '-01', min_payment: 297.23}]};
      function _calcMinPayment() { return 0; }
      console.log(JSON.stringify(_freedMinimums()));""")
    dr = _fn(app, '_dashRenderFreedMinimums')
    check(f'''s302 D5 freed minimums keep cents ($197.23: {got and got["freed"]}) and the footer reads "Started January"''',
          bool(got) and abs(got['freed'] - 197.23) < 0.001 and str(got.get('start')).startswith('January ')
          and 'Math.round(fm.freed)' not in dr and 'Started ${fm.start}' in dr
          and 'return f ? f.freed : null;' in app)
    trend = _node(base + _fn(app, '_debtCardTrendStats') + """
      function _debtInterestFromHistory() { return {total: 0, allReal: true, partlyEstimated: false}; }
      var _debtHistoryCache = {'3': [{month:'2026-10', balance:0, payment:0}, {month:'2026-09', balance:0, payment:0},
                                     {month:'2026-08', balance:0, payment:212.59}, {month:'2026-07', balance:400, payment:212.59}],
                               '4': [{month:'2026-10', balance:500, payment:100}, {month:'2026-09', balance:600, payment:100.18}]};
      var a = _debtCardTrendStats({_dbId: 3}), b = _debtCardTrendStats({_dbId: 4});
      console.log(JSON.stringify([a.trending, a.avgPayment, b.trending, b.monthlyRate, b.avgPayment,
                                  fmtWhole(1038), fmtWhole(19.65)]));""")
    check(f's302 D6 a paid-off card is "paid off", never "↓ −$0.00/mo avg"; a falling one still ↓ ({trend})',
          bool(trend) and trend[0] == 'paid' and trend[2] == 'down' and trend[3] == 100
          and app.count("stats.trending === 'paid' ? 'paid off'") == 1 and "stats.trending==='paid'?'paid off'" in app)
    check(f'''s302 D7 avg payment keeps real cents (212.59, 100.09); engine interest is whole dollars, no ".00" ({trend})''',
          bool(trend) and trend[1] == 212.59 and trend[4] == 100.09 and trend[5] == '$1,038' and trend[6] == '$20'
          and "fmtWhole(result.totalInterest) + ' interest'" in app and 'would save ${fmtWhole(intDiff)}' in app)
    got = _node(_fn(app, '_bybIsDebtPayment') + """
      var _byb = {}; var r = [];
      for (const t of ['subscription', 'other', 'vehicle', 'purchase']) { _byb.type = t; r.push(_bybIsDebtPayment()); }
      console.log(JSON.stringify(r));""")
    sb = _fn(app, '_bybSandboxCalc')
    check(f's302 D8 Before You Buy adds to DTI only a loan, lease or financed purchase, never a subscription ({got})',
          got == [False, False, True, True] and '(_bybIsDebtPayment() ? newPmt : 0)' in sb
          and '_byb.origDTI + (dtiCost / income * 100)' in app and '_byb.origDTI + (netCost / income * 100)' not in app)
    got = _node(base + _fn(app, '_daysUntilDueDay') + _fn(app, '_debtDueDateStatus') + """
      var d = new Date(); d.setDate(d.getDate() + 3); var day = d.getDate();
      function _debtPaidThisMonth() { return {paid: false}; }
      var S = {transactions: []};
      var z = _debtDueDateStatus({dueDay: day, currentBal: '0', beginBal: '900'});
      var o = _debtDueDateStatus({dueDay: day, currentBal: '50', beginBal: '900'});
      console.log(JSON.stringify([z, !!o]));""")
    check(f's302 D9 no "due" reminder for a debt at $0 - the Debt page and the dashboard ({got})',
          bool(got) and got[0] is None and got[1] is True
          and 'A.paymentsDue(_owedDebtCards()' in dash and 'return _activeDebtCards().filter(c => _cardBal(c) > 0.01);' in app
          and 'card.dueDay && _cardBal(card) > 0.01' in app)
    check('s302 D15 a linked account with rows but no balance column says how many rows were imported',
          "transaction${nTx !== 1 ? 's' : ''} imported, but the file had no balance column" in app)
