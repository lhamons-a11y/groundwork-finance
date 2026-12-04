"""A deposit Groundwork can't place, asked once (Rob 2026-11-18, after item 119 slice 2).

money_kind gives a deposit the kind 'unknown' when nothing in the record settles it - a client's payment filed under a
spending category by the importer, a deposit filed nowhere, money back larger than anything bought from that payee
(R5 a). Unknown is counted in nothing, so until now the deposit simply went missing from income and from money back,
with nothing on any page to say so. Needs attention now asks:

    refund   money back for a purchase - nets in the category it is filed under (Other when that isn't spending)
    income   money earned or received
    move     money from another of the person's own accounts - neither income nor spending

The answer is the person's statement: appended, never written over, each withdrawable (item 107's D8 pattern). It is
read by money_kind.kinds, so every figure follows it, and handed to the audit engine as what the person said.
"""
from datetime import datetime

SETTING = 'deposits_said_json'
ANSWERS = ('refund', 'income', 'move')
# Item 119 slice 2 rule B3: nothing on a card or loan is income - a credit there is money back or a payment to it
OWED_TYPES = ('credit', 'credit_card', 'loan', 'line_of_credit', 'mortgage', 'heloc')
OWED_ANSWERS = ('refund', 'move')


def answers_for(account_type):
    return OWED_ANSWERS if (account_type or '').lower() in OWED_TYPES else ANSWERS
KIND = {'refund': 'refund', 'income': 'income', 'move': 'own_move'}
LIMIT = 20                                   # newest first; the rest are asked as these are answered
LABEL = "A deposit Groundwork can't place"
SOURCE = ("From your Ledger: nothing on record says what this is - it isn't filed as income, and it isn't from a "
          "payee you bought from. Until you say, it is counted as neither income nor money back.")


def said(session):
    import json
    from core.database import AppSetting
    row = session.query(AppSetting).filter_by(key=SETTING).first()
    try:
        v = json.loads(row.value) if row and row.value else []
    except (TypeError, ValueError):
        v = []
    return v if isinstance(v, list) else []


def _live(entries):
    gone = {s.get('withdraws') for s in entries if s.get('answer') == 'withdrawn'}
    return [s for s in entries if s.get('answer') in ANSWERS and s.get('n') not in gone]


def answers(entries):
    """{transaction id: the latest answer that still holds}."""
    out = {}
    for s in _live(entries):
        out[s['id']] = s
    return out


def append(entries, t, answer, at=None):
    if answer not in ANSWERS:
        raise ValueError(answer)
    return list(entries) + [{'n': len(entries), 'id': t.id, 'answer': answer,
                             'payee': (t.merchant or t.description or '').strip()[:80],
                             'amount': round(abs(float(t.amount or 0)), 2), 'date': t.date.isoformat() if t.date else '',
                             'at': at or datetime.now().isoformat(timespec='seconds')}]


def withdraw(entries, n, at=None):
    if not any(s.get('n') == n and s.get('answer') in ANSWERS for s in entries):
        return None
    return list(entries) + [{'n': len(entries), 'answer': 'withdrawn', 'withdraws': n,
                             'at': at or datetime.now().isoformat(timespec='seconds')}]


def apply(out, rows, cats, ck, entries, session=None):
    """money_kind.kinds' last step: the person's answer for a deposit that isn't part of a move. A refund nets in the
    category the deposit is filed under when that is a spending category, else Other."""
    said_now = answers(entries)
    if not said_now:
        return out
    by_id = {t.id: t for t in rows}
    acct_types = _account_types(session, rows)
    for tid, s in said_now.items():
        t, k = by_id.get(tid), out.get(tid)
        if t is None or k is None or t.type != 'credit' or k.get('pair'):
            continue
        # SQLite gives a deleted line's id to the next line added: the answer holds only for the deposit it was given
        # for - the same amount on the same day - never for a new line that happens to get its id
        if s.get('amount') is not None and (abs(round(abs(float(t.amount or 0)), 2) - float(s['amount'])) > 0.005
                                            or (s.get('date') and t.date and s['date'] != t.date.isoformat())):
            continue
        cat = cats[t.category_id].name if t.category_id in cats else None
        if s['answer'] not in answers_for(acct_types.get(t.account_id)):
            continue                                  # B3: an answer of income for a card's credit is never applied
        if s['answer'] == 'refund':
            cat = cat if ck.get(t.category_id) == 'spending' else 'Other'
        out[tid] = {**k, 'kind': KIND[s['answer']], 'category': cat, 'said_deposit': s['answer']}
    return out


def _account_types(session, rows):
    from core.database import Account
    ids = {t.account_id for t in rows if t.account_id is not None}
    if session is None or not ids:
        return {}
    return {a.id: a.type for a in session.query(Account).filter(Account.id.in_(ids)).all()}


def _day(d):
    return f'{d.strftime("%b")} {d.day}'


def asking(session, kinds=None):
    """Needs attention's items: every deposit still unknown, newest first."""
    from core import money_kind
    from core.database import Account, Transaction
    k = kinds if kinds is not None else money_kind.kinds(session)
    ids = [i for i, v in k.items() if v.get('kind') == 'unknown' and not v.get('pair')]
    if not ids:
        return []
    accounts = {a.id: a.name for a in session.query(Account).all()}
    types = {a.id: a.type for a in session.query(Account).all()}
    rows = session.query(Transaction).filter(Transaction.id.in_(ids), Transaction.type == 'credit') \
        .order_by(Transaction.date.desc(), Transaction.id.desc()).limit(LIMIT).all()
    out = []
    for t in rows:
        amt = round(abs(float(t.amount or 0)), 2)
        payee = (t.merchant or t.description or '').strip()[:60] or 'A deposit'
        out.append({'kind': 'unknown_deposit', 'subject': str(t.id), 'id': t.id, 'title': payee,
                    'date': t.date.isoformat() if t.date else '', 'amount': amt,
                    'sentence': (f'${amt:,.2f} arrived in {accounts.get(t.account_id, "an account")} on '
                                 f'{_day(t.date) if t.date else "an unknown day"}. Groundwork can\'t tell what it is, '
                                 'so it isn\'t counted as income or as money back. What is it?'),
                    'label': LABEL, 'source': SOURCE, 'fact': f'{t.id}:{amt}',
                    'answers': list(answers_for(types.get(t.account_id)))})   # B3: no "Income" on a card or loan
    return out
