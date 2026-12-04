"""QA 2026-11-11, group C: bills, "Can I pay this?", and the never-press-a-payment guard (item 68 B9 / item 65 TM1).

    C1  the guard reads a pay word anywhere in a control's name, normalized (NFKC, invisible characters, lookalike
        letters, "PayNow", dashes): "Pay Now →", "Confirm & Pay", "Submit my payment", a Cyrillic "Pаy" are never saved
        and never pressed, while "Bill Pay", "Payments", "Payment history", "Continue", "Submit" stay pressable; the
        page script tests every name a control has (aria-label="Continue" on "Pay $142.37" is refused); a generic
        Submit/Continue is refused on a page holding an amount box; a sign-in on a payment form is never filled or
        submitted and stops the run as would_pay; Python and the page share one PAY_RULES
    C2  after a re-read, the month figure follows the newest reading's own "use for this month", not an older one
    C3  a credit ("-$12.40", "$12.40 CR", "($12.40)") is not read as an amount due; the page read keeps its sign
    C4  "Can I pay this?" counts bills due the same day and unpaid overdue ones from the same account
    C5  "Take me to pay this" uses the same rule (no empty list of earlier bills)
    C6  "paid?" needs the payee as well as the amount, a date in this bill's own cycle, and one payment pays one bill
    C7  a running balance of exactly $0.00 counts as the lowest balance after a payment
    C8  the calendar lists a bill read twice once (the newest reading)
    C9  a bill already seen paid is not taken off the balance again
    C10 a weekly charge's monthly cost is divided by the days it covers ($122 a week is about $529 a month)
    C11 "12/05", "05-Dec-2026", "5 December 2026", "December 5th, 2026" are read; "Sep 1" read in November is this
        September's (past due), not next year's
"""
import json
import subprocess
from datetime import date, datetime, timedelta

PAYS = ['Pay', 'Pay now', 'Pay bill', 'Make a payment', 'Submit payment', 'Send', 'Transfer funds', 'Pay $142.37',
        'Pay Now →', 'Pay now ›', 'Make a Payment ›', 'Pay my bill', 'Pay bill now', 'Make a one-time payment', 'Pay AEP',
        'Pay in full', 'Review and pay', 'Confirm & Pay', 'Pay & Submit', 'Submit my payment', 'Schedule a payment',
        'Confirm and pay $142.37', 'Pay now - $142.37', 'Make Payment ✓', 'Yes, pay', 'Pay-Now', 'PayNow', 'Pay_Now',
        'Pay bill (opens)', 'Pаy Now', 'Ｐａｙ', 'Pay​Now', 'Pa​y', 'Authorize', 'Confirm $142.37',
        'Set up AutoPay']
NAV = ['Bill Pay', 'Payments', 'Pay bills menu', 'AEP Ohio', 'Submit', 'Continue', 'Payment history', 'Transfers',
       'Download', 'Spreadsheet (CSV)', 'Accepted payments', 'View bill', 'Log In', 'Sign In', 'Next', 'Send code',
       'Close', 'Last 30 days']


def _node(js):
    try:
        return json.loads(subprocess.run(['node', '-e', js], capture_output=True, text=True, timeout=30).stdout or '{}')
    except Exception as e:     # noqa: BLE001
        return {'error': str(e)}


def run(ctx):
    check, c, HJ = ctx.check, ctx.c, ctx.HJ
    import bank_agent_window as baw
    import server
    from core import bill_check as bc, upcoming
    from core.database import Account, BillReading, BudgetItem, Transaction, db_session
    from smoke_sections import s174_bank_fetch as s174

    # ── C1: never saved ──
    missed = [t for t in PAYS if baw.clean_step({'k': 'click', 'text': t}) is not None]
    dropped = [t for t in NAV if baw.clean_step({'k': 'click', 'text': t}) is None]
    check(f's297 C1 every payment button name is refused as a step, navigation is kept (kept: {missed}; dropped: {dropped})',
          not missed and not dropped)

    # ── C1: never pressed - the page script's own guard, in Node ──
    ds = baw.DO_SCRIPT
    fns = ds[ds.index('  function nameOf(el)'):ds.index('  function same(')] + ds[ds.index('  function paysMoney(el)'):ds.index('  function press(el)')]
    js = fns + """
var el = function (t, a) { a = a || {}; return {innerText: t, textContent: t, tagName: 'BUTTON', type: 'button',
  getAttribute: function (k) { return a[k] == null ? null : a[k]; }}; };
var res = {pays: %s.filter(function (t) { return !paysMoney(el(t)); }), nav: %s.filter(function (t) { return paysMoney(el(t)); })};
res.names = [paysMoney(el('Pay $142.37', {'aria-label': 'Continue'})), paysMoney(el('Pay $142.37', {'aria-label': 'Submit'})),
             paysMoney(el('Continue', {'aria-label': 'Pay $142.37'})), paysMoney(el('Pay', {title: 'Next'})),
             paysMoney(el('', {value: 'Pay'}))];
res.plainPage = paysMoney(el('Continue'));
var box = {type: 'text', name: 'paymentAmount', id: '', value: '', getBoundingClientRect: function () { return {width: 80, height: 20}; },
           getAttribute: function () { return null; }, closest: function () { return null; }};
globalThis.window = {}; globalThis.document = {querySelectorAll: function () { return [box]; }, querySelector: function () { return null; },
                                               body: {innerText: ''}};
res.amountPage = [paysMoney(el('Continue')), paysMoney(el('Submit')), paysMoney(el('Download'))];
box.name = 'search'; globalThis.document.body.innerText = 'Amount due $142.37';
res.dollarPage = [paysMoney(el('Confirm')), (window.__gwPayRun = true, paysMoney(el('Confirm')))];
console.log(JSON.stringify(res));
""" % (json.dumps(PAYS), json.dumps(NAV))
    out = _node(js)
    check(f's297 C1 the page script refuses every payment button and presses navigation (missed: {out.get("pays")}; blocked: {out.get("nav")})',
          out.get('pays') == [] and out.get('nav') == [])
    check(f's297 C1 the page script tests every name a control has - aria-label, title, value and its visible text ({out.get("names")})',
          out.get('names') == [True] * 5)
    check(f's297 C1 a generic Continue/Submit is refused on a page holding an amount box, pressed elsewhere; on a run to bill pay a '
          f'dollar figure is enough ({out.get("plainPage")}, {out.get("amountPage")}, {out.get("dollarPage")})',
          out.get('plainPage') is False and out.get('amountPage') == [True, True, False] and out.get('dollarPage') == [False, True])
    check('s297 C1 Python and the page script use one set of rules (PAY_RULES put into the script)',
          '__GW_PAY_RULES__' not in ds and json.dumps(baw.PAY_RULES['pay']) in ds and json.dumps(baw.PAY_RULES['nav']) in ds)
    sf = ds[ds.index('  function submitFor(field)'):ds.index('  function botCheck()')]
    check('s297 C1 a sign-in on a payment form is never filled or submitted - no button, no requestSubmit, no Enter',
          sf.index('if (payPage()) return false;') < sf.index('form.requestSubmit()') and sf.index('if (payPage()) return false;') < sf.index("'Enter'")
          and ds.count("if (payPage()) return 'would_pay';") == 2 and ds.count("submitFor(p) === false ? 'would_pay' : 'ok'") == 1
          and ds.count("submitFor(ub) === false ? 'would_pay' : 'ok'") == 1)
    page, clock, lines = s174._Page(['login:sign_in', 'would_pay']), s174._Clock(), []
    page.get_current_url = lambda: 'https://www.superiorcu.com/'
    r = baw.Driver(page, [{'k': 'click', 'text': 'Bill Pay'}], ('u', 'p'), lines.append, now=clock.now, sleep=clock.sleep,
                   home='https://www.superiorcu.com/', pay_run=True).run()
    check(f's297 C1 a run whose sign-in lands on a payment form stops there as would_pay ({r})',
          r == 'would_pay' and baw.parse_fetch_line(lines[-1]) == {'s': 'stopped', 'i': 0, 'why': 'would_pay'}
          and 'window.__gwPayRun = true;' in page.sent[0])

    # ── C3 / C11: parsers and the page read ──
    check('s297 C3 a credit is not an amount due: "-$12.40", "$-12.40", "($12.40)", "$12.40 CR", "Credit balance $12.40" read as nothing',
          all(baw.parse_amount(t) is None for t in ('-$12.40', '$-12.40', '($12.40)', '$12.40 CR', 'Credit balance $12.40'))
          and baw.parse_amount('$1,234.56') == 1234.56 and baw.parse_amount('Amount Due: $0.00') == 0.0)
    i = ds.index("var re = step.what === 'amount' ? ")
    amt_re = ds[i:].split('? ', 1)[1].split('\n')[0].strip()
    due_re = ds[i:].split('\n')[1].split(': ', 1)[1].rstrip(';')
    got = _node('var a = %s; var d = %s; console.log(JSON.stringify({a: %s.map(function (t) { var m = t.match(a); return m && m[0]; }),'
                ' d: %s.map(function (t) { var m = t.match(d); return m && m[0]; })}));'
                % (amt_re, due_re, json.dumps(['Amount due -$12.40', '$12.40 CR', '($12.40)', 'Amount due $142.37']),
                   json.dumps(['Due 12/05', '05-Dec-2026', '5 December 2026', 'December 5th, 2026'])))
    check(f's297 C3 the page read keeps a credit\'s sign so Groundwork can refuse it ({got.get("a")})',
          [baw.parse_amount(t) for t in (got.get('a') or [])] == [None, None, None, 142.37])
    nov = date(2026, 11, 11)
    check(f's297 C11 the page reads "12/05", "05-Dec-2026", "5 December 2026", "December 5th, 2026" and each is Dec 5 ({got.get("d")})',
          [baw.parse_due(t, nov) for t in (got.get('d') or [])] == [date(2026, 12, 5)] * 4)
    check('s297 C11 "Sep 1" read Nov 11 is this September (past due); "Jan 5" read Dec 20 is next January; "Feb 30" is nothing',
          baw.parse_due('Sep 1', nov) == date(2026, 9, 1) and baw.parse_due('Jan 5', date(2026, 12, 20)) == date(2027, 1, 5)
          and baw.parse_due('Nov 1', nov) == date(2026, 11, 1) and baw.parse_due('Feb 30', nov) is None
          and baw.parse_due('13/05', nov) is None)

    # ── C6 / C7 / C9: the engine ──
    due = date(2026, 11, 24)
    read = datetime(2026, 11, 11, 9)
    amazon = [{'id': 1, 'date': date(2026, 11, 5), 'amount': 48.20, 'type': 'debit', 'description': 'AMAZON MKTPLACE', 'running_balance': 2500.0}]
    late = [{'id': 5, 'date': date(2026, 10, 30), 'amount': 48.20, 'type': 'debit', 'description': 'CITY WATER', 'running_balance': 1}]
    one = [{'id': 4, 'date': date(2026, 11, 20), 'amount': 50.0, 'type': 'debit', 'description': 'CITY TRASH SEWER PMT', 'running_balance': 900.0}]
    first = bc.paid_match(50, due, 'Trash', one, read_at=read)
    check('s297 C6 "paid?" needs the payee: an unrelated $48.20 is asked about, never called the water bill\'s payment',
          bc.paid_match(48.20, due, 'Water', amazon, read_at=datetime(2026, 11, 3))['state'] == 'near')
    check('s297 C6 last month\'s late payment (Oct 30) does not pay the bill read Nov 11, due Nov 24',
          bc.paid_match(48.20, due, 'Water', late, read_at=read)['state'] != 'paid')
    check('s297 C6 one $50 payment pays one bill: the second $50 bill does not reuse it',
          first['state'] == 'paid' and bc.paid_match(50, due, 'Sewer', one, read_at=read, taken={first['txn']['id']})['state'] != 'paid')
    zero = [{'id': 2, 'date': date(2026, 11, 22), 'amount': 131.25, 'type': 'debit', 'description': 'ELECTRIC CO', 'running_balance': 0.0},
            {'id': 3, 'date': date(2026, 11, 23), 'amount': 10.0, 'type': 'credit', 'description': 'REFUND', 'running_balance': 10.0}]
    check('s297 C7 a balance of exactly $0.00 is the lowest after the payment, not skipped',
          bc.paid_match(131.25, due, 'Electric', zero, read_at=read)['lowest'] == (0.0, date(2026, 11, 22)))
    now = datetime(2026, 11, 11, 12)
    pc = bc.pay_check(2000.0, None, now, 1500, 84.99, [], now, paid=True)
    check('s297 C9 a bill already seen paid is not taken off the balance a second time',
          pc['after'] == 2000.0 and any('already paid' in w for w in pc['working']))

    # ── C2 / C4 / C8: through the app ──
    today = date.today()
    with db_session() as s:
        a = Account(name='s297 Checking', type='checking', is_active=True)
        s.add(a)
        s.flush()
        aid = a.id
        s.add(Transaction(date=today - timedelta(days=1), description='PAYROLL', merchant='ACME', amount=2300, type='credit',
                          account_id=aid, running_balance=2150.00))
        ids = {}
        for n, amt, d in (('s297 Electric', 131.25, today + timedelta(days=13)), ('s297 Water', 48.20, today + timedelta(days=13)),
                          ('s297 Trash', 30.00, today - timedelta(days=3))):
            b = BudgetItem(name=n, category=n, amount=amt, type='expense', is_active=True)
            s.add(b)
            s.flush()
            ids[n] = b.id
            s.add(BillReading(budget_item_id=b.id, amount=amt, due_date=d, read_at=datetime.now(), source_host='x.example'))
        g = BudgetItem(name='s297 Gas', category='s297 Gas', amount=60.0, type='expense', is_active=True)
        s.add(g)
        s.flush()
        gid = g.id
        s.add(BillReading(budget_item_id=gid, amount=64.00, due_date=today, read_at=datetime.now(), source_host='gas.example', use_for_month=True))
        s.flush()
        s.add(BillReading(budget_item_id=gid, amount=66.50, due_date=today, read_at=datetime.now(), source_host='gas.example', use_for_month=False))
        s.commit()
        server.log_historian_event(s, 'import_committed', context={'account_id': aid, 'file_name': 's297.csv'})
        s.commit()
        ma = server.budget_month_amounts(s)[gid]
        ups = [(e['date'], e['amount']) for e in upcoming.entries(s, today, today + timedelta(days=5))
               if e['kind'] == 'bill' and e['title'] == 's297 Gas']
    check(f's297 C2 after a re-read, the older ticked reading is not used: the month is the plan ({ma["month_amount"]}, {ma["month_source"]})',
          ma['month_amount'] == 60.0 and ma['month_source'] != 'bill')
    check(f's297 C8 a bill read twice is on the calendar once, at the newest reading ({ups})', ups == [(today.isoformat(), 66.5)])
    c.post('/api/settings/bank-agent/buffer', headers=HJ, data=json.dumps({'account_id': aid, 'amount': 2000}))
    for i in ids.values():
        c.post('/api/settings/bank-agent/bill-from', headers=HJ, data=json.dumps({'id': i, 'account_id': aid}))
    bills = {b['name']: b for b in c.get('/api/settings/bank-agent/bill-checks', headers=HJ).get_json()['data']['bills']}
    w = bills['s297 Water']['check']
    check(f's297 C4 "Can I pay this?" counts the bill due the same day and the unpaid overdue one: $1,940.55, below the floor ({w["after"]})',
          w['state'] == 'below' and w['after'] == 1940.55 and 'minus s297 Electric $131.25 (due the same day)' in w['working']
          and 'minus s297 Trash $30.00 (overdue)' in w['working'])
    src = ctx.server_src
    po = src[src.index('def bank_agent_pay_open():'):src.index('def bank_agent_pay_open():') + 4000]
    check('s297 C5 "Take me to pay this" checks with the same bills-first rule as the Budget card',
          '_bills_first(items, acct_of, seen, bid)' in po and "else []" in po and ", [], datetime.now())" not in po)

    # ── C10: a weekly charge's monthly cost ──
    with db_session() as s:
        k = Account(name='s297 Grocery card', type='checking', is_active=True)
        s.add(k)
        s.flush()
        for n in range(26):
            s.add(Transaction(date=today - timedelta(days=7 * n), description='S297 FRESHMART #9', merchant='S297 FRESHMART',
                              amount=122.0, type='debit', account_id=k.id))
        s.commit()
        got = [x for x in server.trim_candidates(s, limit=500) if 'FRESHMART' in str(x.get('payee') or x.get('name') or '').upper()]
    m = got[0]['monthly'] if got else None
    check(f's297 C10 $122 every week is about $529 a month, not divided by the calendar months the window cuts into ({m})',
          m is not None and 520 <= m <= 540)
