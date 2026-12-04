"""Item 119 Stage 0: the independent audit engine as a release gate - slice 4, debt payoff and interest (rules D-1.0,
gw 2.0/AUDIT_ENGINE_SPEC.md, approved 2026-11-19: R11 (a), R12 (a), R13 (a)).

Each fixture household (tests/households/debt.py, its answer worked out by the fixture's own loop) is put in a database
of its own and read by every place Groundwork builds its debt figures:

    P1  the engine's figures are the fixture's: which debts are in, the minimums, the month's debt amount, interest per
        day, DTI, the payoff months, interest and each debt's clearing month (or why there is no date)
    P2  the server's own (_consequence_inputs into the payoff engine, and _debt_month_plan - the check-in, Before You
        Buy, trips and the assistant) equals the engine
    P3  the Debt page's own (run in node: the cards it sends to /api/debt/simulate and the date that comes back, the
        minimums check, the month's debt amount, interest per day, DTI) equals the engine
    P4  R11 / R12 on the page: a date with a missing APR is a bound, "not before"; the date says it is from today's balance
    P5  the proof: each known bug, put back, makes this gate fail (D-1.0's list)
"""
import json
import subprocess
from datetime import date, datetime


def _extract(src, name, prefix='function '):
    s = src.index(prefix + name + '(')
    i = src.index('{', s)
    d = 0
    for p in range(i, len(src)):
        if src[p] == '{':
            d += 1
        elif src[p] == '}':
            d -= 1
            if d == 0:
                return src[s:p + 1]
    raise ValueError('unbalanced ' + name)


FUNCS = ('_cardBal', '_isBlank', '_numOrNull', '_monthsUntil', '_mortgageSplit', '_mortgageAmortMonthly',
         '_payoffPayment', '_nonPrincipalPart', '_activeDebtCards', '_simCards', '_simKey', '_simAsk', '_simulatePayoff',
         '_getMonthlyBudget', '_debtMonthPlan', 'calcDailyInterest', 'calcDTI', 'getCardData', '_payoffBelowMinimums',
         '_nwDebtOwed', '_acctBalanceKnown', '_debtUnknowns', '_debtBal', '_simMinimum', '_debtEnded')

HARNESS = r"""
global._rerenderAfterEngine = () => {};
global._gwErr = () => () => {};
global.esc = s => String(s);
global.g = () => null;
let sent = null;
global.API = { post: async (u, b) => { sent = b; return { result: null }; } };
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
global._localISODate = () => input.today;
const out = {};
(async () => {
  for (const h of input.households) {
    global.S = { debtCards: h.debtCards, accounts: h.accounts, monthlyBudget: h.plan, monthlyBudgetSaved: h.plan !== null,
                 debtMethod: h.strategy, incomes: h.incomes.map(a => ({ amount: a })), lifeStage: {} };
    _engineSims = {}; _engineSimsInFlight = {}; sent = null;
    _simulatePayoff(0);
    await Promise.resolve();
    const plan = _debtMonthPlan();
    out[h.name] = { sent, monthAmount: plan.amount, minimums: plan.minimums, perDay: calcDailyInterest(), dti: calcDTI(),
                    belowMin: _payoffBelowMinimums(), cardData: getCardData().map(c => c.name),
                    active: _activeDebtCards().filter(c => _debtBal(c) > 0.01).map(c => c.name) };
  }
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""


def _program(js):
    parts = ['let _engineSims = {};', 'let _engineSimsInFlight = {};']
    for n in FUNCS:
        try:
            parts.append(_extract(js, n))
        except ValueError:
            pass                                   # a helper the shipped code doesn't have (yet) - its callers say so
    return '\n'.join(parts) + HARNESS


def _node(program, payload):
    proc = None
    try:
        proc = subprocess.run(['node', '-e', program], input=json.dumps(payload), capture_output=True, text=True,
                              timeout=120)
        out = json.loads(proc.stdout.strip() or '{}')
        if not out:
            print(f'        s318 node: {proc.stderr[:800]}')
        return out
    except Exception as e:                        # noqa: BLE001
        print(f'        s318 node failed: {e} {proc.stderr[:800] if proc else ""}')
        return {}


class _Here:
    """server.db_session for one household's database: the routes read it, and nothing is closed under them."""
    def __init__(self, s):
        self.s = s

    def __call__(self):
        return self

    def __enter__(self):
        return self.s

    def __exit__(self, *a):
        return False


def _db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from core.database import Base
    eng = create_engine('sqlite://')
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)()


def _load(h):
    """The household into a database of its own: its debts in Debt page order, the plan, the strategy, the PSLF
    record, and a linked card's account with the bank's own balance (an OFX file, the account's view)."""
    from core.database import Account, AppSetting, DebtAccount, Transaction
    s = _db()
    pslf, ids = {}, {}
    for i, d in enumerate(h['debts']):
        acct_id = None
        if d['bank_owed'] is not None:
            a = Account(name=d['name'] + ' account', type='credit_card', is_active=True)
            s.add(a)
            s.flush()
            acct_id = a.id
            owed = round(d['bank_owed'], 2)
            for n, (amt, typ, rb) in enumerate([(owed + 100, 'debit', -(owed + 100)), (100, 'credit', -owed)]):
                s.add(Transaction(account_id=a.id, date=date(2026, 10, 1 + n * 10), type=typ, amount=amt,
                                  description=f'S318 {n}', running_balance=rb, source='qfx'))
        row = DebtAccount(name=d['name'], begin_balance=d['begin'], current_balance=d['balance'], interest_rate=d['apr'],
                          minimum_payment=d['minimum'], debt_type=d['type'], sort_order=i, is_active=True,
                          end_date=date.fromisoformat(d['end_date']) if d['end_date'] else None,
                          paid_off_at=datetime(2026, 1, 5) if d['paid_off'] else None, linked_account_id=acct_id)
        s.add(row)
        s.flush()
        # a figure never entered is NULL, as the app saves it (V6) - the columns' 0.0 defaults would fill it in
        from sqlalchemy import update
        nulls = {k: None for k, v in (('interest_rate', d['apr']), ('minimum_payment', d['minimum']),
                                      ('current_balance', d['balance'])) if v is None}
        if nulls:
            s.execute(update(DebtAccount).where(DebtAccount.id == row.id).values(**nulls))
            s.expire(row)
        ids[d['name']] = row.id
        if d['forgive'] is True:
            pslf[str(row.id)] = {'enabled': True, 'program': 'pslf'}
        elif isinstance(d['forgive'], dict):
            pslf[str(row.id)] = {'enabled': True, 'program': d['forgive']['program'], 'paymentsMade': d['forgive']['made']}
    if h['plan'] is not None:
        s.add(AppSetting(key='monthly_budget', value=str(h['plan'])))
    s.add(AppSetting(key='debt_method', value=h['strategy']))
    s.add(AppSetting(key='pslf_accounts_json', value=json.dumps(pslf)))
    s.commit()
    return s, ids


def _js_cards(h, ids, accounts):
    by = {a['name']: a for a in accounts}
    out = []
    for d in h['debts']:
        acct = by.get(d['name'] + ' account')
        out.append({'id': 1000 + ids[d['name']], '_dbId': ids[d['name']], 'name': d['name'], 'debtType': d['type'],
                    # numbers where the record has one, '' where it has none - as the page holds them
                    'currentBal': '' if d['balance'] is None else d['balance'], 'beginBal': d['begin'],
                    'rate': '' if d['apr'] is None else d['apr'],
                    'minimum': '' if d['minimum'] is None else d['minimum'],
                    'endDate': d['end_date'] or '', 'paidInFull': d['paid_off'],
                    'linkedAccountId': acct['id'] if acct else None})
    return out


def _engine_state(h):
    return dict(h)


def _evaluate(ctx, households, js, quiet=False, server_patch=None):
    """Every household through the engine, the server's own figures and the Debt page's; the failures."""
    import server
    from core import audit_engine as E
    from core.consequence import simulate_payoff
    check = ctx.check if not quiet else (lambda name, ok: ok)
    failures, payload, loaded = [], [], {}
    real = server.db_session
    try:
        for h in households:
            s, ids = _load(h)
            loaded[h['name']] = (s, ids)
            server.db_session = _Here(s)
            accounts = (ctx.c.get('/api/accounts/with-balances', headers=ctx.H).get_json() or {}).get('data') or []
            payload.append({'name': h['name'], 'debtCards': _js_cards(h, ids, accounts), 'accounts': accounts,
                            'plan': h['plan'], 'strategy': h['strategy'], 'incomes': h['incomes']})
        page = _node(_program(js), {'today': households[0]['today'], 'households': payload})
        for h in households:
            s, ids = loaded[h['name']]
            server.db_session = _Here(s)
            name, ex = h['name'], h['expect']
            e = E.debts(_engine_state(h))
            p = e.get('payoff') or {}
            fx = {'in': ex['in'], 'minimums': ex['minimums'], 'month_amount': ex['month_amount'],
                  'per_day': ex['per_day_c'] / 100, 'dti': ex['dti'], 'months': ex['months'],
                  'interest': ex['interest'], 'cleared': ex['cleared']}
            d1 = E.compare_debts(e, {'fixture': fx})['fixture']
            ok1 = not d1 and e.get('reason') == ex.get('reason') and e.get('gap') == ex.get('gap') \
                and e['bound'] == ex['bound'] and sorted(e['undated']) == sorted(ex['undated'])
            if not quiet:
                check(f"s318 P1 {name}: the engine's figures are the fixture's ({p.get('months')} months, "
                      f"${p.get('interest')} interest{', ' + e.get('reason') if e.get('reason') else ''}; {d1 or 'agree'})", ok1)
            # P2: the server's own
            cards, budget, strategy, undated = (server_patch or server._consequence_inputs)(s)
            today_key = h['today'][:7]
            r = simulate_payoff(cards, budget, strategy, today_key=today_key, start_month=today_key)
            mp = server._debt_month_plan(s)
            names = {c.name for c in cards if c.balance > 0.01}
            sv = {'in': sorted(names), 'month_amount': mp['amount'], 'minimums': mp['minimums'],
                  'months': (r or {}).get('months'),
                  'interest': (r or {}).get('total_interest'),
                  'cleared': {k: v['month'] for k, v in ((r or {}).get('cleared_at') or {}).items()} or None}
            if r is None:
                sv['cleared'] = None
            d2 = E.compare_debts(e, {'server': sv})['server']
            ok2 = ok1 and not d2 and sorted(undated) == sorted(e['undated'])
            check(f"s318 P2 {name}: the server's own figures (check-in, Before You Buy, trips, the assistant) are the "
                  f"engine's ({d2 or 'agree'})", ok2)
            # P3: the Debt page's own - the cards it sends, through the route, and its other figures
            pg = page.get(name) or {}
            sent = pg.get('sent')
            res = None
            if sent:
                res = ((ctx.c.post('/api/debt/simulate', json=sent, headers=getattr(ctx, 'HJ', ctx.H)).get_json() or {})
                       .get('data') or {}).get('result')
            gp = {'in': sorted(c['name'] for c in (sent or {}).get('cards', [])) if sent else [],
                  'month_amount': pg.get('monthAmount'), 'minimums': pg.get('minimums'), 'per_day': pg.get('perDay'),
                  'dti': None if pg.get('dti') is None else round(pg['dti'], 1),
                  'months': (res or {}).get('months'), 'interest': (res or {}).get('totalInterest'),
                  'cleared': {k: v['month'] for k, v in ((res or {}).get('clearedAt') or {}).items()} or None}
            if res is None:
                gp['cleared'] = None
            d3 = E.compare_debts(e, {'page': gp})['page']
            same_set = sorted(pg.get('active') or []) == sorted(e['in']) and sorted(pg.get('cardData') or []) == sorted(e['in'])
            below = bool(pg.get('belowMin')) == (e.get('reason') == 'below the minimums')
            ok3 = ok1 and not d3 and same_set and below
            check(f"s318 P3 {name}: the Debt page's own figures - the date it is sent back, the minimums check, the "
                  f"month's amount, interest per day, DTI - are the engine's ({d3 or 'agree'}"
                  f"{'' if same_set else '; debt sets differ: ' + str(pg.get('active')) + ' / ' + str(pg.get('cardData'))}"
                  f"{'' if below else '; the minimums check disagrees'})", ok3)
            if not (ok1 and ok2 and ok3):
                failures.append(name)
    finally:
        server.db_session = real
        for s, _ in loaded.values():
            s.close()
    return failures


JS_MUTATIONS = {
    'a debt past its end date left out of the page\'s figures (R13)':
        ("  return (c.debtType || 'credit') === 'lease' && !!c.endDate && String(c.endDate).slice(0, 7) < String(today).slice(0, 7);",
         "  return !!c.endDate && String(c.endDate) < String(today);"),
    'a real $0 minimum read as $25 on the page (R11)':
        ("  return _isBlank(c && c.minimum) && !(s && s.known) ? 25 : Math.max(0, _payoffPayment(c));",
         "  return Math.max(1, _payoffPayment(c) || 25);"),
    'escrow handed to other debts as extra (V3)':
        ("  budget = budget - (cards || []).reduce((s, c) => s + (c.non_principal || 0), 0);", "  budget = budget;"),
    'a $0.00 balance falling back to the beginning balance (the July field bug)':
        ("  if (cur !== null && cur !== undefined && cur !== '') {", "  if (cur) {"),
    'a linked debt at the Debt page balance, not the bank\'s (D2)':
        ("function _debtBal(c) { return Math.max(0, _nwDebtOwed(c).amount); }",
         "function _debtBal(c) { return Math.max(0, _cardBal(c)); }"),
}


def run(ctx):
    check = ctx.check
    js = ctx.app_src
    import server
    from core import consequence
    from tests.households import debt as D
    households = D.households(date.today())
    failures = _evaluate(ctx, households, js)

    # P4: R11 (a) and R12 (a) on the page
    check('s318 P4 R11: with a missing APR the debt-free date is a bound - "not before" - and says which APR to add',
          "not before ${" in js and '_payoffBound(' in js and "'s APR for the date" in js)
    check('s318 P4 R12: the date says it is from today\'s balance',
          "from your balance today; a payment still due this month brings it closer" in js)
    # walked in the app 2026-11-19: the Debt page's hero and the Dashboard's debt hero showed a plain date too
    check('s318 P4 R11 / R12 on the Debt page\'s "Your path to zero" and the Dashboard\'s debt-free line',
          "`Not before ${result.freeDate}`" in js and "Debt-free ${_dashBound.length ? 'not before' : 'by'}" in js
          and js.count('From your balance today; a payment still due this month brings it closer.') >= 3)
    check('s318 P4 R7: a Debt page row shows the bank\'s figure when it differs from the one typed',
          "title=\"Payoff and net worth use your bank's figure\"" in js)

    # ── P5: each known bug put back must fail the gate ──
    caught = {}
    for name, (old, new) in JS_MUTATIONS.items():
        caught[name] = old in js and bool(_evaluate(ctx, households, js.replace(old, new, 1), quiet=True))
    real_inputs = server._consequence_inputs
    real_plan = server._debt_month_plan
    real_prepare = consequence._prepare

    def paid_off_counted(s):                          # the server reading every active debt, paid off or not
        from core.database import DebtAccount
        q = s.query(DebtAccount)
        saved = {d.id: d.paid_off_at for d in q.all()}
        for d in q.all():
            d.paid_off_at = None
        try:
            return real_inputs(s)
        finally:
            for d in q.all():
                d.paid_off_at = saved[d.id]
    caught['a paid-off debt counted by the server'] = bool(_evaluate(ctx, households, js, quiet=True,
                                                                     server_patch=paid_off_counted))

    def no_saved_plan_is_1500(s):                     # panel I-01: the old default where no plan was saved
        cards, budget, strategy, undated = real_inputs(s)
        from core.database import AppSetting
        if not s.query(AppSetting).filter_by(key='monthly_budget').first():
            budget = 1500.0
        return cards, budget, strategy, undated
    caught['the 1,500 default plan where none was saved (panel I-01)'] = bool(
        _evaluate(ctx, households, js, quiet=True, server_patch=no_saved_plan_is_1500))

    def undated_amortises(s):                         # an undated forgiveness loan projected as an ordinary loan
        cards, budget, strategy, undated = real_inputs(s)
        for c in cards:
            if c.is_pslf and c.forgive_after_months is None:
                c.is_pslf = False
        return cards, budget, strategy, []
    caught['an undated forgiveness loan projected to amortise (the 18-year figure)'] = bool(
        _evaluate(ctx, households, js, quiet=True, server_patch=undated_amortises))

    def lease_paid_early(s):
        cards, budget, strategy, undated = real_inputs(s)
        for c in cards:
            c.is_lease = False
        return cards, budget, strategy, undated
    caught['a lease paid early'] = bool(_evaluate(ctx, households, js, quiet=True, server_patch=lease_paid_early))

    def avalanche_by_balance(s):
        cards, budget, strategy, undated = real_inputs(s)
        return cards, budget, 'snowball' if strategy == 'avalanche' else 'avalanche', undated
    caught['avalanche ordered by balance'] = bool(_evaluate(ctx, households, js, quiet=True,
                                                            server_patch=avalanche_by_balance))

    def zero_min_is_25(cards):
        out = real_prepare(cards)
        for c, raw in zip(out, [c for c in cards if max(0.0, float(c.balance or 0)) > 0]):
            if not raw.minimum:
                c.minimum = 25.0
        return out
    consequence._prepare = zero_min_is_25
    try:
        caught['a real $0 minimum read as $25 by the engine (R11)'] = bool(_evaluate(ctx, households, js, quiet=True))
    finally:
        consequence._prepare = real_prepare

    def past_end_dropped(s):                          # R13 put back on the server's month amount
        from core.database import DebtAccount
        today = date.today()
        saved = {}
        for d in s.query(DebtAccount).all():
            if d.end_date and d.end_date < today and d.debt_type != 'lease':
                saved[d.id] = d.paid_off_at
                d.paid_off_at = datetime(2026, 1, 1)
        try:
            return real_plan(s)
        finally:
            for d in s.query(DebtAccount).all():
                if d.id in saved:
                    d.paid_off_at = saved[d.id]
    server._debt_month_plan = past_end_dropped
    try:
        caught['a debt past its end date left out of the month\'s debt amount (R13)'] = bool(
            _evaluate(ctx, households, js, quiet=True))
    finally:
        server._debt_month_plan = real_plan

    missed = [k for k, v in caught.items() if not v]
    check(f's318 P5 every known debt bug put back fails the gate ({len(caught) - len(missed)} of {len(caught)} '
          f'caught; missed: {missed or "none"})', not missed and not failures)
