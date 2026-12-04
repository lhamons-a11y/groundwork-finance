"""2.1.47's first-open notice (U3 a): which of THIS household's figures the item 119 rulings move, and why - only
what applies here (core/upgrade_corrections.rule_notes; nothing stored is changed, so there is nothing to undo).

    N1  a household with each case is told each one: a pending charge, a loan past its end date, a paid-off debt with
        its balance kept, a card in credit, a Cash account, a debt plan above the minimums
    N2  a household with none of them is told none of them (only that the Dashboard's net worth is the page's)
    N3  the notice shows them, and says "nothing you typed was changed" without claiming corrections it didn't make
"""
from datetime import date, datetime


def run(ctx):
    check = ctx.check
    import server
    from smoke_sections.s318_audit_debt import _db
    from core import upgrade_corrections as uc
    from core.database import Account, AppSetting, DebtAccount, Transaction
    helpers = {'anchor': server._resolve_bank_anchor, 'owed_view': server._owed_view, 'debt_in': server._debt_in,
               'debt_balance': server._debt_balance, 'debt_plan': server._debt_month_plan}

    s = _db()
    chk = Account(name='N Checking', type='checking', is_active=True)
    card = Account(name='N Store Card', type='credit_card', is_active=True)
    wallet = Account(name='N Wallet', type='cash', is_active=True)
    s.add_all([chk, card, wallet])
    s.flush()
    s.add_all([Transaction(account_id=chk.id, date=date(2026, 11, 2), type='debit', amount=12.5, description='PENDING',
                           pending=True),
               Transaction(account_id=card.id, date=date(2026, 10, 5), type='debit', amount=75, description='STORE',
                           running_balance=-75),
               Transaction(account_id=card.id, date=date(2026, 10, 20), type='credit', amount=100, description='RETURN',
                           running_balance=25)])
    s.add_all([DebtAccount(name='N Roof loan', current_balance=1240, minimum_payment=200, interest_rate=8,
                           debt_type='loan', end_date=date(2026, 10, 1), is_active=True),
               DebtAccount(name='N Old card', current_balance=900, minimum_payment=30, interest_rate=20,
                           debt_type='credit', is_active=True, paid_off_at=datetime(2026, 5, 1))])
    s.add(AppSetting(key='monthly_budget', value='900'))
    s.commit()
    keys = {n['key'] for n in uc.rule_notes(s, helpers)}
    roof = next((n['key'] for n in uc.rule_notes(s, helpers) if n['key'].startswith('past_end_')), None)
    want = {'pending', 'paid_off', 'cash_accounts', 'whats_left', 'one_sum'}
    check(f"s322 N1 a household with each case is told each one ({sorted(keys)})",
          want <= keys and roof is not None and any(k.startswith('credit_') for k in keys))
    s.close()

    s = _db()
    s.add(Account(name='N Plain checking', type='checking', is_active=True))
    s.commit()
    keys2 = {n['key'] for n in uc.rule_notes(s, helpers)}
    check(f's322 N2 a household with none of them is told none of them ({sorted(keys2)})', keys2 == {'one_sum'})
    s.close()

    js = ctx.app_src
    check('s322 N3 the notice shows them, and says nothing was typed over without claiming corrections it didn\'t make',
          'How some of your figures are worked out now:' in js and '(s.rule_changes || []).length' in js
          and 'This update changes how some figures are worked out. Nothing you typed was changed' in js
          and uc.CORRECTIONS_VERSION == '20261119-r4')
