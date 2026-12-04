"""EOB build Stage 2 §8, A3-A5 (gw 2.0/EOB_STAGE_2_PLAN_TERMS.md §8; Rob 2026-11-27): Edit on a bill, an EOB
statement and an EOB line as linked new records; "what the provider told me"; notes, kept out of the AI.

    A3   an Edit is a new record naming the one it replaces - a typing fix or a new document - for statements
         (corrects_statement_id) and EOB lines (corrects_line_id); the screen shows the current version and its history
         with the kind and the note; only the latest version can be edited; L2 and the links use the current versions
    C1-C3 the chain rules, enforced by the database for both tables, through raw SQL and the ORM: same account (or the
         same EOB statement), an existing earlier target, a record corrected only once
    A4   a "told" statement is the person's report, becomes current and changes what is owed; never for an insurer
    A5   an optional note, at most 500 characters, kept with the record and shown in its history; health data under H6 -
         scrubbed, and absent from the model context, the AI log, the assistant's lookups and every log line
    and all of it against the INSTALLED schema of the gate's database and of a database upgraded from the
    20261127-eob-records fixture

THE HONEST BOUNDARY: the triggers protect the records against application mistakes and ordinary access paths, not a
determined person with direct control of the database file. Nothing here lifts a trigger: the section runs on its own
disposable copy of the gate's database (smoke_sections/_disposable_db.py), discarded whole.
"""
import io
import json
import logging
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date, timedelta

UPGRADE = r"""
import json, os, sqlite3, sys
sys.path.insert(0, os.getcwd())
sql = open(sys.argv[1], encoding='utf-8').read()
version = sql.splitlines()[0].split(': ', 1)[1].strip()
from core import database as d
con = sqlite3.connect(str(d.DB_PATH))
con.executescript(sql)
con.execute("INSERT INTO app_settings (key, value) VALUES ('schema_version', ?)", (version,))
con.execute("INSERT INTO app_settings (key, value) VALUES ('clock_local_v109', '1')")
for i, acct in ((1, 1), (2, 2)):
    con.execute("INSERT INTO medical_bill_statements (id, account_id, source, statement_date, amount, recorded_at) "
                "VALUES (?, ?, 'provider', '2026-10-01', 125.5, '2026-10-20 12:00:00.000000')", (i, acct))
con.execute("INSERT INTO eob_lines (id, statement_id, your_share, typed_utterance_id, recorded_at) "
            "VALUES (1, 1, 10.0, 1, '2026-10-20 12:00:00.000000')")
con.execute("INSERT INTO eob_lines (id, statement_id, your_share, typed_utterance_id, recorded_at) "
            "VALUES (2, 2, 10.0, 1, '2026-10-20 12:00:00.000000')")
con.commit(); con.close()
import migrate
err = None
try:
    migrate.run_migration_if_needed()
except Exception as e:
    err = str(e)
con = sqlite3.connect(str(d.DB_PATH))
def ins(q, a):
    try:
        con.execute(q, a); con.commit(); return 'ok'
    except sqlite3.DatabaseError as e:
        con.rollback(); return str(e)
S = ("INSERT INTO medical_bill_statements (id, account_id, source, statement_date, amount, corrects_statement_id, "
     "correction_kind, recorded_at) VALUES (?, ?, 'provider', '2026-10-02', 120, ?, 'typing_fix', '2026-11-27 12:00:00')")
L = ("INSERT INTO eob_lines (id, statement_id, your_share, typed_utterance_id, corrects_line_id, correction_kind, "
     "recorded_at) VALUES (?, ?, 9.0, 1, ?, 'typing_fix', '2026-11-27 12:00:00')")
res = {'error': err,
       'stored': con.execute("SELECT value FROM app_settings WHERE key = 'schema_version'").fetchone()[0],
       'basis': con.execute('SELECT basis FROM medical_bill_statements WHERE id = 1').fetchone()[0],
       'guards': {r[0]: [r[1], r[2]] for r in con.execute("SELECT name, tbl_name, sql FROM sqlite_master WHERE name LIKE "
                                                          "'gw_chain_%' OR name LIKE 'ux_%_corrects' OR name LIKE 'ux_%_first_correction'")},
       'columns': {t: [r[1] for r in con.execute(f'PRAGMA table_info({t})')] for t in ('medical_bill_statements', 'eob_lines')},
       'statement_cross_account': ins(S, (None, 2, 1)), 'statement_missing': ins(S, (None, 1, 999)),
       'statement_later': ins(S, (50, 1, 60)), 'statement_ok': ins(S, (None, 1, 1)), 'statement_second': ins(S, (None, 1, 1)),
       'line_cross_statement': ins(L, (None, 2, 1)), 'line_missing': ins(L, (None, 1, 999)),
       'line_self': ins(L, (70, 1, 70)), 'line_ok': ins(L, (None, 1, 1)), 'line_second': ins(L, (None, 1, 1)),
       # the deliberate attempt names the table through the registry (s329's scan of the repository stays clean)
       'kept_update': ins(f'UPDATE {d.IMMUTABLE_HEALTH_TABLES[0]} SET amount = 1 WHERE id = 1', ())}
con.close()
print(json.dumps(res))
"""


def run(ctx):
    from core import database as db
    from smoke_sections._disposable_db import disposable_database
    gate_path = db.DB_PATH
    with disposable_database(ctx.TMP) as copy_path:
        _run(ctx, gate_path)
    ctx.check('s337 the disposable database is gone and the app points at the gate\'s database again',
              not copy_path.exists() and db.DB_PATH == gate_path)


def _run(ctx, gate_path):
    check, c, H, HJ, BASE = ctx.check, ctx.c, ctx.H, ctx.HJ, ctx.BASE
    import server
    from core import agent_hands as ah, database as db, eob, health_boundary as hb, medical_bills as mb
    from core.database import AiLog, EobLine, MedicalBillStatement, db_session
    post = lambda path, body: c.post(path, headers=HJ, data=json.dumps(body))
    data = lambda r: (r.get_json() or {}).get('data')
    errtext = lambda r: (r.get_json() or {}).get('error') or ''
    bills = lambda: data(c.get('/api/medical-bills', headers=H))['bills']
    acct = lambda name: next(b for b in bills() if b['provider'] == name)
    today = date.today()
    d = lambda n: (today + timedelta(days=n)).isoformat()
    says = lambda iso: date.fromisoformat(iso).strftime('%b %d, %Y').replace(' 0', ' ')
    tsays = says(today.isoformat())

    def raw(q, *a):
        con = sqlite3.connect(str(db.DB_PATH))
        try:
            return [tuple(r) for r in con.execute(q, a)]
        finally:
            con.close()

    post('/api/accounts/speaker', {'name': 'S337 Sam'})
    P1, NOTE1 = 'S337 Lakeside Clinic', 'I misread the bill S337'

    def stmt(**body):
        return post('/api/medical-bills/statement', {'provider': P1, 'account_number': 'S337-1', **body})

    # ── A3: a typing fix and a new document, on a bill ──
    stmt(statement_date=d(-30), amount='412', service_from=d(-40), service_to=d(-40))
    b = acct(P1)
    s1 = b['statements'][0]['id']
    row1 = raw('SELECT * FROM medical_bill_statements WHERE id = ?', s1)
    r = stmt(statement_date=d(-30), amount='421', service_from=d(-40), service_to=d(-40), corrects_statement_id=s1,
             correction_kind='typing_fix', note=NOTE1)
    b = acct(P1)
    cur = [x for x in b['statements'] if x['current']]
    s2 = cur[0]['id']
    want = f"Amount typed as $412.00 on {tsays}; fixed to $421.00 on {tsays} (typing fix, as you said): '{NOTE1}'."
    check('s337 A3 a typing fix: a new statement naming the one it replaces; the screen shows the current $421.00 and '
          'the history with its kind and note; the original row unchanged',
          r.status_code == 200 and len(cur) == 1 and cur[0]['amount'] == 421 and cur[0]['correction_kind'] == 'typing_fix'
          and cur[0]['history'] == want and b['owed'] == 421
          and raw('SELECT * FROM medical_bill_statements WHERE id = ?', s1) == row1
          and any(x['id'] == s1 and not x['current'] for x in b['statements']))
    r3 = stmt(statement_date=d(-10), amount='350', service_from=d(-40), service_to=d(-40), corrects_statement_id=s2,
              correction_kind='new_document', note='S337 corrected bill came')
    b = acct(P1)
    cur = [x for x in b['statements'] if x['current']]
    s3 = cur[0]['id']
    check('s337 A3 a new document: the corrected bill is current, and the history names each step and its kind',
          r3.status_code == 200 and b['owed'] == 350 and cur[0]['history'] == (
              f"{want[:-1]}; replaced by the corrected statement dated {says(d(-10))}, $350.00, on {tsays} "
              f"(new document, as you said): 'S337 corrected bill came'."))
    n0 = raw('SELECT COUNT(*) FROM medical_bill_statements')[0][0]
    bad = {
        'an earlier version': stmt(statement_date=d(-9), amount='1', corrects_statement_id=s1, correction_kind='typing_fix'),
        'a kind with nothing replaced': stmt(statement_date=d(-9), amount='1', correction_kind='typing_fix'),
        'a kind not offered': stmt(statement_date=d(-9), amount='1', corrects_statement_id=s3, correction_kind='guess'),
        'a note over 500 characters': stmt(statement_date=d(-9), amount='1', note='x' * 501),
    }
    check(f's337 A3 only the latest version can be edited, an edit says what it replaces and how, and a note is at most '
          f'500 characters - each refused, nothing written ({ {k: v.status_code for k, v in bad.items()} })',
          all(v.status_code == 400 and errtext(v) for v in bad.values())
          and 'Edit its latest version' in errtext(bad['an earlier version'])
          and raw('SELECT COUNT(*) FROM medical_bill_statements')[0][0] == n0)

    # ── A3 on an EOB statement and its lines; L2 and the links use the current versions ──
    stmt(source='insurer', statement_date=d(-20), amount='60', service_from=d(-40), service_to=d(-40))
    b = acct(P1)
    E1 = next(x['id'] for x in b['statements'] if x['source'] == 'insurer' and x['current'])
    rl = post('/api/medical-bills/eob-lines', {'statement_id': E1, 'claim_number': 'S337-CLM', 'service_from': d(-40),
                                                'service_to': d(-40), 'allowed': '100', 'plan_paid': '40',
                                                'your_share': '60', 'copay': '60'})
    L1 = data(rl)['id']
    post(f'/api/medical-bills/eob-lines/{L1}/link', {'bill_statement_id': s3})
    lrow = raw('SELECT * FROM eob_lines WHERE id = ?', L1)
    re_ = post('/api/medical-bills/eob-lines', {'corrects_line_id': L1, 'correction_kind': 'typing_fix',
                                                'allowed': '100', 'plan_paid': '50', 'your_share': '50', 'copay': '50',
                                                'note': 'S337 typed the wrong row'})
    L2 = data(re_)['id']
    listing = data(c.get('/api/medical-bills/eob-lines', headers=H))
    shown = listing['lines'].get(str(E1), [])
    with db_session() as s:
        cmp1 = eob.compare_bill(s, s3)
        l2 = s.get(EobLine, L2)
    check('s337 A3 an EOB line edited: a new line naming it, on the same EOB statement, the untouched printed fields '
          'carried; only the current version is shown, with its history and note; the old row unchanged',
          re_.status_code == 200 and [x['id'] for x in shown] == [L2] and l2.corrects_line_id == L1
          and l2.statement_id == E1 and l2.claim_number == 'S337-CLM'
          and shown[0]['history'] == (f'Your share typed as $60.00 on {tsays}; fixed to $50.00 on {tsays} (typing fix, '
                                      f"as you said): 'S337 typed the wrong row'.")
          and raw('SELECT * FROM eob_lines WHERE id = ?', L1) == lrow)
    check('s337 A3 the link follows the current version of the line: the bill is compared with $50.00, not $60.00',
          [x['line_id'] for x in cmp1['lines']] == [L2] and [f['value'] for f in cmp1['figures']][:2] == ['350.00', '50.00']
          and shown[0]['linked'] and shown[0]['linked'][0]['id'] == s3)
    stmt(statement_date=d(-8), amount='50', service_from=d(-40), service_to=d(-40), corrects_statement_id=s3,
         correction_kind='new_document')
    b = acct(P1)
    s4 = next(x['id'] for x in b['statements'] if x['current'] and x['source'] == 'provider')
    with db_session() as s:
        cmp2 = eob.compare_bill(s, s3)
        cmp_cur = eob.compare_bill(s, s4)
    check('s337 A3 and the bill\'s current version: a link made to an earlier version of the bill holds for its newest, '
          'and the comparison reads the current bill and the current line - "These records match."',
          cmp2['bill_statement_id'] == s4 and cmp_cur['finding'] == eob.MATCH and cmp2['finding'] == eob.MATCH)
    rE = stmt(source='insurer', statement_date=d(-20), amount='50', service_from=d(-40), service_to=d(-40),
              corrects_statement_id=E1, correction_kind='typing_fix', note='S337 EOB amount mistyped')
    b = acct(P1)
    E2 = next(x['id'] for x in b['statements'] if x['source'] == 'insurer' and x['current'])
    listing = data(c.get('/api/medical-bills/eob-lines', headers=H))
    with db_session() as s:
        cmp3 = eob.compare_bill(s, s4)
    check('s337 L2 uses the current versions: the EOB statement\'s typing fix keeps its lines (same document) and the '
          'statement comparison reads the current bill ($50.00) against the current EOB ($50.00) - no mismatch named',
          rE.status_code == 200 and [x['id'] for x in listing['lines'].get(str(E2), [])] == [L2]
          and cmp3['finding'] == eob.MATCH and not any(n.startswith("These records don't match.") for n in b['notes']))
    n_lines = raw('SELECT COUNT(*) FROM eob_lines')[0][0]
    again = post('/api/medical-bills/eob-lines', {'corrects_line_id': L1, 'correction_kind': 'typing_fix', 'your_share': '1'})
    nokind = post('/api/medical-bills/eob-lines', {'corrects_line_id': L2, 'your_share': '1'})
    check('s337 A3 an EOB line\'s earlier version can\'t be edited again, and an edit says what kind it is; nothing written',
          again.status_code == 400 and 'latest version' in errtext(again) and nokind.status_code == 400
          and raw('SELECT COUNT(*) FROM eob_lines')[0][0] == n_lines)

    # ── C1-C3 through raw SQL and the ORM, on this database's installed schema ──
    other = post('/api/medical-bills/statement', {'provider': 'S337 Other Lab', 'account_number': 'S337-2',
                                                  'statement_date': d(-5), 'amount': '20'})
    o_acct = acct('S337 Other Lab')
    o1 = o_acct['statements'][0]['id']
    top_s = raw('SELECT MAX(id) FROM medical_bill_statements')[0][0]
    top_l = raw('SELECT MAX(id) FROM eob_lines')[0][0]

    def raw_ins(q, a):
        con = sqlite3.connect(str(db.DB_PATH), timeout=15)
        try:
            con.execute(q, a)
            con.commit()
            return 'ok'
        except sqlite3.DatabaseError as e:
            con.rollback()
            return str(e)
        finally:
            con.close()

    def orm(make):
        try:
            with db_session() as s:
                s.add(make())
                s.commit()
            return 'ok'
        except Exception as e:          # noqa: BLE001 - the refusal is the point
            return str(e)
    S = ('INSERT INTO medical_bill_statements (id, account_id, source, statement_date, amount, corrects_statement_id, '
         "correction_kind, recorded_at) VALUES (?, ?, 'provider', ?, 1, ?, 'typing_fix', '2026-11-27 12:00:00')")
    L = ('INSERT INTO eob_lines (id, statement_id, your_share, typed_utterance_id, corrects_line_id, correction_kind, '
         "recorded_at) VALUES (?, ?, 1, 1, ?, 'typing_fix', '2026-11-27 12:00:00')")
    a1 = b['id']
    made_later = raw_ins(S, (top_s + 20, a1, d(-1), None))
    mst = lambda **k: MedicalBillStatement(source='provider', statement_date=d(-1), amount=1, typed_utterance_id=1,
                                           correction_kind='typing_fix', **k)
    mln = lambda **k: EobLine(your_share=1, typed_utterance_id=1, correction_kind='typing_fix', **k)
    n_s, n_l = raw('SELECT COUNT(*) FROM medical_bill_statements')[0][0], raw('SELECT COUNT(*) FROM eob_lines')[0][0]
    tries = {
        'C1 raw statement: another account\'s statement': raw_ins(S, (None, o_acct['id'], d(-1), s4)),
        'C2 raw statement: a missing statement': raw_ins(S, (None, a1, d(-1), 999999)),
        'C2 raw statement: a later id': raw_ins(S, (top_s + 10, a1, d(-1), top_s + 20)),
        'C3 raw statement: a statement already corrected': raw_ins(S, (None, a1, d(-1), s1)),
        'C1 ORM statement: another account\'s statement': orm(lambda: mst(account_id=o_acct['id'], corrects_statement_id=s4)),
        'C3 ORM statement: a statement already corrected': orm(lambda: mst(account_id=a1, corrects_statement_id=s2)),
        'C1 raw line: another EOB statement\'s line': raw_ins(L, (None, o1, L2)),
        'C2 raw line: a missing line': raw_ins(L, (None, E1, 999999)),
        'C2 raw line: itself': raw_ins(L, (top_l + 5, E1, top_l + 5)),
        'C3 raw line: a line already corrected': raw_ins(L, (None, E1, L1)),
        'C1 ORM line: another EOB statement\'s line': orm(lambda: mln(statement_id=o1, corrects_line_id=L2)),
        'C3 ORM line: a line already corrected': orm(lambda: mln(statement_id=E1, corrects_line_id=L1)),
    }
    want_word = {'C1': 'C1 a correction names', 'C2': 'C2 ', 'C3': 'UNIQUE'}
    wrong = [k for k, v in tries.items() if want_word[k[:2]] not in v]
    check(f's337 C1-C3 by raw SQL and the ORM, for statements and EOB lines: another account or EOB statement, a missing '
          f'target, itself, a later id, and a second correction of one record are each refused by the database, with '
          f'nothing written ({wrong})',
          made_later == 'ok' and not wrong and other.status_code == 200
          and raw('SELECT COUNT(*) FROM medical_bill_statements')[0][0] == n_s + 0
          and raw('SELECT COUNT(*) FROM eob_lines')[0][0] == n_l)
    ok_raw = raw_ins(L, (None, E1, L2))
    check('s337 C3 correcting the latest version succeeds, by raw SQL as through the screen', ok_raw == 'ok')

    # ── Rob 2026-11-27: protection failures stop start-up; wording rulings ──
    import migrate
    from core import database as _dbm
    def _stops(patch_attr, bad):
        """Swap one source of protection DDL for a broken one; _install_kept_triggers must raise, naming it."""
        mod, name = patch_attr
        orig = getattr(mod, name)
        setattr(mod, name, bad)
        try:
            migrate._install_kept_triggers()
            return 'no error'
        except migrate.DatabaseProtectionError as e:
            return str(e)
        except Exception as e:     # noqa: BLE001 - any other exception is a failure of this check
            return f'wrong error: {type(e).__name__}: {e}'
        finally:
            setattr(mod, name, orig)
    bad_trigger = _stops((_dbm, 'kept_trigger_ddl'),
                         lambda t: [('gw_kept_test_broken', 'CREATE TRIGGER broken BEFORE UPDATE ON no_such_table '
                                                            'BEGIN SELECT 1; END')])
    bad_chain = _stops((_dbm, 'chain_ddl_for'),
                       lambda t: [('ux_test_broken_chain', 'CREATE UNIQUE INDEX ux_test_broken_chain ON no_such_table(x)')])
    bad_table = _stops((_dbm, 'IMMUTABLE_HEALTH_TABLES'), ('no_such_protected_table',))
    check('s337 Rob 2026-11-27: a protection that can\'t be installed stops start-up with an error naming it - a kept '
          'trigger, a correction-chain rule, and a protected table that is missing (never logged and carried on)',
          'gw_kept_test_broken' in bad_trigger and 'ux_test_broken_chain' in bad_chain
          and 'no_such_protected_table' in bad_table
          and all(x.startswith('Groundwork stopped before opening') for x in (bad_trigger, bad_chain, bad_table)))
    launch_src = (BASE / 'launch.py').read_text(encoding='utf-8')
    check('s337 the start-up error names the failed protection first, so the error dialog leads with it',
          "type(e).__name__ == 'DatabaseProtectionError'" in launch_src and 'f.write(f"{e}\\n\\n")' in launch_src)
    check('s337 Rob 2026-11-27: the plan-ending choice reads "Prefer not to say", never "Not saying"',
          '>Prefer not to say<' in ctx.app_src and '>Not saying<' not in ctx.app_src)
    P3 = 'S337 Phone Clinic'
    pstmt = lambda **body: post('/api/medical-bills/statement', {'provider': P3, 'account_number': 'S337-P', **body})
    pstmt(source='insurer', statement_date=d(-5), amount='150', service_from=d(-9), service_to=d(-9))
    pstmt(basis='told', statement_date=d(-2), amount='90', note='S337 they said 90 by phone')
    pnote = ' '.join(acct(P3).get('notes') or [])
    check('s337 Rob 2026-11-27: when the provider\'s figure is what they told the person, the disagreement note says so '
          '("You said they told you this on ...") and never calls it a bill',
          f'You said {P3} told you the balance is $90.00' in pnote
          and f'You said they told you this on {says(d(-2))}' in pnote and 'The bill is dated' not in pnote)

    # ── A4: what the provider told me ── (its own account: the raw rows above sit on the first one)
    P2 = 'S337 Told Clinic'
    tstmt = lambda **body: post('/api/medical-bills/statement', {'provider': P2, 'account_number': 'S337-T', **body})
    tstmt(statement_date=d(-6), amount='200', service_from=d(-3), service_to=d(-3))
    post(f"/api/medical-bills/{acct(P2)['id']}/mine", {})
    owed_before = acct(P2)['owed']
    rt = tstmt(basis='told', statement_date=d(-1), amount='0', note='S337 they cleared it on the phone')
    bt = acct(P2)
    told = [x for x in bt['statements'] if x['basis'] == 'told']
    told_line = f'You said {P2} told you on {says(d(-1))} the balance is $0.00.'
    check('s337 A4 a told statement is the person\'s report: shown as "You said [provider] told you on [date] the balance '
          'is $[amount]", it becomes the newest statement, and what is owed follows it',
          rt.status_code == 200 and owed_before == 200 and bt['owed'] == 0 and len(told) == 1
          and told[0]['line'] == told_line and told_line in bt['lines'] and told[0]['current']
          and told[0]['history'] == f"Amount told as $0.00 on {tsays}: 'S337 they cleared it on the phone'.")
    n0 = raw('SELECT COUNT(*) FROM medical_bill_statements')[0][0]
    ti = stmt(source='insurer', basis='told', statement_date=d(-1), amount='0')
    check('s337 A4 a told insurer statement is refused: an EOB is amended only by an updated EOB',
          ti.status_code == 400 and 'updated one from the insurer' in errtext(ti)
          and raw('SELECT COUNT(*) FROM medical_bill_statements')[0][0] == n0)
    post(f"/api/medical-bills/{acct('S337 Other Lab')['id']}/mine", {})
    post(f"/api/medical-bills/{acct('S337 Other Lab')['id']}/collections", {'collector': 'S337 Recovery Co',
                                                                            'account_number': 'S337-C', 'sent_on': d(-4),
                                                                            'amount': '20'})
    tc = post('/api/medical-bills/statement', {'provider': 'S337 Recovery Co', 'account_number': 'S337-C',
                                               'source': 'collector', 'basis': 'told', 'statement_date': d(-2),
                                               'amount': '15'})
    col = acct('S337 Recovery Co')
    check('s337 A4 a collector\'s told statement is allowed and becomes current',
          tc.status_code == 200 and col['owed'] == 15
          and any(x['basis'] == 'told' and x['current'] for x in col['statements']))

    # ── A5: notes stay out of the AI and every log ──
    notes = [NOTE1, 'S337 corrected bill came', 'S337 typed the wrong row', 'S337 they cleared it on the phone',
             'S337 EOB amount mistyped']
    with db_session() as s:
        hb.refresh(s)
    scrubbed = [hb.scrub(f'about: {n}') for n in notes]
    prompt = server._health_scrub_prompt({'system': ' '.join(notes), 'messages': [{'role': 'user', 'content': notes[0]}]})
    with db_session() as s:
        s.query(db.AppSetting).filter_by(key='ai_log_keep').delete()
        s.commit()
    lid = server._ai_log_write({'surface': 's337', 'system': notes[1], 'messages': [{'role': 'user', 'content': notes[3]}]},
                               f'You wrote {notes[2]}.')
    with db_session() as s:
        row = s.get(AiLog, lid) if lid else None
        stored = (row.system + row.messages + row.response) if row else ''
    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    root = logging.getLogger()
    root.addHandler(h)
    try:
        hb.install_log_filter()
        logging.getLogger('groundwork').warning('note was %s', notes[3])
    finally:
        root.removeHandler(h)
    reader = ah.Reader(lambda path: (c.get(path, headers=H).get_json() or {}).get('data'), db_session, today)
    looked = json.dumps(ah.lk_bills_due(reader, {}))
    check('s337 A5 notes stay out of the AI: the scrubber knows every note; none reaches the model\'s context, the AI log, '
          'a log line or the assistant\'s bill lookup',
          all(n not in x for n, x in zip(notes, scrubbed)) and not any(n in json.dumps(prompt) for n in notes)
          and lid is not None and not any(n in stored for n in notes) and not any(n in buf.getvalue() for n in notes)
          and not any(n in looked for n in notes))
    note_cols = {(t.name, col_.name) for t in db.Base.metadata.sorted_tables for col_ in t.columns
                 if col_.name in ('note', 'message')            # Stage 4: the inquiry card's message is the person's words too
                 and t.name in set(db.IMMUTABLE_HEALTH_TABLES) | set(db.HEALTH_TABLES_EXEMPT)}
    registered = {(t, c_) for t, cols in hb.HEALTH_NOTE_COLUMNS.items() for c_ in cols}
    check(f's337 A5 every Health table\'s note column is registered with the health boundary ({sorted(note_cols)})',
          note_cols and note_cols == registered)

    # ── Installed schema: the gate's database and one upgraded from the Stage 1 fixture ──
    names = {n for n, _ in db.record_chain_ddl()}

    def guards_ok(found):
        return names <= set(found) and all(
            ('BEFORE INSERT' in found[n][1] and found[n][1].count('RAISE(ABORT') == 3) if n.startswith('gw_') else
            'CREATE UNIQUE INDEX' in found[n][1] for n in names)
    con = sqlite3.connect(str(gate_path))
    try:
        gate = {r[0]: [r[1], r[2]] for r in con.execute(
            f"SELECT name, tbl_name, sql FROM sqlite_master WHERE name IN ({','.join('?' * len(names))})", tuple(names))}
    finally:
        con.close()
    check('s337 C1-C3 the gate\'s own database holds both tables\' chain triggers and unique indexes, read from '
          'sqlite_master', guards_ok(gate))
    env = dict(os.environ, GROUNDWORK_DATA_DIR=tempfile.mkdtemp(prefix='gw_s337_', dir=str(ctx.TMP)))
    fixture = BASE / 'tests' / 'schema' / '20261127-eob-records.sql'
    r = subprocess.run([sys.executable, '-c', UPGRADE, str(fixture)], cwd=str(BASE), env=env, capture_output=True,
                       text=True, encoding='utf-8', timeout=240)
    try:
        up = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:              # noqa: BLE001
        up = {'error': (r.stderr or 'no output')[-600:]}
    import migrate
    ok = (not up.get('error') and up.get('stored') == migrate.SCHEMA_VERSION and up.get('basis') == 'document'
          and guards_ok(up.get('guards') or {})
          and {'correction_kind', 'basis', 'note'} <= set(up['columns']['medical_bill_statements'])
          and {'corrects_line_id', 'correction_kind', 'note'} <= set(up['columns']['eob_lines'])
          and 'C1' in up['statement_cross_account'] and 'C2' in up['statement_missing'] and 'C2' in up['statement_later']
          and up['statement_ok'] == 'ok' and 'UNIQUE' in up['statement_second']
          and 'C1' in up['line_cross_statement'] and 'C2' in up['line_missing'] and 'C2' in up['line_self']
          and up['line_ok'] == 'ok' and 'UNIQUE' in up['line_second'] and 'kept, never edited' in up['kept_update'])
    check('s337 a database upgraded from the Stage 1 fixture, with statements and lines in it: the new columns (an '
          'existing statement reads basis "document"), both chain triggers and unique indexes installed, every bad '
          'reference refused and a good one taken, and the statements still kept, never edited', ok)
    if not ok:
        print(f'        {json.dumps(up)[:900]}')
