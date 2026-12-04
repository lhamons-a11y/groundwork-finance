"""The EOB check, Stage 1: EOB records (gw 2.0/EOB_CHECK_AND_INQUIRY.md §2, §2.1, §2.2, revision 4; build design
gw 2.0/EOB_BUILD_DESIGN.md §3; Stage 1 authorised by Rob 2026-11-27, limited to design §3, §9 and s329).

    lines           one or more per insurer statement, every figure as printed and as the person typed it; blank is
                    unknown, never 0
    links (§2.1)    Groundwork suggests bills by service dates; only the person links. Links are events, never edited;
                    the current link is the newest event per pair. No comparison before a confirmed link
    compare_bill    the bill's amount against the sum of "your share" on its confirmed linked lines
    reconcile       one line's own arithmetic, C1-C3, tolerance $0.00, only for the supported structure; a mismatch
                    first assumes a typing mistake, and the person may confirm the figures were typed as printed

What this module never does (HEALTH_LINE.md §1-§3, the design's three protections, §0):
- It never says what anyone owes, that anyone erred or was overcharged, or that a claim was processed correctly. Every
  finding is one of the fixed phrases of spec §0.1, each in its own case only.
- It judges no medical code, no need for care and no coverage. A line's status is the person's word.
- It changes no figure, no amount owed and no other page. It writes only its own rows: lines, link events and
  confirmations, each the person's utterance, each kept and never edited (core/database.IMMUTABLE_HEALTH_TABLES).
- It imports no network, mail or messaging library, and sends nothing. Only the screen reads its results
  (s329 checks that no other module imports it).

Every figure it returns carries its kind (HEALTH_LINE.md §3.9; design §2): person, document, calculated or verified.
Arithmetic is Decimal: each stored amount is read as Decimal(str(value)) and compared exactly (design §12, decision 1).
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from core.hsa_fsa import money as _money

# ── The four kinds of information (HEALTH_LINE.md §3.9), each with the words the screen shows ─────────────────────────
PERSON, DOCUMENT, CALCULATED, VERIFIED = 'person', 'document', 'calculated', 'verified'
KINDS = (PERSON, DOCUMENT, CALCULATED, VERIFIED)
KIND_WORDS = {PERSON: 'You said', DOCUMENT: 'Your EOB shows', CALCULATED: 'Calculated from the figures you entered',
              VERIFIED: 'Official source, checked'}

# ── The fixed findings (spec §0.1), verbatim. Each appears only in its own case ────────────────────────────────────────
MATCH = 'These records match.'                                      # two person-confirmed records agree to the cent
WITHIN_ROUNDING = 'Within rounding.'                                # Stage 3 only (a calculated figure); never in Stage 1
DONT_MATCH = "These records don't match."                           # person-confirmed records contain a difference
DONT_RECONCILE = "These figures don't reconcile."                   # one line's supported arithmetic is inconsistent
NOT_ENOUGH = "I don't have enough information to compare them."     # required information or a confirmed link missing
CANT_CHECK_CLAIM = "Groundwork can't check this claim."             # Stage 3 only
CANT_CHECK_FIGURES = "Groundwork can't check these figures."        # the structure isn't one the rules support
FINDINGS = (MATCH, WITHIN_ROUNDING, DONT_MATCH, DONT_RECONCILE, NOT_ENOUGH, CANT_CHECK_CLAIM, CANT_CHECK_FIGURES)

# The sentences each case uses (spec §2.1, §2.2), built only from the findings above
RECONCILE = 'These figures reconcile.'
RECONCILE_NOTE = 'That shows the figures are consistent, not that the claim was processed correctly.'
AS_ENTERED = "These figures don't reconcile as entered: {working}. Check them against your EOB."
AS_PRINTED = ("These figures don't reconcile as printed on your EOB. You may want to ask your insurer to review "
              "them.")
UNSUPPORTED = CANT_CHECK_FIGURES[:-1] + ": this EOB line includes amounts the reconciliation doesn't cover."
NOT_LINKED = NOT_ENOUGH[:-1] + ": this EOB line isn't linked to a bill yet."
NO_LINES_LINKED = NOT_ENOUGH[:-1] + ': no EOB line is linked to this bill yet.'
NO_SHARE = NOT_ENOUGH[:-1] + ': a linked EOB line has no "your share" entered.'
ONLY_CORRECTED = NOT_ENOUGH[:-1] + ': the linked EOB lines are all on statements a later one corrects.'
CANDIDATES_ASK = "These bills have service dates that include this EOB line's. Which does it belong to?"
NONE_OF_THESE = 'None of these'
NO_CANDIDATES = "No bill on record has service dates that match this EOB line. You can still identify which bill it's for."
NO_DATES = "This EOB line has no service dates, so no bill is suggested. You can still say which bill it's for."
# HEALTH_LINE.md §3 rule 7: wherever Groundwork calculates or compares
NOTICE = ('Groundwork does arithmetic on the figures you entered, and it can make mistakes. Check the result against '
          'your EOB and your plan documents before you rely on it.')

# ── The line's fields, with the label that fixes what the person types (spec §2.2) ──────────────────────────────────
FIGURES = (
    ('billed', 'Billed'), ('allowed', 'Allowed'), ('provider_discount', 'Provider discount'), ('plan_paid', 'Plan paid'),
    ('your_share', 'Your share'), ('deductible', 'Deductible'), ('copay', 'Copay'), ('coinsurance', 'Coinsurance'),
    ('other_insurance_paid', 'Other insurance paid'), ('not_covered', 'Not covered'),
    ('deductible_left', 'Deductible left'), ('oop_left', 'Out-of-pocket left'),
)
LABEL = dict(FIGURES)
NETWORKS = {'in': 'In network', 'out': 'Out of network', 'not_shown': 'Network not shown'}
STATUSES = ('processed', 'denied', 'adjusted', 'corrected', 'unknown')
UNSUPPORTED_AMOUNTS = ('other_insurance_paid', 'not_covered')
# Every figure is taken signed, as printed: a reversal or an adjustment line prints negative amounts (Rob 2026-11-27).
# The two exceptions are the plan's running totals: what is left of the deductible and of the out-of-pocket maximum is a
# balance the EOB reports, never a reversal amount, and Stage 3 reads it as D and O - a negative one would be a typing
# slip carried into a calculation, so it is refused there only.
UNSIGNED_FIGURES = ('deductible_left', 'oop_left')

# C1-C3 (spec §2.2): (name, total field, part fields), each run only when every field in it is entered
CHECKS = (
    ('C1', 'allowed', ('plan_paid', 'your_share')),
    ('C2', 'billed', ('allowed', 'provider_discount')),
    ('C3', 'your_share', ('deductible', 'copay', 'coinsurance')),
)
TOLERANCE = Decimal('0.00')       # ruled 2026-11-26: printed figures added together, with no rounding step
CENT = Decimal('0.01')


def money(d):
    """A signed amount as the screen shows it: -$120.00 for a reversal, $120.00 otherwise. Display only - every
    comparison works on the signed Decimal itself (Rob 2026-11-27: "the arithmetic must work on the signed figures")."""
    d = Decimal(str(d))
    return ('-' + _money(-d)) if d < 0 else _money(d)


def _dec(v):
    """A stored amount as an exact Decimal, through str (design §12, decision 1). None stays None: unknown."""
    return None if v is None else Decimal(str(v))


def _day(iso):
    try:
        return date.fromisoformat(str(iso)[:10])
    except (TypeError, ValueError):
        return None


def _iso(v):
    d = _day(v) if v else None
    return d.isoformat() if d else None


def _says(iso):
    d = _day(iso)
    return d.strftime('%b %d, %Y').replace(' 0', ' ') if d else ''


def _text(v, n):
    t = ' '.join(str(v or '').split())[:n]
    return t or None


def figure(name, value, kind, label=None, source=None):
    """One figure as the screen shows it: its value to the cent, its kind, and the words that say where it came from."""
    assert kind in KINDS
    q = value.quantize(CENT)
    return {'name': name, 'label': label or LABEL.get(name, name), 'value': f'{q:.2f}', 'shown': money(q), 'kind': kind,
            'source': source or KIND_WORDS[kind]}


def _parse_amount(raw, label, signed=True):
    """(Decimal or None, problem). Blank is unknown. Entry is refused beyond two decimal places (design §12, 1). A minus
    sign is taken as printed - an EOB prints a reversal or an adjustment as a negative amount (Rob 2026-11-27) - except
    where `signed` is False (UNSIGNED_FIGURES)."""
    if raw is None or str(raw).strip() == '':
        return None, None
    try:
        d = Decimal(str(raw).strip().replace(',', '').replace('$', ''))
    except (InvalidOperation, ValueError):
        return None, f'{label}: enter the amount as printed, for example 125.40.'
    if not d.is_finite():
        return None, f'{label}: enter the amount as printed, for example 125.40.'
    if d.as_tuple().exponent < -2:
        return None, f'{label}: enter it to the cent, with at most two decimal places.'
    if d < 0 and not signed:
        return None, f'{label}: enter the amount as printed, without a minus sign.'
    return d, None


# ── Lines ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def add_line(session, body):
    """{statement_id, claim_number, service_from, service_to, <figures>, network, status, appeal_where, appeal_how,
    appeal_deadline, appeal_runs_from}: one line of an insurer statement, as the person typed it. (line, problem)."""
    from core import household_statements as hs
    from core import medical_bills as mb
    from core.database import EobLine, MedicalBillStatement
    note, problem = mb.note_of(body)
    if problem:
        return None, problem
    corrects = None
    kind = body.get('correction_kind') or None
    if body.get('corrects_line_id') not in (None, ''):       # §8 A3: an Edit is a new line naming the one it replaces
        corrects = _line(session, body.get('corrects_line_id'))
        if corrects is None:
            return None, 'That EOB line was not found.'
        if session.query(EobLine).filter_by(corrects_line_id=corrects.id).first() is not None:
            return None, 'That line was edited already. Edit its latest version instead.'
        if kind not in mb.CORRECTION_KINDS:
            return None, 'Say whether this fixes what was typed, or comes from an updated EOB.'
        body = dict(body, statement_id=corrects.statement_id)        # C1: a line's versions share its EOB statement
        for k in ('claim_number', 'service_from', 'service_to', 'network', 'status', 'appeal_where', 'appeal_how',
                  'appeal_deadline', 'appeal_runs_from'):
            if k not in body:                       # what the edit didn't touch is carried from the version it replaces
                body[k] = getattr(corrects, k)
    elif kind is not None:
        return None, 'Say which line this edit replaces.'
    try:
        st = session.get(MedicalBillStatement, int(body.get('statement_id') or 0))
    except (TypeError, ValueError):
        st = None
    if st is None:
        return None, 'That statement was not found.'
    if st.source != 'insurer':
        return None, "EOB lines go on an insurer's explanation of benefits."
    vals = {}
    for name, label in FIGURES:
        d, problem = _parse_amount(body.get(name), label, signed=name not in UNSIGNED_FIGURES)
        if problem:
            return None, problem
        vals[name] = d
    network = body.get('network') or None
    if network is not None and network not in NETWORKS:
        return None, 'Network is in, out, or not shown on the EOB.'
    status = body.get('status') or None
    if status is not None and status not in STATUSES:
        return None, 'Status is processed, denied, adjusted, corrected or unknown, as you would describe it.'
    sf, stt = _iso(body.get('service_from')), _iso(body.get('service_to'))
    if sf and stt and stt < sf:
        return None, 'The service dates are the wrong way round.'
    fields = {'claim_number': _text(body.get('claim_number'), 60), 'service_from': sf, 'service_to': stt,
              'network': network, 'status': status, 'appeal_where': _text(body.get('appeal_where'), 200),
              'appeal_how': _text(body.get('appeal_how'), 200), 'appeal_deadline': _iso(body.get('appeal_deadline')),
              'appeal_runs_from': _text(body.get('appeal_runs_from'), 120)}
    utt = hs.utter(session, {'statement': 'typed_eob_line', 'statement_id': st.id, **fields,
                             **{k: (f'{v:.2f}' if v is not None else None) for k, v in vals.items()},
                             **({'corrects_line_id': corrects.id, 'correction_kind': kind} if corrects else {}),
                             **({'note': note} if note else {})})
    line = EobLine(statement_id=st.id, typed_utterance_id=utt.id, **fields,
                   corrects_line_id=corrects.id if corrects else None, correction_kind=kind, note=note,
                   **{k: (float(v) if v is not None else None) for k, v in vals.items()})
    session.add(line)
    session.flush()
    return line, None


def _line(session, line_or_id):
    from core.database import EobLine
    if isinstance(line_or_id, EobLine):
        return line_or_id
    try:
        return session.get(EobLine, int(line_or_id or 0))
    except (TypeError, ValueError):
        return None


def _span(a, b):
    a, b = _day(a), _day(b)
    if a is None and b is None:
        return None
    return (a or b, b or a)


# ── Links (§2.1): suggested by dates, established only by the person ────────────────────────────────────────────────

def candidates(session, line):
    """The provider bills whose service dates contain this line's. Dates suggest; they never establish."""
    from core.database import MedicalBillStatement
    line = _line(session, line)
    want = _span(line.service_from, line.service_to) if line else None
    if want is None:
        return []
    out = []
    for b in session.query(MedicalBillStatement).filter_by(source='provider').order_by(MedicalBillStatement.id).all():
        have = _span(b.service_from, b.service_to)
        if have and have[0] <= want[0] and want[1] <= have[1]:
            out.append(b)
    return out


def _events(session, line_id=None, bill_id=None, as_of=None):
    from core.database import EobLink
    q = session.query(EobLink)
    if line_id is not None:
        q = q.filter(EobLink.eob_line_id == line_id)
    if bill_id is not None:
        q = q.filter(EobLink.bill_statement_id == bill_id)
    if as_of is not None:
        q = q.filter(EobLink.id <= int(as_of))
    return q.order_by(EobLink.id).all()


def _chain_maps(session, model, ref):
    """(root of each id, current version of each id) for a table whose rows may name the one they replace (§8 A3)."""
    rows = session.query(model.id, getattr(model, ref)).all()
    parent = {i: r for i, r in rows}
    child = {r: i for i, r in rows if r}
    root, cur = {}, {}
    for i in parent:
        x = i
        while parent.get(x):
            x = parent[x]
        root[i] = x
        y = i
        while y in child:
            y = child[y]
        cur[i] = y
    return root, cur


def line_versions(session):
    from core.database import EobLine
    return _chain_maps(session, EobLine, 'corrects_line_id')


def statement_versions(session):
    from core.database import MedicalBillStatement
    return _chain_maps(session, MedicalBillStatement, 'corrects_statement_id')


def current_links(session, line_id=None, bill_id=None, as_of=None):
    """The links that stand: the newest event per (line, bill) pair, where it says linked. `as_of` (a link event's id)
    gives the links as they stood then, so an earlier comparison can be read again.

    EOB build Stage 2 §8 A3: links follow the current version - of the line and of the bill. A pair is the line's whole
    chain of versions and the bill's; each standing link is returned for the current version of both."""
    from types import SimpleNamespace
    lroot, lcur = line_versions(session)
    broot, bcur = statement_versions(session)
    want_l = lroot.get(int(line_id)) if line_id is not None else None
    want_b = broot.get(int(bill_id)) if bill_id is not None else None
    newest = {}
    for e in _events(session, None, None, as_of):
        key = (lroot.get(e.eob_line_id, e.eob_line_id), broot.get(e.bill_statement_id, e.bill_statement_id))
        if (want_l is not None and key[0] != want_l) or (want_b is not None and key[1] != want_b):
            continue
        newest[key] = e
    return [SimpleNamespace(id=e.id, linked=e.linked, eob_line_id=lcur.get(k[0], k[0]),
                            bill_statement_id=bcur.get(k[1], k[1]), utterance_id=e.utterance_id)
            for k, e in sorted(newest.items(), key=lambda kv: kv[1].id) if e.linked]


def link(session, line_id, bill_statement_id, linked=True):
    """The person's word that the line is (or is no longer) for this provider bill: a new event, never an edit."""
    from core import household_statements as hs
    from core.database import EobLink, MedicalBillStatement
    line = _line(session, line_id)
    if line is None:
        return None, 'That EOB line was not found.'
    try:
        bill = session.get(MedicalBillStatement, int(bill_statement_id or 0))
    except (TypeError, ValueError):
        bill = None
    if bill is None or bill.source != 'provider':
        return None, "An EOB line is linked to a provider's bill."
    standing = bool(current_links(session, line.id, bill.id))
    if standing == bool(linked):
        if linked:
            return line, None
        return None, "That EOB line isn't linked to that bill."
    utt = hs.utter(session, {'statement': 'eob_line_for_bill' if linked else 'eob_line_not_for_bill',
                             'eob_line_id': line.id, 'bill_statement_id': bill.id})
    session.add(EobLink(eob_line_id=line.id, bill_statement_id=bill.id, linked=bool(linked), utterance_id=utt.id))
    session.flush()
    return line, None


def unlink(session, line_id, bill_statement_id):
    return link(session, line_id, bill_statement_id, linked=False)


def _corrected_ids(session):
    """Statements a later statement names as the one it corrects: kept, but no longer current (spec §2, R1).
    EOB build Stage 2 §8 A3: a typing fix of an EOB statement's own entry is the same document, so the lines on the
    version it fixed still count (they belong to it); only a new document - or a Stage 1 correction - replaces them."""
    from core.database import MedicalBillStatement
    sts = {s.id: s for s in session.query(MedicalBillStatement).all()}
    out = set()
    for s in sts.values():
        if s.corrects_statement_id and s.correction_kind != 'typing_fix':
            x = sts.get(s.corrects_statement_id)
            while x is not None:              # everything before a new document is replaced
                out.add(x.id)
                x = sts.get(x.corrects_statement_id)
    return out


def compare_bill(session, bill_statement_id, as_of=None):
    """Spec §2.1: the bill's amount against the sum of "your share" on its confirmed linked lines - "These records
    match." to the cent, otherwise "These records don't match.", with both figures and the lines. Only confirmed links
    count; lines on a statement a later one corrects are kept but not counted. Changes nothing."""
    from core.database import EobLine, MedicalBillStatement
    _broot, bcur = statement_versions(session)
    bill = session.get(MedicalBillStatement, bcur.get(int(bill_statement_id), int(bill_statement_id)))
    out = {'bill_statement_id': bill.id, 'finding': None, 'sentence': None, 'figures': [], 'lines': [],
           'not_counted': [], 'as_of': as_of}
    links = current_links(session, bill_id=bill.id, as_of=as_of)
    if not links:
        out['finding'], out['sentence'] = NOT_ENOUGH, NO_LINES_LINKED
        return out
    corrected = _corrected_ids(session)
    lines = [session.get(EobLine, e.eob_line_id) for e in links]
    counted = [x for x in lines if x.statement_id not in corrected]
    for x in lines:
        if x.statement_id in corrected:
            st = session.get(MedicalBillStatement, x.statement_id)
            out['not_counted'].append({'line_id': x.id, 'sentence': (
                f'Not counted: the line from the explanation of benefits dated {_says(st.statement_date)}, which a '
                f'later one corrects.')})
    for x in counted:
        share = _dec(x.your_share)
        out['lines'].append({'line_id': x.id, 'claim_number': x.claim_number,
                             'your_share': figure('your_share', share, DOCUMENT) if share is not None else None})
    if not counted:
        out['finding'], out['sentence'] = NOT_ENOUGH, ONLY_CORRECTED
        return out
    if any(x.your_share is None for x in counted):
        out['finding'], out['sentence'] = NOT_ENOUGH, NO_SHARE
        return out
    asked = _dec(bill.amount)
    total = sum((_dec(x.your_share) for x in counted), Decimal('0'))
    out['figures'] = [figure('bill_amount', asked, DOCUMENT, 'The bill asks for', 'The bill shows'),
                      figure('lines_total', total, CALCULATED,
                             'Your share on the linked EOB lines' if len(counted) > 1 else 'Your share on the linked EOB line')]
    if asked == total:
        out['finding'] = out['sentence'] = MATCH
    else:
        out['finding'] = DONT_MATCH
        out['figures'].append(figure('difference', asked - total, CALCULATED, 'The bill less the linked lines'))
        out['sentence'] = (f'{DONT_MATCH} The bill asks for {money(asked)}. Your share on the linked EOB '
                           f'line{"s" if len(counted) > 1 else ""} comes to {money(total)}.')
    return out


# ── Reconciliation (§2.2): one line's own arithmetic ────────────────────────────────────────────────────────────────

def _confirmed(session, line_id):
    from core.database import EobLineConfirmation
    return session.query(EobLineConfirmation).filter_by(eob_line_id=line_id, kind='typed_as_printed').first() is not None


def _working(name, total, parts, vals):
    words = {k: LABEL[k].lower() for k in LABEL}
    s = sum((vals[p] for p in parts), Decimal('0'))
    joined = ' plus '.join(f'{words[p]} {money(vals[p])}' for p in parts)
    return f'{words[total]} {money(vals[total])}, but {joined} is {money(s)}'


def reconcile(session, line):
    """C1-C3, each run only when every field in it is entered; tolerance $0.00; the supported structure only. Returns
    {outcome, finding, sentence, note, checks, confirmed_as_printed, can_confirm}. Changes nothing."""
    line = _line(session, line)
    vals = {k: _dec(getattr(line, k)) for k, _l in FIGURES}
    confirmed = _confirmed(session, line.id)
    out = {'line_id': line.id, 'outcome': None, 'finding': None, 'sentence': None, 'note': None, 'checks': [],
           'confirmed_as_printed': confirmed, 'can_confirm': False}
    if line.status == 'denied' or any(vals[k] is not None and vals[k] != 0 for k in UNSUPPORTED_AMOUNTS):
        out.update(outcome='unsupported', finding=CANT_CHECK_FIGURES, sentence=UNSUPPORTED)
        return out
    off = []
    for name, total, parts in CHECKS:
        fields = (total,) + parts
        row = {'check': name, 'equation': f'{LABEL[total]} = ' + ' + '.join(LABEL[p] for p in parts)}
        if any(vals[f] is None for f in fields):
            row.update(outcome='missing', finding=NOT_ENOUGH, sentence=NOT_ENOUGH,
                       missing=[LABEL[f] for f in fields if vals[f] is None])
        else:
            s = sum((vals[p] for p in parts), Decimal('0'))
            row['figures'] = [figure(f, vals[f], DOCUMENT) for f in fields] + [
                figure(f'{name.lower()}_sum', s, CALCULATED, ' + '.join(LABEL[p] for p in parts))]
            diff = vals[total] - s                  # signed: never a magnitude (Rob 2026-11-27)
            if -TOLERANCE <= diff <= TOLERANCE:
                row.update(outcome='reconcile', finding=RECONCILE, sentence=RECONCILE)
            else:
                row['figures'].append(figure(f'{name.lower()}_difference', diff, CALCULATED,
                                             f'{LABEL[total]} less the sum'))
                row.update(outcome='mismatch', finding=DONT_RECONCILE, working=_working(name, total, parts, vals),
                           sentence=AS_ENTERED.format(working=_working(name, total, parts, vals)))
                off.append(row['working'])
        out['checks'].append(row)
    if off:
        if confirmed:
            out.update(outcome='mismatch_as_printed', finding=DONT_RECONCILE, sentence=AS_PRINTED)
        else:
            out.update(outcome='mismatch', finding=DONT_RECONCILE, sentence=AS_ENTERED.format(working='; '.join(off)),
                       can_confirm=True)
    elif any(r['outcome'] == 'reconcile' for r in out['checks']):
        out.update(outcome='reconcile', finding=RECONCILE, sentence=RECONCILE, note=RECONCILE_NOTE)
    else:
        out.update(outcome='not_enough', finding=NOT_ENOUGH, sentence=NOT_ENOUGH)
    return out


def confirm(session, line_id):
    """Spec §2.2 outcome 2: the person's word that the figures were typed as printed. Kept with the line; it changes no
    figure."""
    from core import household_statements as hs
    from core.database import EobLineConfirmation
    line = _line(session, line_id)
    if line is None:
        return None, 'That EOB line was not found.'
    r = reconcile(session, line)
    if r['confirmed_as_printed']:
        return line, None
    if r['outcome'] != 'mismatch':
        return None, "There's nothing to confirm: only figures that don't reconcile as entered are confirmed."
    utt = hs.utter(session, {'statement': 'eob_typed_as_printed', 'eob_line_id': line.id})
    session.add(EobLineConfirmation(eob_line_id=line.id, kind='typed_as_printed', utterance_id=utt.id))
    session.flush()
    return line, None


# ── What the screen shows ────────────────────────────────────────────────────────────────────────────────────────────

def _bill_ref(session, b):
    from core.database import MedicalBillAccount, MedicalProvider
    a = session.get(MedicalBillAccount, b.account_id)
    p = session.get(MedicalProvider, a.provider_id) if a else None
    svc = _span(b.service_from, b.service_to)
    when = (f', service {_says(svc[0].isoformat())}' + (f' to {_says(svc[1].isoformat())}' if svc[1] != svc[0] else '')
            if svc else '')
    return {'id': b.id, 'account_id': b.account_id, 'provider': p.name if p else '',
            'line': f'{p.name if p else "Bill"}: the bill dated {_says(b.statement_date)}, {money(_dec(b.amount))}{when}'}


def line_history(session, line):
    """§8 A3/A5: a line's versions in words, oldest first, each with its kind and note; None for a line never edited and
    with no note."""
    from core.database import EobLine
    chain, x = [line], line
    while x.corrects_line_id:
        x = session.get(EobLine, x.corrects_line_id)
        if x is None:
            break
        chain.insert(0, x)
    if len(chain) == 1 and not line.note:
        return None
    day_of = lambda r: _says(r.recorded_at.date().isoformat()) if r.recorded_at else ''
    share = lambda r: money(_dec(r.your_share)) if r.your_share is not None else 'not entered'
    parts = [f'Your share typed as {share(chain[0])} on {day_of(chain[0])}' + (f": '{chain[0].note}'" if chain[0].note else '')]
    for r in chain[1:]:
        q = f": '{r.note}'" if r.note else ''
        if r.correction_kind == 'typing_fix':
            parts.append(f'fixed to {share(r)} on {day_of(r)} (typing fix, as you said){q}')
        else:
            parts.append(f'replaced from the updated EOB, {share(r)}, on {day_of(r)} (new document, as you said){q}')
    return '; '.join(parts) + '.'


def line_view(session, line):
    """One line with its figures (each with its kind), its reconciliation, its candidates and its links."""
    from core.database import MedicalBillStatement
    line = _line(session, line)
    figs = [figure(k, _dec(getattr(line, k)), DOCUMENT) for k, _l in FIGURES if getattr(line, k) is not None]
    printed = [{'label': lbl, 'text': getattr(line, k), 'kind': DOCUMENT, 'source': KIND_WORDS[DOCUMENT]}
               for k, lbl in (('claim_number', 'Claim number'), ('appeal_where', 'Where to appeal'),
                              ('appeal_how', 'How to appeal'), ('appeal_runs_from', 'The deadline runs from'))
               if getattr(line, k)]
    if line.appeal_deadline:
        printed.append({'label': 'Appeal deadline, as printed', 'text': _says(line.appeal_deadline), 'kind': DOCUMENT,
                        'source': KIND_WORDS[DOCUMENT]})
    if line.network:
        printed.append({'label': 'Network', 'text': NETWORKS[line.network], 'kind': DOCUMENT,
                        'source': KIND_WORDS[DOCUMENT]})
    svc = _span(line.service_from, line.service_to)
    cands = candidates(session, line)
    links = current_links(session, line.id)
    linked_ids = [e.bill_statement_id for e in links]
    return {
        'id': line.id, 'statement_id': line.statement_id, 'history': line_history(session, line),
        'note': line.note, 'values': {k: (f'{_dec(getattr(line, k)):.2f}' if getattr(line, k) is not None else None)
                                      for k, _l in FIGURES},
        'service': [line.service_from, line.service_to],
        'service_text': (f'Service {_says(svc[0].isoformat())}' + (f' to {_says(svc[1].isoformat())}' if svc[1] != svc[0] else '')
                         if svc else 'No service dates entered'),
        'figures': figs, 'printed': printed,
        'status': ({'text': line.status, 'kind': PERSON, 'source': KIND_WORDS[PERSON]} if line.status else None),
        'reconciliation': reconcile(session, line),
        'candidates': [{**_bill_ref(session, b), 'linked': b.id in linked_ids} for b in cands],
        'candidates_sentence': CANDIDATES_ASK if cands else (NO_DATES if svc is None else NO_CANDIDATES),
        'none_of_these': NONE_OF_THESE,
        'linked': [_bill_ref(session, session.get(MedicalBillStatement, i)) for i in linked_ids],
        'comparison': ([compare_bill(session, i) for i in linked_ids] if linked_ids
                       else [{'bill_statement_id': None, 'finding': NOT_ENOUGH, 'sentence': NOT_LINKED, 'figures': [],
                              'lines': [], 'not_counted': [], 'as_of': None}]),
    }


def listing(session, statement_id=None):
    """Every insurer statement's lines (or one statement's), the bills a line may be linked to, and the notice."""
    from core.database import EobLine, MedicalBillStatement
    q = session.query(EobLine)
    if statement_id is not None:
        q = q.filter(EobLine.statement_id == int(statement_id))
    by = {}
    lroot, lcur = line_versions(session)
    sroot, scur = statement_versions(session)
    corrected = _corrected_ids(session)
    for x in q.order_by(EobLine.id).all():
        if lcur.get(x.id, x.id) != x.id:
            continue                       # §8 A3: the screen shows the current version; its history names the rest
        # a typing fix of the EOB statement's own entry is the same document: its lines show under the current version
        sid = x.statement_id if x.statement_id in corrected else scur.get(x.statement_id, x.statement_id)
        by.setdefault(str(sid), []).append(line_view(session, x))
    bills = [_bill_ref(session, b) for b in session.query(MedicalBillStatement).filter_by(source='provider')
             .order_by(MedicalBillStatement.statement_date, MedicalBillStatement.id).all()]
    return {'lines': by, 'bills': bills, 'notice': NOTICE, 'kinds': KIND_WORDS,
            'fields': [{'name': k, 'label': lbl} for k, lbl in FIGURES], 'statuses': list(STATUSES),
            'networks': NETWORKS}


# ══ EOB build Stage 3: the calculation (gw 2.0/EOB_STAGE_3_CALCULATION.md revision 8; spec in force
# EOB_CHECK_AND_INQUIRY.md §4; design approved and build authorised by Rob 2026-12-03, decision record Parts 18-19) ═══
#
# check() works out, on read, what the plan terms the person entered give for one EOB line's "your share", and compares
# it with the EOB. It writes nothing, not even a cache (§8). Only the screen's route reads it.
#
# The arithmetic (§7): every input becomes a whole number - cents, or basis points for coinsurance - by its exact
# integer ratio, or the check stops; a value that isn't exactly whole cents is refused, never rounded (R7-1, R8-1). All
# arithmetic is on Python integers: no Decimal arithmetic and no Decimal context anywhere (R7-2). The one rounding is
# the coinsurance product, by an integer division rounding half up; the rounded cents are what later steps use and what
# the screen shows, so the working shown is the arithmetic.

METHODS = {1: 'Copay', 2: 'Deductible, then coinsurance', 3: 'Deductible, then copay', 4: 'Copay plus coinsurance'}
NEEDS_D = (2, 3)
NEEDS_K = (1, 3, 4)
NEEDS_C = (2, 4)

S3_MATCH = 'These records match: your explanation of benefits agrees with the plan terms you entered.'
S3_ROUNDING = ('Within rounding. Your explanation of benefits is within one cent of the plan terms you entered ({y} '
               'against {x}), which rounding can explain.')
S3_MISMATCH = ("These records don't match. Your explanation of benefits says your share is {y}. The plan terms you "
               'entered work out to {x} - a {z} difference. Here is how each was worked out.')
CANT = CANT_CHECK_CLAIM[:-1] + ': '
ABOVE_ALLOWED = 'This is more than the allowed amount on your EOB.'
CAP_WORDS = ('Capped at the out-of-pocket maximum your policy states ({m}, as you entered it). {o} left before this '
             'claim, from {src}.')
CALL3 = ('Do you confirm both: no other claim came in between this reading and this service, and your insurer made no '
         'adjustments, reversals or other changes to these running totals?')

# R4-1: the history sentence's wording, by version. Append-only: a published template is never edited or removed, and
# new wording is a new number used only by new choices. s331 pins a fingerprint of every template here.
HISTORY_FORMATS = {
    1: ("On {when} you chose method {method} ({method_name}) against {plan}'s terms recorded {terms_on} "
        "({terms}){copay}{reading}."),
}
HISTORY_FORMAT = max(HISTORY_FORMATS)


class NotWholeCents(ValueError):
    pass


def exact_units(value, scale=100):
    """A stored figure as a whole number of 1/scale units, exactly, or NotWholeCents. §7 step 1 (R8-1): Decimal(str(v))
    - exact, and independent of any Decimal context - then the Decimal's own integer ratio (never the float's), integer
    multiplication and an exact-division test. No Decimal arithmetic, so no precision setting can round it."""
    if value is None:
        return None
    v = Decimal(str(value))
    if not v.is_finite():
        raise NotWholeCents(str(value))
    n, d = v.as_integer_ratio()
    if (n * scale) % d:
        raise NotWholeCents(str(value))
    return (n * scale) // d


def cents(value):
    return exact_units(value, 100)


def basis_points(value):
    """Coinsurance as hundredths of a percent: 12.5 -> 1250. Two decimal places at most, 0 to 100%."""
    bp = exact_units(value, 100)
    if bp is not None and not 0 <= bp <= 10000:
        raise NotWholeCents(str(value))
    return bp


def half_up(n, d=10000):
    """n / d rounded half up, for n >= 0, in integers: (2n + d) // 2d."""
    assert n >= 0 and d > 0
    return (2 * n + d) // (2 * d)


def show(c):
    """Integer cents as the screen shows them (display only)."""
    sign, c = ('-', -c) if c < 0 else ('', c)       # display of the sign only; no comparison uses this
    return f'{sign}${c // 100:,}.{c % 100:02d}'


def show_bp(bp):
    whole, frac = divmod(bp, 100)
    return f'{whole}%' if frac == 0 else f'{whole}.{frac:02d}'.rstrip('0') + '%'


def compute(method, A, D=None, O=None, K=None, c=None, call1=None):
    """The arithmetic of §7 on whole numbers: A, D, O, K in cents, c in basis points. Returns {'share', 'steps',
    'rounded'} or {'stop': sentence}. Every step is (label, working, cents); share = min(share0, O)."""
    for v in (A, D, O, K, c):
        assert v is None or type(v) is int
    if O is None:
        return {'stop': NOT_ENOUGH[:-1] + ': Missing: the out-of-pocket left before this claim.'}
    if (method in NEEDS_D and D is not None and D < 0) or O < 0:
        return {'stop': CANT + 'a remaining balance is below zero.'}          # a defensive guard only (§7, R6-1)
    steps, rounded = [], False
    if method == 1:
        share0 = K
        steps.append(('Copay', f'K = {show(K)}', K))
    elif method == 2:
        d = min(A, D)
        x = A - d
        p = half_up(x * c)
        rounded = True
        share0 = d + p
        steps += [('Deductible part', f'the smaller of {show(A)} and {show(D)} = {show(d)}', d),
                  ('After the deductible', f'{show(A)} - {show(d)} = {show(x)}', x),
                  ('Coinsurance', f'{show_bp(c)} of {show(x)} = {show(p)} (rounded once, half up, to the cent)', p),
                  ('Share before the cap', f'{show(d)} + {show(p)} = {show(share0)}', share0)]
    elif method == 3:
        if D < A:
            share0 = D + K
            steps.append(('Share before the cap', f'deductible left {show(D)} + copay {show(K)} = {show(share0)}', share0))
        elif call1 == 'waived':
            share0 = A
            steps.append(('Share before the cap', f'the deductible takes all of {show(A)}; the copay is waived', share0))
        elif call1 == 'still_due':
            share0 = A + K
            steps.append(('Share before the cap', f'{show(A)} + copay {show(K)}, still due = {show(share0)}', share0))
        else:
            return {'stop': CANT + "its benefit isn't one of the methods it calculates (whether the copay is still due "
                                   "when the deductible takes all of it isn't said)."}
    elif method == 4:
        if K > A:
            return {'stop': CANT + 'the copay is more than the allowed amount.'}
        x = A - K
        p = half_up(x * c)
        rounded = True
        share0 = K + p
        steps += [('After the copay', f'{show(A)} - {show(K)} = {show(x)}', x),
                  ('Coinsurance', f'{show_bp(c)} of {show(x)} = {show(p)} (rounded once, half up, to the cent)', p),
                  ('Share before the cap', f'{show(K)} + {show(p)} = {show(share0)}', share0)]
    else:
        return {'stop': CANT + "its benefit isn't one of the methods it calculates."}
    share = min(share0, O)
    steps.append(('Share', f'the smaller of {show(share0)} and {show(O)} left = {show(share)}', share))
    return {'share': share, 'share0': share0, 'steps': steps, 'rounded': rounded, 'capped': share < share0}


# ── The choice: what it was made against, and whether it still describes the record (§3, §4) ───────────────────────

def _root_line(session, line):
    from core.database import EobLine
    x = line
    while x.corrects_line_id:
        x = session.get(EobLine, x.corrects_line_id)
    return x


def current_line(session, line):
    _root, cur = line_versions(session)
    from core.database import EobLine
    return session.get(EobLine, cur.get(line.id, line.id))


def current_choice(session, root_line_id):
    from core.database import EobCheckChoice
    rows = session.query(EobCheckChoice).filter_by(root_line_id=root_line_id).order_by(EobCheckChoice.id).all()
    replaced = {r.corrects_choice_id for r in rows if r.corrects_choice_id}
    ends = [r for r in rows if r.id not in replaced]
    return ends[-1] if ends else None


def _dates(line):
    a, b = _day(line.service_from), _day(line.service_to)
    if a is None and b is None:
        return None
    return sorted({(a or b).isoformat(), (b or a).isoformat()})


def _plan_for(session, line):
    """(plan, problem) - the one plan whose derived period covers every service date; a removed plan never (§2)."""
    from core import health_plan as hp
    days = _dates(line)
    if not days:
        return None, NOT_ENOUGH[:-1] + ': Missing: the service dates.'
    plans = [hp.plan_at(session, d) for d in days]
    if any(p is None for p in plans):
        removed = any(hp.is_removed(session, p) and all(hp.plan_period(p, session)[0] <= d <= (hp.plan_period(p, session)[1] or '9999-12-31') for d in days)
                      for p in hp._plans(session, removed=True))
        if removed:
            return None, CANT + 'only a plan you removed covers these dates.'
        return None, CANT + 'no plan on record covers these dates.'
    if len({p.id for p in plans}) > 1:
        return None, CANT + 'its service dates span two plans.'
    return plans[0], None


def _not_checked(session, line):
    """§6: the cases the methods don't describe, each named."""
    vals = {k: _dec(getattr(line, k)) for k, _l in FIGURES}
    if line.status == 'denied':
        return CANT + 'it was denied.'
    if line.status in ('adjusted', 'corrected'):
        return CANT + f'it is marked {line.status}; the methods don\'t describe reversals or adjustments.'
    if any(v is not None and v < 0 for v in vals.values()):
        return CANT + 'it has a negative figure; the methods don\'t describe reversals or adjustments.'
    if line.network != 'in':
        return CANT + ('it is out of network.' if line.network == 'out' else 'its network isn\'t shown as in network.')
    if any(vals[k] is not None and vals[k] != 0 for k in UNSUPPORTED_AMOUNTS):
        return CANT + "it includes amounts the methods don't describe (paid by other insurance, or outside the plan's benefits)."
    r = reconcile(session, line)
    if r['outcome'] in ('mismatch', 'mismatch_as_printed'):
        return CANT + "its figures don't reconcile, so the EOB's own arithmetic doesn't hold."
    return None


def _first_service(line):
    return _dates(line)[0]


def applicable_readings(session, plan, line, period):
    """§4: the current plan-level readings inside the benefit period with every service date, dated strictly before
    the first service date, latest as_of first. Only as_of is used - never the date a reading was typed in."""
    from core import health_plan as hp
    first, days = _first_service(line), _dates(line)
    if period is None or not all(period.period_start <= d <= period.period_end for d in days):
        return []
    rs = [r for r in hp.current_readings(session, plan.id)
          if r.person_id is None and period.period_start <= r.as_of <= period.period_end and r.as_of < first]
    return sorted(rs, key=lambda r: (r.as_of, r.id), reverse=True)


def _period_for(session, plan, line):
    """(the one current benefit period containing every service date, problem)."""
    from core import health_plan as hp
    days = _dates(line)
    ps = hp.current_benefit_periods(session, plan.id)
    for a in ps:
        for b in ps:
            if a.id < b.id and a.period_start <= b.period_end and b.period_start <= a.period_end:
                return None, hp.BENEFIT_OVERLAP
    inside = [p for p in ps if all(p.period_start <= d <= p.period_end for d in days)]
    return (inside[0] if inside else None), None


def _still_applies(session, choice, line, plan):
    """§4: (True, None) or (False, sentence naming what changed)."""
    from core import health_plan as hp
    from core.database import HealthPlanReading, HealthPlanTermVersion
    cur = hp.current_terms(session, choice.plan_id)
    if cur is None or cur.id != choice.term_version_id:
        was = session.get(HealthPlanTermVersion, choice.term_version_id)
        return False, (f"Your plan's terms changed after you chose (terms recorded {_says(was.recorded_at.date().isoformat())}"
                       f", now {_says(cur.recorded_at.date().isoformat())}). Choose again against the current terms."
                       if cur is not None and was is not None else "Your plan's terms changed after you chose. Choose again.")
    if plan is None or plan.id != choice.plan_id:
        return False, 'The plan you chose against no longer covers these dates.'
    if choice.eob_line_id != line.id:
        return False, 'This EOB line was edited after you chose. Choose again for the current version.'
    if choice.reading_id is not None:
        if not hp.is_current_reading(session, choice.reading_id):
            r = session.get(HealthPlanReading, choice.reading_id)
            nxt = session.query(HealthPlanReading).filter_by(corrects_reading_id=r.id).first()
            word = 'retracted' if nxt is not None and nxt.correction_kind == 'retraction' else 'corrected'
            return False, f'The insurer reading you chose was {word} after you chose. Choose again.'
        if not hp.is_current_benefit_period(session, choice.benefit_period_id):
            return False, 'The benefit period you entered was changed after you chose. Choose again.'
        period, problem = _period_for(session, plan, line)
        if problem:
            return False, problem
        if period is None or period.id != choice.benefit_period_id:
            return False, 'The benefit period you entered was changed after you chose. Choose again.'
        app = applicable_readings(session, plan, line, period)
        if not app or all(r.id != choice.reading_id for r in app):
            r = session.get(HealthPlanReading, choice.reading_id)
            return False, (f"Your insurer's reading as of {_says(r.as_of)} isn't from before this service. Choose again."
                           if r.as_of >= _first_service(line) else
                           'Your insurer reading and this service are not in the same benefit period you entered. '
                           'Choose again.')
        if len([r for r in app if r.as_of == app[0].as_of]) > 1:
            return False, (f'Two readings from your insurer are dated as of {_says(app[0].as_of)}. Correct or retract one '
                           'to continue.')
        if app[0].id != choice.reading_id:
            return False, (f"Your insurer's reading as of {_says(app[0].as_of)} is closer to this service than the one "
                           'you chose. Choose which reading to use.')
    return True, None


def history_sentence(session, choice):
    """§3, R3-4, R4-1: rebuilt only from the choice's own references - every one a write-once row - in the wording its
    history_format names. Never from the plan's current state."""
    from core import health_plan as hp
    from core.database import (HealthPlan, HealthPlanBenefitPeriod, HealthPlanCopay, HealthPlanReading,
                               HealthPlanTermVersion)
    v = session.get(HealthPlanTermVersion, choice.term_version_id)
    plan = session.get(HealthPlan, choice.plan_id)
    prov = hp._provenance(session, v.id)
    bits = []
    for k, label in (('deductible', 'deductible'), ('oop_max', 'out-of-pocket maximum'), ('coinsurance', 'coinsurance')):
        val = getattr(v, k)
        if val is not None and k in prov:
            bits.append(f'{label} {show_bp(basis_points(val)) if k == "coinsurance" else show(cents(val))}')
    copay = ''
    if choice.copay_id:
        k = session.get(HealthPlanCopay, choice.copay_id)
        copay = f', copay "{k.label}" ' + (show(cents(k.amount)) if k.amount is not None else 'not entered')
    reading = ''
    if choice.reading_id:
        r = session.get(HealthPlanReading, choice.reading_id)
        p = session.get(HealthPlanBenefitPeriod, choice.benefit_period_id)
        reading = (f", using your insurer's reading as of {_says(r.as_of)} and the benefit period you entered, "
                   f"{_says(p.period_start)} - {_says(p.period_end)} ({hp.BENEFIT_SOURCES.get(p.source, '')})")
    return HISTORY_FORMATS[choice.history_format].format(
        when=_says(choice.recorded_at.date().isoformat()), method=choice.method, method_name=METHODS[choice.method],
        plan=plan.name, terms_on=_says(v.recorded_at.date().isoformat()), terms=', '.join(bits) or 'no figures entered',
        copay=copay, reading=reading)


def choice_history(session, root_line_id):
    from core.database import EobCheckChoice
    return [{'id': c.id, 'sentence': history_sentence(session, c), 'note': c.note}
            for c in session.query(EobCheckChoice).filter_by(root_line_id=root_line_id).order_by(EobCheckChoice.id).all()]


def _options(session, line, plan):
    """What the person chooses from: the methods, the current version's copays, and the readings usable under §5.3 -
    each with its as-of date. Suggestions come only from the plan's own terms; nothing is applied until confirmed."""
    from core import health_plan as hp
    v = hp.current_terms(session, plan.id)
    prov = hp._provenance(session, v.id) if v else {}
    copays = [{'id': k.id, 'label': k.label, 'amount': show(cents(k.amount)) if k.amount is not None else None,
               'answer': hp.ANSWERS.get(k.deductible_takes_all, hp.NOT_SAID)}
              for k in (hp._copays_of(session, v.id) if v else []) if f'copay:{k.id}' in prov]
    has_c = v is not None and v.coinsurance is not None and 'coinsurance' in prov
    suggest = 1 if (len(copays) == 1 and not has_c) else (2 if (has_c and not copays) else None)
    period, problem = _period_for(session, plan, line)
    reads = applicable_readings(session, plan, line, period) if period else []
    return {'methods': [{'method': m, 'name': n} for m, n in METHODS.items()], 'suggested': suggest,
            'copays': copays, 'term_version_id': v.id if v else None, 'plan': plan.name,
            'benefit_period': ({'id': period.id, 'words': hp.benefit_period_words(period)} if period else None),
            'benefit_problem': problem or (None if period else
                                           "Groundwork can't use your insurer's reading for this claim until you enter "
                                           "your insurer's benefit period."),
            # only the applicable reading (§4): the latest current one before the service, in the benefit period
            'readings': [{'id': r.id, 'as_of': r.as_of, 'deductible_met': r.deductible_met, 'oop_met': r.oop_met}
                         for r in reads[:1]],
            'call3': CALL3}


def choose(session, line_id, body):
    """§3: the person's choice, kept with what it was made against. A choice for a line that already has one corrects
    it (a new row naming it); the old one is never touched. Returns (choice, problem)."""
    from core import household_statements as hs
    from core import health_plan as hp
    from core.database import EobCheckChoice, HealthPlanCopay
    line = _line(session, line_id)
    if line is None:
        return None, 'That EOB line was not found.'
    line = current_line(session, line)
    plan, problem = _plan_for(session, line)
    if problem:
        return None, problem
    v = hp.current_terms(session, plan.id)
    if v is None:
        return None, 'Enter your plan\'s terms first.'
    try:
        method = int(body.get('method') or 0)
    except (TypeError, ValueError):
        method = 0
    if method not in METHODS:
        return None, 'Choose the method your benefits summary gives for this service.'
    copay_id = body.get('copay_id') or None
    if method in NEEDS_K:
        k = session.get(HealthPlanCopay, int(copay_id)) if str(copay_id or '').isdigit() else None
        if k is None or k.term_version_id != v.id:
            return None, 'Choose the copay, by name, from your plan\'s current terms.'
        copay_id = k.id
    else:
        copay_id = None
    reading_id = body.get('reading_id') or None
    period_id = None
    if reading_id:
        period, problem = _period_for(session, plan, line)
        if problem:
            return None, problem
        if period is None:
            return None, ("Groundwork can't use your insurer's reading for this claim until you enter your insurer's "
                          "benefit period.")
        app = applicable_readings(session, plan, line, period)
        if not app or int(reading_id) != app[0].id:
            return None, 'Choose the latest reading from before this service, in the same benefit period.'
        if len([r for r in app if r.as_of == app[0].as_of]) > 1:
            return None, (f'Two readings from your insurer are dated as of {_says(app[0].as_of)}. Correct or retract '
                          'one to continue.')
        if body.get('call3_confirmed') is not True:
            return None, 'Confirm both conditions to use the reading, or leave the reading out.'
        reading_id, period_id = app[0].id, period.id
    note = _text(body.get('note'), 500)
    root = _root_line(session, line)
    prior = current_choice(session, root.id)
    utt = hs.utter(session, {'statement': 'eob_check_choice', 'eob_line_id': line.id, 'method': method,
                             'term_version_id': v.id, 'copay_id': copay_id, 'reading_id': reading_id,
                             'benefit_period_id': period_id, 'call3_confirmed': bool(reading_id)})
    row = EobCheckChoice(eob_line_id=line.id, root_line_id=root.id, plan_id=plan.id, term_version_id=v.id,
                         copay_id=copay_id, method=method, reading_id=reading_id, benefit_period_id=period_id,
                         call3_confirmed=bool(reading_id), history_format=HISTORY_FORMAT, note=note,
                         utterance_id=utt.id, corrects_choice_id=prior.id if prior else None)
    session.add(row)
    session.flush()
    return row, None


def _figure3(label, c, kind, source):
    return {'label': label, 'value': f'{c // 100}.{c % 100:02d}' if c >= 0 else None, 'shown': show(c), 'kind': kind,
            'source': source}


def check(session, line_id):
    """The check for one EOB line (§1-§7), worked out on read. Writes nothing. Returns a dict with `status`:
    'not_checked' | 'missing' | 'choose' | 'choose_again' | 'checked'."""
    from core import health_plan as hp
    from core.database import HealthPlanBenefitPeriod, HealthPlanCopay, HealthPlanReading, HealthPlanTermVersion
    line = _line(session, line_id)
    if line is None:
        return None
    line = current_line(session, line)
    root = _root_line(session, line)
    out = {'line_id': line.id, 'notice': NOTICE, 'history': choice_history(session, root.id), 'status': None,
           'sentence': None, 'figures': [], 'steps': [], 'finding': None}

    def stop(status, sentence, finding=CANT_CHECK_CLAIM):
        out.update(status=status, sentence=sentence, finding=finding)
        return out
    problem = _not_checked(session, line)
    if problem:
        return stop('not_checked', problem)
    if line.allowed is None:
        return stop('missing', NOT_ENOUGH[:-1] + ': Missing: the allowed amount.', NOT_ENOUGH)
    if line.your_share is None:
        return stop('missing', NOT_ENOUGH[:-1] + ': Missing: your share on the EOB.', NOT_ENOUGH)
    plan, problem = _plan_for(session, line)
    if problem:
        if current_choice(session, root.id) is not None:            # §4 condition 2: the choice no longer applies
            return stop('choose_again', 'The plan you chose against no longer covers these dates. ' + problem, None)
        return stop('not_checked' if problem.startswith(CANT) else 'missing', problem,
                    CANT_CHECK_CLAIM if problem.startswith(CANT) else NOT_ENOUGH)
    out['plan'] = {'id': plan.id, 'name': plan.name, 'period': list(hp.plan_period(plan, session))}
    choice = current_choice(session, root.id)
    if choice is None:
        out['options'] = _options(session, line, plan)
        return stop('choose', 'Choose the method your benefits summary gives for this service.', None)
    ok, why = _still_applies(session, choice, line, plan)
    if not ok:
        out['options'] = _options(session, line, plan)
        return stop('choose_again', why, None)
    v = session.get(HealthPlanTermVersion, choice.term_version_id)
    prov = hp._provenance(session, v.id)
    names = hp._speaker_names(session, [r.confirming_utterance_id for r in prov.values()])

    def term(name):
        p = prov.get(name)
        if p is None:
            return None, None
        return p, hp._source_words(p, names)[0]
    figs, missing = [], []
    try:
        A, Y = cents(line.allowed), cents(line.your_share)
        figs += [_figure3('Allowed', A, DOCUMENT, KIND_WORDS[DOCUMENT]), _figure3('Your share on the EOB', Y, DOCUMENT,
                                                                               KIND_WORDS[DOCUMENT])]
        K = c = call1 = D = O = M = None
        if choice.method in NEEDS_K:
            k = session.get(HealthPlanCopay, choice.copay_id)
            p, words = term(f'copay:{k.id}')
            if p is None or k.amount is None:
                missing.append(f'the copay "{k.label}"')
            else:
                K = cents(k.amount)
                figs.append(_figure3(f'Copay: {k.label}', K, PERSON, words))
            call1 = k.deductible_takes_all
        if choice.method in NEEDS_C:
            p, words = term('coinsurance')
            if p is None or v.coinsurance is None:
                missing.append('the coinsurance')
            else:
                c = basis_points(v.coinsurance)
                figs.append({'label': 'Coinsurance', 'value': show_bp(c), 'shown': show_bp(c), 'kind': PERSON,
                             'source': words})
        reading = session.get(HealthPlanReading, choice.reading_id) if choice.reading_id else None
        period = session.get(HealthPlanBenefitPeriod, choice.benefit_period_id) if choice.benefit_period_id else None

        def from_reading(total_name, total_label, met_name, met_label, left_label):
            """R5-1/R6-1: a reading's figure, tested against its own total only when it is the source of the balance."""
            if reading is None:
                missing.append(left_label + ' before this claim')
                return None
            p, words = term(total_name)
            total = getattr(v, total_name)
            met = getattr(reading, met_name)
            if p is None or total is None:
                missing.append(f'your plan\'s {total_label}')
                return None
            if met is None:
                missing.append(f'{met_label} on your insurer\'s reading as of {_says(reading.as_of)}')
                return None
            T, Mt = cents(total), cents(met)
            if Mt > T:
                raise _Stop(CANT + f"your insurer's reading as of {_says(reading.as_of)} shows {show(Mt)} of the "
                                   f"{total_label} met, more than the {show(T)} {total_label} you entered.")
            figs.append(_figure3(f'Your plan\'s {total_label}', T, PERSON, words))
            figs.append(_figure3(met_label.capitalize(), Mt, PERSON,
                                 f"Your insurer's reading as of {_says(reading.as_of)}, as you entered it"))
            return T - Mt
        rsrc = (f"Worked out from your insurer's reading as of {_says(reading.as_of)} and your plan's figures"
                if reading else None)
        if choice.method in NEEDS_D:
            if line.deductible_left is not None:
                D = cents(line.deductible_left)
                figs.append(_figure3('Deductible left before this claim', D, DOCUMENT, KIND_WORDS[DOCUMENT]))
            else:
                D = from_reading('deductible', 'deductible', 'deductible_met', 'deductible met', 'the deductible left')
                if D is not None:
                    figs.append(_figure3('Deductible left before this claim', D, CALCULATED, rsrc))
        if line.oop_left is not None:
            O = cents(line.oop_left)
            o_src = 'your EOB'
            figs.append(_figure3('Out-of-pocket left before this claim', O, DOCUMENT, KIND_WORDS[DOCUMENT]))
        else:
            O = from_reading('oop_max', 'out-of-pocket maximum', 'oop_met', 'out-of-pocket met', 'the out-of-pocket left')
            o_src = f"your insurer's reading of {_says(reading.as_of)}" if reading else None
            if O is not None:
                figs.append(_figure3('Out-of-pocket left before this claim', O, CALCULATED, rsrc))
        if v.oop_max is not None and 'oop_max' in prov:
            M = cents(v.oop_max)
    except NotWholeCents:
        return stop('not_checked', CANT + "a figure as stored isn't a whole number of cents, and Groundwork won't "
                                          "round it.")
    except _Stop as e:
        return stop('not_checked', str(e))
    out['figures'] = figs
    out['method'] = {'method': choice.method, 'name': METHODS[choice.method]}
    if reading is not None:
        out['benefit_period'] = hp.benefit_period_words(period)
    if missing:
        return stop('missing', NOT_ENOUGH[:-1] + ': Missing: ' + '; '.join(missing) + '.', NOT_ENOUGH)
    r = compute(choice.method, A, D=D, O=O, K=K, c=c, call1=call1)
    if 'stop' in r:
        return stop('not_checked' if r['stop'].startswith(CANT) else 'missing', r['stop'],
                    CANT_CHECK_CLAIM if r['stop'].startswith(CANT) else NOT_ENOUGH)
    diff = Y - r['share']                    # signed (Rob 2026-11-27): EOB minus the calculation
    size = -diff if diff < 0 else diff
    x, y, z = show(r['share']), show(Y), show(size)
    if size == 0:
        finding, sentence = MATCH, S3_MATCH
    elif size == 1:
        finding, sentence = WITHIN_ROUNDING, S3_ROUNDING.format(y=y, x=x)
    else:
        finding, sentence = DONT_MATCH, S3_MISMATCH.format(y=y, x=x, z=z)
    out['options'] = _options(session, line, plan)          # to change the choice: a new one, naming this one
    out.update(status='checked', finding=finding, sentence=sentence, share=r['share'], share_shown=x,
               difference=diff, difference_shown=show(diff),
               steps=[{'label': s[0], 'working': s[1], 'shown': show(s[2]), 'cents': s[2]} for s in r['steps']],
               above_allowed=ABOVE_ALLOWED if r['share0'] > A else None,
               cap=(CAP_WORDS.format(m=show(M) if M is not None else 'not entered', o=show(O), src=o_src)
                    if r['capped'] else None),
               method_note=('Method 1 and method 4 apply no deductible; method 4 applies coinsurance to the amount '
                            'after the copay.' if choice.method in (1, 4) else None),
               terms_recorded=_says(v.recorded_at.date().isoformat()))
    return out


class _Stop(Exception):
    pass
