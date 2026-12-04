"""EOB build Stage 4 - the inquiry card (gw 2.0/EOB_STAGE_4_INQUIRY_CARD.md revision 7, design approved and build
authorised by Rob 2026-12-03, decision record Parts 21-22). core/inquiry.py, its routes under /api/medical-bills, the
inquiry_cards and inquiry_card_links tables and their rules. All release-blocking.

    Q1 offered only on a mismatch of more than one cent, either way   Q9  a kept card is exactly as kept (renderer alone)
    Q2 one persistent button, no notifications, no offer state        Q9a the message kept once, never in the snapshot
    Q3 the four figures, kinds and steps                              Q10 one state, all or nothing; the fingerprint
    Q4 the suggestion, blanks, Copy, Groundwork's own words               by values; the token's contract
    Q5 every line's deadline status                                   Q11 repeated clicks
    Q6 free help; Q6a directory versions preserved                    Q12 the message's privacy, by trying
    Q7 nothing sent                                                   Q13 the person's words, kept and safe; Q13a signs
    Q8 the tables' rules, atomic at every step, the real SQL order    Q14 print view; Q15 the Stage 5 boundary

THE HONEST BOUNDARY (Rob's condition): the triggers protect the records against application mistakes and ordinary
access paths. They do not protect against a determined person with direct control of the database file. Nothing here
lifts a trigger: the section runs on its own disposable copy of the gate's database, discarded whole.
"""
import hashlib
import io
import json
import logging
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import date

MARK = 'QZ4-MARKER'
# The approved fingerprints of every published free-help directory version (spec §5.2, S4-16). Adding a version means
# adding its fingerprint here, with its verification record, in a change Rob approves.
DIRECTORY_FINGERPRINTS = {1: 'a44e453bb38236568e026b215b4ae772aef4190199423ba2c88bedd8ed4a5f7e'}
OWN_WORDS = re.compile(r"\bow(e|ed|es|ing)\b|\berror\b|\bwrong\b|overcharg|\bcovered\b|should have|my policy says|"
                       r"\bdeadline\b|\blaw\b|\bappeal\b", re.I)

UPGRADE = r"""
import json, os, sqlite3, sys
sys.path.insert(0, os.getcwd())
fixture, mode = sys.argv[1], sys.argv[2]
sql = open(fixture, encoding='utf-8').read()
version = sql.splitlines()[0].split(': ', 1)[1].strip()
from core import database as d
con = sqlite3.connect(str(d.DB_PATH))
con.executescript(sql)
con.execute("INSERT INTO app_settings (key, value) VALUES ('schema_version', ?)", (version,))
import migrate as _m
con.execute("INSERT INTO app_settings (key, value) VALUES (?, '1')", (_m._CLOCK_FLAG,))
if mode == 'blocked':        # something already holds the card table's name: its protections can't be installed
    con.execute('CREATE VIEW inquiry_cards AS SELECT 1 AS id')
con.commit(); con.close()
import migrate
out = {}
try:
    migrate.run_migration_if_needed()
except Exception as e:
    out['error'] = [type(e).__name__, str(e)]
con = sqlite3.connect(str(d.DB_PATH))
out['objects'] = sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master"))
refused = {}
def tryit(name, q):
    try:
        con.execute(q); con.commit(); refused[name] = None
    except sqlite3.DatabaseError as e:
        con.rollback(); refused[name] = str(e)[:80]
if 'error' not in out:
    # one genuine provider card and link row on the upgraded database, by raw SQL, so the triggers have rows to guard
    W = "'2026-12-03 10:00:00'"
    con.execute("INSERT INTO parties (id) VALUES (900)")
    con.execute("INSERT INTO medical_providers (id, name) VALUES (900, 'S332 Upgrade Clinic')")
    con.execute("INSERT INTO medical_bill_accounts (id, provider_id) VALUES (900, 900)")
    con.execute(f"INSERT INTO utterances (id, origin_party_id, asserted_at, recorded_at, content) VALUES (900, 900, "
                f"'2026-12-03', {W}, '{{}}')")
    con.execute(f"INSERT INTO medical_bill_statements (id, account_id, source, statement_date, amount) VALUES "
                f"(900, 900, 'provider', '2026-01-01', 500.0)")
    con.execute(f"INSERT INTO medical_bill_statements (id, account_id, source, statement_date, amount) VALUES "
                f"(901, 900, 'insurer', '2026-01-02', 400.0)")
    con.execute("INSERT INTO eob_lines (id, statement_id, your_share, typed_utterance_id) VALUES (900, 901, 400.0, 900)")
    con.execute("INSERT INTO eob_links (id, eob_line_id, bill_statement_id, linked, utterance_id) VALUES (900, 900, 900, 1, 900)")
    act = json.dumps({'statement': 'inquiry_card_action_recorded', 'kind': 'provider', 'action': 'saved',
                      'source_id': 900, 'has_message': False})
    con.execute(f"INSERT INTO utterances (id, origin_party_id, asserted_at, recorded_at, content) VALUES (901, 900, "
                f"'2026-12-03', {W}, ?)", (act,))
    con.execute("INSERT INTO inquiry_cards (id, kind, bill_statement_id, snapshot_version, directory_version, snapshot, "
                "action, request_id, utterance_id) VALUES (900, 'provider', 900, 1, 1, '{}', 'saved', 'upgrade-0001', 901)")
    con.execute("INSERT INTO inquiry_card_links (card_id, link_event_id, eob_line_id) VALUES (900, 900, 900)")
    con.commit()
    out['rows'] = [con.execute('SELECT COUNT(*) FROM inquiry_cards').fetchone()[0],
                   con.execute('SELECT COUNT(*) FROM inquiry_card_links').fetchone()[0]]
    t1, t2 = 'inquiry_' + 'cards', 'inquiry_' + 'card_links'
    tryit('card_update', f'UPDATE {t1} SET action = action')
    tryit('card_delete', f'DELETE FROM {t1}')
    tryit('link_update', f'UPDATE {t2} SET card_id = card_id')
    tryit('link_delete', f'DELETE FROM {t2}')
    tryit('bad_card', "INSERT INTO inquiry_cards (kind, snapshot_version, directory_version, snapshot, action, "
          "request_id, utterance_id) VALUES ('other', 1, 1, '{}', 'saved', 'abcdefgh1', 1)")
out['refused'] = refused
con.close()
print(json.dumps(out))
"""


def run(ctx):
    from core import database as db
    from smoke_sections._disposable_db import disposable_database
    gate_path = db.DB_PATH
    with disposable_database(ctx.TMP) as copy_path:
        _run(ctx, gate_path)
    ctx.check('s332 the disposable database is gone and the app points at the gate\'s database again',
              not copy_path.exists() and db.DB_PATH == gate_path)


def _run(ctx, gate_path):
    check, c, H, HJ, BASE = ctx.check, ctx.c, ctx.H, ctx.HJ, ctx.BASE
    import server
    from core import agent_hands as ah, database as db, eob, health_boundary as hb, health_plan as hp, inquiry as iq
    from core.database import AppSetting, InquiryCard, Person, db_session
    post = lambda path, body: c.post(path, headers=HJ, data=json.dumps(body))
    data = lambda r: (r.get_json() or {}).get('data')
    errtext = lambda r: (r.get_json() or {}).get('error') or ''

    def raw(q, *a):
        con = sqlite3.connect(str(db.DB_PATH))
        try:
            return [tuple(r) for r in con.execute(q, a)]
        finally:
            con.close()

    def raw_try(q, *a):
        con = sqlite3.connect(str(db.DB_PATH))
        try:
            con.execute(q, a)
            con.commit()
            return None
        except sqlite3.DatabaseError as e:
            return str(e)
        finally:
            con.close()

    def dump():
        con = sqlite3.connect(str(db.DB_PATH))
        try:
            return '\n'.join(con.iterdump())
        finally:
            con.close()

    def counts():
        return tuple(raw(f'SELECT COUNT(*) FROM {t}')[0][0] for t in ('inquiry_cards', 'inquiry_card_links', 'utterances'))

    y = date.today().year - 3
    Y = lambda md: f'{y}-{md}'
    with db_session() as s:
        s.query(AppSetting).filter_by(key='speaker_person_id').delete()
        s.query(AppSetting).filter_by(key='home_state').delete()
        s.commit()
    post('/api/accounts/speaker', {'name': 'S332 Sam'})
    with db_session() as s:
        sam = s.query(Person).filter(Person.display_name == 'S332 Sam').first().id

    P = data(post('/api/accounts/health-plans', {
        'name': 'S332 Oak', 'effective_from': Y('01-01'), 'effective_to': Y('12-31'), 'deductible': '1500',
        'oop_max': '6000', 'coinsurance': '20',
        'copays': [{'label': 'Surgery', 'amount': '400'}, {'label': 'Specialist', 'amount': '50'}]}))['saved']
    with db_session() as s:
        V = hp.current_terms(s, P)
        K = {k.label: k.id for k in hp._copays_of(s, V.id)}

    def stmt(provider, number, source, amount, svc, dated=None):
        post('/api/medical-bills/statement', {'provider': provider, 'account_number': number, 'source': source,
                                              'statement_date': dated or Y('06-01'), 'amount': str(amount),
                                              'service_from': svc, 'service_to': svc})
        bills = data(c.get('/api/medical-bills', headers=H))['bills']
        return max(st['id'] for b in bills if b['provider'] == provider for st in b['statements']
                   if st['source'] == source)

    E = stmt('S332 Clinic', 'S332-1', 'insurer', 400, Y('03-10'))

    def line(sid=None, **f):
        svc = f.pop('svc', Y('03-10'))
        svc_to = f.pop('svc_to', None) or svc
        body = {'statement_id': sid or E, 'service_from': svc, 'service_to': svc_to, 'network': 'in',
                'status': 'processed', **{k: str(v) for k, v in f.items()}}
        r = post('/api/medical-bills/eob-lines', body)
        return data(r)['id']

    def choose(lid, method=1, copay='Surgery'):
        return post(f'/api/medical-bills/eob-lines/{lid}/choice', {'method': method, 'copay_id': K.get(copay)})

    def ins_card(lid):
        return c.get(f'/api/medical-bills/eob-lines/{lid}/inquiry-card', headers=H)

    def prov_card(bid):
        return c.get(f'/api/medical-bills/{bid}/inquiry-card', headers=H)

    def rid():
        return 'r' + os.urandom(8).hex()

    def keep(kind, id_, token, action='saved', message=None, request_id=None):
        return post('/api/medical-bills/inquiry-cards', {'kind': kind, 'id': id_, 'token': token, 'action': action,
                                                         'message': message, 'request_id': request_id or rid()})

    # ── Q1 / Q13a: offered only on a mismatch of more than one cent, in both directions ──
    Lup = line(claim_number='C-100', allowed=1000, your_share='412.50', oop_left=5000)
    Ldn = line(claim_number='C-101', allowed=1000, your_share='387.50', oop_left=5000)
    Lmatch = line(allowed=1000, your_share=400, oop_left=5000)
    Lone = line(allowed=1000, your_share='400.01', oop_left=5000)
    Lmone = line(allowed=1000, your_share='399.99', oop_left=5000)
    Ltwo = line(allowed=1000, your_share='400.02', oop_left=5000)
    Lnochoice = line(allowed=1000, your_share=412, oop_left=5000)
    Lmissing = line(allowed=1000, your_share=412)
    Lnc = line(allowed=1000, your_share=412, oop_left=5000, other_insurance_paid=5)
    for x in (Lup, Ldn, Lmatch, Lone, Lmone, Ltwo, Lmissing, Lnc):
        choose(x)
    up, dn = data(ins_card(Lup)), data(ins_card(Ldn))
    refused = {n: ins_card(x).status_code for n, x in (('match', Lmatch), ('+0.01', Lone), ('-0.01', Lmone),
                                                        ('choose', Lnochoice), ('missing', Lmissing),
                                                        ('not checked', Lnc))}
    check(f's332 Q1 an insurer card is offered for a mismatch of more than one cent either way, and refused for a '
          f'match, exactly one cent, choose, missing information and not checked ({refused})',
          up and dn and data(ins_card(Ltwo)) and set(refused.values()) == {409})
    cu, cd = up['card'], dn['card']
    check('s332 Q13a the insurer card, EOB above the calculation: +$12.50 labelled "The EOB less the calculation"; the '
          'suggestion keeps the calculation as $X and the EOB as $Y, with the size of the difference',
          cu['four']['difference'] == {'label': 'The EOB less the calculation', 'cents': 1250, 'shown': '$12.50'}
          and 'I calculated my share as $400.00, but the EOB shows $412.50, a difference of $12.50.' in cu['suggestion'])
    check('s332 Q13a the insurer card, EOB below the calculation: −$12.50 on the card; the suggestion "a difference of '
          '$12.50", no minus sign, the figures not swapped, no direction word',
          cd['four']['difference'] == {'label': 'The EOB less the calculation', 'cents': -1250, 'shown': '-$12.50'}
          and 'I calculated my share as $400.00, but the EOB shows $387.50, a difference of $12.50.' in cd['suggestion']
          and not re.search(r'-\$|\b(over|under|too much|too little|overcharged)\b', cd['suggestion'], re.I))

    # ── the provider card: three linked lines, two directions ──
    B1 = stmt('S332 Imaging', 'S332-2', 'provider', 500, Y('04-04'))
    E2 = stmt('S332 Imaging', 'S332-2', 'insurer', 400, Y('04-04'))
    la = line(E2, svc=Y('04-04'), allowed=300, your_share=200, appeal_deadline=Y('09-01'),
              appeal_runs_from='the date of this notice')
    lb = line(E2, svc=Y('04-04'), allowed=200, your_share=100)
    lc = line(E2, svc=Y('04-05'), allowed=200, your_share=100, appeal_deadline=Y('09-15'))
    for x in (la, lb, lc):
        post(f'/api/medical-bills/eob-lines/{x}/link', {'bill_statement_id': B1, 'linked': True})
    B2 = stmt('S332 Lab', 'S332-3', 'provider', 300, Y('05-05'))
    E3 = stmt('S332 Lab', 'S332-3', 'insurer', 400, Y('05-05'))
    ld = line(E3, svc=Y('05-05'), allowed=500, your_share=400)
    post(f'/api/medical-bills/eob-lines/{ld}/link', {'bill_statement_id': B2, 'linked': True})
    B3 = stmt('S332 Match', 'S332-4', 'provider', 100, Y('06-06'))
    E4 = stmt('S332 Match', 'S332-4', 'insurer', 100, Y('06-06'))
    lm = line(E4, svc=Y('06-06'), allowed=100, your_share=100)
    post(f'/api/medical-bills/eob-lines/{lm}/link', {'bill_statement_id': B3, 'linked': True})
    B5 = stmt('S332 Candidate', 'S332-5', 'provider', 900, Y('07-07'))
    E5 = stmt('S332 Candidate', 'S332-5', 'insurer', 100, Y('07-07'))
    line(E5, svc=Y('07-07'), allowed=100, your_share=100)            # a candidate only, never linked
    p1, p2 = data(prov_card(B1)), data(prov_card(B2))
    check('s332 Q1 a provider card only on a confirmed-link mismatch: refused for a match and for a candidate with no '
          'confirmed link', p1 and p2 and prov_card(B3).status_code == 409 and prov_card(B5).status_code == 409)
    c1, c2 = p1['card'], p2['card']
    check('s332 Q13a the provider card in Stage 1\'s convention, "The bill less the linked lines": $500.00 against '
          '$400.00 is +$100.00, $300.00 against $400.00 is −$100.00; "$Y" is the bill and "$X" the EOB\'s share in both',
          c1['four']['difference'] == {'label': 'The bill less the linked lines', 'cents': 10000, 'shown': '$100.00'}
          and c2['four']['difference'] == {'label': 'The bill less the linked lines', 'cents': -10000, 'shown': '-$100.00'}
          and 'shows $500.00, but my insurer\'s EOB shows my share as $400.00.' in c1['suggestion']
          and 'shows $300.00, but my insurer\'s EOB shows my share as $400.00.' in c2['suggestion'])
    dl = [d['text'] for d in c1['deadlines']]
    check(f's332 Q5 every linked line has its own deadline status, the missing one stated; nothing calculated ({dl})',
          len(dl) == 3 and sum('no appeal deadline entered' in t for t in dl) == 1
          and sum('running from the date of this notice' in t for t in dl) == 1
          and sum('What it runs from: not entered' in t for t in dl) == 1
          and not any('180' in t for t in dl))

    # ── Q3 / Q4 ──
    ck_up = eob.check(db_session(), Lup)
    db_session.remove()
    check('s332 Q3 the four figures stay distinct and labelled; each figure has its kind and source; the steps are the '
          'check\'s own', set(cu['four']) == {'bill', 'eob_share', 'calculated', 'difference'}
          and all(f['kind'] in eob.KINDS and f['source'] for f in cu['figures'])
          and [x['working'] for x in cu['steps']] == [x['working'] for x in ck_up['steps']])
    Lnoc = line(allowed=1000, your_share='412.50', oop_left=5000)
    choose(Lnoc)
    blank = data(ins_card(Lnoc))['card']
    own = ' '.join(str(v) for k, v in cu.items() if k in ('heading', 'suggestion', 'suggestion_label', 'sentence')) + \
        ' ' + ' '.join(cu['destination'])
    check('s332 Q4 the suggestion is the spec\'s wording, filled from the record; a missing claim number is a visible '
          'blank; Groundwork\'s own words carry no owe / error / wrong / overcharged / covered / should have / my policy '
          'says / deadline / law / appeal outside the fixed sentences',
          cu['suggestion'] == ("I'm writing about claim C-100 for services on " + eob._says(Y('03-10')) + ". Using the "
                               "plan terms I have, I calculated my share as $400.00, but the EOB shows $412.50, a "
                               "difference of $12.50. Could you explain how my share was calculated, and send me the plan "
                               "provisions you used?")
          and "claim [claim number] for services" in blank['suggestion'] and not OWN_WORDS.search(own)
          and cu['claim_number'] == 'C-100')
    app = ctx.app_src
    ic = app[app.index('// ── EOB build Stage 4'):app.index('function _eobConfirm(lineId) {')]
    check('s332 Q4 Copy copies the suggestion and nothing else; nothing enters the message box without "Start from the '
          'suggestion"; the box starts empty',
          'navigator.clipboard.writeText(r.card.suggestion)' in ic and 'box.value = r.card.suggestion' in ic
          and ic.count('.value = ') == 1 and '-msg" maxlength' in ic and '></textarea>' in ic)
    check('s332 Q2 one persistent button per qualifying mismatch, shown from the record on every visit, with no toast, '
          'alert or attention item for an offer, and no offer state stored',
          "Prepare a question for your insurer" in app and "Prepare a question for the provider" in app
          and 'C.difference > 1 || C.difference < -1' in app
          and not re.search(r'attention|remind|notif|badge', open(BASE / 'core' / 'inquiry.py', encoding='utf-8').read(), re.I))

    # ── Q6 / Q6a: free help ──
    fh = cu['free_help']
    with db_session() as s:
        s.add(AppSetting(key='home_state', value='OH'))
        s.commit()
    oh = data(ins_card(Lup))['card']['free_help']
    with db_session() as s:
        s.query(AppSetting).filter_by(key='home_state').update({'value': 'TX'})
        s.commit()
    tx = data(ins_card(Lup))['card']['free_help']
    with db_session() as s:
        s.query(AppSetting).filter_by(key='home_state').delete()
        s.commit()
    rec = (BASE / 'gw 2.0' / 'STAGE_4_FREE_HELP_VERIFICATION.md').read_text(encoding='utf-8')
    fresh = all((date.today() - date.fromisoformat(r['verified'])).days <= 365 for v in iq.FREE_HELP_DIRECTORY.values()
                for r in v['rows'])
    check('s332 Q6 the three federal rows always; the Ohio row only with a declared Ohio home state (not unknown, not '
          'Texas); each row has a number, a link, a source and a verification date under 365 days old, recorded in the '
          'verification file; no row says which applies',
          [r['who'][:12] for r in fh['rows']] == ['U.S. Departm', 'No Surprises', 'Medicare'] and len(oh['rows']) == 4
          and len(tx['rows']) == 3 and all(r['number'] and r['link'].startswith('https://') and r['source']
                                           for r in oh['rows']) and fresh
          and all(r['number'].replace('1-', '', 1)[:7] in rec.replace('(', '').replace(') ', '-') for r in oh['rows'])
          and not re.search(r'applies to you|your plan is|you should call', json.dumps(oh), re.I))
    pins = {k: hashlib.sha256(iq.canonical(v)).hexdigest() for k, v in iq.FREE_HELP_DIRECTORY.items()}
    check(f's332 Q6 every published directory version is pinned with an approved fingerprint and a verification record; '
          f'an unpinned or changed version fails ({pins})',
          set(pins) == set(DIRECTORY_FINGERPRINTS) and all(pins[k] == DIRECTORY_FINGERPRINTS[k] for k in pins)
          and all((BASE / v['record']).exists() for v in iq.FREE_HELP_DIRECTORY.values()))

    # ── keep a card: Q8, Q9a, Q10, Q11 ──
    before = counts()
    r = keep('insurer', Lup, up['token'], message=f'{MARK} my words')
    kept1 = data(r)
    after = counts()
    check('s332 Q10 a save adds exactly one card row and one utterance, and nothing else',
          r.status_code == 200 and after == (before[0] + 1, before[1], before[2] + 1))
    with db_session() as s:
        row = s.get(InquiryCard, kept1['card_id'])
        utt = s.get(db.Utterance, row.utterance_id)
        snap, msg, ucontent = row.snapshot, row.message, utt.content
    check('s332 Q9a the message is stored once, in its column: not in the snapshot, not in the utterance, which records the '
          'act and that a message exists', msg == f'{MARK} my words' and MARK not in snap and MARK not in ucontent
          and json.loads(ucontent)['statement'] == 'inquiry_card_action_recorded'
          and json.loads(ucontent)['has_message'] is True and dump().count(MARK) == 1)
    nobody_before = counts()
    with db_session() as s:
        s.query(AppSetting).filter_by(key='speaker_person_id').delete()
        s.commit()
    nobody = keep('insurer', Lup, up['token'])
    post('/api/accounts/speaker', {'person_id': sam})
    check('s332 Q8 no card without a speaker: 409, and nothing written', nobody.status_code == 409
          and counts() == nobody_before)
    same = rid()
    a1, a2 = keep('insurer', Lup, up['token'], request_id=same), keep('insurer', Lup, up['token'], request_id=same)
    pv = keep('insurer', Lup, up['token'], action='print_view_opened')
    check('s332 Q11 the same request id twice stores one row; a deliberate second action stores another; Print records '
          '"print_view_opened", never "printed"',
          data(a1)['card_id'] == data(a2)['card_id'] and data(a2)['duplicate'] is True
          and raw('SELECT action FROM inquiry_cards WHERE id = ?', data(pv)['card_id'])[0][0] == 'print_view_opened'
          and raw("SELECT COUNT(*) FROM inquiry_cards WHERE action NOT IN ('saved', 'print_view_opened')")[0][0] == 0)
    empties = []
    for m in (None, '', '   \n\t  '):
        k_ = data(keep('insurer', Lup, up['token'], message=m))
        empties.append(raw('SELECT message FROM inquiry_cards WHERE id = ?', k_['card_id'])[0][0])
    spaced = data(keep('insurer', Lup, up['token'], message='  Hello  '))
    check('s332 Q13 empty, blank and untouched messages are stored as none; "  Hello  " exactly, with its spaces',
          empties == [None, None, None]
          and raw('SELECT message FROM inquiry_cards WHERE id = ?', spaced['card_id'])[0][0] == '  Hello  ')
    words = data(keep('insurer', Lup, up['token'], message='you owe me. this is an appeal <script>alert(1)</script>'))
    check('s332 Q13 the person\'s words are theirs: saved as written, unjudged; the page shows a message through esc(), '
          'never as markup', raw('SELECT message FROM inquiry_cards WHERE id = ?', words['card_id'])[0][0]
          == 'you owe me. this is an appeal <script>alert(1)</script>' and '${esc(message)}' in ic)

    # provider card kept, with its link rows
    pk = data(keep('provider', B1, p1['token'], action='print_view_opened'))
    links = raw('SELECT link_event_id, eob_line_id FROM inquiry_card_links WHERE card_id = ? ORDER BY link_event_id',
                pk['card_id'])
    standing = raw('SELECT id, eob_line_id FROM eob_links WHERE bill_statement_id = ? AND linked = 1 ORDER BY id', B1)
    check(f's332 Q8 a provider card\'s link rows equal the confirmed links standing, in number and identity ({links})',
          links == standing and len(links) == 3)

    # ── Q8: the database's rules, by raw SQL ──
    t1, t2 = 'inquiry_' + 'cards', 'inquiry_' + 'card_links'
    cid = kept1['card_id']
    with db_session() as s:
        ch_up = eob.current_choice(s, Lup).id
        ch_dn = eob.current_choice(s, Ldn).id
    u_ok = raw('SELECT utterance_id FROM inquiry_cards WHERE id = ?', cid)[0][0]

    def utter_row(**content):
        con = sqlite3.connect(str(db.DB_PATH))
        try:
            party = con.execute('SELECT origin_party_id FROM utterances WHERE id = ?', (u_ok,)).fetchone()[0]
            cur = con.execute("INSERT INTO utterances (origin_party_id, asserted_at, recorded_at, content) VALUES "
                              "(?, '2026-12-03T10:00:00', '2026-12-03 10:00:00', ?)", (party, json.dumps(content)))
            con.commit()
            return cur.lastrowid
        finally:
            con.close()
    good_u = lambda **o: utter_row(**{'statement': 'inquiry_card_action_recorded', 'kind': 'insurer', 'action': 'saved',
                                      'source_id': Lup, 'has_message': False, **o})
    cols = 'kind, eob_line_id, choice_id, bill_statement_id, snapshot_version, directory_version, snapshot, message, ' \
           'action, request_id, utterance_id'

    def ins(**o):
        row_ = dict(kind='insurer', eob_line_id=Lup, choice_id=ch_up, bill_statement_id=None, snapshot_version=1,
                    directory_version=1, snapshot='{}', message=None, action='saved', request_id=rid(),
                    utterance_id=None)
        row_.update(o)
        if row_['utterance_id'] is None:
            row_['utterance_id'] = good_u()
        return raw_try(f'INSERT INTO {t1} ({cols}) VALUES ({",".join("?" * 11)})',
                       *[row_[k.strip()] for k in cols.split(',')])
    bad = {
        'an edit': raw_try(f'UPDATE {t1} SET action = action WHERE id = ?', cid),
        'a delete': raw_try(f'DELETE FROM {t1} WHERE id = ?', cid),
        'a link edit': raw_try(f'UPDATE {t2} SET card_id = card_id'),
        'a link delete': raw_try(f'DELETE FROM {t2}'),
        'another kind': ins(kind='other'),
        'another action': ins(action='printed'),
        'a choice for another line': ins(choice_id=ch_dn),
        'an insurer card with a bill': ins(bill_statement_id=B1),
        'a provider card with a line': ins(kind='provider', bill_statement_id=B1,
                                           utterance_id=good_u(kind='provider', source_id=B1)),
        'a provider card on an insurer statement': ins(kind='provider', eob_line_id=None, choice_id=None,
                                                       bill_statement_id=E, utterance_id=good_u(kind='provider', source_id=E)),
        'an utterance for another kind': ins(utterance_id=good_u(kind='provider')),
        'an utterance for another action': ins(utterance_id=good_u(action='print_view_opened')),
        'an utterance for another source': ins(utterance_id=good_u(source_id=Ldn)),
        'an utterance saying a message that is not there': ins(utterance_id=good_u(has_message=True)),
        'an utterance of another statement': ins(utterance_id=good_u(statement='eob_check_choice')),
        'an utterance already used': ins(utterance_id=u_ok),
        'a blank message': ins(message='   ', utterance_id=good_u(has_message=True)),
        'no utterance': raw_try(f"INSERT INTO {t1} (kind, eob_line_id, choice_id, snapshot_version, directory_version, "
                                f"snapshot, action, request_id) VALUES ('insurer', ?, ?, 1, 1, '{{}}', 'saved', ?)",
                                Lup, ch_up, rid()),
        'a request id used twice': ins(request_id=same),
    }
    pcard = pk['card_id']
    ev = standing[0][0]
    unlink = None
    post(f'/api/medical-bills/eob-lines/{lb}/link', {'bill_statement_id': B1, 'linked': False})
    unlink = raw('SELECT MAX(id) FROM eob_links')[0][0]
    other_acct_event = raw('SELECT id, eob_line_id FROM eob_links WHERE bill_statement_id = ?', B2)[0]
    lk = lambda card_, e, l: raw_try(f'INSERT INTO {t2} (card_id, link_event_id, eob_line_id) VALUES (?, ?, ?)', card_, e, l)
    bad.update({
        'a link row for an insurer card': lk(cid, ev, standing[0][1]),
        'an unlink event': lk(pcard, unlink, lb),
        'an event for another line': lk(pcard, standing[2][0], standing[0][1]),
        'an event for a bill in another account': lk(pcard, other_acct_event[0], other_acct_event[1]),
        'an event no longer the newest for its pair': lk(pcard, standing[1][0], lb),
        'the same event twice': lk(pcard, ev, standing[0][1]),
    })
    check(f's332 Q8 the database refuses every edit, delete, wrong kind, wrong reference, mismatched utterance, reused '
          f'utterance and bad link row, by raw SQL ({[k for k, v in bad.items() if not v]})', all(bad.values()))
    with db_session() as s:
        s.add(InquiryCard(kind='other', snapshot_version=1, directory_version=1, snapshot='{}', action='saved',
                          request_id=rid(), utterance_id=good_u()))
        try:
            s.flush()
            orm = None
        except Exception as e:             # noqa: BLE001
            orm = str(e)
            s.rollback()
    check('s332 Q8 the same rules through the ORM', bool(orm))
    post(f'/api/medical-bills/eob-lines/{lb}/link', {'bill_statement_id': B1, 'linked': True})

    # ── Q8: atomic at every step; the real SQL order ──
    tok_up = data(ins_card(Lup))['token']
    atomic = {}
    for step in (1, 2, 3, 4, 5, 6, 7, 8, 'commit'):
        b0 = counts()
        try:
            iq.keep('insurer', Lup, {'action': 'saved', 'request_id': rid(), 'token': tok_up}, _fail_at=step)
        except Exception:                  # noqa: BLE001 - the injected failure
            pass
        atomic[step] = counts() == b0
    pb = data(prov_card(B1))
    for step in (6, 7):
        b0 = counts()
        try:
            iq.keep('provider', B1, {'action': 'saved', 'request_id': rid(), 'token': pb['token']}, _fail_at=step)
        except Exception:                  # noqa: BLE001
            pass
        atomic[f'provider {step}'] = counts() == b0
    lost = rid()
    b0 = counts()
    try:
        iq.keep('insurer', Lup, {'action': 'saved', 'request_id': lost, 'token': tok_up}, _fail_at='after_commit')
    except Exception:                      # noqa: BLE001 - the lost response
        pass
    retried = iq.keep('insurer', Lup, {'action': 'saved', 'request_id': lost, 'token': tok_up})
    check(f's332 Q8 atomic: a failure after each pre-commit step, or in the commit, leaves no card, link row or '
          f'utterance; a lost response after a commit, retried with its request id, makes no second record ({atomic})',
          all(atomic.values()) and retried['duplicate'] is True and counts() == (b0[0] + 1, b0[1], b0[2] + 1))
    from sqlalchemy import event
    seen = []
    lis = lambda conn, cursor, stmt, params, context, many: seen.append((id(conn.connection.dbapi_connection), stmt))
    event.listen(db.engine, 'before_cursor_execute', lis)
    try:
        iq.keep('insurer', Lup, {'action': 'saved', 'request_id': rid(), 'token': tok_up})
    finally:
        event.remove(db.engine, 'before_cursor_execute', lis)
    conn_id = next((cid_ for cid_, st in seen if st.strip().upper() == 'BEGIN IMMEDIATE'), None)
    mine = [st.strip().split()[0].upper() for cid_, st in seen if cid_ == conn_id]
    check(f's332 Q8 the real transaction: BEGIN IMMEDIATE before the first read of any record, one COMMIT after the last '
          f'write, on the save\'s own connection ({mine[:3]} ... {mine[-2:]})',
          mine and mine[0] == 'BEGIN' and mine[-1] == 'COMMIT' and mine.count('COMMIT') == 1 and 'SELECT' in mine
          and mine.index('SELECT') > 0)

    # ── Q10: the token's contract; the fingerprint by values ──
    fresh_tok = data(ins_card(Lup))['token']
    prefix, p64, s64 = fresh_tok.split('.')
    payload = json.loads(iq._unb64(p64))

    def forge(**o):
        pl = iq.canonical({**payload, **o})
        return f'gwcard1.{iq._b64(pl)}.{s64}'

    def signed(**o):
        pl = iq.canonical({**payload, **o})
        import hmac as _h
        return f'gwcard1.{iq._b64(pl)}.{iq._b64(_h.new(iq._KEY, pl, hashlib.sha256).digest())}'
    tok_cases = {
        'an altered fingerprint': forge(fp='0' * 64),
        'another source': signed(source_id=Ldn),
        'a bad prefix': 'gwcard2.' + p64 + '.' + s64,
        'bad base64': 'gwcard1.%%%.' + s64,
        'bad JSON': f'gwcard1.{iq._b64(b"not json")}.' + iq._b64(__import__("hmac").new(iq._KEY, b'not json', hashlib.sha256).digest()),
        'a missing field': signed(**{k: v for k, v in payload.items() if k != 'nonce'}) if False else
        (lambda pl: f'gwcard1.{iq._b64(pl)}.{iq._b64(__import__("hmac").new(iq._KEY, pl, hashlib.sha256).digest())}')(
            iq.canonical({k: v for k, v in payload.items() if k != 'nonce'})),
        'an extra field': signed(extra=1),
        'not canonical': (lambda pl: f'gwcard1.{iq._b64(pl)}.{iq._b64(__import__("hmac").new(iq._KEY, pl, hashlib.sha256).digest())}')(
            json.dumps(payload, sort_keys=False, indent=1).encode()),
        'expired': signed(iat=int(time.time()) - 24 * 3600 - 5),
        '61 seconds in the future': signed(iat=int(time.time()) + 61),
        'a negative time': signed(iat=-1),
    }
    tok_res = {}
    for name, t_ in tok_cases.items():
        b0 = counts()
        rr = keep('insurer', Lup, t_)
        tok_res[name] = rr.status_code == 409 and counts() == b0
    ahead = keep('insurer', Lup, signed(iat=int(time.time()) + 59))
    old_key = iq._KEY
    iq._KEY = os.urandom(32)
    try:
        b0 = counts()
        tok_res['from before a restart'] = keep('insurer', Lup, fresh_tok).status_code == 409 and counts() == b0
    finally:
        iq._KEY = old_key
    fp_only = post('/api/medical-bills/inquiry-cards', {'kind': 'insurer', 'id': Lup, 'action': 'saved',
                                                        'request_id': rid(), 'fingerprint': payload['fp']})
    twin_a = line(claim_number='C-T', allowed=1000, your_share='412.50', oop_left=5000)
    twin_b = line(claim_number='C-T', allowed=1000, your_share='412.50', oop_left=5000)
    choose(twin_a)
    choose(twin_b)
    ta = data(ins_card(twin_a))['token']
    twin = keep('insurer', twin_b, ta).status_code
    src = open(BASE / 'core' / 'inquiry.py', encoding='utf-8').read()
    check(f's332 Q10 the token: altered, for another card, malformed in each way, expired, future, negative, or from '
          f'before a restart, each stores nothing; 59 seconds ahead is accepted; a bare fingerprint without a token stores '
          f'nothing; a token for one of two identical lines is refused for the other; signatures compared in constant '
          f'time; the key in no response ({ {k: v for k, v in tok_res.items() if not v} })',
          all(tok_res.values()) and ahead.status_code == 200 and fp_only.status_code == 409 and twin == 409
          and 'hmac.compare_digest' in src and iq._KEY.hex() not in dump())
    enc_ok = (iq.canonical({'a': 'é'}) == iq.canonical({'a': 'é'}) and iq.canonical({'b': None, 'a': 1})
              == b'{"a":1,"b":null}')
    refused_enc = []
    for bad_v in (1.5, float('nan'), float('inf')):
        try:
            iq.canonical({'x': bad_v})
        except (TypeError, ValueError):
            refused_enc.append(bad_v)
    check('s332 Q10 canonical encoding: NFC and NFD text encode alike; keys sorted; absent values are null with the key '
          'present; a float, NaN or infinity is refused', enc_ok and len(refused_enc) == 3)

    stale = {}

    def stale_after(name, kind, id_, change):
        tok = data(ins_card(id_) if kind == 'insurer' else prov_card(id_))['token']
        change()
        b0 = counts()
        rr = keep(kind, id_, tok)
        j = rr.get_json() or {}
        offered_now = (ins_card(id_) if kind == 'insurer' else prov_card(id_)).status_code == 200
        # nothing stored; the current card returned when one is still offered, or the reason none is
        stale[name] = rr.status_code == 409 and counts() == b0 and (j.get('card') is not None if offered_now
                                                                     else bool(j.get('error')))
    Ls = line(claim_number='C-S', allowed=1000, your_share='412.50', oop_left=5000, appeal_deadline=Y('09-01'))
    choose(Ls)

    def edit_line():
        post('/api/medical-bills/eob-lines', {'corrects_line_id': Ls, 'correction_kind': 'typing_fix', 'allowed': '1000',
                                              'your_share': '412.50', 'oop_left': '5000', 'appeal_deadline': Y('09-02')})
    stale_after('an edited line and deadline', 'insurer', Ls, edit_line)
    with db_session() as s:
        Ls2 = eob.line_versions(s)[1][Ls]
    choose(Ls2)
    stale_after('a new choice', 'insurer', Ls2, lambda: choose(Ls2, 1, 'Surgery'))
    stale_after('a term correction', 'insurer', Ls2, lambda: post(
        f'/api/accounts/health-plans/{P}/terms', {'mode': 'correction', 'deductible': '1500', 'oop_max': '6000',
                                                 'coinsurance': '20', 'reason': 'typo',
                                                 'copays': [{'label': 'Surgery', 'amount': '400'},
                                                            {'label': 'Specialist', 'amount': '50'}]}))
    with db_session() as s:
        V2 = hp.current_terms(s, P)
        K.update({k.label: k.id for k in hp._copays_of(s, V2.id)})
    choose(Ls2)
    stale_after('a plan date corrected', 'insurer', Ls2, lambda: post(
        f'/api/accounts/health-plans/{P}/dates', {'field': 'end', 'value': Y('12-30'), 'note': ''}))
    stale_after('the provider\'s name edited in place', 'insurer', Ls2,
                lambda: raw_try("UPDATE medical_providers SET name = 'S332 Clinic Renamed' WHERE name = 'S332 Clinic'"))
    stale_after('the account number edited in place', 'insurer', Ls2,
                lambda: raw_try("UPDATE medical_bill_accounts SET account_number = 'S332-1X' WHERE account_number = 'S332-1'"))

    def set_state():
        with db_session() as s:
            s.add(AppSetting(key='home_state', value='OH'))
            s.commit()
    stale_after('the home state changed', 'insurer', Ls2, set_state)
    stale_after('a link removed', 'provider', B1, lambda: post(f'/api/medical-bills/eob-lines/{lb}/link',
                                                               {'bill_statement_id': B1, 'linked': False}))
    stale_after('a link added', 'provider', B1, lambda: post(f'/api/medical-bills/eob-lines/{lb}/link',
                                                             {'bill_statement_id': B1, 'linked': True}))
    stale_after('the bill edited', 'provider', B1, lambda: post('/api/medical-bills/statement', {
        'provider': 'S332 Imaging', 'account_number': 'S332-2', 'source': 'provider', 'statement_date': Y('06-01'),
        'amount': '510', 'service_from': Y('04-04'), 'service_to': Y('04-04'), 'corrects_statement_id': B1,
        'correction_kind': 'typing_fix'}))
    old_dir = dict(iq.FREE_HELP_DIRECTORY)

    def new_directory():
        v2 = json.loads(json.dumps(iq.FREE_HELP_DIRECTORY[1]))
        v2['rows'][0]['number'] = '1-866-444-0000'
        v2['rows'][0]['verified'] = date.today().isoformat()
        iq.FREE_HELP_DIRECTORY[2] = v2
        iq.DIRECTORY_VERSION = 2
    try:
        stale_after('a new directory version', 'insurer', Ls2, new_directory)
    finally:
        iq.FREE_HELP_DIRECTORY.clear()
        iq.FREE_HELP_DIRECTORY.update(old_dir)
        iq.DIRECTORY_VERSION = max(iq.FREE_HELP_DIRECTORY)
    check(f's332 Q10 every input changes the fingerprint, including values edited in place under the same id: nothing '
          f'stored, the current card returned ({[k for k, v in stale.items() if not v]})', all(stale.values()))
    choose(Lup)                    # the term correction above left Lup's choice outdated; choose again, as a person would
    tok = data(ins_card(Ls2))['token']
    m1_, m2_ = keep('insurer', Ls2, tok, message='first words'), keep('insurer', Ls2, tok, message='other words')
    d0 = dump()
    for _ in range(3):
        ins_card(Lup)
        prov_card(B2)
    check('s332 Q10 typing a message doesn\'t change the fingerprint; building cards on read leaves the database '
          'identical', m1_.status_code == 200 and m2_.status_code == 200 and dump() == d0)

    # ── Q9 / Q6a: a kept card is exactly as kept; the current comparison is separate ──
    with db_session() as s:
        k_before = json.dumps(iq.kept(s, cid), sort_keys=True)
    try:
        new_directory()
        with db_session() as s:
            k_after = json.dumps(iq.kept(s, cid), sort_keys=True)
            fresh_dir = data(ins_card(Ls2))['card']['free_help']
            changes = iq.changes_since(s, cid)
        from sqlalchemy import event as _ev
        q = []
        lis2 = lambda conn, cursor, stmt, params, context, many: q.append(stmt)
        _ev.listen(db.engine, 'before_cursor_execute', lis2)
        try:
            with db_session() as s:
                iq.kept(s, cid)
        finally:
            _ev.remove(db.engine, 'before_cursor_execute', lis2)
    finally:
        iq.FREE_HELP_DIRECTORY.clear()
        iq.FREE_HELP_DIRECTORY.update(old_dir)
        iq.DIRECTORY_VERSION = max(iq.FREE_HELP_DIRECTORY)
    tables = {t for st in q for t in re.findall(r'FROM (\w+)', st)}
    kb = json.loads(k_before)
    check('s332 Q9 a kept card, after the line, the terms, the plan dates, the provider name, the account number, the '
          'home state and the directory all changed, returns identical content; the renderer reads its own row only; '
          'the message comes back with it', k_before == k_after and tables == {'inquiry_cards'}
          and kb['message'] == f'{MARK} my words' and kb['card']['four']['difference']['cents'] == 1250)
    check('s332 Q6a the kept card keeps directory version 1, its number, link and date; a card built now uses version 2 '
          'and its new number', kb['directory_version'] == 1 and kb['card']['free_help']['version'] == 1
          and kb['card']['free_help']['rows'][0]['number'] == '1-866-444-3272' and fresh_dir['version'] == 2
          and fresh_dir['rows'][0]['number'] == '1-866-444-0000')
    check(f's332 Q9 the current-state comparison is separate: it names what changed, and the kept card is unchanged by it '
          f'({changes["changes"][:3]})', changes['changes'] and k_before == k_after
          and any('provider' in x.lower() for x in changes['changes'])
          and any('choice' in x.lower() for x in changes['changes']))

    # ── Q7 nothing sent; Q14 print; Q15 Stage 5 ──
    srv = ctx.server_src
    routes = srv[srv.index('# ── EOB build Stage 4'):srv.index("@medical_bp.route('/<int:account_id>/lines'")]
    code_only = re.sub(r'(?s)""".*?"""|#[^\n]*|//[^\n]*', '', src + routes + ic)    # what runs, not what it says
    check('s332 Q7 nothing is sent: no mailto, fax, mail library or outbound address in the card code, its routes or the '
          'card\'s page code', not re.search(r'mailto:|\bfax\b|smtplib|urlopen|requests\.|import socket|webbrowser|'
                                            r'subprocess', code_only, re.I) and 'fetch(' not in ic)
    real = (socket.socket.connect, socket.create_connection)

    def blocked(*a, **k):
        raise OSError('network blocked in s332')
    socket.socket.connect = socket.create_connection = blocked
    try:
        net_ok = ins_card(Ls2).status_code == 200 and keep('insurer', Ls2, data(ins_card(Ls2))['token']).status_code == 200
    finally:
        socket.socket.connect, socket.create_connection = real
    check('s332 Q7 every card action works with the network blocked', net_ok)
    check('s332 Q14 the print view shows the card only: every other element of the page is hidden in print',
          'body.gw-print-card > *:not(#gwPrintCard){display:none !important}' in ic)
    users = [p_.relative_to(BASE).as_posix() for p_ in [*BASE.glob('*.py'), *(BASE / 'core').rglob('*.py'),
                                                        *(BASE / 'scripts').rglob('*.py')]
             if p_.name != 'inquiry.py' and re.search(r'from core import[^\n]*\binquiry\b|core\.inquiry|print_view_opened',
                                                      p_.read_text(encoding='utf-8', errors='replace'))]
    check(f's332 Q15 the Stage 5 boundary: no status, reminder or schedule in the card code; nothing outside the card\'s '
          f'routes reads core/inquiry or treats a print or save as "sent" ({users})',
          set(users) <= {'server.py', 'core/database.py'}
          and not re.search(r"['\"]sent['\"]|\bstatus\s*=|remind|schedul", re.sub(r'(?s)\"\"\".*?\"\"\"|#[^\n]*', '', src), re.I))

    # ── Q12: privacy by trying ──
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    root = logging.getLogger()
    root.addHandler(handler)
    leaks = {}
    try:
        post('/api/medical-bills/inquiry-cards', {'kind': 'insurer', 'id': Lup, 'action': 'nonsense',
                                                  'message': f'{MARK} failing', 'request_id': rid(), 'token': 'x'})
        post('/api/medical-bills/inquiry-cards', {'kind': 'insurer', 'id': 'not-a-number', 'action': 'saved',
                                                  'message': f'{MARK} error', 'request_id': rid(),
                                                  'token': data(ins_card(Lup))['token']})
        from core import engine
        got = []
        old_chat, old_on = engine.chat, server._ai_is_enabled
        engine.chat = lambda system, messages, **k: (got.append(json.dumps([system, messages])) or
                                                     {'ok': True, 'text': 'ok', 'finish': 'stop'})
        server._ai_is_enabled = lambda: True
        try:
            post('/api/ai/chat', {'system': 'You are the assistant.',
                                  'messages': [{'role': 'user', 'content': 'What did my inquiry card say?'}]})
        finally:
            engine.chat, server._ai_is_enabled = old_chat, old_on
        leaks['the model\'s context'] = [g for g in got if MARK in g]
        reader = ah.Reader(lambda path: (c.get(path, headers=H).get_json() or {}).get('data'), db_session, date.today())

        def no_model(*a, **k):
            raise AssertionError('the model was asked')
        answers = [ah.answer(reader, no_model, no_model, q_) for q_ in ('write my insurance appeal',
                                                                        'draft a letter to my insurer')]
        leaks['the assistant drafts'] = [a_['shown'] for a_ in answers if a_['shown'] != [ah.INQUIRY_REPLY]]
        tools = []
        for name, fn in ah.FUNCS.items():
            for arg in ({}, {'name': 'S332 Clinic', 'category': 'Medical', 'months': 3}):
                try:
                    tools.append(json.dumps(fn(reader, arg), default=str))
                except Exception:          # noqa: BLE001
                    pass
        leaks['agent tools'] = [t_[:60] for t_ in tools if MARK in t_]
        import migrate
        migrate.run_migration_if_needed()
        with db_session() as s:
            hb.refresh(s)
        leaks['scrubber'] = [] if MARK not in hb.scrub(f'note {MARK} my words') else ['not scrubbed']
        hits, n_routes = [], 0
        socket.socket.connect = socket.create_connection = blocked
        try:
            for rule in c.application.url_map.iter_rules():
                rr = str(rule.rule)
                if 'GET' not in (rule.methods or ()) or rr.startswith('/static') or '<path:' in rr or '/ai/' in rr:
                    continue
                if 'export' in rr or 'backup' in rr:
                    continue               # the person's own record, checked below
                for n in (cid, Lup, B1, P):
                    url = re.sub(r'<int:[^>]+>', str(n), rr)
                    url = re.sub(r'<[^>]+>', 'x', url)
                    try:
                        body = c.get(url, headers=H).get_data(as_text=True)
                    except Exception:      # noqa: BLE001
                        continue
                    n_routes += 1
                    if MARK in body and rr != '/api/medical-bills/inquiry-cards/<int:card_id>':
                        hits.append(url)
        finally:
            socket.socket.connect, socket.create_connection = real
        leaks['other routes'] = hits
    finally:
        root.removeHandler(handler)
    files = []
    for dirpath, _d, names in os.walk(os.environ.get('GROUNDWORK_DATA_DIR', '')):
        if 'backups' in dirpath:
            continue
        for nm in names:
            if nm.endswith(('.log', '.txt', '.json')):
                try:
                    if MARK in open(os.path.join(dirpath, nm), encoding='utf-8', errors='replace').read():
                        files.append(nm)
                except OSError:
                    pass
    leaks['logs and files'] = files + (['a log line'] if MARK in buf.getvalue() else []) + \
        [1 for r_ in raw('SELECT system, messages, response FROM ai_log') if any(MARK in (x or '') for x in r_)]
    leaks['other tables'] = [] if dump().count(MARK) == 1 else [f'{dump().count(MARK)} copies']
    name = server._write_backup('s332-privacy')
    from server import _backups_dir
    bpath = _backups_dir() / name
    try:
        con = sqlite3.connect(str(bpath))
        in_backup = con.execute('SELECT COUNT(*) FROM inquiry_cards WHERE message LIKE ?', (f'%{MARK}%',)).fetchone()[0]
        con.close()
    except sqlite3.DatabaseError:
        in_backup = -1                     # a sealed backup: protection is set up on this copy
    finally:
        try:
            bpath.unlink()
        except OSError:
            pass
    check(f's332 Q12 the message by trying: no marker reaches the model\'s context, the assistant (which drafts nothing), '
          f'an agent tool, a log, an error, a file, another table or any of {n_routes} GET calls except the kept card\'s '
          f'own route ({ {k: v for k, v in leaks.items() if v} })', not any(leaks.values()) and n_routes >= 70)
    check(f's332 Q12 both sides: the person\'s own backup of their records does include the message ({in_backup})',
          in_backup == 1)

    # ── installed and upgraded schema; a protection that can't be installed stops start-up ──
    names = {n for n, _ in db.stage4_rule_ddl()} | {n for t in ('inquiry_cards', 'inquiry_card_links')
                                                     for n, _ in db.kept_trigger_ddl(t)}
    con = sqlite3.connect(str(gate_path))
    try:
        gate = {r[0] for r in con.execute('SELECT name FROM sqlite_master')}
    finally:
        con.close()
    fixture = BASE / 'tests' / 'schema' / '20261203-eob-calculation.sql'

    def upgrade(mode):
        env = dict(os.environ, GROUNDWORK_DATA_DIR=tempfile.mkdtemp(prefix='gw_s332_', dir=str(ctx.TMP)))
        r_ = subprocess.run([sys.executable, '-c', UPGRADE, str(fixture), mode], cwd=str(BASE), env=env,
                            capture_output=True, text=True, encoding='utf-8', timeout=240)
        try:
            return json.loads(r_.stdout.strip().splitlines()[-1])
        except Exception:                  # noqa: BLE001
            return {'crash': (r_.stderr or 'no output')[-600:]}
    up = upgrade('base')
    import migrate
    check(f's332 Q8 every Stage 4 protection is installed in the gate\'s database and in one upgraded from the Stage 3 '
          f'schema, and on the upgraded one every edit, delete and bad card is refused, each table on its own '
          f'({sorted(names - gate)}, {sorted(names - set(up.get("objects") or []))}, {up.get("refused")}, '
          f'{up.get("error") or up.get("crash")})',
          names <= gate and names <= set(up.get('objects') or []) and not up.get('error') and not up.get('crash')
          and up.get('rows') == [1, 1] and all(up.get('refused', {}).values()) and len(up.get('refused', {})) == 5)
    blocked_up = upgrade('blocked')
    e_ = blocked_up.get('error') or ['', '']
    check(f's332 Q8 a Stage 4 protection that can\'t be installed stops start-up, naming it ({e_})',
          e_[0] == 'DatabaseProtectionError' and 'inquiry_cards' in e_[1])
