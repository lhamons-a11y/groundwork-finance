"""Item 119 Stage 4 step 1: the audit a person sees, for an account's balance (gw 2.0/REPORT_A_PROBLEM.md U0-U0e;
A1, R17 (a) ruled 2026-11-20). GET /api/accounts/<id>/audit, core/balance_audit.py, the page in app.js.

    B1  every balance household (tests/households/balances.py) through the route: the outcome and "find when this
        started" are the fixture's, and "Groundwork shows" is the figure the Accounts list shows (one figure)
    B2  "Report this" is offered only on Not verified - never on Verified, Limited or an account with no lines
    B3  each line says where it came from: typed ("You entered this"), imported from the file on record, a change the
        person made to it since; typed lines are counted
    B4  "What value were you expecting?": the gap, and the line that is exactly that amount
    B5  the proof: a known balance bug put back (a $0.00 balance taken as none, the anchor by insertion order) turns a
        household the fixture calls Verified into Not verified, with "Report this" offered - the page catches it
    B6  the page: the flag opens "What looks wrong?" first, "Report this" is drawn only when the audit says so, and the
        audit's own code sends nothing anywhere
"""
import json
import sys
from datetime import date, datetime


def _house(ctx, sc, tag):
    """One fixture household as a committed account (the route opens its own session); returns its id."""
    from core.database import Account, Transaction
    with ctx.dbs() as s:
        a = Account(name=f's324 {tag} {sc["name"][:40]}', type=sc['account_type'], is_active=True)
        s.add(a)
        s.flush()
        for ln in sc['lines']:
            s.add(Transaction(account_id=a.id, date=date.fromisoformat(ln['date']), description=f'line {ln["id"]}',
                              amount=ln['amount'], type=ln['type'], pending=bool(ln.get('pending')),
                              running_balance=ln['running_balance'], source='csv'))
        s.commit()
        return a.id


def _drop(ctx, ids):
    from core.database import Account, Transaction, TransactionCorrection, HistorianEntry
    with ctx.dbs() as s:
        tids = [t.id for t in s.query(Transaction).filter(Transaction.account_id.in_(ids)).all()]
        if tids:
            s.query(TransactionCorrection).filter(TransactionCorrection.transaction_id.in_(tids)).delete(synchronize_session=False)
        s.query(Transaction).filter(Transaction.account_id.in_(ids)).delete(synchronize_session=False)
        for e in s.query(HistorianEntry).filter(HistorianEntry.event_category == 'import_committed').all():
            if json.loads(e.context_json or '{}').get('account_id') in ids:
                s.delete(e)
        s.query(Account).filter(Account.id.in_(ids)).delete(synchronize_session=False)
        s.commit()


def _audit(ctx, aid, q=''):
    r = ctx.c.get(f'/api/accounts/{aid}/audit{q}', headers=ctx.H)
    body = r.get_json() or {}
    return body.get('data', body)


def run(ctx):
    check = ctx.check
    sys.path.insert(0, str(ctx.BASE / 'tests' / 'households'))
    import balances
    import server
    made = []
    try:
        # ── B1 / B2 ──
        listed = {}
        wrong, offered = [], []
        houses = balances.scenarios()
        ids = [_house(ctx, sc, 'b1') for sc in houses]
        made += ids
        r = ctx.c.get('/api/accounts/with-balances', headers=ctx.H)
        for a in (r.get_json() or {}).get('data', r.get_json() or []):
            listed[a['id']] = a.get('balance')
        for sc, aid in zip(houses, ids):
            d = _audit(ctx, aid)
            e = sc['expect']
            if d.get('outcome') != e['outcome'] or d.get('started') != e['started']:
                wrong.append(f"{sc['name']}: {d.get('outcome')}/{d.get('started')} vs {e['outcome']}/{e['started']}")
            if listed.get(aid) is None or d.get('groundwork') is None or abs(listed[aid] - d['groundwork']) > 0.005:
                wrong.append(f"{sc['name']}: the audit shows {d.get('groundwork')}, the Accounts list {listed.get(aid)}")
            if d.get('report') != (d.get('outcome') == 'Not verified'):
                offered.append(f"{sc['name']}: report={d.get('report')} on {d.get('outcome')}")
        check(f's324 B1 every balance household: the audit\'s outcome and start are the fixture\'s, and it shows the '
              f'Accounts list\'s figure ({wrong[:4]})', not wrong)

        from core.database import Account
        with ctx.dbs() as s:
            empty = Account(name='s324 empty', type='checking', is_active=True)
            s.add(empty)
            s.commit()
            made.append(empty.id)
            empty_id = empty.id
        de = _audit(ctx, empty_id)
        check(f's324 B2 "Report this" only on Not verified - never on Verified, Limited or an empty account '
              f'({offered[:3]}; empty: {de.get("outcome")}/{de.get("report")})',
              not offered and de.get('outcome') == 'Nothing to check' and de.get('report') is False)

        # ── B3 / B4: a chain broken by one typed line, an import on record, a change made since ──
        from core.database import Transaction, TransactionCorrection
        from core.database import HistorianEntry  # noqa: F401
        with ctx.dbs() as s:
            a = Account(name='s324 Test Checking', type='checking', is_active=True)
            s.add(a)
            s.flush()
            aid = a.id
            made.append(aid)
            now = datetime.now()
            rows = [('2026-10-01', 'credit', 1000, 1000, 'csv'), ('2026-10-05', 'debit', 200, 800, 'csv'),
                    ('2026-10-10', 'debit', 50, 750, 'csv'), ('2026-10-15', 'debit', 75, None, 'manual'),
                    ('2026-10-20', 'credit', 100, 850, 'csv'), ('2026-11-02', 'debit', 30, 820, 'csv')]
            for d0, ty, amt, rb, src in rows:
                s.add(Transaction(account_id=aid, date=date.fromisoformat(d0), description=f'{src} {d0}', amount=amt,
                                  type=ty, running_balance=rb, source=src, created_at=now))
            s.flush()
            first = s.query(Transaction).filter_by(account_id=aid).order_by(Transaction.id).first()
            s.add(TransactionCorrection(transaction_id=first.id, field='description', before='PAYROLL ACME',
                                        after='Pay', corrected_at=now))
            s.commit()
        with ctx.dbs() as s:
            server.log_historian_event(s, 'import_committed', context={'file_name': 'October.csv', 'account_id': aid,
                                                                       'records': 5})
            s.commit()
        d = _audit(ctx, aid, '?month=2026-10&expected=745')
        by = {l['date']: l for l in d.get('lines', [])}
        typed, imp = by.get('2026-10-15', {}).get('source', {}), by.get('2026-10-05', {}).get('source', {})
        changed = by.get('2026-10-01', {}).get('changed') or []
        check(f's324 B3 each line says where it came from: typed {typed}, imported {imp}, a change since {changed}; '
              f'{d.get("typed_count")} typed',
              typed.get('kind') == 'typed' and imp.get('kind') == 'imported' and imp.get('file') == 'October.csv'
              and changed and changed[0]['before'] == 'PAYROLL ACME' and d.get('typed_count') == 1
              and d.get('outcome') == 'Not verified' and d.get('started') == '2026-10-20'
              and [l['date'] for l in d.get('started_lines', [])] == ['2026-10-20'] and d.get('report') is True)
        g = d.get('gap') or {}
        check(f's324 B4 the expected value\'s gap, and the line that is exactly that amount ({g.get("difference")}, '
              f'{[l["date"] for l in g.get("explaining", [])]})',
              g.get('difference') == 75.0 and [l['date'] for l in g.get('explaining', [])] == ['2026-10-15'])
        bad = ctx.c.get(f'/api/accounts/{aid}/audit?expected=abc', headers=ctx.H)
        check('s324 B4 an expected value that is not a number is refused, never read as 0', bad.status_code == 400)

        # ── B5: a known balance bug put back - the page must catch it, and offer the report ──
        real_anchor = server._resolve_bank_anchor
        zero = next(sc for sc in houses if sc['expect']['figure'] == 0.0 and sc['expect']['outcome'] == 'Verified')
        order = next(sc for sc in houses if 'same day' in sc['name'].lower() or 'insertion' in sc['name'].lower()) \
            if any('same day' in sc['name'].lower() or 'insertion' in sc['name'].lower() for sc in houses) else None
        caught = {}
        try:
            server._resolve_bank_anchor = lambda txns: real_anchor([t for t in txns if t.running_balance])
            dz = _audit(ctx, ids[houses.index(zero)])
            caught['$0.00 balance taken as none'] = dz.get('outcome') == 'Not verified' and dz.get('report') is True

            def insertion(txns):
                rb = [t for t in txns if t.running_balance is not None]
                if not rb:
                    return None, True
                last = max(t.date for t in rb)
                return max((t for t in rb if t.date == last), key=lambda t: t.id), True
            server._resolve_bank_anchor = insertion
            if order is not None:
                do = _audit(ctx, ids[houses.index(order)])
                caught['anchor by insertion order'] = do.get('outcome') == 'Not verified' and do.get('report') is True
        finally:
            server._resolve_bank_anchor = real_anchor
        check(f's324 B5 a known balance bug put back is caught by the audit, with "Report this" offered ({caught})',
              caught and all(caught.values()))
    finally:
        _drop(ctx, made)

    # ── B6: the page ──
    app, html = ctx.app_src, ctx.html_src
    ui = app[app.index('// ── Item 119 Stage 4 step 1'):app.index('function openFeedbackModal() {')]
    check('s324 B6 the flag opens "What looks wrong?", "Report this" is drawn only when the audit says so, and the '
          'audit\'s code sends nothing',
          'onclick="openAuditChooser()"' in html and '${d.report\n' in ui and 'if (!d || !d.report) return;' in ui
          and 'fetch(' not in ui and 'http' not in ui.replace('https://', '').replace('http://', '') or False)
    check('s324 B6 every account row with lines offers "This number looks wrong", which opens the audit',
          'openAccountAudit(${Number(a.id)});return false' in app and 'This number looks wrong</a>' in app)
