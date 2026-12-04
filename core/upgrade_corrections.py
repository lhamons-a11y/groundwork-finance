"""The one-time upgrade corrections (QA 2026-11-13 group W).

Rob's ruling (2026-11-13): "the fixes should run a database wide recalculation. With that the values that are in the
historian should get updated not due to a user changing numbers but due to bugs in the software. This needs to happen to
keep the users total as correct as possible."

When a database first boots on this version - after the schema migration and after the pre-upgrade backup (a backup of
its own is made first when none was this boot, and nothing is corrected when that backup fails) - every step in STEPS
runs once. A step reads the records and returns the figures an earlier version got wrong, as changes
{table, row_id, field, old, new, reason}; the runner sets each one and writes ONE HistorianEntry 'bug_correction' per
change, so "Undo all corrections" can put back every old value from the log alone.

What is never changed: anything the person typed or chose - typed balances, budget lines, the Net Worth page's typed
fields (home value, 401(k) / IRA, brokerage), hand-filed categories, their answers. Only figures Groundwork computed or
wrote itself. A past figure that can't be recomputed from the records is marked (a note on the snapshot, `superseded` on
a historian entry, a debt to confirm), never guessed.

Steps built elsewhere plug in: X6's bank_importer.refile_untouched_other (applied, Other only,
the person's hand-filed lines and rules left alone) and Y3's server.recompute_presplit_sells (offered; re-booked only on
the person's yes, from the notice).
"""
import json
import logging
from datetime import datetime, timedelta

from core.database import (Account, AppSetting, Base, DebtAccount, DebtBalanceHistory, HistorianEntry,
                           InvestmentLot, InvestmentTransaction, NetWorthSnapshot, Transaction, db_session)

logger = logging.getLogger('groundwork.upgrade_corrections')

# Which set of corrections this database has had. Bumped only when a step is added; every step looks only at records
# from before the database's first boot on corrected code (summary 'before'), so figures the fixed code wrote are never
# taken for an old version's.
CORRECTIONS_VERSION = '20261119-r4'     # r4: item 119's rule changes, said per household (rule_notes)
SETTING_APPLIED = 'bug_corrections_applied'
SETTING_SUMMARY = 'bug_corrections_summary'
SETTING_CONFIRM = 'debt_balance_confirm'          # debts whose balance the person is asked once to check
CATEGORY = 'bug_correction'
UNDONE = 'bug_correction_undone'

# The Net Worth page's rules (static/js/app.js _NW_OWED_TYPES, item 3; money_kind.INVEST_ACCOUNTS, round 3 Y1).
OWED_TYPES = {'credit', 'credit_card', 'loan', 'line_of_credit', 'mortgage', 'heloc'}
INVEST_TYPES = {'investment', 'retirement', 'ira', '401k', 'brokerage'}
BOOT_WINDOW = timedelta(seconds=120)      # the start-up snapshot is posted seconds after bootstrap's session_start
ITEM3_NOTE = 'bank balances of accounts not on your Debt page'   # _nwOwedGapNote(true): written by item 3's code
INVEST_NOTE = 'bank balances of investment accounts the Investments page does not value'   # Y1's _nwInvestAcctNote(true)
_HELPERS = {}                              # server's functions, handed in at boot (never `import server` from here)

GROUP_LABELS = {
    'snapshot_retirement': 'Net worth snapshots that counted the 401(k) and IRA twice',
    'snapshot_owed': 'Net worth snapshots that left out card and loan accounts',
    'snapshot_invest_accounts': 'Net worth snapshots that left out investment accounts',
    'snapshot_marked': 'Net worth snapshots marked "may be off" (the figure then can\'t be known)',
    'milestone_variance': 'Net worth goal pace entries recomputed from corrected snapshots',
    'superseded': 'History entries set aside (worked out from a figure that was wrong)',
    'debt_balance': 'Debt balances read the wrong way from the bank\'s balance',
    'debt_history': 'Debt history months read the wrong way from the bank\'s balance',
    'money_rounding': 'Investment amounts stored with stray fractions of a cent',
    'refile_untouched_other': 'Older lines in Other filed by today\'s rules',
}


# ── small helpers ────────────────────────────────────────────────────────────────────────────────────────────────────

def _setting(session, key):
    return session.query(AppSetting).filter_by(key=key).first()


def _setting_json(session, key, default=None):
    row = _setting(session, key)
    try:
        return json.loads(row.value) if row and row.value else default
    except (TypeError, ValueError):
        return default


def _put_setting(session, key, value):
    row = _setting(session, key)
    if row:
        row.value = value
    else:
        session.add(AppSetting(key=key, value=value))
    session.flush()


def _num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _c(v):
    return round(float(v or 0) + 0.0, 2)


def _model(table):
    for m in Base.registry.mappers:
        if getattr(m.class_, '__tablename__', None) == table:
            return m.class_
    return None


def _same(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(float(a) - float(b)) < 0.005
    return a == b


def _change(step, group, table, row_id, field, old, new, reason, effect=0.0, **extra):
    return {'step': step, 'group': group, 'table': table, 'row_id': row_id, 'field': field, 'old': old, 'new': new,
            'reason': reason, 'effect': round(effect or 0, 2), **extra}


def _has_records(session):
    return any(session.query(m.id).first() for m in (Transaction, DebtAccount, Account, NetWorthSnapshot))


def _fixed_code_since(session):
    """When this database first ran a version with these fixes: the summary's 'before', else now."""
    s = _setting_json(session, SETTING_SUMMARY, {}) or {}
    try:
        return datetime.fromisoformat(s['before']) if s.get('before') else datetime.now()
    except ValueError:
        return datetime.now()


def _era_2_0(session):
    """The moment this database first ran Groundwork 2.0: item 109's one-time clock marker is written by 2.0's first
    migration and never again. None when it isn't there."""
    row = _setting(session, 'clock_local_v109')
    return row.updated_at if row and row.updated_at else None


def _value_then(session, key, when):
    """(value, known): a Net Worth page field's value at `when`. A setting row unchanged since then held the same value
    (an unchanged value writes no update); one changed since can't be known. No row: never typed, 0."""
    row = _setting(session, key)
    if not row:
        return 0.0, True
    if row.updated_at and row.updated_at <= when:
        return _num(row.value), True
    return None, False


def _bank_balance_as_of(session, helpers, account_id, day, known_at):
    """The account's bank balance on `day`, from the rows Groundwork had by `known_at` - the bank's own running balance
    only (the chain-resolved row, as the accounts list reads it). None when it had none."""
    rows = session.query(Transaction).filter(Transaction.account_id == account_id, Transaction.date <= day,
                                             Transaction.created_at <= known_at).all()
    anchor, _ok = helpers['anchor'](rows)
    return (round(anchor.running_balance, 2), anchor.date) if anchor is not None else (None, None)


# ── step 1: net worth snapshots ──────────────────────────────────────────────────────────────────────────────────────

def step_snapshots(session, apply, ctx):
    """Each snapshot recomputed in the parts 2.0.x got wrong, from the records:
    - the start-up snapshot (and the paid-off one) added the 401(k) and IRA to the investments figure that already held
      them (QA 2026-11-11 fix 12) - taken off when both typed figures are known for that day;
    - card / loan accounts not on the Debt page were not liabilities (QA 2026-11-12 item 3) - added at the bank balance
      the account had that day, from rows imported by then;
    - tracked investment / IRA accounts not valued by the portfolio were not assets (QA 2026-11-13 Y1) - added the same
      way, only when no 401(k) / IRA figure was typed (it may be the same money).
    What can't be known - the typed figures changed since, the brokerage left out of a start-up snapshot (Y2: the
    portfolio's value that day isn't kept), 1.x's investments figure - is said in the snapshot's note."""
    out = []
    before = ctx['before']
    era = _era_2_0(session)
    starts = sorted(e.created_at for e in session.query(HistorianEntry.created_at).filter(
        HistorianEntry.event_category == 'session_start', HistorianEntry.created_at < before).all() if e.created_at)
    check = _setting_json(session, 'nw_check_note')
    owed_accts = [a for a in session.query(Account).all() if (a.type or '').lower() in OWED_TYPES and a.is_active is not False]
    inv_accts = [a for a in session.query(Account).all() if (a.type or '').lower() in INVEST_TYPES
                 and a.is_active is not False]
    debts = session.query(DebtAccount).all()
    import bisect
    for s in session.query(NetWorthSnapshot).filter(NetWorthSnapshot.created_at < before).order_by(NetWorthSnapshot.id).all():
        if not (s.assets or s.liabilities or s.net_worth) or not s.created_at:
            continue                                    # item 38 P4: a row without figures is not a $0 net worth
        when, day = s.created_at, s.created_at.date()
        notes = s.notes or ''
        i = bisect.bisect_right(starts, when)
        auto = notes.startswith('Paid off:') or (i > 0 and when - starts[i - 1] <= BOOT_WINDOW)
        d_assets = d_liab = 0.0
        said, marks, groups = [], [], []

        # (a) the 401(k) and IRA counted twice by the start-up / paid-off snapshot
        v401, k401 = _value_then(session, 'retirement_401k', when)
        vira, kira = _value_then(session, 'retirement_ira', when)
        now_ret = _num(getattr(_setting(session, 'retirement_401k'), 'value', 0)) + \
            _num(getattr(_setting(session, 'retirement_ira'), 'value', 0))
        # A 401(k) / IRA figure typed on the Net Worth page that day (or, not knowable, one typed now)
        typed_ret = (v401 + vira > 0) if (k401 and kira) else now_ret > 0
        if auto:
            if k401 and kira:
                twice = _c(v401 + vira)
                if twice > 0:
                    d_assets -= twice
                    said.append(f'the 401(k) and IRA ({twice:,.2f}) were counted twice')
                    groups.append('snapshot_retirement')
            elif typed_ret:
                marks.append('it may have counted the 401(k) and IRA twice (their figures have changed since)')
            inv_then = _setting(session, 'investments_balance')
            held = session.query(InvestmentLot.id).filter(
                InvestmentLot.purchase_date <= day,
                (InvestmentLot.is_closed.is_(False)) | (InvestmentLot.closed_date > day)).first()
            if held and (not inv_then or (inv_then.updated_at and inv_then.updated_at > when) or not _num(inv_then.value)):
                marks.append('it may have left out your brokerage investments (taken at start-up before the portfolio '
                             'was counted)')
        if era and when < era and now_ret > 0:
            marks.append('Groundwork 1.x may have saved the investments figure with the 401(k) and IRA in it more than once')
        elif check and now_ret > 0 and (not check.get('checked') or (check.get('checked_at') and
                                                                     when.isoformat() < str(check['checked_at']))):
            marks.append('the investments figure carried over from 1.x had not been checked yet')

        # (b) card / loan accounts not on the Debt page (item 3) - unless item 3's own code took this snapshot
        if ITEM3_NOTE not in notes:
            for a in owed_accts:
                if any(d.linked_account_id == a.id and d.created_at and d.created_at <= when for d in debts):
                    continue                            # counted through its Debt Payoff entry then, once
                bal, as_of = _bank_balance_as_of(session, ctx['helpers'], a.id, day, when)
                if bal is not None and abs(bal) >= 0.005:
                    d_liab += abs(bal)
                    said.append(f'{a.name} owed {abs(bal):,.2f} (bank balance {as_of.isoformat()}) and was left out')
                    if 'snapshot_owed' not in groups:
                        groups.append('snapshot_owed')

        # (c) tracked investment / IRA accounts with a bank balance (Y1, app.js _nwInvestAccounts): one the portfolio
        # valued that day (it held open lots) is counted there, never twice; a balance below zero counts as 0.
        valued = {r[0] for r in session.query(InvestmentLot.account_id).filter(
            InvestmentLot.account_id.isnot(None), InvestmentLot.purchase_date <= day,
            (InvestmentLot.is_closed.is_(False)) | (InvestmentLot.closed_date > day)).distinct()}
        for a in (inv_accts if INVEST_NOTE not in notes else []):
            if a.id in valued:
                continue
            bal, as_of = _bank_balance_as_of(session, ctx['helpers'], a.id, day, when)
            bal = max(0.0, bal) if bal is not None else None
            if bal is None or bal < 0.005:
                continue
            if typed_ret:
                marks.append(f'{a.name} ({bal:,.2f} by the bank) was left out, and may be in the 401(k) / IRA typed')
                continue
            d_assets += bal
            said.append(f'{a.name} held {bal:,.2f} (bank balance {as_of.isoformat()}) and was left out')
            if 'snapshot_invest_accounts' not in groups:
                groups.append('snapshot_invest_accounts')

        old_nw = _c(s.net_worth)
        rec = {'old_nw': old_nw, 'new_nw': old_nw, 'marked': bool(marks)}
        if d_assets or d_liab:
            na, nl = _c((s.assets or 0) + d_assets), _c((s.liabilities or 0) + d_liab)
            nn = _c(na - nl)
            rec['new_nw'] = nn
            reason = '2.0.x snapshot: ' + '; '.join(said)
            g = groups[0]
            if d_assets:
                out.append(_change('snapshots', g, 'net_worth_snapshots', s.id, 'assets', s.assets, na, reason,
                                   counts=False))
            if d_liab:
                out.append(_change('snapshots', g, 'net_worth_snapshots', s.id, 'liabilities', s.liabilities, nl, reason,
                                   counts=False))
            out.append(_change('snapshots', g, 'net_worth_snapshots', s.id, 'net_worth', s.net_worth, nn, reason,
                               effect=nn - old_nw, groups=groups))
        add = []
        if said:
            add.append(f'Corrected {date_str()} by Groundwork: {"; ".join(said)}.')
        if marks:
            add.append(f'May be off: recorded by an earlier version - {"; ".join(dict.fromkeys(marks))}.')
        if add:
            new_notes = (notes + ' ' + ' '.join(add)).strip()[:2000]
            out.append(_change('snapshots', 'snapshot_marked', 'net_worth_snapshots', s.id, 'notes', s.notes, new_notes,
                               'what this snapshot got wrong, said on it', counts=bool(marks)))
        ctx['snapshots'][s.id] = rec
    return out


def date_str():
    return datetime.now().date().isoformat()


# ── step 2: historian entries worked out from figures corrected above ────────────────────────────────────────────────

def _supersede(e, reason):
    try:
        cx = json.loads(e.context_json or '{}') or {}
    except (TypeError, ValueError):
        cx = {}
    if cx.get('superseded'):
        return None
    cx.update(superseded=True, superseded_reason=reason, superseded_at=date_str())
    return _change('historian', 'superseded', 'historian_entries', e.id, 'context_json', e.context_json,
                   json.dumps(cx), reason)


def step_historian(session, apply, ctx):
    """net_worth_milestone_variance: the actual recomputed from its corrected snapshot (the entry is written in the same
    request as the snapshot, with its figure); one whose snapshot is marked "may be off" is set aside (superseded).
    investment_allocation_drift: entries after a sale recorded in pre-split shares (round 3 Y3 - the positions were
    wrong, and the prices of that day aren't kept) are set aside. The other variance categories compare what the person
    typed (a fund's monthly figure, a payment pattern, a purchase's cost) and read no figure fixed here."""
    out = []
    snaps = session.query(NetWorthSnapshot).filter(NetWorthSnapshot.created_at < ctx['before']).all()
    for e in session.query(HistorianEntry).filter(HistorianEntry.event_category == 'net_worth_milestone_variance',
                                                  HistorianEntry.created_at < ctx['before']).all():
        if not e.created_at or e.actual_value is None:
            continue
        match = [s for s in snaps if s.created_at and s.id in ctx['snapshots']
                 and abs((s.created_at - e.created_at).total_seconds()) <= 5
                 and abs(ctx['snapshots'][s.id]['old_nw'] - e.actual_value) < 0.005]
        if len(match) != 1:
            continue
        rec = ctx['snapshots'][match[0].id]
        if abs(rec['new_nw'] - rec['old_nw']) >= 0.005:
            new = rec['new_nw']
            reason = f'its net worth snapshot (#{match[0].id}) was corrected'
            out.append(_change('historian', 'milestone_variance', 'historian_entries', e.id, 'actual_value',
                               e.actual_value, new, reason))
            if e.expected_value is not None:
                va = round(new - e.expected_value, 2)
                out.append(_change('historian', 'milestone_variance', 'historian_entries', e.id, 'variance_amount',
                                   e.variance_amount, va, reason, counts=False))
                if e.expected_value:
                    out.append(_change('historian', 'milestone_variance', 'historian_entries', e.id, 'variance_pct',
                                       e.variance_pct, round(va / e.expected_value * 100, 1), reason, counts=False))
        elif rec['marked']:
            c = _supersede(e, f'its net worth snapshot (#{match[0].id}) may be off: recorded by an earlier version')
            if c:
                out.append(c)
    first_bad = _first_presplit_sell(session, ctx['before'])
    if first_bad:
        for e in session.query(HistorianEntry).filter(HistorianEntry.event_category == 'investment_allocation_drift',
                                                      HistorianEntry.created_at >= first_bad,
                                                      HistorianEntry.created_at < ctx['before']).all():
            c = _supersede(e, 'worked out from holdings after a sale recorded in pre-split shares')
            if c:
                out.append(c)
    return out


def _first_presplit_sell(session, before):
    """When the first sale was recorded that an earlier version measured in pre-split shares: a sell after a split on
    its ticker, of a ticker bought before the split, recorded before this version. None when there is none."""
    splits = session.query(InvestmentTransaction).filter(InvestmentTransaction.type == 'split').all()
    first = None
    for sp in splits:
        if not session.query(InvestmentLot.id).filter(InvestmentLot.ticker == sp.ticker,
                                                      InvestmentLot.purchase_date < sp.date).first():
            continue
        for sell in session.query(InvestmentTransaction).filter(
                InvestmentTransaction.type == 'sell', InvestmentTransaction.ticker == sp.ticker,
                InvestmentTransaction.date >= sp.date, InvestmentTransaction.created_at < before).all():
            if sell.created_at and (first is None or sell.created_at < first):
                first = sell.created_at
    return first


# ── step 3: debt balances and their history ──────────────────────────────────────────────────────────────────────────

def _raw_201_anchor(rows):
    """2.0.x's pick: the newest row by (date, id) with a running balance that wasn't 0 (QA 2026-11-11 B3)."""
    rows = [t for t in rows if t.running_balance is not None and t.running_balance != 0]
    return max(rows, key=lambda t: (t.date, t.id)) if rows else None


def step_debts(session, apply, ctx):
    """A linked debt whose account carries the bank's running balance: 2.0.x stored the newest non-zero running balance
    as it stood - an OFX card's owed figure negative (QA 2026-11-11 B1), a card the bank brought to $0.00 at its last
    non-zero balance (B3). Where the stored figure is exactly what 2.0.x wrote and today's reading of the same rows
    differs, it is set to today's reading; the month history the same way. A balance with a typed date is never moved.
    A debt whose account has no running balance can't be recomputed: when 2.0.x added its first import's lines to the
    balance typed before it (Chase 3,392.32 became 6,784.64), it is asked once to be checked (SETTING_CONFIRM)."""
    out, confirm = [], []
    h = ctx['helpers']
    for debt in session.query(DebtAccount).filter(DebtAccount.linked_account_id.isnot(None)).all():
        rows = session.query(Transaction).filter(Transaction.account_id == debt.linked_account_id,
                                                 Transaction.created_at < ctx['before']).all()
        if not rows:
            continue
        anchor, _ok = h['anchor'](rows)
        if anchor is not None:
            raw = _raw_201_anchor(rows)
            if (debt.current_balance_set_at is None and raw is not None and debt.current_balance is not None
                    and abs(debt.current_balance - round(raw.running_balance, 2)) < 0.005
                    and h['current'](session, debt, anchor.date)):
                today = h['owed'](rows, anchor)
                if abs(today - debt.current_balance) >= 0.01:
                    why = ('the bank\'s balance is $0.00 and 2.0.x kept the last balance that wasn\'t'
                           if anchor.running_balance == 0 else
                           'the file states what is owed as a negative balance and 2.0.x stored it as it stood')
                    out.append(_change('debts', 'debt_balance', 'debt_accounts', debt.id, 'current_balance',
                                       debt.current_balance, today, f'{debt.name}: {why} (QA 2026-11-11 B1/B3)',
                                       effect=today - debt.current_balance, debt_account_id=debt.id))
            for hrow in session.query(DebtBalanceHistory).filter(DebtBalanceHistory.debt_id == debt.id,
                                                                 DebtBalanceHistory.statement_period_end.isnot(None)).all():
                upto = [t for t in rows if t.date and t.date.isoformat() <= hrow.statement_period_end]
                a2, _ = h['anchor'](upto)
                r2 = _raw_201_anchor(upto)
                if a2 is None or r2 is None or abs(hrow.balance - round(r2.running_balance, 2)) >= 0.005:
                    continue
                today = h['owed'](upto, a2)
                if abs(today - hrow.balance) >= 0.01:
                    out.append(_change('debts', 'debt_history', 'debt_balance_history', hrow.id, 'balance', hrow.balance,
                                       today, f'{debt.name} {hrow.month}: the bank\'s balance read the way it counts '
                                              f'(QA 2026-11-11 B1/B3)', debt_account_id=debt.id))
            continue
        # No running balance: 2.0.x moved the typed balance by every import's lines, the first one included.
        if debt.current_balance_set_at is not None or not debt.created_at:
            continue
        batches = {}
        for t in rows:
            if t.import_batch and t.created_at:
                b = batches.setdefault(t.import_batch, [t.created_at, 0.0])
                b[0] = min(b[0], t.created_at)
                b[1] += (t.amount if t.type == 'debit' else -t.amount)
        later = sorted((v for v in batches.values() if v[0] > debt.created_at), key=lambda v: v[0])
        if later and abs(later[0][1]) > 0.01:
            confirm.append({'debt_id': debt.id, 'name': debt.name, 'balance': _c(debt.current_balance),
                            'first_import_net': _c(later[0][1]), 'first_import_at': later[0][0].isoformat(timespec='seconds'),
                            'reason': 'An earlier version added the lines of your first import of this account to the '
                                      'balance you had typed, which may already have held them.'})
    ctx['confirm'] = confirm
    return out


# ── step 4: other stored figures ─────────────────────────────────────────────────────────────────────────────────────

def step_rounding(session, apply, ctx):
    """Round 3 Y4: an investment's total stored unrounded (6627.500000000001). Only float noise under a millionth of
    a dollar is rounded off - a typed amount is never otherwise touched."""
    out = []
    for t in session.query(InvestmentTransaction).filter(InvestmentTransaction.created_at < ctx['before']).all():
        v = t.total_amount
        if v is None:
            continue
        r = round(v, 2)
        if v != r and abs(v - r) < 1e-6:
            out.append(_change('rounding', 'money_rounding', 'investment_transactions', t.id, 'total_amount', v, r,
                               'stored with a fraction of a cent from floating-point arithmetic (QA 2026-11-13 Y4)'))
    return out


def step_refile(session, apply, ctx):
    """QA 2026-11-13 X6 (group X's function): lines an older importer left in Other that today's rules file elsewhere.
    Other only (everywhere=False) - the bank's own category label isn't stored, so lines elsewhere could be the bank's
    say. The person's hand-filed lines and import rules are left alone by the function. It applies itself (and tags its
    corrections REFILE_VIA); the old and new category of each line are logged here."""
    try:
        import bank_importer as bi
        fn = bi.refile_untouched_other
    except (ImportError, AttributeError):
        return []
    found = fn(session, apply=False)
    if not found.get('count'):
        return []
    ids = [r[0] for r in found['rows']]
    old = {t.id: t.category_id for t in session.query(Transaction).filter(Transaction.id.in_(ids)).all()}
    if not apply:
        return []
    res = fn(session, apply=True)
    moved = {r[0]: r for r in res['rows']}
    out = []
    for t in session.query(Transaction).filter(Transaction.id.in_(list(moved))).all():
        if old.get(t.id) != t.category_id:
            r = moved[t.id]
            out.append(_change('refile', 'refile_untouched_other', 'transactions', t.id, 'category_id', old.get(t.id),
                               t.category_id, f'filed {r[1] or "Other"} by an older importer; today\'s rules file it '
                                              f'{r[2]} (QA 2026-11-13 X6)', effect=abs(r[3]), applied=True))
    return out


def _presplit_rows(session):
    fn = _HELPERS.get('presplit')
    return fn(session, apply=False) if fn else []


def offer_presplit_sells(session):
    """Round 3 Y3 (group Y's server.recompute_presplit_sells): sales 2.0.1 recorded in pre-split shares. Re-booking a
    sale deletes and re-enters its sale records - not a figure the log can put back - so it is offered (the notice,
    Settings), and done only on the person's yes (POST /presplit-sells). Never applied here."""
    rows = _presplit_rows(session)
    n = len(rows or [])
    return {'key': 'recompute_presplit_sells', 'count': n,
            'rows': [{'txn_id': r.get('txn_id'), 'ticker': r.get('ticker'), 'date': str(r.get('date')),
                      'old': r.get('old'), 'new': r.get('new')} for r in rows],
            'text': f'{n} sale{"" if n == 1 else "s"} recorded before a stock split by an earlier version '
                    f'{"was" if n == 1 else "were"} measured in pre-split shares.'} if n else None


# The registry: (name, function(session, apply, ctx) -> changes). Order matters: the historian step reads what the
# snapshot step found.
STEPS = [
    ('snapshots', step_snapshots),
    ('historian', step_historian),
    ('debts', step_debts),
    ('rounding', step_rounding),
    ('refile', step_refile),
]
OFFERS = [offer_presplit_sells]


# ── the runner ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _logged_keys(session):
    keys = set()
    for e in session.query(HistorianEntry).filter(HistorianEntry.event_category == CATEGORY).all():
        try:
            c = json.loads(e.context_json or '{}')
        except (TypeError, ValueError):
            continue
        keys.add((c.get('table'), c.get('row_id'), c.get('field'), c.get('step')))
    return keys


def _log(session, ch):
    ctx = {k: ch[k] for k in ('step', 'table', 'row_id', 'field', 'old', 'new', 'reason')}
    ctx['group'] = ch['group']
    num = isinstance(ch['old'], (int, float)) and isinstance(ch['new'], (int, float)) and ch['field'] != 'category_id'
    session.add(HistorianEntry(event_category=CATEGORY, debt_account_id=ch.get('debt_account_id'),
                               expected_value=float(ch['old']) if num else None,
                               actual_value=float(ch['new']) if num else None,
                               variance_amount=round(ch['new'] - ch['old'], 2) if num else None,
                               context_json=json.dumps(ctx, default=str)))


# ── Item 119 (2.1.47): how some figures are worked out now ─────────────────────────────────────────────────────────
# The audit engine's rulings change figures worked out on every read - nothing stored to correct or undo - so the
# first open says, once, which of THIS household's figures move and why (U3 a). Only what applies here is said.
def rule_notes(session, helpers):
    from core import money_kind
    from core.database import Category, SinkingFund   # noqa: F401
    out = []
    say = lambda key, text: out.append({'key': key, 'text': text})
    if session.query(Transaction.id).filter(Transaction.pending.is_(True)).first():
        say('pending', 'Charges your bank still shows as pending are no longer counted in spending or in account '
                       'balances until they post - as your bank counts them.')
    try:
        kinds = money_kind.kinds(session)
    except Exception:                                   # noqa: BLE001
        kinds = {}
    ks = {v.get('kind') for v in kinds.values()}
    if {'interest_fees', 'cash_out'} & ks:
        say('year_end', 'The Year-end page\'s spending no longer includes interest and fees or cash taken out; they are '
                        'shown as their own lines beside it, as the Sunday check-in and the Dashboard already counted them.')
    hoa = [c.id for c in session.query(Category).all() if 'hoa' in (c.name or '').lower()]
    if hoa and session.query(Transaction.id).filter(Transaction.category_id.in_(hoa)).first():
        say('hoa', 'HOA fees are now counted as spending (they had been read as interest and fees).')
    debt_in, debt_bal = helpers.get('debt_in'), helpers.get('debt_balance')
    anchor, owed_view = helpers.get('anchor'), helpers.get('owed_view')
    if debt_in and debt_bal:
        from datetime import date as _date
        today = _date.today()
        for d in session.query(DebtAccount).filter_by(is_active=True).all():
            bal = debt_bal(session, d)
            if d.paid_off_at is None and d.end_date and d.end_date < today and (d.debt_type or '') != 'lease' and bal > 0.01:
                say(f'past_end_{d.id}', f'{d.name}\'s end date ({d.end_date.isoformat()}) has passed and it still shows '
                                       f'${bal:,.2f}. It now counts in net worth and every debt figure until you mark it '
                                       f'paid off - Needs attention asks.')
        if session.query(DebtAccount.id).filter(DebtAccount.is_active.is_(True), DebtAccount.paid_off_at.isnot(None),
                                                DebtAccount.current_balance > 0.01).first():
            say('paid_off', 'Debts you marked paid off no longer count in the check-in, Before You Buy, trips or the '
                            'assistant (they had been, with the balance they had when you marked them).')
    if anchor and owed_view:
        for a in session.query(Account).filter(Account.is_active.is_(True)).all():
            t = (a.type or '').lower()
            if t not in OWED_TYPES:
                continue
            posted = [x for x in session.query(Transaction).filter_by(account_id=a.id).all() if not x.pending]
            an, _ok = anchor(posted)
            if an is not None:
                owed, known = owed_view(posted, an)
                if known and owed < -0.005:
                    say(f'credit_{a.id}', f'{a.name} is in credit by ${-owed:,.2f} - your bank owes you this. It now lowers '
                                          f'what you owe in net worth, instead of counting as debt.')
    if session.query(Account.id).filter(Account.is_active.is_(True), Account.type == 'cash').first():
        say('cash_accounts', 'Cash accounts now count in net worth at their balance (unless you type a Cash figure on '
                             'the Net Worth page, which replaces them).')
    plan = helpers.get('debt_plan')
    if plan:
        p = plan(session)
        if p.get('basis') == 'plan' and p['amount'] - p['minimums'] > 0.005:
            say('whats_left', f'Before You Buy\'s "what\'s left each month" now leaves out your debt plan\'s extra '
                              f'(${p["amount"] - p["minimums"]:,.2f} a month), as the Budget page does - that money '
                              f'already goes to your debts.')
    if session.query(Account.id).first():
        say('one_sum', 'Net worth on the Dashboard is now the Net Worth page\'s figure; it had left out some parts (a '
                       'pension\'s estimated value, HSA balances, accounts counted at their bank balance).')
    return out


def run(session, helpers, apply=True):
    """Every step, once. Returns the summary (and, with apply, sets and logs every change; the caller commits)."""
    before = _fixed_code_since(session) if _setting(session, SETTING_SUMMARY) else datetime.now()
    ctx = {'before': before, 'helpers': helpers, 'snapshots': {}, 'confirm': []}
    done = _logged_keys(session)
    groups, errors, n = {}, [], 0
    for name, fn in STEPS:
        try:
            changes = fn(session, apply, ctx) or []
        except Exception as e:                                     # noqa: BLE001 - one step's failure is said, not fatal
            logger.exception('upgrade correction step %s failed', name)
            errors.append({'step': name, 'error': str(e)[:200]})
            continue
        for ch in changes:
            if (ch['table'], ch['row_id'], ch['field'], ch['step']) in done:
                continue                                           # already corrected: never twice
            if apply and not ch.get('applied'):
                model = _model(ch['table'])
                row = session.get(model, ch['row_id']) if model else None
                if row is None or not _same(getattr(row, ch['field']), ch['old']):
                    continue
                setattr(row, ch['field'], ch['new'])
            if apply:
                _log(session, ch)
            n += 1
            if ch.get('counts', True):
                gs = ch.get('groups') or [ch['group']]
                for g in gs:
                    grp = groups.setdefault(g, {'key': g, 'label': GROUP_LABELS.get(g, g), 'count': 0, 'total': 0.0})
                    grp['count'] += 1
                    if g == gs[0]:
                        grp['total'] = round(grp['total'] + ch.get('effect', 0), 2)
        session.flush()
    offers = []
    for off in OFFERS:
        try:
            o = off(session)
            if o:
                offers.append(o)
        except Exception as e:                                     # noqa: BLE001
            logger.exception('upgrade correction offer failed')
            errors.append({'step': off.__name__, 'error': str(e)[:200]})
    if apply and ctx['confirm']:
        _put_setting(session, SETTING_CONFIRM, json.dumps(ctx['confirm']))
    figures = sum(g['count'] for k, g in groups.items() if k not in ('snapshot_marked', 'superseded'))
    try:
        rules = rule_notes(session, helpers or {})
    except Exception as e:                                         # noqa: BLE001 - said, not fatal
        logger.exception('rule notes failed')
        errors.append({'step': 'rule_notes', 'error': str(e)[:200]})
        rules = []
    return {'version': CORRECTIONS_VERSION, 'at': datetime.now().isoformat(timespec='seconds'),
            'before': before.isoformat(timespec='seconds'), 'changes': n, 'figures': figures,
            'groups': sorted(groups.values(), key=lambda g: g['label']), 'confirm_debts': ctx['confirm'],
            'offers': offers, 'errors': errors, 'rule_changes': rules,
            'shown': False, 'dismissed': False, 'undone_at': None}


def run_if_due(backup, pre_upgrade=None, helpers=None):
    """At boot, after the migration and its backup. `backup(stem)` writes a backup and returns its name;
    `pre_upgrade` is this boot's before-upgrade record, if one was written. Returns the summary, or None."""
    _HELPERS.update(helpers or {}, backup=backup)
    with db_session() as session:
        row = _setting(session, SETTING_APPLIED)
        if row and row.value == CORRECTIONS_VERSION:
            return None
        if not _has_records(session):
            # Nothing an earlier version could have written: a fresh install starts corrected.
            _put_setting(session, SETTING_APPLIED, CORRECTIONS_VERSION)
            _put_setting(session, SETTING_SUMMARY, json.dumps({'version': CORRECTIONS_VERSION, 'fresh': True,
                                                              'before': datetime.now().isoformat(timespec='seconds'),
                                                              'changes': 0, 'figures': 0, 'groups': [], 'shown': True,
                                                              'dismissed': True}))
            session.commit()
            return None
    name = (pre_upgrade or {}).get('name') if pre_upgrade and not pre_upgrade.get('error') else None
    if not name:
        try:
            name = backup(f"groundwork_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}_before_corrections")
        except Exception as e:                                     # noqa: BLE001 - no backup, no corrections
            logger.error('upgrade corrections not run: the backup before them failed (%s); tried again next start', e)
            return None
    with db_session() as session:
        try:
            summary = run(session, helpers or {}, apply=True)
            summary['backup'] = name
            _put_setting(session, SETTING_SUMMARY, json.dumps(summary, default=str))
            _put_setting(session, SETTING_APPLIED, CORRECTIONS_VERSION)
            session.commit()
            logger.info('upgrade corrections: %s changes', summary['changes'])
            return summary
        except Exception:                                          # noqa: BLE001 - never stops the app opening
            session.rollback()
            logger.exception('upgrade corrections failed; nothing was changed, tried again next start')
            return None


def undo_all(session):
    """Every bug_correction put back, newest first, from the log alone. A value changed since (by the person or by
    anything else) is left as it is and named. Recorded as one 'bug_correction_undone' entry."""
    summary = _setting_json(session, SETTING_SUMMARY, {}) or {}
    if summary.get('undone_at'):
        return {'undone': 0, 'kept': [], 'already': True}
    undone, kept = [], []
    for e in session.query(HistorianEntry).filter(HistorianEntry.event_category == CATEGORY) \
            .order_by(HistorianEntry.id.desc()).all():
        try:
            c = json.loads(e.context_json or '{}')
        except (TypeError, ValueError):
            continue
        model = _model(c.get('table'))
        row = session.get(model, c.get('row_id')) if model and c.get('reversible', True) else None
        if row is None or not _same(getattr(row, c['field'], None), c.get('new')):
            kept.append({'entry': e.id, 'table': c.get('table'), 'row_id': c.get('row_id'), 'field': c.get('field')})
            continue
        setattr(row, c['field'], c.get('old'))
        undone.append(e.id)
    session.flush()
    session.query(AppSetting).filter_by(key=SETTING_CONFIRM).delete()
    session.add(HistorianEntry(event_category=UNDONE, context_json=json.dumps(
        {'undone_entries': undone, 'kept': kept, 'at': datetime.now().isoformat(timespec='seconds')})))
    summary['undone_at'] = datetime.now().isoformat(timespec='seconds')
    summary['undone'] = len(undone)
    _put_setting(session, SETTING_SUMMARY, json.dumps(summary, default=str))
    return {'undone': len(undone), 'kept': kept}


# ── what the routes read and do (server.py's /api/upgrade-corrections) ─────────────────────────────────────────────

def summary(session):
    """What the one-time corrections changed, grouped; shown once on the page until dismissed."""
    s = _setting_json(session, SETTING_SUMMARY, {}) or {}
    s['confirm_debts'] = _setting_json(session, SETTING_CONFIRM, []) or []
    return s


def dismiss(session):
    """Shown and dismissed for good (the log and Undo stay in Settings)."""
    s = _setting_json(session, SETTING_SUMMARY, {}) or {}
    s.update(shown=True, dismissed=True)
    _put_setting(session, SETTING_SUMMARY, json.dumps(s, default=str))
    return s


def confirm_debt(session, debt_id):
    """The person checked this debt's balance: it is not asked again."""
    rest = [d for d in (_setting_json(session, SETTING_CONFIRM, []) or []) if d.get('debt_id') != debt_id]
    _put_setting(session, SETTING_CONFIRM, json.dumps(rest))
    return {'confirm_debts': rest}


def log_rows(session):
    """Every correction, as logged: what, the row, old and new, and why - and any undo."""
    rows = []
    for e in session.query(HistorianEntry).filter(HistorianEntry.event_category.in_([CATEGORY, UNDONE])) \
            .order_by(HistorianEntry.id).all():
        try:
            c = json.loads(e.context_json or '{}')
        except (TypeError, ValueError):
            c = {}
        rows.append({'id': e.id, 'category': e.event_category,
                     'at': e.created_at.isoformat(timespec='seconds') if e.created_at else None, **c})
    return rows


def rebook_presplit_sells(session, presplit):
    """Y3 on the person's yes (the caller has written a backup first): every sale 2.0.1 measured in pre-split shares
    re-booked through today's sell logic (date, price and shares kept). One bug_correction entry per sale (old and new
    shares / basis / gain); Undo all names these as kept, since a re-booked sale is changed by deleting and re-entering it."""
    rows = presplit(session, apply=True) or []
    for r in rows:
        session.add(HistorianEntry(event_category=CATEGORY, context_json=json.dumps({
            'step': 'presplit_sells', 'group': 'presplit_sells', 'table': 'investment_transactions',
            'row_id': r.get('txn_id'), 'field': 'sale_rebooked', 'old': r.get('old'), 'new': r.get('new'),
            'reason': f"{r.get('ticker')} sale of {r.get('date')} re-booked with the split (QA 2026-11-13 Y3), on your yes",
            'reversible': False}, default=str)))
    s = _setting_json(session, SETTING_SUMMARY, {}) or {}
    s['offers'] = [o for o in (s.get('offers') or []) if o.get('key') != 'recompute_presplit_sells']
    s['presplit_done'] = len(rows)
    _put_setting(session, SETTING_SUMMARY, json.dumps(s, default=str))
    return {'rebooked': len(rows)}
