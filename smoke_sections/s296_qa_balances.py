"""Post-release QA (2026-11-11), fix group B: balances after an import, the commit path, the auto-import queue.

    B1  a card's OFX states owed as negative (LEDGERBAL -838.33): the linked debt is owed $838.33, never -$838.33; a
        true credit balance (an overpaid card, LEDGERBAL +25.00) stays a credit (-$25.00)
    B2  importing HISTORY into a card whose balance was entered never adds the history again (Chase $1,237.25 became
        $2,474.50): the first import moves nothing; later, only rows dated from the account's newest row move it; a
        file with no running balance never writes or overwrites the month's saved history (3,840 / 600 kept)
    B3  $0.00 is a balance: an account the file brings to exactly zero shows zero, and a linked debt moves to 0
    B4  re-importing an older file never brings back a pending line already paired and set aside: it is held back
    B5  the auto-import queue keeps more than 5 files: fetching 7 accounts offers 7
    B6  byte-identical downloads fetched for two accounts preselect neither
    B7  the Mac download saver steps past a leftover "X.csv.part"; a failed rename into place is logged, not passed
"""
import io
import json
import tempfile
from datetime import date, timedelta
from pathlib import Path


def _ofx(rows, ledger):
    trn = ''.join(f'<STMTTRN><TRNTYPE>{"DEBIT" if a < 0 else "CREDIT"}<DTPOSTED>{d:%Y%m%d}120000<TRNAMT>{a:.2f}'
                  f'<FITID>{fid}<NAME>{n}</STMTTRN>\n' for d, a, n, fid in rows)
    return ('OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\n\n<OFX><CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS>'
            f'<CURDEF>USD<BANKTRANLIST>\n{trn}</BANKTRANLIST><LEDGERBAL><BALAMT>{ledger:.2f}<DTASOF>20261101'
            '</LEDGERBAL></CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>\n')


def run(ctx):
    check, c, H, HJ = ctx.check, ctx.c, ctx.H, ctx.HJ
    import server
    import bank_agent_window as baw
    from core.database import DebtAccount, DebtBalanceHistory, Transaction, db_session

    def data(r):
        j = r.get_json(silent=True) or {}
        return j.get('data', j)

    def preview(name, text):
        return data(c.post('/api/import/preview', headers=H, content_type='multipart/form-data',
                           data={'file': (io.BytesIO(text.encode()), name)}))

    def commit(records, aid):
        return data(c.post('/api/import/commit', headers=HJ, data=json.dumps(
            {'records': records, 'account_id': aid, 'account_name': 'x'})))

    def card(name, bal):
        d = data(c.post('/api/debt', headers=HJ, data=json.dumps({'name': name, 'current_balance': bal})))
        return d['id'], d['linked_account_id']

    def owed(debt_id):
        with db_session() as s:
            return s.get(DebtAccount, debt_id).current_balance

    def records(pv):
        return pv.get('records') or pv.get('sample_records') or []

    d0 = date(2026, 10, 1)

    # ── B1 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    did, aid = card('S296 OFX Card', 700.0)
    pv = preview('card.qfx', _ofx([(d0, -100.0, 'GROCER ONE', 'S296A1'), (d0 + timedelta(5), -38.33, 'FUEL TWO', 'S296A2'),
                                   (d0 + timedelta(9), 200.0, 'PAYMENT THANK YOU', 'S296A3')], -838.33))
    commit(records(pv), aid)
    check(f's296 B1 a card OFX stating -838.33 leaves the linked debt owed $838.33, not negative ({owed(did)})',
          owed(did) is not None and abs(owed(did) - 838.33) < 0.005)
    did2, aid2 = card('S296 Overpaid Card', 10.0)
    commit(records(preview('over.qfx', _ofx([(d0, -15.0, 'COFFEE SHOP', 'S296B1'),
                                             (d0 + timedelta(3), 50.0, 'PAYMENT THANK YOU', 'S296B2')], 25.0))), aid2)
    check(f's296 B1 an overpaid card (OFX LEDGERBAL +25.00) is a $25.00 credit, -25.0 ({owed(did2)})',
          owed(did2) is not None and abs(owed(did2) + 25.0) < 0.005)

    # ── B2 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    did3, aid3 = card('S296 History Card', 1237.25)
    hist = [{'date': (d0 + timedelta(i)).isoformat(), 'description': f'S296 STORE {i}', 'amount': 41.0 + i,
             'type': 'debit', 'category': 'Other'} for i in range(10)]
    hist.append({'date': (d0 + timedelta(11)).isoformat(), 'description': 'S296 PAYMENT', 'amount': 120.0,
                 'type': 'credit', 'category': 'Other'})
    with db_session() as s:
        s.add(DebtBalanceHistory(debt_id=did3, month='2026-10', balance=3840.0, payment=600.0, min_payment=35.0))
        # QA 2026-11-12 item 4: B2's rule is the one for a balance with no recorded time (every debt from before the
        # column); one typed today would hold these October rows as already in it (s302 I4 covers that rule).
        s.get(DebtAccount, did3).current_balance_set_at = None
        s.commit()
    commit(hist, aid3)
    check(f"s296 B2 an account's first import (history, no running balance) leaves the entered $1,237.25 ({owed(did3)})",
          owed(did3) is not None and abs(owed(did3) - 1237.25) < 0.005)
    with db_session() as s:
        h = s.query(DebtBalanceHistory).filter_by(debt_id=did3, month='2026-10').first()
        hb, hp = h.balance, h.payment
    check(f"s296 B2 a file with no running balance never overwrites the month's saved history (3,840 / 600: {hb} / {hp})",
          abs(hb - 3840.0) < 0.005 and abs(hp - 600.0) < 0.005)
    commit([{'date': (d0 + timedelta(2)).isoformat(), 'description': 'S296 OLD LATE ROW', 'amount': 9.0,
             'type': 'debit', 'category': 'Other'},
            {'date': (d0 + timedelta(20)).isoformat(), 'description': 'S296 NEW CHARGE', 'amount': 50.0,
             'type': 'debit', 'category': 'Other'}], aid3)
    check(f's296 B2 a later import moves the debt by the rows dated after the last one only (+50.00, not +59.00: '
          f'{owed(did3)})', owed(did3) is not None and abs(owed(did3) - 1287.25) < 0.005)

    # ── B3 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    acct = data(c.post('/api/accounts', headers=HJ, data=json.dumps({'name': 'S296 Zero Checking', 'type': 'checking'})))
    zid = acct.get('id') or (acct.get('account') or {}).get('id')
    commit([{'date': d0.isoformat(), 'description': 'S296 PAY IN', 'amount': 100.0, 'type': 'credit',
             'category': 'Other', 'running_balance': 100.0},
            {'date': (d0 + timedelta(1)).isoformat(), 'description': 'S296 SPEND ALL', 'amount': 100.0, 'type': 'debit',
             'category': 'Other', 'running_balance': 0.0}], zid)
    row = next((a for a in data(c.get('/api/accounts/with-balances', headers=H)) if a.get('id') == zid), {})
    check(f"s296 B3 an account the file brings to exactly $0.00 shows 0.00 from the bank "
          f"({row.get('balance')}, {row.get('balance_basis')})",
          row.get('balance') == 0.0 and row.get('balance_basis') == 'bank')
    did4, aid4 = card('S296 Paid Card', 300.0)
    commit(records(preview('zero.qfx', _ofx([(d0, -20.0, 'BOOK SHOP', 'S296C1'),
                                             (d0 + timedelta(4), 320.0, 'PAYMENT THANK YOU', 'S296C2')], 0.0))), aid4)
    check(f's296 B3 a card the file brings to $0.00 is moved to 0 ({owed(did4)})',
          owed(did4) is not None and abs(owed(did4)) < 0.005)

    # ── B4 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    acct = data(c.post('/api/accounts', headers=HJ, data=json.dumps({'name': 'S296 Pending Checking', 'type': 'checking'})))
    pid = acct.get('id') or (acct.get('account') or {}).get('id')
    older = [{'date': d0.isoformat(), 'description': 'OLIVE GARDEN 1234', 'amount': 40.0, 'type': 'debit',
              'category': 'Other', 'pending': True}]
    commit(older, pid)
    r = commit([{'date': (d0 + timedelta(2)).isoformat(), 'description': 'OLIVE GARDEN 1234', 'amount': 48.0,
                 'type': 'debit', 'category': 'Other'}], pid)
    pair = (r.get('pending_pairs') or [{}])[0].get('id')
    from core import bank_versions as bv
    with db_session() as s:
        bv.answer(s, pair, True)
        s.commit()
    r = commit(older, pid)
    with db_session() as s:
        live = s.query(Transaction).filter_by(account_id=pid).all()
        forties = [t for t in live if abs(t.amount - 40.0) < 0.005]
    check(f's296 B4 re-importing the older file holds the paired pending $40 back, never counted twice '
          f'(live $40 lines: {len(forties)}, created {r.get("created")})', pair and not forties and r.get('created') == 0)

    # ── B5 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    server._auto_import_queue.clear()
    for i in range(7):
        c.post('/api/auto-import/queue', headers=HJ, data=json.dumps({'filename': f's296_{i}.csv', 'content': 'a,b\n'}))
    got = 0
    for _ in range(20):                       # an empty queue answers with no 'data' at all
        if not (c.get('/api/auto-import/pending', headers=H).get_json(silent=True) or {}).get('data'):
            break
        got += 1
    check(f's296 B5 fetching 7 accounts offers all 7 files, none dropped ({got})', got == 7)

    # ── B6 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    sha = 'ab' * 32
    with db_session() as s:
        for key in ('account:900001', 'account:900002'):
            server.log_historian_event(s, 'statement_fetched', context={'content_sha256': sha, 'account_key': key,
                                                                        'outcome': 'downloaded'})
        s.commit()
        ff = server._fetched_for(s, sha)
    check(f's296 B6 one file fetched byte-identical for two accounts preselects neither ({ff})', ff is None)

    # ── B7 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    folder = tempfile.mkdtemp(prefix='s296_')
    (Path(folder) / 'X.csv.part').write_text('')
    p = baw.unique_path(folder, 'X.csv')
    check(f's296 B7 a leftover "X.csv.part" is stepped past ({Path(p).name})', Path(p).name == 'X (2).csv')
    src = (ctx.BASE / 'bank_agent_window.py').read_text(encoding='utf-8')
    saver = src[src.index('def downloadDidFinish_'):src.index('def download_didFailWithError_')]
    check('s296 B7 a finished download that cannot be renamed into place is logged, not passed over',
          'except OSError:\n                    pass' not in saver and 'warning(' in saver)
