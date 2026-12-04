"""Item 7 (BUILD_RECS 2026-11-12, G5): roommates and partners paying back a shared bill - told, never guessed.

Repro: rent $1,995 paid by the person, two roommates each sending $665 by Zelle. Before: the $1,330 was income (X7 reads
Zelle money in as income), rent read $1,995, and the year-end packet listed the roommates as income payers.

    SB1 a deposit the person marks "paid me back for Rent" is filed in Rent and read as money back on it (kind refund,
        shared_bill), never income; a charge, a non-spending category and a second mark are refused
    SB2 the month's rent reads $665 and income leaves out the $1,330 - the server's one total (money_kind.spending_of,
        the Dashboard check-in's), Reports' rows (agent_hands), and the year-end packet, which lists neither roommate
    SB3 the payer is remembered: their next deposit is OFFERED for Rent, not filed until the person says yes; "no, not
        this one" stops that deposit being offered; "stop offering" forgets the payer
    SB4 Budget actuals on the page (_catSpentInMonth, run in Node) net the paybacks too: $665, the same figure
    SB5 "not a payback" puts the deposit back where it was; a marked deposit is never offered as a work repayment
    SB6 on the page: the row's ⇆ on deposits, the card, and the Ledger's words for it
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date, timedelta


def run(ctx):
    check, c, H, HJ = ctx.check, ctx.c, ctx.H, ctx.HJ
    app = ctx.app_src
    import server
    from core import agent_hands as ah
    from core import money_kind, reimburse
    from core.database import (AppSetting, Category, HistorianEntry, ReimbursableItem, ReimbursementMatch, Transaction,
                               db_session)

    first = date.today().replace(day=1)
    m1 = (first - timedelta(days=1)).replace(day=1)              # last month
    m0 = (m1 - timedelta(days=1)).replace(day=1)                 # the month before
    if m0.year != m1.year:                                       # keep both in one year for the packet
        m1, m0 = date(m1.year, 2, 1), date(m1.year, 1, 1)
    with db_session() as s:
        inc = s.query(Category).filter_by(name='Income').first() or Category(name='Income', type='income')
        rent = Category(name='s307 Rent', type='expense')
        shop = Category(name='s307 Supplies', type='expense')
        s.add_all([inc, rent, shop]); s.flush()
        T = lambda d, amt, kind, cat, m: Transaction(date=d, amount=amt, type=kind, category_id=cat.id if cat else None,
                                                    merchant=m, description=m)
        rows = {'rent0': T(m0.replace(day=1), 1995.0, 'debit', rent, 's307 PARKSIDE APTS RENT'),
                'jl0': T(m0.replace(day=3), 665.0, 'credit', None, 's307 ZELLE FROM JORDAN LEE'),
                'sp0': T(m0.replace(day=4), 665.0, 'credit', None, 's307 VENMO FROM SAM PARK'),
                'rent1': T(m1.replace(day=1), 1995.0, 'debit', rent, 's307 PARKSIDE APTS RENT'),
                'jl1': T(m1.replace(day=3), 665.0, 'credit', None, 's307 ZELLE FROM JORDAN LEE'),
                'sp1': T(m1.replace(day=4), 665.0, 'credit', None, 's307 VENMO FROM SAM PARK'),
                'buy': T(m0.replace(day=2), 100.0, 'debit', shop, 's307 Office Depot')}
        s.add_all(rows.values()); s.commit()
        ids = {k: v.id for k, v in rows.items()}
        ids.update(rent=rent.id, shop=shop.id, inc=inc.id)
        before = money_kind.kinds(s)
    post = lambda path, body: c.post(path, headers=HJ, data=json.dumps(body))
    was_income = all(before[ids[k]]['kind'] == 'income' for k in ('jl0', 'sp0', 'jl1', 'sp1'))

    # ── SB1 ───────────────────────────────────────────────────────────────────────────────────────────────────────
    r1 = post('/api/reimburse/shared/mark', {'transaction_id': ids['jl0'], 'category_id': ids['rent']})
    r2 = post('/api/reimburse/shared/mark', {'transaction_id': ids['sp0'], 'category_id': ids['rent']})
    again = post('/api/reimburse/shared/mark', {'transaction_id': ids['jl0'], 'category_id': ids['rent']})
    charge = post('/api/reimburse/shared/mark', {'transaction_id': ids['rent0'], 'category_id': ids['rent']})
    to_inc = post('/api/reimburse/shared/mark', {'transaction_id': ids['jl1'], 'category_id': ids['inc']})
    kinds = c.get('/api/transactions/kinds', headers=H).get_json()['data']
    kj = kinds[str(ids['jl0'])]
    with db_session() as s:
        filed = s.get(Transaction, ids['jl0']).category_id
    check(f'SB1 a marked payback is filed in the bill and read as money back on it, not income (was income: {was_income}; {kj})',
          was_income and r1.status_code == 200 and r2.status_code == 200 and filed == ids['rent']
          and kj['kind'] == 'refund' and kj['kind_category'] == 's307 Rent' and kj['shared_bill'] is True)
    check('SB1 a charge, a non-spending category and a second mark are refused',
          again.status_code == 400 and charge.status_code == 400 and to_inc.status_code == 400)

    # ── SB3: the payers are remembered, their next deposits offered, nothing filed yet ─────────────────────────────
    st = c.get('/api/reimburse/shared', headers=H).get_json()['data']
    offered = {o['id']: o for o in st['offers']}
    with db_session() as s:
        k1 = money_kind.kinds(s)
    check(f'SB3 each payer is remembered and their next deposit offered for Rent, nothing filed until the person says so ({sorted(offered)})',
          ids['jl1'] in offered and ids['sp1'] in offered and offered[ids['jl1']]['bill'] == 's307 Rent'
          and k1[ids['jl1']]['kind'] == 'income' and ids['jl0'] not in offered)
    post('/api/reimburse/shared/mark', {'transaction_id': ids['jl1'], 'category_id': offered[ids['jl1']]['category_id']})
    post('/api/reimburse/shared/mark', {'transaction_id': ids['sp1'], 'category_id': offered[ids['sp1']]['category_id']})

    # ── SB2: every server reader ──────────────────────────────────────────────────────────────────────────────────
    with db_session() as s:
        k = money_kind.kinds(s)
        mrows = s.query(Transaction).filter(Transaction.date >= m1, Transaction.date < first,
                                            Transaction.merchant.like('s307 %'), Transaction.merchant.notlike('%Office%')).all()
        spent, _ = money_kind.spending_of(mrows, k)
        income = sum(t.amount for t in mrows if k[t.id]['kind'] == 'income')
        from core import checkin
        ck_spent = checkin._spend(s, m1, first - timedelta(days=1), k)[0]
        ck_all = checkin._spend(s, m1, first - timedelta(days=1), {i: v for i, v in k.items()
                                                                  if i not in {t.id for t in mrows}})[0]
    rrows, _ = ah._rows(ah.Reader(lambda *a, **kw: {}, db_session, today=date.today()))
    rep = round(sum(ah._signed(r) for r in rrows if ah._spend(r) and r['category'] == 's307 Rent'
                    and r['date'][:7] == m1.strftime('%Y-%m')), 2)
    rep_inc = [r for r in rrows if r['kind'] == 'income' and 's307' in r['payee']]
    with db_session() as s:
        ye = server._year_end(s, m1.year)
    ye_rent = next((x['total'] for x in ye['categories'] if x['name'] == 's307 Rent'), None)
    ye_payers = [p['payer'] for p in ye['income'] if 's307' in p['payer']]
    check(f'SB2 the month\'s rent reads $665 and the $1,330 is not income (spending {spent}, income {income}, check-in {round(ck_spent - ck_all, 2)})',
          spent == 665.0 and income == 0 and round(ck_spent - ck_all, 2) == 665.0)
    check(f'SB2 Reports read the same: rent ${rep}, no roommate as income ({len(rep_inc)})', rep == 665.0 and not rep_inc)
    check(f'SB2 the year-end packet: rent ${ye_rent} for the two months, no roommate listed as an income payer ({ye_payers})',
          ye_rent == 1330.0 and not ye_payers)

    # ── SB4: Budget actuals on the page, in Node ──────────────────────────────────────────────────────────────────
    out = None
    node = shutil.which('node')
    if node:
        kinds = c.get('/api/transactions/kinds', headers=H).get_json()['data']
        with db_session() as s:
            txs = [{'id': t.id, 'date': t.date.isoformat(), 'amount': t.amount, 'type': t.type, 'category_id': t.category_id,
                    'category': 's307 Rent', **kinds[str(t.id)]}
                   for t in s.query(Transaction).filter(Transaction.category_id == ids['rent']).all()]
        names = ('_localISODate', '_catChildIds', '_catByName', '_catIsParent', '_catTxnsInMonth', '_catSpentInMonth', '_catAmt')
        fns = ''.join(re.search(r'\nfunction ' + n + r'\(.*?\n\}\n', app, re.S).group(0) for n in names)
        js = ('const S = %s;\n' % json.dumps({'transactions': txs, 'categories': [{'id': ids['rent'], 'name': 's307 Rent', 'parent_id': None}]})
              + fns + 'console.log(JSON.stringify(_catSpentInMonth("s307 Rent", %s)));' % json.dumps(m1.strftime('%Y-%m')))
        fd, p = tempfile.mkstemp(suffix='.js')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(js)
        try:
            res = subprocess.run([node, p], capture_output=True, text=True, encoding='utf-8', timeout=60)
            out = json.loads(res.stdout or 'null')
        except Exception:                      # noqa: BLE001
            out = None
        finally:
            os.remove(p)
    check(f'SB4 Budget actuals on the page net the paybacks: rent ${out} for the month', out == 665.0)

    # ── SB3 (cont.): no, not this one; stop offering ──────────────────────────────────────────────────────────────
    with db_session() as s:
        jl2 = Transaction(date=date.today(), amount=665.0, type='credit', merchant='s307 ZELLE FROM JORDAN LEE',
                          description='s307 ZELLE FROM JORDAN LEE')
        sp2 = Transaction(date=date.today(), amount=40.0, type='credit', merchant='s307 VENMO FROM SAM PARK',
                          description='s307 VENMO FROM SAM PARK')
        s.add_all([jl2, sp2]); s.commit()
        ids.update(jl2=jl2.id, sp2=sp2.id)
    post('/api/reimburse/shared/decline', {'transaction_id': ids['sp2']})
    st = c.get('/api/reimburse/shared', headers=H).get_json()['data']
    o1 = {o['id'] for o in st['offers']}
    sam = next(p['payer'] for p in st['payers'] if 'sam' in p['payer'])
    post('/api/reimburse/shared/forget', {'payer': sam})
    st2 = c.get('/api/reimburse/shared', headers=H).get_json()['data']
    check(f'SB3 "no, not this one" stops that deposit being offered; "stop offering" forgets the payer ({sorted(o1)})',
          ids['jl2'] in o1 and ids['sp2'] not in o1 and not any('sam' in p['payer'] for p in st2['payers'])
          and len(st2['marked']) == 4)

    # ── SB5 ───────────────────────────────────────────────────────────────────────────────────────────────────────
    un = post('/api/reimburse/shared/unmark', {'transaction_id': ids['jl1']})
    with db_session() as s:
        back = s.get(Transaction, ids['jl1']).category_id
        kb = money_kind.kinds(s)[ids['jl1']]['kind']
        _set = lambda key, v: (s.query(AppSetting).filter_by(key=key).delete(), s.add(AppSetting(key=key, value=v)))
        _set('work_reimbursements_said', json.dumps({'answer': 'yes'}))
        item, _ = reimburse.mark(s, ids['buy'], 'Acme')
        cands = [x['id'] for x in reimburse.candidates(s, item)]
        blocked = reimburse.match(s, item.id, ids['jl0'])[1]
        s.rollback()
        notes = s.query(HistorianEntry).filter(HistorianEntry.event_category.like('shared_bill_%')).count()
    check(f'SB5 "not a payback" puts the deposit back where it was ({back}, {kb}); a marked payback is never a work repayment',
          un.status_code == 200 and back is None and kb == 'income' and ids['jl0'] not in cands and ids['sp0'] not in cands
          and blocked and notes >= 5)

    # ── SB6 ───────────────────────────────────────────────────────────────────────────────────────────────────────
    check('SB6 on the page: the ⇆ on a deposit row, the card, and the Ledger\'s words for a payback',
          'sharedPick(${t.id})' in app and 'Paid back for shared bills' in app and 'paid you back for ${t.kind_category' in app
          and 'id="ledgerSharedBills"' in ctx.html_src and 'renderLedgerShared();' in app)

    with db_session() as s:
        s.query(ReimbursementMatch).delete(); s.query(ReimbursableItem).delete()
        s.query(Transaction).filter(Transaction.merchant.like('s307 %')).delete(synchronize_session=False)
        s.query(Category).filter(Category.name.like('s307%')).delete(synchronize_session=False)
        s.query(AppSetting).filter(AppSetting.key.in_(['work_reimbursements_said', reimburse.SHARED_SETTING])).delete(
            synchronize_session=False)
        s.query(HistorianEntry).filter(HistorianEntry.event_category.like('shared_bill_%')).delete(synchronize_session=False)
        s.commit()
