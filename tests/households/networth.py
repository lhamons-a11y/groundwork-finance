"""Permanent fixture households for the audit engine's slice 3, net worth (gw 2.0/AUDIT_ENGINE_SPEC.md, rules C-1.0).

Each household's correct answer is worked out HERE, in integer cents, from how the household is built - independently
of Groundwork and of the audit engine. Deterministic: no randomness, a fixed today.

households() -> [{name, today, accounts:[{key, name, type, source, lines}], debts:[...], holdings:[...], typed:{...},
                  pensions:[...], expect:{assets_c, liabilities_c, outcome, left_out, notes}}]
history() -> {snapshots:[{date, assets, liabilities, net_worth}], expect:{drawn:[(month, net_worth)], without:[month]}}

Account keys are local; the gate maps them to real ids. A line's running balance is written the way that file counts:
'account' view (a charge lowers it - checking, an OFX card) or 'owed' view (a charge raises it - many card CSVs).
"""
import math

TODAY = '2026-11-19'


def _lines(entries, opening_c=0, view='account', balance=True):
    """[(date, type, cents, pending?)] -> lines with the running balance each leaves, and the end balance (cents)."""
    out, bal = [], opening_c
    for n, e in enumerate(entries, 1):
        d, t, c = e[0], e[1], e[2]
        pending = len(e) > 3 and e[3]
        step = (c if t == 'credit' else -c) * (1 if view == 'account' else -1)
        if not pending:
            bal += step
        out.append({'id': n, 'date': d, 'type': t, 'amount': c / 100, 'pending': pending,
                    'running_balance': (((bal + step) if pending else bal) / 100) if balance else None})
    return out, bal


def _pension_c(monthly, age, gender):
    """R8's stated estimate, worked here: the annual benefit as an annuity at 3% over the years left at that age."""
    base = {'male': 18.5, 'female': 21.1}.get(gender, 19.8)
    n = max(1.0, base - 0.8 * (age - 65))
    return round(monthly * 12 * (1 - 1.03 ** (-n)) / 0.03) * 100


def households():
    out = []

    # H7 renter: checking with the bank's balance and an overdrawn day, then a pending charge the bank's file shows
    # with its own (available) balance - not in the bank's balance yet; savings with no balance column (left out,
    # named); a card paid in full each month, its OFX file in the account's view.
    chk, chk_end = _lines([('2026-10-01', 'credit', 250000), ('2026-10-03', 'debit', 280000),
                           ('2026-10-08', 'debit', 95000), ('2026-10-09', 'debit', 4512),     # overdrawn: -$295.12
                           ('2026-10-15', 'credit', 410000), ('2026-10-20', 'debit', 21233),
                           ('2026-11-02', 'debit', 17000), ('2026-11-12', 'credit', 99000),
                           ('2026-11-17', 'debit', 4217, True)], opening_c=100000)
    sav, _ = _lines([('2026-09-01', 'credit', 500000), ('2026-10-01', 'credit', 25000)], balance=False)
    card, card_end = _lines([('2026-10-02', 'debit', 41240), ('2026-10-11', 'debit', 20000),
                             ('2026-10-25', 'credit', 61240), ('2026-11-05', 'debit', 38810),
                             ('2026-11-09', 'debit', 22430)])
    out.append({'name': 'H7 renter', 'today': TODAY,
                'accounts': [{'key': 'chk', 'name': 'H7 Checking', 'type': 'checking', 'source': 'csv', 'lines': chk},
                             {'key': 'sav', 'name': 'H7 Savings', 'type': 'savings', 'source': 'csv', 'lines': sav},
                             {'key': 'card', 'name': 'H7 Visa', 'type': 'credit_card', 'source': 'qfx', 'lines': card}],
                'debts': [], 'holdings': [], 'pensions': [],
                'typed': {'savings_source': 'accounts'},
                'expect': {'assets_c': chk_end, 'liabilities_c': -card_end, 'outcome': 'Limited',
                           'left_out': ['H7 Savings'], 'notes': []}})

    # H8 homeowner: a home value typed; a mortgage on the Debt page AND a typed mortgage (counted once, the Debt
    # page's); a HELOC whose CSV counts what's owed (a charge raises it).
    chk, chk_end = _lines([('2026-11-01', 'credit', 600000), ('2026-11-04', 'debit', 175000)], opening_c=400000)
    heloc, heloc_end = _lines([('2026-08-01', 'debit', 1000000), ('2026-09-01', 'debit', 400000),
                               ('2026-10-01', 'credit', 200000)], view='owed')
    out.append({'name': 'H8 homeowner', 'today': TODAY,
                'accounts': [{'key': 'chk', 'name': 'H8 Checking', 'type': 'checking', 'source': 'csv', 'lines': chk},
                             {'key': 'heloc', 'name': 'H8 Home LOC', 'type': 'heloc', 'source': 'csv', 'lines': heloc}],
                'debts': [{'name': 'H8 Mortgage', 'type': 'mortgage', 'balance': 186500.00, 'paid_off': False,
                           'end_date': '2051-06-01', 'linked_account': None}],
                'holdings': [], 'pensions': [],
                'typed': {'savings_source': 'accounts', 'home': 310000.00, 'mortgage': 187000.00},
                'expect': {'assets_c': chk_end + 31000000, 'liabilities_c': 18650000 + heloc_end, 'outcome': 'Limited',
                           'left_out': [], 'notes': []}})

    # H9 investor: a brokerage the Investments page values (one holding priced yesterday, one with no price - left
    # out, named - and one priced 10 days ago - Limited); an IRA account with an IRA figure also typed (the typed one
    # counts, the account is named as not added); a 401(k) account the portfolio doesn't track, at its bank balance.
    chk, chk_end = _lines([('2026-11-01', 'credit', 1500000)])
    brk, _ = _lines([('2026-06-01', 'credit', 2000000)])
    ira, _ = _lines([('2026-10-31', 'credit', 5000000)])
    k401, k401_end = _lines([('2026-10-31', 'credit', 12000033)])
    out.append({'name': 'H9 investor', 'today': TODAY,
                'accounts': [{'key': 'chk', 'name': 'H9 Checking', 'type': 'checking', 'source': 'csv', 'lines': chk},
                             {'key': 'brk', 'name': 'H9 Brokerage', 'type': 'investment', 'source': 'csv', 'lines': brk},
                             {'key': 'ira', 'name': 'H9 IRA', 'type': 'ira', 'source': 'csv', 'lines': ira},
                             {'key': 'k401', 'name': 'H9 401k', 'type': '401k', 'source': 'csv', 'lines': k401}],
                'debts': [],
                'holdings': [{'account': 'brk', 'ticker': 'H9VTI', 'shares': 100, 'price': 250.00, 'price_date': '2026-11-18'},
                             {'account': 'brk', 'ticker': 'H9XYZ', 'shares': 30, 'price': None, 'price_date': None},
                             {'account': 'brk', 'ticker': 'H9ABC', 'shares': 10, 'price': 40.00, 'price_date': '2026-11-09'}],
                'pensions': [], 'typed': {'savings_source': 'accounts', 'ira': 48000.00},
                'expect': {'assets_c': chk_end + 2500000 + 40000 + 4800000 + k401_end, 'liabilities_c': 0,
                           'outcome': 'Limited', 'left_out': ['H9XYZ'], 'notes': ['H9 IRA']}})

    # H10 retiree: a pension (its estimated value counted, R8 a); an HSA at its bank balance; a car loan marked paid
    # off; a loan whose end date (Oct 1) has passed with $1,240 still owed - counted (R9 a).
    chk, chk_end = _lines([('2026-11-03', 'credit', 2200000)])
    hsa, hsa_end = _lines([('2026-10-31', 'credit', 640000)])
    pv = _pension_c(1850, 65, 'female')
    out.append({'name': 'H10 retiree', 'today': TODAY,
                'accounts': [{'key': 'chk', 'name': 'H10 Checking', 'type': 'checking', 'source': 'csv', 'lines': chk},
                             {'key': 'hsa', 'name': 'H10 HSA', 'type': 'hsa', 'source': 'csv', 'lines': hsa}],
                'debts': [{'name': 'H10 Car loan', 'type': 'loan', 'balance': 0, 'paid_off': True,
                           'end_date': '2026-03-01', 'linked_account': None},
                          {'name': 'H10 Roof loan', 'type': 'loan', 'balance': 1240.00, 'paid_off': False,
                           'end_date': '2026-10-01', 'linked_account': None}],
                'holdings': [], 'pensions': [{'monthly': 1850, 'age': 65, 'gender': 'female'}],
                'typed': {'savings_source': 'accounts'},
                'expect': {'assets_c': chk_end + hsa_end + pv, 'liabilities_c': 124000, 'outcome': 'Limited',
                           'left_out': [], 'notes': ['H10 Roof loan']}})

    # H11 card in credit: a card CSV in the account's view the bank owes $25 on (R6 a); an OFX card linked to a Debt
    # page entry at $4,210.00 while the bank says $4,068.37 (R7 a: the bank's); a Cash account (R10 a: counted);
    # an Other account (named, left out).
    chk, chk_end = _lines([('2026-11-01', 'credit', 200000)])
    cr, cr_end = _lines([('2026-10-05', 'debit', 7500), ('2026-10-20', 'credit', 7500), ('2026-11-02', 'credit', 2500)])
    visa, visa_end = _lines([('2026-10-01', 'debit', 400000), ('2026-10-15', 'debit', 56836),
                             ('2026-11-01', 'credit', 50000), ('2026-11-14', 'debit', 0 + 1)], opening_c=0)
    visa_owed = -visa_end
    cash, cash_end = _lines([('2026-10-01', 'credit', 40000), ('2026-10-30', 'debit', 10000)])
    oth, _ = _lines([('2026-10-01', 'credit', 99900)])
    out.append({'name': 'H11 card in credit', 'today': TODAY,
                'accounts': [{'key': 'chk', 'name': 'H11 Checking', 'type': 'checking', 'source': 'csv', 'lines': chk},
                             {'key': 'cr', 'name': 'H11 Store Card', 'type': 'credit_card', 'source': 'csv', 'lines': cr},
                             {'key': 'visa', 'name': 'H11 Visa', 'type': 'credit_card', 'source': 'qfx', 'lines': visa},
                             {'key': 'cash', 'name': 'H11 Wallet', 'type': 'cash', 'source': 'csv', 'lines': cash},
                             {'key': 'oth', 'name': 'H11 Other', 'type': 'other', 'source': 'csv', 'lines': oth}],
                'debts': [{'name': 'H11 Visa entry', 'type': 'credit', 'balance': 4210.00, 'paid_off': False,
                           'end_date': None, 'linked_account': 'visa'}],
                'holdings': [], 'pensions': [], 'typed': {'savings_source': 'accounts'},
                'expect': {'assets_c': chk_end + cash_end, 'liabilities_c': visa_owed - cr_end, 'outcome': 'Limited',
                           'left_out': ['H11 Other'], 'notes': ['H11 Visa entry'], 'credit_c': cr_end}})
    return out


def history():
    """H12: 26 months of snapshots (1990-01 .. 1992-02) with one month whose only record is all zero, one month with
    two snapshots (the later one with figures is used), and a month with no snapshot at all."""
    snaps, drawn, without = [], [], []
    y, m = 1990, 1
    for i in range(26):
        month = f'{y}-{m:02d}'
        a_c, l_c = 4000000 + i * 123457, 2500000 - i * 50011
        if i == 7:                                        # no snapshot this month
            pass
        elif i == 12:                                     # only an all-zero record (the old paid-off marker)
            snaps.append({'date': month, 'assets': 0, 'liabilities': 0, 'net_worth': 0})
            without.append(month)
        elif i == 18:                                     # two: the later one with figures is the month's
            snaps.append({'date': month, 'assets': (a_c - 99) / 100, 'liabilities': l_c / 100, 'net_worth': (a_c - 99 - l_c) / 100})
            snaps.append({'date': month, 'assets': a_c / 100, 'liabilities': l_c / 100, 'net_worth': (a_c - l_c) / 100})
            snaps.append({'date': month, 'assets': 0, 'liabilities': 0, 'net_worth': 0})
            drawn.append((month, (a_c - l_c) / 100))
        else:
            snaps.append({'date': month, 'assets': a_c / 100, 'liabilities': l_c / 100, 'net_worth': (a_c - l_c) / 100})
            drawn.append((month, (a_c - l_c) / 100))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return {'snapshots': snaps, 'expect': {'drawn': drawn, 'without': without}}
