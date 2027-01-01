// The customer's side of the app (docs/CUSTOMER_APP.md), offline: the real backend and frontend with the fake Supabase (backend/tests/e2e_server.py).
// The professionals act through the API; the customer acts in Chrome. Usage as e2e.mjs (env PYTHON, A11Y_CHROME, SHOTS_DIR).
import { spawn, execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const a11yDir = resolve(here, '../../tools/a11y');
const puppeteer = createRequire(join(a11yDir, 'package.json'))('puppeteer-core');
const { check } = await import(pathToFileURL(join(a11yDir, 'run.mjs')).href);
const { report, DEFAULT_CHROME } = await import(pathToFileURL(join(a11yDir, 'lib.mjs')).href);
const SHOTS = process.env.SHOTS_DIR;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const py = spawn(process.env.PYTHON || 'python', ['-B', '-m', 'tests.e2e_server'], { cwd: resolve(here, '../../backend'), stdio: ['ignore', 'pipe', 'inherit'], env: { ...process.env, E2E_PUSH: '1' } });
const stop = () => { try { if (process.platform === 'win32') execFileSync('taskkill', ['/pid', String(py.pid), '/T', '/F'], { stdio: 'ignore' }); else py.kill(); } catch {} };
process.on('exit', stop);
const base = await new Promise((ok, no) => {
  let buf = '';
  py.stdout.on('data', (d) => { buf += d; const m = buf.match(/READY (http:\/\/\S+)/); if (m) ok(m[1]); });
  py.on('exit', (c) => no(new Error('server exited ' + c)));
  setTimeout(() => no(new Error('server start timeout')), 30000);
});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
for (let i = 0; i < 50; i++) { try { if ((await fetch(base + '/health')).ok) break; } catch {} await sleep(200); }

// ---- the professionals, through the API ----
const ctl = async (what, v) => (await fetch(`${base}/_ctl/${what}/${v}`)).text();
async function professional(email, business) {
  await ctl('adduser', `${email}|correct-horse-9`);
  const token = await ctl('mint', email);
  const call = async (method, path, body) => {
    const r = await fetch(`${base}/api/v1${path}`, { method, headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) }, body: body && JSON.stringify(body) });
    const data = await r.json();
    if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${JSON.stringify(data)}`);
    return data;
  };
  await call('PUT', '/profile', { full_name: 'בעל מקצוע בדוי', business_name: business, phone: '050-000-1111' });
  return {
    call,
    async job(title) {
      const c = await call('POST', '/customers', { full_name: 'דנה כהן', phone: '050-000-2222', address: 'הרצל 1, חיפה' });
      const w = await call('POST', '/work-orders', { customer_id: c.id, title });
      await call('PATCH', `/work-orders/${w.id}`, { status: 'open' });
      return w;
    },
    async estimate(w, amount = '1000.00') {
      const a = await call('POST', `/work-orders/${w.id}/agreements`, { total_amount: amount, terms: 'החלפת ברז' });
      return call('POST', `/agreements/${a.id}/submit`, { version: a.version });
    },
    async change(w) {
      const a = await call('POST', `/work-orders/${w.id}/changes`, { description: 'תוספת ניאגרה', additional_amount: '100.00' });
      return call('POST', `/changes/${a.id}/submit`, { version: a.version });
    },
    link: async (w) => (await call('POST', `/work-orders/${w.id}/portal-link`)).url,
    status: async (w) => (await call('GET', `/work-orders/${w.id}/agreements`)).items.map((a) => a.status).join(),
  };
}
const message = (url) => `היי דנה,\nמחכה לך הצעת מחיר <b>חדשה</b>.\nלאישור: ${url}\nתודה!`;
const tokenOf = (url) => url.split('#')[1];

// ---- the customer's phone ----
const failures = [];
async function step(name, fn, limit = 90) {
  const t0 = Date.now();
  try { await Promise.race([fn(), new Promise((_, no) => setTimeout(() => no(new Error('step timed out')), limit * 1000))]); console.log(`ok   [${((Date.now() - t0) / 1000).toFixed(1)}s] ${name}`); }
  catch (e) {
    failures.push(name); console.log('FAIL ' + name + '\n       ' + String(e.message).split('\n')[0] + '\n       ' + (/customer\.e2e\.mjs:\d+:\d+/.exec(e.stack || '') || [''])[0]);
    console.log('       at ' + await page.evaluate(() => JSON.stringify({ url: location.pathname + location.search, status: document.querySelector('#status')?.textContent, alert: document.querySelector('#alert')?.textContent, content: document.querySelector('main')?.textContent.slice(0, 250) })).catch(() => '?'));
  }
}
const eq = (a, b, what) => { if (a !== b) throw new Error(`${what}: expected ${JSON.stringify(b)}, got ${JSON.stringify(a)}`); };
const has = (s, sub, what) => { if (!String(s).includes(sub)) throw new Error(`${what}: ${JSON.stringify(String(s).slice(0, 300))} lacks ${JSON.stringify(sub)}`); };
const lacks = (s, sub, what) => { if (String(s).includes(sub)) throw new Error(`${what}: has ${JSON.stringify(sub)}`); };

const browser = await puppeteer.launch({ executablePath: process.env.A11Y_CHROME || DEFAULT_CHROME, headless: true, args: ['--no-sandbox'] });
const PHONE = { width: 390, height: 780, deviceScaleFactor: 2 };
const requested = []; // every address the browser asked for: no token may appear in one
const rules = { abort: false, once: new Map() };
let page;
async function phone(setup) {
  const context = await browser.createBrowserContext(); // its own storage: one device
  const p = await context.newPage();
  await p.setViewport(PHONE);
  p.setDefaultTimeout(15000);
  if (setup) await p.evaluateOnNewDocument(setup);
  p.on('pageerror', (e) => failures.push('pageerror: ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|ERR_/.test(m.text())) failures.push('console error: ' + m.text()); });
  await p.setRequestInterception(true);
  p.on('request', (req) => {
    requested.push(req.url());
    const u = new URL(req.url());
    if (u.pathname.startsWith('/api/v1/')) {
      if (rules.abort) return req.abort('internetdisconnected');
      const k = `${req.method()} ${u.pathname}`, r = rules.once.get(k);
      if (r) { rules.once.delete(k); return req.respond({ status: r.status, contentType: 'application/json', body: JSON.stringify(r.body) }); }
    }
    req.continue();
  });
  return p;
}
const go = (path) => page.goto(base + path, { waitUntil: 'networkidle0' });
const text = (sel) => page.$eval(sel, (n) => n.textContent.trim());
const waitText = (sel, sub) => page.waitForFunction((s, t) => document.querySelector(s)?.textContent.includes(t), {}, sel, sub);
const path = () => { const u = new URL(page.url()); return u.pathname + u.search; };
const waitPath = (p) => page.waitForFunction((p) => location.pathname === p, {}, p);
const click = async (sel) => { await page.waitForSelector(sel, { visible: true }); await sleep(80); await page.click(sel); };
const paste = async (value) => { await page.waitForSelector('#paste'); await page.$eval('#paste', (n, v) => { const d = n.closest('details'); if (d) d.open = true; n.value = v; }, value); await click('#paste-go'); }; // with a job saved the box is closed behind "הוספת עבודה"
const store = () => page.evaluate(() => ({ ...localStorage }));
const saved = async () => JSON.parse((await store())['ms.jobs'] || '[]');
const list = async () => { await go('/pages/my.html?list=1'); await page.waitForSelector('#paste'); };
const names = () => page.$$eval('.cust-job .name', (n) => n.map((x) => x.textContent));
const shot = async (name) => { if (SHOTS) { await sleep(150); await page.screenshot({ path: join(SHOTS, name + '.png'), fullPage: true }); } };
const results = [];
// axe at 1280, 200% and 320 on the screen as it is now, then no sideways scroll at 320
async function axe(label, code) {
  const url = page.url();
  results.push(...await check(page, url, code && { name: label, code }));
  await page.setViewport({ width: 320, height: 640 });
  await sleep(150);
  if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) failures.push('sideways scroll at 320: ' + label);
  await page.setViewport(PHONE);
}

const A = await professional('pro-a@example.test', 'אינסטלציה בדויה');
const B = await professional('pro-b@example.test', 'חשמל בדוי');
const F = {};
F.a = await A.job('נזילה <b>בברז</b>'); await A.estimate(F.a); F.aUrl = await A.link(F.a);
F.b = await B.job('החלפת לוח חשמל'); F.bUrl = await B.link(F.b);
page = await phone();

await step('first open: one question, two buttons, no flash of anything else; axe', async () => {
  await go('/pages/start.html'); await page.waitForSelector('#as-pro', { visible: true });
  eq(await page.$$eval('#ask a.btn', (n) => n.length), 2, 'two buttons'); has(await text('#as-customer'), 'אני לקוח', 'customer');
  await shot('start'); await axe('start');
});

await step('"אני לקוח": the empty screen in two lines, no agent, no microphone; remembered on the phone; axe', async () => {
  await click('#as-customer'); await waitPath('/pages/my.html'); await page.waitForSelector('#paste');
  eq((await store())['ms.role'], 'customer', 'role');
  eq(await page.$$eval('.agent-bar, .mic, .mic-btn, [id*=agent]', (n) => n.length), 0, 'no agent, no microphone');
  eq(await page.$eval('.cust-push', (n) => n.hidden), true, 'no notifications card with no job');
  await shot('my-empty'); await axe('my empty');
  await go('/pages/start.html'); await waitPath('/pages/my.html'); eq(path(), '/pages/my.html', 'not asked again');
});

await step('paste: empty, junk, another site, a cut link — refused on the field, nothing saved', async () => {
  await paste(''); await waitText('#paste-err', 'יש להדביק'); eq(await page.evaluate(() => document.activeElement.id), 'paste', 'focus on the field');
  for (const junk of ['שלום <script>alert(1)</script>', `https://evil.example/portal.html#${tokenOf(F.aUrl)}`, F.aUrl.slice(0, -3), tokenOf(F.aUrl)]) {
    await paste(junk); await waitText('#paste-err', 'לא מצאנו כאן קישור'); eq((await saved()).length, 0, junk.slice(0, 20));
  }
  await shot('paste-refused'); await axe('paste refused', `document.querySelector('#paste-go').click()`);
});

await step('paste: a link that opens nothing says so; offline keeps the text', async () => {
  await list(); await paste(`https://portal.example.test/portal.html#${'x'.repeat(43)}`); await waitText('#paste-err', 'הקישור פג תוקף');
  rules.abort = true; await paste(message(F.aUrl)); await waitText('#paste-err', 'אין חיבור לרשת'); has(await page.$eval('#paste', (n) => n.value), 'לאישור', 'text kept'); rules.abort = false;
  eq((await saved()).length, 0, 'nothing saved');
});

await step('paste the whole WhatsApp message: one job, opened directly; the address holds no token; axe', async () => {
  await list(); await paste(message(F.aUrl)); await waitPath('/pages/portal.html'); await page.waitForSelector('#ans-ok');
  const [j] = await saved(); eq(path(), `/pages/portal.html?app=${j.id}`, 'address'); eq(j.token === tokenOf(F.aUrl), false, 'its own token');
  has(await text('#content'), 'אינסטלציה בדויה', 'business'); has(await text('#content'), 'נזילה <b>בברז</b>', 'HTML stays text');
  eq(await page.$('#link-expiry'), null, 'no link expiry in the app'); eq(await page.$('#keep'), null, 'no "save" inside the app');
  eq(await page.$$eval('.mic, .mic-btn, .agent-bar', (n) => n.length), 0, 'no agent, no microphone');
  await shot('app-job-waiting'); await axe('app job waiting');
});

await step('with one job the app opens it directly; "לעבודות שלי" leads to the list (waiting line); axe', async () => {
  await go('/pages/start.html'); await waitPath('/pages/portal.html'); await page.waitForSelector('#back');
  await click('#back'); await waitPath('/pages/my.html'); await page.waitForSelector('.cust-job');
  has(await text('.cust-job .tag'), 'מחכה לאישור שלכם', 'state'); has(await text('.cust-job .what'), 'הצעת מחיר', 'what is asked'); eq(await page.$eval('.cust-job', (n) => n.classList.contains('waiting')), true, 'stands out'); eq(await page.$eval('#paste', (n) => n.closest('details').open), false, 'the paste box is closed'); await shot('my-one-waiting'); await axe('my one job');
});

await step('approve inside the app: the professional sees it; the card says so', async () => {
  await click('.cust-job a.item'); await page.waitForSelector('#ans-ok'); await click('#ans-ok'); await waitText('#status', 'התשובה נשלחה');
  eq(await A.status(F.a), 'approved', 'professional side');
  await shot('app-job-approved'); await list(); has(await text('.cust-job'), 'אין כרגע דבר שמחכה לכם', 'status');
});

await step('two professionals on one phone: two cards, waiting first, never mixed; the same job twice stays one card', async () => {
  await B.estimate(F.b, '2222.00'); await list(); await paste(F.bUrl); await waitText('#status', 'העבודה נוספה');
  eq((await names()).join(), 'חשמל בדוי,אינסטלציה בדויה', 'waiting first');
  await shot('my-two-jobs'); await axe('my two jobs');
  await paste(message(await A.link(F.a))); await waitText('#status', 'העבודה נוספה'); eq((await names()).length, 2, 'still two'); eq((await saved()).length, 2, 'two tokens');
  await click('.cust-job:first-child a.item'); await page.waitForSelector('#ans-ok');
  const t = await text('#content'); has(t, 'חשמל בדוי', 'B'); has(t, '2,222', 'B amount'); lacks(t, 'אינסטלציה', 'no A');
  await go(`/pages/start.html`); await waitPath('/pages/my.html'); await page.waitForSelector('.cust-job'); eq((await names()).length, 2, 'two jobs: the list, not a job');
});

await step('a stale view inside the app: 409, the current content is shown, then approved', async () => {
  await click('.cust-job:first-child a.item'); await page.waitForSelector('#ans-ok');
  await B.change(F.b); await click('#ans-ok'); await waitText('#alert', 'התוכן עודכן בינתיים'); has(await text('#content'), 'תוספת ניאגרה', 'new part');
  await click('#ans-ok'); await waitText('#status', 'התשובה נשלחה');
});

await step('offline and a foreign 404: an error with retry, nothing is deleted', async () => {
  await list(); rules.abort = true; await page.goto(base + '/pages/my.html?list=1'); await waitText('#content', 'אין חיבור לרשת'); eq((await saved()).length, 2, 'kept'); await shot('my-offline');
  rules.abort = false; await click('#content .state .btn'); await page.waitForSelector('.cust-job');
  rules.once.set('GET /api/v1/portal/app', { status: 404, body: { message: 'Application not found' } });
  await page.goto(base + '/pages/my.html?list=1'); await page.waitForSelector('#content .state'); eq((await saved()).length, 2, 'a server that is not ours deletes nothing');
});

await step('remove from the phone: asks first; "no" keeps; "yes" removes here and ends the token on the server; axe', async () => {
  await list(); const before = await saved();
  eq(await page.$('.cust-job .link'), null, 'nothing to remove on the list');
  const openFirst = async () => { await click('.cust-job:first-child a.item'); await page.waitForSelector('#rm'); };
  await openFirst(); await click('#rm'); await page.waitForSelector('dialog'); await shot('remove-sheet'); await click('#rm-no'); await page.waitForFunction(() => !document.querySelector('dialog')); eq((await saved()).length, 2, 'kept');
  await click('#rm'); rules.abort = true; await click('#rm-yes'); await waitText('.sheet-live-alert', 'אין חיבור'); eq((await saved()).length, 2, 'offline: kept'); rules.abort = false;
  await click('#rm-yes'); await waitPath('/pages/my.html'); await waitText('#status', 'הוסרה'); eq((await saved()).length, 1, 'removed');
  const after = await saved(), removed = before.find((j) => !after.some((k) => k.id === j.id));
  eq((await fetch(`${base}/api/v1/portal/app`, { headers: { 'X-Portal-Token': removed.token } })).status, 404, 'ended on the server');
  eq((await fetch(`${base}/api/v1/portal`, { headers: { 'X-Portal-Token': tokenOf(F.bUrl) } })).status, 200, 'the WhatsApp link still works');
});

await step('a revoked job: dropped quietly with one line, from the list and from an old notification; axe', async () => {
  const [j] = await saved();
  await A.call('DELETE', `/work-orders/${F.a.id}/portal-link`); await B.call('DELETE', `/work-orders/${F.b.id}/portal-link`);
  await go(`/pages/portal.html?app=${j.id}`); await waitPath('/pages/my.html'); await waitText('#status', 'כבר לא זמינה'); eq((await saved()).length, 0, 'dropped');
  await shot('my-gone'); await axe('my gone');
  await go(`/pages/portal.html?app=${j.id}`); await waitPath('/pages/my.html'); await page.waitForSelector('#paste'); // removed already: just the list
});

await step('an expired job is dropped; a finished job stays and says so', async () => {
  F.c = await A.job('תיקון דוד'); await paste(await A.link(F.c)); await waitPath('/pages/portal.html'); await page.waitForSelector('#back');
  await ctl('expire', F.c.id); await list().catch(() => {}); await waitText('#status', 'כבר לא זמינה'); eq((await saved()).length, 0, 'expired');
  F.d = await A.job('פתיחת סתימה'); await A.call('POST', `/work-orders/${F.d.id}/complete`);
  await paste(await A.link(F.d)); await waitPath('/pages/portal.html'); await waitText('#h1', 'העבודה הסתיימה'); await shot('app-job-finished');
  await list(); has(await text('.cust-job'), 'העבודה הסתיימה', 'card');
});

await step('change of side: "אני בעל מקצוע" goes to the login; "אני לקוח" comes back; the jobs stay', async () => {
  await click('#to-pro'); await waitPath('/pages/login.html'); eq((await store())['ms.role'], 'pro', 'role');
  await page.waitForSelector('a[href$="as=customer"]'); await shot('login-change-side'); await axe('login');
  await go('/pages/start.html'); await waitPath('/pages/login.html');
  await go('/pages/login.html'); await click('a[href$="as=customer"]'); await waitPath('/pages/portal.html'); eq((await saved()).length, 1, 'job kept');
});

await step('a signed-in professional on the same phone: never asked; both sides live; nothing signed out', async () => {
  await go('/pages/login.html'); await page.evaluate(() => localStorage.removeItem('ms.role'));
  await page.type('#email', 'pro-a@example.test'); await page.type('#password', 'correct-horse-9'); await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle0' }), page.click('#submit')]);
  eq((await store())['ms.role'], 'pro', 'signing in chooses the side');
  await page.evaluate(() => localStorage.removeItem('ms.role')); await go('/pages/start.html'); await waitPath('/pages/home.html'); // signed in, nothing stored: still not asked
  await go('/pages/start.html?as=customer'); await waitPath('/pages/portal.html'); await page.waitForSelector('#back');
  eq(await page.evaluate(() => !!sessionStorage.getItem('ms.session')), true, 'still signed in');
  await go('/pages/start.html?as=pro'); await waitPath('/pages/home.html');
});

await step('the WhatsApp link without the app is unchanged, plus one quiet "save" line that never changes a professional\'s side; axe', async () => {
  F.e = await A.job('צביעה'); await A.estimate(F.e, '500.00'); F.eUrl = await A.link(F.e);
  await page.goto('about:blank'); await go(`/pages/portal.html#${tokenOf(F.eUrl)}`); await page.waitForSelector('#ans-ok');
  eq(path(), '/pages/portal.html', 'token out of the address'); await page.waitForSelector('#link-expiry'); eq(await page.$('#back'), null, 'no app navigation');
  has(await text('#keep'), 'לשמור באפליקציה', 'line'); eq((await store())['ms.role'], 'pro', 'opening asked and changed nothing'); await shot('link-keep'); await axe('link with save line', undefined);
  await page.goto('about:blank'); await go(`/pages/portal.html#${tokenOf(F.eUrl)}`); await click('#keep'); await waitText('.keep-line', 'נשמר באפליקציה');
  eq((await store())['ms.role'], 'pro', 'role kept'); eq((await saved()).length, 2, 'saved'); await shot('link-kept');
  await click('#ans-ok'); await waitText('#status', 'התשובה נשלחה'); has(await text('.keep-line'), 'נשמר', 'after the answer too');
});

await step('iPhone: a link in Safari offers to copy it, with one line about pasting in the app; notifications need the home screen', async () => {
  const first = page;
  page = await phone(() => { Object.defineProperty(navigator, 'userAgent', { get: () => 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile Safari/604.1' }); window.__copied = ''; navigator.clipboard && (navigator.clipboard.writeText = async (t) => { window.__copied = t; }); });
  await go(`/pages/portal.html#${tokenOf(F.eUrl)}`); await page.waitForSelector('#keep');
  has(await text('#keep'), 'העתקת הקישור', 'copy'); has(await text('.keep-line'), 'מדביקים אותו שם', 'how');
  await click('#keep'); await waitText('#status', 'הקישור הועתק'); eq(await page.evaluate(() => window.__copied), `${base}/pages/portal.html#${tokenOf(F.eUrl)}`, 'copied');
  await shot('iphone-copy'); await axe('iphone link');
  await go('/pages/start.html?as=customer'); await waitPath('/pages/my.html'); await page.waitForSelector('.cust-install:not([hidden])'); has(await text('.cust-install'), 'הוספה למסך הבית', 'install line');
  await paste(`x ${base}/pages/portal.html#${tokenOf(F.eUrl)}`); await waitPath('/pages/portal.html'); await page.waitForSelector('.cust-push:not([hidden])');
  has(await text('.cust-push'), 'רק אחרי הוספת האפליקציה למסך הבית', 'iphone notifications'); eq(await page.$eval('#cpush', (n) => n.hidden), true, 'no button');
  await list(); await shot('iphone-my'); await axe('iphone my');
  await page.browserContext().close(); page = first;
});

await step('the install line: only when offered, dismissed for good', async () => {
  await list(); eq(await page.$eval('.cust-install', (n) => n.hidden), true, 'nothing offered, nothing shown');
  const offer = () => page.evaluate(() => { const e = new Event('beforeinstallprompt'); e.prompt = async () => {}; dispatchEvent(e); });
  await offer(); await page.waitForSelector('#inst-yes', { visible: true }); await shot('install-offer'); await axe('install offer', `const e=new Event('beforeinstallprompt');e.prompt=async()=>{};dispatchEvent(e)`);
  await list(); await offer(); await click('#inst-no'); await list(); await offer(); eq(await page.$eval('.cust-install', (n) => n.hidden), true, 'gone for good');
});

// a phone with a scripted browser permission and push subscription; the server's sending is real, its push service recorded
const pushPhone = (answer) => phone(`(() => {
  let perm = localStorage.getItem('__perm') || 'default'; window.__asked = 0;
  window.Notification = { get permission() { return perm; }, requestPermission: async () => { window.__asked++; perm = '${answer}'; localStorage.setItem('__perm', perm); return perm; } };
  const b64 = (u) => btoa(String.fromCharCode(...u)).replace(/\\+/g, '-').replace(/\\//g, '_').replace(/=+$/, '');
  window.__keys = crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']).then((k) => crypto.subtle.exportKey('raw', k.publicKey));
  const sub = async () => { const p = b64(new Uint8Array(await window.__keys)); return { toJSON: () => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/e2e-customer-phone', keys: { p256dh: p, auth: b64(new Uint8Array(16)) } }), unsubscribe: async () => true }; };
  const reg = { pushManager: { getSubscription: async () => null, subscribe: sub } };
  Object.defineProperty(navigator, 'serviceWorker', { value: { register: async () => reg, ready: Promise.resolve(reg), addEventListener() {} } });
  window.PushManager = window.PushManager || function () {};
})()`);
const pushed = async () => JSON.parse(await ctl('pushed', 'x')).length;

await step('notifications refused: asked only after the press, nothing sent, the page says so', async () => {
  const first = page; page = await pushPhone('denied');
  F.f = await A.job('איטום'); await go('/pages/start.html?as=customer'); await paste(await A.link(F.f)); await waitPath('/pages/portal.html'); await page.waitForSelector('#cpush', { visible: true });
  eq(await page.evaluate(() => window.__asked), 0, 'never asked by itself'); await click('#cpush'); await waitText('#alert', 'חסם התראות'); eq(await page.evaluate(() => window.__asked), 1, 'once');
  await shot('push-refused'); await A.change(F.f); await sleep(500); eq(await pushed(), 0, 'nothing sent');
  await page.browserContext().close(); page = first;
});

await step('notifications allowed: sent when something waits; off; a job added later is covered; an ended token gets nothing; axe', async () => {
  const first = page; page = await pushPhone('granted');
  F.g = await A.job('גבס'); await go('/pages/start.html?as=customer'); await paste(await A.link(F.g)); await waitPath('/pages/portal.html'); await page.waitForSelector('#cpush', { visible: true });
  await shot('push-off'); await click('#cpush'); await waitText('#status', 'ההתראות פועלות'); await shot('push-on'); has(await text('#cpush'), 'לכבות', 'switch');
  await axe('push card', undefined);
  await A.estimate(F.g); await sleep(300); eq(await pushed(), 0, 'saved is not sent'); await A.link(F.g); await sleep(700); eq(await pushed(), 1, 'one push on the send press');
  await list(); await page.waitForSelector('#cpush', { visible: true }); await click('#cpush'); await waitText('#status', 'כבויות'); await A.change(F.g); await A.link(F.g); await sleep(700); eq(await pushed(), 1, 'off: nothing');
  await click('#cpush'); await waitText('#status', 'ההתראות פועלות');
  F.h = await B.job('תאורה'); await paste(await B.link(F.h)); await waitText('#status', 'העבודה נוספה'); await B.change(F.h); await B.link(F.h); await sleep(700); eq(await pushed(), 2, 'the new job is covered');
  await B.call('DELETE', `/work-orders/${F.h.id}/portal-link`); await B.change(F.h); await B.link(F.h); await sleep(700); eq(await pushed(), 2, 'ended: nothing');
  await page.browserContext().close(); page = first;
});

await step('no token in any requested address, in session storage or anywhere in local storage but the jobs list', async () => {
  const tokens = (await saved()).map((j) => j.token);
  if (!tokens.length) throw new Error('no saved job to check');
  for (const t of tokens) {
    const hit = requested.find((u) => u.split('#')[0].includes(t)); eq(hit, undefined, 'token in a request address');
    for (const [k, v] of Object.entries(await store())) if (k !== 'ms.jobs') lacks(v, t, k);
    lacks(await page.evaluate(() => JSON.stringify({ ...sessionStorage })), t, 'sessionStorage');
  }
});

await step('privacy page says what stays on the customer\'s phone; axe', async () => {
  await go('/pages/privacy.html'); has(await text('main'), 'הסרה מהטלפון', 'privacy'); await axe('privacy');
});

const { text: axeText, total } = report(results);
console.log('\n' + axeText);
if (total) failures.push(`axe: ${total} violations`);
await browser.close(); stop();
console.log(failures.length ? `\nFAILED (${failures.length}):\n - ` + failures.join('\n - ') : '\nAll customer E2E steps passed.');
process.exit(failures.length ? 1 : 0);
