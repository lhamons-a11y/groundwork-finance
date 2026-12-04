"""Round-3 QA fixes, group Y (2026-11-13): net worth, investments, the Ledger row, shared-bill offers.

    Y1  a tracked IRA / 401(k) / brokerage ACCOUNT with a bank balance counts in net worth (the IRA's $256,150 was
        missing: $87,775.29 shown vs $343,925.29), named on the page; one the Investments portfolio values (it holds
        lots) is not counted again; none before the portfolio's holdings are known; the boot snapshot the same
    Y2  the boot snapshot counts the portfolio as the page does (no brokerage saved -> the portfolio's priced value;
        it recorded $66,774.29 while the page said $87,775.29); a typed brokerage figure stays the typed figure
    Y3  a sale 2.0.1 recorded across a split (pre-split shares at the pre-split basis: NVDA 50 shares left instead of
        95, -$775 realized instead of +$530) is found and re-booked by recompute_presplit_sells(session, apply) - a dry
        run changes nothing; apply keeps the sale's row; a second run finds nothing. Deleting such a sale gives its
        shares back (it found no lot and lost them)
    Y4  an investment's total_amount is kept to the cent (6627.500000000001; here 3 x $0.10 = 0.30000000000000004)
    Y5  the Ledger header's Out reads $0.00, never -$0.00
    Y6  the Ledger row's link / payback icons are flex siblings that never shrink beside the ellipsised description
    Y7  shared-bill offers: the year on each, "Yes to all from <payer>", the Paid-back list not capped at 50, a second
        "Not a payback" is a no-op 200, buttons disabled while working, no whole-app reload per click

Net worth's page code is run for real under node, extracted from app.js; the rest in-process.
"""
import json
import subprocess
from datetime import date, timedelta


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


HARNESS = r"""
global.esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
global.fmt = n => '$' + Number(n).toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
global.fmtDate = s => s;
global._localISODate = () => '2026-11-13';
global._estimatePensionPV = () => 0;
global._nwMortgageInfo = m => ({ amount: m || 0, counted: m || 0, fromDebtPage: false, names: [] });
global._nwInvGapNote = () => '';
global._nwSavingsSource = () => 'typed';
global._nwSavingsGapNote = () => '';
global._nwLinkedCash = () => ({ known: [], unknown: [], total: 0 });
global._nwMortgageFieldState = () => {};
global._nwDrawSavingsNote = () => {};
global._invExclusions = s => ({ unpricedNames: (s.unpriced || []).map(u => u.ticker).join(', ') });
global.scheduleSave = () => {};
global.awardAchievement = () => {};
global.updateGoalPreview = () => {};
global._gwErr = () => () => {};
const els = {};
const el = id => (els[id] = els[id] || { id, value: '', textContent: '', innerHTML: '', style: {}, dataset: {}, parentNode: null });
global.g = id => ['nwTotal', 'nwTotalAssets', 'nwAssetRows', 'nwInvGap'].includes(id) ? el(id) : null;
global.setText = (id, v) => { const e = g(id); if (e) e.textContent = v; };
global.document = { activeElement: null };
const posts = [];
let positions = { positions: [{ account_id: 4, ticker: 'VTI' }], summary: { position_count: 1, total_market_value: 21001, unpriced: [] } };
global.API = { post: async (u, b) => { posts.push(b); return {}; }, patch: async () => ({}),
               get: async u => ({ data: positions }) };
global.setTimeout = () => 0; global.clearTimeout = () => {};

const chk = { id: 1, name: 'Harbor CU Checking', type: 'checking', balance: 1, balance_basis: 'bank', is_active: true };
const ira = { id: 2, name: 'Fidelity <Traditional> IRA', type: 'ira', balance: 256150, balance_basis: 'bank', balance_as_of: '2026-10-15', is_active: true };
const brk = { id: 4, name: 'Schwab Brokerage', type: 'investment', balance: 9999, balance_basis: 'bank', is_active: true };
const k401 = { id: 7, name: 'Old 401k', type: '401k', balance: 500, balance_basis: 'activity', is_active: true };
const gone = { id: 8, name: 'Closed Roth', type: 'ira', balance: 700, balance_basis: 'bank', is_active: false };
const out = {};
const state = (investments) => { global.S = { accounts: [chk, ira, brk, k401, gone], debtCards: [], accountsLoaded: true, hsaFsa: [],
  netWorth: { savings: 66774.29, savingsSource: 'typed', investments }, lifeStage: {} }; };

(async () => {
  state(0);
  _nwPortfolioAcctIds = null;
  updateNetWorth();
  out.beforeKnown = S.netWorth._totalAssets;
  await _nwLoadPortfolioAccounts();
  updateNetWorth();
  out.page = { assets: S.netWorth._totalAssets, rows: els.nwAssetRows.innerHTML, head: els.nwInvGap.textContent };
  await autoSnapshotNetWorthIfDue();
  out.snap = posts.pop();

  state(5000);                                   // a brokerage figure the person typed stays theirs
  await autoSnapshotNetWorthIfDue();
  out.snapTyped = posts.pop();

  positions = { positions: [], summary: { position_count: 0 } };   // no holdings: the brokerage account counts too
  state(0);
  await _nwLoadPortfolioAccounts();
  updateNetWorth();
  out.noHoldings = S.netWorth._totalAssets;
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""


def _node_networth(js):
    names = ('_acctBalanceKnown', '_activeDebtCards', '_cardBal', '_hsaFsaTotal', '_nwOwedAccounts', '_nwOwedGapNote',
             '_nwSnapshotNote', 'updateNetWorth', '_nwInvestAccounts', '_nwInvestAcctNote', '_nwInvestAcctLabel', '_nwDebtOwed', '_nwCountedDebts', '_nwPastEndDebts', '_nwOwedOf', '_nwCashTypeAccounts', '_nwOtherAccounts', '_nwSum', '_nwSlice3Note')   # item 119 C7: the one sum
    try:
        parts = [_line(js, c) for c in ('const _NW_OWED_TYPES', 'const _NW_INVEST_ACCT_GROUP', 'let _nwPortfolioAcctIds',
                                        'let _nwLastPortfolio')]
        parts += [_extract(js, n) for n in names]
        parts += [_extract(js, n, 'async function ') for n in ('autoSnapshotNetWorthIfDue', '_nwLoadPortfolioAccounts')]
    except ValueError as e:
        print(f'        s310: {e}')
        return {}
    proc = None
    try:
        proc = subprocess.run(['node', '-e', '\n'.join(parts) + HARNESS], capture_output=True, text=True, timeout=60)
        out = json.loads(proc.stdout.strip() or '{}')
        if not out:
            print(f'        node harness: {proc.stderr[:600]}')
        return out
    except Exception as e:                      # noqa: BLE001
        print(f'        node harness failed: {e} {proc.stderr[:600] if proc else ""}')
        return {}


def run(ctx):
    check, c, HJ = ctx.check, ctx.c, ctx.HJ
    js, html = ctx.app_src, ctx.html_src
    import server
    from core.database import (Account, AppSetting, Category, InvestmentLot, InvestmentTransaction, Transaction,
                               db_session)

    # ── Y1 / Y2: the page and the boot snapshot ─────────────────────────────────────────────────────────────────────
    r = _node_networth(js)
    p = r.get('page') or {}
    # Item 119 C7 (2026-11-19): the page and the snapshot are one sum. Called off the page (no brokerage field mounted),
    # the page used to leave the portfolio out ($322,924.29) while the snapshot counted it - now both count it.
    check(f"s310 Y1 an IRA account's bank balance counts in net worth ($66,774.29 + $21,001 + $256,150: {p.get('assets')})",
          abs((p.get('assets') or 0) - 343925.29) < 0.005)
    rows = p.get('rows') or ''
    check('s310 Y1 the page names it, escaped, with its as-of date; the brokerage the portfolio values is not counted again',
          'Fidelity &lt;Traditional&gt; IRA (IRA, bank balance as of 2026-10-15)' in rows and '$256,150.00' in rows
          and 'Schwab Brokerage' not in rows and 'Closed Roth' not in rows)
    check(f"s310 Y1 one with no bank balance is named as left out beside the headline ({p.get('head')})",
          'Assets leave out Old 401k: no bank balance on record.' in (p.get('head') or ''))
    check(f"s310 Y1 before the portfolio's holdings are known no account is counted ({r.get('beforeKnown')})",
          r.get('beforeKnown') == 66774.29)
    check(f"s310 Y1 with no holdings the brokerage account counts at its bank balance too ({r.get('noHoldings')})",
          abs((r.get('noHoldings') or 0) - (66774.29 + 256150 + 9999)) < 0.005)
    snap = r.get('snap') or {}
    check(f"s310 Y1+Y2 the boot snapshot records $343,925.29 of assets: savings, the portfolio, the IRA ({snap.get('assets')})",
          abs((snap.get('assets') or 0) - 343925.29) < 0.005
          and 'Assets include Fidelity <Traditional> IRA $256,150.00' in (snap.get('note') or ''))
    st = r.get('snapTyped') or {}
    check(f"s310 Y2 a typed brokerage figure stays the snapshot's figure ({st.get('assets')})",
          abs((st.get('assets') or 0) - (66774.29 + 5000 + 256150)) < 0.005)

    # ── Y3: a 2.0.1 sale across a split ─────────────────────────────────────────────────────────────────────────────
    def legacy(s, acct, ticker):
        """What 2.0.1 left: 10 bought at $290, a 10:1 split, a sale of 5 taken as 5 of the lot's own shares at $290."""
        buy = InvestmentTransaction(account_id=acct, date=date(2023, 5, 1), ticker=ticker, type='buy', shares=10.0,
                                    price_per_share=290.0, total_amount=2900.0)
        split = InvestmentTransaction(account_id=acct, date=date(2024, 6, 10), ticker=ticker, type='split', shares=0.0,
                                      meta=json.dumps({'ratio': 10}))
        sell = InvestmentTransaction(account_id=acct, date=date(2025, 6, 2), ticker=ticker, type='sell', shares=-5.0,
                                     price_per_share=135.0, total_amount=675.0)
        s.add_all([buy, split, sell]); s.flush()
        lot = InvestmentLot(account_id=acct, source_transaction_id=buy.id, ticker=ticker, shares_original=10.0,
                            shares_remaining=5.0, cost_basis_per_share=290.0, purchase_date=date(2023, 5, 1))
        sale = InvestmentLot(account_id=acct, source_transaction_id=sell.id, ticker=ticker, shares_original=5.0,
                             shares_remaining=0.0, cost_basis_per_share=290.0, purchase_date=date(2023, 5, 1),
                             is_closed=True, closed_date=date(2025, 6, 2), sell_price_per_share=135.0,
                             realized_gain=-775.0, realized_gain_pct=-53.4483, holding_period_days=763)
        s.add_all([lot, sale]); s.flush()
        return sell.id, lot.id

    def held(s, acct, ticker):
        pos, _ = server._compute_portfolio_positions(s, acct, skip_refresh=True)
        return round(sum(x['total_shares'] for x in pos if x['ticker'] == ticker), 6)

    with db_session() as s:
        acct = Account(name='s310 Brokerage', type='investment'); s.add(acct); s.flush()
        acct_id = acct.id
        sell_id, lot_id = legacy(s, acct_id, 'S310NV')
        del_sell_id, _ = legacy(s, acct_id, 'S310ND')
        s.commit()
    fn = getattr(server, 'recompute_presplit_sells', None)
    with db_session() as s:
        dry = [x for x in (fn(s, apply=False) if fn else []) if x['txn_id'] == sell_id]
        s.commit()
        after_dry = (s.get(InvestmentLot, lot_id).shares_remaining, held(s, acct_id, 'S310NV'))
    d0 = dry[0] if dry else {}
    check(f"s310 Y3 the 2.0.1 sale is found: recorded as 50 shares, -$775; re-booked as 5 shares at $29, +$530 ({d0})",
          d0.get('old', {}).get('shares') == 50 and d0.get('old', {}).get('gain') == -775
          and d0.get('new', {}).get('shares') == 5 and d0.get('new', {}).get('gain') == 530
          and d0.get('new', {}).get('basis') == 145 and d0.get('ticker') == 'S310NV')
    check(f"s310 Y3 a dry run changes nothing (lot still 5 of 10, 50 held: {after_dry})", after_dry == (5.0, 50.0))
    with db_session() as s:
        applied = [x for x in (fn(s, apply=True) if fn else []) if x['txn_id'] == sell_id]
        s.commit()
        now = held(s, acct_id, 'S310NV')
        kept = (s.get(InvestmentTransaction, sell_id) or InvestmentTransaction()).shares
        again = [x for x in (fn(s, apply=False) if fn else []) if x['txn_id'] == sell_id]
        s.commit()
    check(f"s310 Y3 applied: 95 shares held, the sale's own row kept, and a second run finds nothing ({now}, {len(again)})",
          bool(applied) and now == 95.0 and kept == -5.0 and not again)
    res = c.delete(f'/api/investments/transactions/{del_sell_id}', headers=HJ)
    with db_session() as s:
        back = held(s, acct_id, 'S310ND')
    check(f"s310 Y3 deleting a 2.0.1 sale across a split gives its shares back: 100 held ({res.status_code}, {back})",
          res.status_code == 200 and back == 100.0)

    # ── Y4 ──────────────────────────────────────────────────────────────────────────────────────────────────────────
    res = c.post('/api/investments/transactions', headers=HJ, data=json.dumps(
        {'type': 'buy', 'ticker': 'S310R', 'date': '2026-01-05', 'account_id': acct_id, 'shares': 3,
         'price_per_share': 0.1}))
    body = res.get_json() or {}
    tot = (body.get('data') or body).get('total_amount')
    check(f"s310 Y4 total_amount is kept to the cent (3 x $0.10 = {tot!r})", res.status_code == 201 and repr(tot) == '0.3')

    # ── Y5 / Y6: the Ledger ─────────────────────────────────────────────────────────────────────────────────────────
    check('s310 Y5 the Ledger header shows no minus on a zero Out',
          "setText('lhs-out', '-' + fmt(expenses));" not in js
          and "setText('lhs-out', (outZero ? '' : '-') + fmt(outZero ? 0 : expenses));" in js
          and '${fmt(outZero ? 0 : -expenses)}' in js)
    check("s310 Y6 the row's icons sit beside the ellipsised text and never shrink",
          '${esc(primary)}${debtLinkIcon}' not in js and '<span class="desc-icons">${debtLinkIcon}</span>' in js
          and '<div class="desc-line"><span class="desc-text">' in js
          and '.cell-desc .desc-icons{flex-shrink:0' in html and '.cell-desc .desc-text{overflow:hidden;text-overflow:ellipsis' in html)

    # ── Y7: shared-bill offers ──────────────────────────────────────────────────────────────────────────────────────
    from core import reimburse
    with db_session() as s:
        prev = s.query(AppSetting).filter_by(key=reimburse.SHARED_SETTING).first()
        prev_val = prev.value if prev else None
        rent = Category(name='s310 Rent', type='expense'); s.add(rent); s.flush()
        start = date.today() - timedelta(days=400)
        deps = [Transaction(date=start + timedelta(days=7 * i), amount=600.0, type='credit', merchant='s310 ZELLE FROM PAT KIM',
                            description='s310 ZELLE FROM PAT KIM') for i in range(56)]
        s.add_all(deps); s.commit()
        dep_ids, rent_id = [t.id for t in deps], rent.id
    post = lambda path, b: c.post(path, headers=HJ, data=json.dumps(b))
    r1 = post('/api/reimburse/shared/mark', {'transaction_id': dep_ids[0], 'category_id': rent_id})
    st1 = (r1.get_json() or {}).get('data') or {}
    mine = [o for o in st1.get('offers') or [] if o['id'] in dep_ids]
    payer = mine[0].get('payer') if mine else None
    check(f"s310 Y7 offers carry their payer and a count of all that payer's offers (55 on offer, 20 shown: {len(mine)}, "
          f"{(st1.get('offer_counts') or {}).get(payer)})",
          r1.status_code == 200 and payer and (st1.get('offer_counts') or {}).get(payer) == 55 and len(mine) == 20)
    r2 = post('/api/reimburse/shared/mark-payer', {'payer': payer or ''})
    b2 = (r2.get_json() or {}).get('data') or {}
    marked = [m for m in b2.get('marked') or [] if m['id'] in dep_ids]
    check(f"s310 Y7 \"Yes to all\" marks every one of the payer's 55, and the Paid-back list has all 56 (not 50: {len(marked)})",
          r2.status_code == 200 and (b2.get('result') or {}).get('count') == 55 and len(marked) == 56
          and not [o for o in b2.get('offers') or [] if o['id'] in dep_ids])
    u1 = post('/api/reimburse/shared/unmark', {'transaction_id': dep_ids[3]})
    u2 = post('/api/reimburse/shared/unmark', {'transaction_id': dep_ids[3]})
    u3 = post('/api/reimburse/shared/unmark', {'transaction_id': 987654321})
    check(f"s310 Y7 a second \"Not a payback\" is a no-op 200; an unknown deposit is still refused ({u1.status_code}, {u2.status_code}, {u3.status_code})",
          u1.status_code == 200 and u2.status_code == 200 and u3.status_code == 400)
    shared_js = js[js.index('let _sharedState = null'):js.index('function _ledgerRowHTML(t) {')]
    check('s310 Y7 the page: each offer dated with its year, "Yes to all from", paged Paid-back list, buttons disabled, no boot reload',
          "year: 'numeric'" in shared_js and 'Yes to all ${counts[o.payer]} from' in shared_js
          and '_sharedMarkedShown' in shared_js and 'btn.disabled = true' in shared_js
          and 'bootFromDB' not in shared_js and '_refreshTransactionsFromServer()' in shared_js)

    # Leave nothing behind for later sections: the holdings, deposits, category and the shared-bill record.
    with db_session() as s:
        s.query(InvestmentLot).filter(InvestmentLot.ticker.in_(['S310NV', 'S310ND', 'S310R'])).delete(synchronize_session=False)
        s.query(InvestmentTransaction).filter(InvestmentTransaction.ticker.in_(['S310NV', 'S310ND', 'S310R'])).delete(synchronize_session=False)
        s.query(Transaction).filter(Transaction.id.in_(dep_ids)).delete(synchronize_session=False)
        s.query(Category).filter_by(id=rent_id).delete(synchronize_session=False)
        a = s.get(Account, acct_id)
        if a:
            s.delete(a)
        row = s.query(AppSetting).filter_by(key=reimburse.SHARED_SETTING).first()
        if prev_val is None:
            if row:
                s.delete(row)
        elif row:
            row.value = prev_val
        s.commit()
