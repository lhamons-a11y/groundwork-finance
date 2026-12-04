"""The Investments page's Transaction History table, wired (approved recommendation item 5, 2026-11-12).

    H1  GET /api/investments/transactions is newest first, and the same day's entries newest-recorded first
    H2  a split carries its ratio (its shares are 0), so the table can say "2-for-1"
    H3  the rows: date, account, type, ticker, shares as stored (0.125 stays 0.125), price / total / fees with cents
        via fmt(), the note; every text field escaped; a Delete on each row; an account outside the investment list
        (type brokerage) still named; a sale (stored negative) shows its shares sold, not "-2.5"
    H4  the page fills the table and the "All tickers" filter (from the tickers that have transactions) whenever the
        portfolio renders; the header has the ten columns the rows fill
    H5  Delete asks first (confirmAction), calls DELETE /api/investments/transactions/<id>, then refreshes positions,
        the portfolio and realized gains; deleting a buy takes its shares out of the position
"""
import json
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def _fn(src, name):
    i = src.find(f'function {name}(')
    if i < 0:
        return ''
    if src[max(0, i - 6):i] == 'async ':
        i -= 6
    return src[i:src.index('\n}\n', i) + 2]


def run(ctx):
    check, c, H, app = ctx.check, ctx.c, ctx.H, ctx.app_src
    html = (BASE / 'static' / 'index.html').read_text(encoding='utf-8')

    aid = c.post('/api/accounts', json={'name': 's305 Brokerage', 'type': 'brokerage'}, headers=H).get_json()['data']['id']

    def tx(**k):
        r = c.post('/api/investments/transactions', json={'account_id': aid, **k}, headers=H)
        return r.get_json()['data']['id'] if r.status_code == 201 else None

    def mine():
        return [t for t in c.get(f'/api/investments/transactions?account_id={aid}', headers=H).get_json()['data']]

    def held():
        ps = [p for p in c.get('/api/investments/positions', headers=H).get_json()['data']['positions']
              if p['account_id'] == aid and p['ticker'] == 'S305']
        return round(ps[0]['total_shares'], 6) if ps else 0

    ids = []
    try:
        ids.append(tx(type='buy', ticker='S305', shares=10, price_per_share=150, fees=4.95, date='2024-01-02'))
        ids.append(tx(type='buy', ticker='S305', shares=0.125, price_per_share=200, date='2024-03-01'))
        ids.append(tx(type='dividend', ticker='S305', total_amount=12.5, date='2024-03-01'))
        ids.append(tx(type='split', ticker='S305', date='2024-06-01', meta={'ratio': 2}))

        # ── H1 / H2 ──
        got = mine()
        order = [t['id'] for t in got]
        check(f's305 H1 newest first, the same day newest-recorded first (got {order})',
              order == [ids[3], ids[2], ids[1], ids[0]])
        split = next((t for t in got if t['type'] == 'split'), {})
        check(f's305 H2 a split carries its ratio ({split.get("ratio")})', split.get('ratio') == 2.0)

        # ── H3: the rows, rendered by the page's own code ──
        rows = [dict(t) for t in got]
        rows[1]['note'] = '<img src=x onerror=alert(1)> & "q"'
        rows.append({'id': 999999, 'account_id': aid, 'type': 'sell', 'ticker': 'S305', 'shares': -2.5,
                     'price_per_share': 240, 'total_amount': 600, 'fees': 0, 'date': '2024-07-01', 'note': ''})
        js = '\n'.join(_fn(app, n) for n in ('fmt', 'esc', '_invDate', '_invTxnRowsHtml')) + (
            '\nconsole.log(JSON.stringify({h: _invTxnRowsHtml(%s, %s), e: _invTxnRowsHtml([], {})}));'
            % (json.dumps(rows), json.dumps({str(aid): 's305 <Brokerage>'})))
        try:
            out = json.loads(subprocess.run(['node', '-e', js], capture_output=True, text=True, timeout=30).stdout or '{}')
        except Exception as e:     # noqa: BLE001
            out = {'error': str(e)}
        h = out.get('h', '')
        check(f's305 H3 one row per transaction, each with a Delete (error: {out.get("error")})',
              h.count('class="inv-txn-row"') == 5 and h.count('onclick="deleteInvTransaction(') == 5
              and all(f'deleteInvTransaction({i})' in h for i in ids))
        check('s305 H3 money with cents, shares as stored, a split as its ratio',
              '$150.00' in h and '$1,500.00' in h and '$4.95' in h and '$12.50' in h and '$25.00' in h
              and '>0.125<' in h and '2-for-1' in h and '>10<' in h and '>2.5<' in h and '-2.5' not in h)
        check('s305 H3 every text field escaped: the note and the account name',
              '<img' not in h and '&lt;img src=x onerror=alert(1)&gt; &amp; &quot;q&quot;' in h
              and 's305 &lt;Brokerage&gt;' in h)
        check('s305 H3 no transactions reads as such', 'No transactions recorded.' in out.get('e', ''))

        # ── H4 ──
        ri = _fn(app, 'renderInvestments')
        lt = _fn(app, '_loadInvTransactions')
        check('s305 H4 the portfolio render fills the history and its ticker filter',
              'await _loadInvTransactions();' in ri
              and "API.get('/api/investments/transactions'" in lt
              and "g('invTxnTickerFilter')" in lt and '<option value="">All tickers</option>' in lt
              and 'filterInvTransactions();' in lt and 'S.accounts' in lt and '_invAccountsCache' in lt)
        thead = html[html.index('id="invTxnTable"'):html.index('id="invTxnBody"')]
        check('s305 H4 the header has the ten columns the rows fill',
              thead.count('<th>') + thead.count('<th ') == 10 and all(w in thead for w in ('Account', 'Fees', 'Note')))

        # ── H5 ──
        de = _fn(app, 'deleteInvTransaction')
        check('s305 H5 Delete asks first, then deletes and refreshes positions, portfolio and realized gains',
              'confirmAction(' in de and de.index('confirmAction(') < de.index('API.delete(')
              and 'API.delete(`/api/investments/transactions/${id}`)' in de
              and 'await renderInvestments();' in de and '_loadRealizedGains()' in de)
        before = held()
        r = c.delete(f'/api/investments/transactions/{ids[1]}', headers=H)
        check(f's305 H5 deleting the 0.125-share buy takes it out of the position ({before} -> {held()})',
              r.status_code == 200 and before == 20.25 and held() == 20.0 and ids[1] not in [t['id'] for t in mine()])
    finally:
        for t in mine():
            c.delete(f"/api/investments/transactions/{t['id']}", headers=H)
