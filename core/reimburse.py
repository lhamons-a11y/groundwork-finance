"""
Groundwork - purchases an employer pays back (gw 2.0/ASK_WHY.md C5, item 72 stage 4)
====================================================================================
Told, never guessed (AP4, TM5): only after the person says they buy things for work and get paid back can a
purchase be marked, and only the person marks one.

  - A marked purchase moves under "Paid back by work", a category inside Transfer - the rule every spending and
    income figure already follows (app.js _isSpend/_isEarn, the server's 'transfer' type) - so it is not spending.
  - A repayment deposit is matched by the person, in part or in full. A deposit that the matches use up entirely
    moves under the same category, so it is not income. A deposit that carries other money too (a reimbursement
    added to a paycheck) stays where it is - one transaction can't be split - and the match records the paid-back
    part against the purchase; this is said where it happens.
  - "It won't be paid back" puts the purchase, and every deposit moved for it, back where they were.
Every step is recorded in the Historian (AP10). Nothing is moved without the person's tap.
"""
from datetime import datetime, timedelta

CATEGORY = 'Paid back by work'
MATCH_WINDOW_DAYS = 180
CENT = 0.005


def category(session):
    """The "Paid back by work" category, inside Transfer (both made if missing)."""
    from core.database import Category
    from sqlalchemy import func
    transfer = session.query(Category).filter(func.lower(Category.name) == 'transfer').first()
    if not transfer:
        transfer = Category(name='Transfer', type='transfer', is_system=True)
        session.add(transfer)
        session.flush()
    c = session.query(Category).filter(func.lower(Category.name) == CATEGORY.lower()).first()
    if not c:
        c = Category(name=CATEGORY, type='transfer', parent_id=transfer.id, is_system=True)
        session.add(c)
        session.flush()
    return c


def _used(session, credit_id):
    from core.database import ReimbursementMatch
    from sqlalchemy import func
    return float(session.query(func.coalesce(func.sum(ReimbursementMatch.amount), 0.0))
                 .filter(ReimbursementMatch.credit_transaction_id == credit_id).scalar() or 0)


def paid_back(session, item):
    from core.database import ReimbursementMatch
    return round(sum(m.amount for m in session.query(ReimbursementMatch).filter_by(item_id=item.id)), 2)


def _note(session, event, **ctx):
    import json
    from core.database import HistorianEntry
    session.add(HistorianEntry(event_category=event, context_json=json.dumps(ctx, default=str)))


def mark(session, transaction_id, employer=''):
    from core.database import ReimbursableItem, Transaction
    t = session.get(Transaction, transaction_id)
    if not t or t.type != 'debit' or (t.amount or 0) <= 0:
        return None, 'Only a purchase (money out) can be marked.'
    if session.query(ReimbursableItem).filter_by(transaction_id=t.id).filter(ReimbursableItem.status != 'written_off').first():
        return None, 'That purchase is already marked.'
    cat = category(session)
    item = ReimbursableItem(transaction_id=t.id, employer=(employer or '').strip()[:120], amount=round(float(t.amount), 2),
                            original_category_id=t.category_id, status='waiting')
    t.category_id = cat.id
    session.add(item)
    session.flush()
    _note(session, 'reimbursement_marked', item=item.id, transaction=t.id, amount=item.amount,
          original_category=item.original_category_id)
    return item, None


def candidates(session, item):
    """Deposits that could be this purchase's repayment: on or after the purchase, within six months, with money not
    already matched. Ones whose payer names the employer come first. Nothing is matched here - the person taps."""
    from core.database import Transaction
    t = session.get(Transaction, item.transaction_id)
    if not t:
        return []
    rows = session.query(Transaction).filter(
        Transaction.type == 'credit', Transaction.date >= t.date - timedelta(days=3),
        Transaction.date <= t.date + timedelta(days=MATCH_WINDOW_DAYS)).all()
    left_on_item = round(item.amount - paid_back(session, item), 2)
    out = []
    emp = (item.employer or '').lower()
    shared = _shared_marked_ids(session)            # item 7 (G5): a roommate's payback for a bill is not work's money
    for c in rows:
        if c.id in shared:
            continue
        left = round(float(c.amount or 0) - _used(session, c.id), 2)
        if left <= CENT:
            continue
        name = (c.merchant or c.description or '')
        out.append({'id': c.id, 'date': c.date.isoformat(), 'amount': round(float(c.amount), 2), 'left': left,
                    'name': name[:80], 'would_apply': round(min(left, left_on_item), 2),
                    'carries_more': left - left_on_item > CENT, 'names_employer': bool(emp) and emp in name.lower()})
    out.sort(key=lambda x: (not x['names_employer'], abs(x['left'] - left_on_item), x['date']))
    return out[:8]


def match(session, item_id, credit_id):
    from core.database import ReimbursableItem, ReimbursementMatch, Transaction
    item = session.get(ReimbursableItem, item_id)
    c = session.get(Transaction, credit_id)
    if not item or item.status != 'waiting':
        return None, 'That purchase is not waiting to be paid back.'
    if not c or c.type != 'credit':
        return None, 'Only a deposit can be matched.'
    if c.id in _shared_marked_ids(session):
        return None, 'That deposit is marked as a payback for a shared bill - undo that first.'
    left_item = round(item.amount - paid_back(session, item), 2)
    left_credit = round(float(c.amount or 0) - _used(session, c.id), 2)
    amt = round(min(left_item, left_credit), 2)
    if amt <= CENT:
        return None, 'Nothing left to match.'
    m = ReimbursementMatch(item_id=item.id, credit_transaction_id=c.id, amount=amt, original_category_id=c.category_id)
    session.add(m)
    session.flush()
    moved = False
    if abs(float(c.amount or 0) - _used(session, c.id)) <= CENT:      # the deposit is used up: it was all repayment
        c.category_id = category(session).id
        moved = True
    if item.amount - paid_back(session, item) <= CENT:
        item.status, item.closed_at = 'paid', datetime.now()
    _note(session, 'reimbursement_matched', item=item.id, credit=c.id, amount=amt, deposit_moved=moved)
    return {'match': m.id, 'amount': amt, 'deposit_moved': moved, 'status': item.status}, None


def _restore_credit(session, m):
    from core.database import Transaction
    c = session.get(Transaction, m.credit_transaction_id)
    if c and c.category_id == category(session).id:
        c.category_id = m.original_category_id


def unmatch(session, match_id):
    from core.database import ReimbursableItem, ReimbursementMatch
    m = session.get(ReimbursementMatch, match_id)
    if not m:
        return None, 'Not a match Groundwork made.'
    item = session.get(ReimbursableItem, m.item_id)
    _restore_credit(session, m)
    session.delete(m)
    if item and item.status == 'paid':
        item.status, item.closed_at = 'waiting', None
    _note(session, 'reimbursement_unmatched', item=m.item_id, credit=m.credit_transaction_id, amount=m.amount)
    return {'ok': True}, None


def write_off(session, item_id):
    """It won't be paid back: the purchase, and any deposit moved for it, go back where they were."""
    from core.database import ReimbursableItem, ReimbursementMatch, Transaction
    item = session.get(ReimbursableItem, item_id)
    if not item or item.status == 'written_off':
        return None, 'Not a marked purchase.'
    t = session.get(Transaction, item.transaction_id)
    if t and t.category_id == category(session).id:
        t.category_id = item.original_category_id
    for m in session.query(ReimbursementMatch).filter_by(item_id=item.id).all():
        _restore_credit(session, m)
    item.status, item.closed_at = 'written_off', datetime.now()
    _note(session, 'reimbursement_written_off', item=item.id, transaction=item.transaction_id)
    return {'ok': True}, None


def unmark(session, item_id):
    """Not a work purchase after all (only before any repayment is matched): back to its category, record removed."""
    from core.database import ReimbursableItem, ReimbursementMatch, Transaction
    item = session.get(ReimbursableItem, item_id)
    if not item:
        return None, 'Not a marked purchase.'
    if session.query(ReimbursementMatch).filter_by(item_id=item.id).count():
        return None, 'A repayment is matched to it - undo that first, or say it won\'t be paid back.'
    t = session.get(Transaction, item.transaction_id)
    if t and t.category_id == category(session).id:
        t.category_id = item.original_category_id
    session.delete(item)
    _note(session, 'reimbursement_unmarked', transaction=item.transaction_id)
    return {'ok': True}, None


def state(session):
    from core.database import ReimbursableItem, ReimbursementMatch, Transaction
    items = []
    for it in session.query(ReimbursableItem).filter(ReimbursableItem.status != 'written_off') \
            .order_by(ReimbursableItem.marked_at.desc()).limit(50):
        t = session.get(Transaction, it.transaction_id)
        ms = [{'id': m.id, 'amount': m.amount, 'credit': m.credit_transaction_id,
               'date': (session.get(Transaction, m.credit_transaction_id).date.isoformat()
                        if session.get(Transaction, m.credit_transaction_id) else None)}
              for m in session.query(ReimbursementMatch).filter_by(item_id=it.id)]
        paid = round(sum(m['amount'] for m in ms), 2)
        items.append({'id': it.id, 'status': it.status, 'employer': it.employer, 'amount': it.amount,
                      'paid_back': paid, 'left': round(it.amount - paid, 2),
                      'date': t.date.isoformat() if t else None, 'name': (t.merchant or t.description or '')[:80] if t else '',
                      'matches': ms, 'candidates': candidates(session, it) if it.status == 'waiting' else []})
    return items


# ── Item 7 (BUILD_RECS 2026-11-12, G5): roommates and partners paying back a shared bill ────────────────────────────
# The same told-never-guessed rule as above (AP4, TM5), the other way round: the person paid the whole bill (rent,
# utilities) and someone sends their share back. Only the person says a deposit is "paid me back for <bill>":
#   - the deposit is filed in that bill's category, and core/money_kind.kinds reads it as money back on that bill
#     (kind 'refund', X5) - so it is not income, and in its month it nets against the bill's spending. Reports, the
#     Dashboard and the year-end packet already net a refund in its category; Budget actuals net these too.
#   - the payer is remembered (money_kind.payee_key - letters only, so a changing confirmation number doesn't
#     matter), and later deposits from them are OFFERED the same way; nothing is filed until the person taps.
#   - "Not a payback" puts the deposit back where it was; "not this one" stops that deposit being offered.
# Kept in one setting (the record of what the person said, like money_kind's own_moves_said_json), never guessed.
SHARED_SETTING = 'shared_bill_paybacks_json'
SHARED_OFFER_LIMIT = 20


def _shared_said(session):
    import json
    from core.database import AppSetting
    row = session.query(AppSetting).filter_by(key=SHARED_SETTING).first()
    try:
        v = json.loads(row.value) if row and row.value else {}
    except (TypeError, ValueError):
        v = {}
    v = v if isinstance(v, dict) else {}
    return {'marked': dict(v.get('marked') or {}), 'payers': dict(v.get('payers') or {}),
            'declined': list(v.get('declined') or [])}


def _shared_save(session, said):
    import json
    from core.database import AppSetting
    row = session.query(AppSetting).filter_by(key=SHARED_SETTING).first()
    if row:
        row.value = json.dumps(said)
    else:
        session.add(AppSetting(key=SHARED_SETTING, value=json.dumps(said)))
    session.flush()


def shared_paid_back(session):
    """{deposit id: the bill category's name} - every deposit the person said paid them back for a shared bill.
    Read by core/money_kind.kinds, so every figure nets it against that bill."""
    from core.database import AppSetting, Category
    if not session.query(AppSetting.id).filter_by(key=SHARED_SETTING).first():
        return {}
    said = _shared_said(session)
    if not said['marked']:
        return {}
    names = {c.id: c.name for c in session.query(Category).all()}
    return {int(k): names.get(v.get('category_id')) for k, v in said['marked'].items()
            if names.get(v.get('category_id'))}


def _bill_categories(session):
    """The categories a shared bill can be: spending ones, by money_kind's one word list (not income, a move...)."""
    from core.database import Category
    from core.income_def import income_category_ids
    from core.money_kind import category_kinds
    cats = {c.id: c for c in session.query(Category).all()}
    ck = category_kinds(cats, income_category_ids(session))
    return {cid: c for cid, c in cats.items() if ck.get(cid) == 'spending'}


def _shared_marked_ids(session):
    return {int(k) for k in _shared_said(session)['marked']}


def shared_mark(session, transaction_id, category_id):
    from core.database import Transaction
    from core.money_kind import payee_key
    t = session.get(Transaction, transaction_id)
    if not t or t.type != 'credit' or (t.amount or 0) <= 0:
        return None, 'Only a deposit (money in) can be a payback for a bill.'
    bills = _bill_categories(session)
    if category_id not in bills:
        return None, 'Choose the bill it paid you back for (a spending category).'
    said = _shared_said(session)
    if str(t.id) in said['marked']:
        return None, 'That deposit is already marked as a payback.'
    if _used(session, t.id) > CENT:
        return None, 'That deposit is matched as a repayment from work - undo that first.'
    payer = payee_key(t)
    said['marked'][str(t.id)] = {'category_id': category_id, 'original_category_id': t.category_id, 'payer': payer,
                                 'at': datetime.now().isoformat(timespec='seconds')}
    if payer:
        said['payers'][payer] = {'category_id': category_id, 'name': (t.merchant or t.description or '')[:80]}
    said['declined'] = [d for d in said['declined'] if d != t.id]
    t.category_id = category_id
    _shared_save(session, said)
    _note(session, 'shared_bill_payback_marked', transaction=t.id, amount=round(float(t.amount), 2),
          bill=bills[category_id].name, payer=payer)
    return {'transaction': t.id, 'bill': bills[category_id].name}, None


def shared_unmark(session, transaction_id):
    """Not a payback after all: the deposit goes back where it was (the payer stays remembered until forgotten)."""
    from core.database import Transaction
    said = _shared_said(session)
    rec = said['marked'].pop(str(transaction_id), None)
    if not rec:
        # QA 2026-11-13 Y7: a second "Not a payback" (a double click, or a second tab) finds it already put back - that
        # is what was asked, so it is a no-op, not an error. A deposit that does not exist still is one.
        if session.get(Transaction, transaction_id) is not None:
            return {'ok': True, 'already': True}, None
        return None, 'That deposit is not marked as a payback.'
    t = session.get(Transaction, transaction_id)
    if t and t.category_id == rec.get('category_id'):
        t.category_id = rec.get('original_category_id')
    if transaction_id not in said['declined']:
        said['declined'].append(transaction_id)              # and it isn't offered again
    _shared_save(session, said)
    _note(session, 'shared_bill_payback_unmarked', transaction=transaction_id)
    return {'ok': True}, None


def shared_mark_payer(session, payer):
    """QA 2026-11-13 Y7: "Yes to all from <payer>" - every deposit offered from this remembered payer, each marked as
    shared_mark would (same checks, same record), for the bill they are remembered for. Only what is offered: a
    deposit already marked, turned down, or matched as a work repayment is left alone."""
    said = _shared_said(session)
    p = said['payers'].get(payer or '')
    if not p:
        return None, 'Groundwork does not remember that payer.'
    ids = [o['id'] for o in _shared_offers(session, said, _bill_categories(session)) if o['payer'] == payer]
    done = []
    for tid in ids:
        res, problem = shared_mark(session, tid, p.get('category_id'))
        if problem:
            return None, problem
        done.append(res['transaction'])
    return {'marked': done, 'count': len(done)}, None


def shared_decline(session, transaction_id):
    """Not this one: a remembered payer's deposit that wasn't a payback is not offered again. Nothing is moved."""
    said = _shared_said(session)
    if transaction_id not in said['declined']:
        said['declined'].append(transaction_id)
    _shared_save(session, said)
    return {'ok': True}, None


def shared_forget(session, payer):
    """Stop offering this payer's deposits. Deposits already marked stay as they are."""
    said = _shared_said(session)
    if not said['payers'].pop(payer or '', None):
        return None, 'Groundwork does not remember that payer.'
    _shared_save(session, said)
    _note(session, 'shared_bill_payer_forgotten', payer=payer)
    return {'ok': True}, None


def shared_state(session):
    """What the page shows: the bills a payback can be for, the remembered payers, the deposits marked, and the
    deposits OFFERED - a remembered payer's deposits not yet marked or turned down, newest first."""
    from core.database import Transaction
    said = _shared_said(session)
    bills = _bill_categories(session)
    marked = []
    for k, v in said['marked'].items():
        t = session.get(Transaction, int(k))
        if t:
            marked.append({'id': t.id, 'date': t.date.isoformat() if t.date else None, 'amount': round(float(t.amount), 2),
                           'name': (t.merchant or t.description or '')[:80],
                           'bill': bills[v['category_id']].name if v.get('category_id') in bills else None})
    marked.sort(key=lambda x: x['date'] or '', reverse=True)
    every = _shared_offers(session, said, bills)
    offers = every[:SHARED_OFFER_LIMIT]
    counts = {}
    for o in every:
        counts[o['payer']] = counts.get(o['payer'], 0) + 1
    return {'bills': sorted(({'id': cid, 'name': c.name} for cid, c in bills.items()), key=lambda x: x['name'].lower()),
            'payers': [{'payer': k, 'name': v.get('name'), 'bill': bills[v['category_id']].name
                        if v.get('category_id') in bills else None} for k, v in said['payers'].items()],
            # Y7: every marked deposit (the page shows them a page at a time - the 50 cap hid the rest), and how many
            # deposits each payer has on offer in all, for "Yes to all from <payer>"
            'marked': marked, 'offers': offers, 'offer_counts': counts}


def _shared_offers(session, said, bills):
    """Every deposit on offer: a remembered payer's, not yet marked or turned down, newest first."""
    from core.database import Transaction
    from core.money_kind import payee_key
    marked_ids = {int(k) for k in said['marked']}
    declined = set(said['declined'])
    out = []
    if not said['payers']:
        return out
    for t in session.query(Transaction).filter(Transaction.type == 'credit').order_by(Transaction.date.desc()):
        if t.id in marked_ids or t.id in declined:
            continue
        key = payee_key(t)
        p = said['payers'].get(key)
        if not p or p.get('category_id') not in bills or _used(session, t.id) > CENT:
            continue
        out.append({'id': t.id, 'date': t.date.isoformat() if t.date else None, 'payer': key,
                    'amount': round(float(t.amount), 2), 'name': (t.merchant or t.description or '')[:80],
                    'category_id': p['category_id'], 'bill': bills[p['category_id']].name})
    return out
