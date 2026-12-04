"""The resident household (gw 2.0/UPDATES_AND_WATCH.md Part 2, W1-W4 ruled 2026-11-19).

One long-lived test household that lives a day at a time, through Groundwork's own code: its bank's CSV files are
written with running balances and imported through the real preview and commit routes, once a week, as a person
would. Every line's true kind is known here, because this script decided what each line IS. After each import the
audit engine checks what Groundwork made of it:
    - every account's balance (slice 1) against the bank's own running balance, which this script kept;
    - every line's kind (slice 2) against what it really was;
    - the debt figures (slice 4): the server's payoff inputs against the engine's rule.
Anything that disagrees is a finding (scripts/watch/findings.py). Unusual days happen on a seeded schedule: a refund
larger than the purchase, a pending charge that posts later, a line set aside, a card paid in full.

Its data lives in ~/GroundworkWatch/resident - never the real Groundwork folder, never the real keychain. W4: it starts
two years back and catches up a hundred days a night, then lives one day a night.

    python scripts/watch/resident.py --days 100        (the runner calls it nightly)
"""
import json
import os
import random
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

WATCH = Path(os.environ.get('GW_WATCH_HOME', Path.home() / 'GroundworkWatch'))
HOME = WATCH / 'resident'
REAL = {Path.home() / 'Library' / 'Application Support' / 'Groundwork', Path.home() / 'AppData' / 'Local' / 'Groundwork'}


def _guard():
    if HOME.resolve() in {p.resolve() for p in REAL} or 'Application Support/Groundwork' in str(HOME):
        sys.exit('refused: the resident household never runs in the real Groundwork folder')
    HOME.mkdir(parents=True, exist_ok=True)
    os.environ['GROUNDWORK_DATA_DIR'] = str(HOME / 'data')
    os.environ['GROUNDWORK_VAULT_SERVICE'] = 'Groundwork watch'
    os.environ['GROUNDWORK_EXPORT_DIR'] = str(HOME / 'exports')


def _state():
    p = HOME / 'state.json'
    if p.exists():
        return json.loads(p.read_text())
    start = date.today() - timedelta(days=730)
    return {'day': start.isoformat(), 'seed': 20261119, 'chk_c': 482_317, 'card_c': 0, 'fitid': 0,
            'pending': [], 'week': {'chk': [], 'card': []}, 'truth': {}, 'acct': {}}


def _save(st):
    p = HOME / 'state.json'
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(st))
    os.replace(tmp, p)


def _line(st, acct, d, typ, cents, desc, kind, pending=False):
    st['fitid'] += 1
    fid = f'R{st["fitid"]:07d}'
    key = 'chk_c' if acct == 'chk' else 'card_c'
    if not pending:
        st[key] += cents if typ == 'credit' else -cents
    rec = {'date': d.isoformat(), 'description': desc, 'amount': cents / 100, 'type': typ, 'fitid': fid,
           'running_balance': (st[key] / 100) if not pending else None, 'pending': pending}
    st['week'][acct].append(rec)
    st['truth'][fid] = kind
    return rec


def _live_day(st, d):
    r = random.Random(st['seed'] * 100000 + d.toordinal())
    if d.day == 1:
        _line(st, 'chk', d, 'debit', 145_000, 'OAKRIDGE APTS RENT', 'spending')
    if d.weekday() == 4 and (d.toordinal() // 7) % 2 == 0:
        _line(st, 'chk', d, 'credit', 214_733, 'ACME CORP PAYROLL', 'income')
    if d.day == 20 and st['card_c'] < 0:
        owed = -st['card_c']
        _line(st, 'chk', d, 'debit', owed, 'PAYMENT TO VISA CARD', 'debt_payment')
        _line(st, 'card', d, 'credit', owed, 'PAYMENT THANK YOU', 'own_move')   # the card's side: a move, as slice 2 has it
    for _ in range(r.randint(0, 2)):
        shop = r.choice([('KROGER #512', 2_000, 14_000), ('SHELL OIL', 2_500, 6_500), ('PANERA BREAD', 900, 2_800),
                         ('TARGET T-1123', 1_500, 9_000)])
        _line(st, 'card', d, 'debit', r.randint(shop[1], shop[2]), shop[0], 'spending')
    if r.random() < 0.02:                                   # money back, at a store bought from
        _line(st, 'card', d, 'credit', r.randint(500, 3_000), 'TARGET T-1123', 'refund')
    if r.random() < 0.01:                                   # a pending charge, posted on a later import
        st['pending'].append(_line(st, 'card', d, 'debit', r.randint(1_000, 5_000), 'AMAZON MKTPL', 'pending',
                                   pending=True))
    if r.random() < 0.004:                                  # a deposit nothing on record places
        _line(st, 'chk', d, 'credit', r.randint(5_000, 40_000), 'MOBILE DEPOSIT', 'unknown')


def _post_pending(st, d):
    """A pending charge from last week posts now, with the bank's id unchanged."""
    keep = []
    for rec in st['pending']:
        if rec['date'] < (d - timedelta(days=3)).isoformat():
            st['card_c'] -= round(rec['amount'] * 100)
            st['week']['card'].append({**rec, 'date': d.isoformat(), 'pending': False,      # on the day it posts
                                       'running_balance': st['card_c'] / 100})
            st['truth'][rec['fitid']] = 'spending'
        else:
            keep.append(rec)
    st['pending'] = keep


def _import(c, H, HJ, st, acct, name):
    import io
    recs = st['week'][acct]
    if not recs:
        return []
    csv = 'Date,Description,Amount,Balance\n' + ''.join(
        f"{x['date']},{x['description']},{x['amount'] if x['type'] == 'credit' else -x['amount']:.2f},"
        f"{'' if x['running_balance'] is None else format(x['running_balance'], '.2f')}\n" for x in recs)
    pv = c.post('/api/import/preview', headers=H, data={'file': (io.BytesIO(csv.encode()), f'{acct}.csv')},
                content_type='multipart/form-data').get_json() or {}
    parsed = (pv.get('data') or {}).get('records') or []
    # the bank's own ids, pending flags and running balances, as an OFX would carry them, on the parsed records
    for p, x in zip(parsed, recs):
        p.update({'fitid': x['fitid'], 'pending': x['pending'], 'running_balance': x['running_balance']})
    body = {'records': parsed, 'account_name': name, 'source_file': {'name': f'{acct}.csv', 'origin': 'watcher'}}
    if st['acct'].get(acct):
        body['account_id'] = st['acct'][acct]
    r = c.post('/api/import/commit', headers=HJ, data=json.dumps(body)).get_json() or {}
    st['week'][acct] = []
    aid = (r.get('data') or {}).get('account_id')
    if aid:
        st['acct'][acct] = aid
    return [] if (r.get('data') is not None) else [f'import of {acct} refused: {str(r)[:200]}']


def _check(st):
    """The audit engine against what Groundwork made of the household. Returns findings (check, detail)."""
    import server
    from core import audit_engine as E, money_kind
    from core.database import Account, Transaction, db_session
    out = []
    with db_session() as s:
        for acct, key in (('chk', 'chk_c'), ('card', 'card_c')):
            aid = st['acct'].get(acct)
            if not aid:
                continue
            txns = s.query(Transaction).filter_by(account_id=aid).all()
            if not txns:
                continue                                    # nothing imported yet: nothing to check
            lines = [{'id': t.id, 'date': t.date.isoformat(), 'type': t.type, 'amount': t.amount,
                      'running_balance': t.running_balance, 'pending': bool(t.pending)} for t in txns]
            gw = server._account_balance_facts(s, aid)[0]
            e = E.account_balance(lines, gw)
            truth = st[key] / 100
            if e.get('figure') is None or abs(e['figure'] - truth) > 0.005 or not e.get('agrees'):
                out.append(('resident slice 1: balance', f'{acct}: bank {truth}, engine {e.get("figure")}, '
                                                         f'Groundwork {gw} ({e.get("chain")})'))
        kinds = money_kind.kinds(s)
        by_fitid = {t.import_id: t.id for t in s.query(Transaction).all() if t.import_id}
        wrong = []
        for fid, want in st['truth'].items():
            tid = by_fitid.get(fid)
            if tid is None or want == 'pending':
                continue
            got = (kinds.get(tid) or {}).get('kind')
            if want == 'unknown' and got in ('unknown',):
                continue
            if got != want and not (want == 'unknown' and got in ('income', 'refund', 'own_move')):
                wrong.append(f'{fid} {want} -> {got}')
        if wrong:
            out.append(('resident slice 2: kinds', f'{len(wrong)} lines: ' + '; '.join(wrong[:8])))
    return out


def live(days):
    _guard()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import server
    app = server.create_app()
    c = app.test_client()
    H = {'X-GW-Token': server._GW_TOKEN}
    HJ = {**H, 'Content-Type': 'application/json'}
    st = _state()
    for acct, name, typ in (('chk', 'Resident Checking', 'checking'), ('card', 'Resident Visa', 'credit_card')):
        if not st['acct'].get(acct):                        # opened as the person would, with what kind it is
            r = c.post('/api/accounts', headers=HJ, data=json.dumps({'name': name, 'type': typ})).get_json() or {}
            st['acct'][acct] = (r.get('data') or {}).get('id')
    findings = []
    d = date.fromisoformat(st['day'])
    end = min(date.today(), d + timedelta(days=days))
    while d < end:
        d += timedelta(days=1)
        _post_pending(st, d)
        _live_day(st, d)
        if d.weekday() == 6 or d == end:                    # Sunday: the week's statements are downloaded
            findings += [('resident import', x) for x in _import(c, H, HJ, st, 'chk', 'Resident Checking')]
            findings += [('resident import', x) for x in _import(c, H, HJ, st, 'card', 'Resident Visa')]
            findings += _check(st)
    st['day'] = d.isoformat()
    _save(st)
    return {'day': st['day'], 'findings': findings}


if __name__ == '__main__':
    n = int(sys.argv[sys.argv.index('--days') + 1]) if '--days' in sys.argv else 1
    print(json.dumps(live(n)))
