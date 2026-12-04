"""QA round 3 (2026-11-13): Google Flights' Continue on macOS, and three Trips fixes in app.js.

    M1  on macOS, Google's Continue (form.submit() on a POST form, target=_blank) opens a window in the same engine
        and the POST arrives with its fields u, w - pywebview 6.2's own handler drops it (nothing opened). Measured in
        pywebview's Cocoa engine in a subprocess against a local stand-in for /travel/clk/f that records what
        arrives, with and without bank_window.keep_new_windows_in_engine('darwin'). Never a real airline or bank site.
    M2  the airline window reads nothing (R1): no pywebview bridge and no message handler reach its page; it has its
        own delegate (so its own links and new windows work), is kept alive, and is titled from its address
    M3  "Show my trip budget" re-renders the itemized list when the budget changes while it is open ($2,281.30 total
        while the list said $2,278.00)
    M4  the cushion line keeps cents ("10% of the lines above" read $207.00 for $207.10)
    M5  the Google fare watch keeps watching while the window is open, so a second, different Continue is offered
Skipped, with a check that says why, off macOS or with no GUI session.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_CHILD = r'''
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
MODE, BASE = sys.argv[1], sys.argv[2]
sys.path.insert(0, BASE)
seen = []

AIRLINE = (b'<title>A page title that must not be read</title><p>airline (POST)</p><script>'
           b'var b = window.webkit && window.webkit.messageHandlers || {};'
           b'fetch("/probe?pywebview=" + (typeof window.pywebview) + "&jsBridge=" + (typeof b.jsBridge)'
           b' + "&browserDelegate=" + (typeof b.browserDelegate));</script>')


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _reply(self, body):
        self.send_response(200); self.send_header('Content-Type', 'text/html'); self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        seen.append({'method': 'GET', 'path': self.path})
        self._reply(b'<p>airline (GET)</p>')

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        seen.append({'method': 'POST', 'path': self.path, 'body': self.rfile.read(n).decode()})
        self._reply(AIRLINE)


srv = HTTPServer(('127.0.0.1', 0), H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

import webview
import bank_window
patched = bank_window.keep_new_windows_in_engine('darwin') if MODE == 'fix' else None

html = (f'<form id=f method=post target=_blank action="http://127.0.0.1:{port}/travel/clk/f?t=1">'
        '<input name=u value=abc><input name=w value=xyz></form><p>google stand-in</p>')


def drive(window):
    time.sleep(1.5)
    window.evaluate_js('document.getElementById("f").submit()')
    for _ in range(40):
        time.sleep(0.25)
        if any(s['path'].startswith('/probe') for s in seen):
            break
    time.sleep(0.5)
    wins = []
    for win, view, delegate in bank_window._airline_windows:
        wins.append({'title': str(win.title()), 'visible': bool(win.isVisible()),
                     'ui_delegate': view.UIDelegate() is delegate, 'nav_delegate': view.navigationDelegate() is delegate})
    print('S313 ' + json.dumps({'mode': MODE, 'patched': patched, 'seen': seen, 'windows': wins}))
    sys.stdout.flush()
    os._exit(0)


w = webview.create_window('s313 stand-in', html=html, width=500, height=300)
webview.start(drive, w, gui='cocoa', private_mode=True)
'''


def _gui_session():
    """Why no GUI session is available here, or None if one is."""
    try:
        name = subprocess.run(['launchctl', 'managername'], capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception as e:
        return f'launchctl managername failed ({e})'
    return None if name == 'Aqua' else f'the session is {name or "unknown"}, not Aqua'


def _engine_run(base, mode, tmp):
    script = Path(tmp) / 's313_child.py'
    script.write_text(_CHILD, encoding='utf-8')
    try:
        p = subprocess.run([sys.executable, str(script), mode, str(base)], capture_output=True, text=True,
                           timeout=45, cwd=tmp)
    except subprocess.TimeoutExpired:
        return None, 'the engine run timed out'
    for line in p.stdout.splitlines():
        if line.startswith('S313 '):
            return json.loads(line[5:]), None
    return None, f'no result from the engine (exit {p.returncode}): {p.stderr.strip()[-300:]}'


def _fn(src, name):
    m = re.search(r'\n(?:async )?function ' + name + r'\(.*?\n\}\n', src, re.S)
    return m.group(0) if m else ''


def run(ctx):
    check, app = ctx.check, ctx.app_src

    # ── M1 / M2: the Cocoa engine, with and without the fix ───────────────────────────────────────────────────────
    why = None if sys.platform == 'darwin' else f'not macOS ({sys.platform})'
    why = why or _gui_session()
    if why is None:
        try:
            import webview  # noqa: F401
            from webview.platforms import cocoa  # noqa: F401
        except Exception as e:
            why = f'pywebview\'s Cocoa engine is not importable ({e})'
    if why:
        check(f's313 M1/M2 skipped: {why}', True)
    else:
        tmp = tempfile.mkdtemp(prefix='gw_s313_')
        stock, err1 = _engine_run(ctx.BASE, 'stock', tmp)
        fixed, err2 = _engine_run(ctx.BASE, 'fix', tmp)
        if err1 or err2:
            print('        ', err1 or '', err2 or '')
        posts = lambda r: [s for s in (r or {}).get('seen', []) if s['method'] == 'POST']
        check('s313 M1 without the fix pywebview drops Continue: no request reaches /travel/clk/f (the bug, measured)',
              stock is not None and not posts(stock)
              and not any(s['path'].startswith('/travel/clk/f') for s in stock['seen']))
        check('s313 M1 with the fix the POST arrives at /travel/clk/f?t=1 with its fields, body u=abc&w=xyz',
              fixed is not None and fixed['patched'] is True
              and posts(fixed) == [{'method': 'POST', 'path': '/travel/clk/f?t=1', 'body': 'u=abc&w=xyz'}])
        probe = [s['path'] for s in (fixed or {}).get('seen', []) if s['path'].startswith('/probe')]
        check('s313 M2 the airline page gets no pywebview, no jsBridge, no browserDelegate handler (R1)',
              probe == ['/probe?pywebview=undefined&jsBridge=undefined&browserDelegate=undefined'])
        wins = (fixed or {}).get('windows') or []
        check('s313 M2 one airline window, kept alive and visible, with its own UI and navigation delegate',
              len(wins) == 1 and wins[0]['visible'] and wins[0]['ui_delegate'] and wins[0]['nav_delegate'])
        check('s313 M2 the airline window is titled from its address, never from the page',
              len(wins) == 1 and wins[0]['title'] == 'Airline site - 127.0.0.1')

    # ── M3 - M5: app.js, Trips ────────────────────────────────────────────────────────────────────────────────────
    upd = _fn(app, 'tripUpdateBudget')
    after = upd.split('_tripBudgetData = {', 1)[-1]
    check('s313 M3 tripUpdateBudget re-renders the itemized list when "Show my trip budget" is open',
          "_renderTripBudgetFallback(budgetContent, g('tripAIBadge'), _tripBudgetData)" in after
          and "g('tripBudgetOutput')?.style.display !== 'none'" in after)
    buf = re.search(r'const buffer\s*=\s*([^;]+);', upd)
    subtotal = 2071.0
    try:
        cushion = eval(buf.group(1).replace('Math.round', 'round'), {'round': lambda x: int(x + 0.5), 'subtotal': subtotal})   # JS rounding
    except Exception:
        cushion = None
    check('s313 M4 the cushion keeps cents: 10% of $2,071.00 is $207.10, not $207.00', cushion == 207.1)
    check('s313 M4 the total is the lines plus the cushion, to the cent',
          'const total    = Math.round((subtotal + buffer) * 100) / 100;' in upd)

    node = shutil.which('node')
    watch = _fn(app, '_watchGoogleFare')
    if not node or not watch:
        check(f's313 M5 skipped: {"node is not on PATH" if not node else "_watchGoogleFare not found"}', bool(watch))
        return
    runner = watch + r'''
let tick = null, cleared = 0; const offers = [];
const setInterval = (f) => { tick = f; return 1; }; const clearInterval = () => { cleared++; };
let _googleFareTimer = null, _googleFareTrip = null;
const answers = [{fare: 412.5, at: 't1'}, {fare: 412.5, at: 't1'}, {fare: null, at: null}, {fare: 389, at: 't2'}];
let i = 0; const API = {get: async () => answers[Math.min(i++, answers.length - 1)]};
const _offerGoogleFare = (f) => offers.push(f);
(async () => { _watchGoogleFare({}); for (let k = 0; k < 5; k++) await tick();
  console.log(JSON.stringify({offers, cleared})); })();'''
    p = subprocess.run([node, '-e', runner], capture_output=True, text=True, encoding='utf-8', timeout=60)
    try:
        out = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        print('        node stderr:', p.stderr[-800:])
        out = {}
    check('s313 M5 the fare watch keeps going after the first fare and offers the second, different Continue, '
          'each once', out.get('offers') == [412.5, 389] and out.get('cleared') == 1)
