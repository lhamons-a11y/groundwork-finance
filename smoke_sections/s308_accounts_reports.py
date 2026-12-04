"""Build group G6 (BUILD_RECS 2026-11-12, items 8 and 9): look-alike account links at the bank, and parent categories.

    L1  recording: a click on one of two links that read the same once the digits are masked ("Visa ending ••••")
        keeps its place among them (2nd of 2) - never the digits (A5); a lone link keeps no place
    L2  a kept step carries the place only as two small whole numbers (nth <= of, of >= 2); anything else is dropped,
        and the step reads "the 2nd of 2 that look the same"
    L3  replay: with as many look-alikes as recorded, the recorded place is pressed (not "page changed")
    L4  replay: a different count of look-alikes stops the run with its own reason and the count - "there are now 3
        that look like ...; pick it yourself" - after waiting out the step's time, and signs out like page_changed
    P1  "what did health care cost me in <year>" reads the Healthcare parent with all its children - not Health
        Insurance alone: a parent is a candidate when any child has spending, and matching it brings the children
"""
import json
import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path

_FAKE_DOM = r'''
function El(tag, text) { this.tagName = tag; this.innerText = text; this.textContent = text; this.attrs = {}; this.clicked = 0; this.style = {}; this.children = []; }
El.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null; };
El.prototype.getBoundingClientRect = function () { return {width: 10, height: 10, top: 0, left: 0, bottom: 10}; };
El.prototype.closest = function (sel) { return /a,button/.test(sel) && this.tagName === 'A' ? this : null; };
El.prototype.click = function () { this.clicked++; };
El.prototype.scrollIntoView = function () {};
El.prototype.dispatchEvent = function () {};
El.prototype.appendChild = function () {};
El.prototype.attachShadow = function () { var g = new El('DIV', ''); this.shadowRoot = {getElementById: function () { return g; }}; return this.shadowRoot; };
var controls = [];
global.document = {body: new El('BODY', 'Your accounts'), documentElement: new El('HTML', ''), handlers: {},
  querySelectorAll: function (sel) { return /^a,button/.test(sel) ? controls.slice() : []; },
  querySelector: function () { return null; }, getElementById: function () { return null; },
  createElement: function (t) { return new El(t.toUpperCase(), ''); },
  addEventListener: function (t, f) { (this.handlers[t] = this.handlers[t] || []).push(f); }};
global.window = global;
global.location = {pathname: '/accounts', origin: 'https://bank.example', href: 'https://bank.example/accounts'};
global.sessionStorage = {getItem: function () { return null; }, setItem: function () {}};
var noted = [];
window.pywebview = {api: {step: function (s) { noted.push(s); }}};
function page(names) { controls = names.map(function (n) { return new El('A', n); }); }
'''


def _node(js):
    node = shutil.which('node')
    if not node:
        return None
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / 't.js'
        f.write_text(js, encoding='utf-8')
        r = subprocess.run([node, str(f)], capture_output=True, text=True, encoding='utf-8', timeout=30)
        try:
            return json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {'error': (r.stderr or r.stdout)[-400:]}


def run(ctx):
    check, c, HJ = ctx.check, ctx.c, ctx.HJ
    import bank_agent_window as baw

    # ── L1: the recorder, on a page with two cards that differ only in their digits ──
    rec = _node(_FAKE_DOM + 'eval(' + json.dumps(baw.RECORD_SCRIPT) + ');\n' + r'''
page(['Visa ending 1234', 'Visa ending 5678', 'Statements']);
var click = document.handlers.click[0];
click({isTrusted: true, target: controls[1]});
click({isTrusted: true, target: controls[2]});
console.log(JSON.stringify(noted));''')
    if rec is None:
        check('s308 L1 node is available to run the recorder (skipped: no node)', True)
    else:
        kept = [baw.clean_step(x) for x in rec] if isinstance(rec, list) else []
        check(f's308 L1 the 2nd of two "Visa ending ••••" links is kept as its place, 2nd of 2 ({kept or rec})',
              len(kept) == 2 and kept[0] and kept[0].get('text') == 'Visa ending ••••' and kept[0].get('nth') == 2
              and kept[0].get('of') == 2)
        check('s308 L1 the place never carries the digits, and a lone link keeps no place',
              kept and '5678' not in json.dumps(kept) and '1234' not in json.dumps(kept)
              and kept[1] == {'k': 'click', 'role': 'a', 'text': 'Statements', 'page': '/accounts'})

    # ── L2: what a kept step may carry ──
    good = baw.parse_step_line('step ' + json.dumps({'k': 'click', 'text': 'Visa ending 5678', 'nth': 2, 'of': 2}))
    bad = [baw.clean_step({'k': 'click', 'text': 'Visa ending ••••', **x}) for x in
           ({'nth': 3, 'of': 2}, {'nth': '2', 'of': 2}, {'nth': True, 'of': 2}, {'nth': 1, 'of': 1}, {'nth': 0, 'of': 2},
            {'nth': 2, 'of': 999})]
    check(f's308 L2 a step keeps nth/of only as small whole numbers, nth within of ({good}; {bad})',
          good == {'k': 'click', 'text': 'Visa ending ••••', 'nth': 2, 'of': 2}
          and all(b and 'nth' not in b and 'of' not in b for b in bad)
          and baw.clean_step({'k': 'choose', 'option': 'CSV', 'nth': 1, 'of': 2}) == {'k': 'choose', 'option': 'CSV'})
    check('s308 L2 the step reads which of the look-alikes it is',
          baw.step_words(good) == 'Click “Visa ending ••••” (the 2nd of 2 that look the same)')

    # ── L3 / L4: the replay script on the page ──
    step = json.dumps(good)
    rep = _node(_FAKE_DOM + 'eval(' + json.dumps(baw.DO_SCRIPT) + ');\n' + r'''
var out = {};
page(['Visa ending 1234', 'Visa ending 5678']);
out.same = window.__gwDo(STEP, null, false); out.pressed = controls.map(function (c) { return c.clicked; });
page(['Visa ending 1234', 'Visa ending 5678', 'Visa ending 9012']);
out.more = window.__gwDo(STEP, null, false); out.pressed3 = controls.map(function (c) { return c.clicked; });
page(['Visa ending 1234']);
out.fewer = window.__gwDo(STEP, null, false);
page(['Visa ending 1234', 'Visa ending 5678']);
out.old = window.__gwDo({k: 'click', text: 'Visa ending ••••'}, null, false);
console.log(JSON.stringify(out));'''.replace('STEP', step))
    if rep is not None:
        check(f's308 L3 with two look-alikes as recorded, the 2nd is pressed ({rep})',
              rep.get('same') == 'ok' and rep.get('pressed') == [0, 1])
        check('s308 L4 three look-alikes now (or one): nothing pressed, the count said; a step without a place still '
              'reads two as ambiguous', rep.get('more') == 'lookalikes:3' and rep.get('pressed3') == [0, 0, 0]
              and rep.get('fewer') == 'lookalikes:1' and rep.get('old') == 'ambiguous')

    # the driver: waits out the step's time, then stops with the reason and the count
    class _W:
        def __init__(self, answer):
            self.answer, self.calls = answer, 0

        def evaluate_js(self, js):
            if '__gwDo(' in js:
                self.calls += 1
                return self.answer
            return '/accounts' if js == 'location.pathname' else None

    clock = [0.0]
    lines = []
    w = _W('lookalikes:3')
    d = baw.Driver(w, [good], None, lines.append, now=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
    out = d.run()
    ev = [baw.parse_fetch_line(x) for x in lines]
    words = [baw.fetch_words(e, [good]) for e in ev if e]
    check(f's308 L4 the driver stops as "lookalikes" with the count, after the step\'s wait ({out}; {lines})',
          out == 'lookalikes' and ev and ev[-1] == {'s': 'stopped', 'i': 0, 'why': 'lookalikes', 'n': 3}
          and w.calls > 3 and clock[0] >= baw.STEP_WAIT)
    check(f's308 L4 it says so plainly: there are now 3 that look the same - pick it yourself ({words})',
          words and words[-1].startswith('Stopped at step 1: there are now 3 that look like “Visa ending ••••”, and you '
                                         'recorded the 2nd of 2.') and 'pick it yourself' in words[-1]
          and 'lookalikes' in baw.SIGN_OUT_AFTER and baw.parse_fetch_line('fetch {"s":"stopped","why":"lookalikes","n":"3"}') is None
          and baw.batch_words({'state': 'stopped', 'why': 'lookalikes'}).startswith('Stopped: the page has a different number'))

    # ── P1: "what did health care cost me in <year>" ──
    from core.database import Account, Category, Transaction, db_session
    y = date.today().year - 9
    with db_session() as s:
        def cat(name, parent):
            x = s.query(Category).filter_by(name=name).first()
            if not x:
                p = s.query(Category).filter_by(name=parent).first()
                if not p:
                    p = Category(name=parent, type='expense'); s.add(p); s.flush()
                x = Category(name=name, type='expense', parent_id=p.id); s.add(x); s.flush()
            return x.id
        ids = {n: cat(n, p) for n, p in (('Doctor / Co-pays', 'Healthcare'), ('Prescriptions', 'Healthcare'),
                                           ('Dental', 'Healthcare'), ('Health Insurance', 'Insurance'))}
        a = Account(name='S308 Checking', type='checking', is_active=True); s.add(a); s.flush()
        acc = a.id
        rows = [Transaction(date=date(y, m, 5), description=f'S308 {n}', amount=amt, type='debit', category_id=ids[n],
                            account_id=acc, source='csv')
                for m, n, amt in ((2, 'Doctor / Co-pays', 120.0), (4, 'Prescriptions', 35.5), (6, 'Dental', 210.0),
                                  (3, 'Health Insurance', 2520.0))]
        s.add_all(rows); s.commit()
        made = [t.id for t in rows]
    try:
        r = (c.post('/api/reports/builder/ask', headers=HJ, data=json.dumps({'text': f'what did health care cost me in {y}'}))
             .get_json() or {}).get('data') or {}
        secs = r.get('sections') or []
        cat_said = (secs[0].get('settings') or {}).get('category') if secs else None
        run_ = (c.post('/api/reports/builder/run', headers=HJ, data=json.dumps({'sections': secs})).get_json() or {}).get('data') \
            if secs else {}
        text = ' '.join(' '.join(x.get('sentences') or []) for x in (run_ or {}).get('sections') or [])
        check(f's308 P1 "health care" is the Healthcare parent, not Health Insurance ({r.get("outcome")}, {cat_said})',
              r.get('outcome') in ('build', 'build_and_say') and cat_said == 'Healthcare')
        check(f's308 P1 the report counts every Healthcare child - $365.50, never the $2,520 premiums ({text[:300]})',
              '$365.50' in text and '2,520' not in text)
    finally:
        with db_session() as s:
            s.query(Transaction).filter(Transaction.id.in_(made)).delete(synchronize_session=False)
            s.query(Account).filter_by(id=acc).delete()
            s.commit()
