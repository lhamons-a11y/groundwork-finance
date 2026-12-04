"""Item 68 B6/B7 (gw 2.0/BILLS_AND_PAYING.md): "can I pay this?" against the person's buffer, and "paid?".

The engine only computes. Every answer carries its working and names what it can't see; nothing here decides, pays,
or writes. A buffer the person never set is never assumed (AP9), and an account whose last download is more than 24
hours old says so first (Rob, 2026-10-10).
"""
from datetime import timedelta

STALE_AFTER = timedelta(hours=24)
CANT_SEE = 'Not counted: pending charges, holds, and checks that are not in the download yet.'
NEAR_SHARE = 0.10                       # a payment within 10% of the bill is asked about, never assumed
BEFORE_DUE, AFTER_DUE = timedelta(days=25), timedelta(days=10)
READ_BEFORE = timedelta(days=5)      # QA 2026-11-11 C6: a payment made just before the bill was read still counts


def _money(x):
    return f'${x:,.2f}'


def pay_check(balance, balance_as_of, last_download, buffer, bill_amount, earlier, now, paid=False):
    """balance: the account's figure (the bank's own running balance where it gave one) or None; balance_as_of: its
    date or None; last_download: when the account's transactions last came in (datetime) or None; buffer: the
    person's own floor or None; bill_amount: the confirmed bill's amount or None; earlier: [(name, amount)] of
    confirmed bills due before this one from the same account, not yet seen paid - (name, amount, why) names why it
    comes first ('due the same day', 'overdue'); now: datetime. paid: this bill's payment is already in the balance
    (QA 2026-11-11 C9) - it is not taken off a second time.

    {'state': 'fits' | 'below' | 'unknown', 'after', 'margin', 'stale', 'stale_hours', 'working': [str],
     'missing': [str], 'cant_see': str}"""
    out = {'state': 'unknown', 'after': None, 'margin': None, 'stale': False, 'stale_hours': None, 'working': [],
           'missing': [], 'cant_see': CANT_SEE}
    if last_download is not None:
        age = now - last_download
        out['stale'] = age > STALE_AFTER
        out['stale_hours'] = int(age.total_seconds() // 3600)
    if last_download is None or balance is None:
        out['missing'].append('a downloaded balance for this account')
    if buffer is None:
        out['missing'].append('the amount you want to always leave in this account')
    if bill_amount is None:
        out['missing'].append("the bill's amount")
    if out['missing']:
        return out
    earlier_total = round(sum(e[1] for e in earlier), 2)
    this = 0.0 if paid else bill_amount
    after = round(balance - earlier_total - this, 2)
    margin = round(after - buffer, 2)
    out.update(after=after, margin=margin, state='fits' if margin >= 0 else 'below')
    as_of = f' as of {balance_as_of:%b} {balance_as_of.day}' if balance_as_of else ''
    out['working'] = ([f'Balance {_money(balance)}{as_of}']
                      + [f'minus {e[0]} {_money(e[1])} ({e[2] if len(e) > 2 else "due earlier"})' for e in earlier]
                      + [f'this bill {_money(bill_amount)} is already paid - in the balance, not taken off again' if paid
                         else f'minus this bill {_money(bill_amount)}', f'= {_money(after)}',
                         f'your floor {_money(buffer)}: {_money(abs(margin))} {"above" if margin >= 0 else "below"}'])
    return out


def paid_match(bill_amount, due, name, txns, answer=None, read_at=None, taken=()):
    """Look for the bill's payment among the paying account's transactions. txns: dicts with id, date, amount, type,
    description, running_balance. answer: the person's own word on a transaction ({'yes': id | None, 'no': [ids]}).

    {'state': 'paid' | 'near' | 'not_seen' | 'unknown', 'txn': {...} | None, 'lowest': (amount, date) | None}
    A match rests on a transaction and shows it; a near-match is asked about; nothing is assumed.

    QA 2026-11-11 C6 (F6): 'paid' needs the amount AND the payee (a word of `name` in the description) AND a date
    in this bill's own cycle - not before READ_BEFORE days ahead of when this bill was read (read_at), so last
    month's late payment is not this month's. An amount alone is only 'near' (asked about). taken: transaction ids
    already counted for another bill - one payment pays one bill."""
    if bill_amount is None or due is None:
        return {'state': 'unknown', 'txn': None, 'lowest': None}
    answer = answer or {}
    rejected = set(answer.get('no') or [])
    start = due - BEFORE_DUE
    if read_at is not None:
        start = max(start, (read_at.date() if hasattr(read_at, 'date') else read_at) - READ_BEFORE)
    debits = [t for t in txns if t.get('type') == 'debit' and start <= t['date'] <= due + AFTER_DUE
              and t['id'] not in rejected and t['id'] not in taken]
    words = [w for w in str(name or '').lower().split() if len(w) >= 3]
    payee = lambda t: any(w in str(t.get('description') or '').lower() for w in words)     # noqa: E731
    chosen = next((t for t in txns if answer.get('yes') is not None and t['id'] == answer.get('yes')), None)
    state = 'paid' if chosen else None
    if not chosen:
        exact = sorted((t for t in debits if abs(t['amount'] - bill_amount) < 0.005 and payee(t)),
                       key=lambda t: abs((t['date'] - due).days))
        if exact:
            chosen, state = exact[0], 'paid'
    if not chosen:
        near = sorted((t for t in debits if abs(t['amount'] - bill_amount) <= bill_amount * NEAR_SHARE or payee(t)),
                      key=lambda t: (abs(t['amount'] - bill_amount), abs((t['date'] - due).days)))
        if near:
            return {'state': 'near', 'txn': near[0], 'lowest': None}
        return {'state': 'not_seen', 'txn': None, 'lowest': None}
    # QA 2026-11-11 C7 (F7): a balance of exactly $0.00 is a balance - only a missing one is skipped
    after = [t for t in txns if t['date'] >= chosen['date'] and t.get('running_balance') is not None]
    lowest = min(((t['running_balance'], t['date']) for t in after), default=None)
    return {'state': state, 'txn': chosen, 'lowest': lowest}
