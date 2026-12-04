"""QA 2026-11-11 fix group E: Health, Schedule A, medical bills, report requests - each confirmed finding, held.

    E1  Schedule A counts medical care only: a gym / fitness membership (a Healthcare child) and a pet's vet bill
        ("Vet / Medical", health by its word) are set aside as not medical care, with a line saying so - in the total
        and the per-person split. The health categories themselves (privacy) are unchanged
    E2  a bill on a payment arrangement raises bill_due on its next instalment still ahead, judging that instalment -
        never on the old statement's due date weeks past
    E3  an arrangement that has fallen behind is said, and the all-obligations date counts from today at its monthly
    E4  report requests keep both years: "groceries from 2024 to 2025" is two years; "compare groceries 2025 to 2024"
        and "compare dining 2025 and 2024" are two periods side by side
    E6  a plan's "you've paid health bills since then" counts only payments within the plan's dates, never premiums
    E7  a correction that leaves out a figure keeps the earlier value
    E8  the leanest month is of the last twelve complete months, not thirteen
    E9  a bill's look-alike payments never include a payment linked to another bill
"""
import json
from datetime import date, timedelta


def run(ctx):
    """EOB build Stage 1 (Rob 2026-11-27): this section adds medical bill statements, which are kept, never edited - a
    DELETE is refused by the database. So it runs on its own disposable copy of the gate's database, discarded whole
    afterwards (smoke_sections/_disposable_db.py), and its clean-up never deletes a statement. EOB build Stage 2: nor a
    health plan row (the plan tables are kept, never edited, too)."""
    from smoke_sections._disposable_db import disposable_database
    with disposable_database(ctx.TMP):
        _run(ctx)


def _run(ctx):
    check, c, H, HJ = ctx.check, ctx.c, ctx.H, ctx.HJ
    import server
    from core import health_documents as hd, health_plan as hp, medical_bills as mb, report_index as ri
    from core.database import (Account, AppSetting, Category, HealthPlan, Transaction, db_session)
    post = lambda path, body: c.post(path, headers=HJ, data=json.dumps(body))
    data = lambda r: (r.get_json() or {}).get('data')
    today = date.today()
    d = lambda n: (today + timedelta(days=n)).isoformat()

    with db_session() as s:
        sp = s.query(AppSetting).filter_by(key='speaker_person_id').first()
        speaker_before = sp.value if sp else None

        def cat(name, parent=None):
            x = s.query(Category).filter_by(name=name).first()
            if not x:
                pid = cat(parent).id if parent else None
                x = Category(name=name, type='expense', parent_id=pid); s.add(x); s.flush()
            return x
        doc, gym = cat('Doctor / Co-pays', 'Healthcare'), cat('Gym / Fitness', 'Healthcare')
        vet, ins = cat('Vet / Medical', 'Pets'), cat('Health Insurance')
        ids = {'doc': doc.id, 'gym': gym.id, 'vet': vet.id, 'ins': ins.id}
        chk = Account(name='S299 Checking', type='checking', is_active=True)
        s.add(chk); s.flush()
        made_acc = [chk.id]
        chk_id = chk.id
        y = today.year - 7
        T = lambda when, desc, amt, cid, typ='debit': Transaction(date=when, description=desc, amount=amt, type=typ,
                                                                  category_id=cid, account_id=chk_id, source='csv')
        rows = [T(date(y, 3, 2), 'S299 CLINIC', 500, ids['doc']), T(date(y, 3, 4), 'S299 IRONWORKS GYM', 45, ids['gym']),
                T(date(y, 5, 9), 'S299 NORTHSIDE VETERINARY', 300, ids['vet']),
                T(date(y, 5, 20), 'S299 NORTHSIDE VET REFUND', 50, ids['vet'], 'credit')]
        s.add_all(rows); s.commit()
        made_rows = [t.id for t in rows]

    def add_rows(*rs):
        with db_session() as s:
            s.add_all(rs); s.commit()
            made_rows.extend(t.id for t in rs)
            return [t.id for t in rs]

    try:
        # ── E1 ──
        with db_session() as s:
            sa = hd.schedule_a(s, y)
        aside = next((g for g in sa['set_aside'] if 'Publication 502' in g['reason']), None)
        check(f's299 E1 Schedule A counts the clinic only ($500), never the gym or the vet (got {sa["total"]})',
              sa['total'] == 500.0 and [x['amount'] for x in sa['counted']] == [500.0] and not sa['refunds'])
        check('s299 E1 the gym and the vet are set aside as not medical care, with a line saying so',
              aside and sorted(x['amount'] for x in aside['rows']) == [45.0, 300.0] and 'Publication 502' in aside['reason']
              and any(l.startswith('Not counted: $345.00 in 2 gym, fitness or pet care payments') for l in sa['lines']))
        with db_session() as s:
            from core import health_boundary as hb
            hids = hb.health_category_ids(s)
        check('s299 E1 the privacy boundary is unchanged: the gym and the vet are still health categories',
              ids['gym'] in hids and ids['vet'] in hids)

        # ── E2 / E3 / E9 ──
        post('/api/accounts/speaker', {'name': 'S299 Dana'})
        post(f'/api/accounts/banks/{chk_id}', {'not_a_bank': True})
        r = data(post('/api/medical-bills/statement', {'provider': 'S299 Riverside Ortho', 'account_number': 'RO-26',
                                                       'statement_date': d(-80), 'amount': 1000, 'due_date': d(-57)}))
        b2 = r['id']
        post(f'/api/medical-bills/{b2}/mine', {})
        post(f'/api/medical-bills/{b2}/arrangement', {'monthly': 250, 'first_date': d(-57), 'payments': 4})
        with db_session() as s:
            ctx_ = {'liquid': 100.0, 'liquid_known': True, 'reserve': 0, 'floor': 0, 'capacity': None}
            from core.database import MedicalBillAccount
            v2 = mb.view(s, s.get(MedicalBillAccount, b2), ctx_, today)
        at = v2['attention']
        check(f's299 E2 on an arrangement, bill_due is the next instalment ahead and its amount - not the statement '
              f'due 57 days ago ({at and at["days"]}, {at and at["owed"]})',
              at and 0 <= at['days'] <= 31 and at['owed'] == 250.0 and 'arrangement payment' in at['sentence'])

        start = today.replace(day=15) - timedelta(days=500)
        r = data(post('/api/medical-bills/statement', {'provider': 'S299 Lakeview Dental', 'account_number': 'LD-1',
                                                       'statement_date': (start - timedelta(days=10)).isoformat(),
                                                       'amount': 1500}))
        b3 = r['id']
        post(f'/api/medical-bills/{b3}/mine', {})
        post(f'/api/medical-bills/{b3}/arrangement', {'monthly': 300, 'first_date': start.isoformat(), 'payments': 5})
        for tid in add_rows(*[T(start + timedelta(days=31 * k), 'S299 LAKEVIEW DENTAL', 300, None) for k in range(3)]):
            post(f'/api/medical-bills/{b3}/payment', {'transaction_id': tid})
        with db_session() as s:
            v3 = mb.view(s, s.get(MedicalBillAccount, b3), ctx_, today)
        dates = mb.obligations_date([v3], 0, today)
        m = today.month - 1 + 2
        want = date(today.year + m // 12, m % 12 + 1, 1).strftime('%B %Y')
        check(f's299 E3 a plan that has run out with $600 owed is said to be behind, and dated from today '
              f'({dates["all"]}, want {want})',
              v3['owed'] == 600.0 and dates['all'] == want and 'behind its arrangement' in dates['sentence']
              and any(n.startswith('Behind the arrangement: $600.00 is still owed') for n in v3['notes']))

        # E9: the same provider's two accounts; a payment linked to one is not a look-alike on the other
        r = data(post('/api/medical-bills/statement', {'provider': 'S299 Harbor Ortho', 'account_number': 'HO-1',
                                                       'statement_date': d(-40), 'amount': 400}))
        h1 = r['id']
        r = data(post('/api/medical-bills/statement', {'provider': 'S299 Harbor Ortho', 'account_number': 'HO-2',
                                                       'statement_date': d(-10), 'amount': 600}))
        h2 = r['id']
        for b in (h1, h2):
            post(f'/api/medical-bills/{b}/mine', {})
        linked, loose = add_rows(T(today - timedelta(days=20), 'S299 HARBOR ORTHO PMT', 200, None),
                                 T(today - timedelta(days=5), 'S299 HARBOR ORTHO PMT', 150, None))
        post(f'/api/medical-bills/{h1}/payment', {'transaction_id': linked})
        with db_session() as s:
            cands = {x['transaction_id'] for x in mb.view(s, s.get(MedicalBillAccount, h2), ctx_, today)['candidates']}
        check('s299 E9 a payment linked to another bill is never named as a look-alike; an unlinked one still is',
              linked not in cands and loose in cands)

        # ── E6 / E7 ──
        py = today.year - 4
        with db_session() as s:
            p1, _ = hp.add_plan(s, {'name': 'S299 Plan A', 'effective_from': f'{py}-01-01', 'effective_to': f'{py}-12-31',
                                    'deductible': 3000, 'oop_max': 5000, 'tier': 'family'})
            hp.add_reading(s, p1, {'as_of': f'{py}-06-30', 'deductible_met': 800})
            s.commit()
            pid = p1.id
        add_rows(T(date(py, 8, 1), 'S299 ACME PREMIUM', 400, ids['ins']), T(date(py + 1, 2, 3), 'S299 CLINIC', 90, ids['doc']))
        with db_session() as s:
            st = hp.plan_state(s, s.get(HealthPlan, pid), today)
        check('s299 E6 a closed plan: a premium inside it and a payment after it ended are not "paid health bills since"',
              not any('paid health bills since' in n for n in st['notes']))
        add_rows(T(date(py, 9, 9), 'S299 CLINIC', 120, ids['doc']))
        with db_session() as s:
            st = hp.plan_state(s, s.get(HealthPlan, pid), today)
        check('s299 E6 a health payment inside the plan after the reading still says so',
              any('paid health bills since' in n and 'Sep 9' in n for n in st['notes']))
        with db_session() as s:
            v, err = hp.correct_terms(s, s.get(HealthPlan, pid), {'deductible': 2500, 'reason': 'typo'})
            s.commit()
            cur = hp.current_terms(s, pid)
            got = (err, cur.deductible, cur.oop_max, cur.tier)
        check(f's299 E7 a correction of the deductible alone keeps the out-of-pocket maximum and the tier ({got})',
              got == (None, 2500.0, 5000.0, 'family'))

        # ── E8 ──
        with db_session() as s:
            before = server._bills_ctx(s)['capacity']['months']
        ms = today.replace(day=1)
        m13 = (ms.replace(year=ms.year - 1) - timedelta(days=1)).replace(day=10)     # the thirteenth month back
        m12 = ms.replace(year=ms.year - 1, day=10)                                     # the twelfth
        add_rows(T(m13, 'S299 OLD', 5, ids['doc']))
        with db_session() as s:
            mid = server._bills_ctx(s)['capacity']['months']
        add_rows(T(m12, 'S299 OLD', 5, ids['doc']))
        with db_session() as s:
            after = server._bills_ctx(s)['capacity']['months']
        check(f's299 E8 the leanest month looks at the last twelve complete months, not thirteen ({before}, {mid}, {after})',
              mid == before and after <= 12)

        # ── E4 ──
        reader = type('R', (), {'today': date(2026, 10, 31)})()
        real_names = ri.record_names
        ri.record_names = lambda r: {'payees': [], 'categories': ['Groceries', 'Restaurants'], 'accounts': [], 'debts': []}
        try:
            rg = ri.read(reader, 'groceries from 2024 to 2025')
            ra = ri.read(reader, 'Compare groceries 2025 to 2024')
            rb = ri.read(reader, 'compare dining 2025 and 2024')
        finally:
            ri.record_names = real_names
        from core import periods
        span = lambda txt: periods.read_period(txt or '', reader.today)['months']
        g = rg['sections'][0]['settings'] if rg['sections'] else {}
        check(f's299 E4 "groceries from 2024 to 2025" is both years ({g})',
              g.get('category') == 'Groceries' and len(span(g.get('period'))) == 24)
        two = lambda r: (r['sections'] and r['sections'][0]['id'] == '5.2'
                         and span(r['sections'][0]['settings'].get('period'))[0] == '2025-01'
                         and span(r['sections'][0]['settings'].get('period_b'))[0] == '2024-01')
        check(f's299 E4 "compare groceries 2025 to 2024" and "compare dining 2025 and 2024" keep the second year '
              f'({ra["sections"]}, {rb["sections"]})', two(ra) and two(rb)
              and rb['sections'][0]['settings'].get('category') == 'Restaurants')
    finally:
        from core.database import LedgerLineRecord, MedicalBillAccount, MedicalProvider
        with db_session() as s:
            provs = [p.id for p in s.query(MedicalProvider).filter(MedicalProvider.name.like('S299%')).all()]
            accts = [a.id for a in s.query(MedicalBillAccount).filter(MedicalBillAccount.provider_id.in_(provs)).all()]
            s.query(MedicalBillAccount).filter(MedicalBillAccount.id.in_(accts)).delete(synchronize_session=False)
            s.query(MedicalProvider).filter(MedicalProvider.id.in_(provs)).delete(synchronize_session=False)
            s.query(LedgerLineRecord).filter(LedgerLineRecord.transaction_id.in_(made_rows)).delete(synchronize_session=False)
            s.query(Transaction).filter(Transaction.id.in_(made_rows)).delete(synchronize_session=False)
            s.query(Account).filter(Account.id.in_(made_acc)).delete(synchronize_session=False)
            s.query(AppSetting).filter_by(key='speaker_person_id').delete()
            if speaker_before is not None:
                s.add(AppSetting(key='speaker_person_id', value=speaker_before))
            s.commit()
