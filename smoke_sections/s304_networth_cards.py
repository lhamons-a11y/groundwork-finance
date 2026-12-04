"""Imported card and loan accounts count in net worth (BUILD_RECS item 3, 2026-11-12).

Two imported cards owing $10,644.65 and $7,759.13, with no Debt Payoff entries, read as $0.00 of liabilities: net worth
counted Debt Payoff entries only. Now:

    N1  an imported card / loan account with a bank balance and no Debt Payoff entry is a liability at that balance
        (the repro: $18,403.78), on the page and in the boot snapshot - the same rule in both
    N2  one linked to a Debt Payoff entry is counted through the entry, never twice
    N3  the page names each account counted this way with its balance; one with no bank balance is named as left out,
        beside the headline and in the snapshot's note; names are escaped
    N4  checking, savings and other kinds are not liabilities; an archived account is not counted

updateNetWorth and autoSnapshotNetWorthIfDue are run for real, under node, extracted from app.js.
"""
import json
import subprocess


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


HARNESS = r"""
global.esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
global.fmt = n => '$' + Number(n).toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
global.fmtDate = s => s;
global._localISODate = () => '2026-11-12';
global._estimatePensionPV = () => 0;
global._nwMortgageInfo = m => ({ amount: m || 0, counted: m || 0, fromDebtPage: false, names: [] });
global._nwInvGapNote = () => '';
global._nwSavingsSource = () => 'typed';
global._nwSavingsGapNote = () => '';
global._nwLinkedCash = () => ({ known: [], unknown: [], total: 0 });
global._nwMortgageFieldState = () => {};
global._nwDrawSavingsNote = () => {};
global.scheduleSave = () => {};
global.awardAchievement = () => {};
global.updateGoalPreview = () => {};
global._gwErr = () => () => {};
const els = {};
const el = id => (els[id] = els[id] || { id, value: '', textContent: '', innerHTML: '', style: {}, dataset: {}, parentNode: null });
global.g = id => ['nwTotal', 'nwTotalLiabilities', 'nwLiabilityRows', 'nwInvGap', 'nwOwedAccounts', 'nwSavings'].includes(id) ? el(id) : null;
global.setText = (id, v) => { const e = g(id); if (e) e.textContent = v; };
global.document = { activeElement: null };
const posts = [];
global.API = { post: async (u, b) => { posts.push(b); return {}; }, patch: async () => ({}) };
global.setTimeout = () => 0; global.clearTimeout = () => {};

const card1 = { id: 11, name: 'Chase <Freedom>', type: 'credit_card', balance: -10644.65, balance_basis: 'bank', balance_as_of: '2026-11-01', is_active: true };
const card2 = { id: 12, name: 'Citi Card', type: 'credit', balance: 7759.13, balance_basis: 'bank_unordered', balance_as_of: '2026-10-30', is_active: true };
const linked = { id: 13, name: 'Linked Visa', type: 'credit_card', balance: 2000, balance_basis: 'bank', is_active: true };
const noBal = { id: 14, name: 'Store Card', type: 'credit_card', balance: 420, balance_basis: 'activity', is_active: true };
const chk = { id: 15, name: 'Checking', type: 'checking', balance: 5000, balance_basis: 'bank', is_active: true };
const gone = { id: 16, name: 'Old Loan', type: 'loan', balance: 900, balance_basis: 'bank', is_active: false };
const loc = { id: 17, name: 'Home LOC', type: 'line_of_credit', balance: 1000, balance_basis: 'bank', is_active: true };
const debt = { id: 1, name: 'Visa entry', currentBal: 2000, beginBal: 2500, linkedAccountId: 13, paidInFull: false };
const out = {};
const state = (accounts, debtCards) => { global.S = { accounts, debtCards, accountsLoaded: true, hsaFsa: [], netWorth: { savings: 0, savingsSource: 'typed' }, lifeStage: {} }; };

(async () => {
  state([card1, card2], []);
  updateNetWorth();
  out.repro = { liab: S.netWorth._totalLiab, shown: els.nwTotalLiabilities.textContent, rows: els.nwLiabilityRows.innerHTML,
                card: els.nwOwedAccounts.textContent };
  await autoSnapshotNetWorthIfDue();
  out.reproSnap = posts.pop();

  state([card1, card2, linked, noBal, chk, gone, loc], [debt]);
  updateNetWorth();
  out.mixed = { liab: S.netWorth._totalLiab, rows: els.nwLiabilityRows.innerHTML, head: els.nwInvGap.textContent };
  await autoSnapshotNetWorthIfDue();
  out.mixedSnap = posts.pop();
  const o = _nwOwedAccounts();
  out.owed = { known: o.known.map(a => a.id), unknown: o.unknown.map(a => a.id), total: o.total };

  state([card1], []); S.accountsLoaded = false;
  updateNetWorth();
  out.notLoaded = S.netWorth._totalLiab;
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""


def run(ctx):
    check, js, html = ctx.check, ctx.app_src, ctx.html_src
    names = ('_acctBalanceKnown', '_activeDebtCards', '_cardBal', '_hsaFsaTotal', '_nwOwedAccounts', '_nwOwedGapNote',
             '_nwSnapshotNote', 'updateNetWorth', '_nwInvestAccounts', '_nwInvestAcctNote', '_nwInvestAcctLabel', '_nwDebtOwed', '_nwCountedDebts', '_nwPastEndDebts', '_nwOwedOf', '_nwCashTypeAccounts', '_nwOtherAccounts', '_nwSum', '_nwSlice3Note')   # item 119 C7: the one sum   # s310 Y1
    try:
        parts = [_extract(js, n) for n in names] + [_extract(js, 'autoSnapshotNetWorthIfDue', 'async function '),
                                                    _extract(js, '_nwLoadPortfolioAccounts', 'async function ')]
        for const in ('const _NW_INVEST_ACCT_GROUP', 'let _nwPortfolioAcctIds', 'let _nwLastPortfolio'):   # s310 Y1
            tail = js[js.index(const):]
            parts.insert(0, tail[:tail.index('\n')])
        owed_types = js[js.index('const _NW_OWED_TYPES'):]
        parts.insert(0, owed_types[:owed_types.index('\n')])
    except ValueError as e:
        parts = []
        print(f'        s304: {e}')
    res, proc = {}, None
    if parts:
        try:
            proc = subprocess.run(['node', '-e', '\n'.join(parts) + HARNESS], capture_output=True, text=True, timeout=60)
            res = json.loads(proc.stdout.strip() or '{}')
        except Exception as e:                      # noqa: BLE001
            print(f'        node harness failed: {e}')
        if not res and proc is not None:
            print(f'        node harness: {proc.stderr[:800]}')

    r = res.get('repro') or {}
    check(f"s304 N1 two imported cards with no Debt Payoff entries are $18,403.78 of liabilities on the page ({r.get('liab')}, {r.get('shown')})",
          abs((r.get('liab') or 0) - 18403.78) < 0.005 and r.get('shown') == '$18,403.78')
    snap = res.get('reproSnap') or {}
    check(f"s304 N1 the boot snapshot records the same liabilities ({snap.get('liabilities')})",
          abs((snap.get('liabilities') or 0) - 18403.78) < 0.005)

    m = res.get('mixed') or {}
    check(f"s304 N2 a card linked to a Debt Payoff entry is counted through the entry once ($2,000 + $18,403.78 + $1,000 LOC: {m.get('liab')})",
          abs((m.get('liab') or 0) - 21403.78) < 0.005 and abs(((res.get('mixedSnap') or {}).get('liabilities') or 0) - 21403.78) < 0.005)
    rows, head = m.get('rows') or '', m.get('head') or ''
    check('s304 N3 the Liabilities list names each account counted with its bank balance, escaped',
          'Chase &lt;Freedom&gt; (bank balance as of 2026-11-01)' in rows and '$10,644.65' in rows
          and 'Citi Card (bank balance' in rows and '$7,759.13' in rows and 'Home LOC' in rows
          and 'Linked Visa' not in rows and '<Freedom>' not in rows
          and 'Plus $18,403.78 owed on accounts not on your Debt page' in (r.get('card') or ''))
    check('s304 N3 a card with no bank balance is named as left out, on the list and beside the headline',
          'Not counted: Store Card' in rows and 'Liabilities leave out Store Card: no bank balance on record.' in head
          and 'Liabilities include' not in head)
    note = (res.get('mixedSnap') or {}).get('note') or ''
    check(f"s304 N3 the snapshot's note says which accounts were counted and which left out ({note[:120]})",
          'Liabilities include Chase <Freedom> $10,644.65, Citi Card $7,759.13, Home LOC $1,000.00' in note
          and 'leave out Store Card' in note)
    o = res.get('owed') or {}
    check(f"s304 N4 checking and an archived loan are not liabilities; the linked card is not counted again ({o})",
          o.get('known') == [11, 12, 17] and o.get('unknown') == [14] and o.get('total') == 19403.78)
    check(f"s304 N4 before the accounts are read nothing is guessed ({res.get('notLoaded')})", res.get('notLoaded') == 0)
    check('s304 the Net Worth panel has the line under the Debt Payoff figure', 'id="nwOwedAccounts"' in html)
