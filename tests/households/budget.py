"""Permanent fixture households for the audit engine's slice 5, budgets and Before You Buy (gw 2.0/AUDIT_ENGINE_SPEC.md,
rules E-1.0, approved 2026-11-19: R14-R16 (a)).

Each answer is worked out HERE in integer cents from E-1.0 as written - independently of Groundwork and of the engine.

households(today) -> [{name, today, plan, strategy, incomes, ledger_income, expenses:[{name, amount, month_amount}],
                       goals, debts (tests/households/debt.py's shape), purchase:{monthly, replaces, is_debt},
                       expect:{budget_left_c, byb_before_c, byb_with_c, income_used_c, short, debt_out_c, estimates}}]
"""
from datetime import date

from tests.households.debt import _debt


def _c(x):
    return round(float(x) * 100)


def _answer(h, today):
    month = today.isoformat()[:7]
    def in_debts(ds):
        out = []
        for d in ds:
            if d['paid_off'] or (d['type'] == 'lease' and d['end_date'] and d['end_date'][:7] < month):
                continue
            bal = d['bank_owed'] if d['bank_owed'] is not None else d['balance']
            if _c(bal) > 1:
                out.append(d)
        return out
    def debt_amount(ds):
        mins = sum(_c(d['minimum']) for d in in_debts(ds) if d['minimum'] is not None)
        if h['plan'] is None or _c(h['plan']) < mins:
            return mins, mins
        return _c(h['plan']), mins
    typed = sum(_c(i) for i in h['incomes'])
    led = [_c(x) for x in h['ledger_income']]
    avg = round(sum(led) / 3) if len(led) == 3 else None
    short = typed > 0 and avg is not None and all(x > 0 for x in led) and avg * 10 < typed * 9
    rows = sum(_c(e['month_amount'] if e.get('month_amount') is not None else e['amount']) for e in h['expenses'])
    goals = sum(_c(g) for g in h['goals'])
    out, mins = debt_amount(h['debts'])
    used = avg if short else typed
    p = h['purchase']
    if p.get('replaces'):
        out_with, mins_with = debt_amount([d for d in h['debts'] if d['name'] != p['replaces']])
    else:
        out_with, mins_with = out, mins
    return {'budget_left_c': typed - rows - out - goals, 'byb_before_c': used - rows - out - goals,
            'byb_with_c': used - rows - out_with - goals - _c(p.get('monthly') or 0), 'income_used_c': used,
            'short': short, 'debt_out_c': out,
            'estimates': [e['name'] for e in h['expenses'] if e.get('month_amount') is not None
                          and _c(e['month_amount']) != _c(e['amount'])]}


def households(today=None):
    today = today or date.today()
    H = []

    def add(name, **h):
        h = dict({'today': today.isoformat(), 'strategy': 'avalanche', 'ledger_income': [], 'goals': [],
                  'purchase': {}}, **h)
        h['name'] = name
        h['expect'] = _answer(h, today)
        H.append(h)

    add('H20 plan above the minimums', plan=900.00, incomes=[5200.00],
        expenses=[{'name': 'Rent', 'amount': 1450.00}, {'name': 'Groceries', 'amount': 620.00},
                  {'name': 'Utilities', 'amount': 210.00}],
        goals=[150.00],
        debts=[_debt('H20 Visa', 4800.00, 22.0, 120.00), _debt('H20 Car loan', 7200.00, 6.9, 310.00, type='loan')],
        purchase={'monthly': 89.00},
        )
    add('H21 a purchase that falls short', plan=None, incomes=[3100.00],
        expenses=[{'name': 'Rent', 'amount': 1350.00}, {'name': 'Groceries', 'amount': 540.00},
                  {'name': 'Car insurance', 'amount': 160.00}],
        debts=[_debt('H21 Card', 6000.00, 24.0, 180.00), _debt('H21 Student loan', 18000.00, 5.5, 210.00, type='loan')],
        purchase={'monthly': 720.00})
    add('H22 a vehicle replacing a loan', plan=1100.00, incomes=[6400.00],
        expenses=[{'name': 'Mortgage escrow', 'amount': 410.00}, {'name': 'Groceries', 'amount': 780.00}],
        debts=[_debt('H22 Old car loan', 3100.00, 7.9, 365.00, type='loan'), _debt('H22 Card', 2200.00, 19.0, 70.00)],
        purchase={'monthly': 474.10, 'replaces': 'H22 Old car loan', 'is_debt': True})
    add('H23 estimates', plan=600.00, incomes=[4800.00],
        expenses=[{'name': 'Gas & electric', 'amount': 180.00, 'month_amount': 142.37},
                  {'name': 'Rent', 'amount': 1600.00}],
        goals=[200.00, 75.00],
        debts=[_debt('H23 Card', 3000.00, 21.0, 90.00)],
        purchase={'monthly': 55.00})
    add('H24 income drift and a paid-off card', plan=None, incomes=[5200.00],
        ledger_income=[4400.00, 4510.00, 4320.00],
        expenses=[{'name': 'Rent', 'amount': 1500.00}, {'name': 'Groceries', 'amount': 700.00}],
        debts=[_debt('H24 Visa (paid off)', 1800.00, 21.0, 55.00, paid_off=True),
               _debt('H24 Paid down', 0.00, 18.0, 40.00, begin=900.00),
               _debt('H24 Card', 2500.00, 20.0, 75.00)],
        purchase={'monthly': 120.00})
    return H
