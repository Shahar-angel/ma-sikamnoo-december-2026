// Offline browser E2E for P5 round 1 (no network, no real Supabase): starts backend/tests/e2e_server.py (real app + real static
// frontend + in-memory fake Supabase) and drives Chrome with puppeteer-core from tools/a11y. Also runs axe on every page and state at
// 1280 / 200% / 320. Usage: npm test   (env: PYTHON = python with the backend venv, A11Y_CHROME = chrome.exe, SHOTS_DIR = screenshot folder)
import { spawn, execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const a11yDir = resolve(here, '../../tools/a11y');
const backend = resolve(here, '../../backend');
const puppeteer = createRequire(join(a11yDir, 'package.json'))('puppeteer-core');
const { check } = await import(pathToFileURL(join(a11yDir, 'run.mjs')).href);
const { report, DEFAULT_CHROME } = await import(pathToFileURL(join(a11yDir, 'lib.mjs')).href);
const SHOTS = process.env.SHOTS_DIR;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

// ---- server ----
const py = spawn(process.env.PYTHON || 'python', ['-B', '-m', 'tests.e2e_server'], { cwd: backend, stdio: ['ignore', 'pipe', 'inherit'] });
const stop = () => { try { if (process.platform === 'win32') execFileSync('taskkill', ['/pid', String(py.pid), '/T', '/F'], { stdio: 'ignore' }); else py.kill(); } catch {} };
process.on('exit', stop);
const base = await new Promise((ok, no) => {
  let buf = '';
  py.stdout.on('data', (d) => { buf += d; const m = buf.match(/READY (http:\/\/\S+)/); if (m) ok(m[1]); });
  py.on('exit', (c) => no(new Error('server exited ' + c)));
  setTimeout(() => no(new Error('server start timeout')), 30000);
});
for (let i = 0; i < 50; i++) { try { if ((await fetch(base + '/health')).ok) break; } catch {} await new Promise((r) => setTimeout(r, 200)); }

// ---- tiny runner ----
const failures = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let seeded = false; // ONLY=<regex>: after the seed step, run just the matching steps (to repeat one failure quickly)
async function step(name, fn, limit = 90) {
  if (name.startsWith('seed:')) seeded = true; else if (process.env.ONLY && seeded && !new RegExp(process.env.ONLY).test(name)) return;
  const t0 = Date.now();
  try { await Promise.race([fn(), new Promise((_, no) => setTimeout(() => no(new Error('step timed out after ' + limit + 's')), limit * 1000))]); console.log(`ok   [${((Date.now() - t0) / 1000).toFixed(1)}s] ` + name); } catch (e) { failures.push(name); console.log('FAIL ' + name + '\n       ' + String(e.message).split('\n')[0]);
    console.log('       ' + (/e2e\.mjs:\d+:\d+/.exec(e.stack || '') || ['no line'])[0]); // where it stopped, and what the page showed (made-up data only)
    console.log('       at ' + await page.evaluate(() => JSON.stringify({ url: location.pathname + location.search, status: document.querySelector('#status')?.textContent, alert: document.querySelector('#alert')?.textContent, dlg: document.querySelector('dialog')?.textContent.slice(0, 200), content: document.querySelector('#content')?.textContent.slice(0, 200) })).catch(() => '?')); }
}
const eq = (a, b, what) => { if (a !== b) throw new Error(`${what}: expected ${JSON.stringify(b)}, got ${JSON.stringify(a)}`); };
const has = (s, sub, what) => { if (!String(s).includes(sub)) throw new Error(`${what}: ${JSON.stringify(s)} lacks ${JSON.stringify(sub)}`); };

const browser = await puppeteer.launch({ executablePath: process.env.A11Y_CHROME || DEFAULT_CHROME, headless: true, args: ['--no-sandbox'] });
const page = await browser.newPage();
await page.evaluateOnNewDocument(() => { window.__opened = []; window.open = (u) => { window.__opened.push(String(u)); return null; };
  window.SpeechRecognition = class { start() { setTimeout(() => { this.onresult?.({ results: [[{ transcript: window.__say }]] }); this.onend?.(); }, 10); } stop() {} };
  // the shared recorder: off by default (the old recognizer stub above answers), on with localStorage.__rec = 1 (a fake MediaRecorder and getUserMedia; the blob is 3000 bytes unless window.__recSize says otherwise)
  let rec = false; try { rec = !!localStorage.getItem('__rec'); } catch {} // about:blank has no storage
  if (!rec) window.MediaRecorder = undefined;
  else {
    window.MediaRecorder = class { static isTypeSupported(t) { return /webm|mp4/.test(t); } constructor(s, o) { this.mimeType = (o && o.mimeType) || 'audio/webm'; this.state = 'inactive'; } start() { this.state = 'recording'; window.__recStarts = (window.__recStarts || 0) + 1; }
      stop() { this.state = 'inactive'; setTimeout(() => { const n = window.__recSize === undefined ? 3000 : window.__recSize; if (n) this.ondataavailable?.({ data: new Blob([new Uint8Array(n)], { type: this.mimeType }) }); this.onstop?.(); }, 5); } };
    navigator.mediaDevices.getUserMedia = async () => { if (window.__deny) throw Object.assign(new Error('denied'), { name: 'NotAllowedError' }); return { getTracks: () => [{ stop() { window.__released = (window.__released || 0) + 1; } }] }; };
  }
}); // WhatsApp: recorded, never opened; a stub recognizer says window.__say // WhatsApp: recorded, never opened
const PHONE = { width: 375, height: 700, deviceScaleFactor: 1 };
await page.setViewport(PHONE);
const SLOW = Number(process.env.E2E_SLOW) || 1; // shortcut: the shared CI runner stalls for seconds at random (a different step timed out on each run), so CI waits 3x longer; upgrade by finding a real stall if one step keeps failing
page.setDefaultTimeout(25000 * SLOW);
// A "done" line is announced a tick after the value it reports and pushes the page down (65px on the opening card), so a click aimed
// in between lands beside its button. Every click first waits for its target to stand still.
const realClick = page.click.bind(page);
page.click = async (sel, options) => {
  await page.waitForFunction((s) => { const n = document.querySelector(s); if (!n) return false; const y = n.getBoundingClientRect().top; return new Promise((r) => setTimeout(() => r(n.getBoundingClientRect().top === y), 80)); }, {}, sel);
  return realClick(sel, options);
};
page.on('pageerror', (e) => failures.push('pageerror: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|ERR_/.test(m.text())) failures.push('console error: ' + m.text()); });

// request rules: abort the API (offline), or answer one request with a canned response
const rules = { abortApi: false, once: new Map(), re: [] };
await page.setRequestInterception(true);
page.on('request', (req) => {
  const u = new URL(req.url());
  if (rules.mailOff && u.pathname === '/config.js') return fetch(req.url()).then((r) => r.text()).then((t) => req.respond({ status: 200, contentType: 'application/javascript', body: t.replace('"customerEmail": true', '"customerEmail": false') }));
  if (u.pathname.startsWith('/api/v1/')) {
    if (rules.abortApi) return req.abort('internetdisconnected');
    const k = `${req.method()} ${u.pathname}`;
    const hit = rules.re.findIndex((r) => r.re.test(k));
    if (hit >= 0) { const [r] = rules.re.splice(hit, 1); return req.respond({ status: r.res.status, contentType: 'application/json', body: JSON.stringify(r.res.body) }); }
    if (rules.once.has(k)) { const r = rules.once.get(k); rules.once.delete(k); return req.respond({ status: r.status, contentType: 'application/json', body: JSON.stringify(r.body) }); }
  }
  req.continue();
});

if (process.env.E2E_DEBUG) page.on('response', async (r) => { if (r.url().includes('/api/v1/')) console.log('  api', r.request().method(), r.status(), (await r.text().catch(() => '')).slice(0, 200)); });
if (process.env.E2E_TRACE) { const T0 = Date.now(); const lg = (...a) => console.log('  T', ((Date.now() - T0) / 1000).toFixed(2), ...a);
  page.on('request', (r) => { if (r.url().includes('/api/v1/') && r.method() !== 'GET') lg('REQ', r.method(), new URL(r.url()).pathname); });
  page.on('requestfinished', (r) => { if (r.url().includes('/api/v1/') && r.method() !== 'GET') lg('FIN', r.method(), new URL(r.url()).pathname, r.response()?.status()); });
  page.on('requestfailed', (r) => { if (r.url().includes('/api/v1/')) lg('FAILED', r.method(), new URL(r.url()).pathname, r.failure()?.errorText); });
  page.on('framenavigated', (f) => { if (f === page.mainFrame()) lg('NAV', f.url()); });
  globalThis.lg = lg; }
const go = (path) => page.goto(base + path, { waitUntil: 'networkidle0' });
const text = (sel) => page.$eval(sel, (n) => n.textContent.trim());
// G-20: a binding answer on the customer's page (approve an estimate, an addition or a permission; decline a visit) asks once more inside the page
const waitText = (sel, sub, ms = 8000 * SLOW) => page.waitForFunction((s, t) => document.querySelector(s)?.textContent.includes(t), { timeout: ms }, sel, sub)
  .catch(async (e) => { throw new Error(`${e.message}: ${sel} never showed "${sub}": ${(await page.$eval(sel, (n) => n.textContent).catch(() => '')).slice(0, 900)}`); });
const type = async (sel, v) => { // the value must be there before anything reads it: a lost keystroke (slow CI, focus) is filled in directly
  await page.$eval(sel, (n) => { n.value = ''; }); if (v) await page.type(sel, v);
  if (await page.$eval(sel, (n) => n.value) !== v) await page.$eval(sel, (n, x) => { n.value = x; n.dispatchEvent(new Event('input', { bubbles: true })); }, v);
};
const nav = (fn) => Promise.all([page.waitForNavigation({ waitUntil: 'networkidle0' }), fn()]);
const path = () => new URL(page.url()).pathname;
const ctl = async (what, v) => (await fetch(`${base}/_ctl/${what}/${v}`)).text();
const closeSheet = async () => { await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('dialog')); };
const shot = async (name) => { if (SHOTS) { await page.setViewport(PHONE); await page.screenshot({ path: join(SHOTS, name + '.png') }); } };
const active = () => page.evaluate(() => { const a = document.activeElement; return { id: a.id, tag: a.tagName, text: (a.textContent || '').trim().slice(0, 30), outline: getComputedStyle(a).outlineWidth, style: getComputedStyle(a).outlineStyle }; });
const store = () => page.evaluate(() => JSON.stringify([{ ...sessionStorage }, { ...localStorage }]));
const overflow = () => page.evaluate(() => ({ v: document.scrollingElement.scrollHeight - innerHeight, h: document.scrollingElement.scrollWidth - innerWidth }));

const EMAIL = 'dana@example.co', PASS = 'correct-horse-9', HTML_NAME = 'דנה <b>כהן</b>';

// ---------- flows ----------
await step('guard: home without a session goes to login (next=home)', async () => {
  await go('/pages/home.html'); eq(path(), '/pages/login.html', 'path'); has(page.url(), 'next=home', 'url');
});

await step('login: empty submit shows linked errors, focus on the first, alert text', async () => {
  await go('/pages/login.html'); await shot('login');
  await page.click('#submit');
  eq(await text('#email-err'), 'יש להזין אימייל', 'email error');
  eq(await page.$eval('#email', (n) => n.getAttribute('aria-invalid')), 'true', 'aria-invalid');
  has(await page.$eval('#email', (n) => n.getAttribute('aria-describedby')), 'email-err', 'describedby');
  eq((await active()).id, 'email', 'focus');
  await waitText('#alert', 'יש להזין'); await shot('login-error');
  await page.type('#email', 'not-an-email'); await page.click('#submit');
  has(await text('#email-err'), 'כתובת האימייל אינה תקינה', 'bad email');
});

await step('invite-only: no signup page; login says so; an invited account logs in, accepts the terms once, and lands on the profile (first login)', async () => {
  eq((await fetch(base + '/pages/signup.html')).status, 404, 'no signup page');
  await go('/pages/login.html'); eq(await text('#invite-only'), 'ההרשמה בהזמנה בלבד', 'notice'); eq(await page.$$eval('a[href*=signup]', (n) => n.length), 0, 'no signup link'); await shot('login');
  await ctl('adduser', EMAIL + '|' + PASS + '|1|0'); // the owner invited this person (Supabase dashboard); the terms are not accepted yet
  await type('#email', EMAIL); await type('#password', PASS); await nav(() => page.click('#submit'));
  await page.waitForFunction(() => location.pathname === '/pages/terms.html', { timeout: 8000 * SLOW }); // the gate: nothing opens before the terms are accepted
  eq(await text('#h1'), 'לפני שמתחילים', 'terms h1'); eq(await ctl('count', 'terms_acceptances'), '0', 'nothing recorded yet'); await shot('terms');
  has(await page.$eval('a[href="/pages/privacy.html"]', (n) => n.textContent), 'מדיניות פרטיות', 'privacy link');
  await nav(() => page.click('#accept'));
  eq(await ctl('count', 'terms_acceptances'), '1', 'acceptance recorded');
  await page.waitForFunction(() => location.pathname === '/pages/profile.html', { timeout: 8000 * SLOW }); // no profile yet: home sends it to the profile form
});

await step('profile first login: welcome, validation, HTML kept as text, saves and goes home', async () => {
  await page.waitForSelector('#form:not([hidden])');
  has(await text('#status'), 'ברוכים הבאים', 'welcome'); await shot('profile-first');
  eq(await page.$eval('#vat_add', (n) => n.checked), true, 'VAT default: add'); eq(await page.$eval('#vat_exempt', (n) => n.checked), false, 'exempt is not the default');
  await page.click('#submit'); eq(await text('#full_name-err'), 'יש להזין שם מלא', 'name required'); eq((await active()).id, 'full_name', 'focus');
  await type('#full_name', HTML_NAME); await type('#phone', 'abc'); await page.click('#submit');
  has(await text('#phone-err'), 'אינו תקין', 'phone'); eq((await active()).id, 'phone', 'focus');
  await type('#phone', '050-123 4567'); await type('#business_name', '<img src=x onerror=alert(1)>');
  // owner notes 18.12: the accessibility contact starts as the owner (name and phone typed above); no diagnosis visits by default
  eq(await page.$eval('#diag_on', (n) => n.checked), true, 'diagnosis visits on by default'); eq(await page.$eval('#a11y_contact_name', (n) => n.value), HTML_NAME, 'a11y name follows the owner'); eq(await page.$eval('#a11y_contact_phone', (n) => n.value), '050-123 4567', 'a11y phone follows the owner');
  eq(await page.$eval('#a11y_contact_email', (n) => n.value), EMAIL, 'a11y mail starts as the sign-in address');
  await page.$eval('#a11y_contact_email', (n) => { n.value = ''; n.dispatchEvent(new Event('input', { bubbles: true })); });
  await page.click('#submit'); eq((await active()).id, 'a11y_contact_email', 'focus on the one thing still missing');
  has(await text('#a11y_contact_email-err'), 'יש להזין אימייל', 'a11y mail required'); await type('#a11y_contact_email', 'no-at'); await page.click('#submit'); has(await text('#a11y_contact_email-err'), 'אינה תקינה', 'a11y mail format');
  await type('#a11y_contact_name', 'רכז <b>בדוי</b>'); await type('#a11y_contact_phone', '050-0000000'); await type('#a11y_contact_email', 'a11y@example.test');
  await page.click('#submit'); has(await text('#notif_yes-err'), 'בחרו אם לקבל התראות', 'the one notification choice is required'); eq((await active()).id, 'notif_yes', 'focus on the choice'); await page.click('label[for=notif_no]');
  await type('#full_name', HTML_NAME + ' '); eq(await page.$eval('#a11y_contact_name', (n) => n.value), 'רכז <b>בדוי</b>', 'what the owner typed is not overwritten');
  await nav(() => page.click('#submit'));
  eq(path(), '/pages/home.html', 'path');
  await waitText('#h1', 'דנה');
  eq(await text('#h1'), 'שלום ' + HTML_NAME, 'h1 literal text');
  eq(await page.$$eval('#h1 *, #content b, #content img', (n) => n.length), 0, 'no injected elements');
  await shot('home');
});

await step('first use: one short screen with four steps, shown once; the menu opens it again', async () => {
  await page.waitForSelector('dialog[open] .intro');
  eq(await page.$$eval('.intro li', (n) => n.length), 4, 'four steps'); has(await text('.intro'), 'ביקורי אבחון פעילים', 'diagnosis visits are on'); eq(await text('dialog .sheet-head button'), 'דילוג', 'a quiet way out'); eq((await active()).id, 'intro-go', 'focus on the start button');
  await shot('intro');
  await page.setViewport({ width: 320, height: 640 }); eq((await overflow()).h <= 0, true, '320px'); await shot('intro-320'); await page.setViewport({ width: 1280, height: 800 }); await shot('intro-desktop'); await page.setViewport(PHONE);
  await page.click('#intro-go'); await page.waitForFunction(() => !document.querySelector('dialog'));
  await go('/pages/home.html'); await waitText('#h1', 'דנה'); await sleep(500); eq(await page.$('dialog'), null, 'only once');
  await page.click('#menu-btn'); await page.click('#menu-how'); await page.waitForSelector('dialog[open] .intro'); await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('dialog'));
  eq((await active()).id, 'menu-btn', 'focus back on the menu button');
});

await step('storage: session in sessionStorage only, no password, no tokens in localStorage', async () => {
  const s = await store();
  if (s.includes(PASS)) throw new Error('password found in storage');
  eq(await page.evaluate(() => Object.keys(localStorage).join()), 'ms.intro,ms.role', 'localStorage keys: only "the first-use screen was shown" and the chosen side');
  has(s, 'refresh_token', 'session');
});

await step('no-scroll at 375x700 and no sideways scroll at 320 (home, profile)', async () => {
  for (const p of ['/pages/home.html', '/pages/profile.html']) {
    await go(p); await page.waitForSelector('#content:empty, #content p');
    let o = await overflow(); if (o.h > 0) throw new Error(`${p} 375x700 sideways ${o.h}`); // both may scroll down (home leads with what waits), never sideways
    await page.setViewport({ width: 320, height: 640, deviceScaleFactor: 1 }); o = await overflow();
    if (o.h > 0) throw new Error(`${p} 320 horizontal overflow ${o.h}`);
    await page.setViewport(PHONE);
  }
});

await step('no-scroll at 375x700 on the login pages', async () => {
  for (const p of ['/pages/login.html', '/pages/forgot.html']) {
    await go(p); const o = await overflow(); if (o.v > 0 || o.h > 0) throw new Error(`${p} overflow ${JSON.stringify(o)}`);
  }
});

await step('profile: edit, save message, persists after reload', async () => {
  await go('/pages/profile.html'); await page.waitForSelector('#form:not([hidden])');
  eq(await page.$eval('#full_name', (n) => n.value), HTML_NAME, 'loaded name');
  await type('#business_name', 'אינסטלציה דנה'); await page.click('#submit'); await waitText('#status', 'הפרטים נשמרו');
  eq((await active()).id, 'submit', 'focus stays on the button');
  await go('/pages/profile.html'); await page.waitForSelector('#form:not([hidden])');
  eq(await page.$eval('#business_name', (n) => n.value), 'אינסטלציה דנה', 'persisted');
  eq(await page.$eval('#phone', (n) => n.value), '050-123 4567', 'phone persisted');
});

await step('409 on save: "הבקשה עודכנה, רעננו" and the form reloads from the server', async () => {
  rules.once.set('PUT /api/v1/profile', { status: 409, body: { error: { code: 'status_changed', message: 'ignored' } } });
  await type('#business_name', 'לא נשמר'); await page.click('#submit');
  await waitText('#alert', 'הבקשה עודכנה, רעננו');
  await page.waitForFunction(() => document.querySelector('#business_name').value === 'אינסטלציה דנה');
});

await step('server error message (Hebrew) is shown as the server wrote it', async () => {
  rules.once.set('PUT /api/v1/profile', { status: 422, body: { error: { code: 'validation_error', message: 'הנתונים שנשלחו אינם תקינים' } } });
  await page.click('#submit'); await waitText('#alert', 'הנתונים שנשלחו אינם תקינים');
});

await step('401 once: refresh token grant, request retried, page works', async () => {
  const before = (await ctl('calls', 0)).split('\n').filter((l) => l.includes('refresh_token')).length;
  rules.once.set('GET /api/v1/profile', { status: 401, body: { error: { code: 'unauthorized', message: 'נדרשת התחברות מחדש' } } });
  await go('/pages/home.html'); await waitText('#h1', 'דנה');
  const after = (await ctl('calls', 0)).split('\n').filter((l) => l.includes('refresh_token')).length;
  eq(after, before + 1, 'refresh calls');
});

await step('401 twice (session revoked): back to login, session cleared', async () => {
  rules.once.set('GET /api/v1/profile', { status: 401, body: { error: { code: 'unauthorized', message: 'x' } } });
  await page.evaluate(() => { const s = JSON.parse(sessionStorage['ms.session']); s.refresh_token = 'revoked'; sessionStorage['ms.session'] = JSON.stringify(s); });
  await page.goto(base + '/pages/home.html', { waitUntil: 'networkidle0' });
  eq(path(), '/pages/login.html', 'path'); eq(await page.evaluate(() => sessionStorage.getItem('ms.session')), null, 'cleared');
});

await step('wrong password: Hebrew message on the password field, focus there', async () => {
  await go('/pages/login.html'); await type('#email', EMAIL); await type('#password', 'wrong-password');
  await page.click('#submit'); await waitText('#password-err', 'האימייל או הסיסמה שגויים');
  eq((await active()).id, 'password', 'focus'); await shot('login-wrong');
});

await step('login by keyboard only (Tab order, typing, Enter) then home', async () => {
  await go('/pages/login.html');
  const order = [];
  for (let i = 0; i < 9; i++) { await page.keyboard.press('Tab'); order.push(await active()); }
  eq(order.map((o) => o.id || o.text).join('|'), 'דלג לתוכן|מה סיכמנו?|email|password|submit|שכחתי סיסמה|אני לקוח|הצהרת נגישות|מדיניות פרטיות', 'tab order');
  for (const o of order) if (o.outline !== '3px' || o.style === 'none') throw new Error('focus not visible on ' + (o.id || o.text) + ' ' + o.outline + ' ' + o.style);
  await page.keyboard.down('Shift'); for (let i = 0; i < 6; i++) await page.keyboard.press('Tab'); await page.keyboard.up('Shift');
  eq((await active()).id, 'email', 'shift+tab back to email');
  await page.keyboard.type(EMAIL); await page.keyboard.press('Tab'); await page.keyboard.type(PASS);
  await nav(() => page.keyboard.press('Enter'));
  eq(path(), '/pages/home.html', 'path'); await waitText('#h1', 'דנה');
});

await step('skip link moves focus into main (Enter)', async () => {
  await go('/pages/home.html'); await waitText('#h1', 'דנה');
  await page.keyboard.press('Tab'); await page.keyboard.press('Enter');
  eq((await active()).id, 'main', 'focus');
});

await step('sheet: opens, focus trapped inside, Esc closes, focus returns to the opener', async () => {
  await go('/pages/profile.html'); await page.waitForSelector('#form:not([hidden])');
  await page.focus('#why'); await page.keyboard.press('Enter');
  await page.waitForSelector('dialog[open]'); await shot('sheet');
  eq(await page.evaluate(() => document.activeElement.closest('dialog') !== null), true, 'focus in dialog');
  eq(await page.$eval('dialog', (d) => d.getAttribute('aria-labelledby')), 'sheet-title', 'labelled');
  for (let i = 0; i < 4; i++) { await page.keyboard.press('Tab'); if (!(await page.evaluate(() => document.activeElement.closest('dialog') !== null))) throw new Error('focus escaped the sheet'); }
  await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('dialog'));
  eq((await active()).id, 'why', 'focus returned');
});

await step('offline: load shows the offline state with retry; retry works', async () => {
  rules.abortApi = true; await go('/pages/home.html');
  await page.waitForSelector('.state.offline'); has(await text('.state.offline'), 'אין חיבור לרשת', 'message'); await shot('home-offline');
  rules.abortApi = false; await page.click('.state.offline button'); await waitText('#h1', 'דנה');
  await page.waitForFunction(() => document.activeElement.id === 'h1', { timeout: 8000 * SLOW }); // the heading takes focus when the retry has finished
});

await step('offline: save shows the message, no data loss, second try saves', async () => {
  await go('/pages/profile.html'); await page.waitForSelector('#form:not([hidden])');
  await type('#business_name', 'אחרי חזרת הרשת'); rules.abortApi = true; await page.click('#submit');
  await waitText('#alert', 'אין חיבור לרשת'); eq(await page.$eval('#business_name', (n) => n.value), 'אחרי חזרת הרשת', 'input kept');
  rules.abortApi = false; await page.click('#submit'); await waitText('#status', 'הפרטים נשמרו');
});

await step('token near expiry is refreshed before the request', async () => {
  await ctl('ttl', 30);
  await page.evaluate(() => sessionStorage.removeItem('ms.session')); await go('/pages/login.html');
  await type('#email', EMAIL); await type('#password', PASS); await nav(() => page.click('#submit'));
  const before = (await ctl('calls', 0)).split('\n').filter((l) => l.includes('refresh_token')).length;
  await go('/pages/home.html'); await waitText('#h1', 'דנה');
  const after = (await ctl('calls', 0)).split('\n').filter((l) => l.includes('refresh_token')).length;
  if (after <= before) throw new Error('no proactive refresh'); await ctl('ttl', 3600);
});

await step('sign out: logout call, session cleared, back at login; home is guarded again', async () => {
  await go('/pages/home.html'); await waitText('#h1', 'דנה');
  await page.click('#menu-btn'); await nav(() => page.click('#signout'));
  eq(path(), '/pages/login.html', 'path'); eq(await page.evaluate(() => sessionStorage.getItem('ms.session')), null, 'cleared');
  has(await ctl('calls', 0), 'POST logout scope=local', 'logout call');
  await go('/pages/profile.html'); eq(path(), '/pages/login.html', 'guarded');
});

await step('sign out with an expired access token: refresh first, then logout, then cleared', async () => {
  await go('/pages/login.html'); await type('#email', EMAIL); await type('#password', PASS); await nav(() => page.click('#submit'));
  await page.evaluate(() => { const s = JSON.parse(sessionStorage['ms.session']); s.expires_at = 1; sessionStorage['ms.session'] = JSON.stringify(s); });
  await page.click('#menu-btn'); await nav(() => page.click('#signout'));
  eq(await page.evaluate(() => sessionStorage.getItem('ms.session')), null, 'cleared');
  const calls = (await ctl('calls', 0)).split(String.fromCharCode(10)); const last = calls.length - 1;
  has(calls[last], 'POST logout', 'last call'); has(calls[last - 1], 'refresh_token', 'refresh just before logout');
});

await step('an invited account whose e-mail is not confirmed cannot log in', async () => {
  await ctl('adduser', 'new@example.co|' + PASS + '|0|1');
  await go('/pages/login.html'); await type('#email', 'new@example.co'); await type('#password', PASS); await page.click('#submit');
  await waitText('#email-err, #alert', 'האימייל עדיין לא אושר');
  await ctl('confirm', 1);
});

await step('forgot password: same message for a known and an unknown address', async () => {
  await go('/pages/forgot.html'); await shot('forgot');
  await type('#email', EMAIL); await page.click('#submit'); await waitText('#status', 'אם קיים חשבון');
  const a = await text('#status');
  await type('#email', 'ghost@example.co'); await page.click('#submit'); await waitText('#status', 'אם קיים חשבון');
  eq(await text('#status'), a, 'same message');
});

await step('offline login: message, button works again after the network returns', async () => {
  await go('/pages/login.html'); await type('#email', EMAIL); await type('#password', PASS);
  await page.setOfflineMode(true); await page.click('#submit'); await waitText('#alert', 'אין חיבור לרשת');
  await page.setOfflineMode(false); await nav(() => page.click('#submit')); eq(path(), '/pages/home.html', 'path');
});

// ---------- round 2: home, customers, history, job file, opening, appointments, profile by voice, e-mail links ----------
const portalAnswer = (tok, p, body) => page.evaluate(async (tok, p, body) => { const r = await fetch('/api/v1' + p, { method: 'POST', headers: { 'X-Portal-Token': tok, 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); return { status: r.status, body: await r.json().catch(() => null) }; }, tok, p, body);
const portalGet = (tok) => page.evaluate(async (tok) => (await fetch('/api/v1/portal', { headers: { 'X-Portal-Token': tok } })).json(), tok);
const portalAsk = async (tok, decision = 'approved') => portalAnswer(tok, '/portal/answer', { decision, hash: (await portalGet(tok)).request.hash });
const linkOf = async (wo) => { const r = await apiPost(`/work-orders/${wo}/portal-link`); if (!r.body.url) throw new Error(`portal-link ${r.status} ${JSON.stringify(r.body)}`); return r.body.url.split("#")[1]; };
const firstScreen = async () => { await page.waitForSelector('.sum-fig'); const low = await page.$$eval('#mic, .sum-fig, .mine-card li:first-child .bc-next', (n) => Math.max(...n.map((x) => x.getBoundingClientRect().bottom))); if (low > 700) throw new Error(`home: the first action ends at ${low}px of 700`); };
const apiGet = (p) => page.evaluate(async (p) => { const s = JSON.parse(sessionStorage['ms.session']); const r = await fetch('/api/v1' + p, { headers: { Authorization: 'Bearer ' + s.access_token } }); return r.json(); }, p);
const count = async (t) => Number(await ctl('count', t));
const fmt = (iso) => page.evaluate(async (i) => (await import('/js/ui.js')).fmtDT(i), iso);
const clickText = async (scope, label) => {
  const h = await page.evaluateHandle((scope, label) => [...document.querySelectorAll(scope)].find((n) => n.textContent.trim() === label), scope, label);
  if (!h.asElement()) throw new Error(`no ${scope} with text ${label}`);
  await h.asElement().click();
};
async function reach(sel, max = 60) { // Tab until the element is focused; every stop on the way must show a focus ring
  for (let i = 0; i < max; i++) {
    if (await page.evaluate((s) => document.activeElement.matches(s), sel)) return;
    await page.keyboard.press('Tab');
    const o = await active(); const date = await page.evaluate(() => ['date', 'time'].includes(document.activeElement.type)); if (!date && (o.style === 'none' || o.outline === '0px')) if (!['BODY', 'HTML'].includes(o.tag)) throw new Error(`no focus ring on ${o.tag} ${o.id} ${o.text}`);
  }
  throw new Error('not reachable by Tab: ' + sel);
}
const HOME_OPEN = 'דנה כהן, אפס חמש אפס… הרצל 10. נזילה מתחת לכיור. אבוא לאבחן מחר בעשר, מאה שקל ועוד מע"מ';
async function say(sentence, via = 'typing') {
  await go('/pages/home.html'); await page.waitForSelector('#mic');
  await page.click(via === 'mic' ? '#mic' : '#typing'); await page.waitForSelector('#say');
  await type('#say', sentence); await page.click('#say-go');
}
const goFresh = async (p) => { await page.goto('about:blank'); await go(p); }; // a hash-only change would not reload the page
const cardText = () => page.$eval('.card.ai', (n) => n.textContent + ' | ' + [...n.querySelectorAll('input:not([type=radio]):not([type=checkbox]), select')].map((i) => i.value).join(' | ')); // the editable card: text and field values
const cardVisit = () => page.evaluate(() => ({ kind: document.querySelector('input[name=o-kind]:checked').value, date: document.querySelector('#o-date').value, time: document.querySelector('#o-time').value }));
const waitCard = () => page.waitForSelector('.card.ai[aria-label]', { timeout: 8000 * SLOW });
let S = null;
const num = (s) => (s.match(/₪([0-9]+\.[0-9]{2})/g) || []).map((x) => x.slice(1));

await step('seed: 26 customers incl. two Danas, jobs over two years, appointments', async () => {
  S = JSON.parse(await ctl('seed', EMAIL)); eq(S.customers, 26, 'customers');
});

await step('home: mic + type instead, "היום שלך" from the appointments route, one screen at 375x700 and 320', async () => {
  await go('/pages/home.html'); await page.waitForSelector('#mic');
  has(await text('#content'), 'היום שלך', 'today'); if (!/^[א-ת]+, \d{1,2}\.\d{1,2}\.\d{4}$/.test(await text('#today-date'))) throw new Error('date line: ' + await text('#today-date')); has(await text('#content'), 'לקוחות שעוד לא ענו: 1', 'waiting');
  eq(await page.$eval('#mic', (n) => n.getAttribute('aria-label')), 'לדבר עם הסוכן', 'mic label'); has(await text('#typing'), 'להקליד במקום', 'typing');
  await firstScreen(); let o = await overflow(); if (o.h > 0) throw new Error('home overflow ' + JSON.stringify(o));
  await page.setViewport({ width: 320, height: 640, deviceScaleFactor: 1 }); o = await overflow(); if (o.h > 0) throw new Error('home 320 sideways ' + o.h); await page.setViewport(PHONE);
  await shot('home-today');
});

await step('mic opens the same box as "typing", with the note that real recording comes later', async () => {
  await go('/pages/home.html'); await page.click('#mic'); await page.waitForSelector('#say');
  eq(await page.$$eval('#say-mic', (n) => n.length), 1, 'a mic in the box'); eq((await active()).id, 'say', 'focus in the box'); await shot('home-talk');
  await go('/pages/home.html'); await page.click('#typing'); await page.waitForSelector('#say');
  eq(await page.$$eval('#say-mic', (n) => n.length), 1, 'the typing path has the mic too');
});

await step('empty input: a linked error, focus stays, nothing sent; HTML in the sentence stays text', async () => {
  const before = await count('ai_tasks');
  await say('   '); await waitText('#say-err', 'יש לכתוב'); eq((await active()).id, 'say', 'focus'); eq(await count('ai_tasks'), before, 'no task');
  await type('#say', '<img src=x onerror=alert(1)> דנה'); await page.click('#say-go');
  await sleep(1500); eq(await page.$$eval('#content img, #content b, #content script', (n) => n.length), 0, 'no injected elements');
});

await step('"מה המצב אצל דנה?" with two Danas: card, choose (never auto), error without choice, nothing saved before "נכון"', async () => {
  await say('מה המצב אצל דנה?'); await waitCard(); await shot('home-understood');
  has(await text('.card.ai'), 'הסוכן הבין – עוד לא אושר', 'tag'); has(await text('.card.ai legend'), 'מי מהן?', 'one question');
  eq(await page.$$eval('input[name=pick]', (n) => n.length), 2, 'two Danas'); eq(await page.$$eval('input[name=pick]:checked', (n) => n.length), 0, 'none preselected');
  const statuses = await ctl('statuses', 'ai_tasks'); has(statuses, 'completed', 'a proposal exists, unconfirmed');
  await page.click('#yes'); await waitText('#pick-err', 'בחרו אחד'); eq(path(), '/pages/home.html', 'stayed');
  // one atomic pick by exact name from the live DOM (the card can be re-rendered between a read and a click); the order of the list is not relied on
  eq(await page.$$eval('input[name=pick]', (ns) => { const r = ns.find((n) => n.nextElementSibling.textContent.startsWith('דנה לוי')); if (r) r.click(); return ns.filter((n) => n.checked).length; }), 1, 'Dana Levi picked');
  await nav(() => page.click('#yes')); eq(path(), '/pages/customer.html', 'customer page'); has(page.url(), S.dana2, 'chosen id');
  await page.waitForFunction(() => document.querySelector('#h1').textContent.includes('דנה לוי')); has(await text('#content'), 'הנשיא 3', 'address');
});

await step('"לתקן" returns the text to the box and drops the proposal', async () => {
  await say('מה המצב אצל דנה כהן?'); await waitCard(); await page.click('#fix'); await page.waitForSelector('#say');
  eq(await page.$eval('#say', (n) => n.value), 'מה המצב אצל דנה כהן?', 'text kept');
});

await step('customer card: current job with the engine\'s agreed total (354 + 59 = 413), history link, pending', async () => {
  await go(`/pages/customer.html?id=${S.dana}`); await page.waitForFunction(() => document.querySelector('#h1').textContent === 'דנה כהן');
  has(await text('#content'), 'נזילה מתחת לכיור', 'current job'); has(await text('#content'), '₪413', 'agreed total'); has(await text('#content'), 'עבודות קודמות (3)', 'history link');
  has(await text('#content'), 'שלבים קודמים', 'earlier stages'); await shot('customer-card');
  const o = await overflow(); /* it may scroll, never sideways */ if (o.h > 0) throw new Error('card overflow ' + JSON.stringify(o));
});

await step('customer page: a bad id is a clear error and nothing is requested', async () => {
  await go('/pages/customer.html?id=zzz'); has(await text('#content'), 'הלקוח לא נמצא', 'msg');
  await go(`/pages/customer.html?id=${S.dana}&view=history&from=garbage&to=junk`); await page.waitForSelector('.chips'); has(await text('.chip[aria-pressed=true]'), 'הכול', 'bad range ignored');
});

await step('search: 26 customers paged by 10 with "עוד", by name / phone / address, empty and 1 char, HTML', async () => {
  await go('/pages/customers.html?tab=done'); await page.waitForSelector('#results li');
  const done = Number(await text('.btab[data-tab=done] .n'));
  eq(await page.$$eval('#results li', (n) => n.length), 10, 'first page');
  await page.click('#results > .btn'); await page.waitForFunction(() => document.querySelectorAll('#results li').length === 20);
  await page.click('#results > .btn'); await page.waitForFunction((n) => document.querySelectorAll('#results li').length === n, {}, done);
  eq(await page.$eval('#results > .btn', (n) => n.hidden), true, 'no more button');
  await type('#q', 'דנה'); await page.keyboard.press('Enter'); await waitText('#results', 'נמצאו 2');
  await type('#q', '052-765'); await page.keyboard.press('Enter'); await waitText('#results', 'דנה לוי');
  await type('#q', 'חולון'); await page.keyboard.press('Enter'); await waitText('#results', 'משה לוי');
  await type('#q', 'a'); await page.keyboard.press('Enter'); has(await text('#q-err'), 'לפחות 2 תווים', '1 char'); eq((await active()).id, 'q', 'focus');
  await type('#q', ''); await page.keyboard.press('Enter'); has(await text('#q-err'), 'לפחות 2 תווים', 'empty');
  await type('#q', '<b>דנה</b>'); await page.keyboard.press('Enter'); await waitText('#results', 'לא נמצאו'); eq(await page.$$eval('#results b', (n) => n.length), 0, 'no injected b');
  await type('#q', 'דנה'); await page.keyboard.press('Enter'); await waitText('#results', 'נמצאו 2'); await shot('customers-results');
  eq(await page.$$eval('#results li', (n) => n.length), 2, 'two Danas listed');
});

// the engine's own totals, for comparison with what the page shows
const histApi = (id, qs = '') => apiGet(`/customers/${id}/history?limit=50${qs}`);
const grp = (v) => String(v).replace(/\.00$/, '').replace(/^-?\d+/, (i) => i.replace(/\B(?=(\d{3})+(?!\d))/g, ',')); // the same he-IL grouping the screens use
const totalsOnPage = () => page.$$eval('#content .card .rrow', (rows) => rows.map((r) => r.lastElementChild.textContent.trim()));
const israelYear = () => page.evaluate(async () => (await import('/js/ui.js')).ilDate().y);

await step('history is hidden until asked; all jobs and totals equal the engine\'s (4 jobs, 2343.00)', async () => {
  await go(`/pages/customer.html?id=${S.dana}`); await page.waitForSelector('a[href*="view=history"]');
  if ((await text('#content')).includes('החלפת ברז')) throw new Error('history shown on the card');
  await page.click('a[href*="view=history"]'); await page.waitForSelector('.chips'); await waitText('#h1', 'פעמים קודמות אצל דנה כהן');
  const h = await histApi(S.dana); eq(h.totals.jobs, 4, 'api jobs'); eq(h.totals.agreed_total_sum, '2343.00', 'api sum (413 + 1180 + 500 + 250)');
  const t = await totalsOnPage(); eq(t[0], '4', 'page jobs'); eq(t[1], '₪2,343', 'page sum'); eq(t[2], '₪0', 'visit fees');
  eq(await page.$$eval('#content ul.list li', (n) => n.length), 4, 'list'); await shot('history');
});

await step('history periods: השנה / החודש / שנה שעברה / טווח, totals equal the engine\'s for the same period', async () => {
  const y = await israelYear();
  const T = async (key, qs) => {
    if (!(await page.$eval('details.disc', (n) => n.open))) await page.$eval('details.disc > summary', (n) => n.click());
    await clickText('.chip', key); await page.waitForFunction((k) => document.querySelector('.chip[aria-pressed=true]').textContent === k, {}, key); await sleep(500);
    const api = await histApi(S.dana, qs); const t = await totalsOnPage(); await page.waitForFunction((n) => document.querySelector('#content .rrow').lastElementChild.textContent.trim() === String(n), {}, api.totals.jobs);
    eq((await totalsOnPage())[1], '₪' + grp(api.totals.agreed_total_sum), key + ' sum'); return api;
  };
  const year = await T('השנה', `&from=${encodeURIComponent(`${y}-01-01T00:00:00+02:00`)}&to=${encodeURIComponent(`${y + 1}-01-01T00:00:00+02:00`)}`);
  if (year.totals.jobs < 2) throw new Error('this year should have at least the Jan job and the open one');
  const last = await T('שנה שעברה', `&from=${encodeURIComponent(`${y - 1}-01-01T00:00:00+02:00`)}&to=${encodeURIComponent(`${y}-01-01T00:00:00+02:00`)}`);
  has(await text('#content'), 'פתיחת סתימה', 'last year job listed'); has(last.items.map((i) => i.title).join(), 'פתיחת סתימה', 'api agrees');
  await T('החודש', (() => { const m = new Date().getUTCMonth() + 1, d = (n) => String(n).padStart(2, '0'); return `&from=${encodeURIComponent(`${y}-${d(m)}-01T00:00:00+0${m >= 4 && m <= 10 ? 3 : 2}:00`)}&to=${encodeURIComponent(`${m === 12 ? y + 1 : y}-${d(m === 12 ? 1 : m + 1)}-01T00:00:00+0${(m === 12 ? 1 : m + 1) >= 4 && (m === 12 ? 1 : m + 1) <= 10 ? 3 : 2}:00`)}`; })());
  await T('הכול', '');
});

await step('history custom range: validation, then a one-job range; paging', async () => {
  const y = await israelYear();
  await clickText('.chip', 'טווח'); await page.waitForSelector('#rf'); eq((await active()).id, 'rf', 'focus on the first date');
  await page.click('form button[type=submit]'); has(await text('#rf-err'), 'יש לבחור תאריך התחלה', 'from required');
  await page.$eval('#rf', (n, v) => { n.value = v; }, `${y}-06-30`); await page.$eval('#rt', (n, v) => { n.value = v; }, `${y}-06-01`); await page.click('form button[type=submit]');
  has(await text('#rt-err'), 'אחרי תאריך ההתחלה', 'order');
  await page.$eval('#rf', (n, v) => { n.value = v; }, `${y - 1}-05-01`); await page.$eval('#rt', (n, v) => { n.value = v; }, `${y - 1}-06-01`); await page.click('form button[type=submit]');
  await page.waitForFunction(() => document.querySelector('#content .rrow')?.lastElementChild.textContent.trim() === '1', { timeout: 8000 * SLOW }); eq((await totalsOnPage())[0], '1', 'one job'); eq((await totalsOnPage())[1], '₪500', 'sum'); has(await text('#content .card h2'), 'סה"כ לתקופה', 'heading'); await shot('history-range');
});

await step('print / PDF: print stylesheet keeps headings and every amount, drops the chrome, title names the customer and period', async () => {
  has(await page.title(), 'היסטוריית דנה כהן', 'title');
  await page.emulateMediaType('print');
  const r = await page.evaluate(() => ({ header: getComputedStyle(document.querySelector('.site-header')).display, head: getComputedStyle(document.querySelector('.print-only')).display, h1: getComputedStyle(document.querySelector('h1')).display,
    amounts: [...document.querySelectorAll('.rrow bdi')].every((n) => n.getBoundingClientRect().width > 0), chips: getComputedStyle(document.querySelector('.chips')).display, text: document.querySelector('.print-only').textContent }));
  eq(r.header, 'none', 'header hidden'); eq(r.chips, 'none', 'chips hidden'); eq(r.head, 'block', 'details shown'); eq(r.amounts, true, 'amounts visible'); has(r.text, 'תקופה:', 'period in print');
  const pdf = await page.pdf({ format: 'A4' }); if (pdf.length < 2000) throw new Error('pdf too small');
  await page.emulateMediaType('screen');
});

await step('"כמה גביתי מדנה השנה?": two Danas -> choose -> history of the year; totals equal the engine\'s', async () => {
  await say('כמה גביתי מדנה השנה?'); await waitCard(); has(await text('.card.ai'), 'כמה נגבה בתקופה', 'intent'); has(await text('.card.ai'), 'תקופה', 'period row');
  const idx = (await page.$$eval('input[name=pick] + label', (n) => n.map((x) => x.textContent))).findIndex((t) => t.includes('דנה כהן')); await page.click(`#pick${idx}`);
  await nav(() => page.click('#yes')); await page.waitForSelector('.chips'); await waitText('#h1', 'פעמים קודמות אצל דנה כהן');
  const u = new URL(page.url()); const from = u.searchParams.get('from'), to = u.searchParams.get('to'); if (!from || !to) throw new Error('period not in the address');
  const api = await histApi(S.dana, `&from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`);
  await page.waitForFunction((n) => document.querySelector('#content .rrow')?.lastElementChild.textContent.trim() === String(n), {}, api.totals.jobs);
  eq((await totalsOnPage())[1], '₪' + grp(api.totals.agreed_total_sum), 'sum'); eq(await text('.chip[aria-pressed=true]'), 'טווח', 'range chip');
});

await step('"תראה לי את ההיסטוריה של דנה כהן": one match, no choice, goes to the history', async () => {
  await say('תראה לי את ההיסטוריה של דנה כהן'); await waitCard(); eq(await page.$$eval('input[name=pick]', (n) => n.length), 0, 'no choice needed');
  await nav(() => page.click('#yes')); await page.waitForSelector('.chips'); has(page.url(), 'view=history', 'view');
});

await step('"מה עשיתי אצל משה בפעם הקודמת?": last job -> the job file (summary, bill)', async () => {
  await say('מה עשיתי אצל משה בפעם הקודמת?'); await waitCard(); has(await text('.card.ai'), 'העבודה האחרונה', 'intent');
  await nav(() => page.click('#yes'));
  await page.waitForFunction(() => location.pathname === '/pages/job.html' && document.querySelector('#h1').textContent === 'החלפת סיפון', { timeout: 8000 * SLOW });
  has(await text('#content'), 'החלפתי סיפון וצינור, בדקתי, אין נזילה', 'summary'); has(await text('#content'), '₪400', 'total'); await shot('job-last');
});

await step('job file: itemised bill equals the engine\'s (100 + 200 + VAT 54 + change 59 = 413), timeline, files note, print button', async () => {
  await go(`/pages/job.html?id=${S.current}`); await waitText('#h1', 'נזילה');
  const bill = await apiGet(`/work-orders/${S.current}/bill`);
  eq(bill.total, '413.00', 'engine total'); const t = await text('#content'); has(t, '₪' + grp(bill.total), 'page total');
  for (const x of ['₪100', '₪200', '₪54', '₪59']) has(t, x, 'line ' + x);
  has(t, 'מה קרה, לפי הסדר', 'timeline'); has(t, 'הורדה כ-PDF / הדפסה', 'print'); await shot('job');
  const bad = await go('/pages/job.html?id=nope'); has(await text('#content'), 'העבודה לא נמצאה', 'bad id');
});

await step('opening card: re-record ONE field (phone words -> digits, price words -> digits, a name as said), internal note field, mics have names; nothing else changes', async () => {
  await say(HOME_OPEN); await waitCard();
  const before = await page.$eval('#f-addr', (n) => n.value), title0 = await page.$eval('#f-title', (n) => n.value);
  const mic = (l) => `button[aria-label="הקלטה מחדש: ${l}"]`;
  await page.evaluate(() => [...document.querySelectorAll('button')].find((b) => b.textContent === 'הוספת פריט').click()); // the sentence had no item
  for (const l of ['שם הלקוח', 'טלפון', 'כתובת', 'הבעיה', 'הערה פנימית', 'תיאור פריט 1', 'מחיר פריט 1']) await page.waitForSelector(mic(l));
  await page.evaluate(() => { window.__say = 'אפס חמש שתיים אחד שתיים שלוש ארבע חמש שש שבע'; }); await page.click(mic('טלפון'));
  await page.waitForFunction(() => document.querySelector('#f-phone').value === '052-1234567', { timeout: 5000 * SLOW });
  await page.waitForFunction(() => document.querySelector('[role=status]')?.textContent.includes('הוקלט: 052-1234567'), { timeout: 5000 * SLOW }); eq((await active()).id, 'f-phone', 'focus back on the field');
  await page.evaluate(() => { window.__say = 'ניאגרה'; }); await page.click(mic('תיאור פריט 1')); await page.waitForFunction(() => document.querySelector('#f-i0-desc').value === 'ניאגרה', { timeout: 5000 * SLOW });
  await page.evaluate(() => { window.__say = 'מאה וחמישים'; }); await page.click(mic('מחיר פריט 1'));
  await page.waitForFunction(() => document.querySelector('#f-i0-amt').value === '150', { timeout: 5000 * SLOW });
  await page.evaluate(() => { window.__say = '<b>דן</b> כהן'; }); await page.click(mic('שם הלקוח'));
  await page.waitForFunction(() => document.querySelector('#f-name').value === '<b>דן</b> כהן', { timeout: 5000 * SLOW }); await waitText('.mic-state', 'נקלט');
  eq(await page.$eval('#f-addr', (n) => n.value), before, 'other fields untouched'); eq(await page.$eval('#f-title', (n) => n.value), title0, 'title untouched');
  await type('#f-name', 'דנה כהן'); await type('#f-note', 'לא לשכוח מברגה'); await nav(() => page.click('#yes'));
  has(await text('#content'), 'הערה פנימית', 'note row'); has(await text('#content'), 'לא לשכוח מברגה', 'note text');
});

await step('opening, step by step: nothing saved before "נכון" and before the last button; the existing Dana is offered, never chosen', async () => {
  const c0 = await count('customers'), w0 = await count('work_orders'), a0 = await count('appointments');
  await say(HOME_OPEN); await waitCard();
  const card = await cardText(); has(card, 'דנה כהן', 'name'); has(card, 'הרצל 10', 'address'); has(card, '100', 'visit fee'); await shot('open-understood');
  eq([await count('customers'), await count('work_orders'), await count('appointments')].join(), [c0, w0, a0].join(), 'nothing saved by the proposal');
  await nav(() => page.click('#yes')); eq(path(), '/pages/open.html', 'path');
  eq([await count('customers'), await count('work_orders'), await count('appointments')].join(), [c0, w0, a0].join(), 'nothing saved by "נכון"');
  eq(await page.$$eval('input[name=who]:checked', (n) => n.length), 0, 'no customer preselected'); has(await text('fieldset'), 'דנה כהן', 'match offered'); await shot('open-who');
  await page.click('#go1'); await waitText('#who-err', 'בחרו לקוח'); eq(await count('work_orders'), w0, 'still nothing');
  await page.click('#who99'); await page.waitForSelector('#new-fields:not([hidden])');
  await type('#c-phone', ''); await page.click('#go1'); has(await text('#c-phone-err'), 'טלפון תקין', 'phone required'); eq((await active()).id, 'c-phone', 'focus');
  await type('#c-phone', '050-123-4567'); await page.click('#go1'); await page.waitForSelector('#dup-warn'); has(await text('#dup-warn'), 'יש כבר לקוח בשם הזה: אותו לקוח (עבודה חדשה) או לקוח אחר?', 'the same name asks first'); has(await text('#dup-warn'), 'לקוח אחר, ליצור בכל זאת', 'the override'); eq(await count('customers'), c0, 'duplicate not created yet');
  await page.click('#dup-pick0'); await page.waitForSelector('#go2'); // "לבחור את <name>": the existing customer
  has(await text('#content'), 'בתשלום ₪100 + מע"מ', 'proposal said paid'); await shot('open-visit'); await page.waitForSelector('#wa:not([disabled])'); eq(await page.$eval('#wa', (n) => n.checked), true, 'WhatsApp on by default');
  eq(await count('work_orders'), w0, 'still nothing at step 2');
  await page.click('#go2'); await waitText('#h1', 'העבודה נפתחה');
  eq(await count('customers'), c0, 'existing customer reused'); eq(await count('work_orders'), w0 + 1, 'one job'); eq(await count('appointments'), a0 + 1, 'one visit');
  const wo = new URL(await page.$eval('a.btn.primary', (n) => n.href)).searchParams.get('id'); const ap = (await apiGet(`/work-orders/${wo}/appointments`)).items[0];
  eq(ap.kind, 'diagnosis', 'kind'); eq(ap.fee_total, '118.00', '100 + VAT 18%'); eq(ap.status, 'proposed', 'waits for the customer');
  eq(await page.evaluate(() => sessionStorage.getItem('ms.open')), null, 'draft cleared'); await shot('open-done');
});

await step('opening a NEW customer with a free visit; the draft is typed, the phone required', async () => {
  const c0 = await count('customers'), a0 = await count('appointments');
  await say('יעל ברק, נזילה בברז. אבוא לאבחן מחר בעשר'); await waitCard(); await nav(() => page.click('#yes'));
  await page.click('#who99'); await page.waitForSelector('#new-fields:not([hidden])'); eq(await page.$eval('#c-name', (n) => n.value), 'יעל ברק', 'prefilled');
  await type('#c-phone', '053-555-1212'); await type('#c-addr', 'הגפן 7, חיפה');
  await type('#c-mail', 'bad-address'); await page.click('#go1'); has(await text('#c-mail-err'), 'אינה תקינה', 'e-mail checked'); eq((await active()).id, 'c-mail', 'focus on the e-mail'); await type('#c-mail', 'yael@example.test'); // optional
  await page.click('#go1'); await page.waitForSelector('#go2');
  // G-25: back from step 2 keeps what was typed and the chosen option
  await page.goBack(); await page.waitForSelector('#go1'); eq(await page.$eval('#c-phone', (n) => n.value), '053-555-1212', 'back keeps the phone'); eq(await page.$eval('#c-addr', (n) => n.value), 'הגפן 7, חיפה', 'back keeps the address'); eq(await page.$eval('#who99', (n) => n.checked), true, 'back keeps the choice');
  await page.click('#go1'); await page.waitForSelector('#go2');
  has(await text('#content'), 'בלי תשלום', 'free'); await page.click('#go2'); await waitText('#h1', 'העבודה נפתחה');
  eq(await count('customers'), c0 + 1, 'new customer'); eq(await count('appointments'), a0 + 1, 'free visit saved');
  const wo = new URL(await page.$eval('a.btn.primary', (n) => n.href)).searchParams.get('id'); const ap = (await apiGet(`/work-orders/${wo}/appointments`)).items[0];
  eq(ap.fee_total, null, 'free: no fee');
  eq((await apiGet(`/customers?${new URLSearchParams({ q: 'יעל ברק' })}`)).items.length, 1, 'found');
});

await step('opening: offline on the last button keeps the screen; the second try saves once (no duplicates)', async () => {
  const w0 = await count('work_orders');
  await say(HOME_OPEN.replace('דנה כהן', 'מיכל פרץ')); await waitCard(); await nav(() => page.click('#yes'));
  await page.click('#who99'); await type('#c-phone', '054-000-9988'); await page.click('#go1'); await page.waitForSelector('#go2');
  rules.abortApi = true; await page.click('#go2'); await waitText('#alert', 'אין חיבור לרשת'); eq(path(), '/pages/open.html', 'stayed'); rules.abortApi = false;
  await page.click('#go2'); await waitText('#h1', 'העבודה נפתחה'); eq(await count('work_orders'), w0 + 1, 'one job only');
});

await step('confirm answers 409: "הבקשה עודכנה, רעננו", nothing continues', async () => {
  await say('מה המצב אצל משה?'); await waitCard();
  rules.re.push({ re: /^POST \/api\/v1\/ai\/tasks\/[0-9a-f-]+\/confirm$/, res: { status: 409, body: { error: { code: 'status_changed', message: 'x' } } } });
  await page.click('#yes'); await waitText('#alert', 'הבקשה עודכנה, רעננו'); eq(path(), '/pages/home.html', 'stayed');
  await page.click('#yes'); await page.waitForFunction(() => location.pathname === '/pages/customer.html', { timeout: 8000 * SLOW });
});

await step('"השבוע שלי": only approved visits, seven days, the next one stands out, what waits is counted; phone strip, wide columns', async () => {
  await go('/pages/appointments.html'); await page.waitForSelector('.wk-strip button');
  eq(await text('#h1'), 'השבוע שלי', 'the name');
  eq(await page.$$eval('.wk-strip button', (n) => n.length), 7, 'seven days from today'); eq(await page.$eval('.wk-strip button', (n) => n.classList.contains('today')), true, 'today is first and marked');
  eq(await page.$$eval('.wk-slot', (n) => n.every((x) => x.textContent.includes('מועד אושר') && x.querySelector('.mic-agent'))), true, 'only approved visits, each with the microphone');
  eq(await page.$(`li[data-id="${S.appts[1].id}"]`), null, 'a waiting visit is not in the schedule'); has(await text('#wk-waiting'), 'מחכ', 'and is counted'); has(await page.$eval('#wk-waiting', (n) => n.href), '/pages/customers.html?tab=customer', 'opens that tab');
  has(await text('#wk-next-h'), 'הבא בתור', 'what is next');
  has(await text('.wk-gcal'), 'עוד לא מוגדר', 'calendar not configured, one quiet row'); await shot('week');
  await page.evaluate((id) => document.querySelector(`li[data-id="${id}"]`).closest('.wk-day').dataset.day, S.appts[2].id).then((day) => page.click(`.wk-strip button[data-day="${day}"]`));
  eq(await page.$eval(`li[data-id="${S.appts[2].id}"]`, (n) => n.offsetParent !== null), true, 'the chosen day is on the screen'); await shot('week-day');
  await page.setViewport({ width: 320, height: 640, deviceScaleFactor: 1 }); eq((await overflow()).h <= 0, true, '320px: no sideways scroll'); await shot('week-320');
  await page.setViewport({ width: 1280, height: 800 }); eq(await page.$$eval('.wk-day', (n) => n.filter((x) => x.offsetParent !== null).length), 7, 'wide: seven columns'); if (SHOTS) await page.screenshot({ path: join(SHOTS, 'week-desktop.png') }); await page.setViewport(PHONE);
  await page.click('#wk-next'); await page.waitForSelector('#wk-today'); eq(await page.$('.wk-next'), null, '"next" belongs to this week'); await shot('week-later'); await page.click('#wk-today'); await page.waitForSelector('.wk-next');
});

const slot = (id) => page.$(`li[data-id="${id}"]`);
// a press on the slot (also on a day that is not the chosen one on a phone) opens its actions; then one of them
const rowAction = async (id, label) => { await page.waitForSelector(`li[data-id="${id}"] .wk-open`); await page.$eval(`li[data-id="${id}"] .wk-open`, (b) => { b.closest('.wk-day') && document.querySelector(`.wk-strip button[data-day="${b.closest('.wk-day').dataset.day}"]`).click(); b.focus(); b.click(); }); await page.waitForSelector('dialog[open]'); await clickText('dialog button', label); await page.waitForSelector('dialog[open]'); };
const ahead = async (id) => (await apiGet(`/appointments?from=${encodeURIComponent(new Date().toISOString())}&to=${encodeURIComponent(new Date(Date.now() + 40 * 864e5).toISOString())}&limit=100`)).items.find((i) => i.id === id);
const A3 = () => S.appts[2].id;

await step('reschedule in two taps; 15 min stays confirmed (the database\'s 30-minute rule)', async () => {
  await rowAction(A3(), 'שינוי מועד'); await shot('reschedule-sheet');
  await clickText('dialog button', 'באיחור של רבע שעה'); await waitText('#status', 'נשאר מאושר'); eq(await page.$('dialog'), null, 'sheet closed');
  eq((await active()).id, 'h1', 'focus on the heading');
});

await step('reschedule by voice: another 15 (30 in all) stays confirmed; a stale version answers 409; beyond 30 minutes needs the customer and leaves the schedule', async () => {
  await rowAction(A3(), 'שינוי מועד'); await clickText('dialog button', 'לומר או להקליד במקום'); await page.waitForSelector('dialog #say');
  await type('dialog #say', 'אני מאחר ברבע שעה'); await page.click('dialog #say-go'); await page.waitForSelector('dialog .card.ai'); has(await text('dialog .card.ai'), 'נשארת מאושרת', 'expected');
  const cur = await ahead(A3());
  await page.evaluate(() => { document.querySelector('#status').textContent = ''; }); await page.click('dialog #yes'); await waitText('#status', 'נשאר מאושר');
  const after = await ahead(A3());
  eq(Date.parse(after.starts_at) - Date.parse(cur.starts_at), 15 * 60000, 'moved 15 minutes'); eq(Date.parse(after.starts_at) - Date.parse(S.appts[2].starts_at), 30 * 60000, '30 in all'); eq(after.status, 'confirmed', 'still confirmed');
  rules.once.set(`POST /api/v1/appointments/${A3()}/reschedule`, { status: 409, body: { error: { code: 'stale_version', message: 'x' } } });
  await rowAction(A3(), 'שינוי מועד'); await clickText('dialog button', 'שעה אחרי'); await waitText('#alert', 'הבקשה עודכנה, רעננו'); await page.waitForFunction(() => !document.querySelector('dialog'));
  await rowAction(A3(), 'שינוי מועד'); await page.evaluate(() => { document.querySelector('#status').textContent = ''; }); await clickText('dialog button', 'שעה אחרי'); await waitText('#status', 'הלקוח צריך לאשר');
  const now = await ahead(A3()); eq(now.status, 'proposed', 'proposed again'); eq(Date.parse(now.starts_at) - Date.parse(S.appts[2].starts_at), 90 * 60000, '90 in all');
  await page.waitForFunction((id) => !document.querySelector(`li[data-id="${id}"]`), {}, A3());
});

await step('a typed time is read as Israel time; an empty time is an error in the sheet; a time on another visit is said in one line', async () => {
  const id = S.appts[3].id, other = await ahead(id);
  await rowAction(id, 'שינוי מועד'); await page.$eval('#mv-date', (n) => { n.value = ''; }); await page.$eval('#mv-time', (n) => { n.value = ''; }); await clickText('dialog button', 'שמירת המועד'); await waitText('dialog .sheet-live-alert', 'תאריך ושעה'); eq((await active()).id, 'mv-date', 'focus on the box');
  await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('dialog'));
  const waiting = await ahead(A3()), parts = await page.evaluate(async (iso) => (await import('/js/visit.js')).ilParts(iso), waiting.starts_at);
  await rowAction(id, 'שינוי מועד'); await page.$eval('#mv-date', (n, v) => { n.value = v; }, parts.date); await page.$eval('#mv-time', (n, v) => { n.value = v; n.dispatchEvent(new Event('change', { bubbles: true })); }, parts.time);
  await waitText('#mv-clash', 'כבר יש ביקור'); await shot('week-clash'); await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('dialog'));
  const d = new Date(Date.now() + 5 * 864e5), ymd = d.toISOString().slice(0, 10);
  await rowAction(id, 'שינוי מועד'); await page.$eval('#mv-date', (n, v) => { n.value = v; }, ymd); await page.$eval('#mv-time', (n) => { n.value = '10:30'; }); await page.evaluate(() => { document.querySelector('#status').textContent = ''; }); await clickText('dialog button', 'שמירת המועד'); await waitText('#status', 'הלקוח צריך לאשר');
  const want = await page.evaluate(async (y, m, dd) => (await import('/js/ui.js')).ilInstant(y, m, dd, 10, 30), +ymd.slice(0, 4), +ymd.slice(5, 7), +ymd.slice(8, 10));
  eq(Date.parse((await ahead(id)).starts_at), Date.parse(want), 'typed 10:30 is Israel time'); eq(!!other, true, 'it was there before');
});

await step('cancel asks first: "no" keeps it, "yes" cancels; 409 reloads; reminders and the .ics file', async () => {
  const id = S.appts[0].id, n0 = await page.$$eval('.wk-slot', (n) => n.length);
  await rowAction(id, 'ביטול הביקור'); await page.waitForFunction(() => document.querySelector('dialog h2').textContent === 'לבטל את הביקור?');
  await shot('cancel-sheet'); eq((await active()).text, 'לא, להשאיר', 'safe choice focused'); await page.keyboard.press('Enter'); await page.waitForFunction(() => !document.querySelector('dialog'));
  eq(await page.$$eval('.wk-slot', (n) => n.length), n0, 'kept');
  await rowAction(id, 'הורדת קובץ יומן');
  const ics = await page.waitForResponse((r) => r.url().endsWith(`/appointments/${id}/calendar.ics`)); eq(ics.status(), 200, 'ics'); has(ics.headers()['content-type'], 'text/calendar', 'type');
  { const direct = await fetch(ics.url(), { headers: { authorization: ics.request().headers().authorization, accept: 'text/calendar' } }); eq(direct.status, 200, 'ics direct'); has(await direct.text(), 'BEGIN:VCALENDAR', 'file'); } // the body is fetched here: a browser download (a blob link) is not readable on every OS
  await waitText('dialog .sheet-live-status', 'הקובץ הורד');
  await clickText('dialog button', 'תזכורות'); await page.waitForFunction(() => document.querySelector('dialog h2')?.textContent === 'תזכורות'); await waitText('dialog', 'יום לפני:'); eq(/[A-Za-z]{3,}/.test(await text('dialog')), false, 'no English words on the reminders screen'); await shot('reminders'); eq(await page.$$eval('dialog button', (n) => n.some((b) => b.textContent.includes('העתקת'))), false, 'no copy-text button: a message is a wa.me link'); const rw = await page.$('#remind-wa'); if (rw) has(await page.$eval('#remind-wa', (n) => n.href), 'https://wa.me/', 'the reminder opens WhatsApp');
  await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('dialog'));
  rules.once.set(`POST /api/v1/appointments/${id}/cancel`, { status: 409, body: { error: { code: 'stale_version', message: 'x' } } });
  await rowAction(id, 'ביטול הביקור'); await clickText('dialog button', 'כן, לבטל'); await waitText('#alert', 'הבקשה עודכנה, רעננו');
  await page.waitForFunction(() => !document.querySelector('dialog'));
  await rowAction(id, 'ביטול הביקור'); await clickText('dialog button', 'כן, לבטל'); await waitText('#status', 'הביקור בוטל');
  await page.waitForFunction((id) => !document.querySelector(`li[data-id="${id}"]`), {}, id);
});

await step('"השבוע שלי" offline: the error state with retry', async () => {
  rules.abortApi = true; await go('/pages/appointments.html'); await page.waitForSelector('.state.offline'); rules.abortApi = false;
  await page.click('.state.offline button'); await page.waitForSelector('.wk-strip'); await page.waitForFunction(() => document.activeElement.id === 'h1');
});

await step('profile by voice: one microphone per group fills its fields (stay editable), e-mails have their own English-only microphone, the website is typed only, one save', async () => {
  await page.evaluate(() => localStorage.setItem('__rec', '1'));
  try {
    const orig = await apiGet('/profile'); // the later steps expect the accessibility contact as it was
    await go('/pages/profile.html'); await page.waitForSelector('#form:not([hidden])');
    eq(await page.$$eval('#form .mic-btn', (n) => n.length), 4, 'two group microphones and two e-mail microphones');
    eq(await page.$eval('#website', (n) => !n.closest('.field').querySelector('.mic-btn')), true, 'the website is typed only'); eq(await page.$eval('#full_name', (n) => !n.closest('.field').querySelector('.mic-btn')), true, 'no microphone per field');
    const say = async (btn, said) => { rules.once.set('POST /api/v1/ai/transcribe-audio', { status: 200, body: { text: said } }); await page.click(btn); await sleep(300); await page.click(btn); };
    await say('#biz-mic', 'קוראים לי יוסי כהן, אינסטלציה כהן, 050-1234567');
    await page.waitForFunction(() => document.querySelector('#full_name').value === 'יוסי כהן' && document.querySelector('#business_name').value === 'אינסטלציה כהן' && document.querySelector('#phone').value === '050-1234567', { timeout: 5000 });
    await say('#a11y-mic', 'דנה לוי 052-7654321');
    await page.waitForFunction(() => document.querySelector('#a11y_contact_name').value === 'דנה לוי' && document.querySelector('#a11y_contact_phone').value === '052-7654321', { timeout: 5000 });
    // an e-mail: English words become an address; Hebrew words fill nothing and say why
    await say('button[aria-label="הקלטה באנגלית: אימייל שלכם"]', 'shahar at gmail dot com');
    await page.waitForFunction(() => document.querySelector('#owner_email').value === 'shahar@gmail.com', { timeout: 5000 });
    const mailBefore = await page.$eval('#a11y_contact_email', (n) => n.value);
    await say('button[aria-label="הקלטה באנגלית: אימייל איש הקשר לנגישות"]', 'דנה שטרודל גימייל נקודה קום');
    await waitText('#alert', 'באנגלית'); eq(await page.$eval('#a11y_contact_email', (n) => n.value), mailBefore, 'a Hebrew e-mail is never filled in');
    await type('#a11y_contact_email', 'dana@example.co'); await type('#website', 'example.co.il'); await type('#phone', '050-1234568');
    await page.click('#submit'); await waitText('#status', 'הפרטים נשמרו');
    const after = await apiGet('/profile');
    eq(after.full_name, 'יוסי כהן', 'name'); eq(after.business_name, 'אינסטלציה כהן', 'business'); eq(after.phone, '050-1234568', 'phone typed over the recording'); eq(after.owner_email, 'shahar@gmail.com', 'owner e-mail');
    eq(after.website, 'https://example.co.il', 'the website with https'); eq(after.a11y_contact_name, 'דנה לוי', 'a11y name'); eq(after.a11y_contact_email, 'dana@example.co', 'a11y e-mail');
    await type('#website', 'javascript:alert(1)'); await page.click('#submit'); await waitText('#website-err', 'כתובת האתר'); eq((await apiGet('/profile')).website, 'https://example.co.il', 'a bad address is not saved');
    await type('#website', ''); await type('#full_name', 'דנה <b>כהן</b>'); await type('#phone', '050-1234567'); for (const k of ['a11y_contact_name', 'a11y_contact_phone', 'a11y_contact_email']) await type('#' + k, orig[k] || ''); await page.click('#submit'); await waitText('#status', 'הפרטים נשמרו'); eq((await apiGet('/profile')).website, null, 'an empty website clears it');
  } finally { await page.evaluate(() => localStorage.removeItem('__rec')); }
});

await step('VAT radios: "add" is the default, "exempt" is saved and shown again, the choice is kept apart from the other fields, and back to "add"', async () => {
  const mode = () => apiGet('/profile').then((p) => p.vat_mode);
  eq(await mode(), 'add', 'saved by the first login without a choice');
  await go('/pages/profile.html'); await page.waitForSelector('#form:not([hidden])');
  eq(await page.$eval('#vat_add', (n) => n.checked), true, 'add shown'); eq(await page.$eval('#vat_exempt', (n) => n.checked), false, 'exempt not shown');
  try {
    await page.click('label[for=vat_exempt]'); eq(await page.$eval('#vat_add', (n) => n.checked), false, 'one radio at a time'); await page.click('#submit'); await waitText('#status', 'הפרטים נשמרו');
    eq(await mode(), 'exempt', 'exempt saved');
    await go('/pages/profile.html'); await page.waitForSelector('#form:not([hidden])'); eq(await page.$eval('#vat_exempt', (n) => n.checked), true, 'exempt shown after a reload'); eq(await page.$eval('#vat_add', (n) => n.checked), false, 'add not shown');
  } finally {
    await go('/pages/profile.html'); await page.waitForSelector('#form:not([hidden])'); await page.click('label[for=vat_add]'); await page.click('#submit'); await waitText('#status', 'הפרטים נשמרו');
  }
  eq(await mode(), 'add', 'back to add');
});

await step('brand: a link home on professional pages (name says so), not a link on the customer portal; profile menu opens, Escape and Tab close it', async () => {
  await go('/pages/profile.html'); await page.waitForSelector('#form:not([hidden])');
  eq(await page.$eval('a.brand', (a) => a.getAttribute('aria-label')), 'מה סיכמנו – מסך הבית', 'brand name');
  await page.click('#menu-btn'); eq(await page.$eval('#menu', (m) => m.hidden), false, 'opened'); eq(await page.$eval('#menu-btn', (b) => b.getAttribute('aria-expanded')), 'true', 'expanded');
  await page.keyboard.press('Escape'); eq(await page.$eval('#menu', (m) => m.hidden), true, 'closed by Escape'); eq((await active()).id, 'menu-btn', 'focus back');
  await page.focus('#menu-btn'); await page.keyboard.press('Enter'); eq(await page.$eval('#menu', (m) => m.hidden), false, 'opened by keyboard');
  await page.keyboard.press('Escape');
  await page.focus('a.brand'); eq((await active()).outline, '3px', 'visible focus ring');
  await nav(() => page.keyboard.press('Enter')); eq(path(), '/pages/home.html', 'brand goes home');
  await page.goto(base + '/pages/portal.html#x'); eq(await page.$$eval('a.brand', (n) => n.length), 0, 'portal brand is not a link');
});

await step('voice: the shared recorder (press, press, "מתמללים"), text only, silence and empty keep the field, denied mic, offline, 60 s limit, server not configured falls back', async () => {
  await page.evaluate(() => localStorage.setItem('__rec', '1'));
  try {
    await say(HOME_OPEN); await waitCard();
    const mic = (l) => `button[aria-label="הקלטה מחדש: ${l}"]`, name = () => page.$eval('#f-name', (n) => n.value);
    const live = () => page.evaluate(() => [document.querySelector('[role=status]')?.textContent, document.querySelector('[role=alert]')?.textContent].join('|'));
    const before = await name();
    // 1. press, speak, press: "מקליטים", then the server's text goes in as TEXT (HTML stays characters), nothing else changes
    rules.once.set('POST /api/v1/ai/transcribe-audio', { status: 200, body: { text: '<b>דן</b> כהן' } });
    await page.click(mic('שם הלקוח')); await waitText('.mic-state', 'מקשיב'); has(await page.$eval('.mic-state', (n) => n.getAttribute('role')), 'status', 'the state is a live region'); eq(await page.$eval('.mic-state', (n) => n.hidden), false, 'the live region is never hidden'); eq(await page.$eval(mic('שם הלקוח'), (b) => b.disabled), false, 'the focused mic is never disabled'); eq(await page.$eval(mic('שם הלקוח'), (b) => b.classList.contains('rec')), true, 'the button is red (rec) while listening');
    eq(await page.$eval(mic('שם הלקוח'), (b) => b.getAttribute('aria-pressed')), 'true', 'pressed while recording');
    await page.click(mic('שם הלקוח'));
    await page.waitForFunction(() => document.querySelector('#f-name').value === '<b>דן</b> כהן', { timeout: 5000 });
    eq(await page.$$eval('#f-name ~ b, .field b', (n) => n.length), 0, 'no markup created'); eq(await page.$eval(mic('שם הלקוח'), (b) => b.hasAttribute('aria-pressed')), false, 'not pressed after');
    eq(await page.evaluate(() => window.__released), 1, 'microphone released');
    // 2. silence: the server answers an empty text: the field is NOT overwritten
    rules.once.set('POST /api/v1/ai/transcribe-audio', { status: 200, body: { text: '   ' } });
    await page.click(mic('שם הלקוח')); await page.click(mic('שם הלקוח')); await waitText('[role=alert]', 'לא שמענו');
    eq(await name(), '<b>דן</b> כהן', 'kept on silence');
    // 3. an empty recording (no audio data at all): nothing is sent
    await page.evaluate(() => { window.__recSize = 0; }); let sent = 0; const cnt = (r) => { if (r.url().includes('transcribe-audio')) sent++; }; page.on('request', cnt);
    await page.click(mic('שם הלקוח')); await page.click(mic('שם הלקוח')); await waitText('[role=alert]', 'לא נקלט קול'); eq(sent, 0, 'nothing uploaded'); eq(await name(), '<b>דן</b> כהן', 'kept on empty');
    await page.evaluate(() => { window.__recSize = undefined; });
    // 4. network drop while uploading: a clear message, the field stays, typing works
    rules.abortApi = true; await page.click(mic('שם הלקוח')); await page.click(mic('שם הלקוח')); await waitText('[role=alert]', 'אפשר להקליד'); rules.abortApi = false; page.off('request', cnt);
    eq(await name(), '<b>דן</b> כהן', 'kept offline');
    // 5. the very long recording stops by itself (the 60 s timer, shortened here) and is sent
    await page.evaluate(() => { const st = window.setTimeout; window.setTimeout = (f, ms, ...a) => st(f, ms === 30000 ? 200 : ms, ...a); });
    rules.once.set('POST /api/v1/ai/transcribe-audio', { status: 200, body: { text: 'דנה לוי' } });
    await page.click(mic('שם הלקוח')); await page.waitForFunction(() => document.querySelector('#f-name').value === 'דנה לוי', { timeout: 5000 });
    // 6. microphone permission denied: how to allow it
    await page.evaluate(() => { window.__deny = true; }); await page.click(mic('שם הלקוח')); await waitText('[role=alert]', 'אין הרשאה למיקרופון'); has(await text('[role=alert]'), 'מנעול', 'how'); await page.evaluate(() => { window.__deny = false; });
    // 7. the server says "not configured" (503): the browser's recognizer takes over (the stub answers window.__say), and keeps doing so
    await page.evaluate(() => { window.__say = 'מיכל אבן'; });
    rules.once.set('POST /api/v1/ai/transcribe-audio', { status: 503, body: { error: { code: 'stt_unavailable', message: 'x' } } });
    await page.click(mic('שם הלקוח')); await page.click(mic('שם הלקוח')); await page.waitForFunction(() => document.querySelector('#f-name').value === 'מיכל אבן', { timeout: 5000 });
    // 8. the same server (not configured in the offline run): the next press goes straight to the recognizer
    await page.evaluate(() => { window.__say = 'רון כהן'; }); await page.click(mic('שם הלקוח')); await page.waitForFunction(() => document.querySelector('#f-name').value === 'רון כהן', { timeout: 5000 });
    void before;
  } finally { await page.evaluate(() => localStorage.removeItem('__rec')); }
  // the home mic: opens the box and starts recording at once; the text is sent as the sentence, a proposal appears, nothing is saved
  await page.evaluate(() => localStorage.setItem('__rec', '1'));
  try {
    await go('/pages/home.html'); await page.waitForSelector('#mic');
    rules.once.set('POST /api/v1/ai/transcribe-audio', { status: 200, body: { text: HOME_OPEN } });
    await page.click('#mic'); await page.waitForSelector('#say-mic[aria-pressed=true]'); eq((await active()).id, 'say-mic', 'focus on the stop button');
    await page.click('#say-mic'); await waitCard(); has(await cardText(), 'דנה כהן', 'the spoken sentence was understood');
  } finally { await page.evaluate(() => localStorage.removeItem('__rec')); }
});

await step('the first recording of a tab shows a one-line notice about the outside service, with a link to the privacy page; later ones do not', async () => {
  // every wait is on the state of THIS field's recorder (data-state), never on text that is in the page while hidden; the second click comes only when it is really recording
  const box = '.field:has(#q) .mic-state', note = '.field:has(#q) .mic-notice';
  const state = (st) => page.waitForFunction((b, x) => document.querySelector(b)?.dataset.state === x, { timeout: 8000 * SLOW }, box, st).catch(async () => { throw new Error(`the recorder never reached "${st}" (it is ${await page.evaluate((b, m) => { const n = document.querySelector(b), x = document.querySelector(m); return JSON.stringify({ state: n?.dataset.state, msg: n?.querySelector('.mic-msg')?.textContent, busy: x?.getAttribute('aria-busy'), dis: x?.getAttribute('aria-disabled'), pressed: x?.getAttribute('aria-pressed'), alert: document.querySelector('#alert')?.textContent, status: document.querySelector('#status')?.textContent }); }, box, 'button[aria-label="הקלטה מחדש: חיפוש לקוח"]').catch(() => 'missing')})`); });
  rules.once.clear();
  await page.evaluate(() => { localStorage.setItem('__rec', '1'); sessionStorage.removeItem('ms.micNotice'); });
  try {
    await go('/pages/customers.html'); await page.waitForSelector('#q');
    // the fake recorder is installed by a script that reads localStorage when the document starts: without it the stub recognizer answers within 10 ms and "listening" is never seen
    if (!(await page.evaluate(() => typeof MediaRecorder === 'function'))) { await go('/pages/customers.html'); await page.waitForSelector('#q'); }
    eq(await page.evaluate(() => typeof MediaRecorder === 'function' && !!navigator.mediaDevices?.getUserMedia), true, 'the fake server recorder is on');
    const mic = 'button[aria-label="הקלטה מחדש: חיפוש לקוח"]';
    await page.waitForSelector(mic);
    rules.once.set('POST /api/v1/ai/transcribe-audio', { status: 200, body: { text: 'משה' } });
    await page.click(mic); await state('listening');
    eq(await page.$eval(note, (n) => n.hidden), false, 'visible while recording'); has(await text(note), 'נשלחת לתמלול בשירות חיצוני', 'notice text'); eq(await page.$eval(note + ' a', (n) => n.getAttribute('href')), '/pages/privacy.html', 'link');
    await page.click(mic); await state('captured'); eq(await page.$eval(note, (n) => n.hidden), true, 'gone after');
    rules.once.set('POST /api/v1/ai/transcribe-audio', { status: 200, body: { text: 'דנה' } });
    await page.click(mic); await state('listening'); eq(await page.$eval(note, (n) => n.hidden), true, 'not shown the second time'); await page.click(mic); await state('captured');
  } finally { rules.once.clear(); await page.evaluate(() => localStorage.removeItem('__rec')); }
});

await step('microphones on the customers search box and on the profile groups (the same states); English e-mail words become an address', async () => {
  await page.evaluate(() => localStorage.setItem('__rec', '1'));
  try {
    await go('/pages/customers.html'); await page.waitForSelector('#q');
    rules.once.set('POST /api/v1/ai/transcribe-audio', { status: 200, body: { text: 'משה' } });
    await page.click('button[aria-label="הקלטה מחדש: חיפוש לקוח"]'); await waitText('.mic-state', 'מקשיב'); await page.click('button[aria-label="הקלטה מחדש: חיפוש לקוח"]');
    await page.waitForFunction(() => document.querySelector('#q').value === 'משה', { timeout: 5000 });
    await go('/pages/profile.html'); await page.waitForSelector('#a11y_contact_email');
    eq(await page.$$eval('#form .mic-btn', (n) => n.length), 4, 'two group microphones and two English-only e-mail microphones');
    rules.once.set('POST /api/v1/ai/transcribe-audio', { status: 200, body: { text: 'dana at gmail dot com' } });
    await page.click('button[aria-label="הקלטה באנגלית: אימייל איש הקשר לנגישות"]'); await page.click('button[aria-label="הקלטה באנגלית: אימייל איש הקשר לנגישות"]');
    await page.waitForFunction(() => document.querySelector('#a11y_contact_email').value === 'dana@gmail.com', { timeout: 5000 });
    await waitText('.mic-state', 'נקלט');
  } finally { await page.evaluate(() => localStorage.removeItem('__rec')); }
});

await step('login stays typed: no microphone, no voice button', async () => {
  for (const p of ['/pages/login.html', '/pages/forgot.html']) { await go(p); eq(await page.$$eval('.mic, #mic, #voice, #say', (n) => n.length), 0, p); }
});

await step('e-mail link: an expired link shows a clear error, the address is cleaned', async () => {
  await page.evaluate(() => sessionStorage.clear());
  await go('/pages/login.html?next=profile#error=access_denied&error_code=otp_expired&error_description=Email+link+is+invalid+or+has+expired');
  await waitText('#alert', 'הקישור פג תוקף'); eq(new URL(page.url()).hash, '', 'hash removed'); eq(new URL(page.url()).search, '?next=profile', 'next kept');
});

await step('e-mail link: confirmation (#access_token… and ?code=…) says "האימייל אושר", tokens removed, nothing stored', async () => {
  await go('/pages/login.html#access_token=SECRETTOKEN123&refresh_token=SECRETREFRESH&type=signup&expires_in=3600');
  await waitText('#status', 'האימייל אושר'); eq(page.url().includes('SECRET'), false, 'tokens gone from the address'); 
  eq((await store()).includes('SECRET'), false, 'nothing stored'); eq(await page.evaluate(() => document.documentElement.outerHTML.includes('SECRET')), false, 'nothing in the page');
  await go('/pages/login.html?code=abc123'); await waitText('#status', 'האימייל אושר'); eq(new URL(page.url()).search, '', 'code removed');
});

await step('e-mail link: recovery -> "בחרו סיסמה חדשה", validation, new password works, old does not, token never stored', async () => {
  await ctl('adduser', 'reset@example.co|old-password-1|1|1');
  const tok = await ctl('mint', 'reset@example.co');
  await goFresh(`/pages/login.html#access_token=${tok}&refresh_token=r&type=recovery&token_type=bearer&expires_in=3600`);
  await page.waitForSelector('#reset:not([hidden])'); eq(await text('#h1'), 'בחרו סיסמה חדשה', 'h1'); eq((await active()).id, 'newpw', 'focus'); eq(new URL(page.url()).hash, '', 'hash removed');
  eq((await store()).includes(tok.slice(-30)), false, 'token not stored'); eq(await page.$eval('#form', (n) => n.hidden), true, 'login form hidden'); await shot('recovery');
  await page.click('#reset-go'); await waitText('#newpw-err', 'יש להזין סיסמה');
  await type('#newpw', 'short'); await page.click('#reset-go'); await waitText('#newpw-err', 'לפחות 8 תווים');
  await type('#newpw', 'brand-new-pass-2'); await type('#newpw2', 'different-pass-3'); await page.click('#reset-go'); await waitText('#newpw2-err', 'אינן זהות');
  await type('#newpw', 'old-password-1'); await type('#newpw2', 'old-password-1'); await page.click('#reset-go'); await waitText('#newpw-err', 'זהה לישנה');
  await type('#newpw', 'brand-new-pass-2'); await type('#newpw2', 'brand-new-pass-2'); await page.click('#reset-go'); await waitText('#status', 'הסיסמה עודכנה');
  await page.waitForSelector('#form:not([hidden])'); eq(await text('#h1'), 'כניסה', 'back to login');
  await type('#email', 'reset@example.co'); await type('#password', 'old-password-1'); await page.click('#submit'); await waitText('#password-err', 'שגויים');
  await type('#password', 'brand-new-pass-2'); await page.click('#submit'); await page.waitForFunction(() => location.pathname === '/pages/profile.html', { timeout: 8000 * SLOW }); // no profile yet: home sends it to the profile form
});

await step('e-mail link: a recovery token the server refuses closes the form with a clear message', async () => {
  await page.evaluate(() => sessionStorage.clear());
  await goFresh('/pages/login.html#access_token=garbage.token.value&type=recovery'); await page.waitForSelector('#reset:not([hidden])');
  await type('#newpw', 'brand-new-pass-2'); await type('#newpw2', 'brand-new-pass-2'); await page.click('#reset-go'); await waitText('#alert', 'הקישור פג תוקף');
  await page.waitForSelector('#form:not([hidden])'); eq(await page.$eval('#reset', (n) => n.hidden), true, 'form closed');
});

await step('keyboard only: home -> typed sentence -> card -> choose with arrows -> נכון', async () => {
  await page.evaluate(() => sessionStorage.clear()); await go('/pages/login.html'); await type('#email', EMAIL); await type('#password', PASS); await nav(() => page.click('#submit'));
  await page.waitForSelector('#mic'); await reach('#typing'); await page.keyboard.press('Enter'); await page.waitForSelector('#say'); eq((await active()).id, 'say', 'focus in the box');
  await page.keyboard.type('מה המצב אצל דנה?'); await reach('#say-go'); await page.keyboard.press('Enter'); await waitCard(); eq((await active()).tag, 'DIV', 'card takes focus');
  await reach('#yes'); await page.keyboard.press('Enter'); await waitText('#pick-err', 'בחרו'); await page.keyboard.press('ArrowDown');
  eq(await page.$$eval('input[name=pick]:checked', (n) => n.length), 1, 'an arrow key chose one'); await reach('#yes'); await nav(() => page.keyboard.press('Enter')); eq(path(), '/pages/customer.html', 'path');
});

await step('keyboard only: customers search -> result -> card -> history chips (Space/Enter) -> job file', async () => {
  await go('/pages/customers.html'); await reach('#q'); await page.keyboard.type('דנה'); await page.keyboard.press('Enter'); await waitText('#results', 'נמצאו 2');
  await reach('#results .bc-open'); await nav(() => page.keyboard.press('Enter')); eq(path(), '/pages/job.html', 'the card opens the job file');
  await go(`/pages/customer.html?id=${S.dana}&view=history`); await page.waitForSelector('.chips');
  await reach('details.disc > summary'); await page.keyboard.press('Enter'); await reach('.chip[data-k=year]'); await page.keyboard.press('Space'); await page.waitForFunction(() => document.querySelector('.chip[data-k=year]').getAttribute('aria-pressed') === 'true');
  await reach('.chip[data-k=range]'); await page.keyboard.press('Enter'); eq((await active()).id, 'rf', 'range opens, focus on the first date');
  await reach('#content ul.list a.item'); await nav(() => page.keyboard.press('Enter')); eq(path(), '/pages/job.html', 'job file');
});

await step('keyboard only: opening (radios, new customer fields), appointments sheets (focus trap, Esc, Enter on "no")', async () => {
  await say('יעל ברק, נזילה בברז. אבוא לאבחן מחר בעשר'); await waitCard(); await reach('#yes'); await nav(() => page.keyboard.press('Enter'));
  await reach('input[name=who]'); await page.keyboard.press('ArrowDown'); eq(await page.$eval('input[name=who]:checked', (n) => n.value), 'new', 'arrow selects "new"'); await page.waitForSelector('#new-fields:not([hidden])');
  await reach('#c-name'); await reach('#go1'); await page.keyboard.press('Enter'); await waitText('#c-phone-err', 'טלפון תקין');
  // one approved visit ahead, so that the week has something to open
  eq(await page.evaluate(async (wo) => {
    const auth = { Authorization: 'Bearer ' + JSON.parse(sessionStorage['ms.session']).access_token, 'Content-Type': 'application/json' };
    const post = async (p, body, headers = auth) => (await fetch('/api/v1' + p, { method: 'POST', headers, body: JSON.stringify(body || {}) }));
    await post(`/work-orders/${wo}/appointments`, { kind: 'work', starts_at: new Date(Date.now() + 3 * 3600000).toISOString().slice(0, 16) + ':00Z' });
    const tok = (await (await post(`/work-orders/${wo}/portal-link`)).json()).url.split('#')[1], h = { 'X-Portal-Token': tok, 'Content-Type': 'application/json' };
    const v = await (await fetch('/api/v1/portal', { headers: h })).json();
    return (await post('/portal/answer', { decision: 'approved', hash: v.request.hash }, h)).status;
  }, S.current), 200, 'a visit approved');
  await go('/pages/appointments.html'); await page.waitForSelector('.wk-slot'); await reach('.wk-open'); await page.keyboard.press('Enter'); await page.waitForSelector('dialog[open]');
  for (let i = 0; i < 14; i++) { await page.keyboard.press('Tab'); if (!(await page.evaluate(() => !!document.activeElement.closest('dialog')))) throw new Error('focus left the sheet'); }
  await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('dialog')); eq(await page.evaluate(() => document.activeElement.classList.contains('wk-open')), true, 'focus back on the opener');
});

await step('no horizontal scroll at 320 and no vertical scroll at 375x700 on the one-thing screens', async () => {
  for (const p of ['/pages/home.html', '/pages/customers.html', `/pages/customer.html?id=${S.dana}`, '/pages/appointments.html', '/pages/profile.html', '/pages/open.html']) {
    await go(p); await sleep(400); await page.setViewport({ width: 320, height: 640, deviceScaleFactor: 1 }); const o = await overflow(); if (o.h > 0) throw new Error(`${p} 320 sideways ${o.h}`); await page.setViewport(PHONE);
  }
  await go('/pages/home.html'); await sleep(500); await firstScreen();
});

await step('profile page: no sideways scroll at 375 and 320 (a real phone viewport) with long unbroken values, with errors showing, with the recording notice and the dialog open', async () => {
  const LONG = 'x'.repeat(190), BIG = (w) => ({ width: w, height: 700, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  const wide = () => page.evaluate(() => [...document.querySelectorAll('body *')].filter((n) => { const r = n.getBoundingClientRect(); return r.width && (r.right > innerWidth + 0.5 || r.left < -0.5); }).slice(0, 4).map((n) => n.tagName + '#' + n.id + '.' + n.className).join(' | '));
  const flat = async (what) => { for (const w of [375, 320]) { await page.setViewport(BIG(w)); await sleep(150); const o = await overflow(); if (o.h > 0) throw new Error(`profile ${what} at ${w}px scrolls sideways by ${o.h}: ${await wide()}`); } };
  await page.evaluate(() => localStorage.setItem('__rec', '1'));
  try {
    await page.setViewport(BIG(375)); // a phone viewport; switching to it reloads the page once, so it is set before anything is typed
    await go('/pages/profile.html'); await page.waitForSelector('#website');
    await page.evaluate((L) => { sessionStorage.removeItem('ms.micNotice'); for (const [id, v] of Object.entries({ full_name: L, business_name: L, owner_email: L + '@' + L + '.com', website: 'https://' + L + '.co.il', a11y_contact_name: L, a11y_contact_email: L + '@x.co' })) { const n = document.getElementById(id); n.value = v; n.dispatchEvent(new Event('input', { bubbles: true })); } }, LONG);
    await flat('long values');
    await page.click('#submit'); await sleep(300); await flat('errors'); // the e-mails are longer than allowed, the phone is empty
    await page.click('#biz-mic-field button'); await page.waitForFunction(() => document.querySelector('#biz-mic-field .mic-state')?.dataset.state === 'listening', { timeout: 8000 * SLOW });
    await flat('recording notice'); await page.click('#biz-mic-field button'); await page.waitForFunction(() => document.querySelector('#biz-mic-field .mic-state')?.dataset.state !== 'listening', { timeout: 8000 * SLOW });
    await page.click('#why'); await sleep(300); await flat('dialog'); await page.keyboard.press('Escape');
  } finally { await page.setViewport(PHONE); await page.evaluate(() => localStorage.removeItem('__rec')); }
});

// ---------- round 2 fixes: the opening sentence, voice navigation, the card's whole job, the previous times, the job summary ----------
const apiPost = (p, body) => page.evaluate(async (p, body) => { const s = JSON.parse(sessionStorage['ms.session']); const r = await fetch('/api/v1' + p, { method: 'POST', headers: { Authorization: 'Bearer ' + s.access_token, 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); return { status: r.status, body: await r.json() }; }, p, body);
const apiCall = (method, p, body) => page.evaluate(async (m, p, body) => { const s = JSON.parse(sessionStorage['ms.session']); const r = await fetch('/api/v1' + p, { method: m, headers: { Authorization: 'Bearer ' + s.access_token, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) }); return { status: r.status, body: await r.json() }; }, method, p, body);
const tomorrowDMY = () => { const p = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jerusalem', day: 'numeric', month: 'numeric', year: 'numeric' }).formatToParts(new Date(Date.now() + 864e5)); const g = (t) => p.find((x) => x.type === t).value; return `${g('day')}.${g('month')}.${g('year')}`; };
const tomorrowISO = () => { const p = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jerusalem', day: '2-digit', month: '2-digit', year: 'numeric' }).formatToParts(new Date(Date.now() + 864e5)); const g = (t) => p.find((x) => x.type === t).value; return `${g('year')}-${g('month')}-${g('day')}`; };
const tomorrowLocal = (hm) => { const p = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jerusalem', day: '2-digit', month: '2-digit', year: 'numeric' }).formatToParts(new Date(Date.now() + 864e5)); const g = (t) => p.find((x) => x.type === t).value; return `${g('day')}.${g('month')}.${g('year')} ${hm}`; };
const OWNER_TEXT = () => `דנה כהן\nהרצלייה דרך רמתיים\nמדווחת על ישרותים שצריך להחליף ניאגרה 50 ש"ח\nעבודה 100 ש"ח\nיתבצע ${tomorrowDMY()} שעה 11:00`;
const LONG_TEXT = () => `דנה כהן מדווחת על ישרותים שצריך להחליף ניאגרה 50 ש"ח עבודה 100 ש"ח בהרצליה דרך רמתיים יתבצע ${tomorrowDMY()} שעה 11:00`;
const DEMO = 'דנה כהן, נזילה מתחת לכיור, הרצל 10, אבוא מחר בעשר, מאה ועוד מע"מ';
const sayMulti = async (sentence) => { // a typed multi-line text: set the value, then send
  await go('/pages/home.html'); await page.waitForSelector('#mic'); await page.click('#typing'); await page.waitForSelector('#say');
  await page.$eval('#say', (n, v) => { n.value = v; n.dispatchEvent(new Event('input')); }, sentence); await page.click('#say-go');
};

// home's "חדש מהלקוחות" box makes the page taller when there is news: the one-screen rule is measured with the news marked seen
const clearNews = async () => { await go('/pages/home.html'); await page.waitForSelector('#mic'); await page.evaluate(async () => { const s = JSON.parse(sessionStorage['ms.session']); await fetch('/api/v1/customer-news/seen', { method: 'POST', headers: { Authorization: 'Bearer ' + s.access_token, 'Content-Type': 'application/json' }, body: JSON.stringify({ up_to: new Date().toISOString() }) }); }); };
await step('voice hint: the mic says what it does, announced (aria-describedby), still one screen at 375x700 and 320', async () => {
  await clearNews(); await go('/pages/home.html'); await page.waitForSelector('#mic');
  eq(await page.$eval('#mic', (n) => n.getAttribute('aria-describedby')), 'mic-hint', 'described by the hint');
  const hint = await text('#mic-hint'); for (const x of ['פתח עבודה', 'תראה לי את הלקוחות', 'מה השבוע שלי', 'מה המצב אצל דנה']) has(hint, x, 'example');
  await firstScreen(); let o = await overflow(); if (o.h > 0) throw new Error('home overflow ' + JSON.stringify(o));
  await page.setViewport({ width: 320, height: 640, deviceScaleFactor: 1 }); o = await overflow(); if (o.h > 0) throw new Error('home 320 sideways ' + o.h); await page.setViewport(PHONE);
  await shot('home-hint');
});

await step('voice navigation from home: each phrase lands on the right page, focus on the heading, nothing saved, no "נכון"', async () => {
  const phrases = [['תראה לי את הלקוחות', '/pages/customers.html'], ['מה השבוע שלי?', '/pages/appointments.html'], ['הפרופיל שלי', '/pages/profile.html'], ['חפש את משה', '/pages/customers.html'], ['מה יש לי מחר', '/pages/appointments.html']];
  const t0 = await count('ai_tasks');
  for (const [phrase, to] of phrases) {
    await go('/pages/home.html'); await page.waitForSelector('#mic'); await page.click('#typing'); await page.waitForSelector('#say'); await type('#say', phrase);
    await Promise.all([page.waitForFunction((t) => location.pathname === t, { timeout: 8000 * SLOW }, to), page.click('#say-go')]); await sleep(900);
    eq((await active()).id, 'h1', 'focus on the heading after "' + phrase + '"');
  }
  await page.waitForFunction(() => document.querySelector('#results')?.textContent.includes('משה'), { timeout: 8000 * SLOW }).catch(() => {});
  eq(await count('ai_tasks'), t0, 'navigation creates no proposal');
  await go('/pages/home.html'); await page.click('#typing'); await type('#say', 'בלה'); await page.click('#say-go'); await waitText('label[for=say]', 'אפשר לומר'); has(await text('label[for=say]'), 'פתח עבודה', 'lists what it can do');
});

await step('customers page: the same voice box with its own hint; "חפש את משה", "דנה כהן מהרצליה", "תפתח את דנה כהן" (two matches: choose), global phrases', async () => {
  await go('/pages/customers.html'); await page.waitForSelector('#mic'); has(await text('#mic-hint'), 'חפש את משה', 'page hint');
  const box = await page.$eval('#mic', (n) => { const r = n.getBoundingClientRect(); return [r.width, r.height]; }); if (box[0] < 48 || box[1] < 48) throw new Error('mic target ' + box);
  await page.click('#typing'); await type('#say', 'חפש את משה'); await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle0' }), page.click('#say-go')]);
  eq(await page.$eval('#q', (n) => n.value), 'משה', 'search filled'); await waitText('#results', 'משה לוי'); eq((await active()).id, 'h1', 'focus on the heading');
  await page.click('#typing'); await type('#say', 'דנה כהן מהרצליה'); await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle0' }), page.click('#say-go')]);
  eq(await page.$eval('#q', (n) => n.value), 'דנה כהן', 'the place is not part of the name'); await waitText('#results', 'דנה כהן');
  await page.click('#typing'); await type('#say', 'תפתח את דנה'); await page.click('#say-go'); await waitCard(); eq(await page.$$eval('input[name=pick]', (n) => n.length), 2, 'two Danas: choose, never auto');
  await page.click('#back').catch(() => {}); await go('/pages/customers.html'); await page.click('#typing'); await type('#say', 'כמה גביתי מדנה כהן השנה?'); await page.click('#say-go'); await waitCard();
  await page.click('#yes'); await page.waitForFunction(() => location.pathname === '/pages/customer.html' && location.search.includes('view=history'), { timeout: 8000 * SLOW });
  await go('/pages/customers.html'); await page.click('#typing'); await type('#say', 'הפגישות שלי'); await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle0' }), page.click('#say-go')]); eq(path(), '/pages/appointments.html', 'global phrase');
  await go('/pages/customers.html'); await shot('customers-voice');
});

await step('voice box on the customer card, the appointments page and the job file; none on the history page', async () => {
  for (const p of [`/pages/customer.html?id=${S.dana}`, '/pages/appointments.html', `/pages/job.html?id=${S.current}`]) { await go(p); await page.waitForSelector('#mic'); await page.waitForSelector('#content *'); }
  await go(`/pages/customer.html?id=${S.dana}&view=history`); await page.waitForSelector('#content *'); eq(await page.$$eval('#mic, #typing', (n) => n.length), 0, 'no mic on the history');
});

await step('the owner\'s opening text: every field on the card, nothing saved before "נכון", then the whole flow creates customer, job, event, visit and a DRAFT estimate', async () => {
  const c = async () => [await count('customers'), await count('work_orders'), await count('appointments'), await count('work_agreements'), await count('work_events')].join();
  const before = await c();
  await sayMulti(OWNER_TEXT()); await waitCard();
  const card = await cardText();
  for (const x of ['דנה כהן', 'הרצלייה דרך רמתיים', 'ישרותים שצריך להחליף ניאגרה', 'ניאגרה', '50', 'עבודה', '100', 'לא נאמר, בדקו', 'מעבר ישיר לעבודה', 'עוד לא אושרה על ידי הלקוח']) has(card, x, 'card');
  eq(JSON.stringify(await cardVisit()), JSON.stringify({ kind: 'work', date: tomorrowISO(), time: '11:00' }), 'the visit fields');
  await shot('open-owner-card');
  eq(await c(), before, 'nothing saved by the proposal');
  await nav(() => page.click('#yes')); eq(path(), '/pages/open.html', 'path'); eq(await c(), before, 'nothing saved by "נכון"');
  has(await text('.card.ai'), '₪50', 'step 1 shows the items'); has(await text('.card.ai'), 'הצעת מחיר', 'draft label'); await shot('open-owner-who');
  eq(await page.$$eval('input[name=who]:checked', (n) => n.length), 0, 'no customer preselected'); await page.click('#who0'); await page.click('#go1'); await page.waitForSelector('#go2');
  has(await text('#content'), 'ביקור לעבודה: ' + tomorrowLocal('11:00'), 'the work visit'); has(await text('#content'), '₪100', 'step 2 shows the items'); await shot('open-owner-final');
  eq(await c(), before, 'nothing saved before the last button');
  await page.click('#go2'); await waitText('#h1', 'העבודה נפתחה'); has(await text('#content'), 'הצעת המחיר נשלחה ללקוח', 'done says draft');
  const [c0, w0, a0, g0, e0] = before.split(',').map(Number);
  eq(await c(), [c0, w0 + 1, a0 + 1, g0 + 1, e0 + 2].join(), 'one job, one visit, one draft estimate, the first event (+ the visit event of the database)');
  const wo = new URL(await page.$eval('a.btn.primary', (n) => n.href)).searchParams.get('id');
  const ap = (await apiGet(`/work-orders/${wo}/appointments`)).items[0]; eq(ap.kind, 'work', 'the work visit'); eq(ap.fee_total, null, 'no fee on a work visit');
  const ag = (await apiGet(`/work-orders/${wo}/agreements`)).items; eq(ag.length, 1, 'one agreement'); eq(ag[0].status, 'pending', 'submitted with the visit'); eq(ag[0].is_estimate, true, 'estimate');
  eq(ag[0].items.map((i) => `${i.kind}:${i.description}:${i.amount}`).join('|'), 'part:ניאגרה:50.00|labor:עבודה:100.00', 'items'); eq(ag[0].total_amount, '177.00', 'engine total: 150 + 18% VAT');
  const evs = (await apiGet(`/work-orders/${wo}/events`)).items; eq(evs[0].source_reference, 'opening', 'first event'); eq(evs[0].description, OWNER_TEXT().replace(/\s+/g, ' '), 'the original text (the route stores one block of text)'); eq(evs[0].source_type, 'original', 'source');
  S.owner = wo;
});

await step('the card and the job file show "מה סוכם בפתיחה": problem, address, time, items, the engine\'s total, "עוד לא אושר", what was said, the first timeline line', async () => {
  for (const p of [`/pages/job.html?id=${S.owner}`]) {
    await go(p); await page.waitForFunction(() => document.querySelector('#content')?.textContent.includes('מה סוכם בפתיחה'), { timeout: 8000 * SLOW }); await page.$eval('#prev-stages', (d) => { d.open = true; });
    const t = await text('#content');
    for (const x of ['ישרותים שצריך להחליף ניאגרה', 'הרצלייה דרך רמתיים', 'ביקור לעבודה', '₪50', '₪100', 'מע"מ 18%', '₪27', '₪177', 'נשלח ללקוח, ממתין לאישור', 'מה נאמר', 'מה קרה, לפי הסדר', 'נפתחה העבודה']) has(t, x, p + ' ' + x);
    has(await page.$eval('details.disc .said', (n) => n.textContent), 'שעה 11:00', 'the original text');
  }
  eq(await page.$eval('#prev-stages details.disc:last-of-type', (n) => n.open), false, 'the timeline is closed by default'); eq(await page.$eval('#prev-stages', (n) => n.id), 'prev-stages', 'earlier stages are one disclosure');
  await shot('job-opening'); has(await text('#content'), 'הורדה כ-PDF / הדפסה', 'one print button'); if ((await text('#content')).includes('אין קבצים')) throw new Error('the empty files section is gone');
});

await step('the card shows the whole current job: opening + approved estimate + an approved change + a pending change, from the engine', async () => {
  const ch = await apiPost(`/work-orders/${S.current}/changes`, { description: 'החלפת ברז נוסף', net_amount: '80.00', add_vat: true }); eq(ch.status, 201, 'change drafted');
  eq((await apiPost(`/changes/${ch.body.id}/submit`, { version: ch.body.version })).status, 200, 'submitted: pending');
  eq((await apiPost(`/work-orders/${S.current}/events`, { event_type: 'system', description: 'נזילה מתחת לכיור, אבוא היום', source_type: 'original', source_reference: 'opening', visibility: 'internal' })).status, 201, 'opening event');
  await go(`/pages/customers.html`); const dana = S.dana;
  // Dana's newest job is the one opened above; the seeded job is read through its own job file and the card of Moshe is not involved
  await go(`/pages/job.html?id=${S.current}`); await page.waitForFunction(() => document.querySelector('#content')?.textContent.includes('מה סוכם בפתיחה'), { timeout: 8000 * SLOW });
  const t = await text('#content'); const bill = await apiGet(`/work-orders/${S.current}/bill`); const sum = await apiGet(`/work-orders/${S.current}/summary`);
  for (const x of ['החלפת צינור', 'החלפת ברז נוסף', 'ממתין לאישור', 'תוספת', 'מזה ממתין לאישור הלקוח', 'סך הכול אם יאושר', '₪' + sum.pending_total, '₪' + bill.grand_total, '₪' + bill.vat_total, 'ביקור לעבודה']) has(t, x, x);
  eq(await page.$$eval('#content .stage-panel ul.receipt', (n) => n.filter((u) => u.textContent.includes('סך הכול')).length), 1, 'ONE calculation with a total in the current stage (the first estimate sits closed under the earlier stages)');
  void dana;
});

await step('the customer card is focused: header, the stage line, the current stage, the next step, a link to the whole file; the details moved to the job file', async () => {
  await go(`/pages/customer.html?id=${S.dana}`); await page.waitForSelector('ol.stages', { timeout: 8000 * SLOW });
  has(await text('ol.stages [aria-current=step]'), '(השלב הנוכחי)', 'a current stage'); has(await text('#content'), 'לתיק העבודה המלא', 'link'); eq(await page.$$eval('#content > details', (n) => n.length), 1, 'one disclosure: the earlier stages'); eq(await page.$eval('#prev-stages', (n) => n.open), false, 'closed');
  for (const gone of ['מה קרה, לפי הסדר']) eq((await text('#content')).includes(gone), false, gone + ' is off the card');
  const href = await page.$eval('#full-file', (n) => n.getAttribute('href')); has(href, '/pages/job.html?id=', 'file link');
  await shot('customer-focused');
});


await step('previous times: a plain list (date · title · final total · status), newest first, the period totals in one closed disclosure, no mic, empty state', async () => {
  await go(`/pages/customer.html?id=${S.dana}&view=history`); await page.waitForSelector('#content ul.list a.item'); await waitText('#h1', 'פעמים קודמות אצל דנה כהן');
  const rows = await page.$$eval('#content > ul.list > li', (n) => n.map((x) => x.textContent)); if (rows.length < 4) throw new Error('rows ' + rows.length);
  has(rows[0], 'סכום סופי', 'final total on every line');
  const dt = await page.$$eval('#content > ul.list .name', (n) => n.map((x) => x.textContent.split(' · ')[0].split('.').reverse().join('-'))); for (let i = 1; i < dt.length; i++) if (dt[i] > dt[i - 1]) throw new Error('not newest first ' + dt);
  eq(await page.$eval('details.disc', (n) => n.open), false, 'totals closed'); has(await text('details.disc > summary'), 'סכומים לפי תקופה', 'disclosure');
  if ((await page.$$eval('#content > button.noprint, #content > .btn.noprint', (n) => n.length)) > 0) throw new Error('the print button is only inside the totals');
  await shot('history-previous');
  await go(`/pages/customer.html?id=${S.moshe}&view=history&from=2001-01-01T00:00:00%2B02:00&to=2001-02-01T00:00:00%2B02:00`); await waitText('#content', 'אין עבודות בתקופה הזו'); eq(await page.$eval('details.disc', (n) => n.open), true, 'a period from the address opens the totals');
  const fresh = (await apiPost('/customers', { full_name: 'אין עבודות', phone: '050-9990001', address: 'חיפה 1' })).body.id;
  await go(`/pages/customer.html?id=${fresh}&view=history`); await waitText('#content', 'עוד אין פעמים קודמות');
});

await step('job summary: one print button, title = customer + job + date, no files section, the timeline in plain Hebrew (no raw codes), closed', async () => {
  await go(`/pages/job.html?id=${S.owner}`); await page.waitForSelector('#print'); eq((await page.$$('#print')).length, 1, 'one print button');
  const t = await page.title(); has(t, 'דנה כהן', 'title customer'); has(t, 'ישרותים', 'title job');
  await page.$eval('details.disc:last-of-type > summary', (n) => n.click()); const tl = await text('details.disc:last-of-type');
  for (const code of ['initial_diagnosis', 'system', 'appointment', 'price_documentation', 'work_progress']) if (tl.includes(code)) throw new Error('raw code in the timeline: ' + code);
  await page.emulateMediaType('print'); const shown = await page.$eval('#print', (n) => getComputedStyle(n).display); await page.emulateMediaType('screen'); eq(shown, 'none', 'the button is not printed');
});

await step('keyboard only: voice box on the customers page (Tab to the mic, Enter, type, Enter) and the disclosures', async () => {
  await go('/pages/customers.html'); await reach('#typing'); await page.keyboard.press('Enter'); await page.waitForSelector('#say'); await page.keyboard.type('חפש את משה'); await reach('#say-go');
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle0' }), page.keyboard.press('Enter')]); eq((await active()).id, 'h1', 'focus on the heading'); await waitText('#results', 'משה לוי');
});

await step('edge cases: empty, Hebrew + HTML, address only, prices without time, one question for a time without prices; the work/diagnosis answer', async () => {
  await say('   '); await waitText('#say-err', 'יש לכתוב');
  await say('דנה <b>כהן</b>, נזילה בברז <script>alert(1)</script> הרצל 10, מאה ש"ח'); await waitCard(); eq(await page.$$eval('.card.ai b, .card.ai script', (n) => n.length), 0, 'no injected elements'); has(await cardText(), '100', 'prices without time are still items');
  await say('הרצל 10 חיפה רחוב הגפן קומה שלישית דירה ארבע'); await waitCard(); has(await cardText(), 'הרצל 10', 'address is the address'); eq(await page.$eval('#f-title', (n) => n.value), '', 'no problem said');
  await say('הרצל 10'); await waitText('label[for=say]', 'תארו'); eq(await page.$$('.card.ai').then((n) => n.length), 0, 'too little: one question, no card');
  await say('נזילה בברז, אבוא מחר בעשר'); await waitText('label[for=say]', 'ביקור אבחון או מועד העבודה?'); eq(await page.$$('.card.ai').then((n) => n.length), 0, 'one question, no card');
  await type('#say', 'נזילה בברז, אבוא מחר בעשר, ביקור לעבודה'); await page.click('#say-go'); await waitCard(); eq(JSON.stringify(await cardVisit()), JSON.stringify({ kind: 'work', date: tomorrowISO(), time: '10:00' }), 'answer: the work visit');
  await say('נזילה בברז, אבוא לאבחן מחר בעשר'); await waitCard(); eq((await cardVisit()).kind, 'diagnosis', 'diagnosis as before');
});

await step('the long sentence gives the same fields; the demo sentence keeps its result and adds the work visit', async () => {
  await sayMulti(LONG_TEXT()); await waitCard(); let card = await cardText();
  for (const x of ['דנה כהן', 'הרצליה דרך רמתיים', 'ניאגרה', '50', '100']) has(card, x, 'long ' + x);
  eq(JSON.stringify(await cardVisit()), JSON.stringify({ kind: 'work', date: tomorrowISO(), time: '11:00' }), 'long: visit');
  await say(DEMO); await waitCard(); card = await cardText();
  for (const x of ['דנה כהן', 'הרצל 10', 'נזילה מתחת לכיור', '100']) has(card, x, 'demo ' + x);
  eq(JSON.stringify(await cardVisit()), JSON.stringify({ kind: 'work', date: tomorrowISO(), time: '10:00' }), 'demo: visit');
});

await step('opening: "לתקן" on the open page returns to the sentence with the original text; a retry after a network loss creates the estimate once', async () => {
  await say(DEMO.replace('דנה כהן', 'ליאת סבן')); await waitCard(); await nav(() => page.click('#yes')); await page.click('#fix-open'); await page.waitForSelector('#yes'); has(await page.$eval('#f-name', (n) => n.value), 'ליאת סבן', 'one screen back: the card, with what was said'); await page.click('#fix'); await page.waitForSelector('#say');
  has(await page.$eval('#say', (n) => n.value), 'ליאת סבן', 'two screens back: the text in the box'); await page.click('#say-go'); await waitCard(); await nav(() => page.click('#yes'));
  const g0 = await count('work_agreements'); await page.click('#who99'); await type('#c-phone', '054-777-1212'); await page.click('#go1'); await page.waitForSelector('#go2');
  rules.once.set('POST /api/v1/work-orders/', 1);
  rules.abortApi = true; await page.click('#go2'); await waitText('#alert', 'אין חיבור לרשת'); rules.abortApi = false;
  await page.click('#go2'); await waitText('#h1', 'העבודה נפתחה'); eq(await count('work_agreements'), g0 + 1, 'one estimate only');
});

// ---------- round 3: editable opening card, visit approval by WhatsApp and the customer page, setting a visit later, home ----------
const setVal = (sel, v) => page.$eval(sel, (n, v) => { n.value = v; n.dispatchEvent(new Event('input', { bubbles: true })); n.dispatchEvent(new Event('change', { bubbles: true })); }, v);
const opened = () => page.evaluate(() => window.__opened.at(-1) || '');
const waText = (url) => decodeURIComponent(url.split('text=')[1] || '');
const R3 = {};

await step('opening card is an editable form: every field in place, nothing saved before "נכון", no visit = a yellow warning and continuing is allowed', async () => {
  const c = async () => [await count('customers'), await count('work_orders'), await count('appointments'), await count('work_agreements')].join();
  await sayMulti(OWNER_TEXT()); await waitCard(); const before = await c();
  await setVal('#f-name', 'אלדד גולן'); await setVal('#f-phone', '050-999-1111'); await setVal('#f-addr', 'הגפן 5, רעננה'); await setVal('#f-title', 'תקלה <b>בדוד</b>');
  await setVal('#f-i0-amt', '75'); await page.click('#f-vat'); await setVal('#o-date', ''); await setVal('#o-time', ''); // no visit: no date
  eq(await page.$eval('#o-warn', (n) => !n.hidden), true, 'warning shown with no visit'); has(await text('#o-warn'), 'לא נקבע מועד לביקור', 'warning text'); await shot('open-card-editable');
  eq(await c(), before, 'nothing saved by editing');
  await nav(() => page.click('#yes'));
  const d = JSON.parse(await page.evaluate(() => sessionStorage.getItem('ms.open')));
  eq(d.prefill.customer_name, 'אלדד גולן', 'name edited'); eq(d.prefill.title, 'תקלה <b>בדוד</b>', 'HTML stays text'); eq(d.prefill.items[0].amount, '75.00', 'amount edited'); eq(d.prefill.add_vat, false, 'VAT off'); eq(d.diagnosis, null, 'no diagnosis'); eq(d.work, null, 'no visit');
  eq(await c(), before, 'nothing saved by "נכון"');
  await page.click('#who99'); await page.waitForSelector('#new-fields:not([hidden])'); eq(await page.$eval('#c-phone', (n) => n.value), '050-999-1111', 'edited phone carried'); await page.click('#go1'); await page.waitForSelector('#go2');
  has(await text('#content'), 'לא נקבע מועד לביקור', 'warning on the last screen'); eq(await page.$eval('#wa', (n) => n.disabled), false, 'no diagnosis and an estimate: WhatsApp is on, the estimate goes with the opening message'); eq(await page.$('#send-est'), null, 'no estimate box without a diagnosis visit');
  const [, , a0] = before.split(','); await page.click('#wa'); await page.click('#go2'); await waitText('#h1', 'העבודה נפתחה');
  eq(await count('appointments'), Number(a0), 'continued without a visit'); has(await text('#content'), 'לא נקבע מועד לביקור', 'warning on the done screen');
  R3.customer = new URL(await page.$eval('a[href*="customer.html?"]', (n) => n.href)).searchParams.get('id'); R3.wo = new URL(await page.$eval('a[href*="job.html?"]', (n) => n.href)).searchParams.get('id');
});

await step('edge: a past date is refused on the card, no date is a warning not an error, a far future is refused', async () => {
  await say(DEMO); await waitCard();
  await setVal('#o-date', '2020-01-01'); await page.click('#yes'); has(await text('#o-date-err'), 'בעתיד', 'past'); eq(path(), '/pages/home.html', 'stayed');
  await setVal('#o-date', '2040-01-01'); await page.click('#yes'); has(await text('#o-date-err'), 'רחוק מדי', 'far');
  await setVal('#o-time', ''); await setVal('#o-date', ''); eq(await page.$eval('#o-warn', (n) => !n.hidden), true, 'no date: the warning'); await nav(() => page.click('#yes')); eq(path(), '/pages/open.html', 'continues with no date');
  await say('דנה כהן, נזילה בברז, הרצל 10, מאה שקל'); await waitCard(); eq(await page.$eval('#o-warn', (n) => !n.hidden), true, 'a sentence with no time: the warning on the card');
});

await step('a visit kind said with no time is preselected, date and time stay empty with the warning; the visit text box fills them, typing still works', async () => {
  await say('דנה כהן, נזילה בברז, הרצל 10, יש לקבוע פגישת אבחון'); await waitCard();
  eq(JSON.stringify(await cardVisit()), JSON.stringify({ kind: 'diagnosis', date: '', time: '' }), 'diagnosis kind, no time'); eq(await page.$eval('#o-warn', (n) => !n.hidden), true, 'the warning shows');
  await type('#o-say', 'מחר בעשר'); await page.keyboard.press('Enter'); await page.waitForFunction(() => document.querySelector('#o-time').value === '10:00');
  eq(JSON.stringify(await cardVisit()), JSON.stringify({ kind: 'diagnosis', date: tomorrowISO(), time: '10:00' }), 'the spoken-style text filled date and time'); eq(await page.$eval('#o-warn', (n) => !n.hidden), false, 'warning gone');
  await setVal('#o-time', '11:15'); eq((await cardVisit()).time, '11:15', 'typing in the time input still works');
  await type('#o-say', 'בלה בלה'); await page.keyboard.press('Enter'); await waitText('#alert', 'לא הבנתי'); eq((await cardVisit()).time, '11:15', 'garbage changes nothing');
});

await step('edge: two customers named Dana: both offered, none chosen for the professional; the smart-engine notice shows when the proposal says so', async () => {
  await say('דנה, נזילה בברז, אבוא לאבחן מחר בעשר'); await waitCard(); await nav(() => page.click('#yes'));
  eq(await page.$$eval('input[name=who]:checked', (n) => n.length), 0, 'no preselection'); if ((await page.$$eval('input[name=who]', (n) => n.length)) < 3) throw new Error('two Danas and "new" are expected');
  await go('/pages/home.html'); await page.waitForSelector('#mic'); await page.click('#typing'); await page.waitForSelector('#say'); await type('#say', DEMO);
  const data = { title: { value: 'נזילה', source: 'ai_extracted' }, description: { value: DEMO, source: 'original' }, address: { value: null, source: 'ai_extracted' }, customer_name: { value: 'דנה כהן', source: 'ai_extracted' }, customer_phone: { value: null, source: 'ai_extracted' },
    amounts_mentioned: [], diagnosis: null, work: null, items: [], add_vat: false, add_vat_source: 'ai_inference', customer_matches: [], question: null, ai_fallback: true };
  rules.re.push({ re: /^POST \/api\/v1\/ai\/propose-work-order$/, res: { status: 201, body: { id: '00000000-0000-4000-8000-000000000001', status: 'completed', result: { engine: 'mock', question: null, data } } } });
  await page.click('#say-go'); await waitCard(); has(await text('#ai-fallback'), 'הובן בכללים (הבינה המלאכותית לא זמינה)', 'notice');
});

await step('opening: a phone with a wrong digit count (9, 11) still opens the card, marked as an error; correcting it clears it and "נכון" proceeds', async () => {
  for (const bad of ['050123456', '05012345678']) {
    const sentence = `דנה לוי, ${bad}, הרצל 10. נזילה מתחת לכיור.`;
    await go('/pages/home.html'); await page.waitForSelector('#mic'); await page.click('#typing'); await page.waitForSelector('#say'); await type('#say', sentence);
    // the rules engine of this run reads no 11-digit number; the real AI keeps it as said, so that answer is canned
    if (bad.length === 11) {
      rules.re.push({ re: /^POST \/api\/v1\/ai\/propose-work-order$/, res: { status: 201, body: { id: '00000000-0000-4000-8000-000000000002', status: 'completed', result: { engine: 'ai', question: null, data: { title: { value: 'נזילה' }, description: { value: sentence }, address: { value: 'הרצל 10' }, customer_name: { value: 'דנה לוי' }, customer_phone: { value: bad }, amounts_mentioned: [], diagnosis: null, work: null, items: [], add_vat: false, add_vat_source: 'ai_inference', customer_matches: [], question: null } } } } });
      rules.re.push({ re: /^POST \/api\/v1\/ai\/tasks\/[0-9a-f-]+\/confirm$/, res: { status: 200, body: { prefill: {} } } }); // the canned task exists nowhere
    }
    await page.click('#say-go'); await waitCard();
    eq((await page.$eval('#f-phone', (n) => n.value)).replace(/\D/g, ''), bad, 'kept as said');
    eq(await page.$eval('#f-phone', (n) => n.getAttribute('aria-invalid')), 'true', 'marked');
    has(await text('#f-phone-err'), 'הטלפון לא נראה תקין', 'visible error');
    has(await page.$eval('#f-phone', (n) => n.getAttribute('aria-describedby')), 'f-phone-err', 'linked');
    await type('#f-phone', '0501234567');
    eq(await text('#f-phone-err'), '', 'cleared'); eq(await page.$eval('#f-phone', (n) => n.hasAttribute('aria-invalid')), false, 'unmarked');
    await nav(() => page.click('#yes')); eq(path(), '/pages/open.html', 'proceeds');
  }
});

await step('network loss while proposing: the message, the typed text stays, the second try works', async () => {
  await go('/pages/home.html'); await page.waitForSelector('#mic'); await page.click('#typing'); await page.waitForSelector('#say'); await type('#say', DEMO);
  rules.abortApi = true; await page.click('#say-go'); await waitText('#alert', 'אין חיבור לרשת'); has(await page.$eval('#say', (n) => n.value), 'דנה כהן', 'text kept'); rules.abortApi = false;
  await page.click('#say-go'); await waitCard();
});

await step('the board finds the open job with no visit; its card says there is no visit', async () => {
  await go(`/pages/customers.html?q=${encodeURIComponent('אלדד')}`); await waitText('#results', 'אלדד גולן');
  await go(`/pages/customer.html?id=${R3.customer}`); await page.waitForSelector('#set-visit'); has(await text('#content'), 'אין מועד לביקור', 'card'); await shot('card-no-visit');
});

await step('set a visit later: the sheet (kind, date, time), the WhatsApp option, then the portal link opens wa.me; a past time is refused', async () => {
  const a0 = await count('appointments');
  await page.click('#set-visit'); await page.waitForSelector('dialog[open] #sv-date');
  eq(await page.$eval('#sv-wa', (n) => n.disabled), true, 'disabled until there is a time'); has(await text('#sv-wa-why'), 'אין ביקור', 'reason');
  await setVal('#sv-date', '2020-01-01'); await setVal('#sv-time', '09:00'); await page.click('dialog button[type=submit]'); has(await text('#sv-date-err'), 'בעתיד', 'past refused'); await waitText('dialog .sheet-live-alert', 'בעתיד'); eq(await count('appointments'), Number(a0), 'nothing saved');
  await setVal('#sv-date', tomorrowISO()); await setVal('#sv-time', '15:00'); eq(await page.$eval('#sv-wa', (n) => n.checked && !n.disabled), true, 'on by default once there is a time'); await shot('visit-sheet');
  await page.click('dialog button[type=submit]'); await waitText('dialog', '✓'); eq(await count('appointments'), Number(a0) + 1, 'one visit');
  const url = await opened(); has(url, 'https://wa.me/972509991111?text=', 'wa.me to the customer'); has(waText(url), '/portal.html#', 'the portal link in the message'); R3.token = /#([A-Za-z0-9_-]{43})/.exec(waText(url))[1];
  await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('dialog')); await waitText('#content', 'ממתין לאישור הלקוח'); await shot('card-waiting');
  has(await text('#content'), 'שליחה ללקוח לאישור בוואטסאפ', 'send again while waiting');
});

await step('portal page: one request, two buttons ("מאשר/ת" / "לא מאשר/ת"); no question and no other time; 409, network loss; a "no" reaches the professional, who fixes and sends again', async () => {
  await goFresh('/pages/portal.html#' + R3.token); await page.waitForSelector('#ans-ok'); const t = await text('#content'); for (const w of ['ביקור אבחון', 'מחכה לאישור שלכם', 'ממתין לתשובתך', 'לא מאשר/ת', 'הצעת המחיר תישלח אחרי ביקור האבחון', tomorrowLocal('15:00').replace(' ', ' ').slice(0, 10)]) has(t, w, w); await shot('portal');
  eq(await text('#ans-ok'), 'מאשר/ת את המועד', 'the button says what is approved'); for (const w of ['מועד אחר', 'יש לי שאלה']) eq(t.includes(w), false, 'gone: ' + w);
  rules.re.push({ re: /^POST \/api\/v1\/portal\/answer$/, res: { status: 409, body: { error: { code: 'view_changed', message: 'x' } } } });
  await page.click('#ans-ok'); await waitText('#alert', 'עודכן בינתיים'); await page.waitForSelector('#ans-ok');
  rules.abortApi = true; await page.click('#ans-ok'); await waitText('#alert', 'אין חיבור לרשת'); rules.abortApi = false; await page.waitForSelector('#ans-ok');
  await page.click('#ans-no'); await waitText('#status', 'התשובה נשלחה'); await waitText('#content', 'לא אישרתם');
  eq(await page.$('#ans-ok, #ans-no'), null, 'answered: no answer buttons any more');
    eq((await apiGet(`/work-orders/${R3.wo}/appointments`)).items[0].status, 'declined', 'the database state');
  await go(`/pages/customer.html?id=${R3.customer}`); await waitText('#content', 'הלקוח לא אישר'); has(await page.$eval('#notice-wa', (a) => a.href), 'https://wa.me/972509991111', 'WhatsApp to the customer'); await shot('card-declined');
  await page.click('#fix-send'); await page.waitForSelector('dialog[open] #fx-date'); eq(await page.$eval('#fx-time', (n) => n.value), '15:00', 'filled with what was sent'); eq(await page.$('dialog #fx-save'), null, 'no estimate rows: none was sent'); await shot('fix-sheet');
  await page.click('#fx-send'); await waitText('dialog', '✓ נשמר ומחכה'); const w = waText(await opened()); has(w, 'ביקור אבחון', 'wa: the same visit again'); has(w, 'לאישור או דחייה', 'wa: asks'); await closeSheet();
  await waitText('#content', 'ממתין ללקוח'); eq(await page.$('.job-notice'), null, 'the notice is gone once it was sent again'); eq((await text('.stage-panel')).includes('הלקוח דחה'), false, 'the visit shown is the new one, not the refused one');
  const tok = (await apiPost(`/work-orders/${R3.wo}/portal-link`, {})).body.url.split('#')[1]; eq((await portalAsk(tok)).status, 200, 'and approved');
  await apiCall('PATCH', `/work-orders/${R3.wo}`, { description: 'להביא סולם' }); await go(`/pages/job.html?id=${R3.wo}`); await waitText('#content', 'להביא סולם');
  R3.token = tok;
});

await step('portal page: an earlier link shows the page as it is now; a removed link, an expired or a malformed one says so', async () => {
  const r = await apiPost(`/work-orders/${R3.wo}/portal-link`, {}); eq(r.status, 201, 'new link');
  await goFresh('/pages/portal.html#' + R3.token); await waitText('#content', 'ביקור אבחון');
  await ctl('expire', R3.wo); await goFresh('/pages/portal.html#' + R3.token); await waitText('#content', 'הקישור פג תוקף');
  await goFresh('/pages/portal.html#abc'); await waitText('#content', 'הקישור פג תוקף');
  await goFresh('/pages/portal.html'); await waitText('#content', 'הקישור פג תוקף');
  await shot('portal-expired');
});

await step('portal: the estimate (items, VAT, total, overrun) with approve bound to what was shown; no internal note; bill after approval', async () => {
  const ag = (await apiPost(`/work-orders/${R3.wo}/agreements`, { items: [{ kind: 'part', description: 'ברז', amount: '100.00' }, { kind: 'labor', description: 'עבודה', amount: '200.00' }], add_vat: true, is_estimate: true, overrun_cap: '100.00', terms: 'הערכת מחיר.' })).body;
  await apiPost(`/agreements/${ag.id}/submit`, { version: ag.version });
  await apiPost(`/work-orders/${R3.wo}/events`, { event_type: 'system', description: 'הערה פנימית סודית', source_type: 'original', visibility: 'internal' });
  const tok = (await apiPost(`/work-orders/${R3.wo}/portal-link`, {})).body.url.split('#')[1];
  await goFresh('/pages/portal.html#' + tok); await page.waitForSelector('.portal-ask');
  const t = await text('#content'); for (const w of ['הצעת מחיר', '₪100', '₪200', 'מע"מ 18', '₪354', 'ייתכן שינוי עד ₪100 בלי אישור נוסף']) has(t, w, w);
  if (t.includes('סודית')) throw new Error('internal note leaked'); eq(await page.$$eval('a[href^="tel:"]', (n) => n.length) > 0, true, 'phone link'); await shot('portal-estimate');
  { // approve and decline are one component; money never breaks; one press
    const r = await page.$$eval('#ans-ok,#ans-no', (b) => b.map((x) => { const c = getComputedStyle(x), q = x.getBoundingClientRect(); return [Math.round(q.width), c.backgroundColor, c.color, c.fontWeight, c.fontSize]; }));
    eq(JSON.stringify([r[0][0], r[0][3], r[0][4]]), JSON.stringify([r[1][0], r[1][3], r[1][4]]), 'approve and decline: one width, weight and size');
    eq(JSON.stringify([r[0][1], r[0][2]]), JSON.stringify([r[1][2], r[1][1]]), 'approve is filled, decline is the same colour outlined');
    has(await text('#link-expiry'), 'הקישור בתוקף עד', 'the link expiry is on the page');
    await page.setViewport({ width: 320, height: 640, deviceScaleFactor: 1 });
    eq(await page.$$eval('.rrow bdi', (n) => n.every((b) => b.getClientRects().length === 1)), true, '320px: no amount or date breaks across lines');
    eq(await page.$$eval('.portal-ask button', (n) => n.every((b) => b.scrollWidth <= b.clientWidth + 1)), true, '320px: no button text is cut'); await shot('portal-estimate-320'); await page.setViewport(PHONE);
  }
  await page.click('#ans-ok'); await waitText('#content', 'החשבון'); await waitText('#content', 'סה״כ לעבודה'); eq((await active()).tag, 'H1', 'after an answer the focus is on the heading (the pressed button is gone)');
  eq((await apiGet(`/work-orders/${R3.wo}/agreements`)).items[0].status, 'approved', 'the database state');
});

await step('home: general phrasing finds the customer; nobody found says so with a search box', async () => {
  await apiPost('/customers', { full_name: 'אמנון לחמי', phone: '050-444-5555', address: 'הגפן 5, רעננה' });
  for (const [phrase, who] of [['אמנון לחמי', 'אמנון לחמי'], ['מה עם אמנון?', 'אמנון'], ['הלקוח מהגפן 5', 'אמנון']]) { await say(phrase); await waitCard(); has(await text('.card.ai'), who, phrase); }
  await say('מה קורה אצל יוסף פלוני'); await page.waitForSelector('#nf-msg'); has(await text('#nf-msg'), 'לא מצאתי לקוח בשם יוסף פלוני', 'not found');
  await type('#nf-q', 'לחמי'); await nav(() => page.click('#nf-go')); eq(path(), '/pages/customers.html', 'search page'); await waitText('#results', 'אמנון לחמי');
});

await step('opening: a new customer with a shared phone is a warning, "ליצור בכל זאת" creates; sending the visit submits the estimate', async () => {
  const c0 = await count('customers');
  await say('אורי בן דוד, 050-123-4567, הגפן 5 רעננה, נזילה מתחת לכיור, אבוא מחר בעשר, מאה ועוד מע"מ'); await waitCard();
  await nav(() => page.click('#yes')); await page.click('#who99'); await page.waitForSelector('#new-fields:not([hidden])'); await page.click('#go1');
  await page.waitForSelector('#dup-new'); has(await text('#dup-warn'), 'כבר קיים לקוח', 'warning'); await page.click('#dup-new'); await page.waitForSelector('#go2');
  await page.click('#go2'); await waitText('#h1', 'העבודה נפתחה'); eq(await count('customers'), c0 + 1, 'created anyway');
  has(await text('#content'), 'הצעת המחיר נשלחה ללקוח', 'estimate submitted'); has(waText(await opened()), 'הצעת מחיר', 'wa text');
  const wo = new URL(await page.$eval('a.btn.primary', (n) => n.href)).searchParams.get('id'); eq((await apiGet(`/work-orders/${wo}/agreements`)).items[0].status, 'pending', 'pending for the customer');
});

await step('set a visit by voice: "קבע אבחון לאלדד ביום שלישי בעשר": a proposal, nothing saved before "נכון", then the card offers WhatsApp', async () => {
  await go(`/pages/customer.html?id=${R3.customer}`); await page.waitForSelector('#typing'); await page.click('#typing'); await page.waitForSelector('#say');
  const a0 = await count('appointments');
  await type('#say', 'קבע אבחון לאלדד'); await page.click('#say-go'); await waitText('label[for=say]', 'מתי לקבוע'); eq(await page.$$('.card.ai').then((n) => n.length), 0, 'a question, no card');
  await type('#say', 'קבע אבחון לאלדד ביום שלישי בעשר'); await page.click('#say-go'); await waitCard(); has(await text('.card.ai'), 'אלדד', 'customer'); has(await text('.card.ai'), 'ביקור אבחון', 'kind'); eq(await count('appointments'), a0, 'nothing saved before "נכון"');
  await nav(() => page.click('#yes')); eq(path(), '/pages/customer.html', 'back on the card'); eq(await count('appointments'), a0 + 1, 'one visit');
  await page.waitForSelector('#send-wa'); await page.click('#send-wa'); await page.waitForSelector('a.btn.block[href^="https://wa.me/"]'); has(await opened(), 'https://wa.me/972509991111', 'wa.me');
});

await step('home: today\'s visits are rows with a link to the customer card, tomorrow\'s are not; an empty day says so and shows the next visit', async () => {
  await go('/pages/home.html'); await page.waitForSelector('#today-date');
  const info = await page.evaluate(async () => {
    const ui = await import('/js/ui.js'); const t = ui.ilDate(), s = JSON.parse(sessionStorage['ms.session']);
    const r = await fetch('/api/v1/appointments?' + new URLSearchParams({ from: ui.dayStart(t.y, t.m, t.d), to: ui.dayStart(t.y, t.m, t.d + 31), limit: 100 }), { headers: { Authorization: 'Bearer ' + s.access_token } });
    const items = (await r.json()).items, tom = Date.parse(ui.dayStart(t.y, t.m, t.d + 1));
    return { today: items.filter((a) => Date.parse(a.starts_at) < tom).length, all: items.length, hrefs: [...document.querySelectorAll('.today-card ul.list li a.item')].map((a) => a.getAttribute('href')) };
  });
  eq(info.hrefs.length, info.today, 'one row per visit today'); if (info.all <= info.today) throw new Error('a visit tomorrow exists and must not be listed'); for (const h of info.hrefs) has(h, '/pages/customer.html?id=', 'link');
  if (info.today) { has(await text('.today-card ul.list li'), '·', 'time, customer, details'); await shot('home-visits'); }
  await page.evaluate(async () => { // cancel today's visits: an empty day
    const ui = await import('/js/ui.js'); const t = ui.ilDate(), s = JSON.parse(sessionStorage['ms.session']), h = { Authorization: 'Bearer ' + s.access_token, 'Content-Type': 'application/json' };
    const items = (await (await fetch('/api/v1/appointments?' + new URLSearchParams({ from: ui.dayStart(t.y, t.m, t.d), to: ui.dayStart(t.y, t.m, t.d + 1) }), { headers: h })).json()).items;
    for (const a of items) await fetch(`/api/v1/appointments/${a.id}/cancel`, { method: 'POST', headers: h, body: JSON.stringify({ version: a.version }) });
  });
  await go('/pages/home.html'); await page.waitForSelector('#today-empty'); has(await text('#today-empty'), 'אין ביקורים היום', 'empty day'); has(await text('#today-next'), 'הביקור הבא', 'the next visit'); await shot('home-empty-day');
});

await step('menu: a button in the top band (opposite the logo) opens the list of pages; aria-expanded, focus into the list, Escape closes and returns focus, the current page is marked', async () => {
  await go('/pages/home.html'); await page.waitForSelector('#menu-btn');
  const r = await page.$eval('#menu-btn', (n) => { const b = n.getBoundingClientRect(); return { left: b.left, top: b.top }; }); eq(r.left < 24 && r.top < 24, true, 'the button sits at the top left of the band, opposite the logo');
  eq(await page.$eval('#menu-btn', (n) => n.getAttribute('aria-expanded')), 'false', 'closed'); eq(await page.$eval('#menu', (n) => n.hidden), true, 'list hidden');
  await page.keyboard.press('Tab'); await page.keyboard.press('Tab'); await page.keyboard.press('Tab'); eq((await active()).id, 'menu-btn', 'reachable by keyboard (skip link, logo, menu)'); await page.keyboard.press('Enter');
  eq(await page.$eval('#menu-btn', (n) => n.getAttribute('aria-expanded')), 'true', 'open'); eq(await page.$eval('#menu', (n) => document.activeElement.closest('#menu') === n), true, 'focus moved into the list');
  eq(await page.$$eval('#menu a', (n) => n.map((a) => a.textContent).join()), 'בית,לקוחות,השבוע שלי,פרופיל', 'the pages'); eq(await page.$eval('#menu a[aria-current=page]', (n) => n.textContent), 'בית', 'the current page');
  await page.keyboard.press('Escape'); eq(await page.$eval('#menu-btn', (n) => n.getAttribute('aria-expanded')), 'false', 'Escape closes'); eq((await active()).id, 'menu-btn', 'focus back on the button');
  await page.click('#menu-btn'); await nav(() => page.click('#menu a[href$="customers.html"]')); eq(path(), '/pages/customers.html', 'a page opens from the menu');
});

// ---------- MVP finish: the job's next steps ----------
const R4 = {};
// the profile is replaced as a whole, as the settings form does: send everything back, only the choice changes
const setNotify = async (v) => { const p = await apiGet('/profile'); const keys = ['full_name', 'phone', 'business_name', 'vat_mode', 'diagnosis_enabled', 'a11y_contact_name', 'a11y_contact_phone', 'a11y_contact_email', 'website', 'owner_email']; return apiCall('PUT', '/profile', { ...Object.fromEntries(keys.filter((k) => p[k] != null).map((k) => [k, p[k]])), notifications: v }); };
const urlAlone = (t) => { const L = t.split('\n'); eq(/^https:\/\/\S+$/.test(L.at(-1)), true, 'the link alone on the last line'); eq(/:$/.test(L.at(-2)), true, 'a label line right before it'); eq(t.split('/portal.html#').length, 2, 'one link'); };
const tokOf = async () => /#([A-Za-z0-9_-]{43})/.exec(waText(await opened()))[1];
const clickNext = async (sel) => { await page.waitForSelector(sel); await page.click(sel); };
await step('job next steps: notes (internal / shown), reschedule, estimate, additions inside and above the overrun, finish, all on the portal', async () => {
  R4.customer = (await apiPost('/customers', { full_name: 'גיל בדוי', phone: '050-777-0000', address: 'הדקל 3, חיפה' })).body;
  R4.wo = (await apiPost('/work-orders', { customer_id: R4.customer.id, title: 'תקלה בדוד' })).body.id; await apiCall('PATCH', `/work-orders/${R4.wo}`, { status: 'open' });
  await ctl('past', R4.wo); await go(`/pages/job.html?id=${R4.wo}`); await page.waitForSelector('[id^=n-save-]');
  // 1. a note: empty is refused; by the mic it is internal by default
  await page.click('[id^=n-save-]'); has(await text('[id^=n-][id$=-err]'), 'יש לכתוב', 'empty note refused'); eq(await count('work_events') > 0, true, 'events exist');
  await page.evaluate(() => { window.__say = 'הדוד <b>דלף</b> מהברז'; }); await page.click('.mic-btn[aria-label*="מה היה בביקור"]');
  await page.waitForFunction(() => document.querySelector('textarea[id^="n-"]').value.includes('הדוד')); await page.$eval('[id^=n-save-]', (b) => b.click()); // a DOM click: the error line above may vanish mid-click and move the button
  await waitText('#content', 'מה היה בביקור (פנימי): הדוד <b>דלף</b> מהברז'); has(await text('#content'), 'מה היה בביקור (פנימי): הדוד <b>דלף</b> מהברז', 'internal note, HTML as text');
  eq(await page.$$eval('#content b', (n) => n.length), 0, 'no injected elements');
  // a second visit, a note shown to the customer
  await ctl('past', R4.wo); await go(`/pages/job.html?id=${R4.wo}`); await page.waitForSelector('[id^=n-save-]');
  await type('textarea[id^="n-"]', 'החלפתי אטם'); await page.click('input[id^=nv-]'); await page.click('[id^=n-save-]'); await waitText('#content', 'מה היה בביקור: החלפתי אטם');
  for (const w of ['שליחת הצעת מחיר', 'תוספת', 'סיום', 'התחלת העבודה']) has(await text('#content'), w, 'next step ' + w);
  // 2. reschedule an upcoming visit
  const when = new Date(Date.now() + 5 * 864e5).toISOString().slice(0, 17) + '00Z'; const ap = (await apiPost(`/work-orders/${R4.wo}/appointments`, { kind: 'work', starts_at: when })).body;
  await go(`/pages/job.html?id=${R4.wo}`); await page.waitForSelector('[id^=move-]'); await page.click('[id^=move-]'); await page.waitForSelector('dialog[open] #rs-date');
  await setVal('#rs-date', '2020-01-01'); await setVal('#rs-time', '09:00'); await page.click('#rs-save'); has(await text('#rs-date-err'), 'בעתיד', 'past refused'); await waitText('dialog .sheet-live-alert', 'בעתיד'); // the sheet's alert line appears 30 ms later and moves the button: wait for it before the next click
  await setVal('#rs-date', tomorrowISO()); await setVal('#rs-time', '11:00'); await page.click('#rs-save'); await waitText('dialog', '✓ המועד שונה');
  const moved = (await apiGet(`/work-orders/${R4.wo}/appointments`)).items.find((a) => a.id === ap.id); eq(moved.version > ap.version, true, 'rescheduled'); has(waText(await opened()), 'שינינו את מועד', 'wa text, new time'); await closeSheet();
  // 3. the estimate: offline first, then through the AI route (mock), edited card, saved and offered
  await clickNext('#next-estimate'); await page.waitForSelector('#es-say'); await page.click('#es-calc'); has(await text('#es-say-err'), 'יש לכתוב', 'empty refused');
  await type('#es-say', 'אבחנתי. הסיפון סדוק. חלק מאה, עבודה מאתיים, ואם תהיה חריגה קטנה עד מאה. עכשיו');
  rules.abortApi = true; await page.click('#es-calc'); await waitText('#alert', 'אין חיבור לרשת'); rules.abortApi = false;
  await page.click('#es-calc'); await page.waitForSelector('#es-save'); eq(await page.$$eval('#content .item-edit', (n) => n.length), 2, 'two items'); eq(await page.$eval('#es-cap', (n) => n.value), '100.00', 'overrun'); eq(await page.$eval('#es-vat', (n) => n.checked), true, 'VAT from the profile');
  await page.click('#es-save'); await page.waitForFunction(() => window.__opened.length > 0 && !document.querySelector('#es-save')); has(await opened(), 'https://wa.me/972507770000?text=', 'wa to the customer'); has(waText(await opened()), 'שלום גיל בדוי', 'wrapped'); R4.tok = await tokOf();
  // the customer: the estimate, the overrun, the shown note only, the accessibility contact
  await goFresh('/pages/portal.html#' + R4.tok); await page.waitForSelector('#ans-ok'); has(await text('#content'), 'ייתכן שינוי עד ₪100', 'overrun'); has(await text('#content'), 'החלפתי אטם', 'shown note'); eq((await text('#content')).includes('דלף'), false, 'internal note hidden');
  has(await text('#a11y-h'), 'נגישות', 'a11y card'); has(await text('.portal-a11y'), 'a11y@example.test', 'contact from the profile');
  await page.click('#ans-ok'); await waitText('#status', 'התשובה נשלחה');
  // 4. an addition inside the overrun: applied, shown as an update; one above: waits for the customer
  await go(`/pages/job.html?id=${R4.wo}`); await clickNext('#next-change'); await page.waitForSelector('dialog[open] #ch-say'); await type('#ch-say', 'הצינור היה סדוק, עוד חמישים'); await page.click('#ch-calc'); await page.waitForSelector('#ch-save');
  has(await text('#ch-where'), 'בתוך החריגה', 'inside'); await page.click('#ch-save'); await waitText('dialog', '✓ התוספת נוספה'); await closeSheet();
  await clickNext('#next-change'); await page.waitForSelector('dialog[open] #ch-say'); await type('#ch-say', 'צריך גם ברז, מאה חמישים'); await page.click('#ch-calc'); await page.waitForSelector('#ch-save');
  has(await text('#ch-where'), 'מעל החריגה', 'above'); await page.click('#ch-save'); await waitText('dialog', 'ממתין לתשובה של גיל בדוי'); R4.tok = await tokOf(); await closeSheet(); await waitText('#waiting', 'ממתין לתשובה של גיל בדוי');
  // 5. finishing is refused while the customer is asked, then works after the answer; the summary and the bill reach the portal
  await clickNext('#next-finish'); await page.waitForSelector('dialog[open] #fi-say'); await type('#fi-say', 'סיימתי. החלפתי סיפון וצינור, בדקתי, אין נזילה'); await page.click('#fi-calc'); await page.waitForSelector('#fi-save');
  eq(await page.$eval('#fi-sum', (n) => n.value), 'החלפתי סיפון וצינור\nבדקתי, אין נזילה', 'two lines'); await page.click('#fi-save'); await waitText('dialog .sheet-live-alert', 'בקשות הממתינות'); await closeSheet();
  await goFresh('/pages/portal.html#' + R4.tok); await page.waitForSelector('#ans-ok'); has(await text('.portal-updates'), '₪59', 'the inside-overrun addition as an update'); await page.click('#ans-ok'); await waitText('#status', 'התשובה נשלחה');
  await go(`/pages/job.html?id=${R4.wo}`); await clickNext('#next-finish'); await page.waitForSelector('dialog[open] #fi-say'); await type('#fi-say', 'סיימתי. החלפתי סיפון וצינור, בדקתי, אין נזילה'); await page.click('#fi-calc'); await page.waitForSelector('#fi-save');
  await page.click('#fi-save'); await waitText('dialog', '✓ העבודה הושלמה'); has(await text('dialog'), '₪590', 'the final bill'); R4.tok = await tokOf(); await closeSheet();
  await waitText('#content', 'הושלמה'); eq(await page.$('#next-finish'), null, 'no next steps once done'); has(await text('#content'), 'סיכום העבודה', 'summary part');
  await goFresh('/pages/portal.html#' + R4.tok); await page.waitForSelector('.portal-bill'); has(await text('.portal-bill'), '₪590', 'bill total'); has(await text('.portal-bill'), 'בדקתי, אין נזילה', 'summary on the portal');
});

await step('portal: an update waiting for "ראיתי" is not "all up to date"; dark focus ring on the white business card; WhatsApp links say "new window"; details keep the control border', async () => {
  const view = { work_order: { title: 'נזילה', address: 'הגפן 5' }, customer: { full_name: 'דנה' }, expires_at: '2027-01-01T00:00:00Z', agreed_total: '0.00', professional: { business_name: 'עסק בדוי', full_name: 'דני', phone: '050-1112222' },
    appointments: [], agreements: [], permissions: [], changes: [], events: [], attachments: [], overrun: null, feedback: null, can_feedback: false,
    request: null, updates: [{ id: '00000000-0000-4000-8000-0000000000a1', description: 'ברז', amount: '59.00', created_at: '2026-12-13T08:00:00Z', seen: false, question: null }],
    bill: { lines: [], changes: [], vat: null, vat_total: '0.00', vat_by_rate: [], pending_total: '0.00', total: '0.00', grand_total: '0.00', visit_fee: null, summary_text: null, partial: false } };
  rules.re.push({ re: /^GET \/api\/v1\/portal$/, res: { status: 200, body: view } });
  await goFresh('/pages/portal.html#' + 'A'.repeat(43)); await page.waitForSelector('[id^=seen-]');
  eq(await text('#h1'), 'עדכון קטן בעבודה שלך', 'an unseen update: not "all up to date"');
  await page.focus('.portal-hero a'); await page.keyboard.press('ArrowDown'); eq(await page.$eval('.portal-hero a', (a) => getComputedStyle(a).outlineColor), 'rgb(22, 33, 43)', 'the focus ring on the white business card is dark');
  await go(`/pages/customer.html?id=${R3.customer}`); await page.waitForSelector('#prev-stages');
  eq(await page.$eval('#prev-stages', (d) => getComputedStyle(d).boxShadow !== 'none'), true, 'a disclosure keeps a visible edge (the soft elevation, design pass 18.12)');
  if (await page.$('#chat')) has(await text('#chat'), 'נפתח בחלון חדש', 'the WhatsApp link says it opens a new window');
});

// ---------- flow focus: the stage line, "חדש מהלקוחות", the feedback, and the whole path as one customer ----------
const F = {};
const stageOn = async (customer) => { await go(`/pages/customer.html?id=${customer}`); await page.waitForSelector('ol.stages'); return page.$eval('ol.stages [aria-current=step]', (n) => n.textContent.trim()); };

await step('card: the stage line (an ordered list, aria-current, a check on done stages) follows the job: פנייה, אבחון, הצעה, עבודה, סיום (5 with diagnosis visits)', async () => {
  F.customer = (await apiPost('/customers', { full_name: 'רותם בדוי', phone: '050-888-0000', address: 'התמר 5, חיפה' })).body;
  F.wo = (await apiPost('/work-orders', { customer_id: F.customer.id, title: 'נזילה בכיור' })).body.id; await apiCall('PATCH', `/work-orders/${F.wo}`, { status: 'open' });
  has(await stageOn(F.customer.id), 'פנייה', 'stage 0'); await shot('card-stage-0');
  eq(await page.$$eval('ol.stages li', (n) => n.length), 5, 'five stages (diagnosis visits are on by default)'); eq(await page.$$eval('ol.stages [aria-current=step]', (n) => n.length), 1, 'one current');
  eq(await page.$eval('ol.stages', (n) => n.tagName), 'OL', 'an ordered list'); has(await text('ol.stages'), '(השלב הנוכחי)', 'text, not only colour'); eq(await page.$('#prev-stages'), null, 'no earlier stages on the first one'); has(await text('#full-file'), 'לתיק העבודה המלא', 'the file button');
  eq(await page.$$eval('#content details[open]', (n) => n.length), 0, 'earlier stages are closed');
  const ap = (await apiPost(`/work-orders/${F.wo}/appointments`, { kind: 'diagnosis', starts_at: new Date(Date.now() + 2 * 864e5).toISOString().slice(0, 17) + '00Z' })).body;
  has(await stageOn(F.customer.id), 'אבחון', 'stage 1'); eq(await page.$$eval('ol.stages li.done', (n) => n.length), 1, 'one done'); has(await text('ol.stages li.done'), '✓', 'check mark'); has(await text('#content'), 'ממתין לאישור הלקוח', 'visit status'); await shot('card-stage-1');
  const ag = (await apiPost(`/work-orders/${F.wo}/agreements`, { items: [{ kind: 'labor', description: 'עבודה', amount: '200.00' }], add_vat: true, is_estimate: true, terms: 'הצעת מחיר' })).body;
  await apiPost(`/agreements/${ag.id}/submit`, { version: ag.version });
  has(await stageOn(F.customer.id), 'הצעה', 'estimate sent: stage 2'); has(await text('#content'), 'ממתינה לתשובה', 'estimate waiting'); await page.waitForSelector('#resend-estimate');
  const tok = await linkOf(F.wo); const v = await portalGet(tok);
  eq((await portalAsk(tok, 'approved')).status, 200, 'customer approves');
  has(await stageOn(F.customer.id), 'עבודה', 'approved estimate: stage 3'); eq(await page.$$eval('ol.stages li.done', (n) => n.length), 3, 'three done'); has(await text('#content'), 'הלקוח אישר', 'approved shown'); await shot('card-stage-2');
  await page.waitForSelector('#start-work'); await page.click('#start-work'); await page.waitForSelector('dialog[open] #st-go'); await page.click('#st-go'); await waitText('dialog', '✓ העבודה בביצוע'); has(waText(await opened()), 'התחלנו את העבודה', 'wa text'); await closeSheet();
  await page.waitForSelector('#next-finish'); eq((await apiGet(`/work-orders/${F.wo}`)).status, 'in_progress', 'in progress'); eq(await page.$('#start-work'), null, 'no start button once started');
  void ap;
  await apiPost(`/work-orders/${F.wo}/complete`); has(await stageOn(F.customer.id), 'סיום', 'completed: stage 4'); eq(await page.$$eval('ol.stages li.done', (n) => n.length), 4, 'four done'); await page.waitForSelector('#resend-summary'); await shot('card-stage-3');
});

await step('feedback: refused before completion, empty and too long refused, HTML kept as text, once only, an expired link refused; the professional sees it on the card and in the job file', async () => {
  const other = (await apiPost('/customers', { full_name: 'שחר בדוי', phone: '050-444-0000', address: 'הגפן 1, חיפה' })).body; const early = (await apiPost('/work-orders', { customer_id: other.id, title: 'עבודה שלא הסתיימה' })).body.id; await apiCall('PATCH', `/work-orders/${early}`, { status: 'open' });
  const t0 = await linkOf(early); const r0 = await portalAnswer(t0, '/portal/feedback', { text: 'מוקדם' }); eq(r0.status, 409, 'before completion'); eq(r0.body.error.code, 'not_completed', 'code');
  const tok = await linkOf(F.wo); F.tok = tok;
  await goFresh('/pages/portal.html#' + tok); await page.waitForSelector('#fb-text'); has(await text('.portal-feedback'), 'איך היה השירות?', 'title');
  await page.click('#fb-send'); has(await text('#fb-text-err'), 'יש לכתוב', 'empty refused');
  eq((await portalAnswer(tok, '/portal/feedback', { text: 'x'.repeat(1001) })).status, 422, 'too long (server)'); eq(await page.$eval('#fb-text', (n) => n.maxLength), 1000, 'maxlength on the box');
  await type('#fb-text', 'שירות מצוין <b>תודה</b> & "רבה"'); await page.click('#fb-send'); await waitText('#status', 'המשוב נשלח'); await waitText('.portal-feedback', 'שירות מצוין <b>תודה</b>');
  eq(await page.$$eval('.portal-feedback b', (n) => n.length), 0, 'no injected element'); eq(await page.$('#fb-text'), null, 'no second box');
  const again = await portalAnswer(tok, '/portal/feedback', { text: 'שוב' }); eq(again.status, 409, 'twice'); eq(again.body.error.code, 'already_sent', 'code');
  const ev = (await apiGet(`/work-orders/${F.wo}/events`)).items.filter((e) => e.source_reference === 'feedback'); eq(ev.length, 1, 'one event'); eq(ev[0].created_by, null, 'written by the customer, not the professional');
  await go(`/pages/customer.html?id=${F.customer.id}`); await waitText('#content', 'משוב הלקוח'); has(await text('#fb-h + *') + await text('#content'), 'שירות מצוין <b>תודה</b>', 'on the card'); eq(await page.$$eval('#content b', (n) => n.length), 0, 'card: HTML is text');
  await go(`/pages/job.html?id=${F.wo}`); await waitText('#content', 'משוב הלקוח'); has(await text('#content'), 'שירות מצוין <b>תודה</b>', 'in the job file');
  await ctl('expire', F.wo); const gone = await portalAnswer(tok, '/portal/feedback', { text: 'אחרי פקיעה' }); eq(gone.status, 404, 'expired link'); await goFresh('/pages/portal.html#' + tok); await waitText('#content', 'הקישור פג תוקף');
});

await step('home "חדש מהלקוחות": a portal answer appears (with the customer\'s name and a link), a minute-poll announces a new one, "סימון הכול כנקרא" clears it on the server', async () => {
  await go('/pages/home.html'); await page.waitForSelector('#today-date'); await page.waitForSelector('.news:not([hidden])', { timeout: 8000 * SLOW }).catch(() => null);
  const w2 = (await apiPost('/work-orders', { customer_id: F.customer.id, title: 'בדיקה נוספת' })).body.id; await apiCall('PATCH', `/work-orders/${w2}`, { status: 'open' });
  await go('/pages/home.html'); await page.waitForSelector('#today-date'); await new Promise((r) => setTimeout(r, 1500)); if (await page.$('.news:not([hidden])')) { await page.click('#news-seen'); await waitText('#status', 'סומן כנקרא'); } else await apiCall('POST', '/customer-news/seen', { up_to: new Date().toISOString() }); const left = (await apiGet('/customer-news')).items; eq(left.every((i) => i.needs_action && !i.handled), true, 'only what still waits for the professional is left (a customer\'s earlier request for another time)'); eq(await page.$eval('.news', (n) => n.hidden), left.length === 0, 'cleared');
  await page.reload({ waitUntil: 'networkidle0' }); await page.waitForSelector('#today-date'); eq(await page.$eval('.news', (n) => n.hidden), left.length === 0, 'the same after a reload (the mark is on the profile)');
  // a new decision while the page is open: the next poll shows it and announces it
  const ag = (await apiPost(`/work-orders/${w2}/agreements`, { items: [{ kind: 'part', description: 'ברז', amount: '90.00' }], add_vat: false, is_estimate: true, terms: 'הצעת מחיר' })).body; await apiPost(`/agreements/${ag.id}/submit`, { version: ag.version });
  const tok = await linkOf(w2); const v = await portalGet(tok);
  eq((await portalAsk(tok, 'rejected')).status, 200, 'declined');
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  // said once: a "no" waits for him with its card under "מחכה לכם" (or, past the three shown there, as news), never both
  await page.waitForFunction(() => ['.mine-card', '.news'].filter((q) => { const n = document.querySelector(q); return n && !n.hidden && n.textContent.includes('רותם בדוי'); }).length === 1, { timeout: 8000 * SLOW });
  await page.waitForFunction(() => [...document.querySelectorAll('[role=status]')].some((n) => n.textContent.includes('רותם בדוי')), { timeout: 8000 * SLOW }); // announced in a live region
  await shot('home-news');
  // owner notes 18.12: opening or "mark all" does not clear an item that still needs him; a new estimate handles it
  const waiting = (await apiGet('/customer-news')).items.find((i) => i.work_order_id === w2); eq(waiting.needs_action, true, 'declined needs the professional');
  eq((await apiCall('POST', `/customer-news/${waiting.id}/seen`)).status, 200, 'opened');
  // N5: a message the customer wrote is shown even when the job waits under "מחכה לכם", and "mark all" reads only what was shown
  const item = (id, message, text) => ({ id, created_at: new Date().toISOString(), text, work_order_id: w2, customer_id: F.customer.id, customer_name: 'רותם בדוי', kind: 'answer', needs_action: false, handled: false, message });
  rules.re.push({ re: /^GET \/api\/v1\/customer-news$/, res: { status: 200, body: { items: [item('11111111-1111-4111-8111-111111111111', false, 'הלקוח אישר את המועד'), item('22222222-2222-4222-8222-222222222222', true, 'אפשר להקדים?')] } } });
  rules.re.push({ re: /^POST \/api\/v1\/customer-news\/2{8}-[0-9a-f-]+\/seen$/, res: { status: 200, body: { seen: true } } });
  await go('/pages/home.html'); await waitText('.news', 'אפשר להקדים?'); await waitText('.mine-card', 'רותם בדוי');
  await page.waitForFunction(() => !document.querySelector('.news').textContent.includes('אישר את המועד'), { timeout: 8000 * SLOW });
  const before = rules.re.length; await page.click('#news-seen'); await waitText('#status', 'סומן כנקרא'); eq(rules.re.length, before - 1, 'the shown message was marked by itself');
  const ag2 = (await apiPost(`/work-orders/${w2}/agreements`, { items: [{ kind: 'part', description: 'ברז', amount: '80.00' }], add_vat: false, is_estimate: true, terms: 'הצעת מחיר חדשה' })).body; await apiPost(`/agreements/${ag2.id}/submit`, { version: ag2.version });
  const mine = async () => (await apiGet('/customer-news')).items.filter((i) => i.work_order_id === w2);
  eq((await mine()).length, 0, 'opened before and now handled: it has left home (the "טופל" mark for an item not yet opened is covered by the backend tests)');
  await go('/pages/profile.html'); await page.waitForSelector('#form:not([hidden])'); eq(await page.$eval('#notif_no', (n) => n.checked), true, 'the saved choice'); eq(await page.$$eval('#push-h', (n) => n.length), 0, 'with "no" nothing about this device is shown');
});

await step('settings, "yes": a permission question that never answers says what to do and unlocks once allowed; blocked gives the instructions; home never shows any of it', async () => {
  // localStorage.__perm is this browser's notification permission; the question itself never answers (Chrome's quiet prompt)
  const { identifier } = await page.evaluateOnNewDocument(() => { if (!('Notification' in window)) return; Object.defineProperty(Notification, 'permission', { configurable: true, get: () => localStorage.getItem('__perm') || 'default' }); Notification.requestPermission = () => new Promise(() => {}); });
  try {
    eq((await setNotify(true)).status, 200, 'chosen yes');
    await go('/pages/profile.html'); await page.waitForSelector('#push-enable:not([hidden])');
    await page.click('#push-enable'); has(await text('#push-note'), 'מחכים לאישור בדפדפן', 'at once'); await waitText('#status', 'מחכים לאישור בדפדפן');
    await page.evaluate(() => { localStorage.setItem('__perm', 'granted'); document.dispatchEvent(new Event('visibilitychange')); }); // allowed through the site settings
    await waitText('#push-note', 'פעיל.'); eq(await page.$eval('#push-enable', (n) => n.hidden), true, 'nothing left to press');
    await page.evaluate(() => { localStorage.setItem('__perm', 'denied'); }); await go('/pages/profile.html'); await waitText('#push-note', 'הדפדפן חסם התראות');
    for (const x of ['הרשאות', 'מרעננים', 'בהגדרות הטלפון']) has(await text('#push-note'), x, 'instructions');
    await page.evaluate(() => { localStorage.setItem('__perm', 'default'); }); await go('/pages/home.html'); await page.waitForSelector('.today-card');
    eq(await page.$$eval('#push-h, #push-enable, #notify-ask, [role=switch]', (n) => n.length), 0, 'only settings talks about notifications');
  } finally { await setNotify(false); await page.removeScriptToEvaluateOnNewDocument(identifier); await page.evaluate(() => { localStorage.removeItem('__perm'); }); }
});

await step('settings asks the browser inside the save press and subscribes only on "yes"; after a send to a customer nothing ever asks', async () => {
  const { identifier } = await page.evaluateOnNewDocument(() => { if (!('Notification' in window)) return; Object.defineProperty(Notification, 'permission', { configurable: true, get: () => localStorage.getItem('__perm') || 'default' });
    Notification.requestPermission = async () => { window.__asked = (window.__asked || 0) + 1; localStorage.setItem('__perm', 'granted'); return 'granted'; };
    const sub = { toJSON: () => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/e2e-abcdefghij', keys: { p256dh: 'p', auth: 'a' } }) };
    navigator.serviceWorker.register = async () => {}; Object.defineProperty(navigator.serviceWorker, 'ready', { configurable: true, get: () => Promise.resolve({ pushManager: { getSubscription: async () => null, subscribe: async () => sub } }) }); });
  try {
    rules.once.set('GET /api/v1/push/config', { status: 200, body: { enabled: true, public_key: 'BAAA' } });
    rules.once.set('POST /api/v1/push/subscriptions', { status: 201, body: {} });
    await go('/pages/profile.html'); await page.waitForSelector('#form:not([hidden])');
    await page.click('label[for=notif_yes]'); eq(await page.evaluate(() => window.__asked || 0), 0, 'nothing asked before saving');
    await page.click('#submit'); await waitText('#push-note', 'פעיל.'); eq(await page.evaluate(() => window.__asked), 1, 'asked once');
    eq(rules.once.has('POST /api/v1/push/subscriptions'), false, 'subscribed'); eq((await apiGet('/profile')).notifications, true, 'saved');
    await page.click('label[for=notif_no]'); await page.click('#submit'); await waitText('#status', 'הפרטים נשמרו');
    await page.waitForFunction(() => !document.querySelector('#push-h')); eq((await apiGet('/profile')).notifications, false, 'changed in settings');
    await page.evaluate(() => localStorage.setItem('__perm', 'default'));
    const c = (await apiPost('/customers', { full_name: 'התראה ' + Math.random().toString(36).slice(2, 7), phone: '0509992222', address: 'הרצל 1' })).body;
    const w = (await apiPost('/work-orders', { customer_id: c.id, title: 'ברז' })).body; await apiCall('PATCH', `/work-orders/${w.id}`, { status: 'open' });
    await go(`/pages/customer.html?id=${c.id}`); await page.waitForSelector('#set-visit'); await page.click('#set-visit'); await page.waitForSelector('dialog[open] #sv-date');
    await setVal('#sv-date', new Date(Date.now() + 20 * 864e5).toISOString().slice(0, 10)); await setVal('#sv-time', '12:00'); await page.click('#sv-go'); await page.waitForSelector('dialog a[href^="https://wa.me/"]');
    await page.waitForFunction(() => document.querySelector('dialog .sheet-live-status').textContent);
    eq(await page.$$eval('#notify-ask, [role=switch]', (n) => n.length), 0, 'no question after a send'); eq(await page.evaluate(() => window.__asked || 0), 0, 'the browser was not asked');
  } finally { rules.once.delete('GET /api/v1/push/config'); rules.once.delete('POST /api/v1/push/subscriptions'); await page.removeScriptToEvaluateOnNewDocument(identifier); await page.evaluate(() => { localStorage.removeItem('__perm'); }); }
});

await step('owner notes 18.12: the "why" sheet is inside the screen at 320, 200% zoom and a phone, and Esc closes it; reschedule opens with the requested time and one tap accepts it', async () => {
  await clearNews();
  for (const [w, h, f] of [[320, 640, 2], [640, 800, 2], [375, 700, 1]]) {
    await page.setViewport({ width: w, height: h, deviceScaleFactor: f }); await go('/pages/profile.html'); await page.waitForSelector('#why'); await page.click('#why'); await sleep(250);
    const r = await page.$eval('dialog[open]', (d) => { const b = d.getBoundingClientRect(); return { top: b.top, bottom: b.bottom, left: b.left, right: b.right, vh: innerHeight, vw: innerWidth }; });
    if (r.top < 0 || r.bottom > r.vh || r.left < 0 || r.right > r.vw) throw new Error(`sheet outside the screen at ${w}: ${JSON.stringify(r)}`);
    await page.keyboard.press('Escape'); await sleep(150); eq(await page.$('dialog[open]'), null, 'Esc closes it');
  }
  // owner notes 18.12: "שינוי מועד" opens with the time the customer asked for; one tap accepts it
  const at = (d) => new Date(Date.now() + d * 864e5).toISOString().slice(0, 17) + '00Z';
  const w3 = (await apiPost('/work-orders', { customer_id: F.customer.id, title: 'בדיקת מועד' })).body.id; await apiCall('PATCH', `/work-orders/${w3}`, { status: 'open' });
  const ap3 = (await apiPost(`/work-orders/${w3}/appointments`, { kind: 'work', starts_at: at(5) })).body; 
  const asked = at(8); // once: a second reading of the clock can fall in the next minute
  await ctl('asked', `${ap3.id}|${asked}`); // a request made before this version: the portal takes no new ones, the old one still shows
  await go(`/pages/job.html?id=${w3}`); await page.waitForSelector(`#move-${ap3.id}`); await page.click(`#move-${ap3.id}`); await page.waitForSelector('#rs-asked-when');
  has(await text('#ask-h'), 'ביקש מועד אחר', 'the request is the first thing'); has(await text('#rs-asked'), 'בבוקר בבקשה', 'the customer\'s note'); has(await text('#rs-asked-when'), String(new Date(asked).getFullYear()), 'the date is shown');
  eq(await page.$eval('#rs-edit', (n) => n.hidden), true, 'editing is hidden until "להציע מועד אחר"');
  await page.click('#rs-other'); eq(await page.$eval('#rs-edit', (n) => n.hidden), false, 'the edit controls appear'); await page.keyboard.press('Escape'); await sleep(200);
  await page.click(`#move-${ap3.id}`); await page.waitForSelector('#rs-accept'); await page.click('#rs-accept'); await waitText('dialog', 'המועד שונה');
  const moved = (await apiGet(`/work-orders/${w3}/appointments`)).items[0]; eq(new Date(moved.starts_at).toISOString().slice(0, 16), asked.slice(0, 16), 'one tap moved it to the time the customer asked for');
  await page.setViewport(PHONE);
});

await step('the whole path as one customer: new from free text, diagnosis visit by WhatsApp, customer approves, professional sees it, estimate, approval, work visit, start, addition, reschedule, completion and summary, feedback, professional sees it', async () => {
  const P = {};
  // 1. a new customer from free text on home
  await sayMulti(`נועה בדויה\nהאלון 7 הרצליה\nמדווחת על נזילה בכיור`); await waitCard();
  await setVal('#f-name', 'נועה בדויה'); await setVal('#f-phone', '050-666-1212'); await setVal('#o-date', ''); await setVal('#o-time', ''); await nav(() => page.click('#yes'));
  await page.click('#who99'); await page.waitForSelector('#new-fields:not([hidden])'); await page.click('#go1'); await page.waitForSelector('#go2'); await page.click('#go2'); await waitText('#h1', 'העבודה נפתחה');
  P.customer = new URL(await page.$eval('a.btn.secondary', (n) => n.href)).searchParams.get('id'); P.wo = new URL(await page.$eval('a.btn.primary', (n) => n.href)).searchParams.get('id');
  has(await stageOn(P.customer), 'פנייה', 'stage: inquiry');
  // 2. a diagnosis visit, sent by WhatsApp (wrapped with the professional's details)
  const day = new Date(Date.now() + 2 * 864e5); const dayISO = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
  await page.click('#set-visit'); await page.waitForSelector('dialog[open] #sv-date'); await setVal('#sv-date', dayISO(2)); await setVal('#sv-time', '10:00'); await page.click('dialog button[type=submit]'); await waitText('dialog', '✓');
  has(await opened(), 'https://wa.me/972506661212?text=', 'to the customer'); has(waText(await opened()), 'שלום נועה בדויה', 'wrapped greeting'); has(waText(await opened()), 'טלפון:', 'the professional\'s phone'); has(waText(await opened()), 'ביקור אבחון', 'wa: a DIAGNOSIS visit'); urlAlone(waText(await opened())); P.tok = await tokOf(); await closeSheet(); void day;
  // 3. the customer approves in the portal
  await goFresh('/pages/portal.html#' + P.tok); await page.waitForSelector('#ans-ok'); has(await text('#content'), 'עלות הביקור', 'the price is on the page BEFORE the answer'); has(await text('#content'), 'בלי תשלום', 'free: said so'); await page.click('#ans-ok'); await waitText('#status', 'התשובה נשלחה'); has(await text('#content'), 'אישרתם', 'approved');
  // 4. the professional sees it, on home and on the card
  await go('/pages/home.html'); await page.waitForSelector('.news:not([hidden])', { timeout: 8000 * SLOW }); has(await text('.news'), 'נועה בדויה', 'home: who'); has(await text('.news'), 'הלקוח אישר', 'home: what'); await page.click('#news-seen'); await waitText('#status', 'סומן כנקרא');
  has(await stageOn(P.customer), 'אבחון', 'stage: diagnosis'); has(await text('#content'), 'הלקוח אישר', 'card: approved');
  has(await text('#content'), 'ביקור אבחון', 'card: the diagnosis visit'); has(await text('#content'), 'עלות הביקור', 'card: the diagnosis fee line'); eq(await page.$('#vb-work'), null, 'no work visit block before a work visit exists');
  // 5. after the diagnosis visit ONE next step: the estimate screen (nothing else of other stages), sent by WhatsApp with ONE link
  eq(await page.$eval('#next-estimate', n => n.textContent.trim()), 'שליחת הצעת מחיר', 'the one next step'); eq(await page.$('#treat-now'), null, 'no "treat now" any more'); await clickNext('#next-estimate'); await page.waitForSelector('#es-say'); await type('#es-say', 'אבחנתי. הסיפון סדוק. חלק מאה, עבודה מאתיים, ואם תהיה חריגה קטנה עד מאה. עכשיו');
  await page.click('#es-calc'); await page.waitForSelector('#es-save'); await page.click('#es-save'); await page.waitForFunction(() => !document.querySelector('#es-save'));
  const wEst = waText(await opened()); has(wEst, '*הצעת מחיר*', 'wa: estimate'); has(wEst, 'סך הכול (הערכה): ₪354', 'wa: the estimate total'); has(wEst, '₪100', 'wa: the part'); eq(wEst.includes('אבחון'), false, 'wa: no diagnosis in the estimate message'); urlAlone(wEst); P.tok = await tokOf();
  // 6. the customer approves the estimate
  await goFresh('/pages/portal.html#' + P.tok); await page.waitForSelector('#ans-ok'); has(await text('#h1'), 'הצעת המחיר שלך מוכנה', 'the estimate headline'); eq((await text('.portal-ask')).includes('ביקור אבחון'), false, 'an approved diagnosis visit is not asked again'); await page.click('#ans-ok'); await waitText('#status', 'התשובה נשלחה');
  has(await stageOn(P.customer), 'עבודה', 'stage: work'); has(await text('#content'), 'הלקוח אישר את הצעת המחיר', 'card: the green approval of the estimate');
  // 7. the work visit: the SAME scheduling action, now named for the work; the message says "קבענו ביקור לעבודה" (never a diagnosis)
  eq(await page.$eval('#set-visit', (n) => n.textContent.trim()), 'קביעת מועד לעבודה', 'the button after the estimate'); await page.click('#set-visit'); await page.waitForSelector('dialog[open] #sv-date'); eq(await page.$('dialog #sv-fee-set'), null, 'a work visit has no fee choice');
  await setVal('#sv-date', dayISO(4)); await setVal('#sv-time', '09:00'); await page.click('dialog button[type=submit]'); await waitText('dialog', '✓'); const wVisit = waText(await opened()); has(wVisit, '*ביקור לעבודה*', 'wa: a WORK visit'); eq(wVisit.includes('אבחון'), false, 'wa: never a diagnosis for the work'); urlAlone(wVisit); P.tok = await tokOf(); await closeSheet();
  await goFresh('/pages/portal.html#' + P.tok); await page.waitForSelector('#ans-ok'); has(await text('#content'), 'ביקור לעבודה', 'the work visit on the portal'); await page.click('#ans-ok'); await waitText('#status', 'התשובה נשלחה');
  // 8. start the work
  await go(`/pages/customer.html?id=${P.customer}`); await page.waitForSelector('#start-work'); await page.click('#start-work'); await page.waitForSelector('dialog[open] #st-go'); await page.click('#st-go'); await waitText('dialog', '✓ העבודה בביצוע'); const wSt = waText(await opened()); has(wSt, 'התחלנו את העבודה', 'wa: started'); has(wSt, 'סיכום ההצעה שאושרה', 'wa: the approved estimate in short'); has(wSt, 'לא השתנה דבר', 'wa: nothing changed'); urlAlone(wSt); await closeSheet(); P.tok = await tokOf(); await closeSheet();
  await goFresh('/pages/portal.html#' + P.tok); await waitText('#h1', 'העבודה החלה'); has(await text('#content'), 'העבודה החלה', 'the portal says the work started'); eq(await page.$('#ans-ok, #ans-no'), null, 'the confirmed visit is information only'); await go(`/pages/customer.html?id=${P.customer}`);
  // 9. an addition above the overrun: the customer is asked and answers
  await page.waitForSelector('#next-finish'); await clickNext('#next-change'); await page.waitForSelector('dialog[open] #ch-say');
  await type('#ch-say', 'ברז 200'); await page.click('#ch-calc'); await page.waitForSelector('#ch-save'); eq(await page.$$eval('dialog fieldset.item-edit', (n) => n.length), 1, 'one row from one price');
  await type('#ch-say', 'ברז 200 עבודה 100'); await page.click('#ch-calc'); await page.waitForFunction(() => document.querySelectorAll('dialog fieldset.item-edit').length === 2); // re-parse replaces the rows
  await type('#ch-fix', 'הברז 250 לא 200'); await page.click('#ch-fix-go'); await page.waitForFunction(() => [...document.querySelectorAll('dialog fieldset.item-edit input[id$=amt]')].some((i) => i.value === '250.00'));
  eq(await page.$$eval('dialog fieldset.item-edit', (n) => n.length), 2, 'a correction sentence changes one row and keeps the other'); await type('#ch-fix', 'ברז 200'); await page.click('#ch-fix-go'); await page.waitForFunction(() => [...document.querySelectorAll('dialog fieldset.item-edit input[id$=amt]')].some((i) => i.value === '200.00'));
  const rows9 = await page.$$eval('dialog fieldset.item-edit', (n) => n.map((f) => [f.querySelector('select').value, f.querySelector('input[id$=desc]').value, f.querySelector('input[id$=amt]').value])); eq(JSON.stringify(rows9), JSON.stringify([['part', 'ברז', '200.00'], ['labor', 'עבודה', '100.00']]), 'two editable rows: part ברז 200, labor עבודה 100');
  eq(await page.$eval('#ch-vat', (n) => n.checked), true, 'VAT follows the profile'); await page.click('#ch-add'); eq(await page.$$eval('dialog fieldset.item-edit', (n) => n.length), 3, 'a row can be added'); await page.click('dialog fieldset.item-edit:last-of-type button:not(.mic-btn)'); eq(await page.$$eval('dialog fieldset.item-edit', (n) => n.length), 2, 'and removed');
  await page.click('#ch-save'); await waitText('dialog', 'ממתין לתשובה של נועה בדויה'); has(await text('dialog .receipt'), '₪354', 'server total: 300 + VAT'); P.tok = await tokOf();
  const wAdd = waText(await opened()); has(wAdd, 'תוספת', 'wa: addition'); for (const x of ['ברז', '₪200', '₪100', 'סך התוספת: ₪354', 'סך הכול אם תאשרו: ₪708']) has(wAdd, x, 'wa addition: ' + x);
  for (const x of ['• חלק: חלק', 'הצעת מחיר', 'חשבון סופי']) eq(wAdd.includes(x), false, 'wa addition carries nothing from the estimate: ' + x); urlAlone(wAdd); await closeSheet();
  // the card while the customer has not answered: one summary, the addition pending
  await go(`/pages/customer.html?id=${P.customer}`); await waitText('#content', 'ממתין לאישור'); has(await text('#now-h + p + ul'), 'סכום מאושר', 'card: approved money'); has(await text('#now-h + p + ul'), '₪354', 'card: approved 354'); has(await text('#now-h + p + ul'), 'סך הכול אם יאושר', 'card: the total if approved'); has(await text('#now-h + p + ul'), '₪708', 'card: 708 if approved');
  // the customer's page: ONE bill (no second calculation block), the addition's own lines marked pending
  await goFresh('/pages/portal.html#' + P.tok); await page.waitForSelector('.portal-bill'); eq(await page.$$eval('.portal-bill ul.receipt', (n) => n.length), 1, 'one bill list'); eq(await page.$('.portal-estimate'), null, 'no separate estimate block once approved'); 
  const pb = await text('.portal-bill'); for (const x of ['ממתין לאישור', 'ברז', 'תוספת', 'מזה ממתין לאישור הלקוח', 'סך הכול אם יאושר', '₪708']) has(pb, x, 'portal bill: ' + x);
  await page.waitForSelector('#ans-ok'); await page.click('#ans-ok'); await waitText('#status', 'התשובה נשלחה'); has(await text('.portal-bill'), 'אישרת', 'portal: approved'); has(await text('.portal-bill'), 'סה״כ לעבודה', 'portal: one total'); eq((await text('.portal-bill')).includes('ממתין לאישור'), false, 'nothing pending any more');
  // after the answer the professional's card, stage and home follow
  await go(`/pages/customer.html?id=${P.customer}`); await waitText('#content', 'סכום מאושר'); const c9 = await text('#now-h + p + ul'); has(c9, '₪708', 'card: the total moved to 708'); has(await text('#content'), 'הלקוח אישר את התוספת', 'card: the green approval of the addition'); eq(c9.includes('סך הכול אם יאושר'), false, 'card: nothing pending'); has(c9, 'אושר', 'card: the addition is approved');
  has(await stageOn(P.customer), 'עבודה', 'stage: still work');
  await go('/pages/home.html'); await page.waitForSelector('.news:not([hidden])', { timeout: 8000 * SLOW }); has(await text('.news'), 'נועה בדויה', 'home: who'); has(await text('.news'), 'ברז', 'home: the addition was answered'); await page.click('#news-seen'); await waitText('#status', 'סומן כנקרא');
  // 10. reschedule the work visit
  await go(`/pages/customer.html?id=${P.customer}`); await page.waitForSelector('[id^=move-]'); await page.click('[id^=move-]'); await page.waitForSelector('dialog[open] #rs-date'); await setVal('#rs-date', dayISO(5)); await setVal('#rs-time', '13:00'); await page.click('#rs-save');
  await waitText('dialog', '✓ המועד שונה'); const wRs = waText(await opened()); has(wRs, 'שינינו את מועד', 'wa: new time'); has(wRs, 'המועד הקודם', 'wa: the old time'); urlAlone(wRs); P.tok = await tokOf(); await closeSheet();
  await goFresh('/pages/portal.html#' + P.tok); await page.waitForSelector('#ans-ok'); await page.click('#ans-ok'); await waitText('#status', 'התשובה נשלחה');
  // 11. completion, the summary and the bill sent
  await go(`/pages/customer.html?id=${P.customer}`); await clickNext('#next-finish'); await page.waitForSelector('dialog[open] #fi-say'); await type('#fi-say', 'סיימתי. החלפתי סיפון וצינור, בדקתי, אין נזילה'); await page.click('#fi-calc'); await page.waitForSelector('#fi-save'); await page.click('#fi-save');
  await waitText('dialog', '✓ העבודה הושלמה'); const wDone = waText(await opened()); has(wDone, 'חשבון סופי', 'wa: a final bill'); has(wDone, 'בדקתי, אין נזילה', 'wa: the professional\'s summary'); eq(wDone.indexOf('בדקתי, אין נזילה') < wDone.indexOf('הפירוט:'), true, 'the summary sits above the bill'); has(wDone, 'ברז', 'wa: the addition is in the one bill'); has(wDone, 'סך הכול לתשלום: ₪708', 'wa: the final total');
  has(wDone, 'עבורנו זו זכות לתת לך שירות. נשמח לעמוד לרשותך שוב', 'wa: the warm closing'); has(wDone, 'איך היה השירות', 'wa invites feedback'); urlAlone(wDone); P.tok = await tokOf(); await closeSheet();
  // 12. the customer gets the summary and leaves feedback
  await goFresh('/pages/portal.html#' + P.tok); await page.waitForSelector('.portal-bill'); has(await text('.portal-bill'), 'בדקתי, אין נזילה', 'the summary'); has(await text('#h1'), 'העבודה הסתיימה, תודה שבחרת בנו', 'the final headline'); has(await text('.portal-bill'), 'פירוט נוסף מבעל המקצוע', 'the professionals words under their own heading'); eq((await text('#content')).includes('עבורנו זו זכות'), false, 'no stray closing line in the page'); eq((await text('.portal-bill')).includes('מה נעשה'), false, 'not under what was done'); await page.waitForSelector('#thanks'); await page.waitForSelector('#fb-text'); await type('#fb-text', 'עבודה נקייה ומהירה, תודה'); await page.click('#fb-send'); await waitText('#status', 'המשוב נשלח');
  // 13. the professional sees it: home, the card (stage סיום), the job file; the summary can be sent again
  await go('/pages/home.html'); await page.waitForSelector('.news:not([hidden])', { timeout: 8000 * SLOW }); has(await text('.news'), 'עבודה נקייה ומהירה', 'home: the feedback'); has(await text('.news'), 'נועה בדויה', 'home: who');
  has(await stageOn(P.customer), 'סיום', 'stage: done'); has(await text('#content'), 'עבודה נקייה ומהירה', 'card: the feedback'); await page.waitForSelector('#resend-summary'); await page.click('#resend-summary'); await page.waitForSelector('#content a.btn.block[href^="https://wa.me/"]'); has(waText(await opened()), 'חשבון סופי', 'wa: the final bill again'); urlAlone(waText(await opened()));
  await go(`/pages/job.html?id=${P.wo}`); await waitText('#content', 'עבודה נקייה ומהירה'); await shot('flow-done');
  await go('/pages/home.html'); await page.waitForSelector('#news-seen'); await page.click('#news-seen'); await waitText('#status', 'סומן כנקרא');
}, 300);

// ---------- final fixes ----------
const FX = {};
await step('final fixes: opening WITH a diagnosis visit: the address is never "ברז 199", the fee keeps its VAT, the estimate is off by default and waits', async () => {
  await sayMulti('נועם בדוי\n050-464-6464\nהאלון 3 רעננה\nנזילה בכיור\nברז 199\nאבוא לאבחן מחר בעשר, מאה שקל ועוד מע"מ'); await waitCard();
  eq(await page.$eval('#f-addr', (n) => n.value), 'האלון 3 רעננה', 'the address is the street only'); eq(await page.$eval('#f-i0-amt', (n) => n.value), '199.00', 'ברז 199 is an item with a price'); eq(await page.$eval('#f-vat', (n) => n.checked), true, 'VAT is on');
  await nav(() => page.click('#yes')); await page.click('#who99'); await page.waitForSelector('#new-fields:not([hidden])'); await page.click('#go1'); await page.waitForSelector('#go2');
  eq(await page.$eval('#send-est', (n) => n.checked), false, 'the estimate box is off by default'); has(await text('#content'), 'לשלוח גם הצעת מחיר', 'the box is named'); await page.click('#go2'); await waitText('#h1', 'העבודה נפתחה');
  const w = await opened(); const body = waText(w); has(body, 'נפתחה עבודה', 'wa: opened'); has(body, 'ביקור אבחון', 'wa: the diagnosis visit'); eq(body.includes('הצעת מחיר'), false, 'wa: no estimate with a diagnosis visit'); urlAlone(body);
  FX.customer = new URL(await page.$eval('a[href*="customer.html?"]', (n) => n.href)).searchParams.get('id'); FX.wo = new URL(await page.$eval('a[href*="job.html?"]', (n) => n.href)).searchParams.get('id');
  const ag = (await apiGet(`/work-orders/${FX.wo}/agreements`)).items; eq(ag.length, 1, 'the estimate exists'); eq(ag[0].status, 'draft', 'and waits as a draft');
  const ap = (await apiGet(`/work-orders/${FX.wo}/appointments`)).items[0]; eq(ap.fee_total, '118.00', 'the diagnosis fee has its VAT: 100 + 18');
});

await step('final fixes: after a diagnosis visit the estimate opens PREFILLED from the opening call: send as is by WhatsApp; the job file shows the green approval', async () => {
  await go(`/pages/customer.html?id=${FX.customer}`); await page.waitForSelector('#next-estimate'); eq(await page.$('#treat-now'), null, 'no "treat now"');
  await page.click('#next-estimate'); await page.waitForSelector('#es-send'); has(await text('#content'), 'ההצעה מהשיחה הראשונה', 'prefilled'); has(await text('.estimate-screen'), '₪199', 'the opening line is there'); await shot('estimate-prefilled');
  await page.click('#es-send'); await page.waitForFunction(() => !document.querySelector('#es-send'));
  const t = waText(await opened()); has(t, '*הצעת מחיר*', 'wa: estimate'); urlAlone(t); FX.tok = await tokOf();
  eq((await apiGet(`/work-orders/${FX.wo}/agreements`)).items.filter((a) => a.status === 'pending').length, 1, 'sent once as it was: no new copy');
  await goFresh('/pages/portal.html#' + FX.tok); await page.waitForSelector('#ans-ok'); has(await text('#content'), '₪118 כולל', 'the diagnosis fee is on the customer page'); await page.click('#ans-ok'); await waitText('#status', 'התשובה נשלחה');
  await go(`/pages/job.html?id=${FX.wo}`); await waitText('#content', 'הלקוח אישר את הצעת המחיר'); eq(await page.$eval('.ok-banner', (n) => getComputedStyle(n).color), 'rgb(27, 107, 47)', 'green');
});

await step('final fixes: a customer named like an existing one is asked first; "same customer" opens a new job for that customer; nothing is created before the answer', async () => {
  const c0 = await count('customers'), w0 = await count('work_orders');
  await sayMulti('נועם בדוי\nהאלון 3 רעננה\nסתימה במטבח'); await waitCard(); await nav(() => page.click('#yes'));
  await page.waitForSelector('#same-q'); has(await text('#same-q'), 'יש כבר לקוח בשם הזה: אותו לקוח (עבודה חדשה) או לקוח אחר?', 'the question'); eq(await count('customers'), c0, 'nothing created yet'); eq(await count('work_orders'), w0, 'no job yet');
  await page.click('#other-cust'); eq(await page.$('#same-q'), null, 'answered'); await page.waitForSelector('#new-fields:not([hidden])');
  await page.goBack(); await page.waitForSelector('#same-q').catch(() => {});
  await go('/pages/open.html'); await sayMulti('נועם בדוי\nהאלון 3 רעננה\nסתימה במטבח'); await waitCard(); await nav(() => page.click('#yes')); await page.waitForSelector('#same-0'); await page.click('#same-0'); await page.waitForSelector('#go2');
  await page.click('#go2'); await waitText('#h1', 'העבודה נפתחה'); eq(await count('customers'), c0, 'the same customer: no new customer'); eq(await count('work_orders'), w0 + 1, 'one new job');
});

await step('final fixes: "עבודה חדשה" and the finished job row only once the job is completed', async () => {
  const cu = (await apiPost('/customers', { full_name: 'ליאור בדוי', phone: '050-313-1313', address: 'הנחל 2, חיפה' })).body;
  const wo = (await apiPost('/work-orders', { customer_id: cu.id, title: 'החלפת ברז' })).body.id; await apiCall('PATCH', `/work-orders/${wo}`, { status: 'open' });
  await go(`/pages/customer.html?id=${cu.id}`); await page.waitForSelector('#full-file'); eq(await page.$('#new-job'), null, 'no new-job button while the job is open'); eq(await page.$('#done-row'), null, 'no finished row yet');
  eq((await apiCall('POST', `/work-orders/${wo}/complete`)).status, 200, 'completed');
  await go(`/pages/customer.html?id=${cu.id}`); await page.waitForSelector('#done-row'); has(await text('#done-row'), 'הסתיים', 'the row says finished'); has(await text('#done-row'), '₪', 'with the total'); await page.waitForSelector('#new-job');
  await nav(() => page.click('#done-row')); eq(path(), '/pages/job.html', 'the row opens the job file');
  await go(`/pages/customer.html?id=${cu.id}`); await page.waitForSelector('#new-job'); await nav(() => page.click('#new-job')); eq(path(), '/pages/open.html', 'new job'); await page.waitForSelector('#say');
  await type('#say', 'נזילה בכיור, ברז 120'); await page.click('#say-go'); await waitCard(); await nav(() => page.click('#yes')); await page.waitForSelector('#go2'); eq(await page.$('#go1'), null, 'the customer is already chosen'); has(await text('#content'), 'ליאור בדוי', 'for that customer');
});

await step('final fixes: mobile scroll at 320 and 390 with long lists and a long bill; sheets scroll inside; the page is free after a sheet closes; no overlapping rows', async () => {
  const items = Array.from({ length: 40 }, (_, i) => ({ kind: i % 2 ? 'part' : 'labor', description: `פריט מספר ${i + 1} עם תיאור ארוך מאוד שממשיך ועוד ועוד כדי לבדוק גלישה של שורות`, amount: String(10 + i) }));
  const cu = (await apiPost('/customers', { full_name: 'רשימה ארוכה בדוי', phone: '050-414-1414', address: 'הרחוב הארוך מאוד בעולם 1, עיר עם שם ארוך' })).body;
  const wo = (await apiPost('/work-orders', { customer_id: cu.id, title: 'עבודה ארוכה' })).body.id; await apiCall('PATCH', `/work-orders/${wo}`, { status: 'open' });
  const ag = (await apiPost(`/work-orders/${wo}/agreements`, { items, add_vat: true, is_estimate: true, terms: 'הערכה' })).body; await apiPost(`/agreements/${ag.id}/submit`, { version: ag.version });
  const tok = (await apiPost(`/work-orders/${wo}/portal-link`, {})).body.url.split('#')[1]; FX.long = { cu, wo }; const pv = await portalGet(tok); await portalAsk(tok, 'approved');
  const atEnd = () => page.evaluate(async () => { scrollTo(0, 1e6); await new Promise((r) => setTimeout(r, 50)); const e = document.scrollingElement; return { end: Math.abs(e.scrollTop + innerHeight - e.scrollHeight) < 2, tall: e.scrollHeight > innerHeight, wide: e.scrollWidth - innerWidth }; });
  for (const width of [320, 390]) {
    await page.setViewport({ width, height: 700, deviceScaleFactor: 1 });
    for (const [where, ready] of [['/pages/customers.html', '#results li'], [`/pages/job.html?id=${wo}`, '#content .receipt'], ['/pages/appointments.html', '#content'], ['/pages/portal.html#' + tok, '.portal-bill']]) {
      await (where.includes('portal') ? goFresh(where) : go(where)); await page.waitForSelector(ready); const r = await atEnd(); eq(r.end, true, `${where} @${width}: can scroll to the very end`); eq(r.wide <= 0, true, `${where} @${width}: no sideways scroll`);
      eq(await page.evaluate(() => [...document.querySelectorAll('body *')].filter((n) => ['fixed', 'sticky'].includes(getComputedStyle(n).position) && n.tagName !== 'DIALOG' && !n.closest('dialog') && !n.classList.contains('skip')).length), 0, `${where} @${width}: nothing pinned over the content`);
    }
    // the addition sheet with many rows: it scrolls inside, rows do not overlap, the page is free after it closes
    await go(`/pages/job.html?id=${wo}`); await page.waitForSelector('#next-change'); await page.click('#next-change'); await page.waitForSelector('dialog[open] #ch-say'); await type('#ch-say', 'ברז 200'); await page.click('#ch-calc'); await page.waitForSelector('#ch-add');
    for (let i = 0; i < 4; i++) await page.click('#ch-add');
    const g = await page.evaluate(() => { const d = document.querySelector('dialog[open]'), r = [...d.querySelectorAll('fieldset.item-edit')].map((f) => f.getBoundingClientRect()); let over = 0; for (let i = 1; i < r.length; i++) if (r[i].top < r[i - 1].bottom - 1) over++; d.scrollTop = 1e6; return { n: r.length, over, h: d.getBoundingClientRect().height, scrolls: d.scrollHeight > d.clientHeight, reached: d.scrollTop > 0, bodyLocked: getComputedStyle(document.documentElement).overflow === 'hidden', mics: d.querySelectorAll('.mic-btn').length }; });
    eq(g.n >= 5, true, 'rows added'); eq(g.over, 0, `@${width}: no overlapping rows`); eq(g.h <= 700, true, `@${width}: the sheet fits the screen`); eq(g.scrolls && g.reached, true, `@${width}: the sheet scrolls inside`); eq(g.bodyLocked, true, 'the page behind does not move'); eq(g.mics >= 4, true, 'the addition sheet has microphones: the sentence, the description, every row');
    await closeSheet(); eq(await page.evaluate(() => getComputedStyle(document.documentElement).overflow), 'visible', `@${width}: the page scrolls again after the sheet closes`); eq((await atEnd()).end, true, `@${width}: scrolls after the sheet`);
  }
  await page.setViewport(PHONE);
});

// ---------- axe on every page and state, at 1280 / 200% / 320 ----------
const results = [];
const A = async (target, state) => { results.push(...await check(page, base + target, state && { name: state[0], code: state[1] })); await page.setViewport(PHONE); };
await step('calendar and e-mail: the customer card and the portal take an optional address; a broken Google connection shows one reconnect button (keyboard, 320px, axe)', async () => {
  const c = (await apiPost('/customers', { full_name: 'אורי מייל', phone: '050-000-7777', address: 'הדקל 3, חיפה' })).body;
  const w = (await apiPost('/work-orders', { customer_id: c.id, title: 'ברז' })).body;
  await page.evaluate(async (id) => { const s = JSON.parse(sessionStorage['ms.session']); await fetch('/api/v1/work-orders/' + id, { method: 'PATCH', headers: { Authorization: 'Bearer ' + s.access_token, 'Content-Type': 'application/json' }, body: '{"status":"open"}' }); }, w.id);
  await apiPost(`/work-orders/${w.id}/appointments`, { kind: 'work', starts_at: new Date(Date.now() + 8 * 864e5).toISOString().slice(0, 17) + '00Z' });
  const tok = (await apiPost(`/work-orders/${w.id}/portal-link`, {})).body.url.split('#')[1];
  const narrow = async (what) => { await page.setViewport({ width: 320, height: 640, deviceScaleFactor: 1 }); const o = await overflow(); if (o.h > 0) throw new Error(`${what}: 320 horizontal overflow ${o.h}`); await page.setViewport(PHONE); };
  // the customer card: a link that opens a sheet, keyboard only
  const mailSheet = async () => { await page.waitForSelector('#cust-mail-open'); await page.focus('#cust-mail-open'); await page.keyboard.press('Enter'); await page.waitForSelector('dialog[open] #cust-mail'); };
  await go(`/pages/customer.html?id=${c.id}`); await mailSheet(); await page.focus('#cust-mail'); await page.keyboard.type('no-at'); await page.keyboard.press('Enter');
  has(await text('#cust-mail-err'), 'אינה תקינה', 'checked'); eq((await apiGet(`/customers/${c.id}`)).email, null, 'nothing saved'); await narrow('card');
  await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('dialog')); eq((await active()).id, 'cust-mail-open', 'focus returns to the opener');
  // the portal: asked only after the visit was approved and only while there is no address, with its purpose and the privacy link
  await goFresh('/pages/portal.html#' + tok); await page.waitForSelector('#ans-ok'); eq(await page.$('input[name=email]'), null, 'not asked before the answer');
  await page.click('#ans-ok'); await waitText('#status', 'התשובה נשלחה'); await page.waitForSelector('.portal-visit details summary'); await page.click('.portal-visit details summary');
  has(await text('[id^=m-][id$=-hint]'), 'לשליחת הפגישה ליומן', 'purpose'); eq(await page.$$eval('[id^=m-] a[href="/pages/privacy.html"]', (n) => n.length), 1, 'privacy link'); await narrow('portal');
  await page.type('input[name=email]', 'ori@'); await page.click('[id^=m-save-]'); has(await text('[id^=m-][id$=-err]'), 'אינה תקינה', 'bad address'); eq((await active()).tag, 'INPUT', 'focus on the field');
  await page.goto('about:blank'); await A('/pages/portal.html#' + tok, ['portal visit with the e-mail field', 'await new Promise(r=>setTimeout(r,900));document.querySelector(".portal-visit details").open=true;']);
  await goFresh('/pages/portal.html#' + tok); await page.waitForSelector('.portal-visit details summary'); await page.click('.portal-visit details summary'); await page.type('input[name=email]', 'ori@example.test'); await page.focus('[id^=m-save-]'); await page.keyboard.press('Enter');
  await waitText('#status', 'האימייל נשמר'); eq(await page.$('input[name=email]'), null, 'not asked again');
  eq((await apiGet(`/customers/${c.id}`)).email, 'ori@example.test', 'saved');
  await go(`/pages/customer.html?id=${c.id}`); await mailSheet(); eq(await page.$eval('#cust-mail', (n) => n.value), 'ori@example.test', 'shown to the professional');
  await page.focus('#cust-mail'); await page.keyboard.press('Enter'); await waitText('#status', 'האימייל נשמר'); eq(await page.$('dialog'), null, 'sheet closed');
  // the connection expired (the server's answer is canned: the offline server has no Google settings)
  const broken = () => rules.once.set('GET /api/v1/calendar/google', { status: 200, body: { configured: true, connected: true, status: 'needs_reconnect', connected_at: null, last_error: 'invalid_grant' } });
  for (const p of ['/pages/home.html', '/pages/appointments.html']) {
    broken(); await go(p); await page.waitForSelector('#gcal-reconnect'); has(await text('#gcal-expired'), 'פג או בוטל', p); eq(await page.$$eval('#gcal-reconnect', (n) => n.length), 1, 'one button'); await narrow(p);
    rules.once.set('POST /api/v1/calendar/google/start', { status: 503, body: { error: { code: 'calendar_unavailable', message: 'חיבור היומן אינו מוגדר כרגע' } } });
    await page.focus('#gcal-reconnect'); await page.keyboard.press('Enter'); await waitText('#alert', 'אינו מוגדר');
    for (let i = 0; i < 3; i++) rules.re.push({ re: /^GET \/api\/v1\/calendar\/google$/, res: { status: 200, body: { configured: true, connected: true, status: 'needs_reconnect', connected_at: null, last_error: null } } }); // one per viewport
    await A(p, ['calendar connection expired', 'await new Promise(r=>setTimeout(r,900));if(!document.querySelector("#gcal-reconnect"))throw new Error("state not shown");']);
  }
  await go('/pages/home.html'); await page.waitForSelector('#today-h'); eq(await page.$('#gcal-reconnect'), null, 'nothing on home when the connection is fine');
  await go('/pages/privacy.html'); has(await text('#main'), 'Limited Use', 'Google statement'); await narrow('privacy');
  // the public page Google's reviewer opens: no session, linked from the login footer, keyboard reaches its links
  await goFresh('/pages/login.html'); await page.focus('.site-footer a[href="/pages/about.html"]'); await nav(() => page.keyboard.press('Enter'));
  eq(new URL(page.url()).pathname, '/pages/about.html', 'open without a session'); has(await text('#main'), 'calendar.app.created', 'calendar use, in English too'); await narrow('about');
  // CUSTOMER_EMAIL off: no field on the new-customer form's page config, no link on a card without an address; an existing address stays editable
  const bare = (await apiPost('/customers', { full_name: 'בלי מייל', phone: '050-000-7778', address: 'הדקל 4, חיפה' })).body;
  rules.mailOff = true;
  await goFresh(`/pages/customer.html?id=${bare.id}`); await page.waitForSelector('#prev-link'); eq(await page.$('#cust-mail-open'), null, 'no offer while sending is off');
  await goFresh(`/pages/customer.html?id=${c.id}`); await mailSheet(); has(await text('#cust-mail-hint'), 'עוד לא פעילה', 'honest hint');
  rules.mailOff = false;
});

await step('e-mail link: an invitation (type=invite) asks for a password, then the account logs in with it', async () => {
  await ctl('adduser', 'invited@example.co|temp-password-1|1|1');
  const tok = await ctl('mint', 'invited@example.co');
  await goFresh(`/pages/login.html#access_token=${tok}&refresh_token=r&type=invite&token_type=bearer&expires_in=3600`);
  await page.waitForSelector('#reset:not([hidden])'); eq(await text('#h1'), 'ברוכים הבאים: בחרו סיסמה', 'h1'); eq(new URL(page.url()).hash, '', 'hash removed'); eq((await store()).includes(tok.slice(-30)), false, 'token not stored');
  eq(await page.$eval('#invite-only', (n) => n.hidden), true, 'the invite-only line is out of the way');
  await type('#newpw', 'my-first-password-1'); await type('#newpw2', 'my-first-password-1'); await page.click('#reset-go'); await waitText('#status', 'הסיסמה עודכנה');
  await type('#email', 'invited@example.co'); await type('#password', 'my-first-password-1'); await page.click('#submit');
  await page.waitForFunction(() => location.pathname !== '/pages/login.html', { timeout: 8000 * SLOW });
});

const clickAll = (sel) => `document.querySelector(${JSON.stringify(sel)}).click()`;
const fill = (sel, v) => `{const n=document.querySelector(${JSON.stringify(sel)});n.value=${JSON.stringify(v)};}`;

await step('a sent addition is seen, sent again, changed (the old version cannot be approved) and cancelled; a failure in the middle loses nothing; the microphone tells the agent which one', async () => {
  // the step before leaves another account signed in
  await page.evaluate(() => sessionStorage.clear()); await go('/pages/login.html'); await type('#email', EMAIL); await type('#password', PASS); await nav(() => page.click('#submit'));
  const c = (await apiPost('/customers', { full_name: 'תמר בדויה', phone: '050-4445556', address: 'הזית 3' })).body;
  if (!c.id) throw new Error('customer: ' + JSON.stringify(c));
  const w = (await apiPost('/work-orders', { customer_id: c.id, title: 'ברז במטבח', address: 'הזית 3' })).body;
  if (!w.id) throw new Error('job: ' + JSON.stringify(w));
  await apiCall('PATCH', `/work-orders/${w.id}`, { status: 'open' });
  const ch = (await apiPost(`/work-orders/${w.id}/changes`, { description: 'החלפת ברז', items: [{ kind: 'part', description: 'ברז', amount: '100.00' }], add_vat: true })).body;
  await apiPost(`/changes/${ch.id}/submit`, { version: ch.version });
  const tok = await linkOf(w.id); const old = (await portalGet(tok)).request.hash;
  await goFresh(`/pages/customer.html?id=${c.id}`); await page.waitForSelector(`#wait-${ch.id}-again`);
  const t = await text('.waiting-card'); for (const x of ['תוספת שנשלחה, מחכה לאישור הלקוח', 'חלק: ברז', '₪118', 'נשלחה']) has(t, x, x);
  await page.evaluate(() => { window.__agent = []; document.addEventListener('agent:open', (e) => window.__agent.push(e.detail)); });
  await page.click('.waiting-card .mic-agent');
  eq(JSON.stringify(await page.evaluate(() => window.__agent)), JSON.stringify([{ customer_id: c.id, work_order_id: w.id, record_id: ch.id }]), 'agent:open with the known ids only');
  await page.setViewport({ width: 320, height: 640, deviceScaleFactor: 1 }); eq((await overflow()).h <= 0, true, '320px: no sideways scroll'); await shot('addition-pending'); await page.setViewport(PHONE);
  await page.click(`#wait-${ch.id}-again`); await page.waitForFunction(() => window.__opened.length > 0); has(waText(await opened()), 'החלפת ברז', 'sent again');
  await page.click(`#wait-${ch.id}-edit`); await page.waitForSelector('dialog[open] #ch-save');
  eq(await page.$eval('#ch-desc', (n) => n.value), 'החלפת ברז', 'filled with what was sent');
  await page.$eval('dialog input[inputmode=decimal]', (n) => { n.value = '200'; n.dispatchEvent(new Event('input', { bubbles: true })); });
  rules.re.push({ re: /^POST \/api\/v1\/changes\/[0-9a-f-]+\/submit$/, res: { status: 500, body: { error: { code: 'internal_error', message: 'אירעה שגיאה. נסו שוב' } } } });
  await page.click('#ch-save'); await waitText('dialog', 'אירעה שגיאה'); await closeSheet();
  await waitText('.waiting-card', 'תוספת שנשמרה ועוד לא נשלחה'); await waitText('.waiting-card', '₪236');
  eq((await apiGet(`/work-orders/${w.id}/changes`)).items.length, 1, 'never two additions');
  await page.click(`#wait-${ch.id}-send`); await waitText('.waiting-card', 'מחכה לאישור הלקוח');
  eq((await portalAnswer(tok, '/portal/answer', { decision: 'approved', hash: old })).status, 409, 'the old version cannot be approved');
  has(JSON.stringify((await portalGet(tok)).changes), '236', 'the old link shows the new one');
  await page.click(`#wait-${ch.id}-cancel`); await page.waitForSelector(`#wait-${ch.id}-cancel-yes`); await page.click(`#wait-${ch.id}-cancel-yes`);
  await page.waitForFunction(() => !document.querySelector('.waiting-card'));
  eq((await apiGet(`/work-orders/${w.id}/changes`)).items[0].status, 'cancelled', 'the database state');
});

await step('customers board: tabs with counts, most urgent first, the next step and WhatsApp on each card, the microphone, search; home shows what waits', async () => {
  const mk = async (name, phone) => (await apiPost('/customers', { full_name: name, phone, address: 'הדקל 7, רעננה' })).body;
  const job = async (c, title) => { const w = (await apiPost('/work-orders', { customer_id: c.id, title, address: c.address })).body; await apiCall('PATCH', `/work-orders/${w.id}`, { status: 'open' }); return w; };
  const a = await mk('אורית בדויה-ארוכת-השם לבית משפחת כהן', '050-1110001'); const wa = await job(a, 'החלפת צנרת במקלחת הראשית ובשירותי האורחים');
  eq((await apiPost(`/work-orders/${wa.id}/appointments`, { kind: 'work', starts_at: new Date(Date.now() + 26 * 3600000).toISOString().slice(0, 16) + ':00Z' })).status, 201, 'a visit waits');
  const m = await mk('נועם בדוי', '050-1110002'); await job(m, 'תיקון דוד');
  const board = async () => apiGet('/customers/board');
  const count = async (k) => (await board()).items.filter((i) => i.group === k).length;
  await go('/pages/customers.html'); await page.waitForSelector('.btab');
  eq(await page.$$eval('.btab', (n) => n.map((x) => x.textContent)).then((t) => t.length), 4, 'four tabs');
  eq(await page.$eval('.btab[aria-pressed=true]', (n) => n.dataset.tab), 'mine', 'opens on what waits for the professional');
  eq(await page.$eval('.btab[data-tab=mine] .n', (n) => n.textContent), String(await count('mine')), 'the count');
  eq((await text('#results')).includes('₪'), false, 'no amounts on the board');
  eq(await page.$$eval('#results li', (n) => n.every((li) => li.querySelector('.bc-next') && li.querySelector('.bc-wa') && li.querySelector('.mic-agent'))), true, 'two buttons and the microphone on every card');
  await shot('board-mine'); await page.setViewport({ width: 320, height: 640, deviceScaleFactor: 1 }); eq((await overflow()).h <= 0, true, '320px: no sideways scroll'); await shot('board-mine-320'); await page.setViewport({ width: 1280, height: 800 }); if (SHOTS) await page.screenshot({ path: join(SHOTS, 'board-desktop.png') }); await page.setViewport(PHONE);
  await page.click('.btab[data-tab=customer]'); await page.waitForSelector(`li[data-id="${a.id}"]`);
  has(await text(`li[data-id="${a.id}"]`), 'המועד נשלח היום, אין תשובה', 'the one line'); await shot('board-customer');
  await page.click(`#next-${a.id}`); await page.waitForFunction(() => window.__opened.length > 0); has(waText(await opened()), 'לאישור או דחייה', 'sent again from the card');
  await page.click('.btab[data-tab=mine]'); await page.type('#q', 'נועם'); await page.click('.bsearch button[type=submit]'); await page.waitForSelector(`li[data-id="${m.id}"]`);
  await page.evaluate(() => { window.__agent = []; document.addEventListener('agent:open', (e) => window.__agent.push(e.detail)); });
  await page.click(`li[data-id="${m.id}"] .mic-agent`); eq(await page.evaluate(() => window.__agent[0].customer_id), m.id, 'the microphone names the customer');
  await nav(() => page.click(`#next-${m.id}`)); await page.waitForSelector('dialog[open]'); await shot('board-next-step'); await closeSheet();
  await go('/pages/home.html'); await page.waitForSelector('.mine-card li'); has(await text('#mine-h'), `מחכה לכם (${await count('mine')})`, 'home says how many'); await shot('home-mine');
});

await step('axe: public pages and their states', async () => {
  await page.evaluate(() => sessionStorage.clear());
  await A('/pages/login.html');
  await A('/pages/login.html', ['empty-submit errors', clickAll('#submit')]);
  await A('/pages/login.html', ['wrong password', fill('#email', EMAIL) + fill('#password', 'bad-bad-bad') + clickAll('#submit') + ';await new Promise(r=>setTimeout(r,800))']);
  await A('/pages/privacy.html');
  await A('/pages/about.html');
  await A('/pages/forgot.html');
  await A('/pages/forgot.html', ['sent', fill('#email', EMAIL) + clickAll('#submit') + ';await new Promise(r=>setTimeout(r,800))']);
  await A('/pages/accessibility.html');
  await A('/pages/login.html#access_token=garbage.value&type=recovery', ['recovery form']);
  await A('/pages/login.html#access_token=garbage.value&type=recovery', ['recovery errors', clickAll('#reset-go')]);
  await A('/pages/login.html#error=access_denied&error_code=otp_expired', ['expired link']);
  await A('/pages/login.html?code=abc', ['confirmed']);
});

await step('axe: component fixtures (mic, card, receipt, choice, states, sheet, field error)', async () => {
  await A('/fixtures/components.html');
  await A('/fixtures/components.html', ['sheet open', clickAll('#sheet-open')]);
  await A('/fixtures/components.html', ['field error', clickAll('#bad')]);
  await A('/fixtures/components.html', ['mic pressed', clickAll('#mic')]);
});

await step('axe: round 2 screens and states (home talk, cards, search, history, job, opening, appointments, sheets)', async () => {
  await page.evaluate(() => sessionStorage.clear()); await go('/pages/login.html'); await type('#email', EMAIL); await type('#password', PASS); await nav(() => page.click('#submit'));
  const wait = (ms) => `await new Promise(r=>setTimeout(r,${ms}));`;
  const click = (sel) => clickAll(sel) + ';';
  const sayCode = (sentence, ms = 1800) => click('#typing') + wait(300) + fill('#say', sentence) + click('#say-go') + wait(ms);
  await A('/pages/home.html', ['typing box open', click('#typing') + wait(300)]);
  await A('/pages/home.html', ['mic note', click('#mic') + wait(300)]);
  await A('/pages/home.html', ['empty sentence error', click('#typing') + wait(300) + click('#say-go') + wait(300)]);
  await A('/pages/home.html', ['understood card, two Danas', sayCode('מה המצב אצל דנה?')]);
  await A('/pages/home.html', ['understood card, choice error', sayCode('מה המצב אצל דנה?') + click('#yes') + wait(300)]);
  await A('/pages/home.html', ['understood card, opening', sayCode(HOME_OPEN)]);
  await A('/pages/home.html', ['one question', sayCode('נזילה')]);
  await A('/pages/home.html', ['card with a wrong phone', sayCode('דנה לוי, 050123456, הרצל 10. נזילה מתחת לכיור.')]);
  await A('/pages/customers.html');
  await A('/pages/customers.html', ['results', fill('#q', 'דנה') + click('form[role=search] button') + wait(800)]);
  await A('/pages/customers.html', ['no results', fill('#q', 'zzzzz') + click('form[role=search] button') + wait(800)]);
  await A('/pages/customers.html', ['short query error', fill('#q', 'a') + click('form[role=search] button') + wait(300)]);
  await A(`/pages/customer.html?id=${S.dana}`);
  await A(`/pages/customer.html?id=${S.dana2}`);
  await A(`/pages/customer.html?id=${S.dana}&view=history`);
  await A(`/pages/customer.html?id=${S.dana}&view=history`, ['range form', 'document.querySelector("details.disc > summary").click();' + click('.chip[data-k=range]') + wait(300)]);
  await A(`/pages/customer.html?id=${S.dana}&view=history`, ['range errors', 'document.querySelector("details.disc > summary").click();' + click('.chip[data-k=range]') + wait(300) + click('form button[type=submit]') + wait(300)]);
  await A(`/pages/customer.html?id=${S.dana}&view=history`, ['year preset', 'document.querySelector("details.disc > summary").click();' + click('.chip[data-k=year]') + wait(900)]);
  await A(`/pages/customer.html?id=${S.moshe}&view=history&from=2001-01-01T00:00:00%2B02:00&to=2001-02-01T00:00:00%2B02:00`);
  await A(`/pages/job.html?id=${S.current}`);
  await A(`/pages/customer.html?id=${R3.customer}`, ['estimate screen (prefilled)', 'document.querySelector("#next-estimate")?.click();' + wait(500)]);
  await A(`/pages/customer.html?id=${R3.customer}`, ['estimate screen, edit rows', 'document.querySelector("#next-estimate")?.click();' + wait(500) + 'document.querySelector("#es-edit, #es-change")?.click();' + wait(500)]);
  await A(`/pages/job.html?id=${S.current}`, ['addition sheet', click('#next-change') + wait(400) + fill('#ch-say', 'הצינור היה סדוק, עוד חמישים') + click('#ch-calc') + wait(900)]);
  await A(`/pages/job.html?id=${S.current}`, ['finish sheet', click('#next-finish') + wait(400) + fill('#fi-say', 'סיימתי. החלפתי ברז') + click('#fi-calc') + wait(900)]);
  await A(`/pages/job.html?id=${S.current}`, ['reschedule sheet', click('[id^=move-]') + wait(400)]);
  await A(`/pages/job.html?id=${R4.wo}`);
  await A('/pages/open.html');
  await page.evaluate((d) => sessionStorage.setItem('ms.open', JSON.stringify(d)), { prefill: { title: 'נזילה', description: null, address: 'הרצל 10', customer_name: 'דנה כהן', customer_phone: null },
    diagnosis: { kind: 'diagnosis', starts_at: new Date(Date.now() + 864e5).toISOString().slice(0, 17) + '00Z', local: '10.12.2026 10:00', net_amount: '100.00', add_vat: true }, matches: [{ id: S.dana, full_name: 'דנה כהן', address: 'הרצל 10' }] });
  await A('/pages/open.html', ['step 1, customer'], );
  await A('/pages/open.html', ['step 1, new customer errors', click('#who99') + wait(200) + fill('#c-phone', '') + click('#go1') + wait(300)]);
  await A('/pages/open.html', ['step 1, no choice', click('#go1') + wait(300)]);
  await A('/pages/open.html', ['step 2, visit', click('#who0') + click('#go1') + wait(300)]);
  await A('/pages/portal.html#abc', ['portal, bad link']);
  await A(`/pages/customer.html?id=${R3.customer}`, ['visit sheet', click('#set-visit') + wait(400)]);
  await A(`/pages/customer.html?id=${R3.customer}`, ['visit sheet, past time error', click('#set-visit') + wait(400) + fill('#sv-date', '2020-01-01') + fill('#sv-time', '09:00') + click('dialog button[type=submit]') + wait(300)]);
  await A('/pages/customers.html', ['list with "אין מועד"']);
  await A('/pages/appointments.html');
  const first = 'document.querySelector(".wk-slot .wk-open")';
  const act = (id, ms = 300) => `${first}.click();` + wait(300) + `document.querySelector("#${id}").click();` + wait(ms);
  await A('/pages/appointments.html', ['visit actions', `${first}.click();` + wait(300)]);
  await A('/pages/appointments.html', ['reschedule sheet', act('d-move')]);
  await A('/pages/appointments.html', ['reschedule sheet, typed', act('d-move') + 'for(const b of document.querySelectorAll("dialog button")) if(b.textContent==="לומר או להקליד במקום") b.click();' + wait(300) + fill('dialog #say', 'אני מאחר ברבע שעה') + click('dialog #say-go') + wait(1800)]);
  await A('/pages/appointments.html', ['cancel question', act('d-cancel')]);
  await A('/pages/appointments.html', ['reminders', act('d-remind', 900)]);
  await A('/pages/calendar-return.html');
  rules.abortApi = true;
  await A('/pages/customers.html'); await A(`/pages/customer.html?id=${S.dana}`); await A(`/pages/job.html?id=${S.current}`); await A('/pages/appointments.html');
  rules.abortApi = false;
}, 900);

await step('axe: signed-in pages and states', async () => {
  await go('/pages/login.html'); await type('#email', EMAIL); await type('#password', PASS); await nav(() => page.click('#submit'));
  await A('/pages/home.html');
  await A('/pages/profile.html');
  await A('/pages/profile.html', ['errors', fill('#full_name', '') + fill('#phone', 'zz') + clickAll('#submit')]);
  await setNotify(true);
  await A('/pages/profile.html', ['push waiting for permission', 'Object.defineProperty(Notification,"permission",{configurable:true,get:()=>"default"});Notification.requestPermission=()=>new Promise(()=>{});document.querySelector("#push-enable").click()']);
  await A('/pages/profile.html', ['sheet open', clickAll('#why')]);
  rules.abortApi = true;
  await A('/pages/home.html'); await A('/pages/profile.html');
  rules.abortApi = false;
  // first login (no profile yet)
  await page.evaluate(() => sessionStorage.clear()); await ctl('adduser', 'fresh@example.co|' + PASS + '|1|0'); await go('/pages/login.html');
  await type('#email', 'fresh@example.co'); await type('#password', PASS); await nav(() => page.click('#submit'));
  await A('/pages/terms.html'); await nav(() => page.click('#accept'));
  await A('/pages/profile.html');
});

await step('axe: flow focus screens (the card per stage, home with news, the portal with the feedback box, the job file)', async () => {
  await go('/pages/login.html'); await type('#email', EMAIL); await type('#password', PASS); await nav(() => page.click('#submit'));
  const c3 = (await apiPost('/customers', { full_name: 'ליאור בדוי', phone: '050-555-0101', address: 'הברוש 2, חיפה' })).body;
  const w3 = (await apiPost('/work-orders', { customer_id: c3.id, title: 'תיקון ברז' })).body.id; await apiCall('PATCH', `/work-orders/${w3}`, { status: 'open' });
  const ag = (await apiPost(`/work-orders/${w3}/agreements`, { items: [{ kind: 'part', description: 'ברז', amount: '90.00' }], add_vat: false, is_estimate: true, terms: 'הצעת מחיר' })).body; await apiPost(`/agreements/${ag.id}/submit`, { version: ag.version });
  const t3 = await linkOf(w3); const v3 = await portalGet(t3);
  await portalAsk(t3, 'approved');
  const wait = (ms) => `await new Promise(r=>setTimeout(r,${ms}));`;
  await A(`/pages/customer.html?id=${c3.id}`); await A('/pages/home.html'); await A('/pages/home.html', ['news seen', clickAll('#news-seen') + ';' + wait(500)]);
  await A(`/pages/portal.html#${t3}`);
  await apiPost(`/work-orders/${w3}/complete`); await A(`/pages/customer.html?id=${c3.id}`); await A(`/pages/job.html?id=${w3}`);
  const t4 = await linkOf(w3); await A(`/pages/portal.html#${t4}`); await A(`/pages/portal.html#${t4}`, ['feedback empty error', clickAll('#fb-send') + ';' + wait(300)]);
  await A(`/pages/customer.html?id=${F.customer.id}`); await A(`/pages/job.html?id=${F.wo}`);
});

await step('messaging: the removal page (no token, bad token, success, used token, offline) and the reminders screen says why a message was not sent', async () => {
  const stop = (t) => `/pages/stop.html${t ? '#' + t : ''}`, tok = 'e2eStopToken_123456789', bad = 'x'.repeat(22);
  const press = 'document.querySelector("#stop").click();await new Promise(r=>setTimeout(r,900));';
  await ctl('stoptoken', tok);
  const open = async (t) => { await page.goto('about:blank'); await go(stop(t)); }; // a hash-only change would not reload the page
  await open(''); await waitText('#alert', 'הקישור אינו תקין'); eq(await page.$eval('#content', (n) => n.hidden), true, 'no button without a token');
  await open(bad); await page.click('#stop'); await waitText('#alert', 'הקישור אינו תקין');
  await open(tok); eq(new URL(page.url()).hash, '', 'token removed from the address bar');
  rules.abortApi = true; await page.click('#stop'); await waitText('#alert', 'אין'); rules.abortApi = false; eq(await page.$eval('#content', (n) => n.hidden), false, 'can retry');
  await page.click('#stop'); await waitText('#status', 'ההודעות הופסקו'); await shot('stop-done'); eq((await active()).id === '' && (await active()).tag, 'H1', 'focus on the heading');
  await open(tok); await page.click('#stop'); await waitText('#status', 'כבר הופסקו');
  await page.goto('about:blank'); await A(stop(''));
  for (const [name, t] of [['bad link', bad], ['used link', tok]]) { await page.goto('about:blank'); await A(stop(t), [name, press]); }
  const fresh = 'e2eStopToken_abcdefghi'; await ctl('stoptoken', fresh);
  await page.goto('about:blank'); await A(stop(fresh)); await page.goto('about:blank'); await A(stop(fresh), ['success', press]);
  await ctl('skipped', 'blocked');
  await go('/pages/login.html'); await page.evaluate(() => sessionStorage.clear()); await go('/pages/login.html');
  await type('#email', EMAIL); await type('#password', PASS); await nav(() => page.click('#submit'));
  const sheet = 'document.querySelector(".wk-slot .wk-open").click();await new Promise(r=>setTimeout(r,300));document.querySelector("#d-remind").click();await new Promise(r=>setTimeout(r,900));';
  await A('/pages/appointments.html', ['reminders skipped', sheet]);
  await go('/pages/appointments.html'); await page.waitForSelector('.wk-slot'); await page.evaluate(`(async()=>{${sheet}})()`);
  await waitText('dialog', 'לא נשלחה: אי אפשר לשלוח ללקוח הזה הודעות'); await shot('reminders-skipped');
  has(await text('dialog'), 'לא תישלח: מסרון אליכם עוד לא פעיל', 'a waiting SMS to the professional is not promised'); has(await text('#remind-pro'), 'באימייל', 'the preferences do not promise SMS');
  eq(/blocked|skipped|pending/.test(await text('dialog')), false, 'no raw codes'); eq(/[A-Za-z]{3,}/.test((await text('dialog ul'))), false, 'no English words in the list');
}, 300);

const { text: axeText, total } = report(results);
console.log('\n' + axeText);
if (total) failures.push(`axe: ${total} violations`);

await browser.close();
stop();
console.log(failures.length ? `\nFAILED (${failures.length}):\n - ` + failures.join('\n - ') : '\nAll E2E steps passed.');
process.exit(failures.length ? 1 : 0);
