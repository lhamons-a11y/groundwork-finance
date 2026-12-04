"""The health plan card: deductible, out-of-pocket maximum, progress and the plan year (gw 2.0/PLAN_YEAR_TRACKING.md,
item 87 = item 45 H7 stage 2; P1-P9 ruled 2026-10-15).

core/plan_year.py's rules, kept over the tables that already exist:
    a plan is identity and a period; its terms are versions, each keeping what it replaced
    a CORRECTION says the figure was always this (the old one is kept and named); a CHANGE is what is true from a date,
        so it closes the plan the day before and starts a new one - the earlier part of the year is never rewritten
    two plans covering one date are refused (plan_year.OVERLAP), here at the door rather than at read
    a term not entered is unknown - never 0, never "met"

EOB build Stage 2 (gw 2.0/EOB_STAGE_2_PLAN_TERMS.md, authorised by Rob 2026-11-27): plan terms.
    copays and one coinsurance percentage, in each term version; a new version's copays are new rows, copied forward
    every stored figure has its own provenance row (spec §3A): who said it, what supports it, that it was confirmed
    a plan's dates are derived from its period events (fix A): plan_period() is the one reader of the row's dates,
        which are the dates as first entered; a change writes an 'end' event, a corrected date a 'correction' event
        naming what it supersedes - the plan's row is never edited
    no two plans cover one date, checked against the derived periods on every add, change and correction (H2-5)
    every term entry is the answering person's statement (household_statements.utter; no speaker, the route's 409)
R2-1 to R2-4: the card states the plan's terms as the person entered them - never an amount owed, never a figure from
an EOB or a bill, never whether care is covered. H2-6: this module writes only plan tables, and imports no bill,
statement or EOB writer (s330 reads its imports). Money is read as Decimal(str(value)), half-up to the cent.

P1: progress is what the insurer reports, typed by the person with its date. It is never summed from spending - a
payment shows what was paid, not what the insurer applied. P7: the terms are taught, and nothing here suggests what
to do or when.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from core.hsa_fsa import money, day

TIERS = ('self', 'family', '')
HELP = ('A deductible is what you pay toward care before the plan starts sharing the cost. After it, '
        'coinsurance is the share you still pay (for example 20%) and copays are set amounts per visit or '
        'prescription. The out-of-pocket maximum is the most you pay in a plan year toward the costs your plan '
        'counts, usually in-network care; after it, the plan pays the rest of those costs. Both figures start over '
        'when a new plan year begins. What counts toward them is decided by your insurer, so Groundwork shows the '
        'figures you enter from them.')

# ── Stage 2: the words the card shows (spec §5). Never an amount owed, never "covered", never a judgement ────────────
HEADING = "Your plan's terms, as you entered them"
FIGURES = ('deductible', 'oop_max', 'coinsurance')
LABEL = {'deductible': 'Deductible', 'oop_max': 'Out-of-pocket maximum', 'coinsurance': 'Coinsurance'}
_CHECK_NOTE = "Groundwork uses what you enter and doesn't check it against your plan."
TEACH = {
    'deductible': "From your plan's benefits summary. " + _CHECK_NOTE,
    'oop_max': "From your plan's benefits summary. " + _CHECK_NOTE,
    'coinsurance': ("From your plan's benefits summary: the percentage you pay after the deductible, for example 20. "
                    + _CHECK_NOTE),
    'copays': ("From your plan's benefits summary: a set amount for a kind of visit or prescription, for example "
               '"Specialist visit, $50". ' + _CHECK_NOTE),
}
CALL_1 = 'When the deductible takes the whole allowed amount, is this copay waived or still due?'
ANSWERS = {'waived': 'Waived', 'still_due': 'Still due'}
NOT_SAID = 'Not said, so that case is not checked.'
NOT_ENTERED = 'not entered'
LEGACY_SOURCE = 'Carried over from before provenance was kept.'
PERSON = 'person'          # HEALTH_LINE.md §3.9: plan terms are person reported (R2-4)
# §8 A1: why a plan ended, in the person's words; A5: a note on every change, at most 500 characters
ENDED_WHY = {'new_job': 'a new job', 'retired': 'retired', 'lost_coverage': 'coverage ended', 'other': 'another reason'}
NOTE_MAX = 500
NO_PLAN = 'No plan on record for these dates'
REMOVED_STEP = 'Restore this plan to change it.'


def _note(body):
    """(note or None, problem): the person's optional note (§8 A5). Health data under H6 - never sent to the AI."""
    n = ' '.join(str((body or {}).get('note') or '').split())
    if len(n) > NOTE_MAX:
        return None, f'A note is at most {NOTE_MAX} characters.'
    return (n or None), None


def _quoted(note):
    return f": '{note}'" if note else ''


# ── §8 A2: a plan's status - removed, or current (restored, or never removed) ────────────────────────────────────

def _status_events(session, plan_id):
    from core.database import HealthPlanStatusEvent
    return session.query(HealthPlanStatusEvent).filter_by(plan_id=plan_id).order_by(HealthPlanStatusEvent.id).all()


def is_removed(session, plan):
    evs = _status_events(session, plan.id)
    return bool(evs) and evs[-1].status == 'removed'


def _plans(session, removed=False):
    """Every plan the person has (a removed one is gone for them), or with `removed`, every plan on record."""
    from core.database import HealthPlan
    out = session.query(HealthPlan).order_by(HealthPlan.id).all()
    return out if removed else [p for p in out if not is_removed(session, p)]
CENT = Decimal('0.01')


def dec(v):
    """A stored figure as an exact Decimal, through str, half-up to the cent (design §12, decision 1). None: unknown."""
    return None if v is None else Decimal(str(v)).quantize(CENT, rounding=ROUND_HALF_UP)


def _f(d):
    return None if d is None else float(d)


def _num(v, name):
    if v in (None, ''):
        return None, None
    try:
        v = round(float(v), 2)
    except (TypeError, ValueError):
        return None, f'{name} must be an amount or blank'
    if v < 0:
        return None, f'{name} must be zero or more'
    return v, None


def _amount(raw, label, maximum=None):
    """(Decimal or None, problem) for a term figure (spec §5): blank is unknown; negative, more than two decimal places,
    or above `maximum` is refused - never rounded, never guessed."""
    if raw is None or str(raw).strip() == '':
        return None, None
    try:
        d = Decimal(str(raw).strip().replace(',', '').replace('$', '').replace('%', ''))
    except (InvalidOperation, ValueError):
        return None, f'{label} must be an amount or blank'
    if not d.is_finite():
        return None, f'{label} must be an amount or blank'
    if d < 0:
        return None, f'{label} must be zero or more'
    if d.as_tuple().exponent < -2:
        return None, f'{label}: enter it with at most two decimal places'
    if maximum is not None and d > maximum:
        return None, f'{label} must be from 0 to {maximum}'
    return d.quantize(CENT), None


def _date(v, name, required=False):
    v = str(v or '').strip()
    if not v:
        return None, (f'{name} is required' if required else None)
    try:
        date.fromisoformat(v)
    except ValueError:
        return None, f'{name} must be a date (YYYY-MM-DD)'
    return v, None


def _next_seq(session):
    from sqlalchemy import func
    from core.database import HealthPlan, HealthPlanOperation, HealthPlanTermVersion
    return 1 + max(session.query(func.max(m.seq)).scalar() or 0
                   for m in (HealthPlan, HealthPlanTermVersion, HealthPlanOperation))


# ── The plan's period (H2-2, fix A): derived from events, the row's own dates as first entered ───────────────────────

def _period_events(session, plan_id):
    from core.database import HealthPlanPeriodEvent
    return session.query(HealthPlanPeriodEvent).filter_by(plan_id=plan_id).order_by(HealthPlanPeriodEvent.id).all()


def plan_period(plan, session=None):
    """(start, end) as they stand: the newest event for each field, or the row's own date when there is none. The one
    place a plan's dates are read; every other reader goes through it."""
    from sqlalchemy.orm import object_session
    session = session or object_session(plan)
    start, end = plan.effective_from, plan.effective_to
    for e in _period_events(session, plan.id):
        if e.field == 'start':
            start = e.value
        elif e.field == 'end':
            end = e.value
    return start, end


def _overlaps(session, start, end, skip_id=None):
    """H2-5: the plan whose derived period shares a date with [start, end], or None."""
    from core.database import HealthPlan
    end = end or '9999-12-31'
    for p in _plans(session):                        # §8 A2: a removed plan takes part in no overlap check
        if p.id == skip_id:
            continue
        a, b = plan_period(p, session)
        if a <= end and start <= (b or '9999-12-31'):
            return p
    return None


def _overlap_problem(other):
    return (f'"{other.name}" already covers part of those dates. Two plans can\'t cover the same date '
            'here; end the earlier plan first.')


def _say(iso):
    return day(iso) if iso else 'no end date'


def _when(dt):
    """The local date of a stored moment, as the card says it."""
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt)
        except ValueError:
            return None
    return dt.date().isoformat()


def _legacy_audit(session):
    from core.database import HealthPlanLegacyMigration, PLAN_TERMS_MIGRATION_ID
    try:
        return session.query(HealthPlanLegacyMigration).filter_by(migration_id=PLAN_TERMS_MIGRATION_ID).first()
    except Exception:          # noqa: BLE001 - a database from before Stage 2 (the migration adds the table)
        return None


def period_history(session, plan):
    """The plan's dates with everything said about them, in order (H2-2): the dates as first entered, then each change
    and correction, with when it was recorded. Nothing is dropped."""
    out = []
    evs = _period_events(session, plan.id)
    for field, first, word in (('start', plan.effective_from, 'Start date'), ('end', plan.effective_to, 'End date')):
        mine = [e for e in evs if e.field == field]
        if not mine:
            continue
        parts = [f'{word} entered as {_say(first)}']
        for e in mine:
            on = _when(e.recorded_at)
            if e.kind == 'correction':
                parts.append(f'corrected to {_say(e.value)} on {day(on)} (as you said){_quoted(e.note)}')
            elif e.reason == 'terms_changed':
                after = (date.fromisoformat(e.value) + timedelta(days=1)).isoformat() if e.value else None
                parts.append(f'ended on {_say(e.value)} because the terms changed from {_say(after)}, recorded on '
                             f'{day(on)} (as you said){_quoted(e.note)}')
            else:                                    # §8 A1: "This plan ended"
                why = f' ({ENDED_WHY[e.reason]})' if e.reason in ENDED_WHY else ''
                parts.append(f'ended on {_say(e.value)}{why}, recorded on {day(on)} (as you said){_quoted(e.note)}')
        out.append('; '.join(parts) + '.')
    for e in _status_events(session, plan.id):          # §8 A2
        word = 'Removed' if e.status == 'removed' else 'Restored'
        out.append(f'{word} on {day(_when(e.recorded_at))} (as you said){_quoted(e.note)}.')
    audit = _legacy_audit(session)
    if audit is not None and plan.id <= (audit.max_plan_id or 0):
        out.append(f"Changes to this plan's dates before {day(_when(audit.ran_at))} were not kept; these are its "
                   'dates as they stood then.')
    return out


# ── The terms ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _terms(body):
    out = {}
    for k in ('deductible', 'oop_max'):
        out[k], problem = _amount(body.get(k), LABEL[k])
        if problem:
            return None, problem
    out['coinsurance'], problem = _amount(body.get('coinsurance'), 'Coinsurance (%)', maximum=Decimal('100'))
    if problem:
        return None, problem
    tier = str(body.get('tier') or '').strip().lower()
    if tier not in TIERS:
        return None, 'tier must be self, family or blank'
    out['tier'] = tier
    return out, None


def _copay_list(raw):
    """(copays, problem) from [{label, amount, deductible_takes_all}] (spec §5): a label is required, two copays with the
    same label are refused, the amount follows the figure rules (blank is unknown), call 1's answer is waived, still
    due or blank."""
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return None, 'copays must be a list'
    out, seen = [], set()
    for c in raw:
        c = c if isinstance(c, dict) else {}
        label = ' '.join(str(c.get('label') or '').split())
        amount_given = str(c.get('amount') if c.get('amount') is not None else '').strip()
        if not label:
            if not amount_given and not c.get('deductible_takes_all'):
                continue          # an empty row on the form says nothing
            return None, 'a copay needs a label, for example "Specialist visit"'
        if len(label) > 80:
            return None, 'a copay label is at most 80 characters'
        if label.lower() in seen:
            return None, f'there are two copays labelled "{label}"; give each its own label'
        seen.add(label.lower())
        amount, problem = _amount(c.get('amount'), f'The copay "{label}"')
        if problem:
            return None, problem
        answer = c.get('deductible_takes_all') or None
        if answer not in (None, 'waived', 'still_due'):
            return None, 'the answer to the deductible question is waived, still due, or blank'
        out.append({'label': label, 'amount': amount, 'deductible_takes_all': answer})
    return out, None


def current_terms(session, plan_id):
    from core.database import HealthPlanTermVersion
    return session.query(HealthPlanTermVersion).filter_by(plan_id=plan_id) \
        .order_by(HealthPlanTermVersion.seq.desc()).first()


def _copays_of(session, version_id):
    from core.database import HealthPlanCopay
    return session.query(HealthPlanCopay).filter_by(term_version_id=version_id).order_by(HealthPlanCopay.id).all()


def _provenance(session, version_id):
    from core.database import HealthPlanFigureProvenance
    return {r.figure: r for r in session.query(HealthPlanFigureProvenance).filter_by(term_version_id=version_id)
            .order_by(HealthPlanFigureProvenance.id).all()}


def _prov(session, version_id, figure, src, utt):
    """One provenance row (spec §3A). A figure copied unchanged gets its own row pointing to the same evidence (`src`);
    a figure the person gave now points to their statement."""
    from core.database import HealthPlanFigureProvenance
    if src is not None:
        row = HealthPlanFigureProvenance(term_version_id=version_id, figure=figure, source=src.source, origin=src.origin,
                                         supporting_reading_id=src.supporting_reading_id,
                                         confirming_utterance_id=src.confirming_utterance_id)
    else:
        row = HealthPlanFigureProvenance(term_version_id=version_id, figure=figure, source='typed', origin='household',
                                         confirming_utterance_id=utt.id)
    session.add(row)
    return row


def _write_version(session, plan_id, seq, terms, copays, prior, utt, **extra):
    """A new term version with its figures' provenance and its copays, each a new row. `prior` is the version it follows
    (the same plan's, for a correction; the old plan's, for a change): an unchanged figure or copay is copied forward
    with its own evidence; a new or edited one is the person's statement now."""
    from core.database import HealthPlanCopay, HealthPlanTermVersion
    v = HealthPlanTermVersion(plan_id=plan_id, seq=seq, tier=terms['tier'], deductible=_f(terms['deductible']),
                              oop_max=_f(terms['oop_max']), coinsurance=_f(terms['coinsurance']), **extra)
    session.add(v)
    session.flush()
    old_prov = _provenance(session, prior.id) if prior is not None else {}
    for k in FIGURES:
        if terms[k] is None:
            continue                                   # a blank has no provenance row: unknown
        same = prior is not None and dec(getattr(prior, k)) == terms[k]
        _prov(session, v.id, k, old_prov.get(k) if same else None, utt)
    old = {c.label.lower(): c for c in _copays_of(session, prior.id)} if prior is not None else {}
    for c in copays:
        o = old.get(c['label'].lower())
        same = (o is not None and o.label == c['label'] and dec(o.amount) == c['amount']
                and o.deductible_takes_all == c['deductible_takes_all'])
        row = HealthPlanCopay(term_version_id=v.id, label=c['label'], amount=_f(c['amount']),
                              deductible_takes_all=c['deductible_takes_all'],
                              source=o.source if same else 'typed', reading_id=o.reading_id if same else None,
                              utterance_id=o.utterance_id if same else utt.id)
        session.add(row)
        session.flush()
        if c['amount'] is not None:
            _prov(session, v.id, f'copay:{row.id}', old_prov.get(f'copay:{o.id}') if same else None, utt)
    session.flush()
    return v


def _said(terms, copays):
    """The figures as the person's statement records them."""
    return {**{k: (f'{terms[k]:.2f}' if terms[k] is not None else None) for k in FIGURES}, 'tier': terms['tier'],
            'copays': [{'label': c['label'], 'amount': f'{c["amount"]:.2f}' if c['amount'] is not None else None,
                        'deductible_takes_all': c['deductible_takes_all']} for c in copays]}


def _carried_copays(session, prior):
    return [{'label': c.label, 'amount': dec(c.amount), 'deductible_takes_all': c.deductible_takes_all}
            for c in (_copays_of(session, prior.id) if prior is not None else [])]


def add_plan(session, body):
    """A new plan: a change, what is true going forward."""
    name = str(body.get('name') or '').strip()[:80]
    if not name:
        return None, 'a name for the plan is required'
    start, p1 = _date(body.get('effective_from'), 'the start date', required=True)
    end, p2 = _date(body.get('effective_to'), 'the end date')
    terms, p3 = _terms(body)
    copays, p4 = _copay_list(body.get('copays'))
    problem = p1 or p2 or p3 or p4
    if problem:
        return None, problem
    return _add(session, name, start, end, terms, copays)


def _add(session, name, start, end, terms, copays, utt=None, prior=None):
    from core import household_statements as hs
    from core.database import HealthPlan, HealthPlanOperation
    if end and end < start:
        return None, 'the end date is before the start date'
    other = _overlaps(session, start, end)               # H2-5, against the derived periods
    if other:
        return None, _overlap_problem(other)
    seq = _next_seq(session)
    if utt is None:
        utt = hs.utter(session, {'statement': 'health_plan_added', 'name': name, 'effective_from': start,
                                 'effective_to': end, 'seq': seq, **_said(terms, copays)})
    plan = HealthPlan(name=name, effective_from=start, effective_to=end, seq=seq)
    session.add(plan)
    session.flush()
    _write_version(session, plan.id, seq, terms, copays, prior, utt)
    session.add(HealthPlanOperation(plan_id=plan.id, kind='change', seq=seq))
    session.flush()
    return plan, None


def correct_terms(session, plan, body):
    """The figure was always this: a new version keeping the old one, and the past moves with it."""
    from core import household_statements as hs
    from core.database import HealthPlanOperation
    if is_removed(session, plan):
        return None, REMOVED_STEP
    note, problem = _note(body)
    if problem:
        return None, problem
    prior = current_terms(session, plan.id)
    # QA 2026-11-11 E7: a figure the correction leaves out was not corrected - it keeps its earlier value. Only a
    # field sent (blank included, which says "not known") changes. Stage 2: the same for coinsurance and the copays.
    body = dict(body)
    if prior:
        for k in ('deductible', 'oop_max', 'tier', 'coinsurance'):
            if k not in body:
                body[k] = getattr(prior, k)
    new, problem = _terms(body)
    if problem:
        return None, problem
    if 'copays' in body:
        copays, problem = _copay_list(body.get('copays'))
        if problem:
            return None, problem
    else:
        copays = _carried_copays(session, prior)
    seq = _next_seq(session)
    reason = str(body.get('reason') or 'corrected')[:200]
    utt = hs.utter(session, {'statement': 'health_plan_terms_corrected', 'plan_id': plan.id, 'seq': seq,
                             'reason': reason, 'note': note, **_said(new, copays)})
    v = _write_version(session, plan.id, seq, new, copays, prior, utt, note=note,
                       previous_deductible=prior.deductible if prior else None,
                       previous_oop_max=prior.oop_max if prior else None, reason=reason, source='typed')
    session.add(HealthPlanOperation(plan_id=plan.id, kind='correction', seq=seq))
    session.flush()
    return v, None


def change_terms(session, plan, body):
    """From a date on: the plan closes the day before and a new one carries the new terms to the old end. The part
    of the year before the date keeps its terms and its readings (plan_year: a switch never rewrites February).
    Fix A: the old plan's end is an 'end' event of kind 'change'; its row is never touched."""
    from core import household_statements as hs
    from core.database import HealthPlanOperation, HealthPlanPeriodEvent
    if is_removed(session, plan):
        return None, REMOVED_STEP
    note, problem = _note(body)
    if problem:
        return None, problem
    when, problem = _date(body.get('from'), 'the date it changed', required=True)
    if problem:
        return None, problem
    start, end = plan_period(plan, session)
    if when <= start:
        return None, 'a change has to start after the plan began; if the figure was always different, it is a correction'
    if end and when > end:
        return None, 'that date is after this plan ends'
    terms, problem = _terms(body)
    if problem:
        return None, problem
    prior = current_terms(session, plan.id)
    if 'copays' in body:
        copays, problem = _copay_list(body.get('copays'))
        if problem:
            return None, problem
    else:
        copays = _carried_copays(session, prior)          # spec §3: copied forward unless the person said otherwise
    other = _overlaps(session, when, end, skip_id=plan.id)          # H2-5, before anything is written
    if other:
        return None, _overlap_problem(other)
    closes = (date.fromisoformat(when) - timedelta(days=1)).isoformat()    # plan_year: close_period
    utt = hs.utter(session, {'statement': 'health_plan_terms_changed', 'plan_id': plan.id, 'from': when,
                             'ends': closes, **_said(terms, copays)})
    op = HealthPlanOperation(plan_id=plan.id, kind='change', seq=_next_seq(session))
    session.add(op)
    session.flush()
    session.add(HealthPlanPeriodEvent(plan_id=plan.id, field='end', value=closes, kind='change', operation_id=op.id,
                                      utterance_id=utt.id, reason='terms_changed', note=note))
    session.flush()
    return _add(session, plan.name, when, end, terms, copays, utt=utt, prior=prior)


def correct_dates(session, plan, body):
    """{field: 'start' | 'end', value, reason}: the date was always this (H2-2). A 'correction' event naming the event it
    supersedes (or, when there is none, the date as first entered). Refused if it would make two plans cover one date
    (H2-5), before anything is written."""
    from core import household_statements as hs
    from core.database import HealthPlanOperation, HealthPlanPeriodEvent
    if is_removed(session, plan):
        return None, REMOVED_STEP
    note, problem = _note(body)
    if problem:
        return None, problem
    field = body.get('field')
    if field not in ('start', 'end'):
        return None, 'say which date is corrected: the start or the end'
    value, problem = _date(body.get('value'), 'the start date' if field == 'start' else 'the end date',
                           required=field == 'start')
    if problem:
        return None, problem
    start, end = plan_period(plan, session)
    new_start, new_end = (value, end) if field == 'start' else (start, value)
    if (start if field == 'start' else end) == value:
        return None, 'that is already the date on record'
    if new_end and new_end < new_start:
        return None, 'the end date is before the start date'
    other = _overlaps(session, new_start, new_end, skip_id=plan.id)
    if other:
        return None, _overlap_problem(other)
    newest = [e for e in _period_events(session, plan.id) if e.field == field]
    utt = hs.utter(session, {'statement': 'health_plan_date_corrected', 'plan_id': plan.id, 'field': field,
                             'value': value, 'was': start if field == 'start' else end,
                             'note': note})
    op = HealthPlanOperation(plan_id=plan.id, kind='correction', seq=_next_seq(session))
    session.add(op)
    session.flush()
    e = HealthPlanPeriodEvent(plan_id=plan.id, field=field, value=value, kind='correction',
                              corrects_event_id=newest[-1].id if newest else None, operation_id=op.id,
                              utterance_id=utt.id, note=note)
    session.add(e)
    session.flush()
    return e, None


def end_plan(session, plan, body):
    """§8 A1, "This plan ended" (a new job, retiring, coverage lost, Medicare or COBRA): {date, why, note}. An 'end'
    event of kind 'change' - an ending, not a correction. The date is on or after the plan's start and on or before any
    end already on record."""
    from core import household_statements as hs
    from core.database import HealthPlanOperation, HealthPlanPeriodEvent
    if is_removed(session, plan):
        return None, REMOVED_STEP
    note, problem = _note(body)
    if problem:
        return None, problem
    when, problem = _date(body.get('date'), 'the date the plan ended', required=True)
    if problem:
        return None, problem
    why = body.get('why') or None
    if why is not None and why not in ENDED_WHY:
        return None, 'Why it ended is a new job, retiring, coverage ending, another reason, or blank.'
    start, end = plan_period(plan, session)
    if when < start:
        return None, 'The plan can\'t end before it began.'
    if end and when > end:
        return None, f'The plan already ends on {day(end)}. If that date was entered wrong, correct it instead.'
    if end and when == end:
        return None, f'The plan already ends on {day(end)}.'
    other = _overlaps(session, start, when, skip_id=plan.id)        # H2-5 (an ending only shortens the period)
    if other:
        return None, _overlap_problem(other)
    utt = hs.utter(session, {'statement': 'health_plan_ended', 'plan_id': plan.id, 'ended': when, 'why': why,
                             'note': note})
    op = HealthPlanOperation(plan_id=plan.id, kind='change', seq=_next_seq(session))
    session.add(op)
    session.flush()
    e = HealthPlanPeriodEvent(plan_id=plan.id, field='end', value=when, kind='change', operation_id=op.id,
                              utterance_id=utt.id, reason=why or 'other', note=note)
    session.add(e)
    session.flush()
    return e, None


def remove_plan(session, plan, body):
    """§8 A2, "Remove this plan": a 'removed' status event. Nothing is deleted; the plan is gone for the person and
    kept for the record, with its history."""
    from core import household_statements as hs
    from core.database import HealthPlanStatusEvent
    note, problem = _note(body)
    if problem:
        return None, problem
    if is_removed(session, plan):
        return None, 'This plan is already removed.'
    utt = hs.utter(session, {'statement': 'health_plan_removed', 'plan_id': plan.id, 'note': note})
    e = HealthPlanStatusEvent(plan_id=plan.id, status='removed', note=note, utterance_id=utt.id)
    session.add(e)
    session.flush()
    return e, None


def restore_plan(session, plan, body):
    """§8 A2: a removed plan restored - refused, naming the plan, if its dates would now overlap a current one."""
    from core import household_statements as hs
    from core.database import HealthPlanStatusEvent
    note, problem = _note(body)
    if problem:
        return None, problem
    if not is_removed(session, plan):
        return None, 'This plan isn\'t removed.'
    start, end = plan_period(plan, session)
    other = _overlaps(session, start, end, skip_id=plan.id)
    if other:
        return None, (f'"{other.name}" now covers part of this plan\'s dates, so it can\'t be restored as it is. '
                      'Two plans can\'t cover the same date here.')
    utt = hs.utter(session, {'statement': 'health_plan_restored', 'plan_id': plan.id, 'note': note})
    e = HealthPlanStatusEvent(plan_id=plan.id, status='restored', note=note, utterance_id=utt.id)
    session.add(e)
    session.flush()
    return e, None


def plan_at(session, when):
    """The plan covering a date, from the derived periods of the plans the person has (a removed plan is never one);
    None when no plan covers it. H2-5 keeps it to at most one."""
    when = when.isoformat() if hasattr(when, 'isoformat') else str(when)
    for p in _plans(session):
        a, b = plan_period(p, session)
        if a <= when <= (b or '9999-12-31'):
            return p
    return None


def gaps(session, today=None):
    """§8 A1: time with no plan between plans, and after the last one ended - said, never guessed."""
    today = (today or date.today()).isoformat()
    periods = sorted(plan_period(p, session) for p in _plans(session))
    out = []
    for (a1, b1), (a2, _b2) in zip(periods, periods[1:]):
        if b1 and (date.fromisoformat(b1) + timedelta(days=1)).isoformat() < a2:
            out.append(((date.fromisoformat(b1) + timedelta(days=1)).isoformat(),
                        (date.fromisoformat(a2) - timedelta(days=1)).isoformat()))
    if periods and periods[-1][1] and periods[-1][1] < today:
        out.append(((date.fromisoformat(periods[-1][1]) + timedelta(days=1)).isoformat(), today))
    return [{'from': a, 'to': b, 'sentence': f'{NO_PLAN}: {day(a)} to {day(b)}.'} for a, b in out]


def add_reading(session, plan, body, today=None):
    """P1/P3: what the insurer reports, as typed, with its date. Kept, never edited."""
    from core.database import HealthPlanReading
    if is_removed(session, plan):
        return None, REMOVED_STEP
    today = today or date.today()
    as_of, problem = _date(body.get('as_of') or today.isoformat(), 'the as-of date')
    if problem:
        return None, problem
    if as_of > today.isoformat():
        return None, 'the as-of date is in the future'
    if as_of < plan_period(plan, session)[0]:
        return None, 'the as-of date is before this plan began'
    vals = {}
    for k in ('deductible_met', 'oop_met'):
        vals[k], problem = _num(body.get(k), k.replace('_', ' '))
        if problem:
            return None, problem
    pid = body.get('person_id')            # item 92 N5b: one person's figures in a family plan, or the plan's own
    if pid not in (None, ''):
        from core.database import Person
        p = session.get(Person, int(pid))
        if not p or not p.active:
            return None, 'That person was not found.'
        vals['person_id'] = p.id
    if vals['deductible_met'] is None and vals['oop_met'] is None:
        return None, 'enter at least one figure'
    r = HealthPlanReading(plan_id=plan.id, as_of=as_of, **vals)
    session.add(r)
    session.flush()
    return r, None


def _readings(session, plan_id):
    """The plan's readings as they stand: the current version of each (EOB build Stage 3 §5.2), never a retracted one,
    newest by the insurer's as-of date."""
    return sorted(current_readings(session, plan_id), key=lambda r: (r.as_of, r.id), reverse=True)


# ── EOB build Stage 3 (gw 2.0/EOB_STAGE_3_CALCULATION.md revision 8): reading corrections (§5.2) and the insurer's
# benefit period as the person states it (§5.1). Both are new rows naming what they replace; nothing is edited. ─────────

READING_GONE = 'That reading has been corrected or retracted since; use the current one.'
BENEFIT_ASK = ('When does your insurer start counting your deductible and out-of-pocket again? Enter the dates your '
               'plan uses (for example, Jan 1 to Dec 31), and say where you found them.')
BENEFIT_WHERE = 'It is usually printed in your plan summary (SBC) or your plan document.'
BENEFIT_SOURCES = {'plan_summary': 'from your plan summary', 'id_card': 'from your insurance card',
                   'insurer_letter': 'from a letter from your insurer', 'plan_document': 'from your plan document',
                   'insurer_told_me': 'your insurer told you', 'other': 'from another source'}
BENEFIT_OVERLAP = 'Two benefit periods you entered overlap. Correct one to continue.'


def _superseded(session, model, ref):
    return {r for (r,) in session.query(getattr(model, ref)).filter(getattr(model, ref).isnot(None)).all()}


def current_readings(session, plan_id):
    """Each reading's current version (the end of its chain), leaving out retractions."""
    from core.database import HealthPlanReading
    gone = _superseded(session, HealthPlanReading, 'corrects_reading_id')
    return [r for r in session.query(HealthPlanReading).filter_by(plan_id=plan_id).order_by(HealthPlanReading.id).all()
            if r.id not in gone and r.correction_kind != 'retraction']


def is_current_reading(session, reading_id):
    from core.database import HealthPlanReading
    r = session.get(HealthPlanReading, reading_id)
    return (r is not None and r.correction_kind != 'retraction'
            and reading_id not in _superseded(session, HealthPlanReading, 'corrects_reading_id'))


def _reading_target(session, plan, reading_id):
    from core.database import HealthPlanReading
    if is_removed(session, plan):
        return None, REMOVED_STEP
    try:
        r = session.get(HealthPlanReading, int(reading_id or 0))
    except (TypeError, ValueError):
        r = None
    if r is None or r.plan_id != plan.id:
        return None, 'That reading was not found.'
    if not is_current_reading(session, r.id):
        return None, READING_GONE
    return r, None


def correct_reading(session, plan, reading_id, body, today=None):
    """§5.2: the reading was always this - its figures, or its as-of date if that was mistyped. A new row naming it."""
    from core.database import HealthPlanReading
    old, problem = _reading_target(session, plan, reading_id)
    if problem:
        return None, problem
    note, problem = _note(body)
    if problem:
        return None, problem
    today = today or date.today()
    as_of, problem = _date(body.get('as_of') or old.as_of, 'the as-of date')
    if problem:
        return None, problem
    if as_of > today.isoformat():
        return None, 'the as-of date is in the future'
    if as_of < plan_period(plan, session)[0]:
        return None, 'the as-of date is before this plan began'
    vals = {}
    for k in ('deductible_met', 'oop_met'):
        d, problem = _amount(body.get(k), k.replace('_', ' '))
        if problem:
            return None, problem
        vals[k] = _f(d)
    if vals['deductible_met'] is None and vals['oop_met'] is None:
        return None, 'enter at least one figure'
    row = HealthPlanReading(plan_id=plan.id, person_id=old.person_id, as_of=as_of, corrects_reading_id=old.id,
                            correction_kind='correction', note=note, **vals)
    session.add(row)
    session.flush()
    return row, None


def retract_reading(session, plan, reading_id, body):
    """§5.2: the reading should never have been entered. A new row naming it, with no figures; the original is kept."""
    from core.database import HealthPlanReading
    old, problem = _reading_target(session, plan, reading_id)
    if problem:
        return None, problem
    note, problem = _note(body)
    if problem:
        return None, problem
    row = HealthPlanReading(plan_id=plan.id, person_id=old.person_id, as_of=old.as_of, corrects_reading_id=old.id,
                            correction_kind='retraction', note=note)
    session.add(row)
    session.flush()
    return row, None


def current_benefit_periods(session, plan_id):
    from core.database import HealthPlanBenefitPeriod
    gone = _superseded(session, HealthPlanBenefitPeriod, 'corrects_period_id')
    return [p for p in session.query(HealthPlanBenefitPeriod).filter_by(plan_id=plan_id)
            .order_by(HealthPlanBenefitPeriod.id).all() if p.id not in gone and p.correction_kind != 'retraction']


def is_current_benefit_period(session, period_id):
    from core.database import HealthPlanBenefitPeriod
    p = session.get(HealthPlanBenefitPeriod, period_id)
    return (p is not None and p.correction_kind != 'retraction'
            and period_id not in _superseded(session, HealthPlanBenefitPeriod, 'corrects_period_id'))


def benefit_period_words(p):
    """'You entered: your insurer's benefit period, Jan 1, 2026 - Dec 31, 2026 (from your plan summary).'"""
    src = BENEFIT_SOURCES.get(p.source, '')
    if p.source == 'insurer_told_me' and p.told_on:
        src += f' on {day(p.told_on)}'
    return f"You entered: your insurer's benefit period, {day(p.period_start)} - {day(p.period_end)} ({src})."


def _benefit_fields(body):
    start, problem = _date(body.get('period_start'), 'the start of the benefit period', required=True)
    if problem:
        return None, problem
    end, problem = _date(body.get('period_end'), 'the end of the benefit period', required=True)
    if problem:
        return None, problem
    if start > end:
        return None, 'the benefit period has to start on or before its end'
    src = str(body.get('source') or '').strip()
    if src not in BENEFIT_SOURCES:
        return None, 'say where the dates come from'
    told, problem = _date(body.get('told_on'), 'the date you were told')
    if problem:
        return None, problem
    if src != 'insurer_told_me':
        told = None
    note, problem = _note(body)
    if problem:
        return None, problem
    return {'period_start': start, 'period_end': end, 'source': src, 'told_on': told, 'note': note}, None


def _benefit_overlap(session, plan_id, start, end, skip_id=None):
    return any(p.id != skip_id and p.period_start <= end and start <= p.period_end
               for p in current_benefit_periods(session, plan_id))


def add_benefit_period(session, plan, body):
    """§5.1: the person's statement of the insurer's benefit period, with its source. The code refuses an overlap first,
    for a plain sentence; the database refuses it again (R4-2). Never pre-filled from the plan's dates."""
    from core import household_statements as hs
    from core.database import HealthPlanBenefitPeriod
    if is_removed(session, plan):
        return None, REMOVED_STEP
    f, problem = _benefit_fields(body)
    if problem:
        return None, problem
    if _benefit_overlap(session, plan.id, f['period_start'], f['period_end']):
        return None, 'Those dates overlap a benefit period you already entered for this plan. Correct that one instead.'
    utt = hs.utter(session, {'statement': 'health_plan_benefit_period', 'plan_id': plan.id,
                             **{k: f[k] for k in ('period_start', 'period_end', 'source', 'told_on')}})
    row = HealthPlanBenefitPeriod(plan_id=plan.id, utterance_id=utt.id, **f)
    session.add(row)
    session.flush()
    return row, None


def _period_target(session, plan, period_id):
    from core.database import HealthPlanBenefitPeriod
    if is_removed(session, plan):
        return None, REMOVED_STEP
    try:
        p = session.get(HealthPlanBenefitPeriod, int(period_id or 0))
    except (TypeError, ValueError):
        p = None
    if p is None or p.plan_id != plan.id:
        return None, 'That benefit period was not found.'
    if not is_current_benefit_period(session, p.id):
        return None, 'That benefit period has been corrected or retracted since; use the current one.'
    return p, None


def correct_benefit_period(session, plan, period_id, body):
    from core import household_statements as hs
    from core.database import HealthPlanBenefitPeriod
    old, problem = _period_target(session, plan, period_id)
    if problem:
        return None, problem
    f, problem = _benefit_fields(body)
    if problem:
        return None, problem
    if _benefit_overlap(session, plan.id, f['period_start'], f['period_end'], skip_id=old.id):
        return None, 'Those dates overlap another benefit period you entered for this plan.'
    utt = hs.utter(session, {'statement': 'health_plan_benefit_period_corrected', 'plan_id': plan.id,
                             'corrects': old.id, **{k: f[k] for k in ('period_start', 'period_end', 'source', 'told_on')}})
    row = HealthPlanBenefitPeriod(plan_id=plan.id, utterance_id=utt.id, corrects_period_id=old.id,
                                  correction_kind='correction', **f)
    session.add(row)
    session.flush()
    return row, None


def retract_benefit_period(session, plan, period_id, body):
    from core import household_statements as hs
    from core.database import HealthPlanBenefitPeriod
    old, problem = _period_target(session, plan, period_id)
    if problem:
        return None, problem
    note, problem = _note(body)
    if problem:
        return None, problem
    utt = hs.utter(session, {'statement': 'health_plan_benefit_period_retracted', 'plan_id': plan.id, 'retracts': old.id})
    row = HealthPlanBenefitPeriod(plan_id=plan.id, utterance_id=utt.id, corrects_period_id=old.id,
                                  correction_kind='retraction', note=note)
    session.add(row)
    session.flush()
    return row, None


def _line(label, total, met, as_of):
    """One figure with its working. Unknown stays unknown (P4)."""
    if total is None:
        return f'{label}: not entered.'
    total, met = dec(total), dec(met)            # Stage 2: exact cents (design §12, decision 1)
    if met is None:
        return f'{label}: {money(total)}. Met so far: not entered yet.'
    left = max(Decimal('0.00'), total - met)
    if left == 0:
        return f'{label}: met - {money(met)} of {money(total)}, as of {day(as_of)}.'
    return f'{label}: {money(met)} of {money(total)} met, {money(left)} left, as of {day(as_of)}.'


def _last_health_payment(session, start=None, end=None):
    """The newest health payment on record (by category, or from an HSA / FSA) - for P3's stale-reading fact.
    QA 2026-11-11 E6: within the plan's own dates (a payment after a plan ended can't have moved its figures), and
    never a premium (a premium doesn't count toward the deductible or the out-of-pocket maximum)."""
    from core import health_boundary as hb
    from core.database import Category, Transaction
    is_health = hb.health_rows(session)
    premium = {c.id for c in session.query(Category).all() if 'insurance' in (c.name or '').lower()}
    q = session.query(Transaction).filter(Transaction.type == 'debit')
    if start:
        q = q.filter(Transaction.date >= date.fromisoformat(start))
    if end:
        q = q.filter(Transaction.date <= date.fromisoformat(end))
    for t in q.order_by(Transaction.date.desc()).limit(2000).all():
        if is_health(t) and t.date and t.category_id not in premium:
            return t.date.isoformat()
    return None


def _speaker_names(session, utterance_ids):
    from core.database import Party, Person, Utterance
    ids = {i for i in utterance_ids if i}
    if not ids:
        return {}
    out = {}
    for u in session.query(Utterance).filter(Utterance.id.in_(ids)).all():
        party = session.get(Party, u.origin_party_id)
        person = session.get(Person, party.person_id) if party is not None and party.person_id else None
        out[u.id] = (person.display_name if person else None, (u.asserted_at or '')[:10] or _when(u.recorded_at))
    return out


def _source_words(prov, names):
    """Who supplied it, what supports it, and when it was recorded (spec §3A), in the card's words."""
    if prov is None:
        return None, None
    if prov.origin == 'migrated_legacy':
        return LEGACY_SOURCE, None                 # no invented speaker, no invented date (§7A)
    who, on = names.get(prov.confirming_utterance_id, (None, None))
    if prov.source == 'sbc':
        words = f'From your SBC, confirmed by {who or "you"}.'
    else:
        words = f'Typed by {who or "you"}, from your own documents.'
    return (words + (f' Recorded {day(on)}.' if on else '')), on


def _shown(name, d):
    if d is None:
        return NOT_ENTERED
    if name == 'coinsurance':
        return f'{d.normalize():f}%' if d == d.to_integral() else f'{d:.2f}%'
    return money(d)


def _version_view(session, v):
    """One term version as it was: each figure with its kind, source and recorded date; its copays; call 1's answers.
    A figure with no provenance row is never used (spec §3A): it shows as not entered."""
    prov = _provenance(session, v.id)
    copays = _copays_of(session, v.id)
    names = _speaker_names(session, [r.confirming_utterance_id for r in prov.values()])
    terms = []
    for k in FIGURES:
        p = prov.get(k)
        d = dec(getattr(v, k)) if p is not None else None
        words, on = _source_words(p, names) if d is not None else (None, None)
        terms.append({'name': k, 'label': LABEL[k], 'value': f'{d:.2f}' if d is not None else None,
                      'shown': _shown(k, d), 'kind': PERSON, 'source': words, 'recorded': on, 'teach': TEACH[k]})
    cps = []
    for c in copays:
        p = prov.get(f'copay:{c.id}')
        d = dec(c.amount) if p is not None else None
        words, on = _source_words(p, names) if d is not None else (None, None)
        cps.append({'id': c.id, 'label': c.label, 'value': f'{d:.2f}' if d is not None else None,
                    'shown': _shown('copay', d), 'kind': PERSON, 'source': words, 'recorded': on,
                    'deductible_takes_all': c.deductible_takes_all,
                    'answer': ANSWERS.get(c.deductible_takes_all, NOT_SAID)})
    return {'id': v.id, 'seq': v.seq, 'recorded': _when(v.recorded_at), 'reason': v.reason, 'note': v.note,
            'kind': 'correction' if v.reason else 'entered', 'tier': v.tier or '', 'terms': terms, 'copays': cps}


def plan_state(session, plan, today=None):
    from core.database import HealthPlanTermVersion
    today = today or date.today()
    start, end = plan_period(plan, session)
    v = current_terms(session, plan.id)
    view = _version_view(session, v) if v else None
    used = {t['name']: (float(t['value']) if t['value'] is not None else None) for t in view['terms']} if view else {}
    allreads = _readings(session, plan.id)
    reads = [r for r in allreads if r.person_id is None]           # the plan's own figures
    mine = [r for r in allreads if r.person_id is not None]        # item 92 N5b: per person, in a family plan
    # The newest reading of each figure: a later reading may give only one of the two.
    ded = next(((r.deductible_met, r.as_of) for r in reads if r.deductible_met is not None), (None, None))
    oop = next(((r.oop_met, r.as_of) for r in reads if r.oop_met is not None), (None, None))
    lines = [_line('Deductible', used.get('deductible'), *ded),
             _line('Out-of-pocket maximum', used.get('oop_max'), *oop)]
    if reads:
        lines.append('From your insurer, as you entered it. Groundwork doesn\'t work these out from your spending.')
    notes = []
    if v and (v.previous_deductible is not None or v.previous_oop_max is not None):
        was = [f'deductible {money(v.previous_deductible)}' if v.previous_deductible is not None and v.previous_deductible != v.deductible else '',
               f'out-of-pocket maximum {money(v.previous_oop_max)}' if v.previous_oop_max is not None and v.previous_oop_max != v.oop_max else '']
        was = [w for w in was if w]
        if was:
            on = v.recorded_at.date()     # item 109: recorded in the computer's own local time
            notes.append(f'Corrected on {day(on.isoformat())}: it was {" and ".join(was)} before (you said the new figure was always right).')
    newest = max([d for d in (ded[1], oop[1]) if d] or [None]) if reads else None
    last_paid = _last_health_payment(session, start, end)
    if newest and last_paid and last_paid > newest:
        notes.append(f'Your last reading is from {day(newest)}; you\'ve paid health bills since then, on or before '
                     f'{day(last_paid)}. Groundwork doesn\'t guess how they changed these figures.')
    people = []
    if mine:
        from core.database import Person
        names = {p.id: p.display_name for p in session.query(Person).all()}
        for pid in sorted({r.person_id for r in mine}, key=lambda i: names.get(i, '').lower()):
            rs = [r for r in mine if r.person_id == pid]
            pd = next(((r.deductible_met, r.as_of) for r in rs if r.deductible_met is not None), (None, None))
            po = next(((r.oop_met, r.as_of) for r in rs if r.oop_met is not None), (None, None))
            bits = ([f'{money(pd[0])} toward the deductible as of {day(pd[1])}'] if pd[0] is not None else []) \
                + ([f'{money(po[0])} toward the out-of-pocket maximum as of {day(po[1])}'] if po[0] is not None else [])
            people.append({'person_id': pid, 'name': names.get(pid, ''), 'deductible_met': pd[0], 'oop_met': po[0],
                           'line': f'{names.get(pid, "")}: ' + ', '.join(bits) + ' (from your insurer).'})
    if v and v.tier == 'family' and not people:
        notes.append('Per-person amounts: none entered yet. Your insurer shows them member by member.')
    if end:
        reset = date.fromisoformat(end) + timedelta(days=1)
        days = (reset - today).days
        if days >= 0:
            notes.append(f'These figures start over on {day(reset.isoformat())} ({days} day{"s" if days != 1 else ""}).')
    else:
        notes.append('The plan year\'s end isn\'t entered, so when these figures start over isn\'t known.')
    earlier = [_version_view(session, x) for x in session.query(HealthPlanTermVersion).filter_by(plan_id=plan.id)
               .order_by(HealthPlanTermVersion.seq.desc()).all()[1:]]
    return {'id': plan.id, 'name': plan.name, 'from': start, 'to': end,
            'tier': v.tier if v else '', 'deductible': used.get('deductible'), 'oop_max': used.get('oop_max'),
            'coinsurance': used.get('coinsurance'),
            'deductible_met': ded[0], 'oop_met': oop[0], 'lines': lines + [p['line'] for p in people], 'notes': notes,
            'people': people,
            'readings': [{'id': r.id, 'deductible_met': r.deductible_met, 'oop_met': r.oop_met, 'as_of': r.as_of,
                          'corrected': bool(r.corrects_reading_id)} for r in reads],
            'benefit_periods': [{'id': p.id, 'start': p.period_start, 'end': p.period_end, 'source': p.source,
                                 'told_on': p.told_on, 'words': benefit_period_words(p)}
                                for p in current_benefit_periods(session, plan.id)],
            'benefit_ask': BENEFIT_ASK, 'benefit_where': BENEFIT_WHERE, 'benefit_sources': BENEFIT_SOURCES,
            'heading': HEADING, 'terms': view['terms'] if view else [], 'copays': view['copays'] if view else [],
            'recorded': view['recorded'] if view else None, 'earlier_versions': earlier,
            'period_history': period_history(session, plan),
            'current': start <= today.isoformat() <= (end or '9999-12-31')}


def states(session, today=None):
    today = today or date.today()
    plans = sorted(_plans(session), key=lambda p: p.id, reverse=True)
    plans.sort(key=lambda p: plan_period(p, session)[0], reverse=True)           # stable: newest id first on a tie
    out = [plan_state(session, p, today) for p in plans]
    cur = plan_at(session, today)
    removed = []
    for p in _plans(session, removed=True):              # §8 A2: gone for the person, kept for the record
        if is_removed(session, p):
            a, b = plan_period(p, session)
            removed.append({'id': p.id, 'name': p.name, 'from': a, 'to': b, 'history': period_history(session, p)})
    return {'plans': out, 'current': next((p for p in out if cur is not None and p['id'] == cur.id), None),
            'help': HELP, 'heading': HEADING, 'teach': TEACH, 'call_1': CALL_1, 'gaps': gaps(session, today),
            'removed': removed, 'ended_why': ENDED_WHY}


def export_rows(session):
    """P8: the plans for an export, only when the health box is ticked. A removed plan is not one of them (§8 A2)."""
    plans = _plans(session)
    plans.sort(key=lambda p: plan_period(p, session)[0])
    return [dict(plan_state(session, p), lines=None, notes=None) for p in plans]
