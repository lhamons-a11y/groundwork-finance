"""EOB build Stage 1 - EOB records (gw 2.0/EOB_CHECK_AND_INQUIRY.md §2, §2.1, §2.2, §7, §8; gw 2.0/EOB_BUILD_DESIGN.md
§3, §9, §10; Stage 1 authorised by Rob 2026-11-27, limited to design §3, §9 and this section). core/eob.py, the four
routes under /api/medical-bills/eob-lines, and the kept-never-edited protection of the four Stage 1 tables.

    X1-X4, S9, S10, S14   the records: blank is unknown; a correction links, never overwrites; the same statement twice
                          is refused; both statements shown, the difference named, the newest current; status is the
                          person's word
    X15-X20               links: suggested by dates, made only by the person; no comparison before a link; many to many;
                          links are events and history stays; the statement-level note is unchanged by links
    X21-X26               reconciliation: C1-C3, $0.00, the supported structure only, "as entered" then "as printed",
                          and no figure moves anywhere
    X27                   each fixed finding (spec §0.1) only in its own case
    §9                    every forbidden path (ORM attribute edit, bulk query.update, session.delete, raw UPDATE, raw
                          DELETE, and more) fails against each of medical_bill_statements, eob_lines, eob_links and
                          eob_line_confirmations, with the row unchanged; the triggers read back from sqlite_master of
                          the gate's own database AND of databases upgraded from the earlier tests/schema fixtures; the
                          registry classifies every Health table
    Rob's protection 3    core/eob.py imports no network, mail or messaging library; no route sends anything; nothing
                          outside the screen's routes imports core/eob.py

THE HONEST BOUNDARY (Rob's condition 4): the triggers protect the records against application mistakes and ordinary
access paths - Groundwork's own code, a careless bulk update, another program using SQLite normally. They do not
protect against a determined person with direct control of the database file, who can drop a trigger with any SQLite
tool. Nothing in the gate does that: this section runs on its own disposable copy of the gate's database
(smoke_sections/_disposable_db.py), discarded whole, and no file in the repository drops a trigger or deletes or
updates a protected row (checked below) - apart from this section's deliberate attempts, which must fail.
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
from decimal import Decimal
from pathlib import Path

NET_ROOTS = {'urllib', 'urllib2', 'urllib3', 'http', 'requests', 'httpx', 'aiohttp', 'socket', 'ssl', 'smtplib', 'email',
             'imaplib', 'poplib', 'ftplib', 'telnetlib', 'xmlrpc', 'webbrowser', 'webview', 'subprocess', 'asyncio',
             'twilio', 'slack_sdk', 'boto3', 'smtpd', 'mailbox', 'nntplib', 'websocket', 'websockets'}
NET_MODULES = {'core.egress', 'egress', 'core.updater', 'core.road_map', 'core.airfare', 'core.per_diem'}

UPGRADE = r"""
import json, os, sqlite3, sys
sys.path.insert(0, os.getcwd())
fixture, with_row = sys.argv[1], sys.argv[2] == '1'
sql = open(fixture, encoding='utf-8').read()
version = sql.splitlines()[0].split(': ', 1)[1].strip()
from core import database as d
con = sqlite3.connect(str(d.DB_PATH))
con.executescript(sql)
con.execute("INSERT INTO app_settings (key, value) VALUES ('schema_version', ?)", (version,))
# A real database at item 109's version or later has run its clock step and holds the step's done-flag (the fixture keeps
# only the schema). Without it the step would rewrite this statement's recorded_at under the triggers the fixture already
# carries - from 20261127-eob-records on, the previous fixture has them (EOB build Stage 2).
if version >= '20261022-local-clock':
    con.execute("INSERT INTO app_settings (key, value) VALUES ('clock_local_v109', '1')")
if with_row:
    con.execute("INSERT INTO medical_bill_statements (id, account_id, source, statement_date, amount, recorded_at) "
                "VALUES (1, 1, 'provider', '2026-10-01', 125.5, '2026-10-20 12:00:00.000000')")
con.commit(); con.close()
import migrate
migrate.run_migration_if_needed()
con = sqlite3.connect(str(d.DB_PATH))
trig = {n: (t, s) for n, t, s in con.execute("SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'trigger'")}
tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
cols = [r[1] for r in con.execute('PRAGMA table_info(medical_bill_statements)')]
stored = con.execute("SELECT value FROM app_settings WHERE key = 'schema_version'").fetchone()[0]
row0 = con.execute('SELECT * FROM medical_bill_statements WHERE id = 1').fetchone() if with_row else None
refused = {}
if with_row:
    t = d.IMMUTABLE_HEALTH_TABLES[0]       # the deliberate attempts name the table through the registry
    for verb, q in (('update', f'UPDATE {t} SET amount = 1 WHERE id = 1'), ('delete', f'DELETE FROM {t} WHERE id = 1')):
        try:
            con.execute(q); con.commit(); refused[verb] = False
        except sqlite3.DatabaseError as e:
            con.rollback(); refused[verb] = 'kept, never edited' in str(e)
row1 = con.execute('SELECT * FROM medical_bill_statements WHERE id = 1').fetchone() if with_row else None
con.close()
print(json.dumps({'from': version, 'stored_after': stored, 'triggers': trig, 'tables': tables, 'statement_columns': cols,
                  'refused': refused, 'row_before': row0, 'row_after': row1,
                  'classification': d.health_table_classification(tables)}))
"""


def _walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def _strings(src):
    """Every string a module could show: its string constants, without its docstrings."""
    tree = ast.parse(src)
    docs = set()
    for node in ast.walk(tree):
        body = getattr(node, 'body', None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            docs.add(id(body[0].value))
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def run(ctx):
    """The records are made in a disposable copy of the gate's database (Rob 2026-11-27): kept rows are never deleted,
    so they go with the file. The gate's own database is read for its triggers."""
    from core import database as db
    from smoke_sections._disposable_db import disposable_database
    gate_path = db.DB_PATH

    def gate_counts():
        con = sqlite3.connect(str(gate_path))
        try:
            return [con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in db.IMMUTABLE_HEALTH_TABLES]
        finally:
            con.close()
    before = gate_counts()
    with disposable_database(ctx.TMP) as copy_path:
        _run(ctx, gate_path)
    ctx.check(f's329 the disposable database: every row this section made went with the file - the gate\'s own '
              f'protected tables are as they were ({before}), the copy is gone, and the app points at the gate\'s '
              f'database again', gate_counts() == before and not copy_path.exists() and db.DB_PATH == gate_path)


def _scan_protected_writes(base, tables, models):
    """Every line in the repository that drops a kept trigger, or deletes or updates rows of a protected table by name.
    The patterns are built from the registry, so this section's own text - whose attempts name no table - is scanned
    too."""
    t_alt, m_alt = '|'.join(tables), '|'.join(models)
    pats = [re.compile(r'DROP\s+TRIGGER\b[^\n]*gw_kept', re.I),
            re.compile(rf'(DELETE\s+FROM|UPDATE)\s+["\'`]?({t_alt})\b', re.I),
            re.compile(rf'query\(\s*({m_alt})\s*\)[^\n]*\.(delete|update)\(')]
    skip = {'build', 'dist', 'vendor', '__pycache__', 'node_modules', '.git', 'gw 2.0', 'Website', 'installer_output',
            'review-packet', 'research_notes', 'reports', 'model_dl', 'historian', 'assets', 'screenshot'}
    hits = []
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(x for x in dirs if x not in skip and not x.startswith('.'))
        for f in sorted(files):
            p = Path(root) / f
            if p.suffix not in ('.py', '.js', '.sh', '.bat', '.sql'):
                continue
            for i, line in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
                if any(x.search(line) for x in pats):
                    hits.append(f'{p.relative_to(base).as_posix()}:{i}')
    return hits


def _run(ctx, gate_path):
    check, c, H, HJ, BASE = ctx.check, ctx.c, ctx.H, ctx.HJ, ctx.BASE
    from sqlalchemy import event, text
    from core import database as db, eob, health_boundary as hb, medical_bills as mb
    from core.database import (AppSetting, EobLine, EobLineConfirmation, EobLink, MedicalBillAccount,
                               MedicalBillStatement, MedicalProvider, Utterance, db_session)
    post = lambda path, body: c.post(path, headers=HJ, data=json.dumps(body))
    data = lambda r: (r.get_json() or {}).get('data')
    errtext = lambda r: (r.get_json() or {}).get('error') or ''
    bills = lambda: data(c.get('/api/medical-bills', headers=H))
    acct_of = lambda name: next(b for b in bills()['bills'] if b['provider'] == name)
    listing = lambda: data(c.get('/api/medical-bills/eob-lines', headers=H))
    today = date.today()
    d = lambda n: (today + timedelta(days=n)).isoformat()
    says = lambda iso: date.fromisoformat(iso).strftime('%b %d, %Y').replace(' 0', ' ')
    outputs = []                       # every result core/eob.py returned, for the kinds and vocabulary checks

    def add_line(sid, **f):
        r = post('/api/medical-bills/eob-lines', {'statement_id': sid, **f})
        return r, (data(r) or {}).get('id')

    def view_line(line_id):
        with db_session() as s:
            v = eob.line_view(s, line_id)
        outputs.append(v)
        return v

    def stmt(name, **body):
        return post('/api/medical-bills/statement', {'provider': name, **body})

    with db_session() as s:
        speaker_before = s.query(AppSetting).filter_by(key='speaker_person_id').first()
        speaker_before = speaker_before.value if speaker_before else None
        s.query(AppSetting).filter_by(key='speaker_person_id').delete()
        s.commit()
    names = ('S329 Lakeside Clinic', 'S329 Hilltop Imaging', 'S329 Riverbend Hospital', 'S329 Second Entry',
             'S329 Reversal Clinic', 'S329 Reversal Lab')
    try:
        # ── The records: a bill, its EOB, a second provider's bill ──
        r0 = stmt(names[0], account_number='LC-1', statement_date=d(-30), amount=250, service_from=d(-60),
                  service_to=d(-58))
        check('s329 a statement is a person\'s statement: no one answering, no statement (409)', r0.status_code == 409)
        post('/api/accounts/speaker', {'name': 'S329 Sam'})
        stmt(names[0], account_number='LC-1', statement_date=d(-30), amount=250, service_from=d(-60), service_to=d(-58))
        stmt(names[0], account_number='LC-1', source='insurer', statement_date=d(-25), amount=150,
             service_from=d(-60), service_to=d(-58))
        stmt(names[1], account_number='HI-9', statement_date=d(-28), amount=80, service_from=d(-61), service_to=d(-57))
        lake, hill = acct_of(names[0]), acct_of(names[1])
        B1 = next(x['id'] for x in lake['statements'] if x['source'] == 'provider')
        E1 = next(x['id'] for x in lake['statements'] if x['source'] == 'insurer')
        B2 = hill['statements'][0]['id']

        # ── S14 / X3: the same statement twice ──
        with db_session() as s:
            n_st, n_utt = s.query(MedicalBillStatement).count(), s.query(Utterance).count()
        dup = stmt(names[0], account_number='LC-1', statement_date=d(-30), amount=250, service_from=d(-60),
                   service_to=d(-58))
        with db_session() as s:
            same_after = (s.query(MedicalBillStatement).count(), s.query(Utterance).count()) == (n_st, n_utt)
        check('s329 S14/X3 the same statement entered twice is refused, "already on record (dated ...)", nothing changes',
              dup.status_code == 400 and errtext(dup) == f'This statement is already on record (dated {says(d(-30))}).'
              and same_after)
        stmt(names[3], account_number='SE-1', statement_date=d(-20), amount=90)
        se = acct_of(names[3])
        se1 = se['statements'][0]['id']
        again = stmt(names[3], account_number='SE-1', statement_date=d(-20), amount=90, corrects_statement_id=se1)
        twice = stmt(names[3], account_number='SE-1', statement_date=d(-20), amount=90, corrects_statement_id=se1)
        se = acct_of(names[3])
        check('s329 R6: a deliberate re-entry is a correction, which links - and that correction entered twice is refused',
              again.status_code == 200 and twice.status_code == 400 and len(se['statements']) == 2
              and se['statements'][1]['corrects'] == se1)
        other_dates = stmt(names[3], account_number='SE-1', statement_date=d(-20), amount=90, service_from=d(-40),
                           service_to=d(-40))
        check('s329 R6: a statement differing in its service dates is not the same statement', other_dates.status_code == 200)

        # ── X2: a corrected EOB, linked to the one it corrects ──
        wrong = stmt(names[1], account_number='HI-9', source='insurer', statement_date=d(-10), amount=120,
                     corrects_statement_id=E1)
        stmt(names[0], account_number='LC-1', source='insurer', statement_date=d(-10), amount=120,
             service_from=d(-60), service_to=d(-58), corrects_statement_id=E1)
        lake = acct_of(names[0])
        E2 = max(x['id'] for x in lake['statements'] if x['source'] == 'insurer')
        with db_session() as s:
            e1, e2 = s.get(MedicalBillStatement, E1), s.get(MedicalBillStatement, E2)
            prov = json.loads(s.get(Utterance, e2.typed_utterance_id).content)
            x2_rows = e1 is not None and e1.amount == 150 and e1.corrects_statement_id is None and e2.corrects_statement_id == E1
        check('s329 X2 a corrected EOB names the one it corrects; both kept, the newer current; the person\'s utterance is '
              'its provenance', x2_rows and prov.get('corrects_statement_id') == E1 and lake['owed'] == 120
              and {E1, E2} <= {x['id'] for x in lake['statements']}
              and next(x for x in lake['statements'] if x['id'] == E2)['corrects'] == E1)
        check('s329 X2 a correction names a statement on the same bill from the same issuer, or is refused',
              wrong.status_code == 400)

        # ── S9 / S10: one statement changes, the other doesn't ──
        stmt(names[2], account_number='RB-3', statement_date=d(-30), amount=1000, service_from=d(-45), service_to=d(-45))
        stmt(names[2], account_number='RB-3', source='insurer', statement_date=d(-20), amount=400,
             service_from=d(-45), service_to=d(-45))
        stmt(names[2], account_number='RB-3', statement_date=d(-10), amount=600, service_from=d(-45), service_to=d(-45))
        rb = acct_of(names[2])
        note9 = [n for n in rb['notes'] if n.startswith("These records don't match.")]
        check('s329 S9 the provider\'s bill changes, the EOB doesn\'t: both shown, the difference named, the newest current',
              len(rb['statements']) == 3 and rb['owed'] == 600 and len(note9) == 1
              and "The bill asks for $600.00. Your insurer's explanation of benefits says your share is $400.00. The "
                  "$200.00 difference is worth asking the provider about." in note9[0]
              and "the newer, from the provider, is used above, and the difference isn't resolved." in note9[0])
        I1 = next(x['id'] for x in rb['statements'] if x['source'] == 'insurer')
        stmt(names[2], account_number='RB-3', source='insurer', statement_date=d(-5), amount=350,
             service_from=d(-45), service_to=d(-45), corrects_statement_id=I1)
        rb = acct_of(names[2])
        note10 = [n for n in rb['notes'] if n.startswith("These records don't match.")]
        check('s329 S10 the EOB changes, the bill doesn\'t: both shown, the difference named, the newest current',
              len(rb['statements']) == 4 and rb['owed'] == 350 and len(note10) == 1
              and 'The bill asks for $600.00.' in note10[0] and 'says your share is $350.00' in note10[0]
              and 'The $250.00 difference' in note10[0] and 'the newer, from the insurer, is used above' in note10[0])
        P2 = max(x['id'] for x in rb['statements'] if x['source'] == 'provider')
        I2 = max(x['id'] for x in rb['statements'] if x['source'] == 'insurer')

        # every money page's figures, before any EOB line exists (X26 compares the end with this)
        snap = lambda: json.dumps([bills(), data(c.get('/api/accounts/health-summary', headers=H))], sort_keys=True)
        before_lines = snap()
        with db_session() as s:
            rb_view_0 = mb.view(s, s.get(MedicalBillAccount, rb['id']), {'liquid': 5000, 'liquid_known': True,
                                                                         'reserve': 0, 'floor': 0, 'capacity': None})

        # ── X1: an EOB line with every figure blank ──
        r_x1, X1 = add_line(E1)
        with db_session() as s:
            row = s.get(EobLine, X1)
            blank = row is not None and all(getattr(row, k) is None for k, _l in eob.FIGURES)
        v1 = view_line(X1)
        rec1 = v1['reconciliation']
        check('s329 X1 a line with every figure blank is stored as unknown (NULL, never 0); no figure, sum, check or note '
              'comes from it', r_x1.status_code == 200 and blank and v1['figures'] == [] and v1['printed'] == []
              and rec1['outcome'] == 'not_enough' and all(x['outcome'] == 'missing' and 'figures' not in x
                                                          for x in rec1['checks'])
              and rec1['sentence'] == eob.NOT_ENOUGH and not v1['candidates'] and v1['candidates_sentence'] == eob.NO_DATES)
        check('s329 X1 the models give every figure no default and allow NULL',
              all(EobLine.__table__.c[k].nullable and EobLine.__table__.c[k].default is None
                  and EobLine.__table__.c[k].server_default is None for k, _l in eob.FIGURES))

        # ── X15 / X16 / X21: a line whose figures reconcile, with candidates, not yet linked ──
        good = dict(service_from=d(-60), service_to=d(-58), claim_number='CLM-S329-7781', billed='250.00',
                    allowed='200.00', provider_discount='50.00', plan_paid='50.00', your_share='150.00',
                    deductible='100.00', copay='20.00', coinsurance='30.00', network='in', status='processed')
        _r, L1 = add_line(E2, **good)
        v = view_line(L1)
        with db_session() as s:
            n_links = s.query(EobLink).filter_by(eob_line_id=L1).count()
        check('s329 X15 candidates by service dates are listed (both bills whose dates contain the line\'s); none is linked '
              'until the person says', {x['id'] for x in v['candidates']} == {B1, B2} and n_links == 0
              and not v['linked'] and v['candidates_sentence'] == eob.CANDIDATES_ASK
              and not any(x['linked'] for x in v['candidates']))
        check('s329 X16 a line not yet linked: no line-level comparison - "I don\'t have enough information to compare them."',
              len(v['comparison']) == 1 and v['comparison'][0]['finding'] == eob.NOT_ENOUGH
              and v['comparison'][0]['sentence'] == eob.NOT_LINKED and v['comparison'][0]['figures'] == [])
        rec = v['reconciliation']
        check('s329 X21 C1, C2 and C3 each reconcile: "These figures reconcile." with "consistent, not that the claim was '
              'processed correctly"', rec['outcome'] == 'reconcile' and rec['sentence'] == eob.RECONCILE
              and rec['note'] == eob.RECONCILE_NOTE and [x['check'] for x in rec['checks']] == ['C1', 'C2', 'C3']
              and all(x['outcome'] == 'reconcile' for x in rec['checks']) and not rec['can_confirm'])

        # ── X17: one bill with three linked lines; one statement with lines for two providers ──
        _r, L2 = add_line(E2, service_from=d(-60), service_to=d(-60), your_share='60.00')
        _r, L3 = add_line(E2, service_from=d(-59), service_to=d(-59), your_share='40.00')
        _r, L4 = add_line(E2, service_from=d(-60), service_to=d(-60), your_share='80.00')
        with db_session() as s:
            lines_before = {i: tuple(getattr(s.get(EobLine, i), c.name) for c in EobLine.__table__.columns)
                            for i in (L1, L2, L3, L4)}
            bills_before = {i: tuple(getattr(s.get(MedicalBillStatement, i), c.name)
                                     for c in MedicalBillStatement.__table__.columns) for i in (B1, B2)}
        # X26: a reconciliation and a listing move no figure on any page
        for L, B in ((L1, B1), (L2, B1), (L3, B1), (L4, B2)):
            post(f'/api/medical-bills/eob-lines/{L}/link', {'bill_statement_id': B, 'linked': True})
        with db_session() as s:
            cmp1 = eob.compare_bill(s, B1)
            cmp2 = eob.compare_bill(s, B2)
            hist_mark = max(e.id for e in s.query(EobLink).all())
        outputs.extend([cmp1, cmp2])
        check('s329 X17 one bill with three linked lines: their "your share" summed ($150 + $60 + $40 = $250), '
              '"These records match."', cmp1['finding'] == eob.MATCH and len(cmp1['lines']) == 3
              and [f['value'] for f in cmp1['figures']] == ['250.00', '250.00']
              and [f['kind'] for f in cmp1['figures']] == ['document', 'calculated'])
        check('s329 X17 one EOB statement with lines linked to bills at two providers, each compared on its own',
              cmp2['finding'] == eob.MATCH and [x['line_id'] for x in cmp2['lines']] == [L4]
              and {B1, B2} == {lk['id'] for L in (L1, L4) for lk in view_line(L)['linked']})

        # ── X18: a link removed and another made ──
        post(f'/api/medical-bills/eob-lines/{L3}/link', {'bill_statement_id': B1, 'linked': False})
        post(f'/api/medical-bills/eob-lines/{L3}/link', {'bill_statement_id': B2, 'linked': True})
        with db_session() as s:
            lines_after = {i: tuple(getattr(s.get(EobLine, i), c.name) for c in EobLine.__table__.columns)
                           for i in (L1, L2, L3, L4)}
            bills_after = {i: tuple(getattr(s.get(MedicalBillStatement, i), c.name)
                                    for c in MedicalBillStatement.__table__.columns) for i in (B1, B2)}
            events = [(e.bill_statement_id, e.linked) for e in s.query(EobLink).filter_by(eob_line_id=L3).order_by(EobLink.id)]
            now1, then1 = eob.compare_bill(s, B1), eob.compare_bill(s, B1, as_of=hist_mark)
            now2 = eob.compare_bill(s, B2)
        outputs.extend([now1, then1, now2])
        check('s329 X18 a link removed and another made: both original records unchanged, every link event kept',
              lines_after == lines_before and bills_after == bills_before
              and events == [(B1, True), (B1, False), (B2, True)])
        check('s329 X18 the earlier comparison stays in history (as of the link events then), the current one moves',
              then1['finding'] == eob.MATCH and [f['value'] for f in then1['figures']] == ['250.00', '250.00']
              and now1['finding'] == eob.DONT_MATCH and [f['value'] for f in now1['figures']] == ['250.00', '210.00', '40.00']
              and now1['sentence'] == "These records don't match. The bill asks for $250.00. Your share on the linked "
                                      "EOB lines comes to $210.00." and now2['finding'] == eob.DONT_MATCH)

        # ── X19: a line with no service dates ──
        _r, L5 = add_line(E2, your_share='10.00')
        v5 = view_line(L5)
        lk5 = post(f'/api/medical-bills/eob-lines/{L5}/link', {'bill_statement_id': B2, 'linked': True})
        v5b = view_line(L5)
        check('s329 X19 a line with no service dates: listed with no candidates; the person can still link it',
              v5['candidates'] == [] and v5['candidates_sentence'] == eob.NO_DATES and lk5.status_code == 200
              and [b['id'] for b in v5b['linked']] == [B2])
        bad_link = post(f'/api/medical-bills/eob-lines/{L5}/link', {'bill_statement_id': E1, 'linked': True})
        check('s329 links go to a provider\'s bill only', bad_link.status_code == 400)

        # ── X20: the statement-level note, with and without links ──
        _r, LR = add_line(I2, service_from=d(-45), service_to=d(-45), allowed='500.00', plan_paid='150.00',
                          your_share='350.00')
        post(f'/api/medical-bills/eob-lines/{LR}/link', {'bill_statement_id': P2, 'linked': True})
        ctx_ = {'liquid': 5000, 'liquid_known': True, 'reserve': 0, 'floor': 0, 'capacity': None}
        keep = lambda v: {k: v[k] for k in ('owed', 'datable', 'undatable_reason', 'lines', 'notes', 'statements')}
        with db_session() as s:
            rb_view_1 = mb.view(s, s.get(MedicalBillAccount, rb['id']), ctx_)
        post(f'/api/medical-bills/eob-lines/{LR}/link', {'bill_statement_id': P2, 'linked': False})
        with db_session() as s:
            rb_view_2 = mb.view(s, s.get(MedicalBillAccount, rb['id']), ctx_)
        check('s329 X20 the statement-level note (S9, S10) gives the same result with or without links',
              keep(rb_view_0) == keep(rb_view_1) == keep(rb_view_2) and len(note10) == 1)

        # ── X4: status is the person's word ──
        bad_status = add_line(E2, status='overpaid')[0]
        _r, LD = add_line(E2, status='denied', allowed='300.00', plan_paid='0.00', your_share='0.00')
        vd = view_line(LD)
        with db_session() as s:
            u = json.loads(s.get(Utterance, s.get(EobLine, LD).typed_utterance_id).content)
        check('s329 X4 status recorded as the person\'s word (kind person, in their utterance); "denied" carries through '
              'to "not checked"', bad_status.status_code == 400 and vd['status'] == {'text': 'denied', 'kind': 'person',
                                                                                     'source': 'You said'}
              and u.get('status') == 'denied' and u.get('statement') == 'typed_eob_line'
              and vd['reconciliation']['outcome'] == 'unsupported' and vd['reconciliation']['checks'] == [])

        # ── X22 / X23: don't reconcile ──
        _r, L6 = add_line(E2, allowed='800.00', plan_paid='600.00', your_share='150.00')
        v6 = view_line(L6)
        r6 = v6['reconciliation']
        check('s329 X22 C1 off by $50: "don\'t reconcile as entered", with the working, assuming a typing mistake first',
              r6['outcome'] == 'mismatch' and r6['finding'] == eob.DONT_RECONCILE and r6['can_confirm']
              and r6['sentence'] == "These figures don't reconcile as entered: allowed $800.00, but plan paid $600.00 "
                                    "plus your share $150.00 is $750.00. Check them against your EOB.")
        nothing = post(f'/api/medical-bills/eob-lines/{L1}/confirm', {})
        conf = post(f'/api/medical-bills/eob-lines/{L6}/confirm', {})
        conf2 = post(f'/api/medical-bills/eob-lines/{L6}/confirm', {})
        v6b = view_line(L6)
        r6b = v6b['reconciliation']
        with db_session() as s:
            cr = s.query(EobLineConfirmation).filter_by(eob_line_id=L6).all()
            cu = json.loads(s.get(Utterance, cr[0].utterance_id).content) if cr else {}
            fig6 = s.get(EobLine, L6).allowed
        blob6 = json.dumps(v6b).lower()
        check('s329 X22 after the person confirms: "as printed on your EOB", kept as their utterance, no figure changed, '
              'no error claim', conf.status_code == 200 and conf2.status_code == 200 and len(cr) == 1
              and cu.get('statement') == 'eob_typed_as_printed' and r6b['outcome'] == 'mismatch_as_printed'
              and r6b['sentence'] == eob.AS_PRINTED and r6b['confirmed_as_printed'] and not r6b['can_confirm']
              and fig6 == 800.0 and nothing.status_code == 400
              and not re.search(r'\berror|\bmistake|\bwrong\b|overcharg|you owe|\berred\b|incorrect', blob6))
        _r, L7 = add_line(E2, allowed='100.00', plan_paid='80.00', your_share='20.01')
        r7 = view_line(L7)['reconciliation']
        check('s329 X23 a one-cent difference doesn\'t reconcile (tolerance $0.00)',
              r7['outcome'] == 'mismatch' and r7['checks'][0]['outcome'] == 'mismatch'
              and r7['checks'][0]['figures'][-1]['value'] == '-0.01')
        _r, L8 = add_line(E2, allowed='0.30', plan_paid='0.10', your_share='0.20')
        r8 = view_line(L8)['reconciliation']
        cents = add_line(E2, allowed='10.005')[0]
        check('s329 decision 1: Decimal through str - 0.10 + 0.20 is exactly 0.30 (as floats it is not); more than two '
              'decimal places is refused', 0.1 + 0.2 != 0.3 and r8['outcome'] == 'reconcile'
              and Decimal(str(0.1)) + Decimal(str(0.2)) == Decimal(str(0.3)) and cents.status_code == 400)

        # ── X24: the structure isn't supported ──
        _r, L9 = add_line(E2, allowed='100.00', plan_paid='70.00', your_share='20.00', other_insurance_paid='10.00')
        _r, L10 = add_line(E2, billed='120.00', allowed='100.00', provider_discount='20.00', not_covered='5.00')
        rs = [view_line(L)['reconciliation'] for L in (L9, L10, LD)]
        check('s329 X24 "other insurance paid", "not covered" or "denied": no check runs; "can\'t check these figures"',
              all(r['outcome'] == 'unsupported' and r['checks'] == [] and r['finding'] == eob.CANT_CHECK_FIGURES
                  and r['sentence'] == eob.UNSUPPORTED for r in rs))

        # ── X25: one field of C1 missing ──
        _r, L11 = add_line(E2, billed='300.00', allowed='200.00', provider_discount='100.00', your_share='50.00')
        r11 = view_line(L11)['reconciliation']
        c1, c2, c3 = r11['checks']
        check('s329 X25 one field of C1 missing: C1 says not enough information (naming it); C2 still runs, complete',
              c1['outcome'] == 'missing' and c1['sentence'] == eob.NOT_ENOUGH and c1['missing'] == ['Plan paid']
              and c2['outcome'] == 'reconcile' and c3['outcome'] == 'missing' and r11['outcome'] == 'reconcile')

        # ── X26: nothing moved ──
        listing()
        check('s329 X26 lines, links, reconciliation and confirmation, either outcome, move no figure on any page '
              '(medical bills, dates, attention, the health summary)', snap() == before_lines)

        # ── Signed figures (Rob 2026-11-27): a reversal is printed negative, and the arithmetic uses the signs ──
        r_rev, LV = add_line(E2, allowed='-150.00', plan_paid='-120.00', your_share='-30.00', status='adjusted')
        with db_session() as s:
            rev = s.get(EobLine, LV)
            stored = (rev.allowed, rev.plan_paid, rev.your_share) if rev else None
        rv = view_line(LV)
        check('s329 signed (a) a reversal line with negative figures is stored as printed and reconciles: '
              '-150.00 = -120.00 + -30.00', r_rev.status_code == 200 and stored == (-150.0, -120.0, -30.0)
              and rv['reconciliation']['outcome'] == 'reconcile'
              and [f['shown'] for f in rv['figures']] == ['-$150.00', '-$120.00', '-$30.00'])
        _r, LM = add_line(E2, allowed='0.00', plan_paid='-50.00', your_share='50.00')
        _r, LX = add_line(E2, allowed='100.00', plan_paid='-60.00', your_share='40.00')
        rm, rx = view_line(LM)['reconciliation'], view_line(LX)['reconciliation']
        check('s329 signed (a) mixed signs: 0.00 = -50.00 + 50.00 reconciles; 100.00 = -60.00 + 40.00 does not (the '
              'magnitudes would add to 100.00) - "don\'t reconcile as entered", with the signed working',
              rm['outcome'] == 'reconcile' and rx['outcome'] == 'mismatch'
              and rx['sentence'] == "These figures don't reconcile as entered: allowed $100.00, but plan paid -$60.00 "
                                    "plus your share $40.00 is -$20.00. Check them against your EOB."
              and rx['checks'][0]['figures'][-1]['value'] == '120.00')
        neg_left = add_line(E2, deductible_left='-10.00')[0]
        neg_oop = add_line(E2, oop_left='-1.00')[0]
        check('s329 signed: only the plan\'s running totals (deductible left, out-of-pocket left) still refuse a minus '
              'sign; every other figure takes it as printed', neg_left.status_code == 400 and neg_oop.status_code == 400
              and eob.UNSIGNED_FIGURES == ('deductible_left', 'oop_left'))
        stmt(names[4], account_number='RV-1', statement_date=d(-12), amount=120)
        stmt(names[5], account_number='RV-2', statement_date=d(-12), amount=180)
        BV1, BV2 = acct_of(names[4])['statements'][0]['id'], acct_of(names[5])['statements'][0]['id']
        _r, LO = add_line(E2, your_share='150.00')
        _r, LR2 = add_line(E2, your_share='-30.00')
        for L in (LO, LR2):
            for B in (BV1, BV2):
                post(f'/api/medical-bills/eob-lines/{L}/link', {'bill_statement_id': B, 'linked': True})
        with db_session() as s:
            cv1, cv2 = eob.compare_bill(s, BV1), eob.compare_bill(s, BV2)
        outputs.extend([cv1, cv2])
        check('s329 signed (b) an original line and its reversal on one bill: 150.00 + -30.00 against $120.00 - "These '
              'records match."; against $180.00 - "These records don\'t match."',
              cv1['finding'] == eob.MATCH and [f['value'] for f in cv1['figures']] == ['120.00', '120.00']
              and cv2['finding'] == eob.DONT_MATCH and [f['value'] for f in cv2['figures']] == ['180.00', '120.00', '60.00'])
        etree = ast.parse((BASE / 'core' / 'eob.py').read_text(encoding='utf-8'))
        abs_calls = [n.lineno for n in ast.walk(etree) if isinstance(n, ast.Call)
                     and (getattr(n.func, 'id', None) == 'abs' or getattr(n.func, 'attr', None) in ('copy_abs', '__abs__'))]
        check(f's329 signed (c) core/eob.py takes no absolute value of any figure: no abs() or copy_abs() ({abs_calls})',
              not abs_calls and not re.search(r'\babs\(|copy_abs|__abs__', (BASE / 'core' / 'eob.py').read_text(encoding='utf-8')))

        # ── No file in the repository drops a kept trigger or deletes or updates a protected row ──
        hits = _scan_protected_writes(BASE, db.IMMUTABLE_HEALTH_TABLES, [m.__name__ for m in db._KEPT_MODELS.values()])
        probes = ['DROP TRIG' + 'GER gw_kept_eob_lines_no_delete',
                  'DELETE FROM ' + 'medical_bill_statements WHERE id = 1',
                  's.query(' + 'MedicalBillStatement).filter_by(id=1).delete()']
        from pathlib import Path as _P
        fake = _P(tempfile.mkdtemp(prefix='gw_s329_scan_', dir=str(ctx.TMP)))
        (fake / 'probe.py').write_text('\n'.join(probes) + '\n', encoding='utf-8')
        fake_hits = _scan_protected_writes(fake, db.IMMUTABLE_HEALTH_TABLES, [m.__name__ for m in db._KEPT_MODELS.values()])
        check(f's329 no file in the repository (app or tests) drops a gw_kept_ trigger or deletes or updates a protected '
              f'table\'s rows ({hits}); the scan catches each of the three ways ({len(fake_hits)} of 3)',
              not hits and len(fake_hits) == 3)

        # ── The routes, each through _statement: no speaker, a 409 ──
        with db_session() as s:
            sp = s.query(AppSetting).filter_by(key='speaker_person_id').first().value
            s.query(AppSetting).filter_by(key='speaker_person_id').delete()
            s.commit()
        n409 = [add_line(E2, your_share='1.00')[0].status_code,
                post(f'/api/medical-bills/eob-lines/{L2}/link', {'bill_statement_id': B2}).status_code,
                post(f'/api/medical-bills/eob-lines/{L7}/confirm', {}).status_code]
        with db_session() as s:
            s.add(AppSetting(key='speaker_person_id', value=sp))
            s.commit()
        check(f's329 every EOB route is a person\'s statement: no one answering, a 409 ({n409})', n409 == [409, 409, 409])

        # ── Kinds and vocabulary, over every result ──
        L = listing()
        outputs.append(L)
        figs = [x for o in outputs for x in _walk(o) if 'shown' in x and 'value' in x]
        check(f's329 design §2: every figure returned carries its kind ({len(figs)} figures)',
              len(figs) > 20 and all(x.get('kind') in eob.KINDS and x.get('source') for x in figs))
        recs = [x for o in outputs for x in _walk(o) if 'outcome' in x and 'checks' in x]
        want = {'reconcile': eob.RECONCILE, 'mismatch': eob.DONT_RECONCILE, 'mismatch_as_printed': eob.DONT_RECONCILE,
                'unsupported': eob.CANT_CHECK_FIGURES, 'not_enough': eob.NOT_ENOUGH}
        rows = [x for r in recs for x in r['checks']]
        row_want = {'reconcile': eob.RECONCILE, 'mismatch': eob.DONT_RECONCILE, 'missing': eob.NOT_ENOUGH}
        cmps = [x for o in outputs for x in _walk(o) if 'bill_statement_id' in x and 'finding' in x]

        def cmp_ok(x):
            f = {y['name']: y['value'] for y in x['figures']}
            if x['finding'] == eob.MATCH:
                return f.get('bill_amount') is not None and f['bill_amount'] == f.get('lines_total')
            if x['finding'] == eob.DONT_MATCH:
                return f.get('bill_amount') is not None and f['bill_amount'] != f.get('lines_total') and 'difference' in f
            return x['finding'] == eob.NOT_ENOUGH and not x['figures']
        text_all = json.dumps(outputs)
        check('s329 X27 each fixed finding appears only in its defined case (spec §0.1): reconcile / don\'t reconcile / '
              'can\'t check / not enough, match / don\'t match - and the Stage 3 findings nowhere in Stage 1',
              recs and all(want[r['outcome']] == r['finding'] and r['sentence'].startswith(r['finding'][:-1]) for r in recs)
              and rows and all(row_want[x['outcome']] == x['finding'] for x in rows)
              and cmps and all(cmp_ok(x) and x['sentence'].startswith(x['finding'][:-1]) for x in cmps)
              and eob.WITHIN_ROUNDING not in text_all and eob.CANT_CHECK_CLAIM not in text_all
              and {o for o in (r['outcome'] for r in recs)} >= {'reconcile', 'mismatch', 'mismatch_as_printed',
                                                                 'unsupported', 'not_enough'})
        src = (BASE / 'core' / 'eob.py').read_text(encoding='utf-8')
        check('s329 X27 the findings are spec §0.1\'s words, verbatim',
              eob.FINDINGS == ('These records match.', 'Within rounding.', "These records don't match.",
                               "These figures don't reconcile.", "I don't have enough information to compare them.",
                               "Groundwork can't check this claim.", "Groundwork can't check these figures.")
              and eob.UNSUPPORTED == ("Groundwork can't check these figures: this EOB line includes amounts the "
                                      "reconciliation doesn't cover.")
              and eob.AS_PRINTED == ("These figures don't reconcile as printed on your EOB. You may want to ask your "
                                     "insurer to review them.")
              and not re.search(r'you owe|overcharg|\berror\b|you should|we recommend|they made a mistake|you\'re owed',
                                ' '.join(_strings(src)), re.I))
        check('s329 the line rule 7 notice is served with every comparison', L['notice'] == eob.NOTICE
              and 'it can make mistakes' in eob.NOTICE)
        with db_session() as s:
            hb.refresh(s)
        check('s329 L10/H6 a claim number is health data: the scrubber removes it from anything bound for a log or the model',
              'CLM-S329-7781' not in (hb.scrub('a note about CLM-S329-7781 today') or ''))

        # ── The screen ──
        app = ctx.app_src if hasattr(ctx, 'app_src') else (BASE / 'static' / 'js' / 'app.js').read_text(encoding='utf-8')
        card = app[app.index('function _eobStatement('):app.index('async function _mbDo(')]
        check('s329 the screen: "Add the lines from this EOB" on an insurer statement, each line\'s finding and "Which bill '
              'is this for?" with the candidates; every finding from the server',
              "x.source === 'insurer' ? _eobStatement(x)" in app and 'Add the lines from this EOB' in card
              and 'Which bill is this for?' in card and 'esc(r.sentence' in card and 'esc(cmp.sentence' in card
              and 'L.candidates_sentence' in card and '/api/medical-bills/eob-lines' in app
              and not any(f[:-1] in card for f in eob.FINDINGS))

        # ── §9: every forbidden path, against each protected table ──
        with db_session() as s:
            link_row = s.query(EobLink).filter_by(eob_line_id=L1).first().id
            conf_row = s.query(EobLineConfirmation).filter_by(eob_line_id=L6).first().id
        targets = {'medical_bill_statements': (MedicalBillStatement, B1, 'amount', 1.0),
                   'eob_lines': (EobLine, L1, 'your_share', 1.0),
                   'eob_links': (EobLink, link_row, 'linked', False),
                   'eob_line_confirmations': (EobLineConfirmation, conf_row, 'kind', 'changed')}
        # EOB build Stage 2 added the plan tables to the registry after these four (s330 tries every path on them), so
        # this reads "Stage 1's four tables are protected", no longer "only these four".
        check('s329 §9 Stage 1\'s four tables are protected, each with a model, from the one registry',
              tuple(db.IMMUTABLE_HEALTH_TABLES[:4]) == tuple(targets) and set(targets) <= set(db._KEPT_MODELS)
              and set(db._KEPT_MODELS) == set(db.IMMUTABLE_HEALTH_TABLES))

        def raw_row(table, rid):
            con = sqlite3.connect(str(db.DB_PATH))
            try:
                return con.execute(f'SELECT * FROM {table} WHERE id = ?', (rid,)).fetchone()
            finally:
                con.close()

        def refused(fn):
            try:
                with db_session() as s:
                    fn(s)
                    s.commit()
                return False, ''
            except Exception as e:          # noqa: BLE001 - every refusal is the point
                return True, str(e)

        for table, (M, rid, col, val) in targets.items():
            row_before = raw_row(table, rid)
            sql_val = 0 if isinstance(val, bool) else (repr(val) if isinstance(val, str) else val)
            paths = {
                'an ORM attribute edit': lambda s: setattr(s.get(M, rid), col, val),
                'a bulk query.update': lambda s: s.query(M).filter(M.id == rid).update({col: val}, synchronize_session=False),
                'session.delete': lambda s: s.delete(s.get(M, rid)),
                'a bulk query.delete': lambda s: s.query(M).filter(M.id == rid).delete(synchronize_session=False),
                'raw text UPDATE': lambda s: s.execute(text(f'UPDATE {table} SET {col} = {sql_val} WHERE id = {rid}')),
                'raw text DELETE': lambda s: s.execute(text(f'DELETE FROM {table} WHERE id = {rid}')),
            }
            results = {name: refused(fn) for name, fn in paths.items()}
            # the database alone, with the ORM listeners taken off: the triggers still refuse the ORM's own paths
            event.remove(M, 'before_update', db._refuse_kept_update)
            event.remove(M, 'before_delete', db._refuse_kept_delete)
            try:
                results['an ORM edit with the listeners off'] = refused(paths['an ORM attribute edit'])
                results['session.delete with the listeners off'] = refused(paths['session.delete'])
            finally:
                event.listen(M, 'before_update', db._refuse_kept_update)
                event.listen(M, 'before_delete', db._refuse_kept_delete)
            other = {}
            for verb, q in (('update', f'UPDATE {table} SET {col} = {sql_val} WHERE id = {rid}'),
                            ('delete', f'DELETE FROM {table} WHERE id = {rid}')):
                con = sqlite3.connect(str(db.DB_PATH), timeout=15)
                try:
                    con.execute(q)
                    con.commit()
                    other[verb] = (False, '')
                except sqlite3.DatabaseError as e:
                    con.rollback()
                    other[verb] = (True, str(e))
                finally:
                    con.close()
            results['another program, raw UPDATE'] = other['update']
            results['another program, raw DELETE'] = other['delete']
            row_after = raw_row(table, rid)
            failed = [n for n, (ok, _m) in results.items() if not ok]
            db_level = [n for n in results if 'listeners off' in n or 'bulk' in n or 'raw' in n]
            check(f's329 §9 {table}: every forbidden path fails ({", ".join(results)}), and the row is unchanged',
                  not failed and row_before is not None and row_after == row_before
                  and all(db.KEPT_MESSAGE in results[n][1] for n in db_level)
                  and 'kept, never edited' in results['an ORM attribute edit'][1])
            if failed:
                print(f'        {table}: not refused: {failed}')
        check('s329 §9 an INSERT is still allowed: a correction is a new row (the lines and links above were all inserts)',
              all(x is not None for x in (L1, L11, link_row, conf_row)))

        # ── §9 / Rob's qualification: the triggers as INSTALLED, read from sqlite_master ──
        def triggers_ok(trig):
            want_names = set(db.kept_trigger_names())
            return want_names <= set(trig) and all(
                trig[n][0] == t and f'BEFORE {verb} ON {t}' in trig[n][1] and 'RAISE(ABORT' in trig[n][1]
                and db.KEPT_MESSAGE in trig[n][1]
                for t in db.IMMUTABLE_HEALTH_TABLES for n, verb in ((f'gw_kept_{t}_no_update', 'UPDATE'),
                                                                     (f'gw_kept_{t}_no_delete', 'DELETE')))
        con = sqlite3.connect(str(gate_path))
        try:
            gate_trig = {n: (t, s_) for n, t, s_ in con.execute(
                "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'trigger'")}
            gate_tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        finally:
            con.close()
        con = sqlite3.connect(str(db.DB_PATH))
        try:
            copy_trig = {n: (t, s_) for n, t, s_ in con.execute(
                "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'trigger'")}
        finally:
            con.close()
        check(f's329 §9 the gate\'s own database has both triggers on every protected table, read from sqlite_master '
              f'({len(gate_trig)} triggers) - and so has this section\'s disposable copy of it',
              triggers_ok(gate_trig) and triggers_ok(copy_trig) and str(db.DB_PATH) != str(gate_path))

        folder = BASE / 'tests' / 'schema'
        import migrate
        older = sorted(f for f in folder.glob('*.sql') if f.stem != migrate.SCHEMA_VERSION)
        previous = older[-1]

        def upgrade(path, with_row):
            env = dict(os.environ, GROUNDWORK_DATA_DIR=tempfile.mkdtemp(prefix='gw_s329_'))
            r = subprocess.run([sys.executable, '-c', UPGRADE, str(path), '1' if with_row else '0'], cwd=str(BASE),
                               env=env, capture_output=True, text=True, encoding='utf-8', timeout=180)
            try:
                return json.loads(r.stdout.strip().splitlines()[-1])
            except Exception:              # noqa: BLE001 - reported as a failure
                return {'error': (r.stderr or 'no output')[-400:]}

        up = upgrade(previous, True)
        ok_up = (not up.get('error') and up.get('stored_after') == migrate.SCHEMA_VERSION and triggers_ok(up['triggers'])
                 and 'corrects_statement_id' in up['statement_columns']
                 and {'eob_lines', 'eob_links', 'eob_line_confirmations'} <= set(up['tables'])
                 and up['refused'] == {'update': True, 'delete': True} and up['row_after'] == up['row_before'])
        check(f's329 §9 a database upgraded from the previous fixture ({previous.stem}) has every trigger in its '
              f'sqlite_master, the new column and tables, and refuses UPDATE and DELETE on its existing statement', ok_up)
        if not ok_up:
            print(f'        {json.dumps(up)[:600]}')
        clock = folder / '20261019-medical-bills.sql'
        if clock.exists():
            upc = upgrade(clock, True)
            ok_c = (not upc.get('error') and triggers_ok(upc.get('triggers') or {}) and upc['row_before'] is not None
                    and upc['refused'] == {'update': True, 'delete': True} and upc['row_after'] == upc['row_before'])
            check('s329 §9 a database from before item 109\'s clock step (20261019-medical-bills, with a statement) '
                  'still upgrades: the one migration step that rewrites every table\'s rows runs before the triggers '
                  'are installed, and the statement is protected afterwards', ok_c)
            if not ok_c:
                print(f'        {json.dumps(upc)[:600]}')

        # ── Rob's protection 3: the registry classifies every Health table ──
        meta_problems = db.health_table_classification(db.Base.metadata.tables)
        gate_problems = db.health_table_classification(gate_tables)
        check(f's329 registry: every Health table in the models, in the gate\'s database and in the upgraded one is in '
              f'IMMUTABLE_HEALTH_TABLES or HEALTH_TABLES_EXEMPT ({meta_problems + gate_problems})',
              not meta_problems and not gate_problems and not up.get('classification'))
        tables = list(db.Base.metadata.tables)
        mut = {
            'a new eob_ table': db.health_table_classification(tables + ['eob_checks']),
            'a new inquiry_ table': db.health_table_classification(tables + ['inquiry_events']),
            # health_plan_copays was the probe until Stage 2 made it a real, protected table
            'a new health_ table': db.health_table_classification(tables + ['health_plan_drug_tiers']),
            'a listed table that is gone': db.health_table_classification([t for t in tables if t != 'eob_links']),
        }
        check('s329 registry mutations caught: an unclassified eob_ / inquiry_ / health_ table, or a listed table that is '
              'not a table, fails the gate', all(mut.values()))
        check('s329 registry: no table is both protected and exempt, and every exemption gives its reason',
              not set(db.IMMUTABLE_HEALTH_TABLES) & set(db.HEALTH_TABLES_EXEMPT)
              and all(str(v).strip() for v in db.HEALTH_TABLES_EXEMPT.values()))

        # ── Rob's protection 3 and condition 5: no network, nothing sent, only the screen reads it ──
        tree = ast.parse(src)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported |= {node.module or ''} | {f'{node.module}.{a.name}' for a in node.names}
        bad = sorted(m for m in imported if m.split('.')[0] in NET_ROOTS or m in NET_MODULES
                     or any(m.startswith(x + '.') for x in NET_MODULES))
        calls = {getattr(n.func, 'attr', getattr(n.func, 'id', '')) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        check(f's329 core/eob.py imports no network, mail or messaging library ({sorted(imported)})',
              not bad and not calls & {'urlopen', 'urlretrieve', 'sendmail', 'send_message', 'create_connection',
                                       'post', 'open', 'print', 'write_text', 'write_bytes', 'copy', 'system'})
        server_src = (BASE / 'server.py').read_text(encoding='utf-8')
        routes = server_src[server_src.index("@medical_bp.route('/eob-lines', methods=['GET'])"):
                            server_src.index("@medical_bp.route('/<int:account_id>/lines', methods=['GET'])")]
        check('s329 no EOB route sends anything: GET reads, POST writes the person\'s statement; no network, mail, file or '
              'model', routes.count('@medical_bp.route') == 11         # Stage 3: the check, the choice; Stage 4: the five card routes
              and not re.search(r'egress|urlopen|requests\.|smtplib|send_file|webbrowser|subprocess|callAI|_ai_chat|'
                                r'open\(|write_text|logging\.|print\(', routes))
        users = []
        for p in [*BASE.glob('*.py'), *(BASE / 'core').glob('*.py'), *(BASE / 'scripts').rglob('*.py')]:
            if p.name in ('eob.py', 'server.py') and p.parent.name in ('core', BASE.name):
                continue
            if p.name == 'inquiry.py' and p.parent.name == 'core':
                continue        # Stage 4 (EOB_STAGE_4_INQUIRY_CARD.md §7): the card reads the check and comparison
                continue
            t = p.read_text(encoding='utf-8', errors='replace')
            if re.search(r'from core import[^\n]*\beob\b|from core\.eob\b|import core\.eob|\beob\.(reconcile|compare_bill|'
                         r'line_view|listing|current_links|check|choose|compute|history_sentence)\b', t):
                users.append(p.relative_to(BASE).as_posix())
            if '_disposable_db' in t or '_kept_rows' in t:
                users.append(p.relative_to(BASE).as_posix() + ' (a test-only database helper)')
        check(f's329 nothing outside the screen\'s routes uses an EOB result to decide something, and nothing in the app '
              f'uses a test-only database helper ({users})', not users and not (BASE / 'smoke_sections' / '_kept_rows.py').exists() and server_src.count('from core import eob') == 7)
        flat = lambda t: ' '.join(t.replace('#', ' ').split())
        dsrc = flat((BASE / 'core' / 'database.py').read_text(encoding='utf-8'))
        msrc = flat((BASE / 'migrate.py').read_text(encoding='utf-8'))
        check('s329 condition 4: the code and this section state the honest boundary - application mistakes and ordinary '
              'access paths, not a determined person with direct control of the database file',
              'these triggers protect the records from application mistakes and ordinary access paths' in dsrc
              and 'They do not protect against a determined person with direct control of the database file' in dsrc
              and 'not a person with the file and a SQLite tool' in msrc
              and 'the triggers protect the records against application mistakes and ordinary access paths' in flat(__doc__ or '')
              and 'They do not protect against a determined person with direct control of the database file' in flat(__doc__ or ''))
    finally:
        pass        # nothing to take away: the disposable database, and every row in it, is discarded whole
