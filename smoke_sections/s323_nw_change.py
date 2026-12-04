"""Item 119 C-1.0, found 2026-11-20 (Rob: "the net worth page is still broke?"): the change shown beside net worth.

A month's snapshot is taken on the month's first open and kept, so it falls behind today's figure as the month goes on.
The Net Worth page, the Dashboard tile and "What changed" all showed this month's snapshot minus last month's beside
TODAY's net worth: "$34,561.30 ▲ +$1,730.00 vs Oct 2026" on the sample household, where October was $32,530.

    C1  the change is today's figure minus the last month recorded before this one: headline - change = that month
    C2  this month's own snapshot is never the "before"; a month without figures is skipped; no earlier month, no change
    C3  every place that shows the change uses that one rule - none compares two snapshots any more
    C4  the proof: the old rule (snapshot minus snapshot), put back, fails C1
"""
import json
import os
import re
import shutil
import subprocess
import tempfile

HISTORY = [{'date': '2026-09', 'month_label': 'Sep 2026', 'net_worth': 30480.75, 'without_figures': False},
           {'date': '2026-10', 'month_label': 'Oct 2026', 'net_worth': 32530.00, 'without_figures': False},
           {'date': '2026-11', 'month_label': 'Nov 2026', 'net_worth': 17610.00, 'without_figures': False}]

OLD_RULE = """function _nwChange(live, history) {            // the bug: this month's snapshot minus last month's
  const rows = history || [];
  if (rows.length < 2) return null;
  const a = rows[rows.length - 2], b = rows[rows.length - 1];
  return { diff: Math.round((b.net_worth - a.net_worth) * 100) / 100, label: a.month_label };
}"""


def _cases(node, fn):
    js = fn + """
const H = %s, today = new Date(2026, 10, 20);
const out = [];
const c1 = _nwChange(34561.30, H, today);
if (!c1 || Math.abs(c1.diff - 2031.30) > 0.005 || c1.label !== 'Oct 2026') out.push('C1 change ' + JSON.stringify(c1) + ', want +2031.30 since Oct 2026');
else if (Math.abs((34561.30 - c1.diff) - 32530.00) > 0.005) out.push('C1 headline - change is not October');
if (_nwChange(17610, [H[2]], today) !== null) out.push('C2 this month alone gave a change');
const gap = [H[0], Object.assign({}, H[1], {without_figures: true}), H[2]];
const c2 = _nwChange(34561.30, gap, today);
if (!c2 || c2.label !== 'Sep 2026') out.push('C2 a month without figures was used: ' + JSON.stringify(c2));
const c3 = _nwChange(-1200.50, [{date: '2026-10', month_label: 'Oct 2026', net_worth: -900, without_figures: false}], today);
if (!c3 || Math.abs(c3.diff + 300.50) > 0.005) out.push('C1 a negative net worth: ' + JSON.stringify(c3));
console.log(JSON.stringify(out));
""" % json.dumps(HISTORY)
    with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
        f.write(js)
    try:
        r = subprocess.run([node, f.name], capture_output=True, text=True, timeout=60)
    finally:
        os.unlink(f.name)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return ['node failed: ' + (r.stderr or '')[:160]]


def run(ctx):
    check, app = ctx.check, ctx.app_src
    i = app.index('function _nwChange(')
    fn = app[i:app.index('\n}\n', i) + 2]

    node = shutil.which('node')
    if not node:
        check('s323 C1-C4 skipped: node is not available to run the app\'s code', True)
    else:
        wrong = _cases(node, fn)
        check(f's323 C1/C2 the change is today\'s figure against the last month recorded before this one ({wrong})',
              wrong == [])
        caught = _cases(node, OLD_RULE)
        check(f's323 C4 the old rule, snapshot minus snapshot, put back, fails the check ({len(caught)} failures)',
              bool(caught))

    # C3: every place that shows the change uses the one rule
    upd = app[app.index('function _updateNWDelta('):]
    upd = upd[:upd.index('\n}\n')]
    dash = app[app.index('let nwDeltaHTML = '):]
    dash = dash[:dash.index('let html = ')]
    wc = app[app.index('// ── Net worth: today'):]
    wc = wc[:wc.index('// ── Debt:')]
    two_snaps = re.compile(r'(_nwHistory|\bnw)\[\s*(_nwHistory|nw)\.length\s*-\s*2\s*\]')
    check('s323 C3 the Net Worth page, the Dashboard tile and What changed all use _nwChange, none compares two snapshots',
          all('_nwChange(' in part and not two_snaps.search(part) for part in (upd, dash, wc))
          and "if (typeof _updateNWDelta === 'function') _updateNWDelta(netWorth);" in app)
