"""The audit a person sees, for one account's balance (item 119 Stage 4 step 1; gw 2.0/REPORT_A_PROBLEM.md U0-U0e,
A1 ruled 2026-11-20).

Asking for an audit never starts a report (A1). The page shows:
  - Groundwork's balance (as the Accounts list shows it) beside the independent engine's (core/audit_engine.py,
    rules A-1.0, which shares none of Groundwork's code), and the outcome: Verified, Limited or Not verified (V2);
  - every line behind it, a month at a time, each saying where it came from: "You entered this", "Imported from
    <file> on <date>", and any change the person made to it since (the corrections log, item 93 B6) (U0a);
  - "What value were you expecting?": the gap, and the lines that account for exactly that amount (U0b);
  - "Find when this started": the first day Groundwork's running balance stops matching the bank's own (U0e);
  - what was left out, each with its reason (a pending line) and what Groundwork doesn't have (no bank balance).
`report` is True only on Not verified (R17 a): the one case "Report this to Groundwork" is offered.
Runs on the person's computer over their own records; nothing here is sent anywhere.
"""
from datetime import timedelta

from core import audit_engine

MAX_EXPLAINING = 5


def _signed(t):
    return round(t.amount if t.type == 'credit' else -t.amount, 2) if t.type in ('credit', 'debit') else None


def _imports(session, account_id):
    """This account's import commits, oldest first: (when, file name)."""
    import json
    from core.database import HistorianEntry
    out = []
    for e in session.query(HistorianEntry).filter(HistorianEntry.event_category == 'import_committed') \
            .order_by(HistorianEntry.id).all():
        ctx = json.loads(e.context_json or '{}')
        if ctx.get('account_id') == account_id:
            out.append((e.created_at, ctx.get('file_name') or ''))
    return out


def _source(t, imports):
    """U0a: where the line came from. `on` is a date the page formats; `file` the bank file's name when on record."""
    made = t.created_at.date().isoformat() if t.created_at else None
    if (t.source or '') == 'manual':
        return {'kind': 'typed', 'file': None, 'on': made}
    # the commit is logged just after its lines are written: the first commit within ten minutes of the line
    for when, name in imports:
        if t.created_at and when and t.created_at - timedelta(seconds=5) <= when <= t.created_at + timedelta(minutes=10):
            return {'kind': 'imported', 'file': name or None, 'on': when.date().isoformat()}
    return {'kind': 'imported', 'file': None, 'on': made, 'no_record': True}


def _row(t, imports, changes):
    return {'id': t.id, 'date': t.date.isoformat(), 'description': t.description or '', 'amount': _signed(t),
            'type': t.type, 'running_balance': t.running_balance, 'pending': bool(t.pending),
            'source': _source(t, imports),
            'changed': [{'field': c.field, 'before': c.before, 'after': c.after,
                         'at': c.corrected_at.date().isoformat() if c.corrected_at else None}
                        for c in changes.get(t.id, [])]}


def build(session, account_id, balance_facts, month=None, expected=None):
    """The audit of one account's balance. `balance_facts(session, account_id)` is Groundwork's own
    (server._account_balance_facts): what the Accounts list shows. Returns None for an unknown account."""
    from core.database import Account, Transaction, TransactionCorrection
    acct = session.get(Account, account_id)
    if acct is None:
        return None
    txns = session.query(Transaction).filter_by(account_id=account_id).all()
    gw, _as_of, _last, _ = balance_facts(session, account_id)
    stored = [{'id': t.id, 'date': t.date.isoformat(), 'type': t.type, 'amount': t.amount,
               'running_balance': t.running_balance, 'pending': bool(t.pending)} for t in txns]
    r = audit_engine.account_balance(stored, groundwork_figure=gw)

    imports = _imports(session, account_id)
    changes = {}
    if txns:
        for c in session.query(TransactionCorrection).filter(TransactionCorrection.transaction_id.in_([t.id for t in txns])) \
                .order_by(TransactionCorrection.id).all():
            changes.setdefault(c.transaction_id, []).append(c)

    months = sorted({t.date.strftime('%Y-%m') for t in txns}, reverse=True)
    # U0e 1: open on what the figure covers - the month of the bank's latest balance, else the newest month
    opens = (r.get('as_of') or '')[:7] or (months[0] if months else None)
    shown = month if month in months else opens
    order = lambda t: (t.date, 0 if (t.source or '') == 'manual' else 1, t.id)      # typed lines first among equals
    lines = [_row(t, imports, changes) for t in sorted((t for t in txns if t.date.strftime('%Y-%m') == shown),
                                                        key=order, reverse=True)]

    gap = None
    if expected is not None and gw is not None:
        diff = round(gw - expected, 2)
        explaining = [] if abs(diff) < 0.005 else \
            [_row(t, imports, changes) for t in sorted(txns, key=lambda t: (t.date, t.id), reverse=True)
             if _signed(t) is not None and abs(abs(_signed(t)) - abs(diff)) < 0.005][:MAX_EXPLAINING]
        gap = {'expected': round(expected, 2), 'difference': diff, 'explaining': explaining}

    started = r.get('started')
    if not txns:                       # no lines: nothing to check, and nothing to report (an empty account isn't a fault)
        r['outcome'] = 'Nothing to check'
    return {
        'account': {'id': acct.id, 'name': acct.name, 'type': acct.type},
        'rules': r['rules'], 'outcome': r['outcome'],
        'groundwork': gw, 'engine': r.get('figure'), 'agrees': r.get('agrees'), 'difference': r.get('difference'),
        'as_of': r.get('as_of'), 'chain': r.get('chain'), 'started': started,
        'started_month': started[:7] if started else None,
        'started_lines': [_row(t, imports, changes) for t in sorted(txns, key=lambda t: t.id) if t.date.isoformat() == started],
        'since_total': r.get('since_total'), 'projected': r.get('projected'),
        'left_out': [{**x, 'line': next((_row(t, imports, changes) for t in txns if t.id == x.get('id')), None)}
                     for x in r.get('excluded', [])],
        'no_bank_balance': r.get('as_of') is None and bool(txns),
        'typed_count': sum(1 for t in txns if (t.source or '') == 'manual'),
        'months': months, 'month': shown, 'lines': lines,
        'gap': gap,
        'report': r['outcome'] == 'Not verified',          # R17 (a): offered only when the audit finds something
    }
