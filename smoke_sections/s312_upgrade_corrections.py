"""The one-time upgrade corrections (QA 2026-11-13 group W, core/upgrade_corrections.py).

Rob's ruling (2026-11-13): the fixes run a database-wide recalculation once, so figures earlier versions got wrong are
put right - never a figure the person typed. A 2.0.1-shaped database (tests/schema/20261105-trip-planner.sql) is
built with the known bad values, in its own process and data folder, and booted through server.create_app() - the
real upgrade path: migration, the before-upgrade backup, then the corrections.

    C1  the start-up snapshot that counted the 401(k) and IRA twice loses them once ($50,000) when both typed figures
        are unchanged since; the card account not on the Debt page is added at its bank balance that day (item 3)
    C2  a manual snapshot gets only item 3's part, from rows imported by then (rows imported later are not used)
    C3  a start-up snapshot whose typed 401(k) / IRA changed since is not changed: its note says "May be off"
    C4  the goal-pace entry of a corrected snapshot is recomputed (actual, variance); the one of a marked snapshot is
        superseded, and get_net_worth_milestone_confidence skips it
    C5  an OFX card's debt stored at the raw negative balance (B1) becomes the amount owed, its history month too
    C6  a typed debt whose account has no running balance is not changed: it is listed to confirm, with its first
        import's lines
    C7  an older importer's paycheck (and restaurant charge) in Other is filed by today's rules (X6); one the person
        filed by hand stays
    C8  an investment total stored as 6627.500000000001 is 6627.5 (Y4)
    C9  typed figures untouched: home value, the 401(k) / IRA, an unlinked debt's balance
    C10 every change is ONE bug_correction historian entry with step/table/row/field/old/new/reason; the summary route
        groups them; a backup was written before; dismiss is kept
    C11 idempotent: a second boot changes nothing; run again with the marker cleared, nothing is corrected twice
    C12 Undo all puts back every old value exactly and records it; a second undo does nothing
    C13 when no backup can be written, nothing is corrected and the run is left for the next start
    C14 a fresh database starts corrected (nothing to do, nothing shown)
    C15 the page: the once-only notice, its log, Settings' Undo all
"""
import json
import os
import subprocess
import sys
import tempfile

SCENARIO = r"""
import json, os, sqlite3, sys
sys.path.insert(0, os.getcwd())
mode = sys.argv[2]
from core import database as d
sql = open(sys.argv[1], encoding='utf-8').read()
con = sqlite3.connect(str(d.DB_PATH))
con.executescript(sql)
X = con.execute
X("INSERT INTO app_settings (key, value, updated_at) VALUES ('schema_version', '20261105-trip-planner', '2026-11-05 10:00:00')")
for k, v, at in (('clock_local_v109', '1', '2026-08-01 09:00:00'), ('retirement_401k', '40000', '2026-11-01 12:00:00'),
                 ('retirement_ira', '10000', '2026-11-01 12:00:00'), ('investments_balance', '75000', '2026-11-01 12:00:00'),
                 ('home_value', '300000', '2026-10-01 12:00:00'), ('corrections_kept_since', '2026-10-20T00:00:00', '2026-10-20 00:00:00'),
                 ('nw_goals_json', json.dumps([{'id': 'g1', 'name': 'Half million', 'amount': 500000, 'date': '2030-01',
                                                 'startAmount': 100000, 'startDate': '2026-01'}]), '2026-01-05 10:00:00')):
    X("INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)", (k, v, at))
X("INSERT INTO categories (id, name, type, color, is_system, sort_order) VALUES (900, 'Other', 'expense', '#6b7280', 1, 99)")
acc = lambda i, n, t, at: X("INSERT INTO accounts (id, name, type, institution, currency, balance, sort_order, is_active, created_at) "
                            "VALUES (?, ?, ?, '', 'USD', 0, 0, 1, ?)", (i, n, t, at))
acc(1, 'Joint Checking', 'checking', '2026-01-01 00:00:00')
acc(2, 'Store Card', 'credit', '2026-10-01 00:00:00')        # not on the Debt page (item 3)
acc(3, 'Visa', 'credit', '2026-11-01 00:00:00')              # linked to an OFX debt (B1)
acc(4, 'Chase', 'credit', '2026-10-01 00:00:00')             # linked, no running balance
def txn(i, a, dt, desc, amt, typ, rb, created, cat=None, src='csv', batch=None):
    X("INSERT INTO transactions (id, date, description, amount, type, category_id, account_id, cleared, created_at, "
      "running_balance, source, import_batch, merchant, memo, import_id, mcc, card_last4, check_number, pending) "
      "VALUES (?,?,?,?,?,?,?,1,?,?,?,?,'','','','','','',0)", (i, dt, desc, amt, typ, cat, a, created, rb, src, batch))
# Store Card: two rows imported Oct 1 (balance 450.00 on Oct 10), two more imported Nov 5 (1,200.00 on Nov 4)
txn(1, 2, '2026-10-05', 'STORE PURCHASE', 200.0, 'debit', -200.0, '2026-10-01 10:00:00', 900, 'ofx', 'sb1')
txn(2, 2, '2026-10-10', 'STORE PURCHASE', 250.0, 'debit', -450.0, '2026-10-01 10:00:00', 900, 'ofx', 'sb1')
txn(3, 2, '2026-10-28', 'STORE PURCHASE', 350.0, 'debit', -800.0, '2026-11-05 10:00:00', 900, 'ofx', 'sb2')
txn(4, 2, '2026-11-04', 'STORE PURCHASE', 400.0, 'debit', -1200.0, '2026-11-05 10:00:00', 900, 'ofx', 'sb2')
# Visa (OFX): the debt and its history month hold the raw -838.33
txn(5, 3, '2026-11-01', 'GROCER', 100.0, 'debit', -738.33, '2026-11-07 10:00:00', 900, 'ofx', 'vb1')
txn(6, 3, '2026-11-06', 'GROCER', 100.0, 'debit', -838.33, '2026-11-07 10:00:00', 900, 'ofx', 'vb1')
# Chase: no running balance; the first import after the debt was typed added 1,237.25 to it
txn(7, 4, '2026-09-20', 'RESTAURANT', 1237.25, 'debit', None, '2026-10-02 10:00:00', 900, 'csv', 'cb1')
# Paychecks left in Other by the 2.0.1 importer; the second was filed there by the person (a kept correction)
txn(8, 1, '2026-10-15', 'NORTHWIND LLC PAYROLL PPD', 4200.0, 'credit', None, '2026-10-21 10:00:00', 900)
txn(9, 1, '2026-10-31', 'NORTHWIND LLC PAYROLL PPD', 4200.0, 'credit', None, '2026-10-21 10:00:00', 900)
X("INSERT INTO transaction_corrections (transaction_id, field, before, after, corrected_at, via) VALUES "
  "(9, 'category', 'Paycheck / Salary', 'Other', '2026-10-22 10:00:00', 'PATCH /api/transactions/9')")
debt = lambda i, n, cur, link, at: X("INSERT INTO debt_accounts (id, name, begin_balance, current_balance, interest_rate, minimum_payment, "
                                     "is_active, sort_order, created_at, linked_account_id, debt_type) VALUES (?, ?, 0, ?, 20, 35, 1, 0, ?, ?, 'credit')",
                                     (i, n, cur, at, link))
debt(1, 'Visa', -838.33, 3, '2026-11-01 00:00:00')
debt(2, 'Chase', 2474.50, 4, '2026-10-01 09:00:00')
debt(3, 'Student loan', 5000.0, None, '2026-01-01 00:00:00')
X("INSERT INTO debt_balance_history (debt_id, month, balance, payment, min_payment, apr, statement_period_end, saved_at) "
  "VALUES (1, '2026-11', -838.33, 0, 35, 20, '2026-11-06', '2026-11-07 10:00:01')")
X("INSERT INTO investment_transactions (id, account_id, date, ticker, type, shares, price_per_share, total_amount, fees, note, import_source, created_at) "
  "VALUES (1, NULL, '2024-08-20', 'VTI', 'sell', 25, 265.1, 6627.500000000001, 0, '', 'manual', '2026-11-02 10:00:00')")
hist = lambda cat, at, exp=None, act=None, cx=None: X(
    "INSERT INTO historian_entries (event_category, expected_value, actual_value, variance_amount, variance_pct, context_json, created_at) "
    "VALUES (?,?,?,?,?,?,?)", (cat, exp, act, None if exp is None else round(act - exp, 2),
                                None if exp is None else round((act - exp) / exp * 100, 1), cx, at))
# A (Nov): taken at start-up - 401(k)+IRA twice, Store Card (1,200.00 on Nov 4, imported Nov 5) left out
hist('session_start', '2026-11-08 09:00:00')
X("INSERT INTO net_worth_snapshots (id, snapshot_date, net_worth, assets, liabilities, notes, created_at) VALUES "
  "(1, '2026-11', 412000.0, 425000.0, 13000.0, '', '2026-11-08 09:00:05')")
hist('net_worth_milestone_variance', '2026-11-08 09:00:05', 214814.81, 412000.0, json.dumps({'milestone_id': 'g1', 'milestone_name': 'Half million'}))
# B (Oct): saved by hand - Store Card's 450.00 on Oct 15 (imported Oct 1) left out
X("INSERT INTO net_worth_snapshots (id, snapshot_date, net_worth, assets, liabilities, notes, created_at) VALUES "
  "(2, '2026-10', 360000.0, 372000.0, 12000.0, 'Checking & savings is not confirmed.', '2026-10-15 14:00:00')")
# C (Sep): start-up, but the 401(k) / IRA were typed again since - can't be known
hist('session_start', '2026-09-02 08:00:00')
X("INSERT INTO net_worth_snapshots (id, snapshot_date, net_worth, assets, liabilities, notes, created_at) VALUES "
  "(3, '2026-09', 350000.0, 361000.0, 11000.0, '', '2026-09-02 08:00:30')")
hist('net_worth_milestone_variance', '2026-09-02 08:00:30', 200000.0, 350000.0, json.dumps({'milestone_id': 'g1', 'milestone_name': 'Half million'}))
con.commit(); con.close()

def dump():
    c = sqlite3.connect(str(d.DB_PATH))
    q = lambda s: [list(r) for r in c.execute(s)]
    out = {'snap': q('SELECT id, net_worth, assets, liabilities, notes FROM net_worth_snapshots ORDER BY id'),
           'debt': q('SELECT id, current_balance FROM debt_accounts ORDER BY id'),
           'dbh': q('SELECT id, balance FROM debt_balance_history ORDER BY id'),
           'cat': q('SELECT t.id, c.name FROM transactions t LEFT JOIN categories c ON c.id = t.category_id WHERE t.id IN (8, 9) ORDER BY t.id'),
           'inv': q('SELECT id, total_amount FROM investment_transactions ORDER BY id'),
           'hist': q("SELECT id, actual_value, variance_amount, variance_pct, context_json FROM historian_entries WHERE event_category = 'net_worth_milestone_variance' ORDER BY id"),
           'typed': q("SELECT key, value FROM app_settings WHERE key IN ('home_value', 'retirement_401k', 'retirement_ira', 'investments_balance') ORDER BY key"),
           'log': q("SELECT context_json FROM historian_entries WHERE event_category = 'bug_correction' ORDER BY id"),
           'undone': q("SELECT context_json FROM historian_entries WHERE event_category = 'bug_correction_undone'"),
           'marker': q("SELECT value FROM app_settings WHERE key = 'bug_corrections_applied'")}
    c.close()
    return out

res = {'before': dump()}
import server
if mode == 'nobackup':
    def _fail(*a, **k):
        raise OSError('disk full')
    server._write_backup = _fail
app = server.create_app()
res['after'] = dump()
c = app.test_client(); H = {'X-GW-Token': server._GW_TOKEN}
res['summary'] = c.get('/api/upgrade-corrections', headers=H).get_json().get('data')
bk = os.path.join(os.environ['GROUNDWORK_DATA_DIR'], 'backups')
res['backups'] = sorted(os.listdir(bk)) if os.path.isdir(bk) else []
if mode == 'full':
    from core import upgrade_corrections as uc
    from core.database import db_session, AppSetting
    res['second_boot'] = uc.run_if_due(server._write_backup, None, {})
    with db_session() as s:
        s.query(AppSetting).filter_by(key=uc.SETTING_APPLIED).delete(); s.commit()
    helpers = {'anchor': server._resolve_bank_anchor, 'owed': server._owed_from_bank_balance,
               'current': server._bank_balance_is_current}
    res['rerun'] = uc.run_if_due(server._write_backup, {'name': 'x'}, helpers)
    res['after_rerun'] = dump()
    with db_session() as s:
        res['confidence'] = server.get_net_worth_milestone_confidence(s, 'g1', months=120)
    res['log_route'] = len(c.get('/api/upgrade-corrections/log', headers=H).get_json()['data'])
    c.post('/api/upgrade-corrections/dismiss', headers=H)
    res['dismissed'] = c.get('/api/upgrade-corrections', headers=H).get_json()['data'].get('dismissed')
    res['undo'] = c.post('/api/upgrade-corrections/undo-all', headers=H).get_json()['data']
    res['after_undo'] = dump()
    res['undo2'] = c.post('/api/upgrade-corrections/undo-all', headers=H).get_json()['data']
print('@@' + json.dumps(res, default=str))
"""

FRESH = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
import server
app = server.create_app()
from core import upgrade_corrections as uc
from core.database import db_session
with db_session() as s:
    print('@@' + json.dumps({'marker': getattr(uc._setting(s, uc.SETTING_APPLIED), 'value', None),
                             'summary': uc._setting_json(s, uc.SETTING_SUMMARY)}))
"""


def _sub(BASE, script, *args):
    env = dict(os.environ, GROUNDWORK_DATA_DIR=tempfile.mkdtemp(prefix='gw_s312_'),
               GROUNDWORK_VAULT_SERVICE='Groundwork dev')
    env['GROUNDWORK_EXPORT_DIR'] = os.path.join(env['GROUNDWORK_DATA_DIR'], 'exports')
    r = subprocess.run([sys.executable, '-c', script, *args], cwd=str(BASE), env=env, capture_output=True, text=True,
                       encoding='utf-8', timeout=300)
    for line in reversed(r.stdout.splitlines()):
        if line.startswith('@@'):
            return json.loads(line[2:])
    print('        s312 subprocess:', (r.stderr or r.stdout or 'no output')[-1500:])
    return {}


def run(ctx):
    check, BASE = ctx.check, ctx.BASE
    fixture = str(BASE / 'tests' / 'schema' / '20261105-trip-planner.sql')
    r = _sub(BASE, SCENARIO, fixture, 'full')
    b, a = r.get('before') or {}, r.get('after') or {}
    snap = {row[0]: row for row in a.get('snap', [])}
    snap0 = {row[0]: row for row in b.get('snap', [])}
    log = [json.loads(x[0]) for x in a.get('log', [])]

    # C1: 425,000 - 50,000 = 375,000 assets; 13,000 + 1,200 = 14,200 liabilities
    s1 = snap.get(1) or [None] * 5
    check('s312 C1 the start-up snapshot loses the 401(k) + IRA counted twice, and gains the Store Card owed (item 3)',
          s1[2] == 375000.0 and s1[3] == 14200.0 and s1[1] == 360800.0 and 'counted twice' in (s1[4] or '')
          and 'Store Card owed 1,200.00' in (s1[4] or ''))
    s2 = snap.get(2) or [None] * 5
    check('s312 C2 the hand-saved snapshot keeps its assets and gains only the Store Card (450.00, rows imported by then)',
          s2[2] == 372000.0 and s2[3] == 12450.0 and s2[1] == 359550.0 and (s2[4] or '').startswith('Checking & savings'))
    s3 = snap.get(3) or [None] * 5
    check('s312 C3 a start-up snapshot whose typed 401(k) / IRA changed since keeps its figures and says "May be off"',
          s3[1:4] == snap0.get(3, [None] * 5)[1:4] and 'May be off' in (s3[4] or '') and 'twice' in (s3[4] or ''))
    h = {row[0]: row for row in a.get('hist', [])}
    hv = sorted(h)
    ok4 = len(hv) == 2 and h[hv[0]][1] == 360800.0 and h[hv[0]][2] == round(360800.0 - 214814.81, 2) \
        and json.loads(h[hv[1]][4] or '{}').get('superseded') is True
    conf = r.get('confidence') or {}
    check('s312 C4 the goal-pace entry follows its corrected snapshot; a marked snapshot\'s is superseded and skipped',
          ok4 and conf.get('samples') == 1)
    check('s312 C5 the OFX card stored at -838.33 owes 838.33, and its history month the same (B1)',
          [1, 838.33] in a.get('debt', []) and a.get('dbh') == [[1, 838.33]])
    summ = r.get('summary') or {}
    cd = summ.get('confirm_debts') or []
    check('s312 C6 the typed Chase balance (no running balance) is untouched and listed to confirm with its first import',
          [2, 2474.5] in a.get('debt', []) and len(cd) == 1 and cd[0].get('debt_id') == 2
          and cd[0].get('first_import_net') == 1237.25)
    check('s312 C7 the older paycheck in Other is filed Paycheck / Salary; the one the person filed in Other stays',
          a.get('cat') == [[8, 'Paycheck / Salary'], [9, 'Other']])
    check('s312 C8 the investment total 6627.500000000001 is stored as 6627.5', a.get('inv') == [[1, 6627.5]])
    check('s312 C9 typed figures untouched: home value, 401(k), IRA, brokerage, the unlinked debt',
          a.get('typed') == b.get('typed') and [3, 5000.0] in a.get('debt', []))
    fields = {'step', 'table', 'row_id', 'field', 'old', 'new', 'reason'}
    groups = {g['key']: g for g in summ.get('groups', [])}
    check('s312 C10 one bug_correction entry per change, each with step/table/row/field/old/new/reason; a backup before',
          len(log) == summ.get('changes') and log and all(fields <= set(x) for x in log)
          and any(x['table'] == 'net_worth_snapshots' and x['field'] == 'net_worth' and x['old'] == 412000.0
                  and x['new'] == 360800.0 for x in log)
          and any('before_upgrade' in n for n in r.get('backups', [])))
    check('s312 C10 the summary groups them (what, how many, total effect); dismissed stays dismissed',
          groups.get('snapshot_retirement', {}).get('count') == 1 and groups.get('snapshot_owed', {}).get('count') == 2
          and groups.get('refile_untouched_other', {}).get('total') == 5437.25 and groups.get('snapshot_marked', {}).get('count') == 1
          and groups.get('snapshot_retirement', {}).get('total') == -51200.0 and summ.get('shown') is False
          and r.get('dismissed') is True and r.get('log_route') == len(log))
    ar = r.get('after_rerun') or {}
    check('s312 C11 idempotent: a second boot does nothing; cleared and run again, nothing is corrected twice',
          r.get('second_boot') is None and (r.get('rerun') or {}).get('changes') == 0
          and {k: v for k, v in ar.items() if k != 'marker'} == {k: v for k, v in a.items() if k != 'marker'})
    au = r.get('after_undo') or {}
    same = all(au.get(k) == b.get(k) for k in ('snap', 'debt', 'dbh', 'cat', 'inv', 'hist', 'typed'))
    check('s312 C12 Undo all puts every old value back exactly, records it, and a second Undo does nothing',
          same and (r.get('undo') or {}).get('undone') == len(log) and not (r.get('undo') or {}).get('kept')
          and len(au.get('undone', [])) == 1 and (r.get('undo2') or {}).get('already') is True)
    if not same:
        for k in ('snap', 'debt', 'dbh', 'cat', 'inv', 'hist', 'typed'):
            if au.get(k) != b.get(k):
                print(f'        {k}: before {b.get(k)} after undo {au.get(k)}')

    nb = _sub(BASE, SCENARIO, fixture, 'nobackup')
    nba = nb.get('after') or {}
    check('s312 C13 no backup could be written: nothing corrected, no log, the run left for the next start',
          nba and nba.get('snap') == (nb.get('before') or {}).get('snap') and not nba.get('log')
          and not nba.get('marker') and nba.get('cat') == (nb.get('before') or {}).get('cat'))

    fr = _sub(BASE, FRESH)
    check('s312 C14 a fresh database is marked corrected with nothing to show',
          fr.get('marker') and (fr.get('summary') or {}).get('changes') == 0 and (fr.get('summary') or {}).get('dismissed'))

    app_src = ctx.app_src
    check('s312 C15 the page says it once (after the backup notice), lists the log, and Settings offers Undo all',
          'async function _bugCorrectionsNotice' in app_src and "API.post('/api/upgrade-corrections/dismiss'" in app_src
          and "'/api/upgrade-corrections/log'" in app_src and "'/api/upgrade-corrections/undo-all'" in app_src
          and '_bugCorrectionsNotice()' in app_src[app_src.find('async function _preUpgradeNotice'):][:4000])
