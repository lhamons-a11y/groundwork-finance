"""Post-release QA (2026-11-11), group D: the Debt page's client math, the Ledger header, the debt history route.

    D1  a debt at $0.00 stays at $0.00 on reload: addCard falls back to the begin balance only when there is no
        current balance at all (`currentBal||beginBal` sent a paid-off Discover back to $4,000)
    D2  a debt whose payment never clears it says "Never, at this payment", not "next month" - both when the payment
        is under the interest and when it only just beats it and the 360-month run ends with balance left; such a
        debt stays out of the Payoff Analysis interest sums and its +$50/+$100 scenarios
    D3  the engine's horizon is 600 months: a standard 30-year mortgage ($300,000, 6.5%, $1,896.20) clears instead of
        being "never paid off" over $4.50 of rounding; a balance that only grows is still None
    D4  interest paid is counted row by row (the statement's figure, the estimate otherwise) and says "partly
        estimated" unless every row is real; a revolving card's month with new charges gets no estimate
    D5  the Payoff Analysis "Remaining interest" is the plan's own figure (the Debt page headline)
    D6  DTI leaves out the minimum of a debt already at $0
    D7  /api/debt/history: a bad number or month is a 400 (was a 500, or garbage saved), an unknown debt is skipped,
        and `saved` counts only rows written
    D8  "Net paid" is measured from the debt's begin balance, not the first statement on file
    D9  the Ledger header with no account selected drops only the payment side of a card payment, not a refund on the
        card; its count is the rows shown
    D10 the Annual Summary's top spending leaves out a category that nets below zero
    D11 the Ledger's description column keeps a minimum width, and below 1400px the side columns give way
"""
import json
import re
import shutil
import subprocess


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


def run(ctx):
    check, c, HJ, app, html = ctx.check, ctx.c, ctx.HJ, ctx.app_src, ctx.html_src

    # ── D1 ────────────────────────────────────────────────────────────────────────────────────────────────────────
    add = _fn(app, 'addCard')
    m = re.search(r'currentBal:(.*?),\s*dueDay', add, re.S)
    expr = m.group(1) if m else ''
    got = _node('const f=(currentBal,beginBal)=>(' + expr + ');'
                'console.log(JSON.stringify([f(0,4000),f("0",4000),f(null,4000),f(undefined,4000),f("",4000),f(1250,4000)]))') if expr else None
    check('s298 D1 a $0.00 debt keeps $0.00; only a missing balance falls back to the begin balance',
          got == [0, '0', 4000, 4000, 4000, 1250])

    # ── D2 ────────────────────────────────────────────────────────────────────────────────────────────────────────
    fns = ''.join(_fn(app, n) for n in ('_projectPayoff', '_payoffNever', '_payoffSnapsLabel', '_payoffDateLabel'))
    got = _node(fns + """
      const under = _projectPayoff(10000, 24, 150);          // interest $200 > $150
      // beats interest by a tenth of a cent: past the 600-month cap with balance left (QA 2026-11-12: the cap was 360,
      // and $200.10 - which clears in month 384 - was the example; at 600 it rightly reads as a date)
      const barely = _projectPayoff(10000, 24, 200.001);
      const fine = _projectPayoff(1000, 12, 100);
      console.log(JSON.stringify([_payoffSnapsLabel(under), _payoffSnapsLabel(barely), _payoffNever(barely),
                                  _payoffNever(fine), _payoffSnapsLabel(fine) === _payoffDateLabel(fine.length)]));
    """) if '_payoffSnapsLabel' in fns else None
    check('s298 D2 a payment under the interest reads "Never, at this payment", not next month',
          bool(got) and got[0] == 'Never, at this payment')
    check('s298 D2 a payment that only just beats interest and hits the 600-month cap with balance left is "never" too',
          bool(got) and got[1] == 'Never, at this payment' and got[2] is True)
    check('s298 D2 a debt that clears keeps its date', bool(got) and got[3] is False and got[4] is True)
    check('s298 D2 the Payoff Analysis leaves never-clearing debts out of interest sums and scenarios',
          'const totalInt    = never ? 0' in app and '_payoffNever(base)' in app
          and app.count('_payoffSnapsLabel(snaps)') >= 2)

    # ── D3 ────────────────────────────────────────────────────────────────────────────────────────────────────────
    from core.consequence import Card, MAX_MONTHS, simulate_payoff
    mort = simulate_payoff([Card(balance=300000, rate=6.5, minimum=1896.20, name='M')], 1896.20)
    check('s298 D3 a standard 30-year mortgage clears (months ~360), not "never paid off"',
          MAX_MONTHS == 600 and mort is not None and 359 <= mort['months'] <= 361)
    check('s298 D3 a balance that only grows is still None',
          simulate_payoff([Card(balance=10000, rate=24, minimum=150, name='G')], 150) is None)

    # ── D4 / D8 ───────────────────────────────────────────────────────────────────────────────────────────────────
    fns = _fn(app, '_debtInterestFromHistory') + _fn(app, '_debtCardTrendStats')
    got = _node(fns + """
      // newest first, as the cache holds it; only the last two statements carry interest_charged
      const _debtHistoryCache = { '7': [
        { month:'2026-04', balance:3700, payment:200, interest_charged:55 },
        { month:'2026-03', balance:3845, payment:200, interest_charged:60 },
        { month:'2026-02', balance:3985, payment:200 },
        { month:'2026-01', balance:4120, payment:200 },
      ], '8': [
        { month:'2026-03', balance:2500, payment:100 },      // card spent on: balance rose
        { month:'2026-02', balance:2000, payment:100 },
      ] };
      const st = _debtCardTrendStats({ _dbId: 7, beginBal: '4500', debtType: 'credit' });
      const st2 = _debtCardTrendStats({ _dbId: 8, beginBal: '', debtType: 'credit' });
      console.log(JSON.stringify([st.totalInterest, st.hasRealInterest, st.partlyEstimated, st.netReduction,
                                  st.trending, st2.totalInterest]));
    """) if '_debtInterestFromHistory' in fns else None
    # real 55 + 60, estimated (200 - (4120-3985)) = 65 for Feb; Jan has no prior statement
    check('s298 D4 the estimate fills the rows without a real figure (55 + 60 + 65 = 180)',
          bool(got) and abs(got[0] - 180) < 0.01)
    check('s298 D4 a mix of real and estimated is "partly estimated", never called real',
          bool(got) and got[1] is False and got[2] is True)
    check("s298 D4 a revolving card's month with new charges is not counted as interest",
          bool(got) and got[5] == 0)
    check('s298 D8 net paid is from the begin balance ($4,500 - $3,700 = $800), the trend from the history',
          bool(got) and abs(got[3] - 800) < 0.01 and got[4] == 'down')
    check('s298 D4 the Debt Progress report says "partly estimated"', "'partly estimated'" in app)

    # ── D5 ────────────────────────────────────────────────────────────────────────────────────────────────────────
    check("s298 D5 the Payoff Analysis remaining interest is the plan's totalInterest",
          re.search(r'const totalRemInt\s*=\s*plan && Number\.isFinite\(plan\.totalInterest\) \? plan\.totalInterest', app)
          is not None)

    # ── D6 ────────────────────────────────────────────────────────────────────────────────────────────────────────
    fns = ''.join(_fn(app, n) for n in ('calcDTI', '_cardBal', '_debtBal', '_debtEnded', '_nwDebtOwed', '_acctBalanceKnown'))   # item 119 D1 / D2
    got = _node(fns + """
      const _localISODate = () => '2026-11-11';
      const S = { incomes: [{ amount: 5000 }], debtCards: [
        { currentBal: 0, beginBal: 4000, minimum: 120 },
        { currentBal: 2000, beginBal: 3000, minimum: 80 } ] };
      console.log(JSON.stringify(calcDTI()));
    """)
    check('s298 D6 DTI counts only the minimum of a debt still owing (80 / 5000 = 1.6%)',
          got is not None and abs(got - 1.6) < 1e-9)

    # ── D7 ────────────────────────────────────────────────────────────────────────────────────────────────────────
    from core.database import DebtAccount, DebtBalanceHistory, db_session
    with db_session() as s:
        d = DebtAccount(name='S298 Card', current_balance=1000.0, begin_balance=1500.0, interest_rate=20.0,
                        minimum_payment=40.0, is_active=False)
        s.add(d)
        s.commit()
        did = d.id
    post = lambda b: c.post('/api/debt/history', headers=HJ, data=json.dumps(b))
    snap = lambda **k: {'debt_id': did, 'balance': 900, 'payment': 100, 'min_payment': 40, **k}
    r_abc = post({'month': '2026-10', 'snapshots': [snap(debt_id='abc')]})
    r_num = post({'month': '2026-10', 'snapshots': [snap(balance='1,234.50')]})
    r_mon = post({'month': 'October', 'snapshots': [snap()]})
    r_mon2 = post({'month': '2026-13', 'snapshots': [snap()]})
    check('s298 D7 a non-numeric debt id, a "1,234.50" balance or a garbage month is a 400, not a 500',
          [r.status_code for r in (r_abc, r_num, r_mon, r_mon2)] == [400, 400, 400, 400])
    r_mix = post({'month': '2026-10', 'snapshots': [snap(), snap(debt_id=987654)]})
    saved = ((r_mix.get_json() or {}).get('data') or {}).get('saved') if r_mix.status_code == 200 else None
    with db_session() as s:
        ghost = s.query(DebtBalanceHistory).filter_by(debt_id=987654).count()
        mine = s.query(DebtBalanceHistory).filter_by(debt_id=did, month='2026-10').count()
        bad = s.query(DebtBalanceHistory).filter_by(debt_id=did).filter(DebtBalanceHistory.month != '2026-10').count()
        s.query(DebtBalanceHistory).filter_by(debt_id=did).delete()
        s.query(DebtAccount).filter_by(id=did).delete()
        s.commit()
    check('s298 D7 an unknown debt is skipped and `saved` counts only the row written',
          saved == 1 and ghost == 0 and mine == 1 and bad == 0)

    # ── D9 ────────────────────────────────────────────────────────────────────────────────────────────────────────
    led = _fn(app, 'updateLedgerStats')
    cut = led.find('  _renderLedgerMonthSwitcher();')   # the figures only; the switchers and filter shims need the page
    fns = (led[:cut] + '}\n' if cut > 0 else led) + _fn(app, '_kind')
    got = _node(fns + """
      const els = { 'lhs-net': {}, ledgerSub: {}, ledgerAccountFilter: { value: '' } };
      const text = {};
      const g = id => els[id] || null;
      const setText = (id, v) => { text[id] = v; };
      const fmt = n => n.toFixed(2);
      const _ledgerHasActiveFilter = () => false;
      const _ledgerMonthLabel = () => 'M';
      let _ledgerMonthKey = '2026-11';
      const rows = [
        { type: 'debit',  amount: 500,    account: 'Checking', kind: 'debt_payment', cleared: true },
        { type: 'credit', amount: 500,    account: 'Visa',     kind: 'debt_payment', cleared: true },
        { type: 'credit', amount: 899.99, account: 'Visa',     kind: 'refund',       cleared: true },
        { type: 'credit', amount: 3000,   account: 'Checking', kind: 'income',       cleared: true },
      ];
      const _ledgerFilteredTxns = () => rows;
      const S = { debtCards: [{ name: 'Visa' }] };
      updateLedgerStats();
      console.log(JSON.stringify([text['lhs-in'], els.ledgerSub.textContent]));
    """) if 'updateLedgerStats' in fns else None
    check('s298 D9 a refund on a card counts as money in; the card side of a payment does not',
          bool(got) and got[0] == '+3899.99')
    check('s298 D9 the header counts the rows the Ledger shows', bool(got) and got[1] == 'M · 4 transactions')

    # ── D10 ───────────────────────────────────────────────────────────────────────────────────────────────────────
    check('s298 D10 the Annual Summary top spending leaves out categories that net below zero',
          'const topCats = Object.entries(catTotals).filter(([,v])=>v>0)' in app)

    # ── D11 ───────────────────────────────────────────────────────────────────────────────────────────────────────
    check('s298 D11 the Ledger description column keeps a minimum and narrower columns apply below 1400px',
          '--c-desc:minmax(160px,1fr)' in html
          and re.search(r'@media \(max-width: 1400px\) \{\s*\.ledger\{[^}]*--c-desc:minmax\(132px,1fr\)', html) is not None)
