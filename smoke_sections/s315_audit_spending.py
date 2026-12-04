"""Item 119 Stage 0: the independent audit engine as a release gate - slice 2, spending and income (rules B-1.0,
gw 2.0/AUDIT_ENGINE_SPEC.md, approved 2026-11-18: R3 (a), R4 (a), R5 (a)).

Each fixture household (tests/households/spending.py: every line carries its own answer) is put in a database of its
own - so no other section's lines can pair with its lines, and nothing stays behind - and read by Groundwork's own code:

    F1  the engine gives every line its answer, and every month's totals; each household's outcome is the fixture's
    F2  Groundwork (money_kind.kinds) gives every settled line the fixture's kind and money back its category; a line
        the rules can't settle only something the fixture allows
    F3  the Sunday check-in's month spending, debt payments and interest (checkin._spend) are the fixture's, every month
    F4  the Year-end page's spending, income and interest totals are the fixture's (R4 a: interest never in spending)
    F5  the proof: each known bug, put back, makes this gate fail (B-1.0's list)
"""
import json
import re
import sys
from datetime import date, timedelta


def _db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from core.database import Base
    eng = create_engine('sqlite://')
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)()


def _load(h, spending):
    """The household into a database of its own; (session, {fixture id: row id})."""
    from core.database import Account, AppSetting, Category, Transaction, TransactionCorrection
    s = _db()
    cid = {}
    for name, typ, parent in spending.CATEGORIES:
        c = Category(name=name, type=typ, parent_id=cid.get(parent))
        s.add(c)
        s.flush()
        cid[name] = c.id
    aid = {}
    for key, typ in h['accounts'].items():
        a = Account(name=f"{h['key']} {key}", type=typ)
        s.add(a)
        s.flush()
        aid[key] = a.id
    ids, marked = {}, {}
    for ln in h['lines']:
        t = Transaction(date=date.fromisoformat(ln['date']), description=ln['payee'], merchant=ln['payee'],
                        amount=ln['amount'], type=ln['type'], category_id=cid.get(ln['category']),
                        account_id=aid[ln['account']], pending=ln['pending'])
        s.add(t)
        s.flush()
        ids[ln['id']] = t.id
        if ln['filed_by'] == 'person':
            s.add(TransactionCorrection(transaction_id=t.id, field='category', before='Dental', after=ln['category'],
                                        via='/api/transactions'))
        if ln['shared_bill']:
            marked[str(t.id)] = {'category_id': cid[ln['shared_bill']]}
    if marked:
        s.add(AppSetting(key='shared_bill_paybacks_json', value=json.dumps({'marked': marked})))
    dep = [{'n': n, 'id': ids[ln['id']], 'answer': ln['said_deposit']}
           for n, ln in enumerate(x for x in h['lines'] if x.get('said_deposit'))]
    if dep:
        s.add(AppSetting(key='deposits_said_json', value=json.dumps(dep)))
    said = [{'n': n, 'key': f'{ids[d]}>{ids[c]}', 'answer': 'yes'} for n, (d, c) in enumerate(sorted(h['said']['confirmed']))]
    if said:
        s.add(AppSetting(key='own_moves_said_json', value=json.dumps(said)))
    s.flush()
    return s, ids


def _evaluate(spending, mutate=None, shift_month=False):
    """Every household through the engine and Groundwork; the failures (an empty list is a pass)."""
    import server
    from core import audit_engine as ae
    from core import checkin
    from core import money_kind
    cats = {n: {'type': t, 'parent': p} for n, t, p in spending.CATEGORIES}
    fails = []
    for h in spending.households():
        lines = {ln['id']: ln for ln in h['lines']}
        # F1 - the engine against the fixture
        eng = ae.spending_income(h['lines'], h['accounts'], cats, h['said'])
        for ln in h['lines']:
            e = eng['lines'][ln['id']]
            if e['kind'] != ln['expect'] or (ln['expect'] == 'refund' and e['category'] != ln['expect_category']):
                fails.append(f"{h['key']} engine {ln['payee']} {ln['date']}: {e['kind']}/{e['category']}, "
                             f"the fixture {ln['expect']}/{ln['expect_category']}")
        for m, t in h['totals'].items():
            for k in ('spending', 'income', 'interest_fees', 'debt_payment'):
                if abs(eng['months'][m][k] - t[k]) > 0.005:
                    fails.append(f"{h['key']} engine {m} {k} {eng['months'][m][k]}, the fixture {t[k]}")
        s, ids = _load(h, spending)
        try:
            back = {v: k for k, v in ids.items()}
            gk = money_kind.kinds(s)
            if mutate:
                gk = mutate(s, gk)
            gw = {back[i]: v for i, v in gk.items() if i in back}
            # F2 - Groundwork against the fixture, line by line
            for ln in h['lines']:
                g = gw.get(ln['id']) or {'kind': 'unknown', 'category': None}
                if g['kind'] not in ln['allowed'] or (ln['expect'] == 'refund' and g['category'] != ln['expect_category']):
                    fails.append(f"{h['key']} Groundwork {ln['payee']} {ln['date']} {ln['amount']}: {g['kind']}/"
                                 f"{g.get('category')}, the fixture {ln['expect']}/{ln['expect_category']}")
            months = ae.compare_kinds(h['lines'], eng, gw)
            worst = ('Not verified' if any(v['outcome'] == 'Not verified' for v in months.values()) else
                     'Limited' if any(v['outcome'] == 'Limited' for v in months.values()) else 'Verified')
            if worst != h['outcome']:
                fails.append(f"{h['key']} outcome {worst}, the fixture {h['outcome']} "
                             f"({[(m, v['differs'][:2]) for m, v in months.items() if v['differs']][:2]})")
            # F3 - the check-in's month figures
            for m, t in h['totals'].items():
                y, mo = int(m[:4]), int(m[5:])
                m0 = date(y, mo, 1)
                m1 = (date(y + 1, 1, 1) if mo == 12 else date(y, mo + 1, 1)) - timedelta(days=1)
                if shift_month:                                   # a reader one day off: the 31st in the next month
                    m0, m1 = m0 + timedelta(days=1), m1 + timedelta(days=1)
                spent, _, by = checkin._spend(s, m0, m1, gk)
                if abs(spent - t['spending']) > 0.005 or abs(by.get('debt_payment', 0) - t['debt_payment']) > 0.005 \
                        or abs(by.get('interest_fees', 0) - t['interest_fees']) > 0.005:
                    fails.append(f"{h['key']} check-in {m}: spent {spent} debt {by.get('debt_payment', 0)} interest "
                                 f"{by.get('interest_fees', 0)}, the fixture {t['spending']} {t['debt_payment']} {t['interest_fees']}")
            # F4 - the Year-end page, for each whole year the household has
            for y in sorted({m[:4] for m in h['totals']}):
                ms = [t for m, t in h['totals'].items() if m.startswith(y)]
                if len(ms) < 12:
                    continue
                p = server._year_end(s, int(y), include_health=True)
                want = {'spending_total': round(sum(t['spending'] for t in ms), 2),
                        'income_total': round(sum(t['income'] for t in ms), 2),
                        'interest_total': round(sum(t['interest_fees'] for t in ms), 2)}
                got = {k: p[k] for k in want}
                if any(abs(got[k] - want[k]) > 0.005 for k in want):
                    fails.append(f"{h['key']} Year-end {y}: {got}, the fixture {want}")
        finally:
            s.close()
    return fails


def run(ctx):
    check, BASE = ctx.check, ctx.BASE
    sys.path.insert(0, str(BASE / 'tests' / 'households'))
    import spending
    from core import money_kind

    fails = _evaluate(spending)
    check(f's315 F1-F4 every household: the engine, Groundwork, the check-in and Year-end give the fixture\'s answers '
          f'({len(fails)} off: {fails[:4]})', not fails)

    # ── F5: each known bug put back must fail the gate ──
    from core.database import Account, Category, Transaction

    def rows(s):
        return ({t.id: t for t in s.query(Transaction).all()},
                {a.id: (a.type or '').lower() for a in s.query(Account).all()},
                {c.id: c for c in s.query(Category).all()})

    def wrap(change):
        def m(s, gk):
            tx, acct, cats = rows(s)
            out = {}
            for i, v in gk.items():
                t = tx[i]
                cat = cats.get(t.category_id)
                out[i] = change(t, dict(v), acct.get(t.account_id), cat, tx, acct) or v
            return out
        return m

    debt = money_kind.DEBT_ACCOUNTS

    def m_card_spending(t, v, at, cat, tx, acct):         # the $56,833 double count (2026-11-12)
        if t.type == 'debit' and v['kind'] == 'debt_payment' and v.get('pair'):
            return {**v, 'kind': 'spending'}

    def m_thank_you_refund(t, v, at, cat, tx, acct):      # QA 2026-11-11 A1
        if t.type == 'credit' and at in debt and v['kind'] == 'debt_payment' and not v.get('pair') \
                and not (cat and cat.type == 'income'):
            return {**v, 'kind': 'refund', 'category': 'Other'}

    def m_earned_refund(t, v, at, cat, tx, acct):         # QA 2026-11-11 A2: Social Security, interest, a pension
        if v['kind'] == 'income' and re.search(r'SSA|INTEREST|PENSION', t.description or ''):
            return {**v, 'kind': 'refund', 'category': 'Other'}

    def m_client_refund(t, v, at, cat, tx, acct):         # QA 2026-11-13 X2
        if t.type == 'credit' and v['kind'] == 'unknown' and cat and cat.type == 'expense':
            return {**v, 'kind': 'refund', 'category': cat.name}

    def m_loan_income(t, v, at, cat, tx, acct):           # QA 2026-11-13 X1
        if t.type == 'credit' and at in debt and cat and cat.type == 'income':
            return {**v, 'kind': 'income'}

    def m_ira_income(t, v, at, cat, tx, acct):            # recommendation 2 (2026-11-12)
        if v.get('pair') and v['kind'] == 'own_move' and at in money_kind.INVEST_ACCOUNTS:
            return {**v, 'kind': 'spending', 'pair': None}
        if v.get('pair') and v['kind'] == 'own_move' and acct.get(tx[v['pair']].account_id) in money_kind.INVEST_ACCOUNTS:
            return {**v, 'kind': 'income', 'pair': None}

    def m_refund_category(t, v, at, cat, tx, acct):       # money back netted in the wrong category
        if v['kind'] == 'refund' and v.get('category') != 'Other':
            return {**v, 'category': 'Other'}

    def m_pending(t, v, at, cat, tx, acct):               # a pending line counted (B1)
        if v['kind'] == 'pending':
            return {**v, 'kind': 'spending' if t.type == 'debit' else 'income'}

    def m_no_cap(t, v, at, cat, tx, acct):                # R5 (a) undone: any size of money back
        if t.type == 'credit' and v['kind'] == 'unknown' and cat and cat.type == 'expense' and any(
                o.type == 'debit' and money_kind.payee_key(o) == money_kind.payee_key(t) and o.date <= t.date
                for o in tx.values()):
            return {**v, 'kind': 'refund', 'category': cat.name}

    caught = {}
    for label, fn in (('a card payment counted as spending ($56,833)', m_card_spending),
                      ("a card's payment thank you as money back (A1)", m_thank_you_refund),
                      ('Social Security / interest as money back (A2)', m_earned_refund),
                      ("a contractor's client payments as money back (X2)", m_client_refund),
                      ("a loan's interest-payment line as income (X1)", m_loan_income),
                      ("a tracked IRA's withdrawal as income and spending (rec 2)", m_ira_income),
                      ('money back in the wrong category', m_refund_category),
                      ('a pending line counted (B1)', m_pending),
                      ('a refund bigger than the purchase (R5)', m_no_cap)):
        caught[label] = bool(_evaluate(spending, mutate=wrap(fn)))
    caught['the 31st read into the next month'] = bool(_evaluate(spending, shift_month=True))
    real = money_kind.filed_kind

    def hoa_as_interest(name, *a, **kw):                  # found writing slice 2: "HOA Fees" read as interest and fees
        k = real(name, *a, **kw)
        return 'interest_fees' if k == 'spending' and 'fees' in (name or '').lower() else k
    try:
        money_kind.filed_kind = hoa_as_interest
        caught['HOA Fees read as interest and fees'] = bool(_evaluate(spending))
    finally:
        money_kind.filed_kind = real
    missed = [k for k, v in caught.items() if not v]
    check(f's315 F5 every known bug, put back, fails the gate ({len(caught) - len(missed)} of {len(caught)} caught; '
          f'missed: {missed})', not missed)
