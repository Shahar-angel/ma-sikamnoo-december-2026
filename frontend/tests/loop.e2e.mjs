// The whole loop (docs/LAUNCH_ROUND.md F): the professional and the customer side by side in two browsers, through every stage.
// For each stage: what the customer got (WhatsApp text and page), the answer coming back to a screen that stayed open, and what that screen puts first.
// Offline: the real backend and frontend with the fake Supabase. Usage as e2e.mjs (env PYTHON, A11Y_CHROME, SHOTS_DIR). The filled table is printed at the end.
import { spawn, execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const a11yDir = resolve(here, '../../tools/a11y');
const puppeteer = createRequire(join(a11yDir, 'package.json'))('puppeteer-core');
const { DEFAULT_CHROME } = await import('../../tools/a11y/lib.mjs');
const SHOTS = process.env.SHOTS_DIR;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const py = spawn(process.env.PYTHON || 'python', ['-B', '-m', 'tests.e2e_server'], { cwd: resolve(here, '../../backend'), stdio: ['ignore', 'pipe', 'inherit'] });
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
const ctl = async (what, v) => (await fetch(`${base}/_ctl/${what}/${v}`)).text();

const browser = await puppeteer.launch({ executablePath: process.env.A11Y_CHROME || DEFAULT_CHROME, headless: true, args: ['--no-sandbox'] });
const failures = [], table = [];
async function phone(name) {
  const p = await (await browser.createBrowserContext()).newPage();
  await p.setViewport({ width: 390, height: 780, deviceScaleFactor: 2 });
  p.setDefaultTimeout(15000);
  await p.evaluateOnNewDocument(() => { window.__opened = []; window.open = (u) => { window.__opened.push(String(u)); return null; }; });
  p.on('pageerror', (e) => failures.push(`${name} pageerror: ${e.message}`));
  return p;
}
const go = (p, path) => p.goto(base + path, { waitUntil: 'networkidle0' });
const text = (p, sel = '#content') => p.$eval(sel, (n) => n.textContent.replace(/\s+/g, ' ').trim());
const waitText = (p, sub, sel = '#content') => p.waitForFunction((s, t) => document.querySelector(s)?.textContent.includes(t), {}, sel, sub);
const click = async (p, sel) => { await p.waitForSelector(sel, { visible: true }); await sleep(60); await p.click(sel); };
const set = (p, sel, v) => p.$eval(sel, (n, v) => { n.value = v; n.dispatchEvent(new Event('input', { bubbles: true })); n.dispatchEvent(new Event('change', { bubbles: true })); }, v);
const shot = async (p, name) => { if (SHOTS) { await sleep(150); await p.screenshot({ path: join(SHOTS, name + '.png'), fullPage: true }); } };
const has = (s, sub, what) => { if (!String(s).includes(sub)) throw new Error(`${what}: ${JSON.stringify(String(s).slice(0, 400))} lacks ${JSON.stringify(sub)}`); };
const closeSheet = async (p) => { await p.keyboard.press('Escape'); await p.waitForFunction(() => !document.querySelector('dialog')); };
// the screen was left open; the person comes back to it (no reload): that is when it asks the server again
const comeBack = (p) => p.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
async function step(name, fn) {
  const t0 = Date.now();
  try { await fn(); console.log(`ok   [${((Date.now() - t0) / 1000).toFixed(1)}s] ${name}`); }
  catch (e) { failures.push(name); console.log(`FAIL ${name}\n       ${String(e.message).split('\n')[0]}\n       ${(/loop\.e2e\.mjs:\d+:\d+/.exec(e.stack || '') || [''])[0]}`); }
}

// ---- the professional ----
const pro = await phone('pro'), desk = await phone('pro home'), cust = await phone('customer');
const MAIL = 'loop@example.test', PASS = 'correct-horse-9';
await ctl('adduser', `${MAIL}|${PASS}`);
const token = await ctl('mint', MAIL);
const call = async (method, path, body) => {
  const r = await fetch(`${base}/api/v1${path}`, { method, headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) }, body: body && JSON.stringify(body) });
  const data = await r.json();
  if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${JSON.stringify(data)}`);
  return data;
};
await call('PUT', '/profile', { full_name: 'בעל מקצוע בדוי', business_name: 'אינסטלציה בדויה', phone: '050-000-1111' });
for (const p of [pro, desk]) {
  await go(p, '/pages/login.html'); await p.type('#email', MAIL); await p.type('#password', PASS);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }), p.click('#submit')]);
}

const day = (n) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Jerusalem' }).format(new Date(Date.now() + n * 864e5));
const c = await call('POST', '/customers', { full_name: 'דנה כהן', phone: '050-000-2222', address: 'הרצל 1, חיפה' });
const w = await call('POST', '/work-orders', { customer_id: c.id, title: 'נזילה מתחת לכיור', address: 'הרצל 1, חיפה' });
await call('PATCH', `/work-orders/${w.id}`, { status: 'open' });
const jobPage = `/pages/job.html?id=${w.id}`;

// what the customer got: the WhatsApp text the press opened, then the page behind its link
async function sent(p) {
  await p.waitForFunction(() => window.__opened.length > 0);
  const url = await p.evaluate(() => window.__opened.pop());
  const msg = decodeURIComponent(url.split('text=')[1] || '');
  has(url, 'https://wa.me/972500002222', 'to the customer');
  const token = /#([A-Za-z0-9_-]{43})/.exec(msg)?.[1];
  if (!token) throw new Error('no link in the message: ' + msg);
  return { msg, token };
}
async function opens(token) { await go(cust, '/pages/my.html?list=1'); await go(cust, '/pages/portal.html#' + token); await cust.waitForSelector('#content .card'); return text(cust); }
async function answers(yes) { await click(cust, yes ? '#ans-ok' : '#ans-no'); await waitText(cust, 'התשובה נשלחה', '#status'); }
// what the screen puts first under its head: the first headed block that is on screen
const first = async (p) => p.$eval('#content', (n) => [...n.querySelectorAll('h2')].filter((h) => h.offsetParent && !h.closest('details')).slice(0, 2).map((h) => h.textContent.replace(/\s+/g, ' ').trim()).join(' / ') || '-');
const guide = async (p) => p.evaluate(() => document.querySelector('#agent-guide-text')?.textContent.trim() || '-');
const row = async (stage, got, back, p = pro) => table.push([stage, got, back, await first(p), await guide(p)]);

await step('inquiry: the job page says what is missing and offers the visit; nothing went to the customer', async () => {
  await go(pro, jobPage); await pro.waitForSelector('#set-visit');
  // said once: the visit is the card's own button, so no "missing" line repeats it; and no "earlier stages" on the first one
  if ((await text(pro)).includes('חסר להמשך')) throw new Error('the gap line repeats the main button');
  if (await pro.$('#prev-stages')) throw new Error('earlier stages on the first stage');
  await shot(pro, 'loop-inquiry');
  await row('פנייה', 'כלום (עוד לא נשלח)', '-');
});

await step('diagnosis: time, fee and note are sent; the customer sees them and approves; the open job page shows it', async () => {
  await click(pro, '#set-visit'); await pro.waitForSelector('dialog[open] #sv-date');
  await set(pro, '#sv-date', day(1)); await set(pro, '#sv-time', '10:00'); await set(pro, '#sv-note', 'להביא סולם');
  await click(pro, '#sv-fee-pay1'); await set(pro, '#sv-fee-amt', '100');
  await click(pro, '#sv-go');
  const m = await sent(pro); await closeSheet(pro);
  for (const x of ['ביקור אבחון', '10:00', 'הרצל 1', '118']) has(m.msg, x, 'message');
  const page = await opens(m.token);
  for (const x of ['ביקור אבחון', '10:00', '118', 'מאשר/ת']) has(page, x, 'customer page');
  await shot(cust, 'loop-diagnosis-customer');
  await waitText(pro, 'ממתין ללקוח');
  await answers(true); await comeBack(pro); await waitText(pro, 'הלקוח אישר');
  await shot(pro, 'loop-diagnosis-approved');
  await row('אבחון', 'הודעה ודף: מועד, כתובת, עלות הביקור', 'אושר; בתיק בלי רענון');
});

let estimate;
await step('estimate: lines, VAT and total are sent; the customer declines; the job page says so first; fixed, sent again and approved', async () => {
  estimate = await call('POST', `/work-orders/${w.id}/agreements`, { items: [{ kind: 'part', description: 'סיפון', amount: '200.00' }, { kind: 'labor', description: 'החלפה', amount: '300.00' }], add_vat: true, is_estimate: true, terms: 'החלפת סיפון' });
  await go(pro, jobPage); await click(pro, '#next-estimate').catch(() => {});
  await click(pro, '#es-send');
  let m = await sent(pro);
  for (const x of ['סיפון', 'החלפה', '590']) has(m.msg, x, 'message');
  let page = await opens(m.token);
  for (const x of ['סיפון', '590', 'לא מאשר/ת']) has(page, x, 'customer page');
  await shot(cust, 'loop-estimate-customer');
  await go(pro, jobPage); await go(desk, '/pages/home.html'); await desk.waitForSelector('.sum-line');
  has(await text(desk, '.sum-line'), '590', 'home: money that waits');
  await answers(false); await comeBack(pro); await waitText(pro, 'לא אישר');
  await comeBack(desk); await waitText(desk, 'דנה כהן', '#content');
  // the refusal is said once at home: in "מחכה לכם", above the news, which does not repeat it, nor a message on top
  if ((await text(desk, '#status')).includes('דחה')) throw new Error('the refusal is written again on top');
  await desk.waitForFunction(() => { const m = document.querySelector('.mine-card'), n = document.querySelector('.card.news'); return m && !m.hidden && m.textContent.includes('דנה כהן') && (!n || n.hidden); });
  if (!(await desk.$eval('#content', (c) => Boolean(c.querySelector('.sum-line').compareDocumentPosition(c.querySelector('.mine-card')) & 4 && c.querySelector('.mine-card').compareDocumentPosition(c.querySelector('.card.news')) & 4)))) throw new Error('order: counters, what waits, news');
  if (!(await pro.$eval('#es-edit', (e) => Boolean(e.compareDocumentPosition(document.querySelector('#es-send')) & 4)))) throw new Error('the main button is not first');
  // one way to write money and VAT, on both sides
  for (const [pg, who] of [[pro, 'professional'], [cust, 'customer']]) { const t = await text(pg); if (/\d\.00(?!\d)/.test(t)) throw new Error(`${who}: .00 in ${t.match(/.{0,100}\d\.00(?!\d).{0,40}/)[0]}`); has(t, '18%', who + ' vat'); }
  await shot(pro, 'loop-estimate-declined'); await shot(desk, 'loop-home-declined');
  await row('הצעה: נדחתה', 'הודעה ודף: שורות, מע"מ, סה"כ', 'לא אושר; בתיק ובבית בלי רענון');
  await click(pro, '#es-send'); m = await sent(pro);
  await opens(m.token); await answers(true); await comeBack(pro); await waitText(pro, 'הלקוח אישר את הצעת המחיר');
  await row('הצעה: תוקנה ואושרה', 'אותה הצעה בהודעה ובדף', 'אושרה; בתיק בלי רענון');
});

await step('work: the time is sent and approved; the week shows the visit', async () => {
  await click(pro, '#set-visit'); await pro.waitForSelector('dialog[open] #sv-date');
  await set(pro, '#sv-date', day(2)); await set(pro, '#sv-time', '09:00'); await click(pro, '#sv-go');
  const m = await sent(pro); await closeSheet(pro);
  has(m.msg, '09:00', 'message');
  await go(desk, '/pages/appointments.html'); await desk.waitForSelector('#wk-waiting');
  has(await opens(m.token), '09:00', 'customer page');
  await answers(true); await comeBack(pro); await comeBack(desk); await desk.waitForFunction(() => !document.querySelector('#wk-waiting'));
  await waitText(desk, 'דנה כהן');
  await shot(desk, 'loop-week');
  await row('עבודה', 'הודעה ודף: מועד העבודה', 'אושר; בתיק וב"השבוע שלי" בלי רענון');
});

await step('move: a new time is sent; the customer declines it; the notice and one press fix it', async () => {
  await go(pro, jobPage);
  const a = (await call('GET', `/work-orders/${w.id}/appointments`)).items.find((x) => x.kind === 'work' && x.status === 'confirmed');
  await pro.$eval(`#move-${a.id}`, (n) => { for (let d = n.closest('details'); d; d = d.parentElement.closest('details')) d.open = true; });
  await click(pro, `#move-${a.id}`); await pro.waitForSelector('dialog[open] #rs-date');
  await set(pro, '#rs-date', day(3)); await set(pro, '#rs-time', '12:00'); await click(pro, '#rs-save');
  let m = await sent(pro); await closeSheet(pro);
  has(m.msg, '12:00', 'message'); has(await opens(m.token), '12:00', 'customer page');
  await answers(false); await comeBack(pro); await waitText(pro, 'הלקוח לא אישר');
  await shot(pro, 'loop-move-declined');
  await row('הזזה: נדחתה', 'הודעה ודף: המועד החדש', 'לא אושר; הודעה בראש התיק');
  await click(pro, '#fix-send'); await pro.waitForSelector('dialog[open] #fx-date');
  await set(pro, '#fx-date', day(4)); await set(pro, '#fx-time', '08:00'); await click(pro, '#fx-send');
  m = await sent(pro); await closeSheet(pro);
  await opens(m.token); await answers(true); await comeBack(pro); await pro.waitForFunction(() => !document.querySelector('.job-notice'));
});

await step('addition: sent with its price, approved, and the money on home grows', async () => {
  const ch = await call('POST', `/work-orders/${w.id}/changes`, { description: 'החלפת ברז', items: [{ kind: 'part', description: 'ברז', amount: '100.00' }], add_vat: true });
  await call('POST', `/changes/${ch.id}/submit`, { version: ch.version });
  await go(pro, jobPage); await click(pro, `#wait-${ch.id}-again`);
  const m = await sent(pro);
  for (const x of ['ברז', '118']) has(m.msg, x, 'message');
  has(await opens(m.token), '118', 'customer page');
  await answers(true); await comeBack(pro); await waitText(pro, 'הלקוח אישר את התוספת');
  await go(desk, '/pages/home.html'); await waitText(desk, '708', '.sum-line');
  await row('תוספת', 'הודעה ודף: התוספת ומחירה', 'אושרה; בתיק בלי רענון, ובסכום בבית');
});

await step('cancel: an addition that waits is cancelled and leaves the customer\'s page', async () => {
  const ch = await call('POST', `/work-orders/${w.id}/changes`, { description: 'תוספת לביטול', items: [{ kind: 'part', description: 'אטם', amount: '10.00' }], add_vat: true });
  await call('POST', `/changes/${ch.id}/submit`, { version: ch.version });
  await go(pro, jobPage); await click(pro, `#wait-${ch.id}-again`); const m = await sent(pro);
  has(await opens(m.token), 'תוספת לביטול', 'there before');
  await click(pro, `#wait-${ch.id}-cancel`); await click(pro, `#wait-${ch.id}-cancel-yes`);
  await pro.waitForFunction(() => !document.querySelector('.waiting-card'));
  await opens(m.token);
  if (await cust.$('#ans-ok')) throw new Error('a cancelled addition can still be answered');
  await row('ביטול', 'הדף כבר לא מבקש אישור', 'נעלם מהתיק');
});

await step('finish: the summary and the final bill reach the customer; the board files the job under done', async () => {
  await call('PATCH', `/work-orders/${w.id}`, { status: 'in_progress' });
  await call('POST', `/work-orders/${w.id}/complete`);
  await go(pro, jobPage); has(await text(pro), 'סיכום העבודה', 'the summary is asked for');
  await click(pro, '#gap-summary'); await pro.waitForSelector('dialog[open] #fi-say');
  await closeSheet(pro);
  await call('POST', `/work-orders/${w.id}/completion-summary`, { text: 'הוחלפו הסיפון והברז' });
  await go(pro, jobPage); await click(pro, '#resend-summary');
  const m = await sent(pro);
  has(m.msg, '708', 'final sum in the message'); has(await opens(m.token), '708', 'customer page'); has(await text(cust), 'הוחלפו הסיפון והברז', 'summary');
  await shot(cust, 'loop-finish-customer'); await shot(pro, 'loop-finish');
  await go(desk, '/pages/customers.html?tab=done'); has(await text(desk), 'דנה כהן', 'under done');
  await row('סיום', 'הודעה ודף: סיכום וחשבון סופי', 'העבודה ב"הסתיימו"');
});

await step('variants: diagnosis visits off goes straight to the estimate; a second job of the same customer stays separate', async () => {
  await call('PUT', '/profile', { full_name: 'בעל מקצוע בדוי', business_name: 'אינסטלציה בדויה', phone: '050-000-1111', diagnosis_enabled: false });
  const w2 = await call('POST', '/work-orders', { customer_id: c.id, title: 'דוד שמש' });
  await call('PATCH', `/work-orders/${w2.id}`, { status: 'open' });
  await go(pro, `/pages/job.html?id=${w2.id}`); await pro.waitForSelector('#next-estimate');
  const t = await text(pro);
  if (t.includes('ביקור אבחון')) throw new Error('a diagnosis visit is offered though it is off');
  if (t.includes('שורות ומחירים')) throw new Error('the estimate is the main button, not said again');
  await row('בלי אבחון, לפני הצעה', 'כלום', '-');
  const a = await call('POST', `/work-orders/${w2.id}/agreements`, { items: [{ kind: 'labor', description: 'דוד', amount: '400.00' }], add_vat: true, is_estimate: true, terms: 'דוד' });
  await go(pro, `/pages/job.html?id=${w2.id}`); await click(pro, '#next-estimate').catch(() => {}); await click(pro, '#es-send');
  const m = await sent(pro), page = await opens(m.token);
  has(page, '472', 'the second job'); if (page.includes('סיפון')) throw new Error('the first job leaked into the second'); if (!a.id) throw new Error('no estimate');
});

await step('variant: nothing was answered and the link expired: the customer is told, the professional can send again', async () => {
  const w2 = (await call('GET', '/work-orders')).items.find((x) => x.title === 'דוד שמש');
  await go(pro, `/pages/job.html?id=${w2.id}`); await click(pro, '#resend-estimate'); const m = await sent(pro);
  await ctl('expire', w2.id);
  await go(cust, '/pages/my.html?list=1'); await go(cust, '/pages/portal.html#' + m.token); await waitText(cust, 'פג תוקף');
  await go(pro, `/pages/job.html?id=${w2.id}`); await click(pro, '#resend-estimate'); const again = (await sent(pro)).token; await opens(again);
  has(await text(cust), '472', 'the new link works');
  // the professional ends every link from the job page: the customer's page stops
  await go(pro, `/pages/job.html?id=${w2.id}`);
  await pro.waitForSelector('#stop-links'); await pro.$eval('#stop-links', (b) => { b.closest('details').open = true; });
  await click(pro, '#stop-links'); await click(pro, '#stop-links-yes'); await waitText(pro, 'הקישורים בוטלו', '#status');
  await go(cust, '/pages/my.html?list=1'); await go(cust, '/pages/portal.html#' + again); await waitText(cust, 'פג תוקף');
});

console.log('\n| שלב | מה הלקוח קיבל | התשובה חזרה | מה המסך שם ראשון | שורת ההנחיה |\n|---|---|---|---|---|');
for (const r of table) console.log(`| ${r.join(' | ')} |`);
await browser.close();
stop();
console.log(failures.length ? `\nFAILED (${failures.length}):\n - ${failures.join('\n - ')}` : '\nloop: all steps passed');
process.exit(failures.length ? 1 : 0);
