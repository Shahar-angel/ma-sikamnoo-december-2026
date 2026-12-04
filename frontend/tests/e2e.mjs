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
async function step(name, fn) {
  try { await fn(); console.log('ok   ' + name); } catch (e) { failures.push(name); console.log('FAIL ' + name + '\n       ' + String(e.message).split('\n')[0]); }
}
const eq = (a, b, what) => { if (a !== b) throw new Error(`${what}: expected ${JSON.stringify(b)}, got ${JSON.stringify(a)}`); };
const has = (s, sub, what) => { if (!String(s).includes(sub)) throw new Error(`${what}: ${JSON.stringify(s)} lacks ${JSON.stringify(sub)}`); };

const browser = await puppeteer.launch({ executablePath: process.env.A11Y_CHROME || DEFAULT_CHROME, headless: true, args: ['--no-sandbox'] });
const page = await browser.newPage();
const PHONE = { width: 375, height: 700, deviceScaleFactor: 1 };
await page.setViewport(PHONE);
page.on('pageerror', (e) => failures.push('pageerror: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|ERR_/.test(m.text())) failures.push('console error: ' + m.text()); });

// request rules: abort the API (offline), or answer one request with a canned response
const rules = { abortApi: false, once: new Map() };
await page.setRequestInterception(true);
page.on('request', (req) => {
  const u = new URL(req.url());
  if (u.pathname.startsWith('/api/v1/')) {
    if (rules.abortApi) return req.abort('internetdisconnected');
    const k = `${req.method()} ${u.pathname}`;
    if (rules.once.has(k)) { const r = rules.once.get(k); rules.once.delete(k); return req.respond({ status: r.status, contentType: 'application/json', body: JSON.stringify(r.body) }); }
  }
  req.continue();
});

if (process.env.E2E_DEBUG) page.on('response', async (r) => { if (r.url().includes('/api/v1/')) console.log('  api', r.request().method(), r.status(), (await r.text().catch(() => '')).slice(0, 200)); });
const go = (path) => page.goto(base + path, { waitUntil: 'networkidle0' });
const text = (sel) => page.$eval(sel, (n) => n.textContent.trim());
const waitText = (sel, sub, ms = 8000) => page.waitForFunction((s, t) => document.querySelector(s)?.textContent.includes(t), { timeout: ms }, sel, sub);
const type = async (sel, v) => { await page.$eval(sel, (n) => { n.value = ''; }); if (v) await page.type(sel, v); };
const nav = (fn) => Promise.all([page.waitForNavigation({ waitUntil: 'networkidle0' }), fn()]);
const path = () => new URL(page.url()).pathname;
const ctl = async (what, v) => (await fetch(`${base}/_ctl/${what}/${v}`)).text();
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

await step('signup: short password, then success lands on the profile (first login)', async () => {
  await go('/pages/signup.html'); await shot('signup');
  await page.type('#email', EMAIL); await page.type('#password', '123'); await page.click('#submit');
  has(await text('#password-err'), 'לפחות 8 תווים', 'short password'); eq((await active()).id, 'password', 'focus');
  await type('#password', PASS);
  await nav(() => page.click('#submit'));
  eq(path(), '/pages/profile.html', 'path');
});

await step('profile first login: welcome, validation, HTML kept as text, saves and goes home', async () => {
  await page.waitForSelector('#form:not([hidden])');
  has(await text('#status'), 'ברוכים הבאים', 'welcome'); await shot('profile-first');
  await page.click('#submit'); eq(await text('#full_name-err'), 'יש להזין שם מלא', 'name required'); eq((await active()).id, 'full_name', 'focus');
  await type('#full_name', HTML_NAME); await type('#phone', 'abc'); await page.click('#submit');
  has(await text('#phone-err'), 'אינו תקין', 'phone'); eq((await active()).id, 'phone', 'focus');
  await type('#phone', '050-123 4567'); await type('#business_name', '<img src=x onerror=alert(1)>');
  await nav(() => page.click('#submit'));
  eq(path(), '/pages/home.html', 'path');
  await waitText('#h1', 'דנה');
  eq(await text('#h1'), 'שלום ' + HTML_NAME, 'h1 literal text');
  eq(await page.$$eval('#h1 *, #content b, #content img', (n) => n.length), 0, 'no injected elements');
  await shot('home');
});

await step('storage: session in sessionStorage only, no password, no tokens in localStorage', async () => {
  const s = await store();
  if (s.includes(PASS)) throw new Error('password found in storage');
  eq(await page.evaluate(() => Object.keys(localStorage).length), 0, 'localStorage keys');
  has(s, 'refresh_token', 'session');
});

await step('no-scroll at 375x700 and no sideways scroll at 320 (home, profile)', async () => {
  for (const p of ['/pages/home.html', '/pages/profile.html']) {
    await go(p); await page.waitForSelector('#content:empty, #content p');
    let o = await overflow(); if (o.v > 0 || o.h > 0) throw new Error(`${p} 375x700 overflow ${JSON.stringify(o)}`);
    await page.setViewport({ width: 320, height: 640, deviceScaleFactor: 1 }); o = await overflow();
    if (o.h > 0) throw new Error(`${p} 320 horizontal overflow ${o.h}`);
    await page.setViewport(PHONE);
  }
});

await step('no-scroll at 375x700 on the login pages', async () => {
  for (const p of ['/pages/login.html', '/pages/signup.html', '/pages/forgot.html']) {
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
  for (let i = 0; i < 7; i++) { await page.keyboard.press('Tab'); order.push(await active()); }
  eq(order.map((o) => o.id || o.text).join('|'), 'דלג לתוכן|email|password|submit|הרשמה|שכחתי סיסמה|הצהרת נגישות', 'tab order');
  for (const o of order) if (o.outline !== '3px' || o.style === 'none') throw new Error('focus not visible on ' + (o.id || o.text) + ' ' + o.outline + ' ' + o.style);
  await page.keyboard.down('Shift'); for (let i = 0; i < 5; i++) await page.keyboard.press('Tab'); await page.keyboard.up('Shift');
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
  eq((await active()).id, 'h1', 'focus moved to the heading after retry');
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
  await nav(() => page.click('#signout'));
  eq(path(), '/pages/login.html', 'path'); eq(await page.evaluate(() => sessionStorage.getItem('ms.session')), null, 'cleared');
  has(await ctl('calls', 0), 'POST logout scope=local', 'logout call');
  await go('/pages/profile.html'); eq(path(), '/pages/login.html', 'guarded');
});

await step('sign out with an expired access token: refresh first, then logout, then cleared', async () => {
  await go('/pages/login.html'); await type('#email', EMAIL); await type('#password', PASS); await nav(() => page.click('#submit'));
  await page.evaluate(() => { const s = JSON.parse(sessionStorage['ms.session']); s.expires_at = 1; sessionStorage['ms.session'] = JSON.stringify(s); });
  await nav(() => page.click('#signout'));
  eq(await page.evaluate(() => sessionStorage.getItem('ms.session')), null, 'cleared');
  const calls = (await ctl('calls', 0)).split(String.fromCharCode(10)); const last = calls.length - 1;
  has(calls[last], 'POST logout', 'last call'); has(calls[last - 1], 'refresh_token', 'refresh just before logout');
});

await step('signup with e-mail confirmation: message, login blocked until confirmed', async () => {
  await ctl('autoconfirm', 0);
  await go('/pages/signup.html'); await type('#email', 'new@example.co'); await type('#password', PASS); await page.click('#submit');
  await waitText('#status', 'שלחנו אליכם הודעה');
  await go('/pages/login.html'); await type('#email', 'new@example.co'); await type('#password', PASS); await page.click('#submit');
  await waitText('#email-err, #alert', 'האימייל עדיין לא אושר');
  await ctl('confirm', 1); await ctl('autoconfirm', 1);
});

await step('signup with an existing e-mail: message on the e-mail field', async () => {
  await go('/pages/signup.html'); await type('#email', EMAIL); await type('#password', PASS); await page.click('#submit');
  await waitText('#email-err', 'כבר קיים חשבון'); eq((await active()).id, 'email', 'focus');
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

// ---------- axe on every page and state, at 1280 / 200% / 320 ----------
const results = [];
const A = async (target, state) => { results.push(...await check(page, base + target, state && { name: state[0], code: state[1] })); await page.setViewport(PHONE); };
const clickAll = (sel) => `document.querySelector(${JSON.stringify(sel)}).click()`;
const fill = (sel, v) => `{const n=document.querySelector(${JSON.stringify(sel)});n.value=${JSON.stringify(v)};}`;

await step('axe: public pages and their states', async () => {
  await page.evaluate(() => sessionStorage.clear());
  await A('/pages/login.html');
  await A('/pages/login.html', ['empty-submit errors', clickAll('#submit')]);
  await A('/pages/login.html', ['wrong password', fill('#email', EMAIL) + fill('#password', 'bad-bad-bad') + clickAll('#submit') + ';await new Promise(r=>setTimeout(r,800))']);
  await A('/pages/signup.html');
  await A('/pages/signup.html', ['errors', fill('#email', 'x') + clickAll('#submit')]);
  await A('/pages/forgot.html');
  await A('/pages/forgot.html', ['sent', fill('#email', EMAIL) + clickAll('#submit') + ';await new Promise(r=>setTimeout(r,800))']);
  await A('/pages/accessibility.html');
});

await step('axe: component fixtures (mic, card, receipt, choice, states, sheet, field error)', async () => {
  await A('/fixtures/components.html');
  await A('/fixtures/components.html', ['sheet open', clickAll('#sheet-open')]);
  await A('/fixtures/components.html', ['field error', clickAll('#bad')]);
  await A('/fixtures/components.html', ['mic pressed', clickAll('#mic')]);
});

await step('axe: signed-in pages and states', async () => {
  await go('/pages/login.html'); await type('#email', EMAIL); await type('#password', PASS); await nav(() => page.click('#submit'));
  await A('/pages/home.html');
  await A('/pages/profile.html');
  await A('/pages/profile.html', ['errors', fill('#full_name', '') + fill('#phone', 'zz') + clickAll('#submit')]);
  await A('/pages/profile.html', ['sheet open', clickAll('#why')]);
  rules.abortApi = true;
  await A('/pages/home.html'); await A('/pages/profile.html');
  rules.abortApi = false;
  // first login (no profile yet)
  await page.evaluate(() => sessionStorage.clear()); await go('/pages/signup.html');
  await type('#email', 'fresh@example.co'); await type('#password', PASS); await nav(() => page.click('#submit'));
  await A('/pages/profile.html');
});

const { text: axeText, total } = report(results);
console.log('\n' + axeText);
if (total) failures.push(`axe: ${total} violations`);

await browser.close();
stop();
console.log(failures.length ? `\nFAILED (${failures.length}):\n - ` + failures.join('\n - ') : '\nAll E2E steps passed.');
process.exit(failures.length ? 1 : 0);
