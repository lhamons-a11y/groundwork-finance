"""The watcher's first hunt findings, fixed (2026-11-21; Rob: "fix those issues now").

    W1  17dd2250bd17 - a file with dates in words ("Nov 21, 2026", "21-Nov-2026") is read, not skipped whole
    W2  f944787ec9ae - a card file with plain Date,Description,Amount headers and its purchases positive is read with
        purchases as charges and payments as credits, and says so; a checking file (mostly money out) and a savings
        file (deposits, interest, transfers in) are read as before, with no such warning
    W3  c360f6c06fcb - the watcher reads a script's result from its last JSON line, so a warning printed after a clean
        run is not "did not finish", while a run with no result line still is; security.py no longer calls utcnow()
"""
import sys
from pathlib import Path


def run(ctx):
    check = ctx.check
    base = Path(ctx.BASE)
    sys.path.insert(0, str(base))
    from bank_importer import detect_and_parse

    worded = 'Date,Description,Amount\n' + ''.join(f'"Nov {d:02d}, 2026",KROGER #{d},-{20 + d}.15\n' for d in range(1, 8))
    dashed = 'Date,Description,Amount\n' + ''.join(f'{d:02d}-Nov-2026,SHELL OIL {d},-{30 + d}.00\n' for d in range(1, 6))
    r1, _, w1 = detect_and_parse(worded, 'worded.csv')
    r2, _, _ = detect_and_parse(dashed, 'dashed.csv')
    check(f's328 W1 dates written in words are read ({len(r1)}/7, {len(r2)}/5; warnings {w1})',
          len(r1) == 7 and len(r2) == 5 and r1[0]['date'] == '2026-11-01' and r2[-1]['date'] == '2026-11-05'
          and all(r['type'] == 'debit' for r in r1 + r2) and not w1)

    card = 'Date,Description,Amount\n' + '\n'.join([
        '2026-01-02,KROGER #512,54.20', '2026-01-03,SHELL OIL 5741,41.00', '2026-01-04,STARBUCKS STORE 1234,6.45',
        '2026-01-05,TARGET 00012,88.10', '2026-01-06,CHIPOTLE 1890,13.75', '2026-01-08,WALGREENS #77,9.99',
        '2026-01-09,NETFLIX.COM,15.49', '2026-01-10,AMAZON MKTPLACE,23.00', '2026-01-12,PAYMENT THANK YOU,-200.00',
        '2026-01-14,COSTCO WHSE,140.33']) + '\n'
    rc, _, wc = detect_and_parse(card, 'card.csv')
    pay = next((r for r in rc if 'PAYMENT' in r['description']), {})
    check(f"s328 W2 a card file with purchases positive reads them as charges and says so "
          f"({sum(r['type'] == 'debit' for r in rc)}/9 charges, payment {pay.get('type')}, warned {bool(wc)})",
          sum(r['type'] == 'debit' for r in rc) == 9 and pay.get('type') == 'credit'
          and any('purchases as positive amounts' in w for w in wc))

    checking = 'Date,Description,Amount\n' + '\n'.join([
        '2026-01-02,KROGER #512,-54.20', '2026-01-03,SHELL OIL 5741,-41.00', '2026-01-04,PAYROLL ACME CORP,2100.00',
        '2026-01-05,TARGET 00012,-88.10', '2026-01-06,CHIPOTLE 1890,-13.75', '2026-01-08,CAPITAL ONE PAYMENT,-300.00',
        '2026-01-15,PAYROLL ACME CORP,2100.00']) + '\n'
    savings = 'Date,Description,Amount\n' + '\n'.join([
        '2026-01-01,INTEREST PAID,1.20', '2026-02-01,INTEREST PAID,1.22', '2026-01-05,TRANSFER FROM CHECKING,500.00',
        '2026-02-05,TRANSFER FROM CHECKING,500.00', '2026-03-01,INTEREST PAID,1.30',
        '2026-03-05,TRANSFER FROM CHECKING,500.00']) + '\n'
    rk, _, wk = detect_and_parse(checking, 'checking.csv')
    rs, _, ws = detect_and_parse(savings, 'savings.csv')
    check('s328 W2 a checking file and a savings file are read as before, with no card warning',
          [r['type'] for r in rk] == ['debit', 'debit', 'credit', 'debit', 'debit', 'debit', 'credit']
          and all(r['type'] == 'credit' for r in rs) and not wk and not ws)

    # W2 again (watcher 2026-11-23): local shops the words don't know, behind a card terminal's prefix
    local = 'Date,Description,Amount\n' + '\n'.join([
        "2026-01-02,TST* PIERRE'S PIZZA,24.20", '2026-01-03,SQ *CITY COFFEE,5.75', '2026-01-04,POS DEBIT VALLEY GAS OR,38.10',
        '2026-01-05,TST* LAKE VIEW TACO,14.60', '2026-01-06,SQ *HILLTOP PRODUCE,22.45', '2026-01-08,PAYPAL *HILLSIDE BISTRO,41.00',
        '2026-01-09,POS DEBIT FOREST SUPPLY,63.12', '2026-01-10,TST* SUNSET SUPER,57.80', '2026-01-12,KROGER #512,54.20']) + '\n'
    rl, _, wl = detect_and_parse(local, 'local.csv')
    check(f"s328 W2 a card file of local shops behind TST*/SQ */POS DEBIT reads them as charges and says so "
          f"({sum(r['type'] == 'debit' for r in rl)}/9 charges, warned {bool(wl)})",
          sum(r['type'] == 'debit' for r in rl) == 9 and any('purchases as positive amounts' in w for w in wl))

    # W2 a third shape (2026-11-23, after the finding came back): local shops with NO terminal prefix and names the
    # words don't know - nearly every line 'Other' - must still be read as a card file
    plain = 'Date,Description,Amount\n' + '\n'.join([
        "2026-01-02,PIERRE'S PIZZA,24.20", '2026-01-03,CITY ROASTERS,5.75', '2026-01-04,VALLEY FUEL STOP,38.10',
        '2026-01-05,LAKE VIEW TACO,14.60', '2026-01-06,HILLTOP PRODUCE,22.45', '2026-01-08,HILLSIDE BISTRO,41.00',
        '2026-01-09,FOREST SUPPLY CO,63.12', '2026-01-10,SUNSET SUPER,57.80', '2026-01-12,PAYMENT - THANK YOU,-120.00',
        '2026-01-14,TARGET T-1123 RETURN,-12.00']) + '\n'
    rp, _, wp = detect_and_parse(plain, 'plain.csv')
    check(f"s328 W2 a card file of unknown local shops with no terminal prefix reads them as charges and says so "
          f"({sum(r['type'] == 'debit' for r in rp)}/8 charges, warned {bool(wp)})",
          sum(r['type'] == 'debit' for r in rp) == 8 and any('purchases as positive amounts' in w for w in wp))
    # ...while a bank account that is mostly money in, under names the words don't know, is left as it is
    deposits = 'Date,Description,Amount\n' + '\n'.join([
        '2026-01-02,MOBILE DEPOSIT REF 4471,250.00', '2026-01-03,ZELLE FROM J SMITH,60.00',
        '2026-01-05,STRIPE PAYOUT ACME LLC,812.40', '2026-01-09,ONLINE TRANSFER FROM 9921,400.00',
        '2026-01-10,ACH CREDIT GUSTO,1450.00', '2026-01-12,CORNER MARKET,-31.20', '2026-01-15,DEPOSIT,95.00']) + '\n'
    rd, _, wd = detect_and_parse(deposits, 'deposits.csv')
    check('s328 W2 a bank file mostly of deposits under unknown names is read as it is, with no card warning',
          [r['type'] for r in rd].count('credit') == 6 and not wd)

    sys.path.insert(0, str(base / 'scripts' / 'watch'))
    import runner
    got = []
    saved = (runner.record, runner.log, runner.sh)
    try:
        runner.record = lambda scope, items, commit, src, resolve=True: got.append([c for c, _ in items])
        runner.log = lambda m: None
        for out in ('{"findings": [], "views_opened": 14}\n/x/security.py:269: DeprecationWarning: deprecated\n'
                    '  days = (exp - now).days\n', 'Traceback (most recent call last):\n  boom\n'):
            runner.sh = lambda *a, _o=out, **k: (0, _o)
            runner.run_script('security.py', [], 'security', 'abc1234')
    finally:
        runner.record, runner.log, runner.sh = saved
    sec = (base / 'scripts' / 'watch' / 'security.py').read_text('utf-8')
    check(f's328 W3 a warning after a clean run is not "did not finish", a run with no result still is ({got})',
          got == [[], ['security did not finish']] and 'datetime.utcnow()' not in sec)
