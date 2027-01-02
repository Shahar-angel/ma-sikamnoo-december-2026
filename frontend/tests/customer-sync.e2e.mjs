// The two sides together (docs/CUSTOMER_SYNC.md), offline: the professional's screens and the customer's phone in two separate browsers,
// against the real backend with the fake Supabase. No test step reloads a page that is waiting for the other side. Usage as customer.e2e.mjs.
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

// ---- the professionals ----
const PASS = 'correct-horse-9';
const ctl = async (what, v) => (await fetch(`${base}/_ctl/${what}/${v}`)).text();
async function professional(email, business) {
  await ctl('adduser', `${email}|${PASS}`);
  const token = await ctl('mint', email);
  const call = async (method, path, body) => {
    const r = await fetch(`${base}/api/v1${path}`, { method, headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) }, body: body && JSON.stringify(body) });
    const data = await r.json();
    if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${JSON.stringify(data)}`);
    return data;
  };
  await call('PUT', '/profile', { full_name: 'בעל מקצוע בדוי', business_name: business, phone: '050-000-1111' });
  const api = {
    call, email,
    customer: (phone = '050-000-2222', name = 'דנה כהן') => call('POST', '/customers', { full_name: name, phone, address: 'הרצל 1, חיפה' }),
    async job(customer, title) {
      const w = await call('POST', '/work-orders', { customer_id: customer.id, title });
      await call('PATCH', `/work-orders/${w.id}`, { status: 'open' });
      return w;
    },
    async estimate(w, amount = '1000.00') {
      const a = await call('POST', `/work-orders/${w.id}/agreements`, { total_amount: amount, terms: 'החלפת ברז' });
      return call('POST', `/agreements/${a.id}/submit`, { version: a.version });
    },
    async change(w, what = 'תוספת ניאגרה') {
      const a = await call('POST', `/work-orders/${w.id}/changes`, { description: what, additional_amount: '100.00' });
      return call('POST', `/changes/${a.id}/submit`, { version: a.version });
    },
    send: (w) => call('POST', `/work-orders/${w.id}/portal-link`),
    invite: async (c) => (await call('POST', `/customers/${c.id}/app/invite`)).invite_url,
    app: (c) => call('GET', `/customers/${c.id}/app`),
  };
  return api;
}
const tokenOf = (url) => url.split('#')[1];
const portal = async (token, method, path, body) => {
  const r = await fetch(`${base}/api/v1${path}`, { method, headers: { 'X-Portal-Token': token, ...(body ? { 'Content-Type': 'application/json' } : {}) }, body: body && JSON.stringify(body) });
  return { status: r.status, data: await r.json() };
};

// ---- two browsers ----
const failures = [], results = [], requested = [];
const eq = (a, b, what) => { if (a !== b) throw new Error(`${what}: expected ${JSON.stringify(b)}, got ${JSON.stringify(a)}`); };
const has = (s, sub, what) => { if (!String(s).includes(sub)) throw new Error(`${what}: ${JSON.stringify(String(s).slice(0, 300))} lacks ${JSON.stringify(sub)}`); };
const lacks = (s, sub, what) => { if (String(s).includes(sub)) throw new Error(`${what}: has ${JSON.stringify(sub)}`); };
const browser = await puppeteer.launch({ executablePath: process.env.A11Y_CHROME || DEFAULT_CHROME, headless: true, args: ['--no-sandbox', '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows'] });
const DESK = { width: 390, height: 780, deviceScaleFactor: 2 };
const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile Safari/604.1';
async function device({ every = 700, iphone = false } = {}) {
  const context = await browser.createBrowserContext(); // its own storage
  const p = await context.newPage();
  await p.setViewport(DESK);
  p.setDefaultTimeout(15000);
  await p.evaluateOnNewDocument((ms, ua) => {
    if (ms) window.MS_REFRESH_MS = ms;
    if (ua) Object.defineProperty(navigator, 'userAgent', { get: () => ua });
    window.__opened = []; window.open = (u) => { window.__opened.push(String(u)); return null; };
    window.__loaded = Math.random(); // a reload would change it
  }, every, iphone ? IPHONE : null);
  p.on('pageerror', (e) => failures.push('pageerror: ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|ERR_/.test(m.text())) failures.push('console error: ' + m.text()); });
  p.on('request', (req) => requested.push(req.url()));
  const go = (path) => p.goto(base + path, { waitUntil: 'networkidle0' });
  const text = (sel) => p.$eval(sel, (n) => n.textContent.trim());
  const waitText = (sel, sub) => p.waitForFunction((s, t) => document.querySelector(s)?.textContent.includes(t), {}, sel, sub);
  const waitGone = (sel, sub) => p.waitForFunction((s, t) => !document.querySelector(s)?.textContent.includes(t), {}, sel, sub);
  const click = async (sel) => { await p.waitForSelector(sel, { visible: true }); await sleep(80); await p.click(sel); };
  const storage = (key) => p.evaluate((k) => JSON.parse(localStorage.getItem(k) || '[]'), key);
  const names = () => p.$$eval('.cust-job', (n) => n.map((x) => x.querySelector('span:nth-child(2)').textContent));
  const still = () => p.evaluate(() => window.__loaded);
  return { p, go, text, waitText, waitGone, click, storage, names, still };
}
async function step(name, fn, limit = 120) {
  const t0 = Date.now();
  try { await Promise.race([fn(), new Promise((_, no) => setTimeout(() => no(new Error('step timed out')), limit * 1000))]); console.log(`ok   [${((Date.now() - t0) / 1000).toFixed(1)}s] ${name}`); }
  catch (e) {
    failures.push(name); console.log('FAIL ' + name + '\n       ' + String(e.message).split('\n')[0] + '\n       ' + (/customer-sync\.e2e\.mjs:\d+:\d+/.exec(e.stack || '') || [''])[0]);
    for (const [who, d] of [['pro', pro], ['customer', cust]]) console.log(`       ${who}: ` + await d.p.evaluate(() => JSON.stringify({ url: location.pathname + location.search, content: document.querySelector('main')?.textContent.slice(0, 300) })).catch(() => '?'));
  }
}
const shot = async (d, name) => { if (SHOTS) { await sleep(150); await d.p.screenshot({ path: join(SHOTS, name + '.png'), fullPage: true }); } };
// axe at 1280, 200% and 320 (it loads the address again), then no sideways scroll at 320
async function axe(d, label, url = d.p.url(), code) {
  results.push(...await check(d.p, url, code && { name: label, code }));
  await d.p.setViewport({ width: 320, height: 640 });
  await sleep(200);
  if (await d.p.evaluate(() => document.documentElement.scrollWidth > innerWidth)) failures.push('sideways scroll at 320: ' + label);
  await shot(d, label.replace(/ /g, '-') + '-320');
  await d.p.setViewport(DESK);
}

const A = await professional('sync-a@example.test', 'אינסטלציה בדויה');
const B = await professional('sync-b@example.test', 'חשמל בדוי');
const F = {};
const pro = await device();
const cust = await device();
await pro.go('/pages/login.html');
await pro.p.type('#email', A.email); await pro.p.type('#password', PASS);
await Promise.all([pro.p.waitForNavigation({ waitUntil: 'networkidle0' }), pro.p.click('#submit')]);
const opened = () => pro.p.evaluate(() => decodeURIComponent(window.__opened.at(-1) || ''));
const INVITE_LINE = 'אפשר להצטרף לאפליקציה (לא חובה)';
const linkIn = (msg, page) => new RegExp(`\\S+/${page}#[A-Za-z0-9_-]{43}`).exec(msg)?.[0];
async function resend() {
  await pro.p.evaluate(() => { window.__opened = []; });
  await pro.click('#resend-estimate');
  await pro.p.waitForFunction(() => window.__opened.length > 0);
  return opened();
}

F.dana = await A.customer();
F.a = await A.job(F.dana, 'נזילה בברז'); await A.estimate(F.a);

await step('the card before joining: "עוד לא הצטרף/ה" and one invitation button; axe', async () => {
  await pro.go(`/pages/customer.html?id=${F.dana.id}`); await pro.p.waitForSelector('#app-invite');
  has(await pro.text('.cust-app'), 'עוד לא הצטרף/ה', 'state'); await shot(pro, 'card-not-joined');
  eq(await pro.p.$('#app-off'), null, 'nothing to cancel before an invitation');
  await axe(pro, 'card not joined');
});

await step('first message: the approval link first, then the invitation line; not a second line anywhere', async () => {
  await pro.go(`/pages/job.html?id=${F.a.id}`); await pro.p.waitForSelector('#resend-estimate');
  const msg = await resend();
  has(msg, INVITE_LINE, 'invite line'); F.first = linkIn(msg, 'portal.html'); F.invite = linkIn(msg, 'join.html');
  if (!F.first || !F.invite) throw new Error('two links expected: ' + msg);
  eq(msg.indexOf(F.first) < msg.indexOf(INVITE_LINE), true, 'approval link first');
});

await step('the link opens as before; nothing is joined by looking at the join page; axe', async () => {
  await cust.go(`/pages/join.html#${tokenOf(F.invite)}`); await cust.p.waitForSelector('#join');
  has(await cust.text('#h1'), 'להצטרף לאפליקציה של אינסטלציה בדויה?', 'question');
  eq((await cust.storage('ms.members')).length, 0, 'not joined'); eq((await A.app(F.dana)).connected_since, null, 'server');
  eq(await cust.p.evaluate(() => location.hash), '', 'token out of the address'); eq(await cust.p.$('#join-ios'), null, 'no iPhone line elsewhere');
  await shot(cust, 'join'); await axe(cust, 'join', `${base}/pages/join.html#${tokenOf(F.invite)}`);
  await axe(cust, 'join dead', `${base}/pages/join.html#${'x'.repeat(43)}`);
});

await step('a press on "הצטרפות": the existing job is there; the professional\'s open card turns to connected by itself', async () => {
  await pro.go(`/pages/customer.html?id=${F.dana.id}`); await pro.p.waitForSelector('#app-invite'); const loaded = await pro.still();
  await cust.go(`/pages/join.html#${tokenOf(F.invite)}`);
  await Promise.all([cust.p.waitForNavigation({ waitUntil: 'networkidle0' }), cust.click('#join')]);
  await cust.p.waitForSelector('.cust-job'); eq((await cust.names()).join(), 'נזילה בברז', 'the job'); has(await cust.text('.cust-job'), 'מחכה לאישור שלכם', 'waiting');
  await pro.waitText('.cust-app', 'מחובר/ת מאז'); has(await pro.text('#app-state'), 'טלפון אחד', 'one phone'); eq(await pro.still(), loaded, 'no reload');
  await shot(cust, 'joined-list'); await shot(pro, 'card-connected');
  await axe(cust, 'joined list'); await axe(pro, 'card connected');
});

await step('the second message has no invitation line', async () => {
  await pro.go(`/pages/job.html?id=${F.a.id}`); await pro.p.waitForSelector('#resend-estimate');
  const msg = await resend(); has(msg, '/portal.html#', 'link'); lacks(msg, INVITE_LINE, 'second'); lacks(msg, 'join.html', 'second');
});

await step('the customer approves: the professional\'s OPEN job page changes by itself', async () => {
  await pro.go(`/pages/job.html?id=${F.a.id}`); await pro.p.waitForSelector('#resend-estimate'); const loaded = await pro.still();
  await cust.click('.cust-job a.item'); await cust.click('#ans-ok'); await cust.waitText('#status', 'התשובה נשלחה');
  await pro.p.waitForFunction(() => !document.querySelector('#resend-estimate'));
  await pro.waitText('#status', 'העמוד התעדכן'); eq(await pro.still(), loaded, 'no reload');
});

await step('a new job sent appears on the open list by itself; a draft never does', async () => {
  await cust.go('/pages/my.html?list=1'); await cust.p.waitForSelector('.cust-job'); const loaded = await cust.still();
  F.b = await A.job(F.dana, 'דוד שמש'); F.draft = await A.job(F.dana, 'טיוטה שלא נשלחה'); await A.estimate(F.b);
  await sleep(1600); eq((await cust.names()).join(), 'נזילה בברז', 'not sent yet');
  await A.send(F.b);
  await cust.waitText('#content', 'דוד שמש'); eq(await cust.still(), loaded, 'no reload');
  eq((await cust.names()).length, 2, 'two jobs'); lacks(await cust.text('#content'), 'טיוטה', 'no draft');
});

await step('the open job page: addition, visit and finish arrive by themselves; the approval on screen is the current one', async () => {
  await cust.click('.cust-job.waiting a.item'); await cust.p.waitForSelector('#ans-ok'); const loaded = await cust.still();
  // what waits for an answer changed under the finger: the old content stays, unanswerable, until the person asks to see the new one
  const label = await cust.text('#ans-ok');
  await A.change(F.b, 'ברז ביטחון'); await cust.p.waitForSelector('#ask-changed'); lacks(await cust.text('.portal-ask'), 'ברז ביטחון', 'not swapped');
  eq(await cust.p.$$eval('#ans-ok, #ans-no', (n) => n.map((b) => b.getAttribute('aria-disabled')).join()), 'true,true', 'both buttons off');
  eq(await cust.text('#ans-ok'), label, 'the sum on the button did not move'); await cust.waitText('#status', 'עודכן');
  await cust.click('#ans-ok'); await sleep(800); eq((await cust.p.$$('#ask-changed')).length, 1, 'a press does nothing');
  await shot(cust, 'ask-changed');
  await cust.click('#ask-show'); await cust.waitText('#content', 'ברז ביטחון'); eq(await cust.p.$('#ask-changed'), null, 'shown');
  eq(await cust.p.$eval('#ans-ok', (b) => b.getAttribute('aria-disabled')), null, 'can be answered again');
  const at = new Date(Date.now() + 3 * 864e5); at.setUTCHours(8, 0, 0, 0);
  await A.call('POST', `/work-orders/${F.b.id}/appointments`, { kind: 'work', starts_at: at.toISOString() }); await cust.click('#ask-show'); await cust.waitText('#content', 'ביקור');
  await cust.click('#ans-ok'); await cust.waitText('#status', 'התשובה נשלחה');
  await A.call('POST', `/work-orders/${F.b.id}/complete`); await cust.waitText('#h1', 'העבודה הסתיימה');
  eq(await cust.still(), loaded, 'no reload');
});

await step('typing is never lost: the customer\'s paste box and the professional\'s text box wait, then update', async () => {
  await cust.go('/pages/my.html?list=1'); await cust.p.waitForSelector('#paste');
  await cust.p.$eval('#paste', (n) => { n.closest('details').open = true; }); await cust.p.type('#paste', 'טקסט באמצע כתיבה');
  F.c = await A.job(F.dana, 'גדר'); await A.send(F.c); await sleep(2500);
  eq(await cust.p.$eval('#paste', (n) => n.value), 'טקסט באמצע כתיבה', 'kept'); lacks(await cust.text('#content'), 'גדר', 'waits');
  await cust.p.$eval('#paste', (n) => { n.value = ''; n.blur(); });
  await cust.waitText('#content', 'גדר'); eq(await cust.p.$eval('#paste', (n) => n.closest('details').open), true, 'the open block stays open');
  await pro.go(`/pages/customer.html?id=${F.dana.id}`); await pro.p.waitForSelector('#typing'); await pro.click('#typing'); await pro.p.type('#say', 'באמצע משפט');
  await A.call('PATCH', `/customers/${F.dana.id}`, { address: 'הגפן 5, חולון' }); await sleep(2500);
  eq(await pro.p.$eval('#say', (n) => n.value), 'באמצע משפט', 'kept'); lacks(await pro.text('main'), 'הגפן 5', 'waits');
});

await step('two professionals with the same phone number: nothing of the other is reachable with the member token', async () => {
  const other = await B.customer('+972-50-000-2222'); F.x = await B.job(other, 'לוח חשמל של ב'); await B.estimate(F.x); await B.send(F.x);
  const [m] = await cust.storage('ms.members');
  const r = await portal(m.token, 'POST', '/portal/sync', { jobs: [F.x.id] });
  eq(r.status, 200, 'sync'); lacks(JSON.stringify(r.data), 'לוח חשמל', 'title'); eq(r.data.jobs.some((j) => j.job === F.x.id), false, 'job');
  eq((await portal(m.token, 'GET', '/portal/app')).status, 404, 'member token opens no job');
  await cust.go('/pages/my.html?list=1'); await cust.p.waitForSelector('.cust-job'); lacks(await cust.text('#content'), 'לוח חשמל', 'screen');
});

await step('the same professional, a second card with the same phone in another format: its job appears too', async () => {
  const second = await A.customer('+972500002222', 'דנה כ'); F.d = await A.job(second, 'מרפסת'); await A.send(F.d);
  await cust.waitText('#content', 'מרפסת');
});

await step('a removed single job stays removed; stopping a job\'s links takes it off the phone', async () => {
  const id = (await cust.storage('ms.jobs')).find((j) => j.job === F.c.id).id;
  await cust.go(`/pages/portal.html?app=${id}`); await cust.click('#rm'); await cust.click('#rm-yes');
  await cust.p.waitForFunction(() => location.pathname === '/pages/my.html'); await cust.p.waitForSelector('.cust-job');
  await sleep(2000); lacks(await cust.text('#content'), 'גדר', 'stays removed');
  await cust.go('/pages/my.html?list=1'); await cust.p.waitForSelector('.cust-job'); lacks(await cust.text('#content'), 'גדר', 'after a load too');
  await A.call('DELETE', `/work-orders/${F.d.id}/portal-link`);
  await cust.waitGone('#content', 'מרפסת');
});

await step('disconnect on the customer card (asked first): the phone loses the jobs; plain links keep working; axe', async () => {
  await pro.go(`/pages/customer.html?id=${F.dana.id}`); await pro.click('#app-off'); await pro.p.waitForSelector('dialog #app-off-yes');
  await shot(pro, 'disconnect-sheet');
  await axe(pro, 'disconnect sheet', undefined, `await new Promise(r=>setTimeout(r,800));document.querySelector('#app-off').click()`);
  await pro.go(`/pages/customer.html?id=${F.dana.id}`); await pro.click('#app-off'); await pro.click('#app-off-yes'); await pro.p.waitForSelector('#app-invite');
  await cust.p.waitForFunction(() => !document.querySelector('.cust-job'));
  eq((await cust.storage('ms.members')).length, 0, 'member gone'); eq((await cust.storage('ms.jobs')).length, 0, 'jobs gone');
  eq((await portal(tokenOf(F.first), 'GET', '/portal')).status, 200, 'the WhatsApp link still works');
});

const joinWith = async (url) => { await cust.go(`/pages/join.html#${tokenOf(url)}`); await Promise.all([cust.p.waitForNavigation({ waitUntil: 'networkidle0' }), cust.click('#join')]); await cust.p.waitForSelector('.cust-job'); };

await step('the invitation button on the card opens WhatsApp with the invitation, and it works', async () => {
  await pro.p.evaluate(() => { window.__opened = []; }); await pro.click('#app-invite'); await pro.p.waitForSelector('.invite-link a');
  const msg = await opened(); has(msg, 'https://wa.me/972500002222', 'to the customer'); has(msg, INVITE_LINE, 'words');
  await joinWith(linkIn(msg, 'join.html'));
});

await step('"יציאה מהאפליקציה" on the phone (asked first) removes the business\'s jobs and ends the joining; axe', async () => {
  await cust.click('.cust-leave button'); await cust.p.waitForSelector('#leave-yes'); await shot(cust, 'leave-sheet');
  await axe(cust, 'leave sheet', undefined, `await new Promise(r=>setTimeout(r,800));document.querySelector('.cust-leave button').click()`);
  await cust.go('/pages/my.html?list=1'); await cust.p.waitForSelector('.cust-job');
  const [m] = await cust.storage('ms.members');
  await cust.click('.cust-leave button'); await cust.click('#leave-yes'); await cust.waitText('#status', 'יצאתם');
  eq((await cust.storage('ms.jobs')).length, 0, 'jobs'); eq((await portal(m.token, 'POST', '/portal/sync', { jobs: [] })).status, 404, 'ended on the server');
  eq((await A.app(F.dana)).connected_since, null, 'the professional sees it');
});

await step('a new phone number ends the joining', async () => {
  await joinWith(await A.invite(F.dana));
  await A.call('PATCH', `/customers/${F.dana.id}`, { phone: '050-999-8888' });
  await cust.p.waitForFunction(() => !document.querySelector('.cust-job'));
  await cust.p.waitForFunction(() => JSON.parse(localStorage.getItem('ms.members') || '[]').length === 0); // the jobs may leave a beat before the sync that drops the joining
  await A.send(F.a); // the new number's jobs are sent again: the old links ended with the old number
});

await step('an expired invitation opens nothing', async () => {
  const url = await A.invite(F.dana); await ctl('expire', F.dana.id);
  await cust.go(`/pages/join.html#${tokenOf(url)}`); await cust.waitText('#content', 'ההזמנה פגה'); eq(await cust.p.$('#join'), null, 'no button');
});

await step('at most five phones: a sixth is refused, the joined ones keep their jobs; the card counts them; an unused invitation can be cancelled', async () => {
  const url = await A.invite(F.dana), tokens = [];
  for (let i = 0; i < 6; i++) tokens.push((await portal(tokenOf(url), 'POST', '/portal/join')).data.token);
  const codes = [];
  for (const t of tokens) codes.push((await portal(t, 'POST', '/portal/sync', { jobs: [] })).status);
  eq(tokens[5], undefined, 'refused'); eq(codes.slice(0, 5).join(), '200,200,200,200,200', 'nobody pushed out');
  await pro.go(`/pages/customer.html?id=${F.dana.id}`); await pro.p.waitForSelector('#app-many');
  has(await pro.text('#app-state'), '5 טלפונים', 'count'); has(await pro.text('#app-many'), 'סוגר את כולם', 'hint');
  await axe(pro, 'card many phones');
  await A.call('DELETE', `/customers/${F.dana.id}/app`);
  await A.invite(F.dana); await pro.go(`/pages/customer.html?id=${F.dana.id}`); await pro.p.waitForSelector('#app-off');
  has(await pro.text('#app-off'), 'ביטול ההזמנה', 'open invitation'); await pro.click('#app-off'); await pro.click('#app-off-yes');
  await pro.waitText('#status', 'ההזמנה בוטלה'); eq((await A.app(F.dana)).invite_open, false, 'ended');
});

await step('iPhone: joining works in Safari, with one line; the same invitation pasted in the installed app joins it; axe', async () => {
  const url = await A.invite(F.dana);
  const safari = await device({ iphone: true }), app = await device({ iphone: true });
  await safari.go(`/pages/join.html#${tokenOf(url)}`); await safari.p.waitForSelector('#join-ios'); has(await safari.text('#join-ios'), 'הוספה למסך הבית', 'how');
  await shot(safari, 'join-iphone'); await axe(safari, 'join iphone', `${base}/pages/join.html#${tokenOf(url)}`);
  await safari.go(`/pages/join.html#${tokenOf(url)}`); await Promise.all([safari.p.waitForNavigation({ waitUntil: 'networkidle0' }), safari.click('#join')]);
  await safari.p.waitForSelector('.cust-job');
  await app.go('/pages/my.html?list=1'); await app.p.waitForSelector('#paste');
  await app.p.$eval('#paste', (n, v) => { n.value = v; }, `היי, הנה ההזמנה: ${url}`);
  await Promise.all([app.p.waitForNavigation({ waitUntil: 'networkidle0' }), app.click('#paste-go')]);
  await app.click('#join'); await app.p.waitForSelector('.cust-job');
  await safari.p.browserContext().close(); await app.p.browserContext().close();
});

await step('the default timing: nothing for a while, and at once on return to the screen', async () => {
  const slow = await device({ every: 0 });
  await slow.go(`/pages/join.html#${tokenOf(await A.invite(F.dana))}`); await Promise.all([slow.p.waitForNavigation({ waitUntil: 'networkidle0' }), slow.click('#join')]);
  await slow.p.waitForSelector('.cust-job'); await slow.p.bringToFront();
  F.e = await A.job(F.dana, 'פרגולה'); await A.send(F.e); await sleep(1500); lacks(await slow.text('#content'), 'פרגולה', 'not every second');
  await slow.p.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await slow.waitText('#content', 'פרגולה');
  await slow.p.browserContext().close();
});

await step('a customer who never joined: the link, its page and its updates as before', async () => {
  const plain = await device();
  const c = await A.customer('052-000-3333', 'משה לוי'); const w = await A.job(c, 'צביעה'); await A.estimate(w); const sent = await A.send(w);
  await plain.go(`/pages/portal.html#${tokenOf(sent.url)}`); await plain.p.waitForSelector('#ans-ok'); const loaded = await plain.still();
  await A.change(w, 'קיר נוסף'); await plain.click('#ask-show'); await plain.waitText('#content', 'קיר נוסף'); eq(await plain.still(), loaded, 'no reload');
  eq((await plain.storage('ms.members')).length, 0, 'not joined'); eq((await plain.storage('ms.jobs')).length, 0, 'nothing saved');
  await plain.p.browserContext().close();
});

await step('no token in any requested address', async () => {
  const hit = requested.find((u) => /[A-Za-z0-9_-]{43}/.test(u.split('#')[0].replace(base, '')));
  eq(hit, undefined, 'address');
});

const { text: axeText, total } = report(results);
console.log('\n' + axeText);
if (total) failures.push(`axe: ${total} violations`);
await browser.close(); stop();
console.log(failures.length ? `\nFAILED (${failures.length}):\n - ` + failures.join('\n - ') : '\nAll customer-sync E2E steps passed.');
process.exit(failures.length ? 1 : 0);
