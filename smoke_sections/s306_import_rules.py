"""Import rules, built 2026-11-12 (BUILD_RECS item 6, group G4): the rule dialog and "Apply to past transactions".

    I1  the rule dialog's category list offers income categories too, grouped apart from spending (it listed spending
        only, so "CITY OF SPRINGFIELD PAYROLL -> City Pay" could not be made)
    I2  the dialog has a direction choice - Any / Deposits only / Charges only - stored with the rule ('credit' /
        'debit') and honoured at import by _applyImportIntelligence
    I3  a category must be chosen: the blank first option "All categories" (which saved nothing and closed the dialog)
        is gone; the dialog stays open and says why until a category is picked
    I4  "Apply to past transactions" (POST /api/categories/rule-apply) counts every matching row in the record, server
        side, with the total, moving nothing; the rule's direction is kept; rows already in the category are not
        counted; rows that came in before category changes were kept are counted apart (a hand change to one could
        have left no trace - the confirm says so); Apply moves them; a row whose category the person changed is left alone unless include_mine; a row
        this route moved is not later counted as the person's own
    I5  the page shows that count and total in a confirm before it asks the server to move anything
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date, datetime


def _node(js):
    node = shutil.which('node')
    if not node:
        return None
    fd, p = tempfile.mkstemp(suffix='.js')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(js)
    try:
        return json.loads(subprocess.run([node, p], capture_output=True, text=True, encoding='utf-8',
                                         timeout=60).stdout or 'null')
    except Exception:                      # noqa: BLE001
        return None
    finally:
        os.remove(p)


def _fn(app, name):
    m = re.search(r'\n(?:async )?function ' + re.escape(name) + r'\(.*?\n\}\n', app, re.S)
    return m.group(0) if m else ''


def run(ctx):
    check, app, c, HJ = ctx.check, ctx.app_src, ctx.c, ctx.HJ
    from core.database import Category, Transaction, db_session

    cats = [{'id': 1, 'name': 'Utilities', 'type': 'expense', 'parent_id': None},
            {'id': 2, 'name': 'Water', 'type': 'expense', 'parent_id': 1},
            {'id': 3, 'name': 'Gifts', 'type': 'expense', 'parent_id': None},
            {'id': 4, 'name': 'Income', 'type': 'income', 'parent_id': None},
            {'id': 5, 'name': 'City Pay', 'type': 'income', 'parent_id': 4},
            {'id': 6, 'name': 'Side Gigs', 'type': 'income', 'parent_id': None}]
    helpers = ''.join(_fn(app, n) for n in ('esc', '_catByName', '_catParents', '_catChildrenOf', '_catTree'))
    stubs = ('const S = {categories: ' + json.dumps(cats) + '};\n'
             'const els = {}; const g = id => els[id] || null; let _confirmCb = null; let shown = null;\n'
             'function setText(){}\n'
             'els.confirmMessage = {set innerHTML(v){ shown = v; }}; els.confirmOkBtn = {};\n'
             'els.confirmDialog = {classList: {remove(){}, add(){}}};\n'
             'let _importRules = []; async function _saveImportRules(){} function renderImportRules(){}\n'
             'function showToast(){} let pastAsked = null; function applyImportRuleToPast(i){ pastAsked = i; }\n')
    dialog = ''.join(_fn(app, n) for n in ('confirmAction', 'runConfirm', 'closeConfirm', '_importRuleCategoryOptions',
                                         'showAddImportRule'))

    # ── I1: income categories in the list, grouped ──────────────────────────────────────────────────────────────
    out = _node(stubs + helpers + dialog + 'showAddImportRule();\n'
                'const sel = (shown.match(/<select id="ruleCategory"[\\s\\S]*?<\\/select>/) || [""])[0];\n'
                'console.log(JSON.stringify({sel}));')
    sel = (out or {}).get('sel', '')
    check('s306 I1 the rule dialog offers income categories (City Pay, Side Gigs) as well as spending (Water, Gifts)',
          all(f'value="{n}"' in sel for n in ('City Pay', 'Side Gigs', 'Water', 'Gifts')))
    check('s306 I1 grouped: spending and income under their own headings, income after spending',
          '<optgroup label="Utilities">' in sel and '<optgroup label="Income">' in sel
          and '<optgroup label="Spending">' in sel and sel.find('Utilities') < sel.find('City Pay'))

    # ── I2 + I3: direction stored; a category is required ────────────────────────────────────────────────────────
    out = _node(stubs + helpers + dialog + 'showAddImportRule();\n'
                'const hasDir = /id="ruleDirection"/.test(shown) && /Deposits only/.test(shown) && /Charges only/.test(shown);\n'
                'const allCats = /All categories/.test(shown);\n'
                'els.ruleType = {value: "contains"}; els.ruleValue = {value: "CITY OF SPRINGFIELD"};\n'
                'els.ruleCategory = {value: ""}; els.ruleDirection = {value: "credit"};\n'
                'els.ruleError = {style: {}, textContent: ""};\n'
                'runConfirm();\n'
                'const keptOpen = _confirmCb !== null && _importRules.length === 0;\n'
                'const said = els.ruleError.textContent;\n'
                'els.ruleCategory.value = "City Pay";\n'
                'runConfirm();\n'
                'setTimeout(() => console.log(JSON.stringify({hasDir, allCats, keptOpen, said, rules: _importRules, pastAsked})), 50);')
    out = out or {}
    rules = out.get('rules') or []
    check('s306 I2 the dialog has Applies to: Any / Deposits only / Charges only', out.get('hasDir') is True)
    check(f's306 I2 the chosen direction is stored with the rule ({rules})',
          len(rules) == 1 and rules[0].get('direction') == 'credit' and rules[0].get('category') == 'City Pay')
    check('s306 I3 no "All categories" option in the rule dialog', out.get('allCats') is False)
    check(f's306 I3 Add with no category keeps the dialog open and says why ({out.get("said")!r})',
          out.get('keptOpen') is True and 'category' in (out.get('said') or ''))
    check('s306 I5 a new rule then offers its past matches', out.get('pastAsked') == 0)

    # the import screen honours the stored direction (unchanged since item 72, held here with the new dialog's rule)
    imp = _node('let _categoryMap = {}; let _importRules = ' + json.dumps(rules) + ';\n' + _fn(app, '_applyImportIntelligence') +
                'const r = [{merchant: "CITY OF SPRINGFIELD", type: "credit", category: "x"},'
                ' {merchant: "CITY OF SPRINGFIELD", type: "debit", category: "Water"}];\n'
                '_applyImportIntelligence(r); console.log(JSON.stringify(r.map(t => t.category)));')
    check(f's306 I2 at import the deposit files under the rule and the charge does not ({imp})', imp == ['City Pay', 'Water'])

    # ── I4: the server counts and moves over every row ────────────────────────────────────────────────────────────
    with db_session() as s:
        water = Category(name='S306 Water', type='expense')
        pay = Category(name='S306 City Pay', type='income')
        other = Category(name='S306 Other', type='expense')
        s.add_all([water, pay, other])
        s.flush()
        rows = [Transaction(date=date(2025, m, 3), description='CITY OF SPRINGFIELD UTIL', merchant='S306 City Of Springfield',
                            amount=40.0 + m, type='debit', category_id=other.id) for m in (1, 2, 3)]
        rows += [Transaction(date=date(2025, 1, 15), description='S306 CITY OF SPRINGFIELD PAYROLL', merchant='',
                             amount=1500.0, type='credit', category_id=other.id),
                 Transaction(date=date(2025, 4, 3), description='CITY OF SPRINGFIELD UTIL', merchant='S306 City Of Springfield',
                             amount=60.0, type='debit', category_id=water.id),          # already there
                 Transaction(date=date(2025, 5, 3), description='S306 SPRINGFIELD MALL', merchant='S306 Springfield Mall',
                             amount=25.0, type='debit', category_id=other.id),          # not a match
                 Transaction(date=date(2025, 6, 3), description='CITY OF SPRINGFIELD UTIL', merchant='S306 City Of Springfield',
                             amount=50.0, type='debit', category_id=other.id)]          # hand-filed below
        rows[0].created_at = datetime(2020, 1, 1)                                  # came in before changes were kept
        s.add_all(rows)
        s.commit()
        ids = [t.id for t in rows]
        mine_id = ids[-1]
    with db_session() as s:                                   # the person moves one by hand, then back: a correction
        t = s.get(Transaction, mine_id)
        t.category_id = s.query(Category).filter_by(name='S306 Water').first().id
        s.commit()
        t.category_id = s.query(Category).filter_by(name='S306 Other').first().id
        s.commit()

    def post(**b):
        r = c.post('/api/categories/rule-apply', headers=HJ, data=json.dumps(b))
        return r.status_code, (r.get_json() or {}).get('data') or {}

    def cat_of(i):
        with db_session() as s:
            t = s.get(Transaction, i)
            return t.category.name if t and t.category else None

    base = dict(type='contains', value='s306 city of springfield', category='S306 Water', direction='debit')
    code, pv = post(**base)
    check(f's306 I4 preview counts the matching charges over every row, with the total, the hand-filed one apart ({code} {pv})',
          code == 200 and pv.get('count') == 3 and abs(pv.get('total', 0) - 126.0) < 0.005 and pv.get('mine') == 1
          and abs(pv.get('mine_total', 0) - 50.0) < 0.005)
    check(f"s306 I4 a row that came in before category changes were kept is named as untraceable ({pv.get('untraced')} by "
          f"{pv.get('kept_since')!r})", pv.get('untraced') == 1 and bool(pv.get('kept_since')))
    check('s306 I4 the preview moved nothing', pv.get('moved') == 0 and all(cat_of(i) == 'S306 Other' for i in ids[:3]))
    code, anyd = post(**{**base, 'direction': ''})
    check(f's306 I4 a rule for any direction also matches the deposit (description, as at import) ({anyd.get("count")})',
          anyd.get('count') == 4)
    code, sv = post(**{**base, 'value': 's306 city', 'type': 'startsWith', 'direction': 'credit', 'category': 'S306 City Pay'})
    check(f's306 I4 starts-with and deposits-only are kept ({sv.get("count")})', sv.get('count') == 1)
    code, nocat = post(**{**base, 'category': ''})
    check('s306 I4 a rule with no category is refused', code == 400)
    code, ap = post(**base, apply=True)
    check(f's306 I4 Apply moves the matches and leaves the hand-filed row ({ap.get("moved")})',
          ap.get('moved') == 3 and all(cat_of(i) == 'S306 Water' for i in ids[:3]) and cat_of(mine_id) == 'S306 Other'
          and cat_of(ids[5]) == 'S306 Other' and cat_of(ids[3]) == 'S306 Other')
    code, ap2 = post(**base, apply=True, include_mine=True)
    check('s306 I4 include_mine moves the hand-filed row too', ap2.get('moved') == 1 and cat_of(mine_id) == 'S306 Water')
    code, again = post(**{**base, 'category': 'S306 Other'})
    check(f"s306 I4 rows this route moved are not later counted as the person's own ({again})",
          again.get('count') == 4 and again.get('mine') == 1)

    # ── I5: the page asks before it moves ────────────────────────────────────────────────────────────────────────
    fn = _fn(app, 'applyImportRuleToPast')
    check('s306 I5 the page counts first (no apply), shows count + total in a confirm, and applies only inside it',
          bool(fn) and "'/api/categories/rule-apply', body)" in fn and 'fmt(p.total)' in fn
          and fn.find('confirmAction(') < fn.find('apply: true') and 'include_mine' in fn and 'ruleIncludeMine' in fn)
    check('s306 I5 every rule in the list has an Apply to past button', 'onclick="applyImportRuleToPast(${idx})"' in app)
