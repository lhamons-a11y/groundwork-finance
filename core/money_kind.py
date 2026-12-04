"""Item 111 (gw 2.0/TRANSFERS.md; Rob 2026-10-26: "build item 111" - X1-X10 as recommended, X3 (a), X6 (a)): money
moving between the person's own accounts. Every row gets ONE kind, worked out here and read everywhere (X1):

    spending       a purchase or bill
    income         money in from outside
    own_move       between the person's own accounts
    debt_payment   paying a card or loan
    interest_fees  the cost of debt
    refund         money back on a purchase
    cash_out       cash taken out
    unknown        can't be told
    pending        the bank's file said it hasn't posted yet - counted nowhere until it does (item 119 slice 2 B1,
                   Rob 2026-11-18: the same rule as balances, R2)

    X2  a move is a pair: money leaving one account and the same amount arriving in another within three days. The
        leaving side of a card or loan payment is `debt_payment` (X4), its arriving side (the card's *payment thank
        you*) `own_move`; any other pair is `own_move` on both sides. Only one side in Groundwork: a payment linked to
        a debt on record is `debt_payment`; anything else stays as filed.
    X3  each pair is the person's to confirm once; until then it is counted as a move and marked found, not yet
        confirmed (a). A yes can stand for that pair of accounts and that payee; a no ends the pair. Appended, never
        written over, each withdrawable (item 107's D8 pattern).
    X4  paying a card or loan is never spending; the purchases were. Interest and fees are the cost of debt.
    X5  a refund nets against the category of the purchase it reverses (the same payee's), else the one it was filed in
        when that is a spending category, else Other (X13 (a)). The purchase came before the refund (X12).
    X6  cash taken out is said as cash; what it was spent on isn't on record (a).
    X7  Venmo, Zelle, Cash App and PayPal are spending (or income) unless they pair with one of the person's accounts.
    X8  the kind sits beside the category and never overwrites it: nothing here writes a row.

Null model (X10 stage 2): a pair needs evidence beyond the amount - a side filed as a move or payment, or the bank's
own words for one - and its arriving side filed as a move or payment (or not filed), so a purchase and an unrelated
deposit, paycheck or store credit of the same amount never pair, and a household with no moves reads as before.

Reopened 2026-11-01 (TRANSFERS.md section 9, Rob: "As recommended"):
    X11 the bank's payment words count on the arriving side only (a card's *payment thank you*), never on the
        leaving side - a bill says "payment" too. A leaving side filed as spending pairs only when it reached a card
        or loan, and then still needs a sign on the arriving side.
    X16 a $0 row never pairs.
    X17 when another row could also have been the arriving side, the question names it.

Derived on every read. Only what the person said is stored.
"""
import re
from datetime import datetime, timedelta

KINDS = ('spending', 'income', 'own_move', 'debt_payment', 'interest_fees', 'refund', 'cash_out', 'unknown', 'pending')
NOT_SPENDING = frozenset(KINDS) - {'spending'}
PAIR_DAYS = 3
REFUND_DAYS = 365                                  # item 119 slice 2 R5 (a)
ARRIVING = (None, 'own_move', 'debt_payment', 'cash_out')     # how the arriving side of a move may be filed
SETTING = 'own_moves_said_json'
ANSWERS = ('yes', 'always', 'no')              # X3: this pair; this pair of accounts and payee from now on; not a move
DEBT_ACCOUNTS = {'credit', 'credit_card', 'loan', 'mortgage', 'line_of_credit', 'heloc', 'auto_loan', 'student_loan'}
INVEST_ACCOUNTS = {'investment', 'retirement', 'ira', '401k', 'brokerage'}

# ── What a category's own name says (the one word list; X1 replaces the nine) ─────────────────────────────────────
DEBT_NAMES = {'debt', 'debt payment', 'debt payments', 'credit card payment', 'loan payment', 'payment'}
_WORDS = (('income', {'income', 'paycheck', 'salary'}),
          ('refund', {'refund', 'refunds'}),
          ('cash_out', {'atm', 'cash'}),
          ('interest_fees', {'interest', 'fees', 'fee'}),
          ('own_move', {'transfer', 'transfers', 'savings', 'investment', 'investments'}))

# ── What the bank's own words say ───────────────────────────────────────────────────────────────────────────────
REFUND_RX = re.compile(r'\brefund\b|\breversal\b|\bchargeback\b|\bcredit memo\b|\breturn.{0,10}(credit|merch)|\bmerchandise return\b', re.I)
ATM_RX = re.compile(r'\batm\b|\bcash withdrawal\b|\beft withdrawal\b', re.I)
PERSON_APP_RX = re.compile(r'\bvenmo\b|\bcash app\b|\bzelle\b|\bpaypal\b', re.I)
MOVE_RX = re.compile(r'\btransfer\b|\bxfer\b|\btrnsfr\b|\bsavings\b', re.I)
PAYMENT_RX = re.compile(r'\b(payment|pmt|pymt|autopay|auto pay|epay|e-payment)\b|\bthank you\b', re.I)
# Recommendation 2 (2026-11-12): the bank's words for money taken out of an IRA / 401(k) - the importer's
# Retirement Income words for it (bank_importer.py), and how find_pairs knows the arriving side of an IRA tracked here
RETIRE_OUT = r'\b(ira|401\s*\(?k\)?|403\s*\(?b\)?) dist(r|rib|ribution)?\b|\brmd\b|\brequired minimum distribution\b'
RETIRE_OUT_RX = re.compile(RETIRE_OUT, re.I)
# QA 2026-11-11 A2: money the bank or the government pays the person - never money back on a purchase
EARNED_RX = re.compile(r'\binterest (paid|earned|deposit|payment|credit)\b|\bint(erest)? (pd|paid|earned)\b|\bdividends?\b|'
                       r'\birs\s*treas\s*310\b|\btax ref(und)?\b|'
                       # QA 2026-11-12: Social Security, a pension, an annuity - a retiree's income read as refunds
                       r'\b(uber|lyft|doordash|grubhub|instacart|shipt|spark driver|amazon flex)\b.{0,30}\b(edi|pymnts?|payouts?|earnings|dasher|driver|deposit|instant pay)\b|'     # a gig platform's payout
                       r'\bssa\s*treas\s*310\b|soc(ial)?\s*sec\b|\bpension\b|\bannuity\b|\bret(irement)?\s*sys(tem)?\b|'
                       # recommendations 1 and 2 (2026-11-12): a reinvested dividend; money taken out of an IRA, an RMD
                       r'\bdiv reinvest\b|' + RETIRE_OUT, re.I)
INTEREST_RX = re.compile(r'\bpast due fee\b|\binterest charge\b|\binterest charged\b|\bfinance charge\b|\bperiodic rate\b|\bpurchase interest\b|\bint chg\b|\bfinance chg\b|\blate fee\b|\bannual fee\b', re.I)


def filed_kind(name, ctype='', parent_name='', parent_type='', income=False):
    """The kind a category's filing implies, from its name, its type and its parent's. None for no category."""
    if not name:
        return None
    low, plow = (name or '').strip().lower(), (parent_name or '').strip().lower()
    if (ctype or '') == 'transfer' or (parent_type or '') == 'transfer' or 'transfer' in (low, plow):
        return 'own_move'
    if income or (ctype or '') == 'income' or (parent_type or '') == 'income':
        return 'income'
    if low in DEBT_NAMES or plow in DEBT_NAMES:
        return 'debt_payment'
    words = set(low.replace('/', ' ').replace('&', ' ').split())
    pwords = set(plow.replace('/', ' ').replace('&', ' ').split())
    for kind, ws in _WORDS:
        if words & ws:
            # item 119 slice 2 (2026-11-18): "HOA Fees" under Home is a housing bill, not the cost of debt - a word in
            # a leaf's name doesn't make it interest and fees when its parent is a spending category
            if kind == 'interest_fees' and plow and not (pwords & ws):
                return 'spending'
            return kind
    return 'spending'


def not_spending_category(name):
    """A category, by name alone, whose rows are never a price, a lever, an everyday charge or a lesson."""
    k = filed_kind(name)
    return bool(k) and k != 'spending'


def category_kinds(cats, income_ids=()):
    """{category id: filed kind}. `cats` {id: Category-like (name, type, parent_id)}."""
    out = {}
    for cid, c in cats.items():
        p = cats.get(c.parent_id) if c.parent_id else None
        out[cid] = filed_kind(c.name, c.type, p.name if p else '', p.type if p else '', cid in income_ids)
    return out


def category_ids(cats, kinds, income_ids=()):
    """The ids of the categories whose filing is one of `kinds` (e.g. {'own_move'} for the Transfer categories)."""
    return {cid for cid, k in category_kinds(cats, income_ids).items() if k in kinds}


# ── X2: pairs ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _text(t):
    return f'{t.description or ""} {t.merchant or ""}'


def payee_key(t):
    """The payee in letters only - a transfer's confirmation number changes every month, its payee doesn't."""
    return ''.join(ch for ch in (t.merchant or t.description or '').lower() if ch.isalpha())


def pair_key(out_row, in_row):
    return f'{out_row.id}>{in_row.id}'


def standing_key(out_row, in_row):
    return f'{out_row.account_id}>{in_row.account_id}|{payee_key(out_row)}'


def _evidence(d, c, ck, acct_type):
    # X11: a bill filed as spending and an unrelated deposit of the same amount are not a move - filed as spending,
    # the leaving side pairs only when it reached a card or loan
    if ck.get(d.category_id) == 'spending' and acct_type.get(c.account_id) not in DEBT_ACCOUNTS:
        return False
    if {ck.get(d.category_id), ck.get(c.category_id)} & {'own_move', 'debt_payment'}:
        return True
    if any(MOVE_RX.search(_text(t)) for t in (d, c)):
        return True
    return bool(PAYMENT_RX.search(_text(c)))                  # X11: "payment" on the arriving side only


def _amount(t):
    return round(abs(float(t.amount or 0)), 2)


def find_pairs(rows, ck, acct_type, said=(), others=None):
    """[(out_row, in_row)]: each debit paired with at most one credit of the same amount on another account within
    PAIR_DAYS, nearest date first. A pair the person said is not a move is skipped (X3). `others`, when given, gets
    {debit id: [the other credits that could have been its arriving side]} (X17)."""
    rejected = rejected_pairs(said)
    credits = {}
    for t in rows:
        # the arriving side is filed as a move or a payment, or not filed at all: money filed as income, as a refund
        # or under a spending category is something else that happens to match (the null model's store credit)
        # QA 2026-11-12: or a card / loan's own payment line ("AUTOPAY PAYMENT RECEIVED"), however it was filed - the
        # same rule classify() uses for that line. Filed Other, it was never a candidate, so the checking side's
        # "CITI AUTOPAY PAYMENT" counted as spending and every purchase on the card counted twice ($56,833 in 5 years)
        card_payment = acct_type.get(t.account_id) in DEBT_ACCOUNTS and PAYMENT_RX.search(_text(t))
        # Recommendation 2 (2026-11-12): or an IRA withdrawal filed Retirement Income - it pairs only with a debit on
        # an investment account (_retirement_out), so a paycheck of the same amount never does
        ira_out = ck.get(t.category_id) == 'income' and RETIRE_OUT_RX.search(_text(t))
        if t.type == 'credit' and t.account_id and t.date and (ck.get(t.category_id) in ARRIVING or card_payment or ira_out) \
                and not REFUND_RX.search(_text(t)) and _amount(t) > 0:       # X16
            credits.setdefault(_amount(t), []).append(t)
    used, out = set(), []
    for d in sorted((t for t in rows if t.type == 'debit' and t.account_id and t.date), key=lambda t: (t.date, t.id)):
        # an investment account's own payout line may carry the same words and be filed Retirement Income too
        if (ck.get(d.category_id) == 'income' and acct_type.get(d.account_id) not in INVEST_ACCOUNTS) \
                or REFUND_RX.search(_text(d)) or _amount(d) == 0:
            continue
        fits = [c for c in credits.get(_amount(d), [])
                if c.id not in used and c.account_id != d.account_id and abs((c.date - d.date).days) <= PAIR_DAYS
                and pair_key(d, c) not in rejected
                and (_retirement_out(d, c, acct_type) if ck.get(c.category_id) == 'income' else _evidence(d, c, ck, acct_type))]
        if not fits:
            continue
        best = min(fits, key=lambda c: (abs((c.date - d.date).days), c.id))
        used.add(best.id)
        out.append((d, best))
        if others is not None and len(fits) > 1:
            others[d.id] = [c for c in fits if c is not best]
    return out


# ── X3: what the person said ──────────────────────────────────────────────────────────────────────────────────────
def _live(said):
    withdrawn = {s.get('withdraws') for s in said if s.get('answer') == 'withdrawn'}
    return [s for s in said if s.get('answer') in ANSWERS and s.get('n') not in withdrawn]


def rejected_pairs(said):
    return {s['key'] for s in _live(said) if s['answer'] == 'no'}


def answer_for(said, out_row, in_row):
    """'yes' / 'always' (confirmed), or None (found, not yet confirmed)."""
    pk, sk = pair_key(out_row, in_row), standing_key(out_row, in_row)
    for s in reversed(_live(said)):
        if s['answer'] in ('yes', 'no') and s.get('key') == pk:
            return s['answer']
        if s['answer'] == 'always' and s.get('standing') == sk:
            return 'always'
    return None


def append(said, out_row, in_row, answer, accounts=None, at=None):
    if answer not in ANSWERS:
        raise ValueError(answer)
    accounts = accounts or {}
    entry = {'n': len(said), 'key': pair_key(out_row, in_row), 'answer': answer,
             'from': accounts.get(out_row.account_id, ''), 'to': accounts.get(in_row.account_id, ''),
             'payee': (out_row.merchant or out_row.description or '').strip()[:80],
             'amount': round(abs(float(out_row.amount or 0)), 2), 'at': at or datetime.now().isoformat(timespec='seconds')}
    if answer == 'always':
        entry['standing'] = standing_key(out_row, in_row)
    return list(said) + [entry]


def withdraw(said, n, at=None):
    if not any(s.get('n') == n and s.get('answer') in ANSWERS for s in said):
        return None
    return list(said) + [{'n': len(said), 'answer': 'withdrawn', 'withdraws': n,
                          'at': at or datetime.now().isoformat(timespec='seconds')}]


def standing(said):
    """Settings: the standing statements that still hold, newest first."""
    return [s for s in reversed(_live(said)) if s['answer'] == 'always']


# ── X1: one kind per row ──────────────────────────────────────────────────────────────────────────────────────────
def _norm(s):
    return ''.join(ch for ch in (s or '').lower() if ch.isalnum())


def _retirement_out(d, c, acct_type):
    # Recommendation 2 (2026-11-12): an IRA the person tracks here paying out to their bank is money moving between
    # their own accounts - the IRA's balance already counts in net worth, so the withdrawal counted as income on the
    # bank side and spending on the IRA's. Untracked, the withdrawal stays income.
    return (acct_type.get(d.account_id) in INVEST_ACCOUNTS and acct_type.get(c.account_id) not in INVEST_ACCOUNTS
            and bool(RETIRE_OUT_RX.search(_text(c))))


def classify(rows, cats, acct_type, linked=(), said=(), income_ids=(), debt_names=(), filed_by_person=()):
    """{row id: {'kind', 'category' (the category it counts in), 'pair' (the other row's id), 'confirmed'}}.
    `rows` Transaction-like; `cats` {id: Category-like}; `acct_type` {account id: type}; `linked` the ids attached to
    a debt on record (CheckingTransactionLink, a Debt Payoff entry); `debt_names` the debts' names - a payment from a
    bank account, in the bank's words for a payment, to a payee naming one is paying it (panel I-04). `filed_by_person`
    the ids whose category the person changed themselves (TransactionCorrection) - their word that a deposit filed in
    spending is money back (QA 2026-11-13 X2)."""
    filed_by_person = set(filed_by_person)
    debt_names = [n for n in (_norm(x) for x in debt_names) if len(n) >= 4]
    ck = category_kinds(cats, income_ids)
    name = {cid: c.name for cid, c in cats.items()}
    linked = set(linked)
    out, others = {}, {}
    # item 119 slice 2 B1 (Rob 2026-11-18): a pending line is counted nowhere and pairs with nothing until it posts
    for t in rows:
        if getattr(t, 'pending', False):
            out[t.id] = {'kind': 'pending', 'category': name.get(t.category_id), 'pair': None, 'confirmed': None}
    rows = [t for t in rows if t.id not in out]
    for d, c in find_pairs(rows, ck, acct_type, said, others):
        ans = answer_for(said, d, c)
        conf = ans in ('yes', 'always')
        out_kind = 'debt_payment' if acct_type.get(c.account_id) in DEBT_ACCOUNTS else 'own_move'
        out[d.id] = {'kind': out_kind, 'category': name.get(d.category_id), 'pair': c.id, 'confirmed': conf}
        out[c.id] = {'kind': 'own_move', 'category': name.get(c.category_id), 'pair': d.id, 'confirmed': conf}
        if d.id in others:
            out[d.id]['others'] = [x.id for x in others[d.id]]                   # X17
    # X5 / X12: the category a refund nets against - the same payee's latest purchase on or before the refund
    bought, spent_at = {}, {}
    for t in sorted(rows, key=lambda t: (t.date or datetime.min.date(), t.id)):
        if t.type == 'debit' and ck.get(t.category_id) == 'spending':
            bought.setdefault(payee_key(t), []).append((t.date or datetime.min.date(), name.get(t.category_id)))
            if t.id not in out:                                     # a move or payment isn't a purchase
                spent_at.setdefault(payee_key(t), []).append((t.date or datetime.min.date(), _amount(t)))
    given = {}                                                      # money back already counted, by payee

    def room(t):
        # item 119 slice 2 R5 (a), Rob 2026-11-18: money back is at most what was bought from the payee in the 365
        # days before, less money back already counted - a $30 purchase doesn't make a $3,000 deposit a refund
        when, p = t.date or datetime.max.date(), payee_key(t)
        lo = when - timedelta(days=REFUND_DAYS)
        return round(sum(a for d, a in spent_at.get(p, []) if lo <= d <= when)
                     - sum(a for d, a in given.get(p, []) if lo <= d <= when), 2)

    def bought_before(t):
        when = t.date or datetime.max.date()
        before = [cat for d, cat in bought.get(payee_key(t), []) if d <= when]
        return before[-1] if before else None
    for t in sorted(rows, key=lambda t: (t.date or datetime.min.date(), t.id)):
        if t.id in out:
            continue
        f, text = ck.get(t.category_id), _text(t)
        if t.type == 'debit':
            if t.id in linked or (debt_names and acct_type.get(t.account_id) not in DEBT_ACCOUNTS
                                  and PAYMENT_RX.search(text) and any(n in _norm(t.merchant or t.description) for n in debt_names)):
                k = 'debt_payment'
            elif f == 'cash_out' or ATM_RX.search(text):
                k = 'cash_out'
            elif f in ('debt_payment', 'interest_fees'):
                k = f
            elif INTEREST_RX.search(text) and f in (None, 'own_move'):
                k = 'interest_fees'
            elif PERSON_APP_RX.search(text):
                k = 'spending'                                       # X7: paying a friend is spending
            elif f == 'own_move' or (f == 'income' and acct_type.get(t.account_id) in INVEST_ACCOUNTS):
                k = 'own_move'                                       # X2: one side only, as filed; rec 2: an IRA's payout
            else:
                k = 'spending'
            out[t.id] = {'kind': k, 'category': name.get(t.category_id), 'pair': None, 'confirmed': None}
        elif t.type == 'credit':
            cat = name.get(t.category_id)
            if acct_type.get(t.account_id) in DEBT_ACCOUNTS and (f == 'income' or EARNED_RX.search(text)):
                # QA 2026-11-13 X1: a car loan's "INTEREST PAYMENT" (filed Interest & Dividends) counted +$98.82 as
                # income. Nothing on a card or loan pays the person - it is the debt's own line for a payment.
                k = 'debt_payment'
            elif f == 'income':
                k = 'income'
            elif EARNED_RX.search(text) and not INTEREST_RX.search(text):
                k = 'income'                                         # QA 2026-11-11 A2: interest, dividends, a tax refund
            elif f == 'refund' or REFUND_RX.search(text):
                k = 'refund'
            elif PERSON_APP_RX.search(text):
                k = 'income'                                         # X7: money from a friend
            elif f in ('own_move', 'cash_out'):
                k = 'own_move'
            elif f == 'debt_payment':
                k = 'debt_payment'                                   # a card's payment thank you, the other side not here
            elif acct_type.get(t.account_id) in DEBT_ACCOUNTS and PAYMENT_RX.search(text) and not bought_before(t):
                # QA 2026-11-11 A1: a card's "AUTOMATIC PAYMENT - THANK YOU" filed Other was counted as a refund,
                # taking the month's card payments off spending. On a card or loan, the bank's words for a payment
                # from a payee the person never bought from is the payment, however it was filed; money back from a
                # merchant bought from stays a refund (X5)
                k = 'debt_payment'
            elif f == 'interest_fees' or (f == 'spending' and ((bought_before(t) and _amount(t) <= room(t) + 0.005)
                                                                 or (t.id in filed_by_person and cat != 'Other'))):
                # money back, filed where it was spent. QA 2026-11-13 X2: a spending category alone is not evidence -
                # the importer filed a contractor's "RIVERBEND DENTAL ACH PMT" under Dental and ~$30k a year of client
                # payments came off spending. Money back is from a payee bought from, or the person's own filing.
                k = 'refund'
            elif f in ('spending', 'interest_fees'):
                # QA 2026-11-12: money arriving in the catch-all Other from a payee never bought from is not money
                # back - a contractor's client payments, a paycheck the importer didn't know ("DIR DEP"), an
                # employer's HSA contribution were read as refunds: income $0 and spending below zero. It is a
                # deposit nobody has said what it is yet. QA 2026-11-13 X2: the same in any spending leaf.
                k = 'unknown'
            else:
                k = 'unknown'
            if k == 'refund':                                        # X5
                cat = bought_before(t) or (cat if f == 'spending' else None) or 'Other'
                given.setdefault(payee_key(t), []).append((t.date or datetime.min.date(), _amount(t)))
            out[t.id] = {'kind': k, 'category': cat, 'pair': None, 'confirmed': None}
        else:
            out[t.id] = {'kind': 'unknown', 'category': name.get(t.category_id), 'pair': None, 'confirmed': None}
    return out


def _said(session):
    import json
    from core.database import AppSetting
    row = session.query(AppSetting).filter_by(key=SETTING).first()
    try:
        v = json.loads(row.value) if row and row.value else []
    except (TypeError, ValueError):
        v = []
    return v if isinstance(v, list) else []


def kinds(session, rows=None):
    """Every row's kind, from the record. `rows` defaults to every transaction (pairing needs both sides)."""
    from core.database import (Account, Category, CheckingTransactionLink, DebtAccount, DebtLedgerEntry, Transaction,
                               TransactionCorrection)
    from core.income_def import income_category_ids
    cats = {c.id: c for c in session.query(Category).all()}
    acct_type = {a.id: (a.type or '').lower() for a in session.query(Account).all()}
    linked = {r[0] for r in session.query(CheckingTransactionLink.checking_transaction_id).all()} | \
             {r[0] for r in session.query(DebtLedgerEntry.linked_checking_transaction_id).all() if r[0]}
    names = [d.name for d in session.query(DebtAccount).filter_by(is_active=True).all()]
    rows = session.query(Transaction).all() if rows is None else rows
    # QA 2026-11-13 X2: the person's own filing - any category change kept beside the line, except X6's refile
    # (bank_importer.REFILE_VIA), which moves lines to where today's rules put them: the rules' word, not the person's
    mine = {r[0] for r in session.query(TransactionCorrection.transaction_id).filter(
        TransactionCorrection.field == 'category', TransactionCorrection.via != 'refile_untouched_other').distinct().all()}
    out = classify(rows, cats, acct_type, linked, _said(session), income_category_ids(session), names, mine)
    # Item 7 (BUILD_RECS 2026-11-12, G5): a deposit the person said paid them back for a shared bill (a roommate's
    # Zelle for rent) is money back on that bill - X5's refund, netted in the bill's category - never income, even
    # though X7 reads Zelle or Venmo money in as income. Only the person's word does this (core/reimburse.py).
    from core.reimburse import shared_paid_back
    for tid, bill in shared_paid_back(session).items():
        k = out.get(tid)
        if k and not k.get('pair'):
            out[tid] = {**k, 'kind': 'refund', 'category': bill, 'shared_bill': True}
    # Rob 2026-11-18: a deposit the rules couldn't place, answered by the person in Needs attention (core/deposits.py)
    from core import deposits
    entries = deposits.said(session)
    if entries:
        out = deposits.apply(out, rows, cats, category_kinds(cats, income_category_ids(session)), entries, session)
    return out


def spending_of(rows, k):
    """(spent, moved): spending less refunds, and every other debit - one total for every reader."""
    spent = moved = 0.0
    for t in rows:
        kd = (k.get(t.id) or {}).get('kind')
        amt = abs(float(t.amount or 0))
        if kd == 'spending':
            spent += amt
        elif kd == 'refund':
            spent -= amt
        elif t.type == 'debit' and kd != 'pending':
            moved += amt
    return round(spent, 2), round(moved, 2)


# ── X3: the question, asked once per pair ─────────────────────────────────────────────────────────────────────────
LABEL = 'Money between your accounts'
SOURCE = ('From your Ledger: the same amount left one of your accounts and reached another within three days. '
          'Until you answer, Groundwork counts it as a move, not as spending.')
ESTABLISHES = ('That the same amount left one of your accounts and reached another of your accounts within three days, '
               'with a sign it was a move: it was filed as a transfer or payment, the bank called it a transfer, or the '
               'arriving side was called a payment.')
CANNOT = ('Whether it really was one move - two unrelated amounts can match. A move to an account that is not in '
          'Groundwork has only one side here, and is counted as you filed it.')


def _day(d):
    return f'{d.strftime("%b")} {d.day}'


def sentence(out_row, in_row, accounts, others=()):
    amt = f'${abs(float(out_row.amount or 0)):,.2f}'
    also = ''.join(f' {amt} also reached {accounts.get(o.account_id, "another account")} on {_day(o.date)}.'
                   for o in others)                                              # X17: the other side it could be
    return (f'{amt} left {accounts.get(out_row.account_id, "one account")} on {_day(out_row.date)} and {amt} reached '
            f'{accounts.get(in_row.account_id, "another")} on {_day(in_row.date)}.{also} '
            'Is this money moving between your accounts?')


def asking(session):
    """X3: every found pair the person hasn't answered, newest first, as Needs attention's items."""
    from core.database import Account, Transaction
    k = kinds(session)
    said = _said(session)
    accounts = {a.id: a.name for a in session.query(Account).all()}
    ids = {i for i, v in k.items() if v['pair'] and not v['confirmed']}
    ids |= {o for i in ids for o in (k[i].get('others') or [])}
    rows = {t.id: t for t in session.query(Transaction).filter(Transaction.id.in_(ids)).all()} if ids else {}
    out = []
    for i in ids:
        t = rows.get(i)
        if t is None or t.type != 'debit' or k[i]['pair'] not in rows:
            continue
        c = rows[k[i]['pair']]
        if answer_for(said, t, c):
            continue
        out.append({'kind': 'own_move', 'subject': pair_key(t, c), 'pair': pair_key(t, c),
                    'title': (t.merchant or t.description or '').strip()[:60] or 'A move', 'date': t.date.isoformat(),
                    'amount': round(abs(float(t.amount or 0)), 2),
                    'sentence': sentence(t, c, accounts, [rows[o] for o in k[i].get('others') or [] if o in rows]),
                    'label': LABEL, 'source': SOURCE, 'fact': pair_key(t, c)})
    return sorted(out, key=lambda x: (x['date'], x['pair']), reverse=True)


def rows_of(session, pk):
    """The two rows of a pair key, while they still pair - else None."""
    from core.database import Transaction
    try:
        a, b = (int(x) for x in str(pk).split('>'))
    except ValueError:
        return None
    k = kinds(session)
    if (k.get(a) or {}).get('pair') != b:
        return None
    return session.get(Transaction, a), session.get(Transaction, b)


def money_out(t, k):
    """X19: a debit that left the household - spending, interest, cash, a payment to a debt whose purchases aren't on
    record. A move between the person's own accounts is not, and neither is a payment to a card that is in Groundwork:
    the card's purchases are already counted (the double count X4 ended)."""
    v = k.get(t.id) or {}
    if t.type != 'debit' or v.get('kind') in ('own_move', 'pending'):
        return False
    return not (v.get('kind') == 'debt_payment' and v.get('pair'))


def filed_income_pairs(rows, ck, acct_type, said=()):
    """X20: deposits filed as income that would pair as a move if they weren't - [(out_row, in_row)]. The Ledger
    never counts them as a move (a paycheck isn't one); Ask why's own-transfers check asks, by the same rule."""
    inc = {cid for cid, kd in ck.items() if kd == 'income'}
    as_unfiled = {cid: (None if cid in inc else kd) for cid, kd in ck.items()}
    paired = {c.id for _, c in find_pairs(rows, ck, acct_type, said)}       # rec 2: an IRA's payout already pairs as filed
    return [(d, c) for d, c in find_pairs(rows, as_unfiled, acct_type, said) if c.category_id in inc and c.id not in paired]


def moved_by(rows, k):
    """Every debit that is not spending, by kind - so a sentence names each for what it is, never all as a move."""
    out = {}
    for t in rows:
        kd = (k.get(t.id) or {}).get('kind')
        if t.type == 'debit' and kd and kd not in ('spending', 'pending'):
            out[kd] = round(out.get(kd, 0.0) + abs(float(t.amount or 0)), 2)
    return out
