"""EOB build Stage 2 - plan terms (gw 2.0/EOB_STAGE_2_PLAN_TERMS.md, build authorised by Rob 2026-11-27 with its §7A
migration rulings; gw 2.0/EOB_CHECK_AND_INQUIRY.md §3). core/health_plan.py, the plan routes under
/api/accounts/health-plans, and the kept-never-edited protection of every plan table.

    S6        copay and coinsurance left blank are stored as unknown (NULL), with no provenance row
    X5        call 1's answer - blank / waived / still due - each stored and versioned; a correction keeps the old answer
    X6        a corrected copay keeps the old figure, the reason and when it was recorded; a change starts a new period
    X46       every forbidden path against each newly protected table fails, with the row unchanged; the triggers read
              from the INSTALLED schema of the gate's database and of a database upgraded from the Stage 1 fixture
    X47       a change of terms leaves every earlier version, copay, provenance and plan row byte-for-byte unchanged; the
              terms in force earlier read back exactly as before; the end comes from health_plan_period_events
    X48       R2-2: an EOB line with a copay creates no plan term; a plan operation changes no bill, statement, EOB or
              reading row (counts before and after every operation)
    X49       R2-1: no plan route's response carries an amount owed; the card's text has no "owe", "covered" or H5 phrase
    X50       validation: negatives, more than 100%, three decimals, a missing label, a duplicate label - each refused
    X51       the registry classifies every Health table, including the period events and the figure provenance
    X52       H2-5: extending an end, moving a start, or correcting either into another plan's period is refused, and
              nothing is written
    X53       a wrong end date corrected: both events kept, the derived period uses the correction, the history shows
              both, the original row unchanged
    X54       §3A: every stored figure of every version has a provenance row answering who, which document and confirmed;
              a figure copied forward gets its own row; a blank has none
    X55       H2-6: plan code imports no bill, statement or EOB writer, and constructs only plan rows
    §7A       the one-time migration on databases upgraded from the Stage 1 fixture: provenance for each legacy figure,
              no invented speaker or date, the figures usable as before, the dates as the baseline; once only (the
              unique id), reconciled, a failure part-way leaves nothing and a retry succeeds, a record that doesn't
              reconcile stops start-up and writes nothing

THE HONEST BOUNDARY (Rob's condition): the triggers protect the records against application mistakes and ordinary
access paths - Groundwork's own code, a careless bulk update, another program using SQLite normally. They do not
protect against a determined person with direct control of the database file. Nothing here lifts a trigger: the
section runs on its own disposable copy of the gate's database (smoke_sections/_disposable_db.py), discarded whole.
"""
import ast
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

PLAN_TABLES = ('health_plans', 'health_plan_term_versions', 'health_plan_readings', 'health_plan_operations',
               'health_plan_copays', 'health_plan_figure_provenance', 'health_plan_period_events',
               'health_plan_legacy_migration', 'health_plan_status_events')
# Every bill, statement, EOB and reading table (X48)
OTHER_TABLES = ('medical_providers', 'medical_bill_accounts', 'medical_bill_statements', 'medical_collections',
                'eob_lines', 'eob_links', 'eob_line_confirmations', 'readings', 'artefacts', 'obligations',
                'payments', 'expenses', 'health_plan_readings')
# HEALTH_LINE.md H5's "never" list, and the rule of meaning's examples
H5 = ("we'll fight for you", "we'll handle it", "you shouldn't have to pay this", "you'll get this fixed",
      'they made a mistake', "you're owed", "we'll make sure they treat you fairly", 'you deserve to have this corrected')
OWE = re.compile(r"\bow(e|ed|es|ing)\b|\bcovered\b|not covered|overcharg|amount owed|you owe", re.I)

MIGRATE = r"""
import json, os, sqlite3, sys
sys.path.insert(0, os.getcwd())
fixture, mode = sys.argv[1], sys.argv[2]
sql = open(fixture, encoding='utf-8').read()
version = sql.splitlines()[0].split(': ', 1)[1].strip()
from core import database as d
con = sqlite3.connect(str(d.DB_PATH))
con.executescript(sql)
con.execute("INSERT INTO app_settings (key, value) VALUES ('schema_version', ?)", (version,))
T = '2026-10-20 12:00:00.000000'
con.execute("INSERT INTO health_plans (id, name, effective_from, effective_to, seq, created_at) VALUES "
            "(1, 'S330 Legacy Gold', '2025-01-01', '2025-06-30', 1, ?)", (T,))
con.execute("INSERT INTO health_plans (id, name, effective_from, effective_to, seq, created_at) VALUES "
            "(2, 'S330 Legacy Silver', '2025-07-01', NULL, 4, ?)", (T,))
con.execute("INSERT INTO health_plan_term_versions (id, plan_id, deductible, oop_max, tier, seq, recorded_at) VALUES "
            "(1, 1, 2000.0, 8000.0, 'self', 1, ?)", (T,))
con.execute("INSERT INTO health_plan_term_versions (id, plan_id, deductible, oop_max, previous_deductible, "
            "previous_oop_max, tier, reason, source, seq, recorded_at) VALUES (2, 1, 1500.0, NULL, 2000.0, 8000.0, "
            "'self', 'typo', 'typed', 2, ?)", (T,))
con.execute("INSERT INTO health_plan_term_versions (id, plan_id, deductible, oop_max, tier, seq, recorded_at) VALUES "
            "(3, 2, NULL, NULL, '', 4, ?)", (T,))
for i, (pid, kind, seq) in enumerate(((1, 'change', 1), (1, 'correction', 2), (2, 'change', 4)), 1):
    con.execute("INSERT INTO health_plan_operations (id, plan_id, kind, seq, recorded_at) VALUES (?, ?, ?, ?, ?)",
                (i, pid, kind, seq, T))
con.commit(); con.close()
import migrate
from sqlalchemy import text
if mode == 'missing_listed':           # an audit record that lists a row which isn't there
    d.init_db()
    con = sqlite3.connect(str(d.DB_PATH))
    # item 109's clock step marked done, as in any database recent enough to hold this record: the step rewrites stored
    # moments and runs before triggers are installed, so it is kept out of this scenario
    con.execute("INSERT INTO app_settings (key, value) VALUES (?, '1')", (migrate._CLOCK_FLAG,))
    con.execute("INSERT INTO health_plan_legacy_migration (migration_id, ran_at, schema_version, plans_seen, "
                "versions_seen, figures_created, max_plan_id, max_version_id, provenance_ids) VALUES "
                "(?, '2026-11-27 09:00:00.000000', 'x', 2, 3, 1, 2, 3, '[999]')", (d.PLAN_TERMS_MIGRATION_ID,))
    con.commit(); con.close()

def rows(q, *a):
    con = sqlite3.connect(str(d.DB_PATH))
    try:
        return [list(r) for r in con.execute(q, a)]
    except sqlite3.OperationalError:
        return None
    finally:
        con.close()

def collect():
    out = {'prov': rows("SELECT id, term_version_id, figure, source, origin, supporting_reading_id, "
                        "confirming_utterance_id FROM health_plan_figure_provenance ORDER BY id"),
           'audit': rows('SELECT migration_id, schema_version, plans_seen, versions_seen, figures_created, '
                         'max_plan_id, max_version_id, provenance_ids FROM health_plan_legacy_migration'),
           'plans': rows('SELECT * FROM health_plans ORDER BY id'),
           'versions': rows('SELECT * FROM health_plan_term_versions ORDER BY id'),
           'events': rows('SELECT COUNT(*) FROM health_plan_period_events'),
           'stored': rows("SELECT value FROM app_settings WHERE key = 'schema_version'"),
           'triggers': {r[0]: [r[1], r[2]] for r in (rows("SELECT name, tbl_name, sql FROM sqlite_master "
                                                          "WHERE type = 'trigger'") or [])},
           'tables': [r[0] for r in (rows("SELECT name FROM sqlite_master WHERE type = 'table'") or [])]}
    out['classification'] = d.health_table_classification(out['tables'])
    return out

def run():
    try:
        migrate.run_migration_if_needed()
        return None
    except Exception as e:
        return type(e).__name__ + ': ' + str(e)

res = {'from': version}
if mode == 'fail':
    orig = migrate._plan_terms_legacy_migration
    migrate._plan_terms_legacy_migration = lambda: orig(_fail_after=2)
    res['error'] = run()
    res['after_failure'] = collect()
    migrate._plan_terms_legacy_migration = orig
res['error_retry' if mode == 'fail' else 'error'] = run()
res['after'] = collect()
if mode == 'base' and res['after']['audit']:
    from core import health_plan as hp
    from core.database import HealthPlan, Person, AppSetting
    with d.db_session() as s:
        res['states'] = hp.states(s)
    con = sqlite3.connect(str(d.DB_PATH))
    refused = {}
    for t in ('health_plans', 'health_plan_term_versions', 'health_plan_figure_provenance', 'health_plan_legacy_migration'):
        for verb, q in (('update', f'UPDATE {t} SET id = id WHERE id = 1'), ('delete', f'DELETE FROM {t} WHERE id = 1')):
            try:
                con.execute(q); con.commit(); refused[f'{t} {verb}'] = False
            except sqlite3.DatabaseError as e:
                con.rollback(); refused[f'{t} {verb}'] = 'kept, never edited' in str(e)
    try:
        con.execute("INSERT INTO health_plan_legacy_migration (migration_id, ran_at, schema_version, plans_seen, "
                    "versions_seen, figures_created, max_plan_id, max_version_id, provenance_ids) VALUES "
                    "(?, '2026-11-27 10:00:00.000000', 'x', 0, 0, 0, 0, 0, '[]')", (d.PLAN_TERMS_MIGRATION_ID,))
        con.commit(); res['second_audit_refused'] = False
    except sqlite3.IntegrityError:
        con.rollback(); res['second_audit_refused'] = True
    con.close()
    res['refused'] = refused
    # A correction after the migration: the unchanged carried-over figure is copied forward with its own row, the new
    # one is the person's statement
    with d.db_session() as s:
        p = Person(display_name='S330 Mig Sam'); s.add(p); s.flush()
        s.add(AppSetting(key='speaker_person_id', value=str(p.id))); s.commit()
        v, problem = hp.correct_terms(s, s.get(HealthPlan, 1), {'oop_max': '7000', 'reason': 'S330 after migration'})
        s.commit()
        res['correction'] = problem
        res['state_after'] = hp.plan_state(s, s.get(HealthPlan, 1))
    res['after_correction'] = collect()
    # Start again at the earlier version: the migration finds its record and reconciles; nothing more is written
    con = sqlite3.connect(str(d.DB_PATH))
    con.execute("UPDATE app_settings SET value = 's330-older' WHERE key = 'schema_version'"); con.commit(); con.close()
    res['error_again'] = run()
    res['after_again'] = collect()
    # Correction-chain integrity (C1-C3) on this upgraded database's installed schema, by raw SQL and through the ORM
    from core.database import HealthPlanPeriodEvent
    chain = {}
    def raw_ins(i, pid, field, value, corrects):
        con = sqlite3.connect(str(d.DB_PATH))
        try:
            con.execute("INSERT INTO health_plan_period_events (id, plan_id, field, value, kind, corrects_event_id, "
                        "recorded_at) VALUES (?, ?, ?, ?, 'correction', ?, '2026-11-27 12:00:00.000000')",
                        (i, pid, field, value, corrects))
            con.commit(); return 'ok'
        except sqlite3.DatabaseError as e:
            con.rollback(); return str(e)
        finally:
            con.close()
    def orm_ins(pid, field, value, corrects):
        try:
            with d.db_session() as s:
                s.add(HealthPlanPeriodEvent(plan_id=pid, field=field, value=value, kind='correction',
                                            corrects_event_id=corrects)); s.commit()
            return 'ok'
        except Exception as e:
            return str(e)
    chain['e1'] = raw_ins(None, 1, 'end', '2025-06-15', None)
    e1 = rows('SELECT MAX(id) FROM health_plan_period_events')[0][0]
    chain['e2'] = raw_ins(None, 1, 'end', '2025-06-20', e1)
    e2 = rows('SELECT MAX(id) FROM health_plan_period_events')[0][0]
    n0 = rows('SELECT COUNT(*) FROM health_plan_period_events')[0][0]
    chain['raw_cross_plan'] = raw_ins(None, 2, 'end', '2025-12-31', e2)
    chain['raw_cross_field'] = raw_ins(None, 1, 'start', '2025-01-02', e2)
    chain['raw_missing'] = raw_ins(None, 1, 'end', '2025-06-21', 9999)
    chain['raw_self'] = raw_ins(e2 + 1, 1, 'end', '2025-06-21', e2 + 1)
    chain['raw_second_of_e1'] = raw_ins(None, 1, 'end', '2025-06-22', e1)
    chain['raw_second_first'] = raw_ins(None, 1, 'end', '2025-06-22', None)
    chain['orm_second_first'] = orm_ins(1, 'end', '2025-06-22', None)
    chain['orm_cross_plan'] = orm_ins(2, 'end', '2025-12-31', e2)
    chain['orm_missing'] = orm_ins(1, 'end', '2025-06-21', 9999)
    chain['orm_second_of_e1'] = orm_ins(1, 'end', '2025-06-22', e1)
    chain['refused_wrote_nothing'] = rows('SELECT COUNT(*) FROM health_plan_period_events')[0][0] == n0
    chain['e3'] = orm_ins(1, 'end', '2025-06-25', e2)          # correcting the latest correction succeeds
    with d.db_session() as s:
        p1 = s.get(HealthPlan, 1)
        chain['period'] = list(hp.plan_period(p1, s))
        chain['history'] = hp.period_history(s, p1)
    chain['links'] = rows('SELECT id, corrects_event_id FROM health_plan_period_events ORDER BY id')
    chain['installed'] = rows("SELECT name, tbl_name, sql FROM sqlite_master WHERE name IN "
                              "('gw_chain_health_plan_period_events_insert', 'ux_health_plan_period_events_corrects', "
                              "'ux_health_plan_period_events_first_correction')")
    res['chain'] = chain
if mode == 'stray':                    # a migrated row the record doesn't list
    con = sqlite3.connect(str(d.DB_PATH))
    con.execute("INSERT INTO health_plan_figure_provenance (term_version_id, figure, source, origin, recorded_at) "
                "VALUES (1, 'coinsurance', 'typed', 'migrated_legacy', '2026-11-27 11:00:00.000000')")
    con.execute("UPDATE app_settings SET value = 's330-older' WHERE key = 'schema_version'")
    con.commit(); con.close()
    before = collect()
    res['error_stray'] = run()
    res['after_stray'] = collect()
    res['before_stray'] = before
print(json.dumps(res, default=str))
"""


def _walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def _texts(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _texts(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _texts(v)


def run(ctx):
    """The plans are made in a disposable copy of the gate's database (Rob 2026-11-27): kept rows are never deleted, so
    they go with the file. The gate's own database is read for its triggers and its migration record."""
    from core import database as db
    from smoke_sections._disposable_db import disposable_database
    gate_path = db.DB_PATH

    def gate_counts():
        con = sqlite3.connect(str(gate_path))
        try:
            return [con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in PLAN_TABLES]
        finally:
            con.close()
    before = gate_counts()
    with disposable_database(ctx.TMP) as copy_path:
        _run(ctx, gate_path)
    ctx.check(f's330 the disposable database: every row this section made went with the file - the gate\'s own plan '
              f'tables are as they were ({before}), the copy is gone, and the app points at the gate\'s database again',
              gate_counts() == before and not copy_path.exists() and db.DB_PATH == gate_path)


def _run(ctx, gate_path):
    check, c, H, HJ, BASE = ctx.check, ctx.c, ctx.H, ctx.HJ, ctx.BASE
    from sqlalchemy import event, text
    from core import database as db, health_plan as hp
    from core.database import (AppSetting, HealthPlan, HealthPlanCopay, HealthPlanFigureProvenance,
                               HealthPlanLegacyMigration, HealthPlanOperation, HealthPlanPeriodEvent, HealthPlanReading,
                               HealthPlanStatusEvent,
                               HealthPlanTermVersion, Party, Person, Utterance, db_session)
    post = lambda path, body: c.post(path, headers=HJ, data=json.dumps(body))
    data = lambda r: (r.get_json() or {}).get('data')
    errtext = lambda r: (r.get_json() or {}).get('error') or ''
    responses = []

    def P(path, body):
        r = post(path, body)
        responses.append(r.get_json())
        return r

    def plan_of(st, pid):
        return next(p for p in st['plans'] if p['id'] == pid)

    def raw(q, *a):
        con = sqlite3.connect(str(db.DB_PATH))
        try:
            return [tuple(r) for r in con.execute(q, a)]
        finally:
            con.close()

    def counts(tables):
        return {t: raw(f'SELECT COUNT(*) FROM {t}')[0][0] for t in tables}

    y = date.today().year - 4                 # the section's plans are years in the past: none is "current"
    A0, A1 = f'{y}-01-01', f'{y}-12-31'

    with db_session() as s:
        s.query(AppSetting).filter_by(key='speaker_person_id').delete()
        s.commit()
    check('s330 the disposable copy starts with no plan (every section that adds one runs on its own copy)',
          raw('SELECT COUNT(*) FROM health_plans')[0][0] == 0)

    # ── H2-4: every term entry is a person's statement ──
    n409 = [post('/api/accounts/health-plans', {'name': 'S330 Nobody', 'effective_from': A0}).status_code]
    with db_session() as s:
        nothing = s.query(HealthPlan).count() == 0 and s.query(HealthPlanTermVersion).count() == 0
    post('/api/accounts/speaker', {'name': 'S330 Sam'})
    with db_session() as s:
        sam_party = s.query(Party).join(Person, Person.id == Party.person_id).filter(Person.display_name == 'S330 Sam').first().id

    # ── S6: blank is unknown ──
    other = {t: raw(f'SELECT COUNT(*) FROM {t}')[0][0] for t in OTHER_TABLES}
    r = P('/api/accounts/health-plans', {'name': 'S330 Maple', 'effective_from': A0, 'effective_to': A1,
                                         'deductible': '2000', 'oop_max': '8000', 'coinsurance': '',
                                         'copays': [{'label': 'Specialist visit', 'amount': '50',
                                                     'deductible_takes_all': 'waived'},
                                                    {'label': 'Urgent care', 'amount': '',
                                                     'deductible_takes_all': 'still_due'},
                                                    {'label': 'Primary care', 'amount': '25'}]})
    st = data(r)
    pa = next(p for p in st['plans'] if p['name'] == 'S330 Maple')
    A = pa['id']
    with db_session() as s:
        vA1 = hp.current_terms(s, A)
        cps1 = {c.label: c for c in hp._copays_of(s, vA1.id)}
        prov1 = hp._provenance(s, vA1.id)
        S6 = (vA1.coinsurance is None and cps1['Urgent care'].amount is None
              and 'coinsurance' not in prov1 and f'copay:{cps1["Urgent care"].id}' not in prov1)
        vA1_id, copay_ids1 = vA1.id, {k: v.id for k, v in cps1.items()}
    check('s330 H2-4 no one answering, no plan: a 409, and nothing written', n409 == [409] and nothing)
    check('s330 S6 coinsurance left blank and a copay amount left blank are stored as unknown (NULL), with no provenance '
          'row, and shown as "not entered"', r.status_code == 200 and S6
          and next(t for t in pa['terms'] if t['name'] == 'coinsurance')['shown'] == hp.NOT_ENTERED
          and next(c for c in pa['copays'] if c['label'] == 'Urgent care')['shown'] == hp.NOT_ENTERED)
    r2 = P('/api/accounts/health-plans', {'name': 'S330 Bare', 'effective_from': f'{y - 1}-01-01',
                                          'effective_to': f'{y - 1}-12-31'})
    B0 = next(p for p in data(r2)['plans'] if p['name'] == 'S330 Bare')
    check('s330 S6 a plan with no copays and no coinsurance: none entered, nothing invented',
          B0['copays'] == [] and B0['coinsurance'] is None and all(t['value'] is None for t in B0['terms']))

    # ── X5: call 1's answer, stored and versioned ──
    ans1 = {c['label']: c['deductible_takes_all'] for c in pa['copays']}
    rc = P(f'/api/accounts/health-plans/{A}/terms', {'mode': 'correction', 'reason': 'S330 the summary says still due',
                                                    'copays': [{'label': 'Specialist visit', 'amount': '50',
                                                                'deductible_takes_all': 'still_due'},
                                                               {'label': 'Urgent care', 'amount': '',
                                                                'deductible_takes_all': 'still_due'},
                                                               {'label': 'Primary care', 'amount': '25'}]})
    pa2 = plan_of(data(rc), A)
    with db_session() as s:
        old_ans = {c.label: c.deductible_takes_all for c in hp._copays_of(s, vA1_id)}
        vA2 = hp.current_terms(s, A)
        new_ans = {c.label: c.deductible_takes_all for c in hp._copays_of(s, vA2.id)}
        vA2_id = vA2.id
    check('s330 X5 call 1\'s answer: blank, waived and still due are each stored as said (NULL, waived, still_due)',
          ans1 == {'Specialist visit': 'waived', 'Urgent care': 'still_due', 'Primary care': None}
          and next(c for c in pa['copays'] if c['label'] == 'Primary care')['answer'] == hp.NOT_SAID
          and next(c for c in pa['copays'] if c['label'] == 'Specialist visit')['answer'] == 'Waived')
    check('s330 X5 a correction versions the answer: the new version says still due, the old version still says waived',
          rc.status_code == 200 and vA2_id != vA1_id and old_ans['Specialist visit'] == 'waived'
          and new_ans['Specialist visit'] == 'still_due'
          and any(c['label'] == 'Specialist visit' and c['deductible_takes_all'] == 'waived'
                  for v in pa2['earlier_versions'] for c in v['copays']))

    # ── X6: a corrected copay keeps the old figure, the reason and when ──
    before_rows = raw('SELECT * FROM health_plan_copays WHERE term_version_id IN (?, ?) ORDER BY id', vA1_id, vA2_id)
    rc = P(f'/api/accounts/health-plans/{A}/terms', {'mode': 'correction', 'reason': 'S330 it was always $60',
                                                    'coinsurance': '20',
                                                    'copays': [{'label': 'Specialist visit', 'amount': '60',
                                                                'deductible_takes_all': 'still_due'},
                                                               {'label': 'Urgent care', 'amount': '',
                                                                'deductible_takes_all': 'still_due'}]})
    pa3 = plan_of(data(rc), A)
    with db_session() as s:
        vA3 = hp.current_terms(s, A)
        vA3_id = vA3.id
        now_cp = {c.label: c.amount for c in hp._copays_of(s, vA3.id)}
        v2 = s.get(HealthPlanTermVersion, vA2_id)
        v3 = s.get(HealthPlanTermVersion, vA3_id)
        kept = (v3.reason == 'S330 it was always $60' and v3.recorded_at is not None and v2.recorded_at is not None)
    after_rows = raw('SELECT * FROM health_plan_copays WHERE term_version_id IN (?, ?) ORDER BY id', vA1_id, vA2_id)
    ev = pa3['earlier_versions']
    pa3_seq = lambda _p: v3.seq
    check('s330 X6 a corrected copay: the new version has $60.00, the earlier versions keep $50.00 with their recorded '
          'dates, the correction keeps its reason and when; "left out" (Primary care) is a copay not carried, never a '
          'deleted row',
          rc.status_code == 200 and now_cp == {'Specialist visit': 60.0, 'Urgent care': None} and kept
          and before_rows == after_rows and len(before_rows) == 6
          and ev[0]['copays'][0]['shown'] == '$50.00' and ev[0]['recorded'] and ev[0]['seq'] < pa3_seq(pa3)
          and next(c for c in pa3['copays'] if c['label'] == 'Specialist visit')['shown'] == '$60.00'
          and not any(c['label'] == 'Primary care' for c in pa3['copays'])
          and any(c['label'] == 'Primary care' for c in ev[0]['copays']))

    # ── X47: a change of terms on a date leaves the past byte-for-byte unchanged ──
    def snapshot(pid):
        vids = [r[0] for r in raw('SELECT id FROM health_plan_term_versions WHERE plan_id = ?', pid)]
        q = ','.join('?' * len(vids))
        return {'plan': raw('SELECT * FROM health_plans WHERE id = ?', pid),
                'versions': raw('SELECT * FROM health_plan_term_versions WHERE plan_id = ? ORDER BY id', pid),
                'copays': raw(f'SELECT * FROM health_plan_copays WHERE term_version_id IN ({q}) ORDER BY id', *vids),
                'prov': raw(f'SELECT * FROM health_plan_figure_provenance WHERE term_version_id IN ({q}) ORDER BY id',
                            *vids),
                'ops': raw('SELECT * FROM health_plan_operations WHERE plan_id = ? ORDER BY id', pid),
                'readings': raw('SELECT * FROM health_plan_readings WHERE plan_id = ? ORDER BY id', pid)}
    rr = P(f'/api/accounts/health-plans/{A}/readings', {'deductible_met': '400', 'as_of': f'{y}-03-01'})
    snapA = snapshot(A)
    viewA = plan_of(data(c.get('/api/accounts/health-plans', headers=H)), A)
    other_before = counts(OTHER_TABLES)
    rch = P(f'/api/accounts/health-plans/{A}/terms', {'mode': 'change', 'from': f'{y}-07-01', 'deductible': '2500',
                                                     'oop_max': '9000', 'coinsurance': '20'})
    stc = data(rch)
    A2 = next(p['id'] for p in stc['plans'] if p['name'] == 'S330 Maple' and p['id'] != A)
    viewA_after = plan_of(stc, A)
    newA2 = plan_of(stc, A2)
    snapA_after = snapshot(A)
    with db_session() as s:
        evs = s.query(HealthPlanPeriodEvent).filter_by(plan_id=A).all()
        end_ev = [(e.field, e.value, e.kind, e.operation_id is not None, e.utterance_id is not None) for e in evs]
        row = s.get(HealthPlan, A)
        row_dates = (row.effective_from, row.effective_to)
    same = lambda a, b, keys: all(a[k] == b[k] for k in keys)
    check('s330 X47 a change of terms leaves every earlier version, copay, provenance, operation, reading and the plan '
          'row byte-for-byte unchanged, read from the database', rch.status_code == 200 and snapA_after['plan'] == snapA['plan']
          and all(snapA_after[k] == snapA[k] for k in ('versions', 'copays', 'prov', 'readings'))
          and snapA_after['ops'][:len(snapA['ops'])] == snapA['ops'] and len(snapA_after['ops']) == len(snapA['ops']) + 1)
    check('s330 X47 the terms in force on an earlier date read back exactly as before (figures, copays, sources, '
          'earlier versions, readings)', same(viewA, viewA_after, ('terms', 'copays', 'earlier_versions', 'readings',
                                                                    'deductible', 'oop_max', 'coinsurance', 'lines')))
    check('s330 X47 under fix A the end comes from health_plan_period_events: one "end" event of kind "change", with its '
          'operation and statement; the row keeps the dates as first entered; the period reads to the day before',
          end_ev == [('end', f'{y}-06-30', 'change', True, True)] and row_dates == (A0, A1)
          and viewA_after['to'] == f'{y}-06-30' and newA2['from'] == f'{y}-07-01' and newA2['to'] == A1)
    check('s330 X6 a change starts a new period: a new plan from the date, with the new figures, and the copays copied '
          'forward as new rows of its own version',
          newA2['deductible'] == 2500 and [c['label'] for c in newA2['copays']] == ['Specialist visit', 'Urgent care']
          and all(c['id'] not in [x['id'] for x in viewA_after['copays']] for c in newA2['copays']))

    # ── X48: no record fills another ──
    check(f's330 X48 R2-2 a change of terms changed no bill, statement, EOB or reading row ({other_before})',
          counts(OTHER_TABLES) == other_before)
    ops = []

    def op(name, fn):
        b = counts(OTHER_TABLES)
        r = fn()
        ops.append((name, getattr(r, 'status_code', None), b == counts(OTHER_TABLES)))
        return r
    op('add', lambda: P('/api/accounts/health-plans', {'name': 'S330 Cedar', 'effective_from': f'{y - 2}-01-01',
                                                        'effective_to': f'{y - 2}-12-31', 'deductible': '1000',
                                                        'copays': [{'label': 'ER', 'amount': '150'}]}))
    C = next(p['id'] for p in data(c.get('/api/accounts/health-plans', headers=H))['plans'] if p['name'] == 'S330 Cedar')
    op('correction', lambda: P(f'/api/accounts/health-plans/{C}/terms', {'mode': 'correction', 'deductible': '1100'}))
    op('date', lambda: P(f'/api/accounts/health-plans/{C}/dates', {'field': 'end', 'value': f'{y - 2}-11-30'}))
    plan_before = counts(PLAN_TABLES)
    stmt = lambda body: post('/api/medical-bills/statement', {'provider': 'S330 Lakeside Clinic', 'account_number': 'S330-1',
                                                              **body})
    stmt({'source': 'insurer', 'statement_date': f'{y}-03-10', 'amount': 60, 'service_from': f'{y}-02-01',
          'service_to': f'{y}-02-01'})
    bills = data(c.get('/api/medical-bills', headers=H))['bills']
    E = next(x['id'] for b in bills if b['provider'] == 'S330 Lakeside Clinic' for x in b['statements'] if x['source'] == 'insurer')
    rl = post('/api/medical-bills/eob-lines', {'statement_id': E, 'copay': '50.00', 'your_share': '50.00'})
    plan_after = counts(PLAN_TABLES)
    check(f's330 X48 R2-2 adding a plan, correcting its terms and correcting a date each changed no bill, statement, EOB '
          f'or reading row ({ops})', [o[1] for o in ops] == [200, 200, 200] and all(o[2] for o in ops))
    check('s330 X48 R2-2 an EOB line with a copay creates no plan term, copay or provenance: every plan table\'s count '
          'is unchanged', rl.status_code == 200 and plan_before == plan_after)

    # ── X50: validation ──
    vbefore = counts(PLAN_TABLES)
    bad = {
        'a negative copay': {'copays': [{'label': 'Lab', 'amount': '-5'}]},
        'a negative coinsurance': {'coinsurance': '-1'},
        'coinsurance over 100%': {'coinsurance': '100.01'},
        'a coinsurance of three decimals': {'coinsurance': '20.125'},
        'a copay of three decimals': {'copays': [{'label': 'Lab', 'amount': '50.005'}]},
        'a deductible of three decimals': {'deductible': '1000.125'},
        'a copay with no label': {'copays': [{'label': '  ', 'amount': '40'}]},
        'two copays with one label': {'copays': [{'label': 'Lab', 'amount': '40'}, {'label': ' lab ', 'amount': '45'}]},
        'an answer that isn\'t one of the three': {'copays': [{'label': 'Lab', 'amount': '40',
                                                              'deductible_takes_all': 'maybe'}]},
    }
    got = {k: post(f'/api/accounts/health-plans/{C}/terms', {'mode': 'correction', **b}) for k, b in bad.items()}
    got['a new plan with a negative copay'] = post('/api/accounts/health-plans', {
        'name': 'S330 Bad', 'effective_from': f'{y + 20}-01-01', 'copays': [{'label': 'Lab', 'amount': '-1'}]})
    check(f's330 X50 each is refused with a reason, and nothing is written ({sorted(k for k, r in got.items() if r.status_code != 400)})',
          all(r.status_code == 400 and errtext(r) for r in got.values()) and counts(PLAN_TABLES) == vbefore)
    ok100 = post(f'/api/accounts/health-plans/{C}/terms', {'mode': 'correction', 'coinsurance': '100'})
    ok0 = post(f'/api/accounts/health-plans/{C}/terms', {'mode': 'correction', 'coinsurance': '0'})
    check('s330 X50 the edges are allowed: 0% and 100% coinsurance, two decimal places',
          ok100.status_code == 200 and ok0.status_code == 200
          and plan_of(data(ok0), C)['coinsurance'] == 0.0)

    # ── X52: H2-5, no two plans ever cover one date ──
    # A (y-01-01 .. y-06-30), A2 (y-07-01 .. y-12-31), Cedar (y-2-01-01 .. y-2-11-30), Bare (y-1-01-01 .. y-1-12-31)
    B = B0['id']
    pbefore = counts(PLAN_TABLES + ('utterances',))
    attempts = {
        'extending an end into the next plan': (A, {'field': 'end', 'value': f'{y}-08-31'}),
        'moving a start into the previous plan': (A2, {'field': 'start', 'value': f'{y}-06-01'}),
        'correcting an open end over a later plan': (B, {'field': 'end', 'value': ''}),
        'correcting a start back over an earlier plan': (B, {'field': 'start', 'value': f'{y - 2}-06-01'}),
        'correcting an end forward over a later plan': (C, {'field': 'end', 'value': f'{y - 1}-02-01'}),
    }
    res = {k: post(f'/api/accounts/health-plans/{pid}/dates', b) for k, (pid, b) in attempts.items()}
    res['a change of terms on a date after the plan ends'] = post(f'/api/accounts/health-plans/{A}/terms', {
        'mode': 'change', 'from': f'{y}-08-01', 'deductible': '1'})
    res['a new plan over a corrected period'] = post('/api/accounts/health-plans', {
        'name': 'S330 Overlap', 'effective_from': f'{y}-06-15', 'effective_to': f'{y}-06-20'})
    check(f's330 X52 H2-5 every attempt to make two plans cover one date is refused, naming the other plan, and nothing '
          f'is written ({ {k: r.status_code for k, r in res.items()} })',
          all(r.status_code == 400 for r in res.values())
          and all('already covers' in errtext(r) for k, r in res.items() if k != 'a change of terms on a date after the plan ends')
          and counts(PLAN_TABLES + ('utterances',)) == pbefore)
    with db_session() as s:
        periods = sorted(hp.plan_period(p, s) for p in s.query(HealthPlan).all())
    check(f's330 X52 the derived periods of every plan share no date ({periods})',
          all((a[1] or '9999-12-31') < b[0] for a, b in zip(periods, periods[1:])))

    # ── X53: a wrong end date corrected ──
    row_before = raw('SELECT * FROM health_plans WHERE id = ?', B)
    r1 = P(f'/api/accounts/health-plans/{B}/dates', {'field': 'end', 'value': f'{y - 1}-06-30', 'reason': 'S330 typo'})
    r2_ = P(f'/api/accounts/health-plans/{B}/dates', {'field': 'end', 'value': f'{y - 1}-09-30'})
    with db_session() as s:
        bev = [(e.id, e.field, e.value, e.kind, e.corrects_event_id) for e in
               s.query(HealthPlanPeriodEvent).filter_by(plan_id=B).order_by(HealthPlanPeriodEvent.id).all()]
    stB = plan_of(data(r2_), B)
    today_says = hp.day(date.today().isoformat())
    want = (f'End date entered as {hp.day(f"{y - 1}-12-31")}; corrected to {hp.day(f"{y - 1}-06-30")} on {today_says} '
            f'(as you said); corrected to {hp.day(f"{y - 1}-09-30")} on {today_says} (as you said).')
    check('s330 X53 a wrong end date corrected: both events kept, the first superseding the date as first entered and '
          'the second naming the first; the derived period uses the newest; the history shows each; the row unchanged',
          r1.status_code == 200 and r2_.status_code == 200 and len(bev) == 2
          and bev[0][1:] == ('end', f'{y - 1}-06-30', 'correction', None)
          and bev[1][1:] == ('end', f'{y - 1}-09-30', 'correction', bev[0][0])
          and stB['to'] == f'{y - 1}-09-30' and stB['period_history'] == [want]
          and raw('SELECT * FROM health_plans WHERE id = ?', B) == row_before)
    check('s330 X53 a correction to the date already on record is refused', post(
        f'/api/accounts/health-plans/{B}/dates', {'field': 'end', 'value': f'{y - 1}-09-30'}).status_code == 400)

    # ── X54: §3A, provenance for every figure ──
    def prov_audit():
        problems = []
        with db_session() as s:
            for v in s.query(HealthPlanTermVersion).all():
                prov = s.query(HealthPlanFigureProvenance).filter_by(term_version_id=v.id).all()
                byfig = {}
                for p in prov:
                    byfig.setdefault(p.figure, []).append(p)
                want = {k for k in hp.FIGURES if getattr(v, k) is not None}
                want |= {f'copay:{cp.id}' for cp in hp._copays_of(s, v.id) if cp.amount is not None}
                if set(byfig) != want or any(len(x) != 1 for x in byfig.values()):
                    problems.append(f'version {v.id}: figures {sorted(want)}, provenance {sorted(byfig)}')
                for p in prov:
                    if p.source not in ('typed', 'sbc') or p.origin not in ('household', 'migrated_legacy'):
                        problems.append(f'provenance {p.id}: source {p.source}, origin {p.origin}')
                    if p.origin == 'household':
                        u = s.get(Utterance, p.confirming_utterance_id) if p.confirming_utterance_id else None
                        if u is None or s.get(Party, u.origin_party_id) is None:
                            problems.append(f'provenance {p.id}: no confirming statement with a speaker')
                    elif p.confirming_utterance_id is not None:
                        problems.append(f'provenance {p.id}: a carried-over figure names a statement')
                    if p.source == 'typed' and p.supporting_reading_id is not None:
                        problems.append(f'provenance {p.id}: typed, yet names a document')
        return problems
    problems = prov_audit()
    with db_session() as s:
        p2 = hp._provenance(s, vA2_id)
        p1 = hp._provenance(s, vA1_id)
        cp1 = {c.label: c.id for c in hp._copays_of(s, vA1_id)}
        cp2 = {c.label: c.id for c in hp._copays_of(s, vA2_id)}
        copied = (p2['deductible'].id != p1['deductible'].id
                  and p2['deductible'].confirming_utterance_id == p1['deductible'].confirming_utterance_id
                  and p2[f'copay:{cp2["Primary care"]}'].confirming_utterance_id
                  == p1[f'copay:{cp1["Primary care"]}'].confirming_utterance_id)
        # the Specialist visit's answer changed in version 2: it is the person's statement now, not a copy
        restated = (p2[f'copay:{cp2["Specialist visit"]}'].confirming_utterance_id
                    != p1[f'copay:{cp1["Specialist visit"]}'].confirming_utterance_id)
        speaker = {s.get(Utterance, p.confirming_utterance_id).origin_party_id for p in p1.values()}
    shownA = plan_of(data(c.get('/api/accounts/health-plans', headers=H)), A)
    check(f's330 X54 every stored figure of every version has exactly one provenance row, answering who (a statement '
          f'with a speaker), which document (none: typed) and confirmed; a blank has none ({problems[:3]})', not problems)
    check('s330 X54 a figure copied forward gets its own row pointing to the same statement; an edited one points to '
          'the new statement; the speaker is the answering person',
          copied and restated and speaker == {sam_party})
    check('s330 X54/§5 each figure is shown with its kind, its source and the date recorded',
          all(t['kind'] == hp.PERSON and t['source'].startswith('Typed by S330 Sam, from your own documents.')
              and t['recorded'] for t in shownA['terms'] if t['value'] is not None)
          and all(cp['source'] and cp['recorded'] for cp in shownA['copays'] if cp['value'] is not None))
    gate_con = sqlite3.connect(str(gate_path))
    try:
        gate_missing = gate_con.execute(
            "SELECT COUNT(*) FROM health_plan_term_versions v WHERE (v.deductible IS NOT NULL AND NOT EXISTS (SELECT 1 "
            "FROM health_plan_figure_provenance p WHERE p.term_version_id = v.id AND p.figure = 'deductible')) OR "
            "(v.oop_max IS NOT NULL AND NOT EXISTS (SELECT 1 FROM health_plan_figure_provenance p WHERE "
            "p.term_version_id = v.id AND p.figure = 'oop_max'))").fetchone()[0]
        gate_audit = gate_con.execute('SELECT migration_id, figures_created FROM health_plan_legacy_migration').fetchall()
    finally:
        gate_con.close()
    check(f's330 X54 the gate\'s own database: no stored figure without provenance, and the §7A migration recorded once '
          f'({gate_audit})', gate_missing == 0 and len(gate_audit) == 1 and gate_audit[0][0] == db.PLAN_TERMS_MIGRATION_ID)

    # ── X49: R2-1, terms never an amount owed ──
    allst = data(c.get('/api/accounts/health-plans', headers=H))
    responses.append(allst)
    keys = {k for o in responses for d_ in _walk(o) for k in d_}
    said = ' '.join(t for o in responses for t in _texts(o))
    app = ctx.app_src
    block = app.split('// ── Item 87: the health plan')[1].split('// ── Item 88: the health reserve')[0]
    words = ' '.join([hp.HELP, hp.HEADING, hp.CALL_1, hp.NOT_SAID, hp.LEGACY_SOURCE, *hp.TEACH.values(),
                      *hp.ANSWERS.values(), block])
    hits = sorted({m.group(0) for m in OWE.finditer(said + ' ' + words)} | {p for p in H5 if p in (said + words).lower()})
    check(f's330 X49 R2-1 no plan route response carries an amount owed - no such field, no such words ({hits})',
          not any(re.search(r'owe|liab|responsib|amount_due', k, re.I) for k in keys) and not hits)
    check('s330 §5 the card: the heading "Your plan\'s terms, as you entered them", each figure\'s source and date, '
          'call 1\'s question, coinsurance and copays with teaching text, and a link to earlier versions',
          allst['heading'] == "Your plan's terms, as you entered them" and 'p.heading' in block
          and 'Earlier versions of these terms' in block and 'x.source' in block and 'Coinsurance (%)' in block
          and "tip('copays')" in block and 'call_1' in block and 'Correct a date' in block
          and "_asSpeaker(() => API.post(path, body))" in block
          and all('doesn\'t check it against your plan' in t for t in hp.TEACH.values()))

    # ── §8 A1: "This plan ended" - then the next plan; time with no plan said, never guessed ──
    w = y - 8
    plans_named = lambda st, name: [p for p in st['plans'] if p['name'] == name]
    rD = P('/api/accounts/health-plans', {'name': 'S330 Work Plan', 'effective_from': f'{w}-01-01',
                                          'effective_to': f'{w}-12-31', 'deductible': '1500'})
    D = plans_named(data(rD), 'S330 Work Plan')[0]['id']
    rowD = raw('SELECT * FROM health_plans WHERE id = ?', D)
    before_end = counts(PLAN_TABLES + ('utterances',))
    refusals = {
        'after the end already on record': post(f'/api/accounts/health-plans/{D}/end', {'date': f'{w + 1}-01-15'}),
        'before the plan began': post(f'/api/accounts/health-plans/{D}/end', {'date': f'{w - 1}-12-31'}),
        'on the end already on record': post(f'/api/accounts/health-plans/{D}/end', {'date': f'{w}-12-31'}),
        'a reason not offered': post(f'/api/accounts/health-plans/{D}/end', {'date': f'{w}-06-30', 'why': 'fired'}),
        'a note over 500 characters': post(f'/api/accounts/health-plans/{D}/end', {'date': f'{w}-06-30', 'note': 'x' * 501}),
        'no date': post(f'/api/accounts/health-plans/{D}/end', {}),
    }
    check(f's330 A1 an ending can\'t extend the plan or overlap: after its end, before its start, on its end, an '
          f'unoffered reason, a long note or no date is refused, and nothing is written ({ {k: r.status_code for k, r in refusals.items()} })',
          all(r.status_code == 400 and errtext(r) for r in refusals.values())
          and counts(PLAN_TABLES + ('utterances',)) == before_end)
    rE = P(f'/api/accounts/health-plans/{D}/end', {'date': f'{w}-06-30', 'why': 'retired', 'note': 'S330 retired in June'})
    stE = data(rE)
    pD = plan_of(stE, D)
    with db_session() as s:
        evD = [(e.field, e.value, e.kind, e.reason, e.note, e.corrects_event_id) for e in hp._period_events(s, D)]
    today_says = hp.day(date.today().isoformat())
    check('s330 A1 "This plan ended": an end event of kind change with its reason and note; the period ends that day; '
          'the history says so; the plan row as first entered',
          rE.status_code == 200 and evD == [('end', f'{w}-06-30', 'change', 'retired', 'S330 retired in June', None)]
          and pD['to'] == f'{w}-06-30' and raw('SELECT * FROM health_plans WHERE id = ?', D) == rowD
          and pD['period_history'] == [f'End date entered as {hp.day(f"{w}-12-31")}; ended on {hp.day(f"{w}-06-30")} '
                                       f'(retired), recorded on {today_says} (as you said): \'S330 retired in June\'.'])
    rN = P('/api/accounts/health-plans', {'name': 'S330 Medicare', 'effective_from': f'{w}-08-01',
                                          'effective_to': f'{w}-12-31', 'deductible': '240'})
    stN = data(rN)
    E_ = plans_named(stN, 'S330 Medicare')[0]['id']
    gap = f'{hp.NO_PLAN}: {hp.day(f"{w}-07-01")} to {hp.day(f"{w}-07-31")}.'
    check(f's330 A1 after the ending, "Add the next plan" works, and the time with no plan reads "{gap}"',
          rN.status_code == 200 and gap in [g_['sentence'] for g_ in stN['gaps']]
          and hp.NO_PLAN == 'No plan on record for these dates')

    # ── §8 A2: "Remove this plan", and restore ──
    yy = date.today().year
    rG = P('/api/accounts/health-plans', {'name': 'S330 Current Plan', 'effective_from': f'{yy}-01-01',
                                          'effective_to': f'{yy}-12-31', 'oop_max': '6000', 'deductible': '1200'})
    G = plans_named(data(rG), 'S330 Current Plan')[0]['id']
    reserve = lambda: data(c.get('/api/accounts/health-reserve', headers=H))
    res_before, cur_before = reserve(), data(c.get('/api/accounts/health-plans', headers=H))['current']
    with db_session() as s:
        at_before = getattr(hp.plan_at(s, date.today()), 'id', None)
    rowG = raw('SELECT * FROM health_plans WHERE id = ?', G)
    rR = P(f'/api/accounts/health-plans/{G}/remove', {'note': 'S330 entered by mistake'})
    stR = data(rR)
    res_after = reserve()
    from core import health_documents as hd
    with db_session() as s:
        at_after = hp.plan_at(s, date.today())
        exported = [x['id'] for x in hp.export_rows(s)]
        docs_plan = hp.states(s)['current']
    removed = next((x for x in stR['removed'] if x['id'] == G), {})
    check('s330 A2 a removed plan is gone everywhere listed: the card\'s plans and current plan (which the facts strip '
          'reads), the reserve target, the plan-year figures, plan_at and the export - and the row is not deleted',
          rR.status_code == 200 and cur_before and cur_before['id'] == G and at_before == G
          and res_before.get('target') == 6000 and res_after.get('target') is None
          and stR['current'] is None and not any(p['id'] == G for p in stR['plans']) and at_after is None
          and G not in exported and docs_plan is None and raw('SELECT * FROM health_plans WHERE id = ?', G) == rowG)
    check('s330 A2 it stays in the history: "Removed on [date] (as you said)" with the note',
          removed.get('history') == [f'Removed on {today_says} (as you said): \'S330 entered by mistake\'.'])
    nb = counts(PLAN_TABLES + ('utterances',))
    blocked = {'terms': post(f'/api/accounts/health-plans/{G}/terms', {'mode': 'correction', 'deductible': '1'}),
               'dates': post(f'/api/accounts/health-plans/{G}/dates', {'field': 'end', 'value': f'{yy}-11-30'}),
               'end': post(f'/api/accounts/health-plans/{G}/end', {'date': f'{yy}-11-30'}),
               'reading': post(f'/api/accounts/health-plans/{G}/readings', {'deductible_met': '1'}),
               'removed twice': post(f'/api/accounts/health-plans/{G}/remove', {})}
    check('s330 A2 a removed plan takes no change until restored, and nothing is written',
          all(r.status_code == 400 for r in blocked.values()) and counts(PLAN_TABLES + ('utterances',)) == nb
          and errtext(blocked['terms']) == hp.REMOVED_STEP)
    rF = P('/api/accounts/health-plans', {'name': 'S330 Replacement', 'effective_from': f'{yy}-03-01',
                                          'effective_to': f'{yy}-12-31'})
    F = plans_named(data(rF), 'S330 Replacement')[0]['id']
    nb = counts(PLAN_TABLES + ('utterances',))
    rBad = post(f'/api/accounts/health-plans/{G}/restore', {})
    check('s330 A2 a removed plan takes part in no overlap check (a plan on its dates is added), and its restore is '
          'refused while that plan covers its dates, naming it, with nothing written',
          rF.status_code == 200 and rBad.status_code == 400 and '"S330 Replacement"' in errtext(rBad)
          and counts(PLAN_TABLES + ('utterances',)) == nb)
    P(f'/api/accounts/health-plans/{F}/remove', {})
    rOk = P(f'/api/accounts/health-plans/{G}/restore', {'note': 'S330 it was right after all'})
    stOk = data(rOk)
    with db_session() as s:
        sts_ = [(e.status, e.note) for e in s.query(HealthPlanStatusEvent).filter_by(plan_id=G).order_by(HealthPlanStatusEvent.id)]
    check('s330 A2 once the other plan is removed, the restore works: the plan is current again, the reserve target '
          'is back, and the history keeps both events',
          rOk.status_code == 200 and stOk['current'] and stOk['current']['id'] == G and reserve().get('target') == 6000
          and sts_ == [('removed', 'S330 entered by mistake'), ('restored', 'S330 it was right after all')]
          and plan_of(stOk, G)['period_history'][-2:] == [
              f'Removed on {today_says} (as you said): \'S330 entered by mistake\'.',
              f'Restored on {today_says} (as you said): \'S330 it was right after all\'.'])
    check('s330 A2 nothing the person sees says "delete": the card says "Remove this plan"',
          'Remove this plan' in ctx.app_src.split('// ── Item 87: the health plan')[1].split('// ── Item 88')[0]
          and not re.search(r'\bdelete', ctx.app_src.split('// ── Item 87: the health plan')[1].split('// ── Item 88')[0], re.I))

    # ── X46: every forbidden path, against each newly protected table ──
    with db_session() as s:
        rid = {
            'health_plans': (HealthPlan, A, 'effective_to', '2099-12-31'),
            'health_plan_term_versions': (HealthPlanTermVersion, vA1_id, 'deductible', 1.0),
            'health_plan_readings': (HealthPlanReading, s.query(HealthPlanReading).filter_by(plan_id=A).first().id,
                                     'deductible_met', 1.0),
            'health_plan_operations': (HealthPlanOperation, s.query(HealthPlanOperation).filter_by(plan_id=A).first().id,
                                       'kind', 'changed'),
            'health_plan_copays': (HealthPlanCopay, copay_ids1['Specialist visit'], 'amount', 1.0),
            'health_plan_figure_provenance': (HealthPlanFigureProvenance, p1['deductible'].id, 'source', 'sbc'),
            'health_plan_period_events': (HealthPlanPeriodEvent, bev[0][0], 'value', '2099-01-01'),
            'health_plan_legacy_migration': (HealthPlanLegacyMigration, s.query(HealthPlanLegacyMigration).first().id,
                                             'plans_seen', 99),
            'health_plan_status_events': (HealthPlanStatusEvent, s.query(HealthPlanStatusEvent).first().id,
                                          'status', 'restored'),
        }
    check('s330 X46 the registry protects every plan table, each with a model',
          set(PLAN_TABLES) <= set(db.IMMUTABLE_HEALTH_TABLES) and set(PLAN_TABLES) <= set(db._KEPT_MODELS)
          and set(rid) == set(PLAN_TABLES))

    def raw_row(table, i):
        return raw(f'SELECT * FROM {table} WHERE id = ?', i)

    def refused(fn):
        try:
            with db_session() as s:
                fn(s)
                s.commit()
            return False, ''
        except Exception as e:          # noqa: BLE001 - every refusal is the point
            return True, str(e)

    for table, (M, i, col, val) in rid.items():
        row_before = raw_row(table, i)
        sql_val = repr(val) if isinstance(val, str) else val
        paths = {
            'an ORM attribute edit': lambda s: setattr(s.get(M, i), col, val),
            'a bulk query.update': lambda s: s.query(M).filter(M.id == i).update({col: val}, synchronize_session=False),
            'session.delete': lambda s: s.delete(s.get(M, i)),
            'a bulk query.delete': lambda s: s.query(M).filter(M.id == i).delete(synchronize_session=False),
            'raw text UPDATE': lambda s: s.execute(text(f'UPDATE {table} SET {col} = {sql_val} WHERE id = {i}')),
            'raw text DELETE': lambda s: s.execute(text(f'DELETE FROM {table} WHERE id = {i}')),
        }
        results = {name: refused(fn) for name, fn in paths.items()}
        event.remove(M, 'before_update', db._refuse_kept_update)
        event.remove(M, 'before_delete', db._refuse_kept_delete)
        try:
            results['an ORM edit with the listeners off'] = refused(paths['an ORM attribute edit'])
            results['session.delete with the listeners off'] = refused(paths['session.delete'])
        finally:
            event.listen(M, 'before_update', db._refuse_kept_update)
            event.listen(M, 'before_delete', db._refuse_kept_delete)
        for verb, q in (('update', f'UPDATE {table} SET {col} = {sql_val} WHERE id = {i}'),
                        ('delete', f'DELETE FROM {table} WHERE id = {i}')):
            con = sqlite3.connect(str(db.DB_PATH), timeout=15)
            try:
                con.execute(q)
                con.commit()
                results[f'another program, raw {verb.upper()}'] = (False, '')
            except sqlite3.DatabaseError as e:
                con.rollback()
                results[f'another program, raw {verb.upper()}'] = (True, str(e))
            finally:
                con.close()
        failed = [n for n, (ok, _m) in results.items() if not ok]
        db_level = [n for n in results if 'listeners off' in n or 'bulk' in n or 'raw' in n]
        check(f's330 X46 {table}: every forbidden path fails ({len(results)} paths), and the row is unchanged',
              not failed and row_before and raw_row(table, i) == row_before
              and all(db.KEPT_MESSAGE in results[n][1] for n in db_level)
              and db.KEPT_MESSAGE in results['an ORM attribute edit'][1])
        if failed:
            print(f'        {table}: not refused: {failed}')

    def triggers_ok(trig):
        return all(trig.get(f'gw_kept_{t}_no_{w}', [None, ''])[0] == t
                   and f'BEFORE {w.upper()} ON {t}' in trig[f'gw_kept_{t}_no_{w}'][1]
                   and 'RAISE(ABORT' in trig[f'gw_kept_{t}_no_{w}'][1] and db.KEPT_MESSAGE in trig[f'gw_kept_{t}_no_{w}'][1]
                   for t in PLAN_TABLES for w in ('update', 'delete'))
    con = sqlite3.connect(str(gate_path))
    try:
        gate_trig = {n: [t, s_] for n, t, s_ in con.execute("SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'trigger'")}
        gate_tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        cols = [r[1] for r in con.execute('PRAGMA table_info(health_plan_term_versions)')]
    finally:
        con.close()
    check(f's330 X46 the gate\'s own database has both triggers on every plan table, read from sqlite_master, and the '
          f'coinsurance column', triggers_ok(gate_trig) and 'coinsurance' in cols)

    # ── §7A: the migration, on databases upgraded from the Stage 1 fixture ──
    import migrate
    fixture = BASE / 'tests' / 'schema' / '20261127-eob-records.sql'

    def upgrade(mode):
        env = dict(os.environ, GROUNDWORK_DATA_DIR=tempfile.mkdtemp(prefix='gw_s330_', dir=str(ctx.TMP)))
        r = subprocess.run([sys.executable, '-c', MIGRATE, str(fixture), mode], cwd=str(BASE), env=env,
                           capture_output=True, text=True, encoding='utf-8', timeout=240)
        try:
            return json.loads(r.stdout.strip().splitlines()[-1])
        except Exception:              # noqa: BLE001 - reported as a failure
            return {'crash': (r.stderr or 'no output')[-600:]}
    up = upgrade('base')
    a = up.get('after') or {}
    prov = a.get('prov') or []
    audit = a.get('audit') or []
    check(f's330 X46 a database upgraded from the Stage 1 fixture (20261127-eob-records) has both triggers on every plan '
          f'table in its sqlite_master, refuses UPDATE and DELETE there, and every Health table is classified',
          fixture.exists() and not up.get('crash') and not up.get('error') and a.get('stored') == [[migrate.SCHEMA_VERSION]]
          and triggers_ok(a.get('triggers') or {}) and all((up.get('refused') or {'x': False}).values())
          and not a.get('classification'))
    if up.get('crash') or up.get('error'):
        print(f'        {json.dumps(up)[:900]}')
    check('s330 §7A each legacy figure gets one provenance row - origin migrated_legacy, typed, no statement, no '
          'document - and a blank none (version 1: deductible and maximum; version 2: deductible; version 3: none)',
          [p[1:] for p in prov] == [[1, 'deductible', 'typed', 'migrated_legacy', None, None],
                                    [1, 'oop_max', 'typed', 'migrated_legacy', None, None],
                                    [2, 'deductible', 'typed', 'migrated_legacy', None, None]])
    check('s330 §7A one audit record: the unique id, the schema version, the counts (2 plans, 3 versions, 3 figures), the '
          'highest ids seen and the rows it created; a second record is refused by the database',
          len(audit) == 1 and audit[0][:7] == [db.PLAN_TERMS_MIGRATION_ID, migrate.SCHEMA_VERSION, 2, 3, 3, 2, 3]
          and json.loads(audit[0][7]) == [p[0] for p in prov] and up.get('second_audit_refused') is True)
    sts = up.get('states') or {'plans': []}
    gold = next((p for p in sts['plans'] if p['name'] == 'S330 Legacy Gold'), {})
    silver = next((p for p in sts['plans'] if p['name'] == 'S330 Legacy Silver'), {})
    note = 'Changes to this plan\'s dates before '
    check('s330 §7A the figures stay usable exactly as before, labelled "carried over from before provenance was kept", '
          'with no speaker and no date invented',
          gold.get('deductible') == 1500.0 and gold.get('oop_max') is None
          and gold.get('lines', [''])[0] == 'Deductible: $1,500.00. Met so far: not entered yet.'
          and all(t['source'] == hp.LEGACY_SOURCE and t['recorded'] is None for t in gold.get('terms', [])
                  if t['value'] is not None)
          and gold.get('earlier_versions', [{}])[0].get('terms', [{}])[1].get('shown') == '$8,000.00'
          and silver.get('deductible') is None)
    check('s330 §7A plan dates: the current dates are the baseline - no event invented, the plan rows as they were, and '
          'the history says dates before the migration were not kept',
          a.get('events') == [[0]] and gold.get('from') == '2025-01-01' and gold.get('to') == '2025-06-30'
          and [p[:4] for p in a.get('plans') or []] == [[1, 'S330 Legacy Gold', '2025-01-01', '2025-06-30'],
                                                          [2, 'S330 Legacy Silver', '2025-07-01', None]]
          and any(h.startswith(note) and h.endswith('were not kept; these are its dates as they stood then.')
                  for h in gold.get('period_history', [])) and any(h.startswith(note) for h in silver.get('period_history', [])))
    ac = up.get('after_correction') or {}
    sa = up.get('state_after') or {}
    new_prov = [p for p in (ac.get('prov') or []) if p[1] == 4]
    check('s330 §7A after the migration a correction is the person\'s statement: the unchanged carried-over deductible is '
          'copied forward with its own row (still carried over, no statement), the new maximum names the statement',
          up.get('correction') is None
          and sorted(p[2:5] + [p[6] is not None] for p in new_prov) == [['deductible', 'typed', 'migrated_legacy', False],
                                                                        ['oop_max', 'typed', 'household', True]]
          and sa.get('deductible') == 1500.0 and sa.get('oop_max') == 7000.0)
    ag = up.get('after_again') or {}
    check('s330 §7A started again, the migration finds its record and reconciles (a version made since is not a stray): '
          'nothing more is written, no second record', up.get('error_again') is None
          and ag.get('prov') == ac.get('prov') and ag.get('audit') == ac.get('audit') and len(ag.get('audit') or []) == 1)
    fl = upgrade('fail')
    af, ar = fl.get('after_failure') or {}, fl.get('after') or {}
    check('s330 §7A a failure injected part-way leaves nothing behind - no provenance row, no audit record, the schema '
          'version unrecorded - and a retry succeeds in full',
          'injected failure' in (fl.get('error') or '') and af.get('prov') == [] and af.get('audit') == []
          and af.get('stored') != [[migrate.SCHEMA_VERSION]] and fl.get('error_retry') is None
          and len(ar.get('prov') or []) == 3 and len(ar.get('audit') or []) == 1 and ar.get('stored') == [[migrate.SCHEMA_VERSION]])
    ml = upgrade('missing_listed')
    am = ml.get('after') or {}
    check('s330 §7A an audit record listing a row that isn\'t there stops start-up with a clear error and writes nothing',
          'PlanTermsMigrationError' in (ml.get('error') or '') and 'listed rows missing: [999]' in (ml.get('error') or '')
          and am.get('prov') == [] and am.get('stored') != [[migrate.SCHEMA_VERSION]])
    sy = upgrade('stray')
    check('s330 §7A a migrated row the record doesn\'t list stops start-up with a clear error and writes nothing',
          sy.get('error') is None and 'PlanTermsMigrationError' in (sy.get('error_stray') or '')
          and 'does not list' in (sy.get('error_stray') or '')
          and (sy.get('after_stray') or {}).get('prov') == (sy.get('before_stray') or {}).get('prov')
          and (sy.get('after_stray') or {}).get('stored') == [['s330-older']])

    # ── Correction-chain integrity (C1-C3; Rob 2026-11-27: "Yes add date correction"), enforced by the database ──
    guard = {n: sql for n, sql in db.period_chain_ddl()}
    con = sqlite3.connect(str(gate_path))
    try:
        gate_guard = {n: (t, s_) for t_, n, t, s_ in con.execute(
            f"SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name IN ({','.join('?' * len(guard))})",
            tuple(guard))}
    finally:
        con.close()

    def guard_ok(installed):
        trig = installed.get('gw_chain_health_plan_period_events_insert')
        idx = installed.get('ux_health_plan_period_events_corrects')
        first = installed.get('ux_health_plan_period_events_first_correction')       # §8: one first correction
        return (trig is not None and idx is not None and trig[0] == 'health_plan_period_events'
                and 'BEFORE INSERT ON health_plan_period_events' in trig[1] and trig[1].count('RAISE(ABORT') == 3
                and db.PERIOD_CORRECTION_MESSAGE in trig[1] and 'CREATE UNIQUE INDEX' in idx[1] and '(corrects_event_id)' in idx[1]
                and first is not None and '(plan_id, field)' in first[1]
                and "WHERE kind = 'correction' AND corrects_event_id IS NULL" in first[1])
    check('s330 C1-C3 the gate\'s own database holds the correction-chain trigger, the unique index and the one-first-'
          'correction index, read from sqlite_master', guard_ok(gate_guard))

    def raw_ins(i, pid, field, value, corrects, kind='correction'):
        con = sqlite3.connect(str(db.DB_PATH), timeout=15)
        try:
            con.execute('INSERT INTO health_plan_period_events (id, plan_id, field, value, kind, corrects_event_id, '
                        "recorded_at) VALUES (?, ?, ?, ?, ?, ?, '2026-11-27 12:00:00.000000')",
                        (i, pid, field, value, kind, corrects))
            con.commit()
            return 'ok'
        except sqlite3.DatabaseError as e:
            con.rollback()
            return str(e)
        finally:
            con.close()

    def orm_ins(pid, field, value, corrects):
        try:
            with db_session() as s:
                s.add(HealthPlanPeriodEvent(plan_id=pid, field=field, value=value, kind='correction',
                                            corrects_event_id=corrects))
                s.commit()
            return 'ok'
        except Exception as e:          # noqa: BLE001 - the refusal is the point
            return str(e)
    top = lambda: raw('SELECT MAX(id) FROM health_plan_period_events')[0][0]
    n_ev = lambda: raw('SELECT COUNT(*) FROM health_plan_period_events')[0][0]
    with db_session() as s:
        c_start = hp.plan_period(s.get(HealthPlan, C), s)[0]
    later = top() + 10           # an event with a higher id, on Cedar's start at the date it already has (no change)
    made_later = raw_ins(later, C, 'start', c_start, None, kind='correction')
    n0 = n_ev()
    b_last = bev[-1][0]
    tries = {
        'C1 raw: a correction naming another plan\'s event': raw_ins(None, C, 'end', f'{y - 2}-10-31', b_last),
        'C1 raw: a correction naming the other field\'s event': raw_ins(None, B, 'start', f'{y - 1}-01-02', b_last),
        'C2 raw: a missing event': raw_ins(None, B, 'end', f'{y - 1}-09-29', 999999),
        'C2 raw: itself': raw_ins(later + 1, B, 'end', f'{y - 1}-09-29', later + 1),
        'C2 raw: a later id': raw_ins(later - 5, C, 'start', c_start, later),
        'C3 raw: a second correction of an event already corrected': raw_ins(None, B, 'end', f'{y - 1}-09-29', bev[0][0]),
        'C3 raw: a second correction of the date as first entered': raw_ins(None, B, 'end', f'{y - 1}-09-29', None),
        'C3 ORM: a second correction of the date as first entered': orm_ins(B, 'end', f'{y - 1}-09-29', None),
        'C1 ORM: another plan\'s event': orm_ins(C, 'end', f'{y - 2}-10-31', b_last),
        'C1 ORM: the other field\'s event': orm_ins(B, 'start', f'{y - 1}-01-02', b_last),
        'C2 ORM: a missing event': orm_ins(B, 'end', f'{y - 1}-09-29', 999999),
        'C3 ORM: a second correction of an event already corrected': orm_ins(B, 'end', f'{y - 1}-09-29', bev[0][0]),
    }
    want_word = {'C1': 'C1 a correction names an event of the same plan and field', 'C2': 'C2 ', 'C3': 'UNIQUE'}
    wrong = [k for k, v in tries.items() if want_word[k[:2]] not in v]
    check(f's330 C1-C3 by raw SQL and through the ORM: a cross-plan or cross-field reference, a missing target, '
          f'itself, a later id, and a second correction of one event are each refused by the database, and nothing is '
          f'written ({wrong})', made_later == 'ok' and not wrong and n_ev() == n0
          and 'C2 a correction names an earlier event only' in tries['C2 raw: a later id'])
    # A well-formed chain of two corrections on Cedar's end (its first correction is X48's), the second through the ORM
    with db_session() as s:
        c_ev = [e for e in hp._period_events(s, C) if e.field == 'end']
    r_ok = P(f'/api/accounts/health-plans/{C}/dates', {'field': 'end', 'value': f'{y - 2}-10-31'})
    with db_session() as s:
        c_ev2 = [e for e in hp._period_events(s, C) if e.field == 'end']
    orm_ok = orm_ins(C, 'end', f'{y - 2}-09-30', c_ev2[-1].id)
    with db_session() as s:
        pc = s.get(HealthPlan, C)
        c_period = hp.plan_period(pc, s)
        c_hist = hp.period_history(s, pc)
        c_links = [(e.value, e.corrects_event_id) for e in hp._period_events(s, C) if e.field == 'end']
    today_says = hp.day(date.today().isoformat())
    check('s330 C1-C3 correcting the latest correction succeeds, and a well-formed chain reads correctly: '
          'plan_period gives the newest, the history shows every link, each correction names the one before',
          len(c_ev) == 1 and r_ok.status_code == 200 and orm_ok == 'ok'
          and c_links == [(f'{y - 2}-11-30', None), (f'{y - 2}-10-31', c_ev[0].id), (f'{y - 2}-09-30', c_ev2[-1].id)]
          and c_period == (c_start, f'{y - 2}-09-30')
          and f'End date entered as {hp.day(f"{y - 2}-12-31")}; corrected to {hp.day(f"{y - 2}-11-30")} on '
              f'{today_says} (as you said); corrected to {hp.day(f"{y - 2}-10-31")} on {today_says} (as you '
              f'said); corrected to {hp.day(f"{y - 2}-09-30")} on {today_says} (as you said).' in c_hist)
    ch = up.get('chain') or {}
    refusals = {k: v for k, v in ch.items() if k.startswith(('raw_', 'orm_'))}
    want_up = {'raw_cross_plan': 'C1', 'raw_cross_field': 'C1', 'raw_missing': 'C2', 'raw_self': 'C2',
               'raw_second_of_e1': 'UNIQUE', 'orm_cross_plan': 'C1', 'orm_missing': 'C2', 'orm_second_of_e1': 'UNIQUE',
               'raw_second_first': 'UNIQUE', 'orm_second_first': 'UNIQUE'}
    links = ch.get('links') or []
    raw_day = hp.day('2026-11-27')          # the raw rows' recorded_at
    check(f's330 C1-C3 on a database upgraded from the Stage 1 fixture: the trigger and index are installed, every bad '
          f'reference is refused by raw SQL and the ORM with nothing written, and a chain of two corrections reads '
          f'correctly ({ {k: v[:40] for k, v in refusals.items()} })',
          guard_ok({r[0]: (r[1], r[2]) for r in ch.get('installed') or []})
          and all(want_up[k] in v for k, v in refusals.items()) and set(refusals) == set(want_up)
          and ch.get('refused_wrote_nothing') is True and ch.get('e1') == ch.get('e2') == ch.get('e3') == 'ok'
          and [l[1] for l in links] == [None, links[0][0], links[1][0]]
          and ch.get('period') == ['2025-01-01', '2025-06-25']
          and (ch.get('history') or [''])[0] == ('End date entered as Jun 30, 2025; corrected to Jun 15, 2025 on '
                                                 f'{raw_day} (as you said); corrected to Jun 20, 2025 on {raw_day} '
                                                 f'(as you said); corrected to Jun 25, 2025 on {today_says} (as you said).'))

    # ── X51: the registry ──
    meta = db.health_table_classification(db.Base.metadata.tables)
    gate = db.health_table_classification(gate_tables)
    check(f's330 X51 every Health table - health_plan_period_events and health_plan_figure_provenance among them - is '
          f'classified, in the models, the gate\'s database and the upgraded one ({meta + gate})',
          not meta and not gate and not a.get('classification')
          and {'health_plan_period_events', 'health_plan_figure_provenance', 'health_plan_copays',
               'health_plan_legacy_migration'} <= set(db.IMMUTABLE_HEALTH_TABLES)
          and not set(PLAN_TABLES) & set(db.HEALTH_TABLES_EXEMPT))

    # ── X55 / H2-6: isolation ──
    src = (BASE / 'core' / 'health_plan.py').read_text(encoding='utf-8')
    tree = ast.parse(src)
    imported = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a_ in node.names:
                imported.setdefault(a_.name, set())
        elif isinstance(node, ast.ImportFrom):
            imported.setdefault(node.module or '', set()).update(a_.name for a_ in node.names)
    plan_models = {'HealthPlan', 'HealthPlanTermVersion', 'HealthPlanReading', 'HealthPlanOperation', 'HealthPlanCopay',
                   'HealthPlanStatusEvent', 'HealthPlanBenefitPeriod',      # Stage 3 §5.1: a plan table too
                   'HealthPlanFigureProvenance', 'HealthPlanPeriodEvent', 'HealthPlanLegacyMigration'}
    read_only = {'Person', 'Party', 'Utterance', 'Transaction', 'Category', 'PLAN_TERMS_MIGRATION_ID'}
    allowed_mods = {'datetime', 'decimal', 'core.hsa_fsa', 'sqlalchemy', 'sqlalchemy.orm', 'core.database', 'core'}
    core_names = imported.get('core', set())
    bad = sorted(m for m in imported if m not in allowed_mods)
    bad += sorted(n for n in imported.get('core.database', set()) if n not in plan_models | read_only)
    bad += sorted(n for n in core_names if n not in ('household_statements', 'health_boundary'))
    hs_calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and isinstance(n.func.value, ast.Name) and n.func.value.id == 'hs'}
    made = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            and n.func.id in imported.get('core.database', set())}
    check(f's330 X55 H2-6 core/health_plan.py imports no bill, statement or EOB writer ({bad}); from the household\'s '
          f'statements it calls only utter ({sorted(hs_calls)}); the rows it constructs are plan rows ({sorted(made)})',
          not bad and hs_calls == {'utter'} and made <= plan_models
          and not re.search(r'core\.eob|medical_bills|MedicalBill|EobLine|EobLink|add_statement|add_line', src))
    srv = ctx.server_src
    routes = srv[srv.index("@accounts_bp.route('/health-plans', methods=['GET'])"):
                 srv.index("@accounts_bp.route('/<int:account_id>/terms', methods=['GET'])")]
    check('s330 X55 H2-6 the plan routes import only the plan module and the plan model, send nothing, and every write '
          'is a statement (no speaker, a 409)',
          set(re.findall(r'from core(?:\.database)? import ([\w, ]+)', routes)) <= {'health_plan', 'HealthPlan'}
          and routes.count('return _statement(go)') == 4
          and not re.search(r'eob|medical_bills|egress|urlopen|requests\.|smtplib|send_file|subprocess|open\(', routes))
    reads = []
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef):
            for n in ast.walk(fn):
                if isinstance(n, ast.Attribute) and n.attr in ('effective_from', 'effective_to'):
                    reads.append(fn.name)
    elsewhere = [f'{p.relative_to(BASE).as_posix()}' for p in [BASE / 'server.py', *(BASE / 'core').glob('*.py')]
                 if p.name not in ('health_plan.py', 'plan_year.py', 'database.py')
                 and re.search(r'\.effective_(from|to)\b', p.read_text(encoding='utf-8', errors='replace'))]
    check(f's330 H2-2 one reader of a plan\'s dates: plan_period (and the history, which shows the dates as first '
          f'entered) - no other read of the row\'s dates in the plan module ({sorted(set(reads))}) or the app '
          f'({elsewhere})', set(reads) <= {'plan_period', 'period_history'} and 'plan_period' in reads and not elsewhere)
    roots = {m.split('.')[0] for m in imported}
    check('s330 no network, mail or messaging, and no automated decision: core/health_plan.py imports none of them',
          not roots & {'urllib', 'http', 'requests', 'httpx', 'socket', 'smtplib', 'email', 'subprocess', 'webbrowser'}
          and '_ai_' not in src and 'ai_chat' not in src)
    flat = lambda t: ' '.join(t.replace('#', ' ').split())
    check('s330 the honest boundary stands in the code and here: the triggers protect against application mistakes and '
          'ordinary access paths, not a determined person with direct control of the database file',
          'They do not protect against a determined person with direct control of the database file'
          in flat((BASE / 'core' / 'database.py').read_text(encoding='utf-8'))
          and 'the triggers protect the records against application mistakes and ordinary access paths' in flat(__doc__)
          and 'They do not protect against a determined person with direct control of the database file' in flat(__doc__))
    try:
        ok = subprocess.run(['node', '--check', str(BASE / 'static' / 'js' / 'app.js')], capture_output=True,
                            timeout=120).returncode == 0
    except Exception:              # noqa: BLE001
        ok = False
    check('s330 app.js parses (a broken script drops the whole page)', ok)
