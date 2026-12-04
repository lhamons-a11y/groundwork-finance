"""The inquiry card, EOB build Stage 4 (gw 2.0/EOB_STAGE_4_INQUIRY_CARD.md revision 7; design approved and build
authorised by Rob 2026-12-03, decision record Parts 21-22; spec in force EOB_CHECK_AND_INQUIRY.md §5).

Groundwork lays out the person's own records and suggests questions. The person writes their own message and sends it
themselves. Nothing here sends, emails, faxes, files or opens anything; no address, deadline or law is supplied.

    card(session, kind, id)          the card, built on read; writes nothing
    keep(kind, id, body)             print or save: the eight steps of §6.4 on a connection of its own, all or nothing
    kept(session, card_id)           a kept card, from its own row only (the historical renderer)
    changes_since(session, card_id)  what has changed since, read from current records, shown apart from the card

Money is whole cents and coinsurance basis points, from Stage 3's exact conversion (core/eob.cents); no float reaches
the canonical encoding (§6.6). The person's message is health data (H6): it is stored once, in inquiry_cards.message,
never in the snapshot, the utterance, a log line or anything the AI reads.
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
import unicodedata
from datetime import date

# ── The free-help directory (spec §5.2): versioned, append-only, every version pinned by the gate (s332) ─────────────
# A new version needs its verification record and Rob's approval of its pinned fingerprint. Never edit a published one.
FREE_HELP_DIRECTORY = {
    1: {
        'verified': '2026-12-03',
        'record': 'gw 2.0/STAGE_4_FREE_HELP_VERIFICATION.md',
        'rows': (
            {'who': 'U.S. Department of Labor, Employee Benefits Security Administration',
             'addresses': 'Questions about employer-sponsored health plans. Whether it handles your plan depends on '
                          'the plan.',
             'number': '1-866-444-3272',
             'link': 'https://www.dol.gov/agencies/ebsa/about-ebsa/ask-a-question/ask-ebsa',
             'verified': '2026-12-03', 'source': 'dol.gov, Ask EBSA', 'shown': 'always'},
            {'who': 'No Surprises Help Desk (federal)',
             'addresses': 'Questions about the federal No Surprises Act protections.',
             'number': '1-800-985-3059',
             'link': 'https://www.cms.gov/medical-bill-rights/help/submit-a-complaint',
             'verified': '2026-12-03', 'source': 'cms.gov, Submit a provider or insurer complaint', 'shown': 'always'},
            {'who': 'Medicare',
             'addresses': 'Medicare and Medicare Advantage questions.',
             'number': '1-800-MEDICARE (1-800-633-4227)',
             'link': 'https://www.medicare.gov/talk-to-someone',
             'verified': '2026-12-03', 'source': 'medicare.gov, Talk to Someone', 'shown': 'always'},
            {'who': 'Ohio Department of Insurance, consumer services',
             'addresses': 'Questions about Ohio-regulated insurance.',
             'number': '1-800-686-1526',
             'link': 'https://insurance.ohio.gov/consumers',
             'verified': '2026-12-03', 'source': 'insurance.ohio.gov, Information for Consumers',
             'shown': 'home_state:OH'},
        ),
    },
}
DIRECTORY_VERSION = max(FREE_HELP_DIRECTORY)
SNAPSHOT_VERSION = 1
CALCULATION_VERSION = 'stage3-revision8'         # the calculation as built; a rule version in every fingerprint

HEADING = ("Your records, laid out for a question. Groundwork worked out these figures from what you entered; it can "
           "make mistakes. Check them against your EOB and your plan documents.")
NOT_APPEAL = ("This is a request for an explanation, not an appeal. If your notice gives a deadline to appeal, that "
              "deadline still applies.")
FREE_HELP_LEAD = "If the answer doesn't settle it, free help is available. Which one fits depends on your plan."
SUGGESTION_LABEL = 'A suggestion. Use it, change it, or write your own.'
NO_DESTINATION = 'Copy the address from your EOB or bill.'
KEPT_NOTE = 'Kept on {day}. Your records may have changed since.'
STALE = 'Your records changed since this card was shown. Here is the card as it stands now.'
SHOW_AGAIN = 'This card needs to be shown again before it can be kept.'
NOT_OFFERED = "There's no question to prepare here: the records don't differ by more than one cent."
MESSAGE_MAX = 4000
TOKEN_PREFIX = 'gwcard1'
TOKEN_FIELDS = ('fp', 'iat', 'kind', 'nonce', 'source_id', 'v')
TOKEN_MAX_AGE = 24 * 3600
TOKEN_FUTURE_TOLERANCE = 60
_KEY = secrets.token_bytes(32)                  # held only in this process's memory: never stored, logged or sent
BLANKS = {'claim': '[claim number]', 'date': '[date]'}
INSURER_DIFF_LABEL = 'The EOB less the calculation'
PROVIDER_DIFF_LABEL = 'The bill less the linked lines'
WHITESPACE = ' \t\r\n'


class Refused(Exception):
    """A card that can't be built or kept: the sentence is shown, and nothing was written."""


class Stale(Exception):
    def __init__(self, sentence, card):
        super().__init__(sentence)
        self.sentence, self.card = sentence, card


# ── §6.6 canonical encoding ──────────────────────────────────────────────────────────────────────────────────────

def _norm(x):
    if x is None or isinstance(x, bool):
        return x
    if isinstance(x, int):
        return x
    if isinstance(x, str):
        return unicodedata.normalize('NFC', x)
    if isinstance(x, dict):
        return {unicodedata.normalize('NFC', str(k)): _norm(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_norm(v) for v in x]
    raise TypeError(f'canonical encoding refuses {type(x).__name__}: money is whole cents, never a float')


def canonical(obj):
    """UTF-8 JSON: keys sorted, no whitespace, text in NFC, no float or non-finite number, absent values as null."""
    return json.dumps(_norm(obj), sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def fingerprint(card_display, sources):
    return hashlib.sha256(canonical({'card': card_display, 'sources': sources})).hexdigest()


# ── §6.4 the preview token ───────────────────────────────────────────────────────────────────────────────────────

def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode('ascii')


def _unb64(s):
    if not isinstance(s, str) or not s or any(ch not in
                                              'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
                                              for ch in s):
        raise ValueError('bad base64')
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def issue_token(kind, source_id, fp, now=None):
    payload = canonical({'v': 1, 'kind': kind, 'source_id': source_id, 'fp': fp,
                         'iat': int(now if now is not None else time.time()), 'nonce': secrets.token_hex(16)})
    return f'{TOKEN_PREFIX}.{_b64(payload)}.{_b64(hmac.new(_KEY, payload, hashlib.sha256).digest())}'


def verify_token(token, kind, source_id, now=None):
    """(fingerprint, None) or (None, why): malformed, unverified, expired, future, or bound to another card."""
    try:
        prefix, p64, s64 = str(token).split('.')
        if prefix != TOKEN_PREFIX:
            return None, 'malformed'
        payload, sig = _unb64(p64), _unb64(s64)
    except (ValueError, TypeError):
        return None, 'malformed'
    if not hmac.compare_digest(sig, hmac.new(_KEY, payload, hashlib.sha256).digest()):
        return None, 'unverified'
    try:
        data = json.loads(payload.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None, 'malformed'
    if not isinstance(data, dict) or tuple(sorted(data)) != TOKEN_FIELDS or canonical(data) != payload:
        return None, 'malformed'
    iat = data['iat']
    if data['v'] != 1 or type(iat) is not int or iat < 0:
        return None, 'malformed'
    now = int(now if now is not None else time.time())
    if iat - now > TOKEN_FUTURE_TOLERANCE:
        return None, 'future'
    if now - iat > TOKEN_MAX_AGE:
        return None, 'expired'
    if data['kind'] != kind or data['source_id'] != source_id:
        return None, 'another card'
    return data['fp'], None


# ── Building a card (§2-§5) ──────────────────────────────────────────────────────────────────────────────────────

def _c(v):
    from core import eob
    return eob.cents(v)


def _home_state(session):
    from core.database import AppSetting
    row = session.query(AppSetting).filter_by(key='home_state').first()
    return (row.value if row and row.value else '').strip().upper()[:2] or None


def free_help(session, version=None):
    version = version or DIRECTORY_VERSION
    state = _home_state(session)
    rows = [dict(r) for r in FREE_HELP_DIRECTORY[version]['rows']
            if r['shown'] == 'always' or (r['shown'] == 'home_state:OH' and state == 'OH')]
    for r in rows:
        r.pop('shown')
    return {'lead': FREE_HELP_LEAD, 'version': version, 'rows': rows}


def _provider_of(session, statement_id):
    from core.database import MedicalBillAccount, MedicalBillStatement, MedicalProvider
    st = session.get(MedicalBillStatement, statement_id)
    acct = session.get(MedicalBillAccount, st.account_id) if st else None
    prov = session.get(MedicalProvider, acct.provider_id) if acct else None
    return st, acct, prov


def _service_words(line_or_bill):
    from core import eob
    a, b = line_or_bill.service_from, line_or_bill.service_to
    if not a and not b:
        return None
    a, b = a or b, b or a
    return eob._says(a) if a == b else f'{eob._says(a)} to {eob._says(b)}'


def _line_label(session, line):
    _st, _acct, prov = _provider_of(session, line.statement_id)
    return f'{prov.name if prov else "EOB line"}, {_service_words(line) or "service date not entered"}'


def _deadline(session, line):
    from core import eob
    label = _line_label(session, line)
    if not line.appeal_deadline:
        return {'line_id': line.id, 'text': f'{label}: no appeal deadline entered.'}
    when = eob._says(line.appeal_deadline)
    runs = (f', running from {line.appeal_runs_from}.' if line.appeal_runs_from
            else '. What it runs from: not entered.')
    return {'line_id': line.id, 'text': f'{label}: appeal deadline as you entered it: {when}{runs}'}


def _magnitude(cents):
    from core import eob
    return eob.show(-cents if cents < 0 else cents)          # the size of a signed difference; never abs()


def _line_values(line):
    from core import eob
    out = {k: _c(getattr(line, k)) for k, _l in eob.FIGURES}
    for k in ('claim_number', 'service_from', 'service_to', 'network', 'status', 'appeal_where', 'appeal_how',
              'appeal_deadline', 'appeal_runs_from', 'statement_id', 'corrects_line_id'):
        out[k] = getattr(line, k)
    out['id'] = line.id
    return out


def _insurer(session, line_id):
    from core import eob, health_plan as hp
    from core.database import (EobCheckChoice, HealthPlan, HealthPlanBenefitPeriod, HealthPlanCopay,
                               HealthPlanReading, HealthPlanTermVersion)
    line = eob._line(session, line_id)
    if line is None:
        raise Refused('That EOB line was not found.')
    line = eob.current_line(session, line)
    ck = eob.check(session, line.id)
    if ck['status'] != 'checked' or not (ck['difference'] > 1 or ck['difference'] < -1):
        raise Refused(NOT_OFFERED)
    root = eob._root_line(session, line)
    choice = eob.current_choice(session, root.id)
    v = session.get(HealthPlanTermVersion, choice.term_version_id)
    plan = session.get(HealthPlan, choice.plan_id)
    st, acct, prov = _provider_of(session, line.statement_id)
    diff = ck['difference']
    calc, eob_share = ck['share'], _c(line.your_share)
    service = _service_words(line)
    suggestion = (f"I'm writing about claim {line.claim_number or BLANKS['claim']} for services on "
                  f"{service or BLANKS['date']}. Using the plan terms I have, I calculated my share as {eob.show(calc)}, "
                  f"but the EOB shows {eob.show(eob_share)}, a difference of {_magnitude(diff)}. Could you explain how "
                  f"my share was calculated, and send me the plan provisions you used?")
    destination = [f'{lbl}: {val}' for lbl, val in (('Where to send it, as printed on your EOB', line.appeal_where),
                                                     ('How to send it, as printed on your EOB', line.appeal_how)) if val]
    display = {
        'kind': 'insurer', 'heading': HEADING, 'notice': eob.NOTICE,
        'claim_number': line.claim_number or 'not entered', 'service': service or 'not entered',
        'provider': prov.name if prov else 'not entered',
        'plan': ck['plan']['name'], 'plan_period': ck['plan']['period'], 'terms_recorded': ck['terms_recorded'],
        'method': ck['method'], 'method_note': ck.get('method_note'), 'benefit_period': ck.get('benefit_period'),
        'figures': [{k: f[k] for k in ('label', 'shown', 'kind', 'source')} for f in ck['figures']],
        'steps': [{'label': x['label'], 'working': x['working'], 'shown': x['shown']} for x in ck['steps']],
        'cap': ck.get('cap'), 'above_allowed': ck.get('above_allowed'),
        'finding': ck['finding'], 'sentence': ck['sentence'],
        'four': {'bill': 'not on this card', 'eob_share': eob.show(eob_share), 'calculated': eob.show(calc),
                 'difference': {'label': INSURER_DIFF_LABEL, 'cents': diff, 'shown': eob.show(diff)}},
        'suggestion_label': SUGGESTION_LABEL, 'suggestion': suggestion,
        'destination': destination or [NO_DESTINATION],
        'not_appeal': NOT_APPEAL, 'deadlines': [_deadline(session, line)],
        'free_help': free_help(session),
    }
    prov_rows = hp._provenance(session, v.id)
    copay = session.get(HealthPlanCopay, choice.copay_id) if choice.copay_id else None
    reading = session.get(HealthPlanReading, choice.reading_id) if choice.reading_id else None
    period = session.get(HealthPlanBenefitPeriod, choice.benefit_period_id) if choice.benefit_period_id else None
    from core import eob as _e
    sources = {
        'line': _line_values(line),
        'choice': {k: getattr(choice, k) for k in ('id', 'method', 'copay_id', 'reading_id', 'benefit_period_id',
                                                     'history_format', 'plan_id', 'term_version_id')},
        'terms': {'id': v.id, 'deductible': _c(v.deductible), 'oop_max': _c(v.oop_max),
                  'coinsurance': _e.basis_points(v.coinsurance) if v.coinsurance is not None else None,
                  'provenance': sorted([p.figure, p.origin, p.confirming_utterance_id, p.source]
                                       for p in prov_rows.values())},
        'copay': ({'id': copay.id, 'label': copay.label, 'amount': _c(copay.amount),
                   'deductible_takes_all': copay.deductible_takes_all} if copay else None),
        'reading': ({'id': reading.id, 'deductible_met': _c(reading.deductible_met), 'oop_met': _c(reading.oop_met),
                     'as_of': reading.as_of} if reading else None),
        'benefit_period': ({'id': period.id, 'start': period.period_start, 'end': period.period_end,
                            'source': period.source, 'told_on': period.told_on} if period else None),
        'plan': {'id': plan.id, 'name': plan.name, 'period': list(hp.plan_period(plan, session))},
        'provider': {'id': prov.id if prov else None, 'name': prov.name if prov else None},
        'account': {'id': acct.id if acct else None, 'number': acct.account_number if acct else None},
        'home_state': _home_state(session),
        'versions': {'calculation': CALCULATION_VERSION, 'history': _e.HISTORY_FORMAT, 'snapshot': SNAPSHOT_VERSION,
                     'directory': DIRECTORY_VERSION},
    }
    return {'display': display, 'sources': sources, 'source_id': line.id, 'choice_id': choice.id,
            'bill_statement_id': None, 'links': []}


def _provider(session, bill_statement_id):
    from core import eob
    from core.database import EobLine, EobLink, MedicalBillStatement
    try:
        bid = int(bill_statement_id)
    except (TypeError, ValueError):
        raise Refused('That bill was not found.')
    _broot, bcur = eob.statement_versions(session)
    bill = session.get(MedicalBillStatement, bcur.get(bid, bid))
    if bill is None or bill.source != 'provider':
        raise Refused('That bill was not found.')
    cmp_ = eob.compare_bill(session, bill.id)
    if cmp_['finding'] != eob.DONT_MATCH:
        raise Refused(NOT_OFFERED)
    corrected = eob._corrected_ids(session)
    standing = eob.current_links(session, bill_id=bill.id)
    events = [session.get(EobLink, e.id) for e in standing]
    lines = [session.get(EobLine, e.eob_line_id) for e in standing]           # current versions
    counted = [x for x in lines if x.statement_id not in corrected]
    asked = _c(bill.amount)
    total = sum(_c(x.your_share) for x in counted)
    diff = asked - total
    if not (diff > 1 or diff < -1):
        raise Refused(NOT_OFFERED)
    _st, acct, prov = _provider_of(session, bill.id)
    service = _service_words(bill)
    suggestion = (f"My bill for services on {service or BLANKS['date']} shows {eob.show(asked)}, but my insurer's EOB "
                  f"shows my share as {eob.show(total)}. Could you send me an itemised statement and explain the "
                  f"difference?")
    display = {
        'kind': 'provider', 'heading': HEADING, 'notice': eob.NOTICE,
        'account_number': (acct.account_number if acct and acct.account_number else 'not entered'),
        'provider': prov.name if prov else 'not entered', 'service': service or 'not entered',
        'figures': [{k: f[k] for k in ('label', 'shown', 'kind', 'source')} for f in cmp_['figures']],
        'lines': [{'label': _line_label(session, x), 'your_share': eob.show(_c(x.your_share)),
                   'kind': eob.DOCUMENT, 'source': eob.KIND_WORDS[eob.DOCUMENT]} for x in counted],
        'not_counted': [n['sentence'] for n in cmp_['not_counted']],
        'finding': cmp_['finding'], 'sentence': cmp_['sentence'],
        'four': {'bill': eob.show(asked), 'eob_share': eob.show(total), 'calculated': 'not on this card',
                 'difference': {'label': PROVIDER_DIFF_LABEL, 'cents': diff, 'shown': eob.show(diff)}},
        'suggestion_label': SUGGESTION_LABEL, 'suggestion': suggestion,
        'destination': [NO_DESTINATION],
        'not_appeal': NOT_APPEAL, 'deadlines': [_deadline(session, x) for x in sorted(lines, key=lambda z: z.id)],
        'free_help': free_help(session),
    }
    sources = {
        'bill': {'id': bill.id, 'amount': asked, 'statement_date': bill.statement_date, 'service_from': bill.service_from,
                 'service_to': bill.service_to, 'account_id': bill.account_id},
        'links': sorted(([e.id, e.eob_line_id, e.bill_statement_id] for e in events)),
        'lines': sorted((_line_values(x) for x in lines), key=lambda d: d['id']),
        'provider': {'id': prov.id if prov else None, 'name': prov.name if prov else None},
        'account': {'id': acct.id if acct else None, 'number': acct.account_number if acct else None},
        'home_state': _home_state(session),
        'versions': {'snapshot': SNAPSHOT_VERSION, 'directory': DIRECTORY_VERSION},
    }
    return {'display': display, 'sources': sources, 'source_id': bill.id, 'choice_id': None,
            'bill_statement_id': bill.id, 'links': sorted(([e.id, e.eob_line_id] for e in events))}


def _build(session, kind, id_):
    from core import eob
    try:
        if kind == 'insurer':
            return _insurer(session, id_)
        if kind == 'provider':
            return _provider(session, id_)
    except eob.NotWholeCents:
        raise Refused("A figure as stored isn't a whole number of cents, and Groundwork won't round it.")
    raise Refused('A card is for the insurer or the provider.')


def card(session, kind, id_):
    """The card to show, with its token. Writes nothing. Raises Refused when no card is offered."""
    b = _build(session, kind, id_)
    fp = fingerprint(b['display'], b['sources'])
    return {'card': b['display'], 'kind': kind, 'source_id': b['source_id'],
            'token': issue_token(kind, b['source_id'], fp), 'message_max': MESSAGE_MAX}


def offered(session, kind, id_):
    try:
        _build(session, kind, id_)
        return True
    except Refused:
        return False


# ── §6.4 keeping a card: eight steps on a connection of its own ──────────────────────────────────────────────────

def _message(raw):
    if raw is None:
        return None, None
    if not isinstance(raw, str):
        return None, 'The message must be text.'
    if raw.strip(WHITESPACE) == '':
        return None, None                                      # S4-29: empty or blank is no message
    if len(raw) > MESSAGE_MAX:
        return None, f'A message is at most {MESSAGE_MAX:,} characters.'
    return raw, None                                           # stored exactly as written


def _request_id(raw):
    r = str(raw or '')
    if not (8 <= len(r) <= 64) or any(ch not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_'
                                      for ch in r):
        return None
    return r


def keep(kind, id_, body, _fail_at=None, _engine=None):
    """Print or save a card (spec §6.4). Returns {'card_id', 'duplicate'}; raises Refused or Stale; NeedSpeaker from
    the utterance. `_fail_at` (tests only) raises at that step, before the commit or during it: nothing is kept."""
    from sqlalchemy.orm import Session
    from core import database as db, household_statements as hs
    from core.database import InquiryCard, InquiryCardLink
    action = body.get('action')
    if action not in db.INQUIRY_CARD_ACTIONS:
        raise Refused('Choose Print or Save.')
    message, problem = _message(body.get('message'))
    if problem:
        raise Refused(problem)
    rid = _request_id(body.get('request_id'))
    if rid is None:
        raise Refused(SHOW_AGAIN)
    engine = _engine or db.engine
    conn = engine.connect().execution_options(isolation_level='AUTOCOMMIT')
    session = Session(bind=conn, autoflush=False, expire_on_commit=False)

    def fail(step):
        if _fail_at == step:
            raise RuntimeError(f'injected failure at step {step}')
    committed = False
    try:
        conn.exec_driver_sql('BEGIN IMMEDIATE')                                    # 1
        fail(1)
        prior = session.query(InquiryCard).filter_by(request_id=rid).first()
        if prior is not None:                                                       # §6.5: a repeated click
            conn.exec_driver_sql('COMMIT')
            committed = True
            return {'card_id': prior.id, 'duplicate': True}
        b = _build(session, kind, id_)                                              # 2, 3
        fail(2)
        fp_now = fingerprint(b['display'], b['sources'])
        fail(3)
        fp_seen, why = verify_token(body.get('token'), kind, b['source_id'])        # 4
        if why is not None:
            raise Stale(SHOW_AGAIN, None)
        if not hmac.compare_digest(fp_seen, fp_now):
            raise Stale(STALE, None)
        fail(4)
        utt = hs.utter(session, {'statement': 'inquiry_card_action_recorded', 'kind': kind, 'action': action,
                                 'source_id': b['source_id'], 'has_message': message is not None})   # 5
        fail(5)
        snap = canonical({'v': SNAPSHOT_VERSION, 'card': b['display'], 'sources': b['sources']}).decode('utf-8')
        row = InquiryCard(kind=kind, eob_line_id=b['source_id'] if kind == 'insurer' else None,
                          choice_id=b['choice_id'], bill_statement_id=b['bill_statement_id'],
                          snapshot_version=SNAPSHOT_VERSION, directory_version=DIRECTORY_VERSION, snapshot=snap,
                          message=message, action=action, request_id=rid, utterance_id=utt.id)
        session.add(row)
        session.flush()                                                             # 6
        fail(6)
        for event_id, line_id in b['links']:                                        # 7
            session.add(InquiryCardLink(card_id=row.id, link_event_id=event_id, eob_line_id=line_id))
        session.flush()
        fail(7)
        if kind == 'provider' and len(b['links']) != session.query(InquiryCardLink).filter_by(card_id=row.id).count():
            raise Refused('The card could not be kept: its links are incomplete.')  # 8: the whole set
        fail(8)
        if _fail_at == 'commit':                     # tests: the commit itself fails, so nothing is committed
            raise RuntimeError('injected failure: the commit failed')
        conn.exec_driver_sql('COMMIT')
        committed = True
        if _fail_at == 'after_commit':               # tests: the response is lost after a successful commit
            raise RuntimeError('injected failure after the commit')
        return {'card_id': row.id, 'duplicate': False}
    except Stale as e:
        if not committed:
            conn.exec_driver_sql('ROLLBACK')
            committed = True
        from core.database import db_session
        with db_session() as s2:
            try:
                fresh = card(s2, kind, id_)
            except Refused:
                fresh = None
        raise Stale(str(e), fresh)
    finally:
        if not committed:
            try:
                conn.exec_driver_sql('ROLLBACK')
            except Exception:              # noqa: BLE001 - nothing was committed either way
                pass
        session.close()
        conn.close()


# ── §6.1 a kept card, and what has changed since: two separate operations ────────────────────────────────────────

def _render_v1(row, snap):
    from core import eob
    return {'card': snap['card'], 'message': row.message, 'action': row.action, 'kept_id': row.id,
            'directory_version': row.directory_version,
            'kept_note': KEPT_NOTE.format(day=eob._says(row.recorded_at.date().isoformat()))}


RENDERERS = {1: _render_v1}            # append-only: a published renderer is never changed


def kept(session, card_id):
    """The historical renderer: reads the card's own row and nothing else."""
    from core.database import InquiryCard
    row = session.get(InquiryCard, int(card_id))
    if row is None:
        return None
    return RENDERERS[row.snapshot_version](row, json.loads(row.snapshot))


CHANGE_WORDS = {
    'line': 'This EOB line was edited after the card was kept.',
    'choice': 'Your choice for this line changed after the card was kept.',
    'terms': "Your plan's terms changed after the card was kept.",
    'copay': "Your plan's copay changed after the card was kept.",
    'reading': 'The insurer reading used changed after the card was kept.',
    'benefit_period': 'The benefit period you entered changed after the card was kept.',
    'plan': "The plan's name or dates changed after the card was kept.",
    'bill': 'The bill changed after the card was kept.',
    'links': 'The EOB lines linked to this bill changed after the card was kept.',
    'lines': 'A linked EOB line was edited after the card was kept.',
    'provider': "The provider's name changed after the card was kept.",
    'account': 'The account number changed after the card was kept.',
    'home_state': 'Your home state changed after the card was kept.',
    'versions': 'Groundwork has updated its wording or help list since the card was kept.',
}


def changes_since(session, card_id):
    """The current-state comparison, apart from the kept card: what differs now, named. Never alters the card."""
    from core.database import InquiryCard
    row = session.get(InquiryCard, int(card_id))
    if row is None:
        return None
    was = json.loads(row.snapshot)['sources']
    src = row.eob_line_id if row.kind == 'insurer' else row.bill_statement_id
    try:
        now = _build(session, row.kind, src)['sources']
    except Refused as e:
        named = []
        if row.kind == 'insurer':                  # the check says what changed, in Stage 3 §4's sentences
            from core import eob
            ck = eob.check(session, src)
            if ck and ck.get('status') != 'checked' and ck.get('sentence'):
                named.append(ck['sentence'])
        return {'card_id': row.id, 'kind': row.kind, 'source_id': src, 'current_card_offered': False,
                'changes': named + [f'No card is offered for these records now: {e}']}
    return {'card_id': row.id, 'kind': row.kind, 'source_id': src, 'current_card_offered': True,
            'changes': [CHANGE_WORDS[k] for k in CHANGE_WORDS if k in was and was[k] != now.get(k)]}
