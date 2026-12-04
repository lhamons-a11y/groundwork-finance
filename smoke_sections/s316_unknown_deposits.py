"""Rob 2026-11-18 (after item 119 slice 2): a deposit Groundwork can't place is asked in Needs attention.

    D1  a deposit nothing on record settles (filed nowhere; a client's payment the importer filed under a spending
        category) is listed by /api/deposits, in the server's words, and counted in nothing
    D2  each answer is the person's: "Income" counts it as income, "Money back for a purchase" nets it in the category it
        is filed under, "From another of my accounts" makes it a move - and it leaves the list
    D3  Undo withdraws the answer (appended, nothing removed) and the deposit is asked again
    D4  a wrong answer or a debit is refused; the Dashboard shows the question with its three answers
    D5  no id is given twice (item 119, found by D1 in the full gate): a new line never takes a deleted line's id, so it
        inherits nothing - no correction, no answer; a set-aside line still restores with its own id
    D6  a database from before the high-water mark starts it above every id a kept record refers to
    D7  the answer's fingerprint still guards an answer from a line it wasn't given for (a backstop for older data)
"""
import json
from datetime import date


def run(ctx):
    check, c, H, HJ = ctx.check, ctx.c, ctx.H, ctx.HJ
    from core import money_kind
    from core.database import Account, Category, Transaction, db_session
    with db_session() as s:
        a = Account(name='s316 Checking', type='checking')
        s.add(a)
        s.flush()
        dental = s.query(Category).filter_by(name='Dental').first()
        rows = [Transaction(date=date(2099, 4, 17), amount=412.53, type='credit', description='S316 MOBILE DEPOSIT',
                            merchant='S316 MOBILE DEPOSIT', account_id=a.id),
                Transaction(date=date(2099, 4, 4), amount=2507.11, type='credit', description='S316 RIVERBEND ACH PMT',
                            merchant='S316 RIVERBEND ACH PMT', account_id=a.id, category_id=dental.id if dental else None),
                Transaction(date=date(2099, 4, 8), amount=133.07, type='credit', description='S316 WIRE IN',
                            merchant='S316 WIRE IN', account_id=a.id),
                Transaction(date=date(2099, 4, 9), amount=61.40, type='debit', description='S316 MEIJER',
                            merchant='S316 MEIJER', account_id=a.id)]
        s.add_all(rows)
        s.commit()
        ids, acct_id = [t.id for t in rows], a.id
    get = lambda: (c.get('/api/deposits', headers=H).get_json() or {}).get('data') or {}
    kind = lambda i: (money_kind.kinds(db_session()).get(i) or {})

    try:
        listed = {x['id']: x for x in get().get('attention', [])}
        check(f's316 D1 the three deposits nothing places are asked, the purchase is not ({sorted(listed)}; '
              f'{[(i, kind(i).get("kind"), kind(i).get("shared_bill"), kind(i).get("said_deposit")) for i in ids]})',
              all(i in listed for i in ids[:3]) and ids[3] not in listed
              and all(kind(i)['kind'] == 'unknown' for i in ids[:3])
              and "isn't counted as income or as money back" in listed.get(ids[0], {}).get('sentence', ''))

        post = lambda body: c.post('/api/deposits/answer', headers=HJ, data=json.dumps(body))
        r1, r2, r3 = post({'id': ids[0], 'answer': 'income'}), post({'id': ids[1], 'answer': 'refund'}), \
            post({'id': ids[2], 'answer': 'move'})
        k0, k1, k2 = kind(ids[0]), kind(ids[1]), kind(ids[2])
        after = {x['id'] for x in get().get('attention', [])}
        check(f's316 D2 each answer is the person\'s: income, money back in Dental, a move - and asked no more '
              f'({k0.get("kind")}, {k1.get("kind")}/{k1.get("category")}, {k2.get("kind")})',
              r1.status_code == r2.status_code == r3.status_code == 200 and k0['kind'] == 'income'
              and k1['kind'] == 'refund' and k1['category'] == ('Dental' if dental else 'Other')
              and k2['kind'] == 'own_move' and not (set(ids[:3]) & after))

        n = r1.get_json()['data']['said']['n']
        u = c.post('/api/deposits/undo', headers=HJ, data=json.dumps({'n': n}))
        again = {x['id'] for x in get().get('attention', [])}
        check(f's316 D3 Undo withdraws the answer and the deposit is asked again ({u.status_code})',
              u.status_code == 200 and kind(ids[0])['kind'] == 'unknown' and ids[0] in again
              and any(e.get('answer') == 'withdrawn' for e in __import__('core.deposits', fromlist=['said']).said(db_session())))

        bad = post({'id': ids[0], 'answer': 'maybe'})
        debit = post({'id': ids[3], 'answer': 'income'})
        dash = (ctx.BASE / 'static' / 'js' / 'teaching' / 'dashboard.js').read_text(encoding='utf-8')
        check(f's316 D4 a wrong answer and a debit are refused; the Dashboard asks with three answers '
              f'({bad.status_code}, {debit.status_code})',
              bad.status_code == 400 and debit.status_code == 404 and "'/api/deposits'" in dash
              and all(w in dash for w in ('Money back for a purchase', "b('income', 'Income')", 'From another of my accounts')))
        # D5: no id is given twice - delete the two newest lines hard, as a test or "delete all" does; the next line
        # is given an id above both, and a set-aside line restores with its own id
        from core import deposits as dp, import_custody
        from core.database import AppSetting, SetAsideTransaction, TXN_ID_HIGH_WATER, TransactionCorrection
        with db_session() as s:
            gone = [ids[3], ids[2]]
            for i in gone:
                s.delete(s.get(Transaction, i))
            s.commit()
            n = Transaction(date=date(2099, 5, 2), amount=77.77, type='credit', description='S316 OTHER DEPOSIT',
                            merchant='S316 OTHER DEPOSIT', account_id=acct_id)
            s.add(n)
            s.commit()
            new_id = n.id
            ids.append(new_id)
            sa = import_custody.set_aside(s, s.get(Transaction, new_id), reason='s316 D5')
            s.commit()
            m = Transaction(date=date(2099, 5, 3), amount=5.55, type='debit', description='S316 AFTER SET ASIDE',
                            merchant='S316 AFTER SET ASIDE', account_id=acct_id)
            s.add(m)
            s.commit()
            after_id = m.id
            ids.append(after_id)
            back, err = import_custody.restore(s, sa.id)
            s.commit()
            back = back.id if back is not None else None
        check(f's316 D5 no id is given twice: a new line is above the deleted {gone} (got {new_id}), is asked afresh, '
              f'and a set-aside line restores with its own id (next line {after_id}; restore: {err or "ok"})',
              new_id > max(gone) and kind(new_id).get('kind') == 'unknown' and not kind(new_id).get('said_deposit')
              and after_id > new_id and back == new_id)
        # D6: a database from before the mark - a deleted line's correction is kept, so the next id is above it
        with db_session() as s:
            mark = s.query(AppSetting).filter_by(key=TXN_ID_HIGH_WATER).first()
            saved = int(mark.value) if mark else 0
            top = s.query(Transaction).order_by(Transaction.id.desc()).first()
            hi = max(saved, top.id) + 50
            s.add(TransactionCorrection(transaction_id=hi, field='category', before='', after='Dental'))
            if mark:
                s.delete(mark)
            s.commit()
            o = Transaction(date=date(2099, 5, 4), amount=8.88, type='debit', description='S316 OLD DATABASE',
                            merchant='S316 OLD DATABASE', account_id=acct_id)
            s.add(o)
            s.commit()
            old_id = o.id
            ids.append(old_id)
            mark = s.query(AppSetting).filter_by(key=TXN_ID_HIGH_WATER).first()
            now_mark = int(mark.value) if mark else None
            s.query(TransactionCorrection).filter_by(transaction_id=hi).delete()
            s.commit()
        check(f's316 D6 a database from before the mark starts it above every id a record refers to ({old_id} > {hi}; '
              f'mark now {now_mark})', old_id == hi + 1 and now_mark == old_id)
        # D7: the fingerprint - an answer recorded for this id but another amount does not move the line
        with db_session() as s:
            row = s.query(AppSetting).filter_by(key=dp.SETTING).first()
            entries = dp.said(s) + [{'n': len(dp.said(s)), 'id': new_id, 'answer': 'income', 'amount': 9999.99,
                                     'date': '2099-05-02', 'at': '2099-05-02T00:00:00'}]
            row.value = json.dumps(entries)
            s.commit()
        check(f's316 D7 an answer for the same id but another amount does not move the line ({kind(new_id).get("kind")})',
              kind(new_id).get('kind') == 'unknown' and not kind(new_id).get('said_deposit'))
        # D8 (walked in the app 2026-11-19, rule B3): a credit on a card is never asked as income - and refused as one
        with db_session() as s:
            card = Account(name='s316 Card', type='credit_card')
            s.add(card)
            s.flush()
            ct = Transaction(date=date(2099, 5, 6), amount=25.00, type='credit', description='S316 STORE RETURN',
                             merchant='S316 STORE RETURN', account_id=card.id)
            s.add(ct)
            s.commit()
            card_id, ct_id = card.id, ct.id
            ids.append(ct_id)
        try:
            item = next((x for x in get().get('attention', []) if x['id'] == ct_id), {})
            refused = c.post('/api/deposits/answer', headers=HJ, data=json.dumps({'id': ct_id, 'answer': 'income'}))
            dash = open('static/js/teaching/dashboard.js', encoding='utf-8').read()
            check(f"s316 D8 a card's credit is asked as money back or a payment, never income ({item.get('answers')}; "
                  f"income answer {refused.status_code})",
                  item.get('answers') == ['refund', 'move'] and refused.status_code == 400
                  and "i.answers.indexOf('income') >= 0 ? b('income', 'Income')" in dash)
        finally:
            with db_session() as s:
                s.query(Account).filter_by(id=card_id).delete()
                s.commit()
    finally:
        with db_session() as s:
            from core.database import AppSetting
            row = s.query(AppSetting).filter_by(key='deposits_said_json').first()
            if row:
                s.delete(row)
            s.query(Transaction).filter(Transaction.id.in_(ids)).delete(synchronize_session=False)
            from core.database import SetAsideTransaction as _SA
            s.query(_SA).filter(_SA.reason == 's316 D5').delete(synchronize_session=False)
            s.query(Account).filter_by(id=acct_id).delete()
            s.commit()
