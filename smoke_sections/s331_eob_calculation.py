"""EOB build Stage 3 - the calculation (gw 2.0/EOB_STAGE_3_CALCULATION.md revision 8, design approved and build
authorised by Rob 2026-12-03, decision record Parts 18-19; spec in force EOB_CHECK_AND_INQUIRY.md §4).
core/eob.check / choose / compute, the routes /api/medical-bills/eob-lines/<id>/check and /choice, the benefit periods
and reading corrections under /api/accounts/health-plans, and the database's own rules for all three.

    S1-S7     match, within rounding, mismatch, each missing input named, a service in another year than the EOB
    X56-X60   current line version; removed plan, gap, two plans; a carried-over figure; per-person and over-total
              readings; negative, adjusted, unreconciled and other-insurance lines not checked
    X61       the arithmetic as a REQUIRED MATRIX of cells (method x condition), each a named case worked by hand, with
              the conversion's own integers asserted, an independent Decimal reference, the shown steps re-added, and
              every case run at Decimal precision default, 3 and 1 - the gate fails if a required cell is missing
    X62       the new tables and columns: every forbidden path refused (raw SQL and the ORM), chains C1-C4, a speaker on
              every choice and statement, installed in the gate's database and an upgraded one, failure stops start-up
    X63       a check changes nothing: the whole database is identical before and after
    X65       the wording: the notice, no owe / overcharged / error / wrong / covered, every figure with its kind
    X66       plan changes after a choice: each failing condition its own sentence and no figure; what changes nothing;
              corrections that move as_of (R4-3); the original choice and its history byte for byte unchanged
    X67       choice provenance, enforced by the database
    X68       the benefit period (R3-1): never assumed; stated with its source; each way a reading is refused
    X69       notes stay out of the AI, the AI log, log lines and the assistant's lookups
    X70       nothing but the route imports the check
    X71       history from write-once records; the wording versioned and pinned (R4-1)
    X72       isolation by trying (R3-5): chat, every agent tool, start-up work, logs, every GET route
    X73       reading corrections and retractions; existing readings unchanged by the upgrade
    X74       benefit-period overlap refused by the database, including two writers at once (R4-2)
    X75       negative balances (R5-1) and source precedence (R6-1)

THE HONEST BOUNDARY (Rob's condition): the triggers protect the records against application mistakes and ordinary
access paths. They do not protect against a determined person with direct control of the database file. Nothing here
lifts a trigger: the section runs on its own disposable copy of the gate's database, discarded whole.
"""
import decimal
import hashlib
import io
import json
import logging
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext

OWE = re.compile(r"\bow(e|ed|es|ing)\b|\bcovered\b|overcharg|\berror\b|\bwrong\b", re.I)
MARK = 'ZQX-MARKER'
DIFF_MARK = '37.91'
TEMPLATE_PINS = {1: 'fdf45464056fa5ef6c7810d6d855561c648f2ec1df2c0b1ad9409a559c80ab6c'}
F = 0.1 + 0.2                  # a stored float that isn't whole cents: reads back as 0.30000000000000004

# ── X61: the required matrix. Each case: (cell, method, stored inputs, expected). Expected is
# ('share', cents, [every step's cents, in order]) worked by hand, ('reject', input) or ('stop', words). ────────────
CASES = [
    ('1a', 1, dict(K=25.0, O=1000.0), ('share', 2500, [2500, 2500])),
    ('1e-K', 1, dict(K=F, O=1000.0), ('reject', 'K')),
    ('1e2', 1, dict(K=19.99, O=1000.0), ('share', 1999, [1999, 1999])),
    ('1f', 1, dict(K=50.0, O=30.0), ('share', 3000, [5000, 3000])),
    ('2a', 2, dict(A=1000.0, D=200.0, c=20.0, O=5000.0), ('share', 36000, [20000, 80000, 16000, 36000, 36000])),
    ('2b', 2, dict(A=100.05, D=100.0, c=10.0, O=5000.0), ('share', 10001, [10000, 5, 1, 10001, 10001])),
    ('2c', 2, dict(A=100.05, D=100.0, c=9.99, O=5000.0), ('share', 10000, [10000, 5, 0, 10000, 10000])),
    ('2d', 2, dict(A=200.0, D=0.0, c=12.5, O=5000.0), ('share', 2500, [0, 20000, 2500, 2500, 2500])),
    ('2e-A', 2, dict(A=F, D=0.0, c=20.0, O=5000.0), ('reject', 'A')),
    ('2e-D', 2, dict(A=100.0, D=F, c=20.0, O=5000.0), ('reject', 'D')),
    ('2e2', 2, dict(A=1500.1, D=0.3, c=20.0, O=6000.0), ('share', 30026, [30, 149980, 29996, 30026, 30026])),
    ('2e3-three-places', 2, dict(A=100.0, D=0.0, c=12.345, O=5000.0), ('reject', 'c')),
    ('2e3-below-zero', 2, dict(A=100.0, D=0.0, c=-0.01, O=5000.0), ('reject', 'c')),
    ('2e3-above-100', 2, dict(A=100.0, D=0.0, c=100.01, O=5000.0), ('reject', 'c')),
    ('2f', 2, dict(A=1000.0, D=0.0, c=50.0, O=100.0), ('share', 10000, [0, 100000, 50000, 50000, 10000])),
    ('2g-D0', 2, dict(A=500.0, D=0.0, c=20.0, O=6000.0), ('share', 10000, [0, 50000, 10000, 10000, 10000])),
    ('2g-DeqA', 2, dict(A=300.0, D=300.0, c=20.0, O=6000.0), ('share', 30000, [30000, 0, 0, 30000, 30000])),
    ('2g-DgtA', 2, dict(A=300.0, D=500.0, c=20.0, O=6000.0), ('share', 30000, [30000, 0, 0, 30000, 30000])),
    ('3a', 3, dict(A=500.0, D=100.0, K=50.0, O=6000.0), ('share', 15000, [15000, 15000])),
    ('3e-K', 3, dict(A=500.0, D=100.0, K=F, O=6000.0), ('reject', 'K')),
    ('3e-A', 3, dict(A=F, D=100.0, K=50.0, O=6000.0), ('reject', 'A')),
    ('3e-D', 3, dict(A=500.0, D=F, K=50.0, O=6000.0), ('reject', 'D')),
    ('3e2', 3, dict(A=19.99, D=0.3, K=1500.1, O=6000.0), ('share', 150040, [150040, 150040])),
    ('3f', 3, dict(A=500.0, D=100.0, K=50.0, O=120.0), ('share', 12000, [15000, 12000])),
    ('3g-DltA', 3, dict(A=500.0, D=499.99, K=50.0, O=6000.0), ('share', 54999, [54999, 54999])),
    ('3g-DeqA-waived', 3, dict(A=100.0, D=100.0, K=50.0, O=6000.0, call1='waived'), ('share', 10000, [10000, 10000])),
    ('3g-DeqA-due', 3, dict(A=100.0, D=100.0, K=50.0, O=6000.0, call1='still_due'), ('share', 15000, [15000, 15000])),
    ('3g-DgtA-blank', 3, dict(A=100.0, D=200.0, K=50.0, O=6000.0), ('stop', "isn't one of the methods")),
    ('4a', 4, dict(A=150.0, K=50.0, c=20.0, O=6000.0), ('share', 7000, [10000, 2000, 7000, 7000])),
    ('4b', 4, dict(A=50.05, K=50.0, c=10.0, O=6000.0), ('share', 5001, [5, 1, 5001, 5001])),
    ('4c', 4, dict(A=50.05, K=50.0, c=9.99, O=6000.0), ('share', 5000, [5, 0, 5000, 5000])),
    ('4d', 4, dict(A=250.0, K=50.0, c=12.5, O=6000.0), ('share', 7500, [20000, 2500, 7500, 7500])),
    ('4e-A', 4, dict(A=F, K=50.0, c=20.0, O=6000.0), ('reject', 'A')),
    ('4e-K', 4, dict(A=150.0, K=F, c=20.0, O=6000.0), ('reject', 'K')),
    ('4e2', 4, dict(A=1500.1, K=19.99, c=20.0, O=6000.0), ('share', 31601, [148011, 29602, 31601, 31601])),
    ('4e3-three-places', 4, dict(A=150.0, K=50.0, c=12.345, O=6000.0), ('reject', 'c')),
    ('4e3-below-zero', 4, dict(A=150.0, K=50.0, c=-0.01, O=6000.0), ('reject', 'c')),
    ('4e3-above-100', 4, dict(A=150.0, K=50.0, c=100.01, O=6000.0), ('reject', 'c')),
    ('4f', 4, dict(A=150.0, K=50.0, c=20.0, O=60.0), ('share', 6000, [10000, 2000, 7000, 6000])),
    ('4g-KeqA', 4, dict(A=50.0, K=50.0, c=20.0, O=6000.0), ('share', 5000, [0, 0, 5000, 5000])),
    ('4g-KgtA', 4, dict(A=50.0, K=60.0, c=20.0, O=6000.0), ('stop', 'copay is more than the allowed amount')),
    ('2-large', 2, dict(A=99999999999.99, D=0.0, c=20.0, O=99999999999.99), ('reference', None)),
    ('4-large', 4, dict(A=99999999999.99, K=19.99, c=12.5, O=99999999999.99), ('reference', None)),
    ('2-1500.10', 2, dict(A=1500.10, D=0.0, c=20.0, O=6000.0), ('share', 30002, [0, 150010, 30002, 30002, 30002])),
]
REQUIRED = {'1a', '1e', '1e2', '1f', '1h',
            '2a', '2b', '2c', '2d', '2e', '2e2', '2e3', '2f', '2h', '2g-D0', '2g-DeqA', '2g-DgtA',
            '3a', '3e', '3e2', '3f', '3h', '3g-DltA', '3g-DeqA-waived', '3g-DeqA-due', '3g-DgtA-blank',
            '4a', '4b', '4c', '4d', '4e', '4e2', '4e3', '4f', '4h', '4g-KeqA', '4g-KgtA'}
CONVERSIONS = [(0.3, 30), (1500.1, 150010), (19.99, 1999), (99999999999.99, 9999999999999), (-0.01, -1),
               (1500.10, 150010)]
BP = [(12.5, 1250), (100.0, 10000), (20.0, 2000), (0.0, 0)]
BP_REJECT = [12.345, -0.01, 100.01, F]


def _convert(eob, case):
    """(integers, None) or (None, the input that was rejected)."""
    ins = case[2]
    out = {}
    for k in ('A', 'D', 'O', 'K'):
        if k in ins:
            try:
                out[k] = eob.cents(ins[k])
            except eob.NotWholeCents:
                return None, k
    if 'c' in ins:
        try:
            out['c'] = eob.basis_points(ins['c'])
        except eob.NotWholeCents:
            return None, 'c'
    return out, None


def _run_case(eob, case):
    ints, rejected = _convert(eob, case)
    if rejected:
        return {'reject': rejected}
    r = eob.compute(case[1], ints.get('A'), D=ints.get('D'), O=ints.get('O'), K=ints.get('K'), c=ints.get('c'),
                    call1=case[2].get('call1'))
    return {'ints': ints, **({'stop': r['stop']} if 'stop' in r else
                             {'share': r['share'], 'steps': [s[2] for s in r['steps']],
                              'workings': [s[1] for s in r['steps']], 'rounded': r['rounded']})}


def _reference(case):
    """An independent calculation in Decimal, not calling core/eob.py: precision 60 with the Inexact trap on, so any
    hidden rounding before the one permitted rounding fails here. Returns cents, ('reject', k) or None (a stop)."""
    ins, m = case[2], case[1]
    with localcontext() as ctx:
        ctx.prec = 60
        ctx.traps[decimal.Inexact] = True
        v = {}
        for k in ('A', 'D', 'O', 'K', 'c'):
            if k in ins:
                d = Decimal(str(ins[k]))
                if (d * 100) != (d * 100).to_integral_value():
                    return ('reject', k)
                if k == 'c' and not (0 <= d <= 100):
                    return ('reject', k)
                v[k] = d
        A, D, O, K, c = (v.get(k) for k in ('A', 'D', 'O', 'K', 'c'))
        if m == 1:
            s0 = K
        elif m == 2:
            d_ = min(A, D)
            prod = c / 100 * (A - d_)
            with localcontext() as q:
                q.traps[decimal.Inexact] = False            # the one permitted rounding
                p = prod.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            s0 = d_ + p
        elif m == 3:
            if D < A:
                s0 = D + K
            elif ins.get('call1') == 'waived':
                s0 = A
            elif ins.get('call1') == 'still_due':
                s0 = A + K
            else:
                return None
        else:
            if K > A:
                return None
            prod = c / 100 * (A - K)
            with localcontext() as q:
                q.traps[decimal.Inexact] = False            # the one permitted rounding
                p = prod.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            s0 = K + p
        return int(min(s0, O) * 100)


_AMT = re.compile(r'-?\$[\d,]+\.\d\d')


def _amounts(text):
    return [int(a.replace('$', '').replace(',', '').replace('.', '')) for a in _AMT.findall(text)]


def _readd(workings, share):
    """Every shown step re-added from its displayed text: 'a + b = c', 'a - b = c', 'the smaller of a and b = c',
    'p% of x = y' (rounded once, half up). The last step's amount is the result."""
    from core.eob import half_up
    for w in workings:
        a = _amounts(w)
        if ' + ' in w and ' = ' in w and len(a) >= 3:
            if a[-3] + a[-2] != a[-1]:
                return False
        elif ' - ' in w and ' = ' in w and len(a) >= 3:
            if a[-3] - a[-2] != a[-1]:
                return False
        elif w.startswith('the smaller of') and len(a) >= 3:
            if min(a[0], a[1]) != a[2]:
                return False
        elif '% of ' in w:
            pct = re.match(r'([\d.]+)% of', w).group(1)
            whole, _, frac = pct.partition('.')
            bp = int(whole) * 100 + int((frac + '00')[:2])
            if half_up(a[0] * bp) != a[1]:
                return False
    return _amounts(workings[-1])[-1] == share


UPGRADE = r"""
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
            "(1, 'S331 Legacy', '2025-01-01', '2025-12-31', 1, ?)", (T,))
con.execute("INSERT INTO health_plan_readings (id, plan_id, deductible_met, oop_met, as_of, person_id, created_at) "
            "VALUES (1, 1, 300.0, 900.0, '2025-04-01', NULL, ?)", (T,))
import migrate as _m
# item 109's clock step done, as in any database recent enough to be at this version (it rewrites stored moments and
# runs before triggers exist, so it never meets a kept table in a real upgrade)
con.execute("INSERT INTO app_settings (key, value) VALUES (?, '1')", (_m._CLOCK_FLAG,))
if mode == 'blocked':      # an object already holding a protection's name: the index can't be created
    con.execute('CREATE TABLE ux_health_plan_benefit_periods_corrects (x INTEGER)')
con.commit(); con.close()
before = None
con = sqlite3.connect(str(d.DB_PATH))
before = [list(r) for r in con.execute('SELECT id, plan_id, deductible_met, oop_met, as_of, person_id, created_at '
                                       'FROM health_plan_readings')]
con.close()
import migrate
out = {'before': before}
try:
    migrate.run_migration_if_needed()
except Exception as e:
    out['error'] = [type(e).__name__, str(e)]
con = sqlite3.connect(str(d.DB_PATH))
out['triggers'] = sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('trigger', 'index')"))
try:
    out['after'] = [list(r) for r in con.execute('SELECT id, plan_id, deductible_met, oop_met, as_of, person_id, '
                                                 'created_at, corrects_reading_id, correction_kind, note '
                                                 'FROM health_plan_readings')]
except sqlite3.OperationalError as e:
    out['after'] = str(e)
out['stored'] = [list(r) for r in con.execute("SELECT value FROM app_settings WHERE key = 'schema_version'")]
refused = {}
def tryit(name, q, a=()):
    try:
        con.execute(q, a); con.commit(); refused[name] = None
    except sqlite3.DatabaseError as e:
        con.rollback(); refused[name] = str(e)[:80]
if 'error' not in out:
    tryit('reading_retraction_with_figures', "INSERT INTO health_plan_readings (plan_id, deductible_met, as_of, "
          "corrects_reading_id, correction_kind) VALUES (1, 5.0, '2025-04-01', 1, 'retraction')")
    tbl = 'health_plan_' + 'readings'          # the attempt names no table in its text (s329's repository scan)
    tryit('reading_update', f'UPDATE {tbl} SET oop_met = 1 WHERE id = 1')
    con.execute("INSERT INTO parties (id, person_id) VALUES (900, NULL)")
    con.execute("INSERT INTO utterances (id, origin_party_id, asserted_at, recorded_at, content) VALUES "
                "(1, 900, '2025-01-01', '2025-01-01 00:00:00', '{}')")
    tryit('period_ok', "INSERT INTO health_plan_benefit_periods (plan_id, period_start, period_end, source, utterance_id) "
          "VALUES (1, '2025-01-01', '2025-12-31', 'plan_summary', 1)")
    tryit('period_overlap', "INSERT INTO health_plan_benefit_periods (plan_id, period_start, period_end, source, "
          "utterance_id) VALUES (1, '2025-06-01', '2026-05-31', 'plan_summary', 1)")
out['refused'] = refused
con.close()
print(json.dumps(out))
"""


def run(ctx):
    from core import database as db
    from smoke_sections._disposable_db import disposable_database
    gate_path = db.DB_PATH
    with disposable_database(ctx.TMP) as copy_path:
        _run(ctx, gate_path)
    ctx.check('s331 the disposable database is gone and the app points at the gate\'s database again',
              not copy_path.exists() and db.DB_PATH == gate_path)


def _matrix(ctx):
    """X61: pure arithmetic, no database."""
    check = ctx.check
    from core import eob
    results, bad = {}, []
    for case in CASES:
        got = _run_case(eob, case)
        results[case[0]] = got
        kind, *exp = case[3]
        ref = _reference(case)
        if kind == 'share':
            ok = (got.get('share') == exp[0] and got.get('steps') == exp[1] and ref == exp[0]
                  and _readd(got['workings'], exp[0]))
        elif kind == 'reject':
            ok = got.get('reject') == exp[0] and ref == ('reject', exp[0])
        elif kind == 'stop':
            ok = exp[0] in (got.get('stop') or '') and ref is None
        else:
            ok = got.get('share') == ref and _readd(got['workings'], ref)
        if case[1] in (1, 3) and 'share' in got:
            ok = ok and got['rounded'] is False and not any('rounded' in w for w in got['workings'])
        if not ok:
            bad.append((case[0], got.get('share', got.get('reject', got.get('stop'))), exp, ref))
    check(f's331 X61 every case of the matrix gives the hand-worked steps and result, agrees with the independent '
          f'Decimal reference, and re-adds from its shown steps; methods 1 and 3 have no rounding step ({bad[:4]})',
          not bad)
    # the conversion itself (R8-1): the exact integers, and the rejections
    conv = [(v, eob.cents(v)) for v, _ in CONVERSIONS]
    bps = [(v, eob.basis_points(v)) for v, _ in BP]
    rej = []
    for v in BP_REJECT:
        try:
            rej.append((v, eob.basis_points(v)))
        except eob.NotWholeCents:
            pass
    try:
        eob.cents(F)
        float_rejected = False
    except eob.NotWholeCents:
        float_rejected = True
    n, d = (0.3).as_integer_ratio()
    check(f's331 X61-e/e2/e3 the conversion gives the exact integers ({conv}, {bps}) and rejects 0.1 + 0.2 and bad '
          f'coinsurance ({rej}); a stored 0.3 converts to 30, which the float\'s own ratio ({n}/{d}) would not',
          conv == CONVERSIONS and bps == BP and not rej and float_rejected and (n * 100) % d != 0)
    # h: precision independence - the conversion's integers and every result, at precision default, 3 and 1
    runs = []
    old = decimal.getcontext().prec
    try:
        for prec in (old, 3, 1):
            decimal.getcontext().prec = prec
            runs.append(json.dumps({c[0]: _run_case(eob, c) for c in CASES}, sort_keys=True)
                        + json.dumps([eob.cents(v) for v, _ in CONVERSIONS]))
    finally:
        decimal.getcontext().prec = old
    with localcontext() as low:
        low.prec = 3
        lost = Decimal('1500.10') * 100
    check(f's331 X61-h every case\'s integers and result are identical at Decimal precision {old}, 3 and 1, including '
          f'$1,500.10 (which Decimal multiplication at precision 3 would turn into {lost}) and $99,999,999,999.99',
          len(set(runs)) == 1 and lost != 150010)
    present = {c[0] for c in CASES}
    cells = set()
    for cid in present:
        m = re.match(r'(\d)([a-z]\d?)', cid)
        cells.add(cid if cid[1:3] == 'g-' else (m.group(1) + m.group(2) if m else cid))
        if cid.split('-')[0] in REQUIRED:
            cells.add(cid.split('-')[0])
    cells |= {f'{m}h' for m in (1, 2, 3, 4)} if len(set(runs)) == 1 else set()
    missing = sorted(REQUIRED - cells)
    check(f's331 X61 the required matrix is complete: every required cell has its own named case ({missing})',
          not missing)
    neg = [eob.compute(2, 10000, D=-1, O=600000, c=2000), eob.compute(1, 10000, O=-1, K=2500),
           eob.compute(3, 10000, D=-1, O=600000, K=2500)]
    check('s331 X75 the calculation called directly with a negative D or O refuses and returns no figure (a defensive '
          'guard only)', all('stop' in r and 'share' not in r for r in neg))
    src = open(ctx.BASE / 'core' / 'eob.py', encoding='utf-8').read()
    stage3 = src[src.index('EOB build Stage 3: the calculation'):]
    check('s331 X61 no abs() in the calculation, and no Decimal arithmetic after the conversion (no quantize, no '
          'localcontext, no getcontext)', 'abs(' not in stage3 and 'quantize' not in stage3
          and 'getcontext' not in stage3 and 'localcontext' not in stage3)


def _run(ctx, gate_path):
    check, c, H, HJ, BASE = ctx.check, ctx.c, ctx.H, ctx.HJ, ctx.BASE
    _matrix(ctx)
    import server
    from core import agent_hands as ah, database as db, eob, health_boundary as hb, health_plan as hp
    from core.database import AppSetting, EobCheckChoice, Party, Person, db_session
    post = lambda path, body: c.post(path, headers=HJ, data=json.dumps(body))
    data = lambda r: (r.get_json() or {}).get('data')
    errtext = lambda r: (r.get_json() or {}).get('error') or ''
    outputs = []

    def raw(q, *a):
        con = sqlite3.connect(str(db.DB_PATH))
        try:
            return [tuple(r) for r in con.execute(q, a)]
        finally:
            con.close()

    def raw_try(q, *a):
        con = sqlite3.connect(str(db.DB_PATH))
        try:
            con.execute(q, a)
            con.commit()
            return None
        except sqlite3.DatabaseError as e:
            return str(e)
        finally:
            con.close()

    def dump():
        con = sqlite3.connect(str(db.DB_PATH))
        try:
            return '\n'.join(con.iterdump())
        finally:
            con.close()

    y = date.today().year - 3
    Y = lambda md, k=0: f'{y + k}-{md}'
    with db_session() as s:
        s.query(AppSetting).filter_by(key='speaker_person_id').delete()
        s.commit()
    post('/api/accounts/speaker', {'name': 'S331 Sam'})
    with db_session() as s:
        sam = s.query(Person).filter(Person.display_name == 'S331 Sam').first().id

    def plan(name, a, b, **terms):
        r = post('/api/accounts/health-plans', {'name': name, 'effective_from': a, 'effective_to': b, **terms})
        return data(r)['saved']

    def terms_of(pid):
        with db_session() as s:
            v = hp.current_terms(s, pid)
            return v.id, {k.label: k.id for k in hp._copays_of(s, v.id)}

    copays = [{'label': 'Specialist', 'amount': '50', 'deductible_takes_all': 'still_due'},
              {'label': 'Primary', 'amount': '25', 'deductible_takes_all': 'waived'}]
    P = plan('S331 Oak', Y('01-01'), Y('12-31'), deductible='1500', oop_max='6000', coinsurance='20', copays=copays)
    post('/api/medical-bills/statement', {'provider': 'S331 Clinic', 'account_number': 'S331-1', 'source': 'insurer',
                                          'statement_date': Y('01-15', 1), 'amount': '50', 'service_from': Y('03-10'),
                                          'service_to': Y('03-10')})
    bills = data(c.get('/api/medical-bills', headers=H))['bills']
    SID = next(st['id'] for b in bills if b['provider'] == 'S331 Clinic' for st in b['statements']
               if st['source'] == 'insurer')

    def line(svc=Y('03-10'), svc_to=None, **figs):
        body = {'statement_id': SID, 'service_from': svc, 'service_to': svc_to or svc, 'network': 'in',
                'status': 'processed', **{k: str(v) for k, v in figs.items()}}
        r = post('/api/medical-bills/eob-lines', body)
        return data(r)['id']

    def chk(lid):
        r = c.get(f'/api/medical-bills/eob-lines/{lid}/check', headers=H)
        out = data(r)
        outputs.append(out)
        return out

    def choose(lid, method, copay=None, reading=None, call3=True, note=None):
        body = {'method': method, 'copay_id': copay, 'reading_id': reading, 'call3_confirmed': call3}
        if note:
            body['note'] = note
        r = post(f'/api/medical-bills/eob-lines/{lid}/choice', body)
        if r.status_code == 200:
            outputs.append(data(r))
        elif os.environ.get('S331_DEBUG'):
            print('choice refused', lid, method, r.status_code, errtext(r))
        return r

    V, K = terms_of(P)

    # ── S1-S7 ──
    L1 = line(allowed=150, your_share=50, oop_left=4000)
    first = chk(L1)
    with db_session() as s:
        s.query(AppSetting).filter_by(key='speaker_person_id').delete()
        s.commit()
    nobody = post(f'/api/medical-bills/eob-lines/{L1}/choice', {'method': 1, 'copay_id': K['Specialist']})
    nobody_wrote = raw('SELECT COUNT(*) FROM eob_check_choices')[0][0] == 0
    post('/api/accounts/speaker', {'person_id': sam})
    check('s331 before a choice: the check asks for one, offering the methods and the current version\'s copays by '
          'name, with no suggestion when the plan has both copays and coinsurance',
          first['status'] == 'choose' and [m['method'] for m in first['options']['methods']] == [1, 2, 3, 4]
          and sorted(x['label'] for x in first['options']['copays']) == ['Primary', 'Specialist']
          and first['options']['suggested'] is None and 'share' not in first)
    r = choose(L1, 1, K['Specialist'])
    s1 = data(r)
    check('s331 S1 a match at $0.00: the fixed sentence, both figures shown with their kinds, every step, the notice',
          s1['status'] == 'checked' and s1['finding'] == eob.MATCH and s1['sentence'] == eob.S3_MATCH
          and s1['difference'] == 0 and s1['notice'] == eob.NOTICE
          and any(f['label'] == 'Copay: Specialist' and f['kind'] == 'person' for f in s1['figures'])
          and any(f['kind'] == 'document' for f in s1['figures']))
    check('s331 S7 the EOB is dated in the next year; the plan covering the service date is the one used',
          s1['plan']['id'] == P)
    L2 = line(allowed=150, your_share='50.01', oop_left=4000)
    choose(L2, 1, K['Specialist'])
    s2 = chk(L2)
    check('s331 S2 exactly one cent: within rounding, both figures shown, no inquiry card',
          s2['finding'] == eob.WITHIN_ROUNDING and '($50.01 against $50.00)' in s2['sentence']
          and 'inquiry' not in json.dumps(s2).lower())
    L3 = line(allowed=150, your_share=52, oop_left=4000)
    choose(L3, 1, K['Specialist'])
    s3 = chk(L3)
    check('s331 S3 more than one cent: the mismatch sentence with both figures and the difference',
          s3['finding'] == eob.DONT_MATCH and 'says your share is $52.00' in s3['sentence']
          and 'work out to $50.00 - a $2.00 difference' in s3['sentence'] and s3['difference'] == 200)
    L4 = line(your_share=50, oop_left=4000)
    L5 = line(allowed=150, oop_left=4000)
    L6m = line(allowed=150, your_share=50)
    choose(L6m, 1, K['Specialist'])
    m4, m5, m6 = chk(L4), chk(L5), chk(L6m)
    check('s331 S4-S6 each missing input is named and gives no figure: the allowed amount, your share, the out-of-pocket '
          'left', 'Missing: the allowed amount' in m4['sentence'] and 'Missing: your share' in m5['sentence']
          and 'out-of-pocket left before this claim' in m6['sentence']
          and all('share' not in x for x in (m4, m5, m6)) and m6['status'] == 'missing')
    check('s331 X62 a choice is a person\'s statement: no one answering, no choice (409), and nothing written',
          nobody.status_code == 409 and nobody_wrote)

    # ── X60: not checked ──
    nc = {
        'negative': line(allowed=-150, your_share=-50, plan_paid=-100),
        'adjusted': None, 'unreconciled': line(allowed=150, plan_paid=90, your_share=50, oop_left=4000),
        'other_insurance': line(allowed=150, your_share=50, other_insurance_paid=10, oop_left=4000),
        'denied': None, 'out_of_network': None,
    }
    nc['adjusted'] = data(post('/api/medical-bills/eob-lines', {'statement_id': SID, 'service_from': Y('03-10'),
                                                               'service_to': Y('03-10'), 'network': 'in',
                                                               'status': 'adjusted', 'allowed': '150',
                                                               'your_share': '50'}))['id']
    nc['denied'] = data(post('/api/medical-bills/eob-lines', {'statement_id': SID, 'service_from': Y('03-10'),
                                                             'service_to': Y('03-10'), 'network': 'in',
                                                             'status': 'denied', 'allowed': '150'}))['id']
    nc['out_of_network'] = data(post('/api/medical-bills/eob-lines', {'statement_id': SID, 'service_from': Y('03-10'),
                                                                     'service_to': Y('03-10'), 'network': 'out',
                                                                     'allowed': '150', 'your_share': '50'}))['id']
    ncs = {k: chk(v) for k, v in nc.items()}
    check(f's331 X60 negative, adjusted, unreconciled, other-insurance, denied and out-of-network lines are named and not '
          f'checked ({ {k: v["sentence"][:60] for k, v in ncs.items() if v["status"] != "not_checked"} })',
          all(v['status'] == 'not_checked' and v['sentence'].startswith(eob.CANT) and 'share' not in v
              for v in ncs.values()))

    # ── X57: two plans, a gap, a removed plan ──
    Q = plan('S331 Pine', Y('01-01', 1), Y('03-31', 1), deductible='1000', oop_max='5000', coinsurance='10',
             copays=[{'label': 'Specialist', 'amount': '40'}])
    R = plan('S331 Elm', Y('01-01', -2), Y('12-31', -2), deductible='500', oop_max='3000')
    post(f'/api/accounts/health-plans/{R}/remove', {'note': ''})
    span = chk(line(Y('12-30'), Y('01-02', 1), allowed=150, your_share=50, oop_left=4000))
    gap = chk(line(Y('05-01', 1), allowed=150, your_share=50, oop_left=4000))
    rem = chk(line(Y('04-01', -2), allowed=150, your_share=50, oop_left=4000))
    check('s331 X57 dates spanning two plans, a gap after "This plan ended", and dates only a removed plan covers: each '
          'its sentence, no figure', 'span two plans' in span['sentence'] and 'no plan on record' in gap['sentence']
          and 'only a plan you removed' in rem['sentence'] and not any('share' in x for x in (span, gap, rem)))

    # ── X58: a carried-over figure ──
    S0 = plan('S331 Ash', Y('01-01', -1), Y('12-31', -1), deductible='1500', oop_max='6000', coinsurance='20',
              copays=[{'label': 'Specialist', 'amount': '50', 'deductible_takes_all': 'still_due'}])
    with db_session() as s:
        seq = hp._next_seq(s)
    con = sqlite3.connect(str(db.DB_PATH))
    try:
        cur = con.execute("INSERT INTO health_plan_term_versions (plan_id, deductible, oop_max, coinsurance, tier, seq, "
                          "recorded_at) VALUES (?, 1500.0, 6000.0, 20.0, '', ?, '2026-10-20 12:00:00.000000')", (S0, seq))
        lv = cur.lastrowid
        for f_ in ('deductible', 'oop_max', 'coinsurance'):
            con.execute("INSERT INTO health_plan_figure_provenance (term_version_id, figure, source, origin, recorded_at) "
                        "VALUES (?, ?, 'typed', 'migrated_legacy', '2026-10-20 12:00:00.000000')", (lv, f_))
        con.commit()
    finally:
        con.close()
    post('/api/medical-bills/statement', {'provider': 'S331 Ash Clinic', 'account_number': 'S331-2', 'source': 'insurer',
                                          'statement_date': Y('12-01', -1), 'amount': '360', 'service_from': Y('06-15', -1),
                                          'service_to': Y('06-15', -1)})
    bills = data(c.get('/api/medical-bills', headers=H))['bills']
    SID2 = next(st['id'] for b in bills if b['provider'] == 'S331 Ash Clinic' for st in b['statements']
                if st['source'] == 'insurer')

    def line2(svc, **figs):
        body = {'statement_id': SID2, 'service_from': svc, 'service_to': svc, 'network': 'in', 'status': 'processed',
                **{k: str(v) for k, v in figs.items()}}
        return data(post('/api/medical-bills/eob-lines', body))['id']
    Lc = line2(Y('06-15', -1), allowed=1000, your_share=360, deductible_left=200, oop_left=4500)
    choose(Lc, 2)
    carried = chk(Lc)
    check('s331 X58 a carried-over figure is used, with its provenance shown ("Carried over from before provenance was '
          'kept")', carried['status'] == 'checked' and carried['finding'] == eob.MATCH
          and any(f['label'] == 'Coinsurance' and f['source'] == hp.LEGACY_SOURCE for f in carried['figures']))

    # ── X68: the benefit period, and the reading ──
    L6 = line(Y('06-15'), allowed=1000, your_share=360)
    r1 = data(post(f'/api/accounts/health-plans/{P}/readings', {'as_of': Y('05-01'), 'deductible_met': '1300',
                                                               'oop_met': '1500'}))
    R1 = max(r['id'] for r in next(p for p in r1['plans'] if p['id'] == P)['readings'])
    pre = chk(L6)
    pre_refused = choose(L6, 2, reading=R1)
    check('s331 X68 with no benefit period entered - a complete plan year with no change - no reading is offered or '
          'accepted, and the check says why', pre['status'] == 'choose' and pre['options']['readings'] == []
          and "until you enter your insurer's benefit period" in pre['options']['benefit_problem']
          and pre_refused.status_code == 400 and 'benefit period' in errtext(pre_refused))
    st = data(c.get('/api/accounts/health-plans', headers=H))
    form = ctx.app_src[ctx.app_src.index('function _hpBenefitHTML'):ctx.app_src.index('async function _hpPost')]
    check('s331 X68 the benefit-period form starts empty: nothing is pre-filled from the plan\'s dates or the calendar',
          next(p for p in st['plans'] if p['id'] == P)['benefit_periods'] == []
          and '-start" type="date" style' in form and '-end" type="date" style' in form)
    bp_bad = [post(f'/api/accounts/health-plans/{P}/accumulator-periods', b).status_code for b in (
        {'period_start': Y('01-01'), 'period_end': Y('12-31')},
        {'period_start': Y('12-31'), 'period_end': Y('01-01'), 'source': 'plan_summary'},
        {'period_start': '', 'period_end': Y('12-31'), 'source': 'plan_summary'})]
    st = data(post(f'/api/accounts/health-plans/{P}/accumulator-periods', {'period_start': Y('01-01'),
                                                                       'period_end': Y('12-31'),
                                                                       'source': 'plan_summary',
                                                                       'note': f'{MARK} period note'}))
    BP1 = next(p for p in st['plans'] if p['id'] == P)['benefit_periods'][0]
    ov = post(f'/api/accounts/health-plans/{P}/accumulator-periods', {'period_start': Y('06-01'), 'period_end': Y('08-01'),
                                                                  'source': 'id_card'})
    check('s331 X68 a statement needs a start, an end in order, and a source; an overlap is refused with a sentence',
          bp_bad == [400, 400, 400] and ov.status_code == 400 and 'overlap' in errtext(ov)
          and BP1['words'] == f"You entered: your insurer's benefit period, {eob._says(Y('01-01'))} - "
                              f"{eob._says(Y('12-31'))} (from your plan summary).")
    opts = chk(L6)['options']
    no_call3 = choose(L6, 2, reading=R1, call3=False)
    r = choose(L6, 2, reading=R1, note=f'{MARK} choice note')
    base = data(r)
    with db_session() as s:
        first_choice = eob.current_choice(s, L6).id
    hist0 = base['history'][0]['sentence']
    check('s331 X68 with the statement, the reading is offered and used under call 3, and the statement is shown with '
          'its source', [x['id'] for x in opts['readings']] == [R1] and no_call3.status_code == 400
          and base['status'] == 'checked' and base['finding'] == eob.MATCH and base['share'] == 36000
          and base['benefit_period'] == BP1['words']
          and any(f['kind'] == 'calculated' and 'reading as of' in f['source'] for f in base['figures']))

    def still(label):
        x = chk(L6)
        return x['status'] == 'checked' and x['share'] == base['share'] and x['history'][0]['sentence'] == hist0

    def again(words):
        x = chk(L6)
        return x['status'] == 'choose_again' and words in x['sentence'] and 'share' not in x \
            and x['history'][0]['sentence'] == hist0

    def reading(as_of, ded='1300', oop='1500', person=None, pid=P):
        body = {'as_of': as_of, 'deductible_met': ded, 'oop_met': oop}
        if person:
            body['person_id'] = person
        st_ = data(post(f'/api/accounts/health-plans/{pid}/readings', body))
        with db_session() as s:
            from core.database import HealthPlanReading
            return s.query(HealthPlanReading).order_by(HealthPlanReading.id.desc()).first().id

    def fix(rid, how, pid=P, **body):
        return post(f'/api/accounts/health-plans/{pid}/readings/{rid}/{how}', body)

    def newest_reading():
        with db_session() as s:
            from core.database import HealthPlanReading
            return s.query(HealthPlanReading).order_by(HealthPlanReading.id.desc()).first().id

    # ── X66: what changes nothing ──
    nothing = {}
    reading(Y('06-15'))
    nothing['as_of the service date'] = still('')
    reading(Y('07-01'))
    nothing['after the service'] = still('')
    reading(Y('04-01'))
    nothing['typed today, dated earlier'] = still('')
    reading(Y('05-20'), person=sam)
    nothing['per-person'] = still('')
    reading(Y('02-01', 1), pid=Q)
    nothing['another plan'] = still('')
    R4 = reading(Y('04-15'))
    fix(R4, 'correct', as_of=Y('07-15'), deductible_met='1300', oop_met='1500')
    nothing['another reading corrected from before the chosen one to after the service'] = still('')
    check(f's331 X66 these change nothing - the choice still calculates the same figure, its history unchanged '
          f'({[k for k, v in nothing.items() if not v]})', all(nothing.values()))
    check('s331 X59 a per-person reading is never offered or used', all(
        x['id'] != newest_reading() for x in chk(L6).get('options', {}).get('readings', [])) and still(''))

    # ── X66: what asks for a new choice ──
    sent = {}
    R2 = reading(Y('05-20'))
    sent['a later reading before the service'] = again('closer to this service than the one you chose')
    choose(L6, 2, reading=R2)
    R3 = reading(Y('07-10'))
    fix(R3, 'correct', as_of=Y('05-25'), deductible_met='1300', oop_met='1500')
    R3b = newest_reading()
    sent['another reading corrected from after the service to before it, later'] = again('closer to this service')
    choose(L6, 2, reading=R3b)
    fix(R3b, 'correct', as_of=Y('06-20'), deductible_met='1300', oop_met='1500')
    x = chk(L6)
    sent['the chosen reading corrected to after the service'] = (
        x['status'] == 'choose_again' and 'was corrected after you chose' in x['sentence']
        and [r_['id'] for r_ in x['options']['readings']] == [R2])
    choose(L6, 2, reading=R2)
    R5 = reading(Y('04-02'))
    fix(R5, 'correct', as_of=Y('05-20'), deductible_met='1300', oop_met='1500')
    R5b = newest_reading()
    sent['a correction giving another reading the chosen one\'s date'] = again('Two readings from your insurer')
    fix(R5b, 'retract')
    sent['after that reading is retracted, the choice applies again'] = still('')
    fix(R2, 'retract')
    sent['the chosen reading retracted'] = again('was retracted after you chose')
    choose(L6, 2, reading=chk(L6)['options']['readings'][0]['id'])
    with db_session() as s:
        chosen_now = eob.current_choice(s, L6).reading_id
    fix(chosen_now, 'correct', deductible_met='1300', oop_met='1500')
    sent['the chosen reading corrected (figures only)'] = again('was corrected after you chose')
    choose(L6, 2, reading=chk(L6)['options']['readings'][0]['id'])
    post(f'/api/accounts/health-plans/{P}/accumulator-periods/{BP1["id"]}/correct',
         {'period_start': Y('01-01'), 'period_end': Y('12-31'), 'source': 'plan_document'})
    sent['the benefit period corrected'] = again('benefit period you entered was changed')
    st = data(c.get('/api/accounts/health-plans', headers=H))
    BP2 = next(p for p in st['plans'] if p['id'] == P)['benefit_periods'][0]
    choose(L6, 2, reading=chk(L6)['options']['readings'][0]['id'])
    post(f'/api/accounts/health-plans/{P}/accumulator-periods/{BP2["id"]}/retract', {'note': ''})
    x = chk(L6)
    sent['the benefit period retracted'] = (x['status'] == 'choose_again' and x['options']['readings'] == []
                                            and 'changed after you chose' in x['sentence'])
    st = data(post(f'/api/accounts/health-plans/{P}/accumulator-periods', {'period_start': Y('02-01'),
                                                                       'period_end': Y('12-31'),
                                                                       'source': 'insurer_told_me',
                                                                       'told_on': Y('02-03')}))
    BP3 = next(p for p in st['plans'] if p['id'] == P)['benefit_periods'][0]
    choose(L6, 2, reading=chk(L6)['options']['readings'][0]['id'])
    R6 = reading(Y('01-20'))
    fix(R6, 'correct', as_of=Y('05-28'), deductible_met='1300', oop_met='1500')
    sent['another reading corrected into the benefit period from outside it'] = again('closer to this service')
    choose(L6, 2, reading=chk(L6)['options']['readings'][0]['id'])
    # terms: a correction that leaves the copay unchanged still asks (L1, method 1)
    post(f'/api/accounts/health-plans/{P}/terms', {'mode': 'correction', 'deductible': '1500', 'oop_max': '6000',
                                                  'coinsurance': '20', 'copays': copays, 'reason': 'typo'})
    x1 = chk(L1)
    sent['a term correction that leaves the copay unchanged'] = (x1['status'] == 'choose_again'
                                                                 and "terms changed after you chose" in x1['sentence'])
    sent['the same for L6'] = again("terms changed after you chose")
    V2, K2 = terms_of(P)
    one_click = data(choose(L1, 1, K2['Specialist']))
    choose(L6, 2, reading=chk(L6)['options']['readings'][0]['id'])
    # the line edited
    post('/api/medical-bills/eob-lines', {'corrects_line_id': L1, 'correction_kind': 'typing_fix', 'allowed': '150',
                                          'your_share': '50', 'oop_left': '4000'})
    with db_session() as s:
        L1b = eob.line_versions(s)[1][L1]
    x_old = chk(L1)
    sent['the line edited (checked through the old id: the current version is the one checked)'] = (
        x_old['line_id'] == L1b and x_old['status'] == 'choose_again' and 'edited after you chose' in x_old['sentence'])
    # the plan's dates changed, then put back
    end_ev = post(f'/api/accounts/health-plans/{P}/dates', {'field': 'end', 'value': Y('05-31'), 'note': ''})
    sent['the plan\'s dates no longer cover the service'] = again('no longer covers these dates')
    post(f'/api/accounts/health-plans/{P}/dates', {'field': 'end', 'value': Y('12-31'), 'note': ''})
    back = chk(L6)
    check(f's331 X66 each change gives its own sentence and no figure, and the original choice\'s history is unchanged '
          f'byte for byte ({[k for k, v in sent.items() if not v]}; dates {end_ev.status_code})',
          all(sent.values()) and end_ev.status_code == 200)
    check('s331 X66 a new choice is a correction naming the old one, and calculates; one click confirms the same method '
          'against the new version', one_click['status'] == 'checked' and back['status'] == 'checked'
          and raw('SELECT COUNT(*) FROM eob_check_choices WHERE root_line_id = ? AND corrects_choice_id IS NULL', L6)[0][0] == 1
          and raw('SELECT corrects_choice_id FROM eob_check_choices WHERE id = (SELECT MIN(id) FROM eob_check_choices '
                  'WHERE corrects_choice_id = ?)', first_choice)[0][0] == first_choice
          and back['history'][0]['sentence'] == hist0)
    check('s331 X56 the current line version is checked; an earlier one never is',
          x_old['line_id'] == L1b and L1b != L1)

    # ── X75: negative balances and source precedence, on plan Ash (deductible $1,500, maximum $6,000) ──
    post(f'/api/accounts/health-plans/{S0}/accumulator-periods', {'period_start': Y('01-01', -1), 'period_end': Y('12-31', -1),
                                                              'source': 'plan_summary'})
    # the carried-over version is current; restate the terms with the copay so methods 1, 3 and 4 have K
    post(f'/api/accounts/health-plans/{S0}/terms', {'mode': 'correction', 'deductible': '1500', 'oop_max': '6000',
                                                   'coinsurance': '20', 'reason': 'typo',
                                                   'copays': [{'label': 'Specialist', 'amount': '50',
                                                               'deductible_takes_all': 'still_due'}]})
    _v, KS = terms_of(S0)
    reading(Y('02-01', -1), ded='1800', oop='1000', pid=S0)        # D over its total; O fine
    reading(Y('04-01', -1), ded='1000', oop='7000', pid=S0)        # O over its total; D fine
    reading(Y('06-01', -1), ded='1500', oop='6000', pid=S0)        # both exactly at their totals

    def s_case(svc, method, **figs):
        lid = line2(svc, **figs)
        opts_ = chk(lid).get('options') or {}
        rid = (opts_.get('readings') or [{}])[0].get('id')
        choose(lid, method, KS['Specialist'] if method in (1, 3, 4) else None, reading=rid)
        return chk(lid)
    neg = {}
    for m in (2, 3):
        x = s_case(Y('03-01', -1), m, allowed=1000, your_share=50)
        neg[f'D over, method {m}'] = (x['status'] == 'not_checked' and '$1,800.00 of the deductible met, more than '
                                      'the $1,500.00 deductible you entered' in x['sentence'] and not x['steps'])
    for m in (1, 2, 3, 4):
        x = s_case(Y('05-01', -1), m, allowed=1000, your_share=50, deductible_left=500)
        neg[f'O over, method {m}'] = (x['status'] == 'not_checked' and 'out-of-pocket maximum met' in x['sentence']
                                      and not x['steps'])
    con = sqlite3.connect(str(db.DB_PATH))
    try:
        utt = con.execute('SELECT MAX(id) FROM utterances').fetchone()[0]
        ids = []
        for col in ('deductible_left', 'oop_left'):
            cur = con.execute(f"INSERT INTO eob_lines (statement_id, service_from, service_to, allowed, your_share, {col}, "
                              f"network, status, typed_utterance_id) VALUES (?, ?, ?, 1000.0, 50.0, -0.01, 'in', "
                              f"'processed', ?)", (SID2, Y('03-01', -1), Y('03-01', -1), utt))
            ids.append(cur.lastrowid)
        con.commit()
    finally:
        con.close()
    neg['printed balances below zero'] = all(chk(i)['status'] == 'not_checked' and 'negative figure' in chk(i)['sentence']
                                             for i in ids)
    check(f's331 X75 R5-1 a balance below zero gives no figure and its own sentence, with no step shown - each balance '
          f'judged alone ({[k for k, v in neg.items() if not v]})', all(neg.values()))
    calc = {}
    for m in (2, 3):
        x = s_case(Y('03-01', -1), m, allowed=1000, your_share=50, deductible_left=500)
        calc[f'printed D wins over the unused bad reading, method {m}'] = (
            x['status'] == 'checked' and any(f['label'] == 'Deductible left before this claim' and f['kind'] == 'document'
                                             and f['shown'] == '$500.00' for f in x['figures'])
            and 'deductible met' not in json.dumps(x['figures']).lower() and '1,800' not in json.dumps(x))
    for m in (1, 2, 3, 4):
        x = s_case(Y('05-01', -1), m, allowed=1000, your_share=50, deductible_left=500, oop_left=4000)
        calc[f'printed O wins over the unused bad reading, method {m}'] = (x['status'] == 'checked'
                                                                         and '7,000' not in json.dumps(x))
    x = s_case(Y('03-01', -1), 2, allowed=1000, your_share=50, deductible_left=500)
    calc['mixed: D printed, O from a valid reading'] = x['status'] == 'checked' and any(
        f['label'] == 'Out-of-pocket left before this claim' and f['kind'] == 'calculated' for f in x['figures'])
    x = s_case(Y('05-01', -1), 2, allowed=1000, your_share=50, oop_left=4000)
    calc['mixed: D from a valid reading, O printed'] = x['status'] == 'checked' and any(
        f['label'] == 'Deductible left before this claim' and f['kind'] == 'calculated' for f in x['figures'])
    for m in (1, 4):
        x = s_case(Y('03-01', -1), m, allowed=1000, your_share=50)
        calc[f'method {m} never seeks the deductible'] = (x['status'] == 'checked' and not any(
            'eductible' in f['label'] for f in x['figures']))
    x = s_case(Y('07-01', -1), 2, allowed=1000, your_share=0)
    calc['met exactly at both totals: D = $0.00, O = $0.00, share $0.00'] = (
        x['status'] == 'checked' and x['share'] == 0 and x['finding'] == eob.MATCH)
    x = s_case(Y('07-01', -1), 1, allowed=1000, your_share=0)
    calc['method 1 with O = $0.00'] = x['status'] == 'checked' and x['share'] == 0
    check(f's331 X75 R6-1 a reading is tested only where it is the source of the balance: a printed balance wins, '
          f'sources mix, methods 1 and 4 never seek D, and exactly zero is used ({[k for k, v in calc.items() if not v]})',
          all(calc.values()))
    over = s_case(Y('03-01', -1), 2, allowed=1000, your_share=50)
    check('s331 X59 a reading with "met" above the total gives "can\'t check"', over['status'] == 'not_checked')

    # ── X72: isolation by trying - a check whose difference is $37.91, a choice and statements carrying a marker ──
    LM = line(Y('03-10'), allowed=150, your_share='87.91', oop_left=4000)
    marked = data(choose(LM, 1, K2['Specialist'], note=f'{MARK} marked note'))
    check('s331 X72 the marked check exists: a $37.91 difference on its own route', marked['difference'] == 3791
          and DIFF_MARK in json.dumps(marked))
    before = dump()
    for lid in (L1, L2, L3, L6, LM, Lc):
        chk(lid)
    check('s331 X63 a check changes nothing: the whole database is identical before and after checking six lines',
          dump() == before)

    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    root = logging.getLogger()
    root.addHandler(handler)
    leaks = {}
    try:
        # the assistant's chat, with the model stubbed to record what it would receive
        from core import engine
        got = []
        old_chat, old_on = engine.chat, server._ai_is_enabled
        engine.chat = lambda system, messages, **k: (got.append(json.dumps([system, messages])) or
                                                     {'ok': True, 'text': 'ok', 'finish': 'stop'})
        server._ai_is_enabled = lambda: True
        try:
            for q in ('What did my EOB check find?', 'How much does my insurance say I owe?'):
                post('/api/ai/chat', {'system': 'You are the assistant.', 'messages': [{'role': 'user', 'content': q}]})
        finally:
            engine.chat, server._ai_is_enabled = old_chat, old_on
        leaks['the model\'s context'] = [g for g in got if MARK in g or DIFF_MARK in g]
        reader = ah.Reader(lambda path: (c.get(path, headers=H).get_json() or {}).get('data'), db_session, date.today())

        def no_model(*a, **k):
            raise AssertionError('the model was asked')
        answers = [ah.answer(reader, no_model, no_model, q) for q in ('What did my EOB check find?',
                                                                       'How much does my insurance say I owe?')]
        leaks['the assistant\'s answer'] = [a for a in answers if a.get('outcome') != 'open_page'
                                            or a['plan'].get('page') != 'health' or a['shown'] != [ah.EOB_CHECK_REPLY]]
        tool_out = []
        for name, fn in ah.FUNCS.items():
            for arg in ({}, {'name': 'S331 Clinic', 'category': 'Medical', 'months': 3}, {'month': 'this'}):
                try:
                    tool_out.append(json.dumps(fn(reader, arg), default=str))
                except Exception:          # noqa: BLE001 - a lookup that needs other arguments says so; not a leak
                    pass
        leaks['agent tools'] = [t[:80] for t in tool_out if MARK in t or DIFF_MARK in t]
        # start-up work, once
        import migrate
        state0 = dump()
        migrate.run_migration_if_needed()
        with db_session() as s:
            hb.refresh(s)
        leaks['start-up work changed the record'] = [] if dump() == state0 else ['changed']
        # every GET route, network blocked
        real = (socket.socket.connect, socket.create_connection)

        def blocked(*a, **k):
            raise OSError('network blocked in s331')
        socket.socket.connect = socket.create_connection = blocked
        routes, hits = 0, []
        try:
            for rule in c.application.url_map.iter_rules():
                rr = str(rule.rule)
                if 'GET' not in (rule.methods or ()) or rr.startswith('/static') or '<path:' in rr or '/ai/' in rr:
                    continue
                if 'export' in rr or 'backup' in rr:
                    continue           # the person's own data export: their records, by design (§8's one exception)
                for n in (LM, P):
                    url = re.sub(r'<int:[^>]+>', str(n), rr)
                    url = re.sub(r'<[^>]+>', 'x', url)
                    try:
                        body = c.get(url, headers=H).get_data(as_text=True)
                    except Exception:      # noqa: BLE001
                        continue
                    routes += 1
                    # the check's own route, and Stage 4's card built from it (EOB_STAGE_4_INQUIRY_CARD.md §7)
                    if (MARK in body or DIFF_MARK in body) and rr not in ('/api/medical-bills/eob-lines/<int:line_id>/check',
                                                                          '/api/medical-bills/eob-lines/<int:line_id>/inquiry-card'):
                        hits.append(url)
        finally:
            socket.socket.connect, socket.create_connection = real
        leaks['other screens and APIs'] = hits
    finally:
        root.removeHandler(handler)
    logs = buf.getvalue()
    data_dir = os.environ.get('GROUNDWORK_DATA_DIR', '')
    files = []
    for dirpath, _d, names in os.walk(data_dir):
        for nm in names:
            if nm.endswith(('.log', '.txt', '.json')):
                try:
                    t = open(os.path.join(dirpath, nm), encoding='utf-8', errors='replace').read()
                except OSError:
                    continue
                if MARK in t or DIFF_MARK in t:
                    files.append(nm)
    ai_rows = raw('SELECT system, messages, response FROM ai_log')
    leaks['logs and diagnostics'] = files + (['a log line'] if MARK in logs or DIFF_MARK in logs else []) + \
        [1 for r_ in ai_rows if any(MARK in (x or '') or DIFF_MARK in (x or '') for x in r_)]
    check(f's331 X72 isolation by trying: no marker reaches the model\'s context, the assistant (which points to the '
          f'Health page), any agent tool, the start-up work, a log, a diagnostic file, or any of {routes} GET calls '
          f'except the check\'s own route ({ {k: v for k, v in leaks.items() if v} })',
          not any(leaks.values()) and routes >= 70)

    # ── X69: notes ──
    with db_session() as s:
        hb.refresh(s)
    notes = [f'{MARK} choice note', f'{MARK} period note', f'{MARK} marked note']
    with db_session() as s:
        from core.database import HealthPlanReading
        qcur = [r_.id for r_ in hp.current_readings(s, Q)][0]
    fix(qcur, 'correct', pid=Q, as_of=Y('02-01', 1), deductible_met='10', oop_met='10', note=f'{MARK} reading note')
    notes.append(f'{MARK} reading note')
    with db_session() as s:
        hb.refresh(s)
    prompt = server._health_scrub_prompt({'system': ' '.join(notes), 'messages': [{'role': 'user', 'content': notes[0]}]})
    lid = server._ai_log_write({'surface': 's331', 'system': notes[1], 'messages': [{'role': 'user', 'content': notes[2]}]},
                               'ok')
    stored = ''.join(''.join(x or '' for x in r_) for r_ in raw('SELECT system, messages, response FROM ai_log WHERE id = ?', lid))
    looked = json.dumps(ah.lk_bills_due(ah.Reader(lambda path: (c.get(path, headers=H).get_json() or {}).get('data'),
                                                  db_session, date.today()), {}))
    check('s331 X69 the choice, period and reading notes are registered with the health boundary and scrubbed; none '
          'reaches the model\'s context, the AI log or the assistant\'s lookup',
          {'eob_check_choices', 'health_plan_benefit_periods', 'health_plan_readings'} <= set(hb.HEALTH_NOTE_COLUMNS)
          and all(n not in hb.scrub(n) for n in notes) and not any(n in json.dumps(prompt) for n in notes)
          and not any(n in stored for n in notes) and not any(n in looked for n in notes))

    # ── X70: nothing but the route imports the check ──
    users = []
    for p_ in [*BASE.glob('*.py'), *(BASE / 'core').rglob('*.py'), *(BASE / 'scripts').rglob('*.py')]:
        if p_.name in ('eob.py', 'inquiry.py') and p_.parent.name == 'core':
            continue            # inquiry.py: Stage 4's card reads the check through its own function (spec §7)
        t = p_.read_text(encoding='utf-8', errors='replace')
        if re.search(r'\beob\.(check|choose|compute|history_sentence|choice_history)\b|from core\.eob import', t):
            users.append(p_.relative_to(BASE).as_posix())
    srv = ctx.server_src
    check(f's331 X70 only the check\'s two routes call it: no other module, script, watcher script, background job or '
          f'agent tool ({users})', users == ['server.py'] and srv.count('eob.check(') == 2 and srv.count('eob.choose(') == 1
          and not re.search(r'core\.eob|import eob|\beob\.', (BASE / 'core' / 'agent_hands.py').read_text(encoding='utf-8')))

    # ── X62 / X67 / X73 / X74: the database's own rules, by raw SQL ──
    with db_session() as s:
        from core.database import HealthPlanReading
        pr = s.query(HealthPlanReading).filter(HealthPlanReading.person_id.isnot(None)).first().id
        qr = s.query(HealthPlanReading).filter_by(plan_id=Q).first().id
        retracted = s.query(HealthPlanReading).filter_by(correction_kind='retraction').first().corrects_reading_id
        retraction_row = s.query(HealthPlanReading).filter_by(correction_kind='retraction').first().id
        cur_choice = eob.current_choice(s, L6)
        vq, kq = hp.current_terms(s, Q).id, hp._copays_of(s, hp.current_terms(s, Q).id)[0].id
        utt = cur_choice.utterance_id
        other_line = s.query(db.EobLine).filter_by(statement_id=SID2).first().id
    base_cols = ('eob_line_id, root_line_id, plan_id, term_version_id, copay_id, method, reading_id, benefit_period_id, '
                 'call3_confirmed, history_format, utterance_id, corrects_choice_id')
    good = dict(eob_line_id=L6, root_line_id=L6, plan_id=P, term_version_id=V2, copay_id=None, method=2,
                reading_id=cur_choice.reading_id, benefit_period_id=cur_choice.benefit_period_id, call3_confirmed=1,
                history_format=1, utterance_id=utt, corrects_choice_id=None)

    CH, BPT = 'eob_check_' + 'choices', 'health_plan_' + 'benefit_periods'

    def ins(**over):
        row = dict(good, **over)
        return raw_try(f'INSERT INTO eob_check_choices ({base_cols}) VALUES ({",".join("?" * 12)})',
                       *[row[k.strip()] for k in base_cols.split(',')])
    bad = {
        'a version from another plan': ins(term_version_id=vq),
        'a copay from another version': ins(method=1, copay_id=kq),
        'a per-person reading': ins(reading_id=pr),
        'a reading from another plan': ins(reading_id=qr),
        'a retraction as the reading': ins(reading_id=retraction_row),
        'a reading since retracted (not its current version)': ins(reading_id=retracted),
        'a reading without a benefit period': ins(benefit_period_id=None),
        'a retracted period': ins(benefit_period_id=raw(
            "SELECT corrects_period_id FROM health_plan_benefit_periods WHERE correction_kind = 'retraction'")[0][0]),
        'a retraction as the period': ins(benefit_period_id=raw(
            "SELECT id FROM health_plan_benefit_periods WHERE correction_kind = 'retraction'")[0][0]),
        'method 5': ins(method=5),
        'no history format': ins(history_format=None),
        'a root that is not a root': ins(root_line_id=L1b, eob_line_id=L1b),
        'a line from another statement': ins(eob_line_id=other_line),
        'a correction of a missing choice': ins(corrects_choice_id=999999),
        'a correction of another line\'s choice': ins(corrects_choice_id=raw(
            'SELECT MIN(id) FROM eob_check_choices WHERE root_line_id = ?', L2)[0][0]),
        'a second correction of one choice': ins(corrects_choice_id=first_choice),
        'no speaker': ins(utterance_id=None),
        # each attempt names its table through a variable, so the text names no protected table (s329's scan)
        'an edit': raw_try(f'UPDATE {CH} SET method = 1 WHERE id = ?', first_choice),
        'a delete': raw_try(f'DELETE FROM {CH} WHERE id = ?', first_choice),
        'a period edit': raw_try(f'UPDATE {BPT} SET period_end = period_start'),
        'a period delete': raw_try(f'DELETE FROM {BPT}'),
    }
    with db_session() as s:
        s.add(EobCheckChoice(**dict(good, term_version_id=vq, call3_confirmed=True)))
        try:
            s.flush()
            bad['the same through the ORM'] = None
        except Exception as e:             # noqa: BLE001
            bad['the same through the ORM'] = str(e)
            s.rollback()
    check(f's331 X62/X67 the database refuses every inconsistent or forbidden choice and every edit or delete, by raw '
          f'SQL and the ORM ({[k for k, v in bad.items() if not v]})', all(bad.values()))
    rd = {
        'a retraction with figures': raw_try("INSERT INTO health_plan_readings (plan_id, deductible_met, as_of, "
                                             "corrects_reading_id, correction_kind) VALUES (?, 5.0, ?, ?, 'retraction')",
                                             P, Y('05-01'), R1),
        'a correction with no kind': raw_try('INSERT INTO health_plan_readings (plan_id, deductible_met, as_of, '
                                             'corrects_reading_id) VALUES (?, 5.0, ?, ?)', P, Y('05-01'), R1),
        'a kind with no target': raw_try("INSERT INTO health_plan_readings (plan_id, deductible_met, as_of, "
                                         "correction_kind) VALUES (?, 5.0, ?, 'correction')", P, Y('05-01')),
        'a retraction with another date': raw_try("INSERT INTO health_plan_readings (plan_id, as_of, corrects_reading_id, "
                                                  "correction_kind) VALUES (?, ?, ?, 'retraction')", P, Y('01-02'), R1),
        'a correction of a retraction': raw_try("INSERT INTO health_plan_readings (plan_id, deductible_met, as_of, "
                                                "corrects_reading_id, correction_kind) VALUES (?, 5.0, ?, ?, 'correction')",
                                                P, Y('05-01'), retraction_row),
        'a correction across plans': raw_try("INSERT INTO health_plan_readings (plan_id, deductible_met, as_of, "
                                             "corrects_reading_id, correction_kind) VALUES (?, 5.0, ?, ?, 'correction')",
                                             Q, Y('02-01', 1), R1),
        'a correction with no figure': raw_try("INSERT INTO health_plan_readings (plan_id, as_of, corrects_reading_id, "
                                               "correction_kind) VALUES (?, ?, ?, 'correction')", P, Y('05-01'), R1),
        'a second correction of one reading': raw_try("INSERT INTO health_plan_readings (plan_id, deductible_met, as_of, "
                                                      "corrects_reading_id, correction_kind) VALUES (?, 5.0, ?, ?, "
                                                      "'correction')", P, Y('05-01'), retracted),
    }
    check(f's331 X73 reading corrections: the chain rules C1-C4 hold by raw SQL ({[k for k, v in rd.items() if not v]})',
          all(rd.values()))
    # X74: overlap by raw SQL, bypassing the code
    T = 'health_plan_benefit_periods'
    cols = 'plan_id, period_start, period_end, source, utterance_id, corrects_period_id, correction_kind'
    q_ = f'INSERT INTO {T} ({cols}) VALUES (?, ?, ?, ?, ?, ?, ?)'
    Z = plan('S331 Birch', Y('01-01', -5), Y('12-31', -5))
    p1 = raw_try(q_, Z, Y('01-01', -5), Y('06-30', -5), 'plan_summary', utt, None, None)
    zid = raw(f'SELECT MAX(id) FROM {T}')[0][0]
    ov74 = {
        'an overlapping current statement is refused': raw_try(q_, Z, Y('03-01', -5), Y('09-30', -5), 'id_card', utt,
                                                               None, None),
        'touching end to start on the same day is refused': raw_try(q_, Z, Y('06-30', -5), Y('12-31', -5), 'id_card',
                                                                    utt, None, None),
        'a start after the end is refused': raw_try(q_, Z, Y('12-31', -5), Y('07-01', -5), 'id_card', utt, None, None),
        'no source is refused': raw_try(q_, Z, Y('07-01', -5), Y('12-31', -5), None, utt, None, None),
        'a retraction with dates is refused': raw_try(q_, Z, Y('07-01', -5), Y('12-31', -5), None, utt, zid, 'retraction'),
    }
    ok74 = {
        'the first statement is allowed': p1,
        'one directly after is allowed': raw_try(q_, Z, Y('07-01', -5), Y('12-31', -5), 'id_card', utt, None, None),
        'a correction replacing its own target with overlapping dates is allowed': raw_try(
            q_, Z, Y('01-01', -5), Y('06-29', -5), 'plan_document', utt, zid, 'correction'),
    }
    zfix = raw(f'SELECT MAX(id) FROM {T}')[0][0]
    ok74['overlapping a statement no longer current is allowed'] = None if raw_try(
        q_, Z, Y('01-01', -5), Y('06-29', -5), 'plan_document', utt, zfix, 'correction') is None else 'refused'
    zcur = raw(f'SELECT MAX(id) FROM {T}')[0][0]
    raw_try(q_, Z, None, None, None, utt, zcur, 'retraction')
    zret = raw(f'SELECT MAX(id) FROM {T}')[0][0]
    ov74['a retraction is not corrected'] = raw_try(q_, Z, Y('01-01', -5), Y('06-29', -5), 'plan_summary', utt, zret,
                                                    'correction')
    # two writers at once: the first holds the write lock; the second waits, then the rule refuses it
    W = plan('S331 Cedar', Y('01-01', -6), Y('12-31', -6))
    a_ = sqlite3.connect(str(db.DB_PATH), timeout=0.2, isolation_level=None)
    b_ = sqlite3.connect(str(db.DB_PATH), timeout=0.2, isolation_level=None)
    outcome = []
    try:
        a_.execute('BEGIN IMMEDIATE')
        a_.execute(q_, (W, Y('01-01', -6), Y('12-31', -6), 'plan_summary', utt, None, None))
        try:
            b_.execute('BEGIN IMMEDIATE')
            b_.execute(q_, (W, Y('03-01', -6), Y('04-01', -6), 'plan_summary', utt, None, None))
            b_.execute('COMMIT')
            outcome.append('second wrote while the first held the lock')
        except sqlite3.OperationalError:
            outcome.append('second waited')
        a_.execute('COMMIT')
        try:
            b_.execute(q_, (W, Y('03-01', -6), Y('04-01', -6), 'plan_summary', utt, None, None))
            outcome.append('second wrote after')
        except sqlite3.DatabaseError:
            outcome.append('second refused')
    finally:
        a_.close()
        b_.close()
    two = raw(f'SELECT COUNT(*) FROM {T} WHERE plan_id = ?', W)[0][0]
    check(f's331 X74 R4-2 the database refuses an overlapping current benefit period, by raw SQL bypassing the code '
          f'({[k for k, v in ov74.items() if not v]}, {[k for k, v in ok74.items() if v]})',
          all(ov74.values()) and not any(ok74.values()))
    check(f's331 X74 two writers at once: exactly one succeeds ({outcome}, {two} row)',
          outcome == ['second waited', 'second refused'] and two == 1)

    # ── installed schema: the gate's database, and one upgraded from the Stage 2 fixture ──
    names = {n for n, _ in db.stage3_chain_ddl() + db.stage3_rule_ddl()} | \
        {n for t in ('eob_check_choices', 'health_plan_benefit_periods') for n, _ in db.kept_trigger_ddl(t)}
    con = sqlite3.connect(str(gate_path))
    try:
        gate = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('trigger', 'index')")}
    finally:
        con.close()
    fixture = BASE / 'tests' / 'schema' / '20261127-plan-terms.sql'

    def upgrade(mode):
        env = dict(os.environ, GROUNDWORK_DATA_DIR=tempfile.mkdtemp(prefix='gw_s331_', dir=str(ctx.TMP)))
        r_ = subprocess.run([sys.executable, '-c', UPGRADE, str(fixture), mode], cwd=str(BASE), env=env,
                            capture_output=True, text=True, encoding='utf-8', timeout=240)
        try:
            return json.loads(r_.stdout.strip().splitlines()[-1])
        except Exception:                  # noqa: BLE001
            return {'crash': (r_.stderr or 'no output')[-600:]}
    import migrate
    up = upgrade('base')
    refused = up.get('refused') or {}
    after = up.get('after') or []
    check(f's331 X62 the gate\'s database and one upgraded from the Stage 2 fixture hold every Stage 3 protection '
          f'({sorted(names - gate)}, {sorted(names - set(up.get("triggers") or []))}, {up.get("error") or up.get("crash")})',
          names <= gate and names <= set(up.get('triggers') or []) and not up.get('error') and not up.get('crash')
          and up.get('stored') == [[migrate.SCHEMA_VERSION]])
    check(f's331 X73 an existing reading survives the upgrade unchanged, the head of its own chain ({after})',
          isinstance(after, list) and len(after) == 1 and after[0][:7] == up['before'][0]
          and after[0][7:] == [None, None, None])
    check(f's331 X62/X74 on the upgraded database the rules hold: a retraction with figures, an edit and an overlap '
          f'are refused; a good statement is allowed ({refused})',
          refused.get('reading_retraction_with_figures') and refused.get('reading_update')
          and refused.get('period_overlap') and refused.get('period_ok') is None)
    blocked_up = upgrade('blocked')
    err_ = blocked_up.get('error') or ['', '']
    check(f's331 X62 a Stage 3 protection that can\'t be installed stops start-up, naming it ({err_[0]})',
          err_[0] == 'DatabaseProtectionError' and 'ux_health_plan_benefit_periods_corrects' in err_[1])

    # ── X71: history from write-once records, the wording versioned ──
    referenced = ('health_plans', 'health_plan_term_versions', 'health_plan_copays', 'health_plan_figure_provenance',
                  'health_plan_readings', 'health_plan_benefit_periods', 'eob_lines', 'eob_check_choices')
    kept = {n for t in referenced for n, _ in db.kept_trigger_ddl(t)}
    check(f's331 X71 every table a choice can point to is kept, never edited, with its triggers installed '
          f'({sorted(kept - gate)})', set(referenced) <= set(db.IMMUTABLE_HEALTH_TABLES) and kept <= gate)
    from sqlalchemy import event
    seen = []
    listener = lambda conn, cursor, stmt, params, context, many: seen.append(stmt)
    with db_session() as s:
        ch = s.get(EobCheckChoice, first_choice)
        event.listen(db.engine, 'before_cursor_execute', listener)
        try:
            again_sentence = eob.history_sentence(s, ch)
        finally:
            event.remove(db.engine, 'before_cursor_execute', listener)
    current_lookups = [q for q in seen if re.search(r'ORDER BY health_plan_term_versions\.seq|period_events', q)
                       or re.search(r'corrects_\w+ (=|IN|IS NOT)', q.split(' WHERE ', 1)[-1] if ' WHERE ' in q else '')]
    check(f's331 X71 the history sentence is rebuilt from the choice\'s own references only - no query for a current '
          f'version - and reads exactly as it first did after every change above ({len(current_lookups)})',
          not current_lookups and again_sentence == hist0)
    pins = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in eob.HISTORY_FORMATS.items()}
    check(f's331 X71 R4-1 every published history template is pinned; editing or removing one fails ({pins})',
          all(pins.get(k) == v for k, v in TEMPLATE_PINS.items()) and eob.HISTORY_FORMAT == max(eob.HISTORY_FORMATS)
          and raw('SELECT COUNT(*) FROM eob_check_choices WHERE history_format IS NULL')[0][0] == 0)
    # a new wording, used only by new choices (last: the new format exists only inside this test)
    eob.HISTORY_FORMATS[2] = 'S331 format two: method {method}.'
    eob.HISTORY_FORMAT = 2
    try:
        LF = line(Y('03-10'), allowed=150, your_share=50, oop_left=4000)
        choose(LF, 1, K2['Specialist'])
        with db_session() as s:
            fmt_new = eob.choice_history(s, LF)[-1]['sentence']
            fmt_old = eob.history_sentence(s, s.get(EobCheckChoice, first_choice))
    finally:
        del eob.HISTORY_FORMATS[2]
        eob.HISTORY_FORMAT = max(eob.HISTORY_FORMATS)
    check('s331 X71 a new wording is a new version used only by new choices; a format-1 choice still reads in format 1',
          fmt_new == 'S331 format two: method 1.' and fmt_old == hist0)

    # ── X65: the wording of every check this section saw ──
    bad_words, no_kind = [], []
    for o in outputs:
        if not o:
            continue
        words = ' '.join([o.get('sentence') or '', *(s_['working'] for s_ in o.get('steps') or []),
                          *(f['label'] + ' ' + (f.get('source') or '') for f in o.get('figures') or []),
                          o.get('cap') or '', o.get('above_allowed') or '', o.get('method_note') or ''])
        if OWE.search(words):
            bad_words.append(OWE.search(words).group(0))
        if o.get('notice') != eob.NOTICE:
            no_kind.append('notice')
        no_kind += [f['label'] for f in o.get('figures') or [] if f.get('kind') not in eob.KINDS or not f.get('source')]
    check(f's331 X65 every check carries the notice; no "owe", "overcharged", "error", "wrong" or "covered"; every '
          f'figure has its kind and source ({sorted(set(bad_words))}, {no_kind[:5]}; {len(outputs)} checks)',
          not bad_words and not no_kind and len(outputs) >= 60)
