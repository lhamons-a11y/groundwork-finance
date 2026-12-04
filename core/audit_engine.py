"""The independent audit engine (item 119 U0c / V2 / V3; rules in gw 2.0/AUDIT_ENGINE_SPEC.md).

A second, deliberately simple calculation of Groundwork's figures from the raw lines, written from the spec alone. It
imports NOTHING of Groundwork's (no money_kind, no importer, no server helpers, no database models) - it is given plain
dicts and returns plain dicts - so a mistake in Groundwork's own code can't be repeated here. Money is exact (Decimal,
to the cent). When the rules can't settle something the answer is 'unknown', never a guess.

Slice 1, rules A-1.0: an account's balance against the bank's own running balances.
"""
from collections import OrderedDict
from decimal import Decimal, ROUND_HALF_UP

RULES_A = 'A-1.0'
CENT = Decimal('0.01')
TOL = Decimal('0.005')            # A5: a difference over half a cent is a difference


def _d(v):
    """A money value as an exact Decimal (floats go through their shortest repr, so 0.1 stays 0.1)."""
    return Decimal(repr(v)) if isinstance(v, float) else Decimal(str(v))


def _money(v):
    return float(v.quantize(CENT, rounding=ROUND_HALF_UP))


def _signed(line):
    """A1: a credit adds its amount, a debit subtracts it. Anything else is not a line this rule can read."""
    t = (line.get('type') or '').lower()
    a = _d(line.get('amount') or 0)
    if t == 'credit':
        return a
    if t == 'debit':
        return -a
    return None


def _split(lines):
    """A6: the lines that count, and those left out with their reason. Pending lines are left out (R2)."""
    kept, out = [], []
    for ln in lines:
        if ln.get('pending'):
            out.append({'id': ln.get('id'), 'reason': 'pending - not in your bank\'s balance yet'})
        elif _signed(ln) is None:
            out.append({'id': ln.get('id'), 'reason': 'neither a debit nor a credit - unknown'})
        else:
            kept.append(ln)
    return kept, out


def _by_day(lines):
    days = OrderedDict()
    for ln in sorted(lines, key=lambda l: str(l['date'])):
        days.setdefault(str(ln['date']), []).append(ln)
    return days


def _day_end_bank(day_lines):
    """A2: the bank's balance at the end of a day - the one no other same-day line's 'balance before' leads to.
    None when the day has no bank balance; 'unknown' when its lines don't chain."""
    rb = [ln for ln in day_lines if ln.get('running_balance') is not None]
    if not rb:
        return None
    if len(rb) == 1:
        return _d(rb[0]['running_balance'])
    befores = [_d(ln['running_balance']) - _signed(ln) for ln in rb]
    ends = [ln for ln in rb if not any(abs(_d(ln['running_balance']) - b) <= TOL for b in befores)]
    if len(ends) == 1:
        return _d(ends[0]['running_balance'])
    return 'unknown'


def account_balance(lines, groundwork_figure=None):
    """F1.1 and F1.2 for one account. `lines`: [{id, date (YYYY-MM-DD), type, amount, running_balance or None,
    pending, source}]. `groundwork_figure`: the balance Groundwork shows, to compare. Returns the engine's figure, the
    bank's date, the lines since it (R1 a), what was left out, the chain's first difference (A5) and the outcome (A7)."""
    kept, excluded = _split(lines)
    days = _by_day(kept)
    banked = [(d, _day_end_bank(ls)) for d, ls in days.items()]
    banked = [(d, e) for d, e in banked if e is not None]
    out = {'rules': RULES_A, 'excluded': excluded, 'lines_counted': len(kept)}

    if not banked:                                                     # A4
        total = sum((_signed(l) for l in kept), Decimal(0))
        out.update(figure=_money(total) if kept else None, as_of=None, since=[], since_total=0.0, projected=None,
                   started=None, chain='no bank balance',
                   outcome='Limited' if kept else 'Not verified')
        return _compare(out, groundwork_figure)

    if any(e == 'unknown' for _, e in banked):
        bad = next(d for d, e in banked if e == 'unknown')
        out.update(figure=None, as_of=None, since=[], since_total=0.0, projected=None, started=bad,
                   chain=f"the bank's balances on {bad} don't chain", outcome='Not verified')
        return _compare(out, groundwork_figure)

    # A5: walk forward from the first banked day
    first_day, first_end = banked[0]
    bank_end = dict(banked)
    running, started = first_end, None
    for d, ls in days.items():
        if d <= first_day:
            continue
        running += sum((_signed(l) for l in ls), Decimal(0))
        if d in bank_end and abs(running - bank_end[d]) > TOL:
            started = d
            break
    last_day, last_end = banked[-1]
    since = [l for d, ls in days.items() if d > last_day for l in ls]       # R1 (a)
    since_total = sum((_signed(l) for l in since), Decimal(0))
    out.update(figure=_money(last_end), as_of=last_day,
               since=[{'id': l.get('id'), 'date': str(l['date']), 'amount': _money(_signed(l))} for l in since],
               since_total=_money(since_total), projected=_money(last_end + since_total) if since else None,
               started=started,
               chain='reconciles' if started is None else f'differs from the bank from {started}',
               outcome='Verified' if started is None else 'Not verified')
    return _compare(out, groundwork_figure)


def _compare(out, groundwork_figure):
    """A7: Groundwork's figure against the engine's. A difference is never Verified."""
    out['groundwork'] = groundwork_figure
    if groundwork_figure is None or out.get('figure') is None:
        out['agrees'] = None
        return out
    out['agrees'] = abs(_d(groundwork_figure) - _d(out['figure'])) <= TOL
    if not out['agrees']:
        out['outcome'] = 'Not verified'
        out['difference'] = _money(_d(groundwork_figure) - _d(out['figure']))
    return out


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
# Slice 2, rules B-1.0 (approved 2026-11-18, R3 (a), R4 (a), R5 (a)): spending and income, by month and by category.
# Settled only from the record's structure and what the person said - never the bank's words. What needs a guess is
# 'unknown', counted in nothing, and shown.
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
RULES_B = 'B-1.0'
PAIR_DAYS = 3
REFUND_DAYS = 365                                                     # R5 (a)
DEBT_TYPES = {'credit', 'credit_card', 'loan', 'auto_loan', 'mortgage', 'student_loan', 'line_of_credit', 'heloc'}
INVEST_TYPES = {'investment', 'retirement', 'ira', '401k', 'brokerage'}
# The category tree's own names for these (core/database.py CATEGORY_TREE and what a person may add) - a category's
# NAME as a whole, never a word inside it, so "HOA Fees" under Home stays spending
TREE_INCOME, TREE_TRANSFER, TREE_INTEREST, TREE_DEBT = 'income', 'transfer', 'interest / fees', 'debt'
TREE_CASH = {'cash', 'atm', 'cash / atm', 'cash & atm', 'atm / cash'}


def _ordinal(d):
    y, m, dd = (int(x) for x in str(d)[:10].split('-'))
    # days since a fixed point, enough to compare dates without importing datetime
    a = (14 - m) // 12
    y2, m2 = y + 4800 - a, m + 12 * a - 3
    return dd + (153 * m2 + 2) // 5 + 365 * y2 + y2 // 4 - y2 // 100 + y2 // 400


def _payee(ln):
    return ''.join(ch for ch in (ln.get('payee') or '').lower() if ch.isalpha())


def _chain(categories, name):
    out, seen = [], set()
    while name and name not in seen:
        seen.add(name)
        c = categories.get(name) or {}
        out.append((name, (c.get('type') or '').lower()))
        name = c.get('parent')
    return out


def _filed(categories, name):
    """What a filing says, by the tree: income, transfer, interest, cash, debt, spending, or None (not filed)."""
    if not name:
        return None
    ch = _chain(categories, name)
    names = [n.strip().lower() for n, _ in ch]
    types = [t for _, t in ch]
    if 'transfer' in types or TREE_TRANSFER in names:
        return 'transfer'
    if 'income' in types or TREE_INCOME in names:
        return 'income'
    if TREE_INTEREST in names:
        return 'interest'
    if TREE_DEBT in names:
        return 'debt'
    if any(n in TREE_CASH for n in names):
        return 'cash'
    return 'spending'


def spending_income(lines, accounts, categories, said=None):
    """B1-B7 for a household. `lines`: [{id, account, date, type, amount, pending, payee, category (name or None),
    filed_by ('person' | 'importer'), shared_bill (a bill category's name, the person's word), debt_link (bool, the
    person's), said_deposit ('refund' | 'income' | 'move': the person's answer for a deposit)}]; `accounts` {id: type}; `categories` {name: {type, parent}}; `said` {'confirmed': {(debit id, credit
    id)}, 'rejected': {...}}. Returns {'lines': {id: {kind, category, reason}}, 'months': {...}, 'rules'}."""
    said = said or {}
    confirmed, rejected = set(said.get('confirmed') or ()), set(said.get('rejected') or ())
    acct = {k: (v or '').lower() for k, v in accounts.items()}
    is_debt = lambda ln: acct.get(ln.get('account')) in DEBT_TYPES
    is_inv = lambda ln: acct.get(ln.get('account')) in INVEST_TYPES
    filed = {ln['id']: _filed(categories, ln.get('category')) for ln in lines}
    res = {}
    posted = []
    for ln in lines:                                                          # B1
        if ln.get('pending'):
            res[ln['id']] = {'kind': 'pending', 'category': ln.get('category'), 'reason': 'pending - not posted yet'}
        else:
            posted.append(ln)
    # what was bought, from whom: a debit filed under spending or not at all (before pairing, as a record of purchases)
    bought = {}
    for ln in posted:
        if (ln.get('type') or '').lower() == 'debit' and filed[ln['id']] in ('spending', None):
            bought.setdefault(_payee(ln), []).append(ln)

    def bought_before(ln):
        o = _ordinal(ln['date'])
        return sorted((b for b in bought.get(_payee(ln), []) if _ordinal(b['date']) <= o),
                      key=lambda b: (_ordinal(b['date']), b['id']))

    # B2: moves
    debits = sorted((l for l in posted if (l.get('type') or '').lower() == 'debit'), key=lambda l: (_ordinal(l['date']), l['id']))
    credits = [l for l in posted if (l.get('type') or '').lower() == 'credit']
    used = set()
    # R3 (a): the same amount leaving one of the person's accounts and arriving unfiled (or filed as a move) in another
    # within 3 days, with no sign above, may be a move - unknown on both sides until the person answers
    maybe = {d['id'] for d in debits}
    for d in debits:
        amt = _d(d.get('amount') or 0)
        if amt == 0:
            continue
        fits = []
        for c in credits:
            if c['id'] in used or c.get('account') == d.get('account') or _d(c.get('amount') or 0) != amt:
                continue
            if abs(_ordinal(c['date']) - _ordinal(d['date'])) > PAIR_DAYS or (d['id'], c['id']) in rejected:
                continue
            sign = ((d['id'], c['id']) in confirmed
                    or (is_debt(c) and not bought_before(c))                                    # reaching a card / loan
                    or (filed[d['id']] == 'transfer' and filed[c['id']] == 'transfer')
                    or (is_inv(d) and not is_inv(c) and not is_debt(c)))                        # an IRA paying out to the bank
            if sign:
                fits.append(c)
        if not fits:
            continue
        c = min(fits, key=lambda c: (abs(_ordinal(c['date']) - _ordinal(d['date'])), c['id']))
        used.add(c['id'])
        maybe.discard(d['id'])
        dk = 'debt_payment' if is_debt(c) else 'own_move'
        res[d['id']] = {'kind': dk, 'category': d.get('category'), 'pair': c['id'], 'reason': 'B2/B3 a move'}
        res[c['id']] = {'kind': 'own_move', 'category': c.get('category'), 'pair': d['id'], 'reason': 'B2 a move'}

    for d in debits:
        if d['id'] not in maybe or d['id'] in res or _d(d.get('amount') or 0) == 0:
            continue
        for c in credits:
            if c['id'] in res or c.get('account') == d.get('account') or _d(c.get('amount') or 0) != _d(d['amount']):
                continue
            if abs(_ordinal(c['date']) - _ordinal(d['date'])) > PAIR_DAYS or (d['id'], c['id']) in rejected:
                continue
            if filed[c['id']] in (None, 'transfer', 'debt', 'cash'):
                why = 'B7 the same amount reached another of your accounts - a move? (R3: until you answer)'
                res[d['id']] = {'kind': 'unknown', 'category': d.get('category'), 'reason': why}
                res[c['id']] = {'kind': 'unknown', 'category': c.get('category'), 'reason': why}
                break

    # B5 (R5 a): money back up to what was bought from the payee in the 365 days before, less money back already given
    refunded = {}

    def refund_room(ln):
        o = _ordinal(ln['date'])
        p = _payee(ln)
        spent = sum((_d(b['amount']) for b in bought.get(p, []) if o - REFUND_DAYS <= _ordinal(b['date']) <= o
                     and res.get(b['id'], {}).get('kind') in (None, 'spending')), Decimal(0))
        back = sum((a for when, a in refunded.get(p, []) if o - REFUND_DAYS <= when <= o), Decimal(0))
        return spent - back

    for ln in sorted(posted, key=lambda l: (_ordinal(l['date']), l['id'])):
        if ln['id'] in res:
            continue
        t, f, cat = (ln.get('type') or '').lower(), filed[ln['id']], ln.get('category')
        if t == 'debit':
            if ln.get('debt_link'):
                r = ('debt_payment', cat, 'B3 linked to a debt by you')
            elif f == 'interest':
                r = ('interest_fees', cat, 'B6 interest and fees')
            elif f == 'cash':
                r = ('cash_out', cat, 'B6 cash taken out')
            elif f in ('spending', None):
                r = ('spending', cat, 'B6 spending')
            else:
                r = ('unknown', cat, f'B7 a payment filed as {f} with no other side on record')
        elif t == 'credit':
            before = bought_before(ln)
            said_dep = ln.get('said_deposit')                     # the person's answer in Needs attention
            if said_dep in ('refund', 'income', 'move'):
                kd = {'refund': 'refund', 'income': 'income', 'move': 'own_move'}[said_dep]
                r = (kd, (cat if f == 'spending' else 'Other') if kd == 'refund' else cat, f'B4/B5 you said: {said_dep}')
            elif ln.get('shared_bill'):
                r = ('refund', ln['shared_bill'], 'B5 you said it paid you back for this bill')
            elif is_debt(ln):                                                  # B3: nothing on a card or loan is income
                if f in ('spending', None) and before and _d(ln['amount']) <= refund_room(ln) + TOL:
                    r = ('refund', before[-1].get('category') or 'Other', 'B5 money back from a merchant you bought from')
                elif f in ('income', 'transfer', 'debt', None):
                    r = ('debt_payment', cat, "B3 the debt's own side of a payment")
                else:
                    r = ('unknown', cat, 'B7 a credit on a debt from a payee never bought from')
            elif f == 'income':
                r = ('income', cat, 'B4 income')
            elif f == 'spending' and ln.get('filed_by') == 'person':
                r = ('refund', (before[-1].get('category') if before else None) or cat, 'B5 you filed it as money back')
            elif f == 'spending' and before:
                if _d(ln['amount']) <= refund_room(ln) + TOL:
                    r = ('refund', before[-1].get('category') or cat, 'B5 money back from a payee you bought from')
                else:
                    r = ('unknown', cat, 'B7 more than was bought from this payee in the year before (R5)')
            elif f == 'spending':
                r = ('unknown', cat, 'B7 a deposit filed under spending from a payee never bought from')
            elif f is None:
                r = ('unknown', cat, 'B7 a deposit filed nowhere')
            else:
                r = ('unknown', cat, f'B7 a deposit filed as {f} with no other side on record')
        else:
            r = ('unknown', cat, 'B7 neither a debit nor a credit')
        if r[0] == 'refund':
            refunded.setdefault(_payee(ln), []).append((_ordinal(ln['date']), _d(ln['amount'])))
        res[ln['id']] = {'kind': r[0], 'category': r[1], 'reason': r[2]}
    return {'rules': RULES_B, 'lines': res, 'months': _months(lines, res)}


def _months(lines, res):
    out = {}
    for ln in lines:
        m = str(ln['date'])[:7]
        k = res[ln['id']]
        a = _d(ln.get('amount') or 0)
        mo = out.setdefault(m, {'spending': Decimal(0), 'by_category': {}, 'income': Decimal(0), 'interest_fees': Decimal(0),
                                'cash_out': Decimal(0), 'own_move': Decimal(0), 'debt_payment': Decimal(0),
                                'unknown': Decimal(0), 'unknown_lines': 0, 'pending': 0})
        kind, debit = k['kind'], (ln.get('type') or '').lower() == 'debit'
        if kind == 'spending':
            mo['spending'] += a
            mo['by_category'][k['category'] or 'Uncategorized'] = mo['by_category'].get(k['category'] or 'Uncategorized', Decimal(0)) + a
        elif kind == 'refund':
            mo['spending'] -= a
            mo['by_category'][k['category'] or 'Other'] = mo['by_category'].get(k['category'] or 'Other', Decimal(0)) - a
        elif kind == 'income':
            mo['income'] += a
        elif kind in ('interest_fees', 'cash_out') and debit:
            mo[kind] += a
        elif kind in ('own_move', 'debt_payment') and debit:
            mo[kind] += a
        elif kind == 'unknown':
            mo['unknown'] += a
            mo['unknown_lines'] += 1
        elif kind == 'pending':
            mo['pending'] += 1
    for mo in out.values():
        for key in ('spending', 'income', 'interest_fees', 'cash_out', 'own_move', 'debt_payment', 'unknown'):
            mo[key] = _money(mo[key])
        mo['by_category'] = {c: _money(v) for c, v in sorted(mo['by_category'].items())}
    return dict(sorted(out.items()))


def compare_kinds(lines, engine, groundwork):
    """B8 per month. `groundwork` {line id: {kind, category}}. A settled line where Groundwork's kind (or a refund's
    category) differs makes the month Not verified; unknown lines alone make it Limited. Each month lists what differs
    and every unknown line with what Groundwork did with it."""
    out = {m: {'outcome': 'Verified', 'differs': [], 'unknown': []} for m in engine['months']}
    for ln in lines:
        m, e = str(ln['date'])[:7], engine['lines'][ln['id']]
        g = groundwork.get(ln['id']) or {'kind': 'unknown', 'category': None}
        if e['kind'] == 'unknown':
            out[m]['unknown'].append({'id': ln['id'], 'amount': _money(_d(ln.get('amount') or 0)), 'reason': e['reason'],
                                      'groundwork': g['kind']})
        elif g['kind'] != e['kind'] or (e['kind'] == 'refund' and g.get('category') != e['category']):
            out[m]['differs'].append({'id': ln['id'], 'engine': [e['kind'], e['category']],
                                      'groundwork': [g['kind'], g.get('category')]})
    for mo in out.values():
        mo['outcome'] = 'Not verified' if mo['differs'] else 'Limited' if mo['unknown'] else 'Verified'
    return out


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
# Slice 3, rules C-1.0 (approved 2026-11-19, R6-R10 (a)): net worth. Each dollar has exactly one source; anything the
# rules can't place is named, never quietly added or dropped. Balances come from slice 1's own rules (account_balance).
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
RULES_C = 'C-1.0'
CASH_TYPES = {'checking', 'savings'}
OWED_TYPES = {'credit', 'credit_card', 'loan', 'line_of_credit', 'mortgage', 'heloc'}
INVEST_KIND = {'ira': 'ira', '401k': '401k', 'retirement': 'retirement', 'investment': 'brokerage',
               'brokerage': 'brokerage'}
HEALTH_TYPES = {'hsa', 'fsa'}
PRICE_DAYS = 7                                                        # C3: an older price makes the result Limited


def _owed(lines, figure, source):
    """C2: what a card or loan owes from the bank's balance, read the way the file counts. Consecutive banked lines
    say it: a balance that falls by a charge is the account's view (owed = -balance), one that rises by it is the
    owed view (owed = balance). Nothing to tell: an OFX / QFX file is the account's view by its format; otherwise the
    sign is unknown - counted as owed (its size) and the result is Limited. Returns (owed, sign_known)."""
    rows = sorted((l for l in lines if not l.get('pending') and l.get('running_balance') is not None
                   and _signed(l) is not None), key=lambda l: (str(l['date']), l.get('id') or 0))
    acct = owedv = 0
    for a, b in zip(rows, rows[1:]):
        diff, sg = _d(b['running_balance']) - _d(a['running_balance']), _signed(b)
        if abs(sg) <= TOL:
            continue
        if abs(diff - sg) <= TOL:
            acct += 1
        elif abs(diff + sg) <= TOL:
            owedv += 1
    f = _d(figure)
    if acct > owedv or (acct == owedv and (source or '').lower() in ('ofx', 'qfx')):
        return -f, True
    if owedv > acct:
        return f, True
    return abs(f), False


def _pension_pv(p):
    """C4 / R8: Groundwork's stated estimate - the annual benefit as an annuity at 3% over the remaining life
    expectancy at the retirement age (18.5 / 21.1 / 19.8 years at 65 for male / female / neutral, 0.8 a year either
    side, at least 1), to the dollar."""
    annual = _d(p.get('monthly') or 0) * 12
    age = int(p.get('age') or 65)
    base = {'male': Decimal('18.5'), 'female': Decimal('21.1')}.get(p.get('gender') or '', Decimal('19.8'))
    n = max(Decimal(1), base - Decimal('0.8') * (age - 65))
    # (1 - 1.03^-n) / 0.03 with a fractional n: computed in float, as the estimate it is, then to the dollar
    factor = (1 - 1.03 ** (-float(n))) / 0.03
    return Decimal(round(float(annual) * factor))


def net_worth(state, groundwork=None):
    """F3.1 / F3.2 from the sources. `state`: {today, accounts:[{id, name, type, active, source, lines}],
    debts:[{id, name, type, balance, paid_off, end_date, linked_account}], holdings:[{account, ticker, shares, price,
    price_date}], typed:{savings, savings_source, brokerage, k401, ira, cash, home, mortgage}, pensions:[{monthly, age,
    gender}]}. `groundwork`: {name: {assets, liabilities}} for each copy of the sum to compare (C7)."""
    today = str(state.get('today'))
    typed = state.get('typed') or {}
    t = lambda k: _d(typed.get(k) or 0)
    parts, left_out, limited, notes = [], [], [], []

    def part(side, label, amount, source, limit=None):
        parts.append({'side': side, 'label': label, 'amount': _money(amount), 'source': source})
        if limit:
            limited.append(f'{label}: {limit}')

    accts = [a for a in state.get('accounts') or [] if a.get('active', True)]
    bal = {}
    for a in accts:
        r = account_balance(a.get('lines') or [])
        bal[a['id']] = r if r.get('as_of') else None               # C1: a bank balance, or unknown

    # ── assets ──
    cash_accts = [a for a in accts if (a.get('type') or '').lower() in CASH_TYPES]
    if typed.get('savings_source') in ('typed', 'unconfirmed') and t('savings') > 0:
        part('asset', 'Checking & savings (as you typed it)', t('savings'), 'typed', 'typed by you')
    else:
        for a in cash_accts:
            if bal[a['id']]:
                part('asset', a['name'], _d(bal[a['id']]['figure']), 'bank',
                     None if bal[a['id']]['outcome'] == 'Verified' else 'the balance is ' + bal[a['id']]['outcome'])
            else:
                left_out.append(f"{a['name']}: no bank balance on record")

    tracked = {h['account'] for h in state.get('holdings') or []}
    if t('brokerage') > 0:
        part('asset', 'Brokerage (as you typed it)', t('brokerage'), 'typed', 'typed by you')
    else:
        for h in state.get('holdings') or []:
            if h.get('price') is None:
                left_out.append(f"{h['ticker']}: no price on record")
                continue
            age = _ordinal(today) - _ordinal(h['price_date']) if h.get('price_date') else None
            part('asset', f"{h['ticker']} holding", _d(h['shares']) * _d(h['price']), 'priced',
                 None if age is not None and age <= PRICE_DAYS else f"price {age if age is not None else '?'} days old")
    for k, label in (('k401', '401(k) (as you typed it)'), ('ira', 'IRA (as you typed it)')):
        if t(k) > 0:
            part('asset', label, t(k), 'typed', 'typed by you')
    for a in accts:
        kind = INVEST_KIND.get((a.get('type') or '').lower())
        if not kind or a['id'] in tracked:
            continue
        if (kind == 'ira' and t('ira') > 0) or (kind == '401k' and t('k401') > 0) or \
                (kind == 'retirement' and (t('ira') > 0 or t('k401') > 0)):
            notes.append(f"{a['name']}: not added - a typed figure may be the same money")
            continue
        if bal[a['id']]:
            part('asset', a['name'], _d(bal[a['id']]['figure']), 'bank')
        else:
            left_out.append(f"{a['name']}: no bank balance on record")
    if t('cash') > 0:                                                  # R10 (a)
        part('asset', 'Cash (as you typed it)', t('cash'), 'typed', 'typed by you')
    for a in accts:
        ty = (a.get('type') or '').lower()
        if ty == 'cash':
            if t('cash') > 0:
                notes.append(f"{a['name']}: not added - a typed Cash figure may be the same money")
            elif bal[a['id']]:
                part('asset', a['name'], _d(bal[a['id']]['figure']), 'bank')
            else:
                left_out.append(f"{a['name']}: no bank balance on record")
        elif ty == 'other':
            left_out.append(f"{a['name']}: an Other account - own or owe not said")
        elif ty in HEALTH_TYPES:
            if bal[a['id']]:
                part('asset', a['name'], _d(bal[a['id']]['figure']), 'bank')
            else:
                left_out.append(f"{a['name']}: no balance on record yet")
    if t('home') > 0:
        part('asset', 'Home value (as you typed it)', t('home'), 'typed', 'typed by you')
    for i, p in enumerate(state.get('pensions') or []):               # R8 (a)
        pv = _pension_pv(p)
        if pv > 0:
            part('asset', f'Pension {i + 1} (estimated value)', pv, 'estimate', 'an estimate')

    # ── liabilities ──
    debts = state.get('debts') or []
    linked = {d.get('linked_account') for d in debts if d.get('linked_account') is not None}
    by_id = {a['id']: a for a in accts}
    credit = Decimal(0)
    mortgage_on_page = False
    for d in debts:
        if d.get('paid_off'):
            continue
        amt, src = _d(d.get('balance') or 0), 'debt page'
        a = by_id.get(d.get('linked_account'))
        if a and bal[a['id']]:                                         # R7 (a): the bank's, when its sign is known
            o, known = _owed(a.get('lines') or [], bal[a['id']]['figure'], a.get('source'))
            if known:
                if abs(o - amt) > TOL:
                    notes.append(f"{d['name']}: Debt page {_money(amt)}, bank {_money(o)} - the bank's is used")
                amt, src = o, 'bank'
        if amt < 0 and src == 'bank':
            credit += -amt                                             # R6 (a)
            continue
        if amt <= TOL:
            continue
        if d.get('end_date') and str(d['end_date']) < today:          # R9 (a): still counted, named
            notes.append(f"{d['name']}: end date {d['end_date']} passed, {_money(amt)} still owed")
        if (d.get('type') or '') == 'mortgage':
            mortgage_on_page = True
        part('liability', d['name'], amt, src)
    if not mortgage_on_page and t('mortgage') > 0:
        part('liability', 'Mortgage (as you typed it)', t('mortgage'), 'typed', 'typed by you')
    for a in accts:
        if (a.get('type') or '').lower() not in OWED_TYPES or a['id'] in linked:
            continue
        if not bal[a['id']]:
            left_out.append(f"{a['name']}: no bank balance on record")
            continue
        o, known = _owed(a.get('lines') or [], bal[a['id']]['figure'], a.get('source'))
        if known and o < 0:
            credit += -o
            continue
        part('liability', a['name'], o, 'bank', None if known else "can't tell from the file whether it is owed or a credit")

    assets = sum((_d(p['amount']) for p in parts if p['side'] == 'asset'), Decimal(0))
    owed_total = sum((_d(p['amount']) for p in parts if p['side'] == 'liability'), Decimal(0))
    liabilities = max(Decimal(0), owed_total - credit)                # R6 (a)
    assets += max(Decimal(0), credit - owed_total)
    out = {'rules': RULES_C, 'assets': _money(assets), 'liabilities': _money(liabilities),
           'net_worth': _money(assets - liabilities), 'credit': _money(credit), 'parts': parts,
           'left_out': left_out, 'limited': limited, 'notes': notes,
           'outcome': 'Limited' if (limited or left_out) else 'Verified', 'copies': {}}
    for name, g in (groundwork or {}).items():                        # C7: every copy, to the cent
        ok = g is not None and abs(_d(g.get('assets') or 0) - assets) <= TOL \
            and abs(_d(g.get('liabilities') or 0) - liabilities) <= TOL
        out['copies'][name] = {'agrees': ok, 'assets': (g or {}).get('assets'), 'liabilities': (g or {}).get('liabilities')}
        if not ok:
            out['outcome'] = 'Not verified'
    return out


def history(snapshots):
    """C8: the month rows a chart may draw - for each month the latest snapshot with figures; a month whose only
    records are all zero is 'without figures', never $0. Each drawn row's net worth must be assets - liabilities."""
    by = OrderedDict()
    for s in sorted(snapshots, key=lambda s: (s['date'], s.get('id') or 0)):
        by.setdefault(s['date'], []).append(s)
    drawn, without, bad = [], [], []
    for m, rows in by.items():
        real = [r for r in rows if _d(r.get('assets') or 0) or _d(r.get('liabilities') or 0) or _d(r.get('net_worth') or 0)]
        if real:
            r = real[-1]
            drawn.append({'date': m, 'net_worth': _money(_d(r.get('net_worth') or 0))})
            if abs(_d(r.get('assets') or 0) - _d(r.get('liabilities') or 0) - _d(r.get('net_worth') or 0)) > TOL:
                bad.append(m)
        else:
            without.append(m)
    return {'drawn': drawn, 'without_figures': without, 'unbalanced': bad}


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
# Slice 4, rules D-1.0 (approved 2026-11-19, R11-R13 (a)): debt payoff and interest. A projection, so the engine shows
# Groundwork follows its own stated rules, from the right inputs, everywhere it is shown.
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
RULES_D = 'D-1.0'
MAX_PAYOFF_MONTHS = 600                                                # D5: 50 years
CLEARED = Decimal('0.01')
GUESS_MINIMUM = Decimal(25)                                            # R11 (a): a missing minimum, named
FORGIVE_TOTAL = {'pslf': 120, 'ibr': 240, 'paye': 240, 'save': 240, 'other': 120}


def _months_between(today, end):
    t, e = str(today), str(end)
    return (int(e[:4]) - int(t[:4])) * 12 + (int(e[5:7]) - int(t[5:7]))


def _month_after(today, n):
    y, m = int(str(today)[:4]), int(str(today)[5:7]) + n
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f'{y:04d}-{m:02d}'


def _mortgage_pi(d, bal, today):
    """D7: the fixed-rate payment that clears the balance at the APR by the maturity date, to the cent; None when the
    split can't be known (no payment, balance, APR or maturity date)."""
    if d.get('type') != 'mortgage' or d.get('minimum') is None or d.get('apr') is None or not d.get('end_date') \
            or bal <= 0:
        return None
    n = _months_between(today, d['end_date'])
    if n < 1:
        return None
    r = _d(d['apr']) / 1200
    if r == 0:
        pi = bal / n
    else:
        pi = Decimal(repr(float(bal) * float(r) / (1 - (1 + float(r)) ** -n)))
    pi = pi.quantize(CENT, rounding=ROUND_HALF_UP)
    pay = _d(d['minimum'])
    return pay if pi >= pay else pi


def debts(state):
    """F4.1-F4.4 for a household. `state`: {today, plan (None = never saved), strategy, incomes:[monthly amounts],
    debts:[{name, type, balance, apr, minimum, end_date, paid_off, bank_owed, forgive:{program, made} | True}]} -
    debts in Debt page order; apr / minimum None when not entered; bank_owed the linked account's owed figure when the
    file states it (D2). Returns the figures with their working and the outcome's reasons."""
    today = str(state['today'])
    month = today[:7]
    named, limited = [], []
    ins = []
    for d in state.get('debts') or []:
        if d.get('paid_off'):
            continue
        lease = d.get('type') == 'lease'
        if lease and d.get('end_date') and str(d['end_date'])[:7] < month:
            continue                                                   # D1: a lease is in until its end month
        bal = _d(d['bank_owed']) if d.get('bank_owed') is not None else _d(d.get('balance') or 0)
        if bal <= CLEARED:
            continue
        ins.append((d, bal))
    # F4.2: whole payments (escrow leaves the account too); a missing minimum is nothing owed on record
    minimums = sum((_d(d['minimum']) for d, _ in ins if d.get('minimum') is not None), Decimal(0))
    plan = state.get('plan')
    month_amount = minimums if plan is None or _d(plan) < minimums else _d(plan)
    # F4.3
    per_day = sum((b * _d(d['apr']) / 100 / 365 for d, b in ins if d.get('apr') is not None), Decimal(0))
    income = sum((_d(i) for i in state.get('incomes') or []), Decimal(0))
    dti = (minimums / income * 100) if income else None

    # F4.1: the payoff engine's inputs
    sim, escrow = [], Decimal(0)
    for d, bal in ins:
        pi = _mortgage_pi(d, bal, today)
        if d.get('type') == 'mortgage' and pi is None:
            limited.append(f"{d['name']}: no maturity date or APR - the whole payment counted as reducing the debt")
        if pi is not None:
            escrow += _d(d['minimum']) - pi
            m = pi
        elif d.get('minimum') is None:
            m = GUESS_MINIMUM
            limited.append(f"{d['name']}: no minimum entered - ${GUESS_MINIMUM} assumed")
        else:
            m = _d(d['minimum'])                                       # R11 (a): $0 is $0
        apr_missing = d.get('apr') is None and d.get('type') != 'lease'
        if apr_missing:
            limited.append(f"{d['name']}: no APR entered - the date is the earliest it can be")
        fg, forgive_after = d.get('forgive'), None
        if fg is True or (isinstance(fg, dict) and fg.get('made') is None):
            limited.append(f"{d['name']}: on a forgiveness plan with no payment count - undated")
            named.append(d['name'])
        elif isinstance(fg, dict):
            forgive_after = FORGIVE_TOTAL.get(fg.get('program') or 'pslf', 120) - int(fg['made'])
        sim.append({'name': d['name'], 'bal': bal, 'apr': _d(d.get('apr') or 0), 'min': m,
                    'lease': d.get('type') == 'lease', 'end': str(d['end_date'])[:7] if d.get('end_date') else None,
                    'pslf': bool(fg), 'forgive_after': forgive_after, 'apr_missing': apr_missing})
    budget = (minimums if plan is None else _d(plan)) - escrow
    total_min = sum((c['min'] for c in sim), Decimal(0))
    out = {'rules': RULES_D, 'in': [d['name'] for d, _ in ins], 'minimums': _money(minimums),
           'month_amount': _money(month_amount), 'per_day': _money(per_day),
           'dti': None if dti is None else float(dti.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)),
           'escrow': _money(escrow), 'budget': _money(budget), 'undated': named, 'limited': limited,
           'bound': any(c['apr_missing'] for c in sim)}
    if not sim:
        out.update(payoff=None, reason='no debt')
        return out
    if budget < total_min - TOL:
        out.update(payoff=None, reason='below the minimums', gap=_money(total_min - budget))
        return out
    order = [c for c in sim if not c['lease'] and not c['pslf']]
    order = sorted(order, key=(lambda c: c['bal']) if state.get('strategy') == 'snowball' else (lambda c: -c['apr']))
    bals = {c['name']: c['bal'] for c in sim}
    for c in sim:
        if c['forgive_after'] is not None and c['forgive_after'] <= 0:
            bals[c['name']] = Decimal(0)
    interest, cleared, n = Decimal(0), {}, 0
    while n < MAX_PAYOFF_MONTHS and any(b > CLEARED for b in bals.values()):
        n += 1
        key = _month_after(today, n)
        extra = budget
        for c in sim:
            if bals[c['name']] <= 0:
                continue
            if c['lease'] and c['end'] and key > c['end']:
                bals[c['name']] = Decimal(0)
                continue
            i = bals[c['name']] * c['apr'] / 1200                      # D3: before the payment
            bals[c['name']] += i
            interest += i
            pay = min(c['min'], bals[c['name']])
            bals[c['name']] -= pay
            extra -= pay
        for c in sim:
            if c['forgive_after'] is not None and n >= c['forgive_after']:
                bals[c['name']] = Decimal(0)
        for c in order:
            if extra <= CLEARED:
                break
            if bals[c['name']] <= 0:
                continue
            a = min(extra, bals[c['name']])
            bals[c['name']] -= a
            extra -= a
        for c in sim:
            if bals[c['name']] <= CLEARED and c['name'] not in cleared:
                cleared[c['name']] = n
    if any(b > CLEARED for b in bals.values()):
        out.update(payoff=None, reason='never clears')
        return out
    out['payoff'] = {'months': n, 'date': _month_after(today, n), 'interest': int(interest.quantize(Decimal(1), rounding=ROUND_HALF_UP)),
                     'cleared': cleared}
    return out


def compare_debts(engine, groundwork):
    """D10: each of Groundwork's copies against the engine. `groundwork`: {name: {in, minimums, month_amount, per_day,
    dti, months, interest, cleared}} - any key a copy doesn't have is not compared. Returns {name: [differences]}."""
    out = {}
    p = engine.get('payoff') or {}
    want = {'in': sorted(engine['in']), 'minimums': engine['minimums'], 'month_amount': engine['month_amount'],
            'per_day': engine['per_day'], 'dti': engine['dti'], 'months': p.get('months'),
            'interest': p.get('interest'), 'cleared': p.get('cleared')}
    for name, g in groundwork.items():
        diffs = []
        for k, v in (g or {}).items():
            if k not in want:
                continue
            w = want[k]
            if k == 'in':
                v = sorted(v or [])
            if k in ('minimums', 'month_amount', 'per_day') and v is not None and w is not None:
                same = abs(_d(v) - _d(w)) <= TOL
            elif k == 'interest' and v is not None and w is not None:
                same = abs(int(v) - int(w)) <= 1                       # to the dollar (each side rounds once)
            elif k == 'dti' and v is not None and w is not None:
                same = abs(float(v) - float(w)) <= 0.05
            else:
                same = v == w
            if not same:
                diffs.append(f'{k}: {v} vs {w}')
        out[name] = diffs
    return out


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
# Slice 5, rules E-1.0 (approved 2026-11-19, R14-R16 (a)): what's left each month, and what a purchase does to it.
# Where a figure is unsure the answer leans against the purchase.
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
RULES_E = 'E-1.0'
DRIFT = Decimal('0.10')


def left_each_month(state):
    """F5.1 / F5.2. `state`: slice 4's debt state (today, plan, debts) plus incomes:[monthly], ledger_income:[last three
    full months, oldest first], expenses:[{name, amount, month_amount}], goals:[monthly], purchase:{monthly, replaces
    (a debt's name), is_debt}. Returns what's left on the Budget page and in Before You Buy, with the purchase."""
    d = debts({**state, 'incomes': state.get('incomes') or []})
    typed = sum((_d(i) for i in state.get('incomes') or []), Decimal(0))
    led = [_d(x) for x in state.get('ledger_income') or []]
    avg = (sum(led, Decimal(0)) / 3).quantize(CENT, rounding=ROUND_HALF_UP) if len(led) == 3 else None
    short = bool(typed > 0 and avg is not None and all(x > TOL for x in led) and avg < typed * (1 - DRIFT) - TOL)   # R16
    out_rows = sum((_d(e['month_amount'] if e.get('month_amount') is not None else e['amount'])
                    for e in state.get('expenses') or []), Decimal(0))
    estimates = [e['name'] for e in state.get('expenses') or []
                 if e.get('month_amount') is not None and abs(_d(e['month_amount']) - _d(e['amount'])) > TOL]   # R15
    goals = sum((_d(g) for g in state.get('goals') or []), Decimal(0))
    debt_out = _d(d['month_amount'])                                    # R14 (a): the plan, never below the minimums
    budget_left = typed - out_rows - debt_out - goals
    income_used = avg if short else typed
    p = state.get('purchase') or {}
    monthly = _d(p.get('monthly') or 0)
    # E4: a vehicle replacing a debt - that debt leaves the month's amount and the minimums
    rep = p.get('replaces')
    if rep:
        d2 = debts({**state, 'debts': [x for x in state.get('debts') or [] if x['name'] != rep]})
        debt_out_with, mins_with = _d(d2['month_amount']), _d(d2['minimums'])
    else:
        debt_out_with, mins_with = debt_out, _d(d['minimums'])
    byb_before = income_used - out_rows - debt_out - goals
    byb_with = income_used - out_rows - debt_out_with - goals - monthly
    dti_with = ((mins_with + (monthly if p.get('is_debt') else 0)) / income_used * 100) if income_used else None
    return {'rules': RULES_E, 'typed_income': _money(typed), 'ledger_average': None if avg is None else _money(avg),
            'short': short, 'income_used': _money(income_used), 'expenses': _money(out_rows),
            'debt_out': _money(debt_out), 'goals': _money(goals), 'budget_left': _money(budget_left),
            'byb_before': _money(byb_before), 'byb_with': _money(byb_with),
            'dti_with': None if dti_with is None else float(dti_with.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)),
            'estimates': estimates, 'per_day': d['per_day'],
            'outcome': 'Limited' if (short or estimates) else 'Verified'}


def loan(price, down, apr, months):
    """E7: the fixed-rate payment that clears price less down at the APR over the term, to the cent, and the total
    paid and interest on those cent payments."""
    principal = _d(price) - _d(down or 0)
    r = _d(apr) / 1200
    if r == 0:
        pay = (principal / months).quantize(CENT, rounding=ROUND_HALF_UP)
    else:
        pay = Decimal(repr(float(principal) * float(r) / (1 - (1 + float(r)) ** -months))).quantize(CENT, rounding=ROUND_HALF_UP)
    total = pay * months
    return {'payment': _money(pay), 'total': _money(total), 'interest': _money(total - principal)}
