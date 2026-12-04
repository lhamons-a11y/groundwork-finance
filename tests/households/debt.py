"""Permanent fixture households for the audit engine's slice 4, debt payoff and interest (gw 2.0/AUDIT_ENGINE_SPEC.md,
rules D-1.0, approved 2026-11-19: R11-R13 (a)).

Each household's answer is worked out HERE by its own month-by-month loop in exact fractions, from D-1.0 as written -
independently of Groundwork's engine (core/consequence.py) and of the audit engine. Dates are relative to the `today`
the gate passes in, so the households mean the same thing whatever day the gate runs.

households(today) -> [{name, today, plan, strategy, incomes, debts:[{name, type, balance, begin, apr, minimum,
                       end_date, paid_off, bank_owed, forgive}], expect:{in, minimums, month_amount, per_day_c, dti,
                       months, interest, cleared, reason, gap, bound, undated}}]
"""
from datetime import date
from fractions import Fraction as F


def _add_months(today, n):
    y, m = today.year, today.month + n
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return date(y, m, min(today.day, 28)).isoformat()


def _key(today, n):
    y, m = today.year, today.month + n
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f'{y:04d}-{m:02d}'


def _debt(name, balance, apr, minimum, type='credit', **k):
    return dict({'name': name, 'type': type, 'balance': balance, 'begin': balance, 'apr': apr, 'minimum': minimum,
                 'end_date': None, 'paid_off': False, 'bank_owed': None, 'forgive': None}, **k)


def _answer(today, debts, plan, strategy, incomes):
    """D1-D9, worked plainly."""
    month = today.isoformat()[:7]
    ins = []
    for d in debts:
        if d['paid_off']:
            continue
        if d['type'] == 'lease' and d['end_date'] and d['end_date'][:7] < month:
            continue
        bal = F(str(d['bank_owed'] if d['bank_owed'] is not None else d['balance']))
        if bal > F(1, 100):
            ins.append((d, bal))
    minimums = sum((F(str(d['minimum'])) for d, _ in ins if d['minimum'] is not None), F(0))
    month_amount = minimums if plan is None or F(str(plan)) < minimums else F(str(plan))
    per_day = sum((b * F(str(d['apr'])) / 100 / 365 for d, b in ins if d['apr'] is not None), F(0))
    income = sum((F(str(i)) for i in incomes), F(0))
    exp = {'in': sorted(d['name'] for d, _ in ins), 'minimums': float(minimums), 'month_amount': float(month_amount),
           'per_day_c': round(per_day * 100), 'dti': round(float(minimums / income * 100), 1) if income else None,
           'bound': any(d['apr'] is None and d['type'] != 'lease' for d, _ in ins),
           'undated': [d['name'] for d, _ in ins if d['forgive'] is True]}
    sim, escrow = [], F(0)
    for d, bal in ins:
        m = None
        if d['type'] == 'mortgage' and d['minimum'] is not None and d['apr'] is not None and d['end_date']:
            n = (int(d['end_date'][:4]) - today.year) * 12 + int(d['end_date'][5:7]) - today.month
            r = float(d['apr']) / 1200
            pi = F(str(round(float(bal) * r / (1 - (1 + r) ** -n), 2)))
            m = min(pi, F(str(d['minimum'])))
            escrow += F(str(d['minimum'])) - m
        if m is None:
            m = F(25) if d['minimum'] is None else F(str(d['minimum']))
        fa = None
        if isinstance(d['forgive'], dict):
            fa = 120 - d['forgive']['made']
        sim.append([d['name'], bal, F(str(d['apr'] or 0)), m, d['type'] == 'lease',
                    d['end_date'][:7] if d['end_date'] else None, bool(d['forgive']), fa])
    budget = (minimums if plan is None else F(str(plan))) - escrow
    if not sim:
        return dict(exp, months=None, interest=None, cleared=None, reason='no debt')
    total_min = sum(s[3] for s in sim)
    if budget < total_min:
        return dict(exp, months=None, interest=None, cleared=None, reason='below the minimums',
                    gap=float(total_min - budget))
    extra_order = [s for s in sim if not s[4] and not s[6]]
    extra_order.sort(key=(lambda s: s[1]) if strategy == 'snowball' else (lambda s: -s[2]))
    for s in sim:
        if s[7] is not None and s[7] <= 0:
            s[1] = F(0)
    n, interest, cleared = 0, F(0), {}
    while n < 600 and any(s[1] > F(1, 100) for s in sim):
        n += 1
        left = budget
        for s in sim:
            if s[1] <= 0:
                continue
            if s[4] and s[5] and _key(today, n) > s[5]:
                s[1] = F(0)
                continue
            i = s[1] * s[2] / 1200
            s[1] += i
            interest += i
            pay = min(s[3], s[1])
            s[1] -= pay
            left -= pay
        for s in sim:
            if s[7] is not None and n >= s[7]:
                s[1] = F(0)
        for s in extra_order:
            if left <= F(1, 100):
                break
            if s[1] <= 0:
                continue
            a = min(left, s[1])
            s[1] -= a
            left -= a
        for s in sim:
            if s[1] <= F(1, 100) and s[0] not in cleared:
                cleared[s[0]] = n
    if any(s[1] > F(1, 100) for s in sim):
        return dict(exp, months=None, interest=None, cleared=None, reason='never clears')
    return dict(exp, months=n, interest=round(interest), cleared=cleared, reason=None)


def households(today=None):
    today = today or date.today()
    later = lambda n: _add_months(today, n)
    H = []

    def add(name, debts, plan, strategy='avalanche', incomes=(6200,), note=''):
        H.append({'name': name, 'today': today.isoformat(), 'plan': plan, 'strategy': strategy,
                  'incomes': list(incomes), 'debts': debts, 'note': note,
                  'expect': _answer(today, debts, plan, strategy, list(incomes))})

    three = lambda: [_debt('H13 Visa', 4800.00, 22.0, 120.00), _debt('H13 Store card', 900.00, 22.0, 35.00),
                     _debt('H13 Car loan', 3500.00, 6.9, 310.00, type='loan', end_date=later(36))]
    add('H13 three cards, avalanche', three(), 900.00, 'avalanche',
        note='a tie at 22% goes in Debt page order; a cleared card frees its minimum')
    add('H13 three cards, snowball', three(), 900.00, 'snowball')
    add('H14 mortgage with escrow', [_debt('H14 Mortgage', 186500.00, 6.5, 1610.00, type='mortgage', end_date=later(300)),
                                     _debt('H14 Card', 2300.00, 19.99, 60.00)], 1900.00,
        note='principal & interest from balance, APR and maturity; the rest of the payment is never extra')
    add('H14 mortgage, no maturity date', [_debt('H14b Mortgage', 186500.00, 6.5, 1610.00, type='mortgage'),
                                           _debt('H14b Card', 2300.00, 19.99, 60.00)], 1900.00)
    add('H15 paid off and past its end date',
        [_debt('H15 Visa (paid off)', 1500.00, 21.0, 45.00, paid_off=True),
         _debt('H15 Roof loan', 1240.00, 8.0, 200.00, type='loan', end_date=later(-2)),
         _debt('H15 Card', 2000.00, 24.0, 60.00)], 400.00,
        note='a paid-off card keeps its balance and is in nothing; R13: a loan past its end date is in everything')
    add('H16 missing figures', [_debt('H16 No APR card', 1000.00, None, 40.00),
                                _debt('H16 No minimum card', 2000.00, 3.0, None),
                                _debt('H16 Deferred loan', 6000.00, 5.0, 0.00, type='loan'),
                                _debt('H16 Store card', 1500.00, 24.0, 30.00)], 500.00,
        note='R11: no APR -> "not before"; no minimum -> $25, named; $0 typed -> $0. The store card takes the extra first, so both minimums count')
    add('H17 forgiveness and a lease',
        [_debt('H17 PSLF loan', 40000.00, 6.0, 250.00, type='loan', forgive={'program': 'pslf', 'made': 106}),
         _debt('H17 Car lease', 3200.00, None, 389.00, type='lease', end_date=later(8)),
         _debt('H17 Card', 1800.00, 20.0, 50.00),
         _debt('H17 Old IBR loan', 8000.00, 5.0, 120.00, type='loan', forgive=True)], 1300.00,
        note='forgiven after 14 more payments; one with no payment count is undated, named, minimums only; '
             'a lease gets no extra and ends at its end month')
    add('H18 plan below the minimums', [_debt('H18 Card', 5000.00, 20.0, 150.00),
                                        _debt('H18 Card 2', 1000.00, 10.0, 50.00)], 180.00)
    add('H18 never clears', [_debt('H18b Card', 10000.00, 30.0, 200.00)], 200.00)
    add('H18 $0 balance and a linked card', [_debt('H18c Paid down', 0.00, 15.0, 40.00, begin=900.00),
                                            _debt('H18c Visa', 4210.00, 23.0, 110.00, bank_owed=4068.37)], 700.00,
        note='$0.00 is a balance (never the beginning one); a linked card at its bank balance (D2)')
    add('H19 no plan saved', [_debt('H19 Card', 2500.00, 21.0, 75.00), _debt('H19 Loan', 4000.00, 7.0, 140.00, type='loan')],
        None, note='no saved plan means the minimums (panel I-01), never 1,500')
    return H
