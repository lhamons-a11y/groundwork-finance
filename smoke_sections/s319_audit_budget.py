"""Item 119: the independent audit engine as a release gate - slice 5, budgets and Before You Buy (rules E-1.0,
gw 2.0/AUDIT_ENGINE_SPEC.md, approved 2026-11-19: R14 (a), R15 (a), R16 (a)).

Each fixture household (tests/households/budget.py, its answer worked out by the fixture) in a database of its own:

    B1  the engine's what's left - the Budget page's, Before You Buy's before and with the purchase - is the fixture's
    B2  the server's own: the income check (R16), the purchase impact the assistant and the offers use, and the
        check-in's interest (paid-off debts out)
    B3  the page's own, run in node: the Budget page's What's Left, Before You Buy step 1 and the sandbox, its DTI,
        and what it names (R15 estimates, R16 income)
    B4  financing (E7): a loan's payment and total to the cent
    B5  the proof: each known bug put back fails the gate
"""
import json
import subprocess
from datetime import date, datetime

from smoke_sections.s318_audit_debt import _Here, _db, _extract


FUNCS = ('_debtEnded', '_debtBal', '_nwDebtOwed', '_acctBalanceKnown', '_cardBal', '_isBlank', '_debtMonthPlan',
         '_debtInMinimums', '_incomeShortfall', '_incomeDriftNote', '_estimateRowsNote', '_rowMonth',
         '_bybCurrentWhatsLeft', '_bybSandboxCalc', '_getMonthlyBudget', '_activeDebtCards', '_budgetUpdateWhatsLeft')

HARNESS = r"""
global.fmt = n => String(Math.round(Number(n) * 100) / 100);
global.esc = s => String(s);
global._bybEnginePayoff = () => null;
global._budgetProjection = () => null;
global._planName = () => 'avalanche';
global._figSet = () => {}; global.gwFig = (k, v) => v; global.helpIcon = () => '';
const els = {};
const PAGE_IDS = /^(wl-|wlIncomeDrift|budgetWhatsLeftCard|bybScore)/;
global.g = id => !PAGE_IDS.test(id) ? null : (els[id] = els[id] || { id, textContent: '', innerHTML: '', style: {}, dataset: {}, querySelector: () => null, closest: () => null, appendChild: () => {}, parentNode: null });
global.setText = (id, v) => { const e = g(id); if (e) e.textContent = v; };
global.document = { createElement: () => ({ style: {} }) };
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
global._localISODate = () => input.today;
const out = {};
for (const h of input.households) {
  for (const k in els) delete els[k];
  global.S = { debtCards: h.debtCards, accounts: [], monthlyBudget: h.plan, monthlyBudgetSaved: h.plan !== null,
               incomes: h.incomes, expenses: h.expenses };
  _sinkingFunds = h.goals;
  _incomeCheck = h.incomeCheck;
  global._bybIsDebtPayment = () => !!h.isDebt;
  _byb = { replaceCardId: h.replaceId, monthly: h.monthly,
           sandboxIncomes: h.incomes.map(i => ({ ...i, _sandboxAmt: i.amount })),
           sandboxExpenses: h.expenses.map(e => ({ ...e, _sandboxAmt: e.amount })) };
  _budgetUpdateWhatsLeft();
  const sb = _bybSandboxCalc();
  out[h.name] = { budget: parseFloat(els['wl-left'].textContent), before: _bybCurrentWhatsLeft(), with: sb.whatsLeft,
                  dti: Math.round(sb.dti * 10) / 10, est: _estimateRowsNote(), drift: _incomeDriftNote(),
                  driftShown: (els['wlIncomeDrift'] || {}).textContent || '' };
}
console.log(JSON.stringify(out));
"""


def _program(js):
    parts = ['let _sinkingFunds = [];', 'let _incomeCheck = null;', 'let _byb = {};']
    for n in FUNCS:
        try:
            parts.append(_extract(js, n))
        except ValueError:
            pass
    return '\n'.join(parts) + HARNESS


_STUBS = []          # page helpers that only draw (a sentence, a tag): stubbed as found, so the figures run for real


def _node(program, payload):
    import re
    proc = None
    try:
        for _ in range(25):
            stubs = ''.join(f'global.{n} = () => "";' for n in _STUBS)
            proc = subprocess.run(['node', '-e', stubs + program], input=json.dumps(payload), capture_output=True,
                                  text=True, timeout=120)
            miss = re.search(r'ReferenceError: (\w+) is not defined', proc.stderr or '')
            if not miss or miss.group(1) in _STUBS or miss.group(1) in FUNCS:
                break
            _STUBS.append(miss.group(1))
        out = json.loads(proc.stdout.strip() or '{}')
        if not out:
            print(f'        s319 node: {proc.stderr[:800]}')
        return out
    except Exception as e:                        # noqa: BLE001
        print(f'        s319 node failed: {e} {proc.stderr[:800] if proc else ""}')
        return {}


def _load(h, today):
    from sqlalchemy import update
    from core.database import AppSetting, BudgetItem, Category, DebtAccount, SinkingFund, Transaction, Account
    s = _db()
    ids = {}
    for i, a in enumerate(h['incomes']):
        s.add(BudgetItem(name=f'Income {i + 1}', amount=a, type='income', is_active=True))
    for e in h['expenses']:
        s.add(BudgetItem(name=e['name'], amount=e['amount'], type='expense', is_active=True))
    for i, g in enumerate(h['goals']):
        s.add(SinkingFund(name=f'Goal {i + 1}', target_amount=10000, current_amount=0, monthly_contribution=g,
                          is_active=True))
    for i, d in enumerate(h['debts']):
        row = DebtAccount(name=d['name'], begin_balance=d['begin'], current_balance=d['balance'],
                          interest_rate=d['apr'], minimum_payment=d['minimum'], debt_type=d['type'], sort_order=i,
                          is_active=True, end_date=date.fromisoformat(d['end_date']) if d['end_date'] else None,
                          paid_off_at=datetime(2026, 1, 5) if d['paid_off'] else None)
        s.add(row)
        s.flush()
        ids[d['name']] = row.id
    if h['ledger_income']:
        inc = Category(name='Paycheck', type='income')
        acct = Account(name='Checking', type='checking', is_active=True)
        s.add_all([inc, acct])
        s.flush()
        y, m = today.year, today.month
        months = []
        for _ in range(3):
            m -= 1
            if m == 0:
                y, m = y - 1, 12
            months.append((y, m))
        for (y, m), amt in zip(reversed(months), h['ledger_income']):
            s.add(Transaction(account_id=acct.id, date=date(y, m, 15), type='credit', amount=amt, description='PAYROLL',
                              merchant='PAYROLL', category_id=inc.id))
    if h['plan'] is not None:
        s.add(AppSetting(key='monthly_budget', value=str(h['plan'])))
    s.commit()
    return s, ids


def _evaluate(ctx, households, js, quiet=False, patch=None):
    import server
    from core import audit_engine as E
    from core import checkin as ck
    check = ctx.check if not quiet else (lambda name, ok: ok)
    today = date.today()
    failures, payload, loaded = [], [], {}
    real = server.db_session
    try:
        for h in households:
            s, ids = _load(h, today)
            loaded[h['name']] = (s, ids)
            server.db_session = _Here(s)
            check_in = (patch or {}).get('income_check', server._income_check)(s, today)
            p = h['purchase']
            payload.append({'name': h['name'], 'plan': h['plan'], 'incomes': [{'amount': a} for a in h['incomes']],
                            'expenses': [dict(e) for e in h['expenses']],
                            'goals': [{'monthlyContrib': g} for g in h['goals']], 'incomeCheck': check_in,
                            'monthly': p.get('monthly') or 0, 'isDebt': bool(p.get('is_debt')),
                            'replaceId': (1000 + ids[p['replaces']]) if p.get('replaces') else None,
                            'debtCards': [{'id': 1000 + ids[d['name']], '_dbId': ids[d['name']], 'name': d['name'],
                                           'debtType': d['type'], 'currentBal': d['balance'], 'beginBal': d['begin'],
                                           'rate': d['apr'], 'minimum': d['minimum'], 'endDate': d['end_date'] or '',
                                           'paidInFull': d['paid_off'], 'linkedAccountId': None} for d in h['debts']]})
        page = _node(_program(js), {'today': today.isoformat(), 'households': payload})
        for h in households:
            s, ids = loaded[h['name']]
            server.db_session = _Here(s)
            name, x = h['name'], h['expect']
            e = E.left_each_month(h)
            ok1 = (abs(e['budget_left'] * 100 - x['budget_left_c']) < 0.5 and abs(e['byb_before'] * 100 - x['byb_before_c']) < 0.5
                   and abs(e['byb_with'] * 100 - x['byb_with_c']) < 0.5 and e['short'] == x['short']
                   and e['estimates'] == x['estimates'])
            if not quiet:
                check(f"s319 B1 {name}: the engine's what's left is the fixture's (Budget {e['budget_left']}, "
                      f"Before You Buy {e['byb_before']} -> {e['byb_with']} with it)", ok1)
            # B2: the server's own
            ic = (patch or {}).get('income_check', server._income_check)(s, today)
            p = h['purchase']
            impact = server._byb_impact(s, monthly=p.get('monthly') or 0)
            facts = (patch or {}).get('facts', ck.facts)(s, today, debt_balance=lambda d: server._debt_balance(s, d))
            week = (facts.get('interest') or {}).get('week')
            diffs = []
            if ic['short'] != e['short'] or abs(ic['used'] - e['income_used']) > 0.005:
                diffs.append(f"income check {ic['used']} short={ic['short']}")
            comparable = not p.get('replaces') and not e['estimates']        # the impact prices saved rows, no swap
            if comparable and (abs(impact['left_now'] - e['byb_before']) > 0.005
                               or abs((impact['left_with'] or impact['left_now']) - e['byb_with']) > 0.005):
                diffs.append(f"impact {impact['left_now']} -> {impact['left_with']}")
            if week is None or abs(week - round(e['per_day'] * 7, 2)) > 0.05:
                diffs.append(f"check-in interest {week} vs {round(e['per_day'] * 7, 2)}")
            check(f"s319 B2 {name}: the server's own - income check, purchase impact, check-in interest - are the "
                  f"engine's ({diffs or 'agree'})", ok1 and not diffs)
            # B3: the page's own
            pg = page.get(name) or {}
            d3 = []
            for k, w in (('budget', e['budget_left']), ('before', e['byb_before']), ('with', e['byb_with']),
                         ('dti', e['dti_with'])):
                v = pg.get(k)
                if v is None or abs(v - (w or 0)) > (0.05 if k == 'dti' else 0.005):
                    d3.append(f'{k} {v} vs {w}')
            if e['estimates'] and not all(n in (pg.get('est') or '') for n in e['estimates']):
                d3.append('the estimate is not named')
            if e['short'] and not (pg.get('drift') and pg.get('driftShown')):
                d3.append('the income drift is not said')
            check(f"s319 B3 {name}: the Budget page and Before You Buy show the engine's figures and name what they "
                  f"rest on ({d3 or 'agree'})", ok1 and not d3)
            if not (ok1 and not diffs and not d3):
                failures.append(name)
    finally:
        server.db_session = real
        for s, _ in loaded.values():
            s.close()
    return failures


JS_MUTATIONS = {
    'Before You Buy step 1 subtracting the minimums, not the plan (R14)':
        ("  const debt     = _debtMonthPlan().amount;",
         "  const debt     = _activeDebtCards().reduce((s,c) => s+(parseFloat(c.minimum)||0), 0);"),
    'the sandbox subtracting the minimums, not the plan (R14)':
        ("  const debtOut  = _debtMonthPlan(replId).amount;", "  const debtOut  = debtMins;"),
    'a $0.00 debt\'s minimum counted (E3)':
        ("  return (S.debtCards || []).filter(c => !c.paidInFull && !_debtEnded(c, today) && _debtBal(c) > 0.01\n                                        && (excludeId == null || c.id !== excludeId))",
         "  return (S.debtCards || []).filter(c => !c.paidInFull && !_debtEnded(c, today)\n                                        && (excludeId == null || c.id !== excludeId))"),
    'income on record taken over a lower ledger (R16)':
        ("function _incomeShortfall() { return _incomeCheck && _incomeCheck.short ? (_incomeCheck.shortfall || 0) : 0; }",
         "function _incomeShortfall() { return 0; }"),
    'an untouched sandbox row at its saved amount, not this month\'s (QA 2026-11-13 Z4)':
        ("(e._sandboxAmt === e.amount ? _rowMonth(e) : e._sandboxAmt)", "e._sandboxAmt"),
}


def run(ctx):
    check = ctx.check
    js = ctx.app_src
    import server
    from core import audit_engine as E, purchase_cost
    from core import checkin as ck
    from tests.households import budget as B
    households = B.households(date.today())
    failures = _evaluate(ctx, households, js)

    # B4: financing to the cent
    want = E.loan(24000, 0, 6.9, 60)
    got = purchase_cost.compare({'price': 24000.0, 'apr': 6.9, 'term_months': 60}, [])
    fin = next((r['total'] for r in got['rows'] if r['label'] == 'Finance it'), None)
    check(f"s319 B4 E7: a $24,000 loan at 6.9% over 60 months totals {want['total']} at {want['payment']} a month "
          f"(Groundwork: {fin})", fin is not None and abs(fin - want['total']) < 0.005)

    caught = {}
    for name, (old, new) in JS_MUTATIONS.items():
        caught[name] = old in js and bool(_evaluate(ctx, households, js.replace(old, new, 1), quiet=True))

    real_sf = server._serialize_sinking_fund
    server._serialize_sinking_fund = lambda f: {**real_sf(f), 'monthlyContrib': 0}
    try:
        caught['savings goals left out of the server\'s purchase impact (E2)'] = bool(_evaluate(ctx, households, js, quiet=True))
    finally:
        server._serialize_sinking_fund = real_sf

    real_plan = server._debt_month_plan
    def plan_1500(s):
        r = real_plan(s)
        return dict(r, amount=max(r['minimums'], 1500.0)) if r['basis'] == 'minimums' else r
    server._debt_month_plan = plan_1500
    try:
        caught['the 1,500 default plan where none was saved (panel I-01)'] = bool(_evaluate(ctx, households, js, quiet=True))
    finally:
        server._debt_month_plan = real_plan

    def facts_paid_off(s, today, **kw):                 # the check-in reading every active debt, paid off or not
        from core.database import DebtAccount
        saved = {d.id: d.paid_off_at for d in s.query(DebtAccount).all()}
        for d in s.query(DebtAccount).all():
            d.paid_off_at = None
        try:
            return ck.facts(s, today, **kw)
        finally:
            for d in s.query(DebtAccount).all():
                d.paid_off_at = saved[d.id]
    caught['a paid-off debt in the check-in\'s interest'] = bool(
        _evaluate(ctx, households, js, quiet=True, patch={'facts': facts_paid_off}))

    real_amort = purchase_cost._amortized_payment
    purchase_cost._amortized_payment = lambda p, a, n: real_amort(p, a, n) + 0.004     # an unrounded payment's drift
    try:
        g2 = purchase_cost.compare({'price': 24000.0, 'apr': 6.9, 'term_months': 60}, [])
        f2 = next((r['total'] for r in g2['rows'] if r['label'] == 'Finance it'), None)
        caught['a loan total off the cent payments (E7)'] = f2 is not None and abs(f2 - want['total']) < 0.005 \
            and 'round(_amortized_payment(price, apr, n), 2)' in open(purchase_cost.__file__, encoding='utf-8').read()
    finally:
        purchase_cost._amortized_payment = real_amort

    missed = [k for k, v in caught.items() if not v]
    check(f's319 B5 every known budget and Before You Buy bug put back fails the gate ({len(caught) - len(missed)} '
          f'of {len(caught)} caught; missed: {missed or "none"})', not missed and not failures)
