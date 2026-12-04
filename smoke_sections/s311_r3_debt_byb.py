"""QA round 3 (2026-11-13), group Z: debt balances, Before You Buy, trips, onboarding.

    Z1  a debt typed at its statement balance dates from that statement: Discover $3,410.02 typed Nov 13 = the Oct 25
        statement, so a no-balance CSV's Nov 2 / Nov 6 rows move it to $2,955.02 - and the next import still counts
        from the statement; a typed balance that matches no statement keeps item 4's rule
    Z2  Before You Buy forgets "Replacing an existing vehicle?" when the type leaves vehicle (a gym subscription read
        the car's freed minimum: DTI 3.8% and "13 months sooner"), and only a vehicle reads the replacement
    Z3  "What if you waited?" simulates the real wait - the same budget, the cost from the month after the card clears
        - never budget + the freed minimum, which counted it twice
    Z4  step 1's What's Left takes the sinking funds' monthlyContrib (f.monthly does not exist), as step 3 does
    Z5  "Loan itself: paid off in ~N months" is the Term entered, never a fixed 60
    Z6  onboarding debts have a kind (card / student loan / car loan / mortgage / other loan / BNPL), inferred from the
        name; a student loan is saved as a loan, not a credit card
    Z7  the import's income uses the detected pay schedule: biweekly $2,300 is $4,983.33 a month (26 / 12), not a
        calendar average over a 3-paycheck month; the cadence is returned (payFrequency)
    Z8  a trip's GSA meals count 75% on the first and last day (2 people, 5 days at $86: $774, not $860)
    Z9  onboarding's yearly income goes through fmt() ("$81,127.80", not "$81,127.8"); a recurring item's toast says
        the day saved (28), not the 31 typed
"""
import io
import json
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta


def _fn(src, name):
    m = re.search(r'\n(?:async )?function ' + name + r'\(.*?\n\}\n', src, re.S)
    return m.group(0) if m else ''


def _const(src, name):
    m = re.search(r'\nconst ' + name + r' = .*?;\n', src, re.S)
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
    """The checks, then the debts they made set aside (s302's reason: a later section's payoff engine reads them)."""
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
    check, c, H, HJ, app = ctx.check, ctx.c, ctx.H, ctx.HJ, ctx.app_src
    from core.database import DebtAccount, DebtBalanceHistory, db_session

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

    hdr = 'Trans. Date,Post Date,Description,Amount,Category\n'

    # ── Z1 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    disc, daid = card('S311 Discover', 3410.02)
    with db_session() as s:
        s.get(DebtAccount, disc).current_balance_set_at = datetime(2026, 11, 13, 9, 0)   # typed Nov 13
        s.add(DebtBalanceHistory(debt_id=disc, month='2026-10', balance=3410.02, payment=150.0, min_payment=122.85,
                                 apr=22.99, statement_period_end='2026-10-25'))
        s.commit()
    imp(daid, 'disc_nov.csv', hdr + '11/02/2026,11/02/2026,SHELL OIL,45.00,Gasoline\n'
        '11/06/2026,11/06/2026,INTERNET PAYMENT - THANK YOU,-500.00,Payments and Credits\n')
    check(f's311 Z1 a balance typed Nov 13 from the Oct 25 statement takes the Nov 2 / Nov 6 rows '
          f'(3,410.02 + 45 - 500 = 2,955.02: {owed(disc)})', owed(disc) == 2955.02)
    imp(daid, 'disc_nov2.csv', hdr + '11/09/2026,11/09/2026,KROGER,20.00,Supermarkets\n')
    check(f's311 Z1 and the next import still counts from the statement (2,955.02 + 20 = {owed(disc)})',
          owed(disc) == 2975.02)
    oth, oaid = card('S311 Typed Fresh', 800.0)
    with db_session() as s:
        s.get(DebtAccount, oth).current_balance_set_at = datetime(2026, 11, 13, 9, 0)
        s.add(DebtBalanceHistory(debt_id=oth, month='2026-10', balance=950.0, payment=50.0, min_payment=40.0,
                                 apr=20.0, statement_period_end='2026-10-25'))
        s.commit()
    imp(oaid, 'oth.csv', hdr + '11/02/2026,11/02/2026,SHELL OIL,45.00,Gasoline\n')
    check(f's311 Z1 a typed balance no statement matches keeps item 4: rows before it are in it ({owed(oth)})',
          owed(oth) == 800.0)

    # ── Z2 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    js = (_fn(app, '_bybSelectType') + """
const sel = {value: '7'};
const els = {bybReplaceCard: sel};
function g(id) { return els[id] || null; }
const document = {querySelectorAll: () => []};
let _byb = {type: 'vehicle', replaceCardId: 7};
function _bybLiveUpdate() {} function _bybRefreshCommitGate() {}
_bybSelectType('subscription', {classList: {add() {}}});
console.log(JSON.stringify({id: _byb.replaceCardId, v: sel.value}));""")
    out = _node(js)
    check(f"s311 Z2 switching Before You Buy to a subscription forgets the vehicle it replaced ({out})",
          out == {'id': None, 'v': ''})
    live = _fn(app, '_bybLiveUpdate')
    check("s311 Z2 only a vehicle reads the replacement select in the live preview",
          "_byb.type === 'vehicle') ? parseInt(replSel.value)" in live)

    # ── Z3 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    from core.consequence import MAX_MONTHS, Card, simulate_payoff
    from core.solution import solve_monthly_cost
    cards = [Card(balance=2955.02, rate=22.99, minimum=122.85, name='Discover It'),
             Card(balance=6325.21, rate=24.24, minimum=194.28, name='WF Reflect BT')]
    base = simulate_payoff(cards, 1050)
    res = solve_monthly_cost(cards, 1050, 350)
    t = next((p for p in res['paths'] if p['kind'] == 'timing'), None)
    real = None
    if t:
        w = simulate_payoff(cards, 1050, extra_schedule=[0.0] * t['available_in_months'] + [-350.0] * MAX_MONTHS)
        real = w['months'] - base['months']
    check(f"s311 Z3 waiting for a card prices the real wait: cost from the month after it clears, same budget "
          f"({t and t['cost_months']} vs simulated {real}; budget + freed minimum read 3)",
          t is not None and t['cost_months'] == real == 1)

    # ── Z4 / Z5 ─────────────────────────────────────────────────────────────────────────────────────────────────
    js = (_fn(app, '_bybCurrentWhatsLeft') + _fn(app, '_rowMonth') + """
const S = {incomes: [{amount: 5000}], expenses: [{amount: 2000}]};
const _sinkingFunds = [{monthlyContrib: 150}];
function _activeDebtCards() { return [{minimum: 300}]; }
function _debtMonthPlan() { return {amount: 300}; }   // item 119 R14: the month's debt amount
function _incomeShortfall() { return 0; }
console.log(JSON.stringify(_bybCurrentWhatsLeft()));""")
    out = _node(js)
    check(f"s311 Z4 step 1's What's Left takes the sinking funds out (5,000 - 2,000 - 300 - 150 = {out})", out == 2550)
    check('s311 Z5 the loan payoff note reads the Term field, never a fixed 60',
          'const term = 60;' not in app and 'const term = _bybFinancing().term;' in app)

    # ── Z6 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    js = (_const(app, '_OB_DEBT_KINDS') + _fn(app, '_obDebtKindFromName') + _fn(app, '_obDebtType') + """
const els = {};
function g(id) { return els[id] || null; }
const names = ['Navient Student Loan', 'Toyota Auto Loan', 'Rocket Mortgage', 'Chase Sapphire', 'Affirm', 'Upstart'];
const kinds = names.map(_obDebtKindFromName);
els['obk-1'] = {value: 'student'}; els['obk-2'] = {value: 'card'}; els['obk-3'] = {value: 'mortgage'};
console.log(JSON.stringify({kinds, types: [_obDebtType(1), _obDebtType(2), _obDebtType(3)]}));""")
    out = _node(js)
    check(f's311 Z6 onboarding infers each debt kind from its name and maps it to the Debt page type ({out})',
          out == {'kinds': ['student', 'car', 'mortgage', 'card', 'bnpl', 'loan'],
                  'types': ['loan', 'credit', 'mortgage']})
    step = app[app.find('if (step===3) {'):app.find('if (step===4) {')]
    check("s311 Z6 the onboarding step saves the row's kind, not 'credit' for every debt",
          'const debtType = _obDebtType(rowId);' in step and "debtType:'credit'" not in step)

    # ── Z7 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    today = date.today()
    start = date(today.year, today.month, 1) - timedelta(days=200)
    pays, d = [], start
    while d < today:
        pays.append({'date': d.isoformat(), 'type': 'credit', 'amount': 2300.0, 'category': 'Paycheck / Salary',
                     'description': 'ACME CORP PAYROLL'})
        d += timedelta(days=14)
    js = ("const _DESC_NOISE_PREFIX = /^\\s*(withdrawal|deposit|purchase|payment)\\s+/i;\n"
          + _fn(app, '_normalizeDesc') + _fn(app, '_groupByMonth') + _fn(app, '_lastNMonths')
          + _const(app, '_PAY_PER_YEAR') + _fn(app, '_detectPaySchedules') + _fn(app, '_calcIncomeIntelligence')
          + f"\nconst S = {{transactions: {json.dumps(pays)}, incomes: []}};\n"
          + "const r = _calcIncomeIntelligence(); console.log(JSON.stringify({avg3: r.avg3, avg6: r.avg6, f: r.payFrequency}));")
    out = _node(js)
    check(f's311 Z7 biweekly $2,300 reads $4,983.33 a month over 3 or 6 months (per check x 26 / 12), and says biweekly ({out})',
          out == {'avg3': 4983.33, 'avg6': 4983.33, 'f': 'biweekly'})

    # ── Z8 / Z9 ─────────────────────────────────────────────────────────────────────────────────────────────────
    check("s311 Z8 GSA meals: 75% on the first and last day (days - 2 + 1.5 when the rate is GSA's)",
          '((gsaMeals && days >= 2) ? (days - 2 + 1.5) : days)' in app and 'gsaMeals = true;' in app)
    ob1 = _fn(app, 'obUpdateStep1')
    check('s311 Z9 onboarding yearly income goes through fmt(), not toLocaleString',
          'fmt(total*12)' in ob1 and 'toLocaleString' not in ob1)
    add = _fn(app, 'showAddRecurring')
    check('s311 Z9 a recurring item saved on day 28 says day 28 (typed 31)',
          'const day      = Math.max(1, Math.min(28, typedDay));' in add and 'dayOfMonth: day,' in add)
