"""QA round 3 (2026-11-13), group X: money classification and imports.

    X1  a car loan's "INTEREST PAYMENT" (filed Interest & Dividends) counted +$98.82 as income: a credit on a card or
        loan account filed in an income category, or in the bank's words for interest earned, is the debt's own line
        (debt_payment), never income - a checking account's interest stays income; the importer's Interest & Dividends
        rule leaves loan wording alone ("MTG INTEREST PAID", "AUTO LOAN - INTEREST PAYMENT", "CAR LOAN INT PD", ...),
        whole line, and the page's clientAutoCategory files them the same way
    X2  a credit filed in a spending leaf from a payee never bought from ("RIVERBEND DENTAL ACH PMT" -> Dental) is not
        a refund ('unknown'); it is one when the payee was bought from, the bank says refund, or the person filed it
        there themselves (TransactionCorrection, read by money_kind.kinds); a line refiled by X6 is not "the person's"
    X3  income-change pay detection (_pay_state) leaves out the bank's interest and a tracked IRA's payout (a paired
        move) - only deposits money_kind reads as income, never Interest & Dividends
    X4  every income leaf (Paycheck / Salary, Side Income, Rental Income, Retirement Income, Interest & Dividends) is on
        by default, so a fresh install can pick one; migrate turns on a leaf that stops being optional
    X5  the import's "Map bank categories" panel leaves Groundwork's own leaves out (even one switched off) and offers
        income categories as well as spending
    X6  bank_importer.refile_untouched_other(session, apply=False): lines still in Other that today's rules file
        elsewhere, listed (id, old, new, amount) and moved only with apply; never a hand-filed line, one the person's
        import rule matches, or a charge to an income leaf; its changes are tagged REFILE_VIA; the Tidy route
        POST /api/categories/refile counts and groups them, moves only on apply, and the page asks before it moves
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date, datetime, timedelta
from types import SimpleNamespace as NS

LOAN_LINES = ['MTG INTEREST PAID', 'HELOC INTEREST PAYMENT', 'AUTO LOAN - INTEREST PAYMENT', 'CAR LOAN INT PD',
              'INTEREST PAYMENT ON LOAN', 'MORTGAGE-INTEREST PAYMENT', 'MORTGAGE  INTEREST PAYMENT',
              'HOME EQUITY INTEREST PAYMENT']
EARNED_LINES = ['INTEREST PAID', 'CAPITAL ONE 360 INTEREST PAID', 'ALLY BANK INT PD', 'INTEREST EARNED',
                'SCHWAB DIVIDEND']


def _node(js):
    node = shutil.which('node')
    if not node:
        return None
    fd, p = tempfile.mkstemp(suffix='.js')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(js)
    try:
        return json.loads(subprocess.run([node, p], capture_output=True, text=True, encoding='utf-8',
                                         timeout=60).stdout or 'null')
    except Exception:                      # noqa: BLE001
        return None
    finally:
        os.remove(p)


def _fn(app, name):
    m = re.search(r'\n(?:async )?function ' + re.escape(name) + r'\(.*?\n\}\n', app, re.S)
    return m.group(0) if m else ''


def run(ctx):
    check, app, c, HJ = ctx.check, ctx.app_src, ctx.c, ctx.HJ
    import bank_importer as bi
    import migrate
    import server
    from core import money_kind as mk
    from core.database import Account, AppSetting, Category, Transaction, TransactionCorrection, db_session

    # ── X1 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    cats = {1: NS(id=1, name='Income', type='income', parent_id=None),
            2: NS(id=2, name='Interest & Dividends', type='income', parent_id=1),
            3: NS(id=3, name='Healthcare', type='expense', parent_id=None),
            4: NS(id=4, name='Dental', type='expense', parent_id=3),
            5: NS(id=5, name='Other', type='expense', parent_id=None)}
    acct = {10: 'checking', 20: 'auto_loan', 30: 'credit'}

    def row(i, desc, amt, typ, cat, acc=10, d=date(2026, 10, 26)):
        return NS(id=i, date=d, description=desc, merchant='', amount=amt, type=typ, category_id=cat, account_id=acc)
    rows = [row(1, 'INTEREST PAYMENT', 48.52, 'credit', 2, 20), row(2, 'INTEREST PAYMENT', 50.30, 'credit', 5, 20),
            row(3, 'INTEREST PAID', 4.12, 'credit', 2, 10), row(4, 'CASH BACK DIVIDEND', 9.0, 'credit', 2, 30)]
    k = mk.classify(rows, cats, acct)
    check(f"s309 X1 a car loan's INTEREST PAYMENT filed Interest & Dividends is not income ({k[1]['kind']})",
          k[1]['kind'] == 'debt_payment')
    check(f"s309 X1 the same line filed Other is not income either (EARNED words on a loan) ({k[2]['kind']})",
          k[2]['kind'] == 'debt_payment')
    check(f"s309 X1 nothing on a card is income ({k[4]['kind']})", k[4]['kind'] == 'debt_payment')
    check(f"s309 X1 a checking account's interest stays income ({k[3]['kind']})", k[3]['kind'] == 'income')
    got = {d: bi.auto_category(d) for d in LOAN_LINES}
    check(f's309 X1 the importer never files a loan\'s interest line as Interest & Dividends ({got})',
          all(v != 'Interest & Dividends' for v in got.values()))
    earned = {d: bi.auto_category(d) for d in EARNED_LINES}
    check(f's309 X1 money earned still goes to Interest & Dividends ({earned})',
          all(v == 'Interest & Dividends' for v in earned.values()))
    client = _fn(app, 'clientAutoCategory')
    page = _node(client + 'const L = ' + json.dumps(LOAN_LINES + EARNED_LINES) +
                 ';\nconsole.log(JSON.stringify(Object.fromEntries(L.map(d => [d, clientAutoCategory(d)]))));')
    want = {d: bi.auto_category(d) for d in LOAN_LINES + EARNED_LINES}
    check(f's309 X1 the page files the loan and interest lines as the server does ({page})', page == want)

    # ── X2 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    d0 = date(2026, 3, 1)
    rows = [row(11, 'RIVERBEND DENTAL ACH PMT', 2500.0, 'credit', 4, d=d0),
            row(12, 'SMILE CARE', 80.0, 'debit', 4, d=d0 - timedelta(days=20)),
            row(13, 'SMILE CARE', 30.0, 'credit', 4, d=d0),
            row(14, 'TOOTH CO REFUND', 25.0, 'credit', 4, d=d0),
            row(15, 'BRIGHT DENTAL', 40.0, 'credit', 4, d=d0)]
    k = mk.classify(rows, cats, acct, filed_by_person={15})
    check(f"s309 X2 a deposit from a payee never bought from, filed Dental, is not a refund ({k[11]['kind']})",
          k[11]['kind'] == 'unknown')
    check(f"s309 X2 money back from a payee bought from is a refund ({k[13]['kind']})", k[13]['kind'] == 'refund')
    check(f"s309 X2 the bank's word refund is a refund ({k[14]['kind']})", k[14]['kind'] == 'refund')
    check(f"s309 X2 a deposit the person filed in Dental themselves is a refund ({k[15]['kind']})",
          k[15]['kind'] == 'refund')

    made_t, made_a, made_c = [], [], []
    with db_session() as s:
        dental = s.query(Category).filter_by(name='Dental').first()
        other = s.query(Category).filter_by(name='Other').first()
        chk = Account(name='S309 Checking', type='checking')
        s.add(chk)
        s.flush()
        made_a.append(chk.id)
        a = Transaction(date=date(2026, 2, 2), description='S309 RIVERBEND ACH PMT', merchant='S309 Riverbend',
                        amount=1200.0, type='credit', category_id=dental.id, account_id=chk.id)
        b = Transaction(date=date(2026, 2, 3), description='S309 MOLAR CO', merchant='S309 Molar Co',
                        amount=60.0, type='credit', category_id=other.id, account_id=chk.id)
        s.add_all([a, b])
        s.commit()
        made_t += [a.id, b.id]
        b.category_id = dental.id                                      # the person files it in Dental
        s.commit()
        k = mk.kinds(s)
        check(f"s309 X2 kinds(): the importer's Dental deposit is unknown, the hand-filed one a refund "
              f"({k[a.id]['kind']}, {k[b.id]['kind']})", k[a.id]['kind'] == 'unknown' and k[b.id]['kind'] == 'refund')
        s.query(TransactionCorrection).filter(TransactionCorrection.transaction_id == b.id).update(
            {'via': bi.REFILE_VIA}, synchronize_session=False)
        s.commit()
        k = mk.kinds(s)
        check(f"s309 X2 a line X6 refiled is not the person's own filing ({k[b.id]['kind']})", k[b.id]['kind'] == 'unknown')

    # ── X3 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    today = date.today()
    with db_session() as s:
        cid = {n: s.query(Category).filter_by(name=n).first().id
               for n in ('Paycheck / Salary', 'Interest & Dividends', 'Retirement Income')}
        ira = Account(name='S309 IRA', type='ira')
        s.add(ira)
        s.flush()
        made_a.append(ira.id)
        add = []
        for i in range(20):
            add.append(Transaction(date=today - timedelta(days=14 * i + 3), description='S309 ACME CORP PAYROLL',
                                   merchant='S309 Acme Corp', amount=2300.0, type='credit',
                                   category_id=cid['Paycheck / Salary'], account_id=made_a[0]))
        for i in range(9):
            day = today - timedelta(days=30 * i + 5)
            add.append(Transaction(date=day, description='S309 FIRST BANK INTEREST PAID', merchant='S309 First Bank Interest',
                                   amount=12.34, type='credit', category_id=cid['Interest & Dividends'], account_id=made_a[0]))
            add.append(Transaction(date=day, description='S309 IRA DISTRIBUTION', merchant='S309 Vanguard IRA Distribution',
                                   amount=1000.0, type='debit', category_id=cid['Retirement Income'], account_id=ira.id))
            add.append(Transaction(date=day, description='S309 IRA DISTRIBUTION', merchant='S309 Vanguard IRA Distribution',
                                   amount=1000.0, type='credit', category_id=cid['Retirement Income'], account_id=made_a[0]))
        s.add_all(add)
        s.commit()
        made_t += [t.id for t in add]
        payers = [p['payer'] for p in server._pay_state(s).get('payers') or []]
    check(f"s309 X3 the paycheck is still judged as pay ({payers})", 's309 acme corp' in payers)
    check(f"s309 X3 the bank's interest is not judged as a paycheck ({payers})", 's309 first bank interest' not in payers)
    check(f"s309 X3 a tracked IRA's payout (a move) is not judged as a paycheck ({payers})",
          's309 vanguard ira distribution' not in payers)

    # ── X4 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    leaves = ('Paycheck / Salary', 'Side Income', 'Rental Income', 'Retirement Income', 'Interest & Dividends')
    with db_session() as s:
        st = {n: (lambda x: (x.is_optional, x.is_enabled) if x else None)(s.query(Category).filter_by(name=n).first())
              for n in leaves}
    check(f's309 X4 every income leaf is on and not optional on a fresh install ({st})',
          all(v == (False, True) for v in st.values()))
    with db_session() as s:
        side = s.query(Category).filter_by(name='Side Income').first()
        side.is_optional, side.is_enabled = True, False                # as 2.0.1 seeded it
        s.commit()
        migrate._seed_child_categories(s)
        s.commit()
        side = s.query(Category).filter_by(name='Side Income').first()
        st = (side.is_optional, side.is_enabled)
    check(f's309 X4 migrate turns on an income leaf that stops being optional ({st})', st == (False, True))

    # ── X5 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    pcats = [{'id': 1, 'name': 'Utilities', 'type': 'expense', 'parent_id': None},
             {'id': 2, 'name': 'Water', 'type': 'expense', 'parent_id': 1},
             {'id': 3, 'name': 'Income', 'type': 'income', 'parent_id': None},
             {'id': 4, 'name': 'Paycheck / Salary', 'type': 'income', 'parent_id': 3, 'is_enabled': False},
             {'id': 5, 'name': 'Side Income', 'type': 'income', 'parent_id': 3}]
    helpers = ''.join(_fn(app, n) for n in ('esc', '_catByName', '_catParents', '_catChildrenOf', '_catTree',
                                            '_categoryNames', '_importRuleCategoryOptions', 'renderImportPreview'))
    out = _node('const S = {categories: ' + json.dumps(pcats) + ', expenses: []};\n'
                'const box = {innerHTML: ""}; const g = id => id === "importPreview" ? box : null;\n'
                'let _categoryMap = {}; let _importBank = "Test"; let _importRecords = [];\n'
                'function fmtD(x){ return String(x); }\n' + helpers +
                'renderImportPreview({category_summary: {"Paycheck / Salary": 3, "Payroll Deposits": 2}, sample_records: [], warnings: []});\n'
                'const h = box.innerHTML; const panel = (h.match(/id="categoryMappingRows"[\\s\\S]*?<\\/div>\\s*<\\/div>/) || [""])[0];\n'
                'console.log(JSON.stringify({rows: [...panel.matchAll(/data-bank-cat="([^"]+)"/g)].map(m => m[1]),'
                ' side: /value="Side Income"/.test(panel), water: /value="Water"/.test(panel)}));')
    out = out or {}
    check(f"s309 X5 Groundwork's own leaf (Paycheck / Salary, even switched off) is not listed to map ({out.get('rows')})",
          out.get('rows') == ['Payroll Deposits'])
    check('s309 X5 the map offers income categories as well as spending', out.get('side') is True and out.get('water') is True)

    # ── X6 ──────────────────────────────────────────────────────────────────────────────────────────────────────
    with db_session() as s:
        other = s.query(Category).filter_by(name='Other').first()
        last_corr = (s.query(TransactionCorrection.id).order_by(TransactionCorrection.id.desc()).first() or [0])[0]
        before = {x[0] for x in bi.refile_untouched_other(s)['rows']}   # other sections' lines: put back after
        mk_ = lambda d, typ, amt: Transaction(date=date(2025, 4, 1), description=d, merchant='', amount=amt, type=typ,
                                             category_id=other.id, account_id=made_a[0], created_at=datetime(2025, 4, 1))
        pay1, pay2 = mk_('S309Z GLOBEX PAYROLL', 'credit', 3000.0), mk_('S309Z GLOBEX PAYROLL', 'credit', 3000.0)
        charge = mk_('S309Z PAYROLL SERVICE FEE', 'debit', 45.0)          # a charge never goes to an income leaf
        mine = mk_('S309Z INITECH PAYROLL', 'credit', 500.0)              # the person files it Other by hand below
        ruled = mk_('S309Z HOOLI PAYROLL', 'credit', 700.0)               # the person's own import rule files it
        stream = mk_('S309Z NETFLIX.COM', 'debit', 15.49)
        s.add_all([pay1, pay2, charge, mine, ruled, stream])
        s.commit()
        ids = [pay1.id, pay2.id, charge.id, mine.id, ruled.id, stream.id]
        made_t += ids
        dental = s.query(Category).filter_by(name='Dental').first()
        mine.category_id = dental.id
        s.commit()
        mine.category_id = other.id
        s.commit()
        rule_row = s.query(AppSetting).filter_by(key='import_rules_json').first()
        rules_before = rule_row.value if rule_row else None
        rules = json.loads(rules_before or '[]') + [{'type': 'contains', 'value': 's309z hooli', 'category': 'Side Income'}]
        if rule_row:
            rule_row.value = json.dumps(rules)
        else:
            s.add(AppSetting(key='import_rules_json', value=json.dumps(rules)))
        s.commit()

        r = bi.refile_untouched_other(s)
        got = {x[0]: x for x in r['rows'] if x[0] in ids}
        check(f"s309 X6 lists the paychecks and the streaming charge left in Other, with old and new category ({got})",
              set(got) == {pay1.id, pay2.id, stream.id} and got[pay1.id][1:] == ('Other', 'Paycheck / Salary', 3000.0)
              and got[stream.id][2] == bi.auto_category('S309Z NETFLIX.COM'))
        check('s309 X6 never a hand-filed line, one the person\'s import rule files, or a charge to an income leaf',
              mine.id not in got and ruled.id not in got and charge.id not in got and r['mine'] >= 1 and r['ruled'] >= 1)
        check('s309 X6 without apply nothing moves', r['moved'] == 0 and s.get(Transaction, pay1.id).category_id == other.id)

    code = c.post('/api/categories/refile', headers=HJ, data=json.dumps({})).status_code
    pv = (c.post('/api/categories/refile', headers=HJ, data=json.dumps({})).get_json() or {}).get('data') or {}
    grp = {g['category']: g for g in pv.get('groups') or []}
    check(f"s309 X6 the Tidy route counts and groups them by new category, with totals ({code}, {list(grp)})",
          code == 200 and 'Paycheck / Salary' in grp and grp['Paycheck / Salary']['total'] >= 6000 and pv.get('moved') == 0)
    ap = (c.post('/api/categories/refile', headers=HJ,
                 data=json.dumps({'apply': True, 'categories': ['Paycheck / Salary']})).get_json() or {}).get('data') or {}
    with db_session() as s:
        cat = lambda i: s.get(Transaction, i).category.name
        via = {v for (v,) in s.query(TransactionCorrection.via).filter(
            TransactionCorrection.transaction_id.in_([pay1.id, pay2.id]), TransactionCorrection.id > last_corr,
            TransactionCorrection.field == 'category').all()}
        check(f"s309 X6 apply moves only the chosen group, tagged as the rules' change ({ap.get('moved')}, {via})",
              cat(pay1.id) == cat(pay2.id) == 'Paycheck / Salary' and cat(stream.id) == 'Other'
              and cat(mine.id) == 'Other' and via == {bi.REFILE_VIA})
        again = bi.refile_untouched_other(s, apply=True, only={bi.auto_category('S309Z NETFLIX.COM')})
        check(f"s309 X6 the function's apply moves and returns the same list ({again['moved']})",
              again['moved'] == len(again['rows']) and cat(stream.id) != 'Other')
        s.rollback()

        # put back what this section moved of other sections' lines, and its own settings
        moved_back = [t for t in s.query(Transaction).filter(Transaction.id.in_(list(before))).all()
                      if t.category_id != other.id]
        for t in moved_back:
            t.category_id = other.id
        rule_row = s.query(AppSetting).filter_by(key='import_rules_json').first()
        if rules_before is None:
            s.delete(rule_row)
        else:
            rule_row.value = rules_before
        s.commit()
        s.query(TransactionCorrection).filter(TransactionCorrection.id > last_corr, TransactionCorrection.transaction_id.in_(
            [t.id for t in moved_back] + made_t)).delete(synchronize_session=False)
        s.query(Transaction).filter(Transaction.id.in_(made_t)).delete(synchronize_session=False)
        s.query(Account).filter(Account.id.in_(made_a)).delete(synchronize_session=False)
        s.commit()

    fn = _fn(app, 'refileOlderLines')
    check('s309 X6 the page lists the groups with totals in a confirm and applies only inside it (from Tidy)',
          bool(fn) and fn.find('confirmAction(') < fn.find('apply: true') and 'fmt(gr.total)' in fn
          and 'onclick="refileOlderLines()"' in app)
