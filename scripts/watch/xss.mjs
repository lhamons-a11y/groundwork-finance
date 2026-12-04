// The security run's in-page check (gw 2.0/UPDATES_AND_WATCH.md W11 S4). Opens Groundwork's own page on a dev server
// whose household holds names and descriptions with script hidden in them (planted by security.py), visits every page
// and every Settings tab, and reports:
//   ran  - a planted script that RAN (window.__gwXss collected its mark), per page
//   raw  - planted markup drawn as real elements (an <img src=x> or <svg> the page built from data), per page
// Prints one JSON line. Headless Chrome on a throwaway profile; the page is 127.0.0.1 only.
//   node scripts/watch/xss.mjs http://127.0.0.1:8798 gwXssProbe
import { launch, newPage, sleep } from '../site_video/cdp.mjs';

const [base, mark] = process.argv.slice(2);
const chrome = await launch({ width: 1400, height: 900, port: 9341 });
const out = { views: 0, ran: {}, raw: {} };
try {
  const page = await newPage(chrome, base + '/');
  await sleep(3000);
  // a first launch shows the terms: this is a throwaway household
  await page.eval(`(() => { const c = [...document.querySelectorAll('input[type=checkbox]')].find(e => e.offsetParent);
    if (c && document.body.innerText.includes('Before you begin')) { c.click();
      const b = [...document.querySelectorAll('button')].find(b => b.offsetParent && /Agree/.test(b.textContent)); if (b) b.click(); } })()`);
  await sleep(2500);
  const views = await page.eval(`[...document.querySelectorAll('.nav-item[data-view]')].map(e => e.dataset.view)`) || [];
  const probe = (where) => page.eval(`(() => {
      const ran = (window.__gwXss || []).slice(); window.__gwXss = [];
      const raw = [...document.querySelectorAll('img[src="x"], svg[onload]')].filter(e => (e.outerHTML || '').includes('gwXss')).length;
      return {ran, raw}; })()`);
  const record = (where, r) => {
    if (r && r.ran && r.ran.length) out.ran[where] = r.ran;
    if (r && r.raw) out.raw[where] = r.raw;
  };
  for (const v of views) {
    await page.eval(`try { showView(${JSON.stringify(v)}) } catch (e) {}`);
    await sleep(2200);
    out.views += 1;
    record(v, await probe(v));
    if (v === 'settings') {
      const tabs = await page.eval(`[...document.querySelectorAll('#view-settings button')].filter(b => b.offsetParent && b.textContent.trim().length < 24).map(b => b.textContent.trim())`) || [];
      for (const t of tabs.slice(0, 8)) {
        await page.eval(`(() => { const b = [...document.querySelectorAll('#view-settings button')].find(b => b.offsetParent && b.textContent.trim() === ${JSON.stringify(t)}); if (b) b.click(); })()`);
        await sleep(1200);
        record('settings: ' + t, await probe('settings: ' + t));
      }
    }
  }
  // the audit page and the "What looks wrong?" list draw account names and descriptions too
  await page.eval(`try { openAuditChooser() } catch (e) {}`);
  await sleep(1500);
  record('what looks wrong', await probe('chooser'));
  await page.eval(`try { (S.accounts || []).slice(0, 2).forEach(a => openAccountAudit(a.id, '2026-01')) } catch (e) {}`);
  await sleep(2500);
  record('balance audit', await probe('audit'));
} catch (e) {
  out.error = String(e && e.stack || e).slice(0, 400);
} finally {
  await chrome.close();
}
console.log(JSON.stringify(out));
