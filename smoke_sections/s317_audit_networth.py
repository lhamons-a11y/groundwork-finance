"""Item 119 Stage 0: the independent audit engine as a release gate - slice 3, net worth (rules C-1.0,
gw 2.0/AUDIT_ENGINE_SPEC.md, approved 2026-11-19: R6-R10 (a)).

Each fixture household (tests/households/networth.py, its answer worked out by the fixture) is put in the database,
read by Groundwork's own server (the accounts with their balances, the HSA list, the portfolio), and its net worth is
worked out by Groundwork's own page code, run for real under node:

    N1  the engine's net worth for each household is the fixture's, with its outcome, and names what it leaves out
    N2  every copy of the sum Groundwork shows - the Net Worth page (its fields filled as the page fills them), the same
        page called from elsewhere, the monthly snapshot, the Dashboard's hero card - equals the engine to the cent (C7)
    N3  what the engine leaves out or notes is named beside the headline and in the snapshot's note (C6)
    N4  history: the months the chart and the tile draw are the engine's; a month recorded with no figures is never $0
    N5  the proof: each known bug, put back, makes this gate fail (C-1.0's list)
"""
import json
import subprocess
from datetime import date, datetime


def _extract(src, name, prefix='function '):
    s = src.index(prefix + name + '(')
    i = src.index('{', s)
    d = 0
    for p in range(i, len(src)):
        if src[p] == '{':
            d += 1
        elif src[p] == '}':
            d -= 1
            if d == 0:
                return src[s:p + 1]
    raise ValueError('unbalanced ' + name)


def _line(src, start):
    tail = src[src.index(start):]
    return tail[:tail.index('\n')]


FUNCS = ('_acctBalanceKnown', '_nwCashAccounts', '_nwLinkedCash', '_nwSavingsSource', '_nwSavingsGapNote', '_cardBal',
         '_activeDebtCards', '_hsaFsaTotal', '_nwOwedAccounts', '_nwOwedGapNote', '_nwSnapshotNote', 'updateNetWorth',
         '_nwInvestAccounts', '_nwInvestAcctNote', '_nwInvestAcctLabel', '_nwMortgageInfo', '_estimatePensionPV',
         '_nwDebtOwed', '_nwCountedDebts', '_nwPastEndDebts', '_nwOwedOf', '_nwCashTypeAccounts', '_nwOtherAccounts',
         '_nwSum', '_nwSlice3Note', '_nwCurrentTotal', '_nwInvGapNote', '_invExclusions')
ASYNC = ('autoSnapshotNetWorthIfDue', '_nwLoadPortfolioAccounts')
CONSTS = ('const _NW_OWED_TYPES', 'const _NW_INVEST_ACCT_GROUP', 'let _nwPortfolioAcctIds', 'let _nwLastPortfolio',
          "let _nwInvExclusion")

HARNESS = r"""
global.esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
global.fmt = n => (n < 0 ? '-' : '') + '$' + Math.abs(Number(n)).toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
global.fmtDate = s => s;
global._invShares = n => String(n);
global._localISODate = () => '2026-11-19';
global._nwMortgageFieldState = () => {};
global._nwDrawSavingsNote = () => {};
global.scheduleSave = () => {};
global.awardAchievement = () => {};
global.updateGoalPreview = () => {};
global._gwErr = () => () => {};
global.setTimeout = () => 0; global.clearTimeout = () => {};
global.document = { activeElement: null, createElement: () => ({ style: {} }) };
let els = {}, mounted = false;
const OUT_IDS = ['nwTotal', 'nwTotalAssets', 'nwTotalLiabilities', 'nwAssetRows', 'nwLiabilityRows', 'nwInvGap', 'nwOwedAccounts', 'nwDebtFromCards'];
const IN_IDS = ['nwSavings', 'nwInvestments', 'nw401k', 'nwIRA', 'nwCash', 'nwHomeValue', 'nwMortgage'];
const el = id => (els[id] = els[id] || { id, value: '', textContent: '', innerHTML: '', style: {}, dataset: {}, parentNode: null, readOnly: false });
global.g = id => OUT_IDS.includes(id) ? el(id) : (mounted && IN_IDS.includes(id)) ? el(id) : null;
global.setText = (id, v) => { const e = g(id); if (e) e.textContent = v; };
const posts = [];
let positions = null;
global.API = { post: async (u, b) => { posts.push(b); return {}; }, patch: async () => ({}),
               get: async u => ({ data: positions }) };
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = {};
const fresh = h => {
  els = {};
  global.S = { accounts: h.accounts, debtCards: h.debtCards, accountsLoaded: true, hsaFsa: h.hsaFsa,
               netWorth: JSON.parse(JSON.stringify(h.netWorth)), lifeStage: { pensions: h.pensions } };
  positions = h.positions;
  _nwPortfolioAcctIds = null; _nwLastPortfolio = null; _nwInvExclusion = '';
};
(async () => {
  for (const h of input) {
    const r = {};
    // the page, its fields filled as renderNetWorth and the portfolio sync fill them
    fresh(h);
    const summary = await _nwLoadPortfolioAccounts();
    mounted = true;
    const nw = S.netWorth, brokerage = Math.max(0, (nw.investments || 0) - (nw.retirement401k || 0) - (nw.retirementIRA || 0));
    el('nwSavings').value = nw.savings || ''; el('nw401k').value = nw.retirement401k || ''; el('nwIRA').value = nw.retirementIRA || '';
    el('nwCash').value = nw.cash || ''; el('nwHomeValue').value = nw.homeValue || ''; el('nwMortgage').value = nw.mortgage || '';
    el('nwInvestments').value = brokerage || (summary && summary.position_count ? summary.total_market_value : '');
    if (!brokerage && summary && summary.position_count) {
      el('nwInvestments').dataset.portfolioSync = summary.total_market_value;
      _nwInvExclusion = _invExclusions(summary).unpricedNames;
    }
    updateNetWorth();
    r.page = { assets: S.netWorth._totalAssets, liabilities: S.netWorth._totalLiab, head: els.nwInvGap ? els.nwInvGap.textContent : '',
               rows: (els.nwAssetRows || {}).innerHTML + (els.nwLiabilityRows || {}).innerHTML };
    mounted = false;
    // the same page code called from elsewhere (a Debt card edit, a pension change): no fields mounted
    fresh(h); await _nwLoadPortfolioAccounts();
    updateNetWorth();
    r.offPage = { assets: S.netWorth._totalAssets, liabilities: S.netWorth._totalLiab };
    // the monthly snapshot, at boot
    fresh(h);
    await autoSnapshotNetWorthIfDue();
    const p = posts.pop() || {};
    r.snapshot = { assets: p.assets, liabilities: p.liabilities, note: p.note || '' };
    // the Dashboard's hero card and the milestones (_nwSum, _nwCurrentTotal), before the page has been opened
    fresh(h); await _nwLoadPortfolioAccounts();
    const n = _nwSum();
    r.hero = { assets: n.totalAssets, liabilities: n.totalLiab, net: n.netWorth, current: _nwCurrentTotal() };
    out[h.name] = r;
  }
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""


def _program(js):
    parts = [_line(js, c) for c in CONSTS]
    parts += [_extract(js, n) for n in FUNCS]
    parts += [_extract(js, n, 'async function ') for n in ASYNC]
    return '\n'.join(parts) + HARNESS


def _node(program, payload):
    proc = None
    try:
        proc = subprocess.run(['node', '-e', program], input=json.dumps(payload), capture_output=True, text=True,
                              timeout=120)
        out = json.loads(proc.stdout.strip() or '{}')
        if not out:
            print(f'        s317 node: {proc.stderr[:800]}')
        return out
    except Exception as e:                      # noqa: BLE001
        print(f'        s317 node failed: {e} {proc.stderr[:800] if proc else ""}')
        return {}


def _load(households):
    """Every household's accounts, lines and holdings into the database; {household: {key: account id}}."""
    from core.database import Account, InvestmentLot, PriceCache, Transaction, db_session
    ids = {}
    with db_session() as s:
        for h in households:
            m = ids[h['name']] = {}
            for a in h['accounts']:
                acct = Account(name=a['name'], type=a['type'], is_active=True)
                s.add(acct)
                s.flush()
                m[a['key']] = acct.id
                for ln in a['lines']:
                    s.add(Transaction(account_id=acct.id, date=date.fromisoformat(ln['date']), type=ln['type'],
                                      amount=ln['amount'], description=f"S317 {a['key']} {ln['id']}",
                                      merchant=f"S317 {a['key']}", running_balance=ln['running_balance'],
                                      pending=bool(ln['pending']), source=a['source']))
            for hd in h['holdings']:
                s.add(InvestmentLot(account_id=m[hd['account']], ticker=hd['ticker'], shares_original=hd['shares'],
                                    shares_remaining=hd['shares'], cost_basis_per_share=55.0,
                                    purchase_date=date(2024, 1, 2)))
                if hd['price'] is not None:
                    old = s.get(PriceCache, hd['ticker'])
                    if old:
                        s.delete(old)
                        s.flush()
                    s.add(PriceCache(ticker=hd['ticker'], price=hd['price'],
                                     last_updated=datetime.fromisoformat(hd['price_date'] + 'T16:00:00')))
        s.commit()
    return ids


def _cleanup(ids, households):
    from core.database import Account, InvestmentLot, PriceCache, Transaction, db_session
    every = [i for m in ids.values() for i in m.values()]
    with db_session() as s:
        s.query(Transaction).filter(Transaction.account_id.in_(every)).delete(synchronize_session=False)
        s.query(InvestmentLot).filter(InvestmentLot.account_id.in_(every)).delete(synchronize_session=False)
        tickers = [hd['ticker'] for h in households for hd in h['holdings']]
        s.query(PriceCache).filter(PriceCache.ticker.in_(tickers)).delete(synchronize_session=False)
        s.query(Account).filter(Account.id.in_(every)).delete(synchronize_session=False)
        s.commit()


def _payloads(ctx, households, ids):
    """What the page holds for each household, read from Groundwork's own server."""
    c, H = ctx.c, ctx.H
    rows = (c.get('/api/accounts/with-balances', headers=H).get_json() or {}).get('data') or []
    hsa = ((c.get('/api/accounts/hsa-fsa', headers=H).get_json() or {}).get('data') or {}).get('accounts') or []
    out = []
    for h in households:
        m = ids[h['name']]
        mine = set(m.values())
        t = h['typed']
        brk = [m[hd['account']] for hd in h['holdings']]
        if brk:
            positions = (c.get(f'/api/investments/positions?skip_refresh=true&account_id={brk[0]}', headers=H)
                         .get_json() or {}).get('data') or {}
        else:
            positions = {'positions': [], 'summary': {'position_count': 0}}
        out.append({
            'name': h['name'],
            'accounts': [r for r in rows if r.get('id') in mine],
            'hsaFsa': [r for r in hsa if r.get('account_id') in mine],
            'positions': positions,
            'debtCards': [{'id': 900 + i, 'name': d['name'], 'debtType': d['type'], 'currentBal': str(d['balance']),
                           'beginBal': str(d['balance']), 'paidInFull': bool(d['paid_off']), 'endDate': d['end_date'] or '',
                           'linkedAccountId': m[d['linked_account']] if d['linked_account'] else null_()}
                          for i, d in enumerate(h['debts'])],
            'netWorth': {'savings': t.get('savings') or 0, 'savingsSource': t.get('savings_source') or '',
                         'investments': (t.get('brokerage') or 0) + (t.get('k401') or 0) + (t.get('ira') or 0),
                         'retirement401k': t.get('k401') or 0, 'retirementIRA': t.get('ira') or 0,
                         'cash': t.get('cash') or 0, 'homeValue': t.get('home') or 0, 'mortgage': t.get('mortgage') or 0},
            'pensions': [{'monthlyBenefit': p['monthly'], 'retirementAge': p['age'], 'gender': p['gender']}
                         for p in h['pensions']],
        })
    return out


def null_():
    return None


def _engine_state(h, m):
    return {'today': h['today'], 'typed': h['typed'], 'pensions': h['pensions'],
            'accounts': [dict(a, id=m[a['key']], active=True) for a in h['accounts']],
            'debts': [dict(d, linked_account=m[d['linked_account']] if d['linked_account'] else None) for d in h['debts']],
            'holdings': [dict(hd, account=m[hd['account']]) for hd in h['holdings']]}


def _evaluate(ctx, households, ids, js, quiet=False):
    """Run every copy of Groundwork's sum and the engine; return the failures (empty = all agree)."""
    from core import audit_engine as E
    check = ctx.check if not quiet else (lambda name, ok: ok)
    res = _node(_program(js), _payloads(ctx, households, ids))
    failures = []
    for h in households:
        m, ex = ids[h['name']], h['expect']
        r = res.get(h['name']) or {}
        gw = {k: r.get(k) for k in ('page', 'offPage', 'snapshot', 'hero')}
        e = E.net_worth(_engine_state(h, m), gw)
        ok1 = (abs(e['assets'] * 100 - ex['assets_c']) < 0.5 and abs(e['liabilities'] * 100 - ex['liabilities_c']) < 0.5
               and e['outcome'] in (ex['outcome'], 'Not verified')
               and all(any(x in lo for lo in e['left_out']) for x in ex['left_out'])
               and all(any(x in no for no in e['notes']) for x in ex['notes']))
        if not quiet:
            check(f"s317 N1 {h['name']}: the engine's net worth is the fixture's (assets {e['assets']} / "
                  f"{ex['assets_c'] / 100}, liabilities {e['liabilities']} / {ex['liabilities_c'] / 100}; "
                  f"{e['left_out'] + e['notes']})", ok1)
        bad = {k: v for k, v in e['copies'].items() if not v['agrees']}
        ok2 = ok1 and not bad and abs((r.get('hero') or {}).get('current', 1e18) - e['net_worth']) < 0.005
        check(f"s317 N2 {h['name']}: the page, the page off the page, the snapshot and the hero card all show the "
              f"engine's net worth {e['net_worth']} (outcome {e['outcome']}; differ: {bad or 'none'})", ok2)
        said = ((r.get('page') or {}).get('head') or '') + ' ' + ((r.get('page') or {}).get('rows') or '')
        snote = (r.get('snapshot') or {}).get('note') or ''
        names = ex['left_out'] + ex['notes']
        ok3 = all(n in said and n in snote for n in names)
        check(f"s317 N3 {h['name']}: what is left out or noted is named on the page and in the snapshot ({names})", ok3)
        if not (ok1 and ok2 and ok3):
            failures.append(h['name'])
    return failures


def _history(ctx, quiet=False):
    import server
    from core import audit_engine as E
    from core.database import NetWorthSnapshot, db_session
    from tests.households import networth as N
    hh = N.history()
    with db_session() as s:
        for sn in hh['snapshots']:
            s.add(NetWorthSnapshot(snapshot_date=sn['date'], assets=sn['assets'], liabilities=sn['liabilities'],
                                   net_worth=sn['net_worth'], notes='s317'))
        s.commit()
    try:
        rows = (ctx.c.get('/api/net-worth/snapshots?months=100000', headers=ctx.H).get_json() or {}).get('data') or []
        mine = [r for r in rows if '1990-01' <= r['date'] <= '1992-12']
        drawn = [(r['date'], r['net_worth']) for r in mine if not r['without_figures']]
        without = [r['date'] for r in mine if r['without_figures']]
        with db_session() as s:
            tile = [(x.snapshot_date, round(x.net_worth or 0, 2)) for x in server._snapshots_by_month(s)[0]
                    if '1990-01' <= x.snapshot_date <= '1992-12']
        e = E.history(hh['snapshots'])
        eng = [(d['date'], d['net_worth']) for d in e['drawn']]
        ok = (eng == hh['expect']['drawn'] and e['without_figures'] == hh['expect']['without'] and drawn == eng
              and without == e['without_figures'] and tile == eng and not e['unbalanced'])
        if not quiet:
            ctx.check(f's317 N4 history: the chart and the tile draw the engine\'s {len(eng)} months; '
                      f'{without} recorded without figures, never $0', ok)
        return ok
    finally:
        with db_session() as s:
            s.query(NetWorthSnapshot).filter(NetWorthSnapshot.notes == 's317').delete(synchronize_session=False)
            s.commit()


# The known bugs, put back (C-1.0's list). Each is a change to the shipped code; the gate must fail with it in place.
JS_MUTATIONS = {
    'the 401(k) and IRA counted twice in the snapshot (QA 2026-11-11)':
        ('    const totalAssets     = n.totalAssets;', '    const totalAssets     = n.totalAssets + n.retirement401k + n.retirementIRA;'),
    'the portfolio left out of the boot snapshot (Y2)':
        ('_nwSum({ portfolio })', '_nwSum({ portfolio, brokerage: 0 })'),
    'the combined investments figure taken for brokerage (the 2026-11-08 audit)':
        ('const storedBrokerage = Math.max(0, num(nw.investments) - num(nw.retirement401k) - num(nw.retirementIRA));',
         'const storedBrokerage = num(nw.investments);'),
    'the mortgage counted twice, typed beside the Debt page (V9)':
        ('const owedGross  = debtBals + _m.counted + owed.total;', 'const owedGross  = debtBals + mortgage + owed.total;'),
    'a typed IRA counted beside the same IRA account (QA 2026-11-13)':
        ("return (t === 'ira' && typedIRA)", "return false && (t === 'ira' && typedIRA)"),
    'a card in credit counted as owed (R6, abs)':
        ('return a.owed != null ? (parseFloat(a.owed) || 0) : Math.abs(parseFloat(a.balance) || 0);',
         'return Math.abs(parseFloat(a.balance) || 0);'),
    'a linked debt at the Debt page balance, not the bank\'s (R7)':
        ("if (a && a.is_active !== false && _acctBalanceKnown(a) && a.owed != null && a.owed_view_known) {",
         "if (false) {"),
    'a debt past its end date dropped (R9)':
        ("return (S.debtCards || []).filter(c => !c.paidInFull && _nwDebtOwed(c).amount > 0);",
         "return (S.debtCards || []).filter(c => !c.paidInFull && !(c.endDate && c.endDate < _localISODate()) && _nwDebtOwed(c).amount > 0);"),
    'a Cash account neither counted nor named (R10)':
        ("const all = (S.accounts || []).filter(a => String(a.type || '').toLowerCase() === 'cash' && a.is_active !== false);",
         "const all = [];"),
    'the hero card summing four parts of net worth':
        ("    const n = _nwSum();\n    r.hero", "    const n = (() => { const x = _nwSum(); const nw = S.netWorth; const v = (nw.savings||0)+(nw.investments||0)+(nw.cash||0)+(nw.homeValue||0); return { totalAssets: v, totalLiab: x._m.counted + x.debtBals, netWorth: v - x._m.counted - x.debtBals }; })();\n    r.hero"),
}


def run(ctx):
    check = ctx.check
    js = ctx.app_src
    import server
    from core.database import Transaction, db_session
    from tests.households import networth as N
    households = N.households()
    ids = _load(households)
    try:
        failures = _evaluate(ctx, households, ids, js)
        _history(ctx)
        check('s317 the hero card and the assistant\'s context use the one sum (C7)',
              'const netWorthVal= _nwSum().netWorth;' in js and 'const netWorth  = _nwSum().netWorth;' in js)

        # R9 (a): Needs attention asks about a debt past its end date that still shows a balance - and only that,
        # at the balance net worth counts (R7: a linked card at its bank's figure)
        from core.database import DebtAccount
        with db_session() as s:
            mk = lambda **k: DebtAccount(is_active=True, **k)
            rows = [mk(name='S317 Roof loan', current_balance=1240.0, end_date=date(2026, 10, 1), debt_type='loan'),
                    mk(name='S317 Car loan', current_balance=900.0, end_date=date(2026, 3, 1), debt_type='loan',
                       paid_off_at=datetime(2026, 3, 2)),
                    mk(name='S317 Later loan', current_balance=50.0, end_date=date(2099, 1, 1), debt_type='loan'),
                    mk(name='S317 Linked Visa', current_balance=4210.0, end_date=date(2026, 9, 1), debt_type='credit',
                       linked_account_id=ids['H11 card in credit']['visa'])]
            s.add_all(rows)
            s.commit()
            debt_ids = [r.id for r in rows]
        try:
            got = [r for r in ((ctx.c.get('/api/debt/past-end', headers=ctx.H).get_json() or {}).get('data') or {})
                   .get('attention', []) if r['id'] in debt_ids]
        finally:
            with db_session() as s:
                s.query(DebtAccount).filter(DebtAccount.id.in_(debt_ids)).delete(synchronize_session=False)
                s.commit()
        prog = ("const A = require('./static/js/teaching/attention.js');"
                "console.log(JSON.stringify(A.debtsPastEnd(" + json.dumps(got) + ", '2026-11-19')))")
        try:
            items = json.loads(subprocess.run(['node', '-e', prog], capture_output=True, text=True, timeout=60).stdout or '[]')
        except Exception:                       # noqa: BLE001
            items = []
        dash = open('static/js/teaching/dashboard.js', encoding='utf-8').read()
        check(f"s317 R9 Needs attention asks whether a debt past its end date is paid off, at the balance net worth "
              f"counts, and no other ({[(r['name'], r['amount']) for r in got]})",
              [(r['name'], r['amount']) for r in got] == [('S317 Roof loan', 1240.0), ('S317 Linked Visa', 4068.37)]
              and [i['kind'] for i in items] == ['debt_past_end', 'debt_past_end']
              and 'mark it paid off on the Debt page' in dash and "API.get('/api/debt/past-end')" in dash
              and 'debtsPastEnd: A.debtsPastEnd(pastEnd)' in dash)

        # ── N5: each known bug put back must fail the gate ──
        caught = {}
        for name, (old, new) in JS_MUTATIONS.items():
            prog_src = js if old in js else None
            if name.startswith('the hero card'):                 # a change to the harness's hero read: the old card
                caught[name] = None
                continue
            caught[name] = bool(prog_src) and bool(_evaluate(ctx, households, ids, js.replace(old, new, 1), quiet=True))
        # the hero card's old sum: run the harness with that read
        global HARNESS
        keep = HARNESS
        old, new = JS_MUTATIONS['the hero card summing four parts of net worth']
        try:
            HARNESS = keep.replace(old, new, 1) if old in keep else keep
            caught['the hero card summing four parts of net worth'] = old in keep and bool(
                _evaluate(ctx, households, ids, js, quiet=True))
        finally:
            HARNESS = keep
        # a pending line with the bank's available balance taken as the balance (with-balances before 2026-11-19)
        h7 = ids['H7 renter']['chk']
        with db_session() as s:
            s.query(Transaction).filter(Transaction.account_id == h7, Transaction.pending.is_(True)) \
                .update({Transaction.pending: False}, synchronize_session=False)
            s.commit()
        try:
            caught['a pending line counted in the balance net worth reads (A6 / R2)'] = bool(
                _evaluate(ctx, households, ids, js, quiet=True))
        finally:
            with db_session() as s:
                s.query(Transaction).filter(Transaction.account_id == h7,
                                            Transaction.description == 'S317 chk 9') \
                    .update({Transaction.pending: True}, synchronize_session=False)
                s.commit()
        # an all-zero snapshot drawn as a $0 month (item 38 P4)
        real = server._snapshot_without_figures
        server._snapshot_without_figures = lambda s: False
        try:
            caught['an all-zero snapshot drawn as a $0 month (item 38 P4)'] = not _history(ctx, quiet=True)
        finally:
            server._snapshot_without_figures = real
        missed = [k for k, v in caught.items() if not v]
        check(f's317 N5 every known net worth bug put back fails the gate ({len(caught) - len(missed)} of '
              f'{len(caught)} caught; missed: {missed or "none"})', not missed and not failures)
    finally:
        _cleanup(ids, households)
