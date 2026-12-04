"""Item 119 Stage 0: the independent audit engine as a release gate - slice 1, account balances (rules A-1.0,
gw 2.0/AUDIT_ENGINE_SPEC.md, approved 2026-11-18).

    E1  for every fixture household (tests/households/balances.py: answers worked out by the fixture itself, in exact
        cents), the engine's figure, outcome, first difference ("find when this started") and lines-since (R1 a) are the
        fixture's
    E2  Groundwork's own figure (_account_balance_facts) equals the fixture's true balance for every household -
        pending lines left out (R2)
    E3  the engine imports nothing of Groundwork's (it can't repeat Groundwork's mistakes)
    E4  the proof: each known bug, put back, makes this gate fail - a $0.00 balance taken as none (round 1 B3), the
        anchor chosen by insertion order (d21), the balance column dropped (A12), a card's signs flipped, pending lines
        counted (R2). If the gate can't catch them, Stage 0 has not passed.
"""
import ast
import sys
from datetime import date
from pathlib import Path


def _store(session, Account, Transaction, sc, tag, strip_balance=False, flip=False):
    a = Account(name=f's314 {tag} {sc["name"][:40]}', type=sc['account_type'])
    session.add(a)
    session.flush()
    for ln in sc['lines']:
        t = ln['type']
        if flip:
            t = 'credit' if t == 'debit' else 'debit'
        session.add(Transaction(account_id=a.id, date=date.fromisoformat(ln['date']), description=f'line {ln["id"]}',
                                amount=ln['amount'], type=t, pending=bool(ln.get('pending')),
                                running_balance=None if strip_balance else ln['running_balance']))
    session.flush()
    return a.id


def _evaluate(ctx, tag, strip_balance=False, flip_cards=False):
    """Every household through Groundwork and the engine; the failures (an empty list is a pass)."""
    import server
    from core import audit_engine as ae
    from core.database import Account, Transaction
    import balances
    fails, made = [], []
    with ctx.dbs() as s:
        try:
            for sc in balances.scenarios():
                flip = flip_cards and sc['account_type'] == 'credit_card'
                aid = _store(s, Account, Transaction, sc, tag, strip_balance=strip_balance, flip=flip)
                made.append(aid)
                gw = server._account_balance_facts(s, aid)[0]
                stored = [{'id': t.id, 'date': t.date.isoformat(), 'type': t.type, 'amount': t.amount,
                           'running_balance': t.running_balance, 'pending': t.pending}
                          for t in s.query(Transaction).filter_by(account_id=aid).all()]
                r = ae.account_balance(stored, groundwork_figure=gw)
                e = sc['expect']
                if r['figure'] != e['figure'] or r['started'] != e['started'] \
                        or abs(r['since_total'] - e['since_total']) > 0.005 or r['projected'] != e['projected']:
                    fails.append(f"{sc['name']}: engine {r['figure']}/{r['started']}/{r['projected']} vs fixture "
                                 f"{e['figure']}/{e['started']}/{e['projected']}")
                expect_outcome = e['outcome']
                if r['agrees'] is False:
                    fails.append(f"{sc['name']}: Groundwork shows {gw}, the engine {r['figure']} ({r.get('difference')})")
                elif r['outcome'] != expect_outcome:
                    fails.append(f"{sc['name']}: outcome {r['outcome']}, the fixture says {expect_outcome}")
                if gw is None or abs(gw - e['figure']) > 0.005:
                    fails.append(f"{sc['name']}: Groundwork shows {gw}, the true balance is {e['figure']}")
        finally:
            s.rollback()             # nothing this section made stays in the gate's shared database
    return fails


def run(ctx):
    check, BASE = ctx.check, ctx.BASE
    sys.path.insert(0, str(BASE / 'tests' / 'households'))
    import server

    # ── E1 / E2 ──
    fails = _evaluate(ctx, 'real')
    check(f's314 E1/E2 every household: the engine, Groundwork and the true balance agree ({fails[:4]})', not fails)

    # ── E3 ──
    tree = ast.parse((BASE / 'core' / 'audit_engine.py').read_text(encoding='utf-8'))
    imported = {(n.module or '') for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
               {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    allowed = {'collections', 'decimal'}
    check(f's314 E3 the engine imports nothing of Groundwork\'s (it imports {sorted(imported)})', imported <= allowed)

    # ── E4: each known bug put back must fail the gate ──
    real_anchor = server._resolve_bank_anchor
    real_facts = server._account_balance_facts

    def zero_is_none(txns):                       # round 1 B3: a $0.00 balance read as "no balance"
        return real_anchor([t for t in txns if t.running_balance])

    def insertion_order(txns):                    # d21: the last row inserted taken as the day's end
        rb = [t for t in txns if t.running_balance is not None]
        if not rb:
            return None, True
        last = max(t.date for t in rb)
        return max((t for t in rb if t.date == last), key=lambda t: t.id), True

    def pending_counted(session, account_id):     # R2 broken: pending lines in the activity total
        from core.database import Transaction
        bal, as_of, last, txns = real_facts(session, account_id)
        if as_of is None and txns:
            bal = round(sum(t.amount for t in txns if t.type == 'credit') - sum(t.amount for t in txns if t.type == 'debit'), 2)
        return bal, as_of, last, txns

    caught = {}
    try:
        server._resolve_bank_anchor = zero_is_none
        caught['$0.00 balance taken as none (B3)'] = bool(_evaluate(ctx, 'm1'))
        server._resolve_bank_anchor = insertion_order
        caught['anchor by insertion order (d21)'] = bool(_evaluate(ctx, 'm2'))
    finally:
        server._resolve_bank_anchor = real_anchor
    caught['balance column dropped (A12)'] = bool(_evaluate(ctx, 'm3', strip_balance=True))
    caught["a card's signs flipped"] = bool(_evaluate(ctx, 'm4', flip_cards=True))
    try:
        server._account_balance_facts = pending_counted
        caught['pending lines counted (R2)'] = bool(_evaluate(ctx, 'm5'))
    finally:
        server._account_balance_facts = real_facts
    missed = [k for k, v in caught.items() if not v]
    check(f's314 E4 every known bug, put back, fails the gate ({len(caught) - len(missed)} of {len(caught)} caught; '
          f'missed: {missed})', not missed)

    # ── E5: the Ledger's own balance code, run in node on the same households ──
    import json
    import os
    import shutil
    import subprocess
    import balances
    node = shutil.which('node')
    app = ctx.app_src
    i = app.index('  const acctBalance = name => {')
    body = app[i:app.index('\n  };', i) + 5]
    houses = [{'name': sc['name'], 'expect': sc['expect']['figure'],
               'txns': [{**ln, 'account': 'A'} for ln in sorted(sc['lines'], key=lambda l: (l['date'], l['id']), reverse=True)]}
              for sc in balances.scenarios()]
    js = ("var S = {transactions: []};\n" + body + "\nvar out = [];\n" +
          "for (const h of " + json.dumps(houses) + ") { S.transactions = h.txns; const r = acctBalance('A');" +
          " if (Math.abs(r.bal - h.expect) > 0.005) out.push(h.name + ': ' + r.bal + ' vs ' + h.expect); }\n" +
          "console.log(JSON.stringify(out));")
    if node:
        # through a file, not -e: Linux caps one argument at 128 KB, and this program is longer (CI 2026-11-19)
        import tempfile as _tf
        with _tf.NamedTemporaryFile('w', suffix='.js', delete=False) as _f:
            _f.write(js)
        try:
            res = subprocess.run([node, _f.name], capture_output=True, text=True, timeout=60)
        finally:
            os.unlink(_f.name)
        wrong = json.loads(res.stdout or '["node failed: ' + (res.stderr or '')[:120].replace('"', "'") + '"]')
        check(f's314 E5 the Ledger\'s own balance gives every household\'s true balance ({wrong})', wrong == [])
    else:
        check('s314 E5 skipped: node is not available to run the Ledger\'s code', True)
