// The bank window on a Mac (WebKit, no debugging port): the same page object bank.mjs gives on Windows, driven through
// macOS Accessibility by macbank.py. Clicks and typing are real mouse and keyboard events, as on Windows.
//
// A scene's JavaScript can't run in this window, so the few expressions the scene files use are read for what they ask:
//   document.querySelector('sel'), document.getElementById('id'), location.pathname.endsWith('/x'), joined by &&.
import { spawn } from 'node:child_process';
import { readFileSync, mkdtempSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { sleep } from './cdp.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const HOST = new URL(process.env.GW_DEMO_SITE || 'https://groundworkfinance.app').hostname;
const SHOTS = mkdtempSync(join(tmpdir(), 'gw_macbank_'));
let helper = null;

function server() {
  if (helper) return helper;
  const proc = spawn(process.env.GW_MAC_PY || 'python3', [join(HERE, 'macbank.py')], { stdio: ['pipe', 'pipe', 'inherit'] });
  const waiting = [];
  let buf = '';
  proc.stdout.on('data', (d) => {
    buf += d;
    let i;
    while ((i = buf.indexOf('\n')) >= 0) { const line = buf.slice(0, i); buf = buf.slice(i + 1); waiting.shift()?.(JSON.parse(line)); }
  });
  let chain = Promise.resolve();
  const ask = (q) => (chain = chain.then(() => new Promise((res, rej) => {
    waiting.push((a) => (a.ok ? res(a.value) : rej(new Error('Bank window (Mac): ' + a.error))));
    proc.stdin.write(JSON.stringify(q) + '\n');
  })));
  proc.unref();
  helper = { ask, proc };
  return helper;
}

const ID_AS = { __gwBarHost: 'b' };      // Groundwork's bar: its host is left out of the tree; its own box (id "b") is not

// The clauses of a scene's expression, each {sel} or {path}, possibly negated.
function clauses(expr) {
  const out = [];
  for (let part of String(expr).split('&&')) {
    part = part.trim();
    let neg = false;
    while (part.startsWith('!')) { neg = !neg; part = part.slice(1).trim(); }
    let m;
    if ((m = part.match(/querySelector\(\s*['"](.+?)['"]\s*\)/))) out.push({ sel: m[1], neg });
    else if ((m = part.match(/getElementById\(\s*['"](.+?)['"]\s*\)/))) out.push({ sel: '#' + (ID_AS[m[1]] || m[1]), neg });
    else if ((m = part.match(/location\.pathname\.endsWith\(\s*['"](.+?)['"]\s*\)/))) out.push({ path: m[1], neg });
    else if (part === '1' || part === 'true') out.push({ always: true, neg });
    else throw new Error('Bank window (Mac) cannot read the expression: ' + part);
  }
  // "!!x" is a plain test: two negations cancel
  return out;
}

async function test(expr) {
  const { ask } = server();
  for (const c of clauses(expr)) {
    let v;
    if (c.always) v = true;
    else if (c.sel) v = await ask({ op: 'has', sel: c.sel });
    else v = new URL(await ask({ op: 'url' })).pathname.endsWith(c.path);
    if (v === c.neg) return false;
  }
  return true;
}

function focusSel(expr) {
  const c = clauses(expr).find((x) => x.sel);
  if (!c) throw new Error('Bank window (Mac): no element in ' + expr);
  return c.sel;
}

export async function macBankWindow(ms = 45000) {
  const { ask } = server();
  const end = Date.now() + ms;
  let w = null;
  while (Date.now() < end && !(w = await ask({ op: 'find', host: HOST }))) await sleep(400);
  if (!w) throw new Error(`No bank window on ${HOST} showed up. Is Accessibility allowed for this program?`);
  await sleep(600);
  const page = {
    target: w,
    alive: () => true,
    async eval(expr) {
      if (String(expr).includes('window.__vis')) return undefined;          // the app's helpers: not for this window
      if (String(expr).trim() === '1') return !!(await ask({ op: 'find', host: HOST }));
      return test(expr);
    },
    async waitFor(expr, ms = 20000) {
      const stop = Date.now() + ms;
      while (Date.now() < stop) {
        try { if (await test(expr)) return true; } catch (e) { if (/cannot read/.test(e.message)) throw e; }
        await sleep(300);
      }
      throw new Error('Bank window: timed out waiting for ' + expr);
    },
    async focusRect(expr) {
      const r = await ask({ op: 'rect', sel: focusSel(expr), scroll: true });
      return r && { x: Math.max(0, r.x), y: Math.max(0, r.y), w: r.w, h: r.h };
    },
    async click(sel, text = '') { await sleep(150); await ask({ op: 'click', sel, text }); },
    async type(sel, text) { await sleep(150); await ask({ op: 'type', sel, text }); },
    async typeShownCode() {
      const code = (await ask({ op: 'text', sel: '.code' })).replace(/\D/g, '').slice(0, 6);
      if (!/^\d{6}$/.test(code)) throw new Error('Bank window: no code on the page');
      await page.type('#code', code);
    },
    async size() { return ask({ op: 'size' }); },
    async shot() { const f = join(SHOTS, `s${Date.now()}.png`); await ask({ op: 'shot', path: f }); return readFileSync(f); },
    async title() { return ask({ op: 'title' }); },
    close() { try { proc.stdin.end(); proc.kill(); } catch { /* gone */ } },
  };
  return page;
}

export async function macBankClosed(ms = 60000) {
  const { ask } = server();
  const end = Date.now() + ms;
  while (Date.now() < end && (await ask({ op: 'find', host: HOST }))) await sleep(500);
}
