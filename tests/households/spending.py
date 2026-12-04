"""Item 119 Stage 0, slice 2 (rules B-1.0, gw 2.0/AUDIT_ENGINE_SPEC.md): fixture households for spending and income.

Permanent (V3: never in a temp folder). Every line carries its own answer - what it truly is - written here by the
household's builder from what it made, never by running Groundwork or the engine:

    expect      the kind the rules give it (spending, income, own_move, debt_payment, interest_fees, cash_out, refund,
                pending, unknown) and, for money back, the category it nets in
    allowed     for a line the rules can't settle (unknown): what Groundwork may do with it without being wrong

Month and year totals are added up here from those answers (`totals`), so a mistake in the engine's adding up or in
Groundwork's shows against them.
"""
import random
from decimal import Decimal

SEED = 20261118

CATEGORIES = [  # (name, type, parent) - the tree's own shape (core/database.py CATEGORY_TREE)
    ('Food', 'expense', None), ('Groceries', 'expense', 'Food'), ('Restaurants', 'expense', 'Food'),
    ('Transportation', 'expense', None), ('Gasoline / Diesel', 'expense', 'Transportation'),
    ('Home', 'expense', None), ('Rent / Mortgage', 'expense', 'Home'), ('HOA Fees', 'expense', 'Home'),
    ('Home Improvement', 'expense', 'Home'),
    ('Utilities', 'expense', None), ('Electric', 'expense', 'Utilities'),
    ('Healthcare', 'expense', None), ('Dental', 'expense', 'Healthcare'), ('Prescriptions', 'expense', 'Healthcare'),
    ('Personal', 'expense', None), ('Shopping', 'expense', 'Personal'),
    ('Other', 'expense', None),
    ('Income', 'income', None), ('Paycheck / Salary', 'income', 'Income'), ('Side Income', 'income', 'Income'),
    ('Retirement Income', 'income', 'Income'), ('Interest & Dividends', 'income', 'Income'),
    ('Transfer', 'transfer', None), ('Debt', 'expense', None), ('Interest / Fees', 'expense', None),
]


def _c(x):
    return float(Decimal(x).quantize(Decimal('0.01')))


class _H:
    def __init__(self, key, name, accounts, outcome):
        self.key, self.name, self.accounts, self.outcome = key, name, accounts, outcome
        self.lines, self.said, self.n = [], {'confirmed': set(), 'rejected': set()}, 0

    def add(self, acct, day, typ, amount, payee, category, expect, cat=None, pending=False, filed_by='importer',
            shared_bill=None, allowed=None, said_deposit=None):
        self.n += 1
        lid = f'{self.key}-{self.n:04d}'
        self.lines.append({'id': lid, 'account': acct, 'date': day, 'type': typ, 'amount': _c(amount), 'payee': payee,
                           'category': category, 'pending': pending, 'filed_by': filed_by, 'shared_bill': shared_bill,
                           'said_deposit': said_deposit,
                           'expect': expect, 'expect_category': cat if cat is not None else category,
                           'allowed': allowed or ({'unknown'} if expect == 'unknown' else {expect})})
        return lid

    def out(self):
        return {'key': self.key, 'name': self.name, 'accounts': self.accounts, 'lines': self.lines, 'said': self.said,
                'outcome': self.outcome, 'totals': totals(self.lines)}


def _months(y0, m0, n):
    y, m = y0, m0
    for _ in range(n):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def _last(y, m):
    return 29 if m == 2 and y % 4 == 0 else 28 if m == 2 else 30 if m in (4, 6, 9, 11) else 31


def _d(y, m, d):
    return f'{y:04d}-{m:02d}-{d:02d}'


def _money(rng, lo, hi):
    return Decimal(rng.randint(int(lo * 100), int(hi * 100))) / 100


def h1(rng):
    """Two earners, Jan 2024 - Oct 2026 (34 months, a leap day): checking, savings, a card paid in full, a car loan."""
    h = _H('H1', 'two earners', {'chk': 'checking', 'sav': 'savings', 'card': 'credit_card', 'loan': 'auto_loan'},
           'Verified')
    card_owed, krog_last = Decimal(0), None
    ms = list(_months(2024, 1, 34))
    for i, (y, m) in enumerate(ms):
        h.add('chk', _d(y, m, 1), 'credit', Decimal('2450.00') + i, 'ACME PAYROLL', 'Paycheck / Salary', 'income')
        h.add('chk', _d(y, m, 15), 'credit', Decimal('1980.40') + i, 'BOLT CORP PAYROLL', 'Paycheck / Salary', 'income')
        mv = Decimal('500.00') + i * 10
        h.add('chk', _d(y, m, 3), 'debit', mv, 'TRANSFER TO SAVINGS', 'Transfer', 'own_move')
        h.add('sav', _d(y, m, 3), 'credit', mv, 'TRANSFER FROM CHECKING', 'Transfer', 'own_move')
        h.add('chk', _d(y, m, 5), 'debit', '1450.00', 'HOMETOWN MORTGAGE', 'Rent / Mortgage', 'spending')
        h.add('chk', _d(y, m, 10), 'debit', _money(rng, 60, 210), 'OHIO EDISON', 'Electric', 'spending')
        h.add('chk', _d(y, m, 20), 'debit', '389.12', 'ALLY AUTO PMT', 'Debt', 'debt_payment')
        h.add('loan', _d(y, m, 20), 'credit', '389.12', 'PAYMENT RECEIVED', None, 'own_move')
        month_card = Decimal(0)
        for name, cat, lo, hi in (('KROGER', 'Groceries', 40, 180), ('KROGER', 'Groceries', 40, 180),
                                  ('SHELL OIL', 'Gasoline / Diesel', 30, 70), ('OLIVE GARDEN', 'Restaurants', 25, 95),
                                  ('TARGET', 'Shopping', 15, 140), ('KROGER', 'Groceries', 40, 180)):
            a = _money(rng, lo, hi)
            day = rng.randint(2, 27)
            h.add('card', _d(y, m, day), 'debit', a, name, cat, 'spending')
            month_card += a
            if name == 'KROGER':
                krog_last = a
        a = _money(rng, 20, 90)                                  # the month's last day, and the 1st (B1: its own month)
        h.add('card', _d(y, m, _last(y, m)), 'debit', a, 'KROGER', 'Groceries', 'spending')
        month_card += a
        a = _money(rng, 10, 40)
        h.add('card', _d(y, m, 1), 'debit', a, 'SHELL OIL', 'Gasoline / Diesel', 'spending')
        month_card += a
        if i % 4 == 3:                                           # money back the next month, netted in Groceries
            back = (krog_last * Decimal('0.3')).quantize(Decimal('0.01')) + Decimal('0.37')
            ny, nm = ms[i + 1] if i + 1 < len(ms) else (y, m)
            h.add('card', _d(ny, nm, 6), 'credit', back, 'KROGER', 'Groceries', 'refund', cat='Groceries')
            month_card -= back
        if i > 0:                                                # last month's card paid on the 22nd from checking
            h.add('chk', _d(y, m, 22), 'debit', card_owed, 'CITI AUTOPAY PAYMENT', 'Other', 'debt_payment')
            h.add('card', _d(y, m, 23), 'credit', card_owed, 'AUTOPAY PAYMENT RECEIVED THANK YOU', None, 'own_move')
        card_owed = month_card
    y, m = ms[-1]
    h.add('card', _d(y, m, 28), 'debit', '64.19', 'KROGER', 'Groceries', 'pending', pending=True)
    return h.out()


def h2(rng):
    """A retiree, 2025: Social Security, a pension, a tracked IRA paying out (a move), an untracked one (income)."""
    h = _H('H2', 'retiree', {'chk': 'checking', 'sav': 'savings', 'ira': 'ira'}, 'Verified')
    for y, m in _months(2025, 1, 12):
        h.add('chk', _d(y, m, 3), 'credit', '1912.00', 'SSA TREAS 310 XXSOC SEC', 'Retirement Income', 'income')
        h.add('chk', _d(y, m, 1), 'credit', '1240.55', 'STATE RET SYSTEM PENSION', 'Retirement Income', 'income')
        h.add('sav', _d(y, m, 28), 'credit', _money(rng, 2, 9), 'INTEREST PAID', 'Interest & Dividends', 'income')
        h.add('chk', _d(y, m, 7), 'debit', '225.00', 'PINE RIDGE HOA', 'HOA Fees', 'spending')
        h.add('chk', _d(y, m, 9), 'debit', _money(rng, 80, 240), 'ALDI', 'Groceries', 'spending')
        h.add('chk', _d(y, m, 12), 'debit', _money(rng, 10, 60), 'CVS PHARMACY', 'Prescriptions', 'spending')
        h.add('chk', _d(y, m, 16), 'debit', _money(rng, 70, 190), 'AEP OHIO', 'Electric', 'spending')
        if m % 3 == 0:
            a = Decimal('3000.00') + m
            h.add('ira', _d(y, m, 18), 'debit', a, 'IRA DISTRIBUTION', 'Retirement Income', 'own_move')
            h.add('chk', _d(y, m, 19), 'credit', a, 'IRA DISTR TO CHECKING', 'Retirement Income', 'own_move')
    h.add('chk', _d(2025, 11, 21), 'credit', '5000.00', 'FIDELITY IRA DISTR', 'Retirement Income', 'income')
    return h.out()


def h3(rng):
    """A contractor, 2025: client payments the importer filed under Dental (never money back); one refiled by hand."""
    h = _H('H3', 'contractor', {'chk': 'checking'}, 'Limited')
    for y, m in _months(2025, 1, 12):
        if m == 6:
            h.add('chk', _d(y, m, 4), 'credit', '2500.00', 'RIVERBEND DENTAL ACH PMT', 'Side Income', 'income',
                  filed_by='person')
        elif m in (9, 10):                                       # answered "Income" in Needs attention (Rob 2026-11-18)
            h.add('chk', _d(y, m, 4), 'credit', Decimal('2500.00') + m, 'RIVERBEND DENTAL ACH PMT', 'Dental', 'income',
                  said_deposit='income')
        elif m == 11:                                            # answered "Money back for a purchase": nets in Dental
            h.add('chk', _d(y, m, 4), 'credit', Decimal('2500.00') + m, 'RIVERBEND DENTAL ACH PMT', 'Dental', 'refund',
                  cat='Dental', said_deposit='refund')
        else:
            h.add('chk', _d(y, m, 4), 'credit', Decimal('2500.00') + m, 'RIVERBEND DENTAL ACH PMT', 'Dental', 'unknown')
        h.add('chk', _d(y, m, 8), 'debit', _money(rng, 90, 260), 'MEIJER', 'Groceries', 'spending')
        h.add('chk', _d(y, m, 14), 'debit', _money(rng, 30, 80), 'SPEEDWAY', 'Gasoline / Diesel', 'spending')
    h.add('chk', _d(2025, 4, 10), 'debit', '1200.00', 'HOME DEPOT', 'Home Improvement', 'spending')
    h.add('chk', _d(2025, 4, 24), 'credit', '150.00', 'HOME DEPOT', 'Home Improvement', 'refund', cat='Home Improvement')
    return h.out()


def h4(rng):
    """Roommates, 2025: rent paid in full, the roommate's Zelle half marked by the person as paying back the rent."""
    h = _H('H4', 'roommates', {'chk': 'checking'}, 'Verified')
    for y, m in _months(2025, 1, 12):
        h.add('chk', _d(y, m, 1), 'debit', '1800.00', 'OAK APARTMENTS', 'Rent / Mortgage', 'spending')
        h.add('chk', _d(y, m, 2), 'credit', '900.00', 'ZELLE FROM JORDAN', 'Other', 'refund', cat='Rent / Mortgage',
              shared_bill='Rent / Mortgage')
        h.add('chk', _d(y, m, 15), 'credit', '2210.00', 'LIMA MEMORIAL PAYROLL', 'Paycheck / Salary', 'income')
        h.add('chk', _d(y, m, 11), 'debit', _money(rng, 50, 200), 'KROGER', 'Groceries', 'spending')
    return h.out()


def h5(rng):
    """A card and a car loan, 2025: interest, an annual fee, a merchant refund on the card, a payment from a bank
    Groundwork doesn't have, the loan's own interest-payment line."""
    h = _H('H5', 'card and loan', {'chk': 'checking', 'card': 'credit_card', 'loan': 'auto_loan'}, 'Verified')
    for y, m in _months(2025, 1, 12):
        spent = Decimal(0)
        for name, cat, lo, hi in (('AMAZON MKTPLACE', 'Shopping', 20, 160), ('SUNOCO', 'Gasoline / Diesel', 25, 65)):
            a = _money(rng, lo, hi)
            h.add('card', _d(y, m, rng.randint(2, 26)), 'debit', a, name, cat, 'spending')
            spent += a
        h.add('card', _d(y, m, 27), 'debit', _money(rng, 18, 45), 'INTEREST CHARGE ON PURCHASES', 'Interest / Fees',
              'interest_fees')
        h.add('chk', _d(y, m, 15), 'credit', '3105.00', 'CITY OF LIMA PAYROLL', 'Paycheck / Salary', 'income')
        if m % 2 == 0:
            a = (spent * Decimal('0.9')).quantize(Decimal('0.01'))
            h.add('chk', _d(y, m, 24), 'debit', a, 'CHASE CARD EPAY', 'Debt', 'debt_payment')
            h.add('card', _d(y, m, 25), 'credit', a, 'PAYMENT THANK YOU', None, 'own_move')
        else:
            h.add('card', _d(y, m, 25), 'credit', _money(rng, 100, 200), 'AUTOMATIC PAYMENT - THANK YOU', None,
                  'debt_payment')
        h.add('chk', _d(y, m, 20), 'debit', '412.77', 'ALLY AUTO PMT', 'Debt', 'debt_payment')
        h.add('loan', _d(y, m, 21), 'credit', '412.77', 'PAYMENT RECEIVED', None, 'own_move')
        h.add('loan', _d(y, m, 21), 'credit', _money(rng, 60, 110), 'INTEREST PAYMENT', 'Interest & Dividends',
              'debt_payment')
    h.add('card', _d(2025, 3, 2), 'debit', '95.00', 'ANNUAL FEE', 'Interest / Fees', 'interest_fees')
    h.add('card', _d(2025, 5, 3), 'debit', '84.20', 'AMAZON MKTPLACE', 'Shopping', 'spending')
    h.add('card', _d(2025, 5, 19), 'credit', '42.10', 'AMAZON MKTPLACE', 'Shopping', 'refund', cat='Shopping')
    return h.out()


def h6(rng):
    """What the rules can't settle, Mar - May 2025: a same-amount pair with no sign (R3), a deposit filed nowhere, a
    refund larger than the purchase (R5) - and a pair the person confirmed, which is settled."""
    h = _H('H6', 'unknowns', {'chk': 'checking', 'sav': 'savings'}, 'Limited')
    for y, m in _months(2025, 3, 3):
        h.add('chk', _d(y, m, 1), 'credit', '1875.00', 'DOLLAR GENERAL PAYROLL', 'Paycheck / Salary', 'income')
        h.add('chk', _d(y, m, 9), 'debit', _money(rng, 40, 150), 'WALMART', 'Groceries', 'spending')
    # filed Transfer by the importer on the way out; the arriving side typed by hand, not filed - no sign it's a move
    h.add('chk', _d(2025, 3, 12), 'debit', '700.00', 'ONLINE TRANSFER', 'Transfer', 'unknown', allowed={'unknown', 'own_move'})
    h.add('sav', _d(2025, 3, 12), 'credit', '700.00', 'DEPOSIT', None, 'unknown', allowed={'unknown', 'own_move'})
    # the importer's filing for "WEB XFER" (Transfer since 2026-11-18; it was Other), confirmed by the person
    d = h.add('chk', _d(2025, 4, 5), 'debit', '300.00', 'WEB XFER 0042', 'Transfer', 'own_move')
    c = h.add('sav', _d(2025, 4, 6), 'credit', '300.00', 'WEB XFER 0042', None, 'own_move')
    h.said['confirmed'].add((d, c))
    h.add('chk', _d(2025, 4, 17), 'credit', '412.50', 'MOBILE DEPOSIT', None, 'unknown')
    h.add('chk', _d(2025, 5, 2), 'debit', '30.00', 'BIG BOX', 'Shopping', 'spending')
    h.add('chk', _d(2025, 5, 14), 'credit', '300.00', 'BIG BOX', 'Shopping', 'unknown')
    return h.out()


def totals(lines):
    """{month: {spending, income, interest_fees, debt_payment, by_category}} from the lines' own answers."""
    out = {}
    for ln in lines:
        mo = out.setdefault(ln['date'][:7], {'spending': Decimal(0), 'income': Decimal(0), 'interest_fees': Decimal(0),
                                             'debt_payment': Decimal(0), 'by_category': {}})
        a, k = Decimal(str(ln['amount'])), ln['expect']
        if k == 'spending':
            mo['spending'] += a
            mo['by_category'][ln['category']] = mo['by_category'].get(ln['category'], Decimal(0)) + a
        elif k == 'refund':
            mo['spending'] -= a
            c = ln['expect_category']
            mo['by_category'][c] = mo['by_category'].get(c, Decimal(0)) - a
        elif k == 'income':
            mo['income'] += a
        elif k in ('interest_fees', 'debt_payment') and ln['type'] == 'debit':
            mo[k] += a
    return {m: {**{k: float(v) for k, v in mo.items() if k != 'by_category'},
                'by_category': {c: float(v) for c, v in mo['by_category'].items()}} for m, mo in sorted(out.items())}


def households():
    rng = random.Random(SEED)
    return [h1(rng), h2(rng), h3(rng), h4(rng), h5(rng), h6(rng)]
