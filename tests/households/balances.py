"""Permanent fixtures for the audit engine's slice 1 (gw 2.0/AUDIT_ENGINE_SPEC.md; item 119 V3).

Each scenario is generated with its correct answer worked out HERE, from the lines as they are made - independently of
both Groundwork and the audit engine - in exact cents (integers). Deterministic (a fixed seed), so the same scenario is
the same every run. Never keep a household outside the repository (the 2026-11-11/13 ones were lost with a temp folder).

scenarios() -> [{name, account_type, lines:[{id, date, type, amount, running_balance, pending}], expect:{figure,
                 outcome, started, since_total, projected}}]
"""
import random
from datetime import date, timedelta

SEED = 20261118


def _iso(d):
    return d.isoformat()


def _history(r, start, end, opening_c, with_balance=True, per_day=(0, 3), credit_every=14, credit_c=(180000, 260000),
             spend_c=(300, 12000)):
    """Lines from start to end, each carrying the running balance it leaves (cents), plus the true end balance."""
    lines, bal, d, n = [], opening_c, start, 0
    while d <= end:
        todays = []
        if (d - start).days % credit_every == 0:
            todays.append(('credit', r.randint(*credit_c)))
        for _ in range(r.randint(*per_day)):
            todays.append(('debit', r.randint(*spend_c)))
        for t, c in todays:
            bal += c if t == 'credit' else -c
            n += 1
            lines.append({'id': n, 'date': _iso(d), 'type': t, 'amount': c / 100,
                          'running_balance': (bal / 100) if with_balance else None, 'pending': False})
        d += timedelta(days=1)
    return lines, bal


def scenarios():
    r = random.Random(SEED)
    out = []

    # S1: three years of checking, every line with the bank's balance; opening balance not zero; spans leap day 2024
    lines, end = _history(r, date(2023, 11, 1), date(2026, 11, 10), 412337)
    out.append({'name': 'S1 three years, every line banked', 'account_type': 'checking', 'lines': lines,
                'expect': {'figure': end / 100, 'outcome': 'Verified', 'started': None, 'since_total': 0.0, 'projected': None}})

    # S2: an account the bank brings to exactly $0.00 (round 1 B3)
    lines = [{'id': 1, 'date': '2026-10-01', 'type': 'credit', 'amount': 120.00, 'running_balance': 120.00, 'pending': False},
             {'id': 2, 'date': '2026-10-05', 'type': 'debit', 'amount': 80.00, 'running_balance': 40.00, 'pending': False},
             {'id': 3, 'date': '2026-10-09', 'type': 'debit', 'amount': 40.00, 'running_balance': 0.00, 'pending': False}]
    out.append({'name': 'S2 brought to exactly $0.00', 'account_type': 'checking', 'lines': lines,
                'expect': {'figure': 0.0, 'outcome': 'Verified', 'started': None, 'since_total': 0.0, 'projected': None}})

    # S3: overdrawn checking, a negative balance and the cent boundaries
    lines = [{'id': 1, 'date': '2026-09-01', 'type': 'credit', 'amount': 24.99, 'running_balance': 24.99, 'pending': False},
             {'id': 2, 'date': '2026-09-02', 'type': 'debit', 'amount': 25.00, 'running_balance': -0.01, 'pending': False},
             {'id': 3, 'date': '2026-09-03', 'type': 'debit', 'amount': 0.99, 'running_balance': -1.00, 'pending': False},
             {'id': 4, 'date': '2026-09-04', 'type': 'credit', 'amount': 26.01, 'running_balance': 25.01, 'pending': False}]
    out.append({'name': 'S3 overdrawn, cent boundaries', 'account_type': 'checking', 'lines': lines,
                'expect': {'figure': 25.01, 'outcome': 'Verified', 'started': None, 'since_total': 0.0, 'projected': None}})

    # S4: a card whose file states what's owed as a negative balance (the sign is the bank's, A1)
    lines = [{'id': 1, 'date': '2026-08-02', 'type': 'debit', 'amount': 512.34, 'running_balance': -512.34, 'pending': False},
             {'id': 2, 'date': '2026-08-15', 'type': 'debit', 'amount': 88.10, 'running_balance': -600.44, 'pending': False},
             {'id': 3, 'date': '2026-08-25', 'type': 'credit', 'amount': 600.44, 'running_balance': 0.00, 'pending': False},
             {'id': 4, 'date': '2026-09-03', 'type': 'debit', 'amount': 1234.56, 'running_balance': -1234.56, 'pending': False}]
    out.append({'name': 'S4 a card, owed as negative', 'account_type': 'credit_card', 'lines': lines,
                'expect': {'figure': -1234.56, 'outcome': 'Verified', 'started': None, 'since_total': 0.0, 'projected': None}})

    # S5: several lines on one day, stored newest-first (the d21 bug: insertion order is not the day's order)
    lines = [{'id': 1, 'date': '2026-10-20', 'type': 'credit', 'amount': 1000.00, 'running_balance': 1000.00, 'pending': False},
             {'id': 2, 'date': '2026-10-21', 'type': 'debit', 'amount': 5.25, 'running_balance': 925.75, 'pending': False},
             {'id': 3, 'date': '2026-10-21', 'type': 'debit', 'amount': 19.00, 'running_balance': 931.00, 'pending': False},
             {'id': 4, 'date': '2026-10-21', 'type': 'debit', 'amount': 50.00, 'running_balance': 950.00, 'pending': False}]
    out.append({'name': 'S5 same day, newest first', 'account_type': 'checking', 'lines': lines,
                'expect': {'figure': 925.75, 'outcome': 'Verified', 'started': None, 'since_total': 0.0, 'projected': None}})

    # S6: a file with no balance column, and a pending line (R2: left out)
    lines, end = _history(r, date(2026, 6, 1), date(2026, 10, 31), 0, with_balance=False)
    end_c = end
    lines.append({'id': len(lines) + 1, 'date': '2026-11-01', 'type': 'debit', 'amount': 42.17, 'running_balance': None, 'pending': True})
    out.append({'name': 'S6 no balance column, one pending', 'account_type': 'checking', 'lines': lines,
                'expect': {'figure': end_c / 100, 'outcome': 'Limited', 'started': None, 'since_total': 0.0, 'projected': None}})

    # S7: banked through Oct 31, then November lines typed by hand with no balance (R1 a)
    lines, end = _history(r, date(2026, 9, 1), date(2026, 10, 31), 250000)
    since = [(date(2026, 11, 2), 'debit', 6412), (date(2026, 11, 4), 'debit', 18838), (date(2026, 11, 7), 'credit', 5000)]
    n = len(lines)
    since_c = 0
    for d, t, c in since:
        n += 1
        since_c += c if t == 'credit' else -c
        lines.append({'id': n, 'date': _iso(d), 'type': t, 'amount': c / 100, 'running_balance': None, 'pending': False})
    out.append({'name': 'S7 lines typed after the bank\'s last balance', 'account_type': 'checking', 'lines': lines,
                'expect': {'figure': end / 100, 'outcome': 'Verified', 'started': None, 'since_total': since_c / 100,
                           'projected': (end + since_c) / 100}})

    # S8: a doubled line (an import read twice) - the chain breaks from the next banked day after it
    lines, _ = _history(r, date(2026, 1, 1), date(2026, 3, 31), 100000, per_day=(1, 2))
    i = next(k for k, l in enumerate(lines) if l['date'] >= '2026-02-10' and l['type'] == 'debit')
    dup = dict(lines[i]); dup['id'] = 9000; dup['running_balance'] = None
    lines.insert(i + 1, dup)
    # the original line of that day carries the bank's balance, so the day's end no longer matches: it starts there
    started = dup['date']
    out.append({'name': 'S8 a doubled line', 'account_type': 'checking', 'lines': lines,
                'expect': {'figure': lines[-1]['running_balance'] if lines[-1]['running_balance'] is not None else None,
                           'outcome': 'Not verified', 'started': started, 'since_total': 0.0, 'projected': None}})

    # S9: a month of lines missing (an import never made) - the chain breaks on the first banked day after the gap
    lines, _ = _history(r, date(2025, 11, 1), date(2026, 2, 28), 300000, per_day=(1, 2))
    gap = [l for l in lines if l['date'].startswith('2025-12')]
    lines = [l for l in lines if not l['date'].startswith('2025-12')]
    first_after = next(l['date'] for l in lines if l['date'] >= '2026-01-01')
    out.append({'name': 'S9 a month missing', 'account_type': 'checking', 'lines': lines,
                'expect': {'figure': lines[-1]['running_balance'], 'outcome': 'Not verified', 'started': first_after,
                           'since_total': 0.0, 'projected': None, 'missing_lines': len(gap)}})

    # S10: very large balances over a year end
    lines = [{'id': 1, 'date': '2025-12-31', 'type': 'credit', 'amount': 9876543.21, 'running_balance': 9876543.21, 'pending': False},
             {'id': 2, 'date': '2026-01-01', 'type': 'debit', 'amount': 0.01, 'running_balance': 9876543.20, 'pending': False}]
    out.append({'name': 'S10 large, over a year end', 'account_type': 'savings', 'lines': lines,
                'expect': {'figure': 9876543.20, 'outcome': 'Verified', 'started': None, 'since_total': 0.0, 'projected': None}})
    return out
