// Headless run over a BUILT demo (node demo/build.mjs <outdir> --base=...): serves it under its sub-path like GitHub Pages does,
// walks the 7-step flow as the professional and as the customer, fails on any console error or failed request, runs axe (WCAG 2.1 A+AA)
// on the landing and the main screens at 1280 and 320, and saves the README screenshots to docs/images/demo-*.png (env DEMO_SHOTS_DIR to change).
// Usage: node demo/test.mjs [outdir]   (env: A11Y_CHROME = chrome path; needs `npm ci` in tools/a11y)
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { mkdirSync, readFileSync, existsSync, statSync } from 'node:fs';
import { dirname, extname, join, normalize, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '..');
const a11yDir = join(root, 'tools/a11y');
const out = resolve(process.argv[2] || join(root, '_site'));
const SHOTS = resolve(process.env.DEMO_SHOTS_DIR || join(root, 'docs/images'));
const puppeteer = createRequire(join(a11yDir, 'package.json'))('puppeteer-core');
const axeSrc = readFileSync(createRequire(join(a11yDir, 'package.json')).resolve('axe-core/axe.min.js'), 'utf8');
const { TAGS, DEFAULT_CHROME } = await import(pathToFileURL(join(a11yDir, 'lib.mjs')).href);
const cfg = JSON.parse(readFileSync(join(out, 'config.js'), 'utf8').match(/MS_CONFIG=(\{.*\});/s)[1]);
const BASE = cfg.base;
mkdirSync(SHOTS, { recursive: true });

// ---- a tiny static server under the Pages sub-path ----
const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.json': 'application/json' };
const server = createServer((req, res) => {
  let p = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  if (!p.startsWith(BASE + '/')) { res.writeHead(404); return res.end('not found'); }
  p = p.slice(BASE.length);
  const file = normalize(join(out, p.endsWith('/') ? p + 'index.html' : p));
  if (!file.startsWith(out) || !existsSync(file) || !statSync(file).isFile()) { res.writeHead(404); return res.end('not found'); }
  res.writeHead(200, { 'Content-Type': MIME[extname(file)] || 'application/octet-stream' });
  res.end(readFileSync(file));
});
await new Promise((ok) => server.listen(0, '127.0.0.1', ok));
const ORIGIN = `http://127.0.0.1:${server.address().port}`;
const url = (path) => `${ORIGIN}${BASE}${path}`;

// ---- runner ----
const failures = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const eq = (a, b, what) => { if (a !== b) throw new Error(`${what}: expected ${JSON.stringify(b)}, got ${JSON.stringify(a)}`); };
const has = (s, sub, what) => { if (!String(s).includes(sub)) throw new Error(`${what}: ${JSON.stringify(String(s).slice(0, 200))} lacks ${JSON.stringify(sub)}`); };
const results = [];
async function step(name, fn, limit = 60) {
  const t0 = Date.now();
  try { await Promise.race([fn(), new Promise((_, no) => setTimeout(() => no(new Error(`timed out after ${limit}s`)), limit * 1000))]); results.push(true); console.log(`ok   [${((Date.now() - t0) / 1000).toFixed(1)}s] ${name}`); }
  catch (e) { results.push(false); failures.push(name); console.log(`FAIL ${name}\n       ${String(e.message).split('\n')[0]}`);
    try { console.log('       at ' + await page.evaluate(() => `${location.pathname} | ${document.querySelector('#alert')?.textContent} | ${document.querySelector('#status')?.textContent} | ${document.querySelector('#content')?.textContent.slice(0, 150)}`)); } catch { /* page gone */ } }
}

const browser = await puppeteer.launch({ executablePath: process.env.A11Y_CHROME || DEFAULT_CHROME, headless: true, args: ['--no-sandbox'] });
const page = await browser.newPage();
const PHONE = { width: 390, height: 780, deviceScaleFactor: 2 };
await page.setViewport(PHONE);
page.setDefaultTimeout(15000);
page.on('pageerror', (e) => failures.push('pageerror: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') failures.push('console error: ' + m.text()); });
page.on('requestfailed', (r) => failures.push(`request failed: ${r.url()} ${r.failure()?.errorText}`));
page.on('response', (r) => { if (r.status() >= 400) failures.push(`HTTP ${r.status()}: ${r.url()}`); });
if (process.env.NAVLOG) page.on('framenavigated', (f) => f === page.mainFrame() && console.log('   NAV', f.url()));
page.on('dialog', (d) => { failures.push('browser dialog: ' + d.message()); d.dismiss(); });

const go = (path) => page.goto(url(path), { waitUntil: 'networkidle0' });
const text = (sel) => page.$eval(sel, (n) => n.textContent.trim());
const body = () => page.evaluate(() => document.body.innerText);
const waitText = (sel, sub, ms = 10000) => page.waitForFunction((s, t) => document.querySelector(s)?.textContent.includes(t), { timeout: ms }, sel, sub);
const waitBody = (sub, ms = 10000) => page.waitForFunction((t) => document.body.innerText.includes(t), { timeout: ms }, sub);
const path = () => new URL(page.url()).pathname.slice(BASE.length);
const type = async (sel, v) => { await page.$eval(sel, (n) => { n.value = ''; }); await page.type(sel, v); };
const settle = () => sleep(350);
const shot = async (name) => { await page.setViewport(PHONE); await page.evaluate(() => scrollTo(0, 0)); await settle(); await page.screenshot({ path: join(SHOTS, `demo-${name}.png`) }); };
const noOverflow = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
// axe on the screen as it is now, at 1280 and 320 (+ no horizontal scroll at 320); then back to the phone view
async function a11y(label) {
  for (const [w, h] of [[1280, 800], [320, 640]]) {
    await page.setViewport({ width: w, height: h, deviceScaleFactor: 1 }); await sleep(200);
    await page.evaluate(axeSrc);
    const r = await page.evaluate((tags) => axe.run(document, { runOnly: { type: 'tag', values: tags } }), TAGS);
    if (r.violations.length) failures.push(`a11y ${label} @${w}: ` + r.violations.map((v) => `${v.id} (${v.nodes.map((n) => n.target.join(' ')).slice(0, 3).join('; ')})`).join(', '));
    if (w === 320 && !(await noOverflow())) failures.push(`overflow ${label} @320`);
  }
  await page.setViewport(PHONE); await sleep(150);
}
const SENTENCE = 'דנה כהן, נזילה בברז במטבח, ברז 200 עבודה 150, מגיע מחר בעשר';

// ---------- the flow ----------
await step('landing: pitch, two entries, reset, 7 steps; a11y', async () => {
  await go('/');
  has(await text('h1'), 'בלי ויכוחים', 'h1');
  eq(await page.$$eval('.try li', (n) => n.length), 7, 'steps');
  has(await text('.demo-bar'), 'דמו', 'ribbon');
  has(await text('.note'), 'נתונים בדויים', 'note'); has(await text('.note'), 'תשובות קבועות', 'note'); has(await text('.note'), 'שום דבר לא נשמר', 'note');
  eq(await page.$$eval('a.btn.big', (n) => n.length), 2, 'two entry buttons');
  await shot('landing'); await a11y('landing');
});

await step('professional entry: home with today\'s visits and "חדש מהלקוחות"', async () => {
  await page.click('#enter-pro'); await page.waitForFunction(() => location.pathname.endsWith('/pages/home.html'));
  await waitText('#h1', 'שלום אבי מנשה');
  await page.waitForSelector('#today-h'); await page.waitForSelector('#news-h');
  const visits = await page.$$eval('.today-card ul.list li', (n) => n.length);
  if (visits < 3) throw new Error('expected 3 visits today, got ' + visits);
  has(await body(), 'נועה ברק', 'news'); has(await text('#news-h'), 'חדש מהלקוחות', 'news');
  eq(await page.$$eval('.demo-bar', (n) => n.length), 1, 'one ribbon');
  await shot('home'); await a11y('home');
});

await step('edge: empty sentence, then HTML in the sentence stays text', async () => {
  await page.click('#typing'); await page.waitForSelector('#say');
  await page.click('#say-go'); await waitText('#say-err', 'יש לכתוב');
  await type('#say', '<b>x</b> <img src=x onerror=alert(1)> נזילה בברז גדול מאוד');
  await page.click('#say-go'); await page.waitForSelector('#yes');
  eq(await page.$$eval('.card.ai img, .card.ai b', (n) => n.length), 0, 'no injected elements');
  await page.click('#fix'); await page.waitForSelector('#say');
});

await step('mic button: recording replaced by a short note; WhatsApp-free typing still works', async () => {
  await page.waitForSelector('#say-mic'); await page.click('#say-mic'); await waitText('.demo-mic-note', 'בדמו – הקלידו');
});

await step('AI card: the flagship sentence gives a proper opening card; a11y', async () => {
  await type('#say', SENTENCE); await page.click('#say-go'); await page.waitForSelector('#yes');
  eq(await page.$eval('#f-name', (n) => n.value), 'דנה כהן', 'name'); eq(await page.$eval('#f-title', (n) => n.value), 'נזילה בברז במטבח', 'title');
  eq(await page.$eval('#f-i0-amt', (n) => n.value), '200.00', 'part'); eq(await page.$eval('#f-i1-amt', (n) => n.value), '150.00', 'labor');
  if (!(await page.$eval('#o-date', (n) => n.value))) throw new Error('the visit date is empty');
  has(await text('.card.ai'), 'הסוכן הבין – עוד לא אושר', 'card tag');
  await shot('ai-card'); await a11y('ai card');
});

await step('"נכון" -> same customer -> open the job (no WhatsApp yet)', async () => {
  await page.click('#yes'); await page.waitForFunction(() => location.pathname.endsWith('/open.html'));
  await page.waitForSelector('#same-0'); has(await text('#same-q'), 'אותו לקוח', 'twin question'); await a11y('open: who');
  await page.click('#same-0'); await page.waitForSelector('#go2');
  has(await body(), '₪200', 'item shown'); await a11y('open: summary');
  if (await page.$eval('#wa', (n) => n.checked)) await page.click('#wa'); // send it from the card instead (step 4)
  await page.click('#go2'); await waitText('#h1', 'העבודה נפתחה');
  has(await text('#content'), 'הצעת המחיר נשמרה כטיוטה', 'draft saved'); await a11y('open: done');
});

await step('customer card: stage line, one next step; a11y', async () => {
  await page.evaluate(() => [...document.querySelectorAll('a')].find((a) => a.textContent.includes('לכרטיס הלקוח')).click());
  await page.waitForFunction(() => location.pathname.endsWith('/customer.html')); await page.waitForSelector('ol.stages');
  eq(await page.$eval('ol.stages [aria-current=step]', (n) => n.textContent.replace(/\s+/g, ' ')).then((s) => s.includes('הצעה')), true, 'current stage = הצעה');
  await page.waitForSelector('#es-send'); has(await text('#h1'), 'דנה כהן', 'customer'); await shot('customer-card'); await a11y('customer card');
});

let portalUrl = '';
await step('send the estimate: the message is shown, WhatsApp is not opened; a11y', async () => {
  await page.click('#es-send'); await page.waitForSelector('#demo-wa[open]');
  const msg = await text('.demo-wa-text'); has(msg, 'דנה', 'message addressed'); has(msg, '₪413', 'total in message'); has(msg, '/pages/portal.html#', 'portal link');
  portalUrl = await page.$eval('#demo-wa a.btn.primary', (a) => a.href); await a11y('whatsapp panel');
});

await step('customer portal: visit + estimate, confirm step, "מאשר/ת"; a11y', async () => {
  await Promise.all([page.waitForFunction(() => location.pathname.endsWith('/portal.html')), page.click('#demo-wa a.btn.primary')]);
  await page.waitForSelector('[id^=dec-ok-]'); has(await text('#h1'), 'תודה שפנית', 'headline');
  has(await body(), 'הצעת מחיר', 'estimate'); has(await body(), '₪413', 'total'); await shot('portal-estimate'); await a11y('portal estimate');
  await page.click('[id^=ok-]'); await waitText('#status', 'התשובה נשלחה'); await page.waitForSelector('[id^=dec-ok-]');
  await page.click('[id^=dec-ok-]'); await page.waitForSelector('[id^=cf-][id$=-yes]');
  has(await text('[id^=cf-]'), 'לאשר הצעה על ₪413', 'confirm question'); await a11y('portal confirm');
  await page.click('[id^=cf-][id$=-yes]'); await page.waitForSelector('.portal-bill'); eq(await page.$$eval('[id^=dec-ok-]', (n) => n.length), 0, 'no more question');
});

await step('back at the professional: the job moved to the work stage, the decision is in the news', async () => {
  await page.evaluate(() => [...document.querySelectorAll('.demo-bar a')].find((a) => a.textContent.includes('חזרה לבעל המקצוע')).click());
  await page.waitForFunction(() => location.pathname.endsWith('/home.html')); await page.waitForSelector('#news-h');
  await page.waitForFunction(() => [...document.querySelectorAll('.news a.item')].some((a) => a.textContent.includes('דנה כהן')));
  has(await text('.news'), 'דנה כהן', 'news item'); has(await text('.news'), 'הלקוח אישר', 'approval in news');
  await page.evaluate(() => document.querySelector('.news a.item').click());
  await page.waitForFunction(() => location.pathname.endsWith('/customer.html')); await page.waitForSelector('ol.stages');
  has(await page.$eval('ol.stages [aria-current=step]', (n) => n.textContent), 'עבודה', 'stage moved to עבודה');
  has(await text('#now-h'), 'ההצעה אושרה', 'work stage heading'); await page.waitForSelector('#start-work'); await a11y('customer card: work stage');
});

await step('start the work, finish with a summary: the final bill; a11y', async () => {
  await page.click('#start-work'); await page.waitForSelector('#st-go');
  if (await page.$eval('#st-wa', (n) => n.checked)) await page.click('#st-wa');
  await page.click('#st-go'); await waitBody('✓ העבודה בביצוע'); await page.keyboard.press('Escape');
  await waitText('#now-h', 'בביצוע'); await page.waitForSelector('#next-finish');
  await page.click('#next-finish'); await page.waitForSelector('#fi-say');
  await type('#fi-say', 'החלפתי ברז, בדקתי, אין נזילה'); await page.click('#fi-calc'); await page.waitForSelector('#fi-save');
  if (await page.$eval('#fi-wa', (n) => n.checked)) await page.click('#fi-wa');
  await a11y('finish sheet'); await page.click('#fi-save'); await waitBody('✓ העבודה הושלמה');
  has(await body(), '₪413', 'bill total'); await page.keyboard.press('Escape');
  await waitText('#now-h', 'העבודה הסתיימה'); await page.waitForSelector('#resend-summary'); await a11y('customer card: done');
});

await step('the customer sees the final bill; a11y', async () => {
  await page.click('#resend-summary'); await page.waitForSelector('#demo-wa[open]'); has(await text('.demo-wa-text'), '₪413', 'bill in message');
  await Promise.all([page.waitForFunction(() => location.pathname.endsWith('/portal.html')), page.click('#demo-wa a.btn.primary')]);
  await waitText('#h1', 'תודה שבחרת בנו'); has(await body(), 'החשבון הסופי', 'final bill'); has(await body(), '₪413', 'total'); has(await body(), 'בדקתי', 'summary');
  await shot('final-bill'); await a11y('portal final bill');
  await type('#fb-text', 'שירות מצוין <b>תודה</b>'); await page.click('#fb-send'); await waitBody('✓ תודה! המשוב נשלח');
});

await step('seeded entries: the estimate link from the landing; the finished job with a bill', async () => {
  await go('/'); await page.click('#reset'); await waitText('#reset-status', 'התחיל מחדש');
  eq(await page.evaluate(() => sessionStorage.length), 0, 'state cleared');
  await Promise.all([page.waitForFunction(() => location.pathname.endsWith('/portal.html')), page.click('#enter-customer')]);
  await page.waitForSelector('[id^=dec-ok-]'); has(await body(), '₪', 'estimate shown');
  await go('/'); await go(`/pages/portal.html#${cfg.demoTokens.bill}`); await waitText('#h1', 'תודה שבחרת בנו'); has(await body(), 'החשבון הסופי', 'seeded final bill');
});

await step('a new customer by typing, WhatsApp left on: the opening message is shown at the end', async () => {
  await go('/'); await page.click('#enter-pro'); await page.waitForFunction(() => location.pathname.endsWith('/home.html')); await page.waitForSelector('#typing');
  await page.click('#typing'); await type('#say', 'גיל בן דוד, 050-000-3333, ברז דולף במקלחת, ברז 120 עבודה 80, מחרתיים בתשע'); await page.click('#say-go'); await page.waitForSelector('#yes');
  eq(await page.$eval('#f-phone', (n) => n.value), '050-000-3333', 'phone'); await page.click('#yes');
  await page.waitForFunction(() => location.pathname.endsWith('/open.html')); await page.waitForSelector('#who99'); await page.click('#who99');
  await type('#c-addr', 'הרצל 3, חיפה'); await page.click('#go1'); await page.waitForSelector('#go2');
  await page.click('#go2'); await page.waitForSelector('#demo-wa[open]');
  has(await text('.demo-wa-text'), 'גיל בן דוד', 'addressed'); has(await text('.demo-wa-text'), '₪236', 'estimate total in the opening message'); has(await text('.demo-wa-text'), '/pages/portal.html#', 'link');
  await page.click('#demo-wa .btn.secondary'); await waitText('#h1', 'העבודה נפתחה'); has(await text('#content'), 'הצעת המחיר נשלחה ללקוח לאישור', 'submitted with the opening');
});

await step('outside the flow: polite "בדמו לא זמין", nothing breaks (addition, lookup)', async () => {
  await go('/'); await page.click('#enter-pro'); await page.waitForFunction(() => location.pathname.endsWith('/home.html')); await page.waitForSelector('#typing');
  await page.click('#typing'); await type('#say', 'מה המצב אצל דנה כהן'); await page.click('#say-go'); await waitBody('בדמו לא זמין');
  await go('/pages/customers.html?q=' + encodeURIComponent('אורי')); await page.waitForSelector('#results a.item');
  await page.click('#results a.item'); await page.waitForSelector('#next-change');
  await page.click('#next-change'); await page.waitForSelector('#ch-say'); await type('#ch-say', 'תוספת 50 לצינור'); await page.click('#ch-calc'); await waitBody('בדמו לא זמין');
  await page.keyboard.press('Escape');
});

await step('the job screen of a finished job', async () => {
  await page.goto('about:blank'); await go('/pages/customers.html'); await page.waitForSelector('#results a.item');
  await Promise.all([page.waitForFunction(() => location.pathname.endsWith('/customer.html')), page.evaluate(() => document.querySelector('#results a.item').click())]);
  await page.waitForSelector('#full-file');
  await Promise.all([page.waitForFunction(() => location.pathname.endsWith('/job.html')), page.click('#full-file')]);
  await page.waitForSelector('#h1'); await settle(); await shot('job'); await a11y('job');
});

await step('other screens load: customers, appointments, profile, an old link', async () => {
  await page.goto('about:blank'); await go('/pages/customers.html'); await page.waitForSelector('#results a.item'); has(await body(), 'הלקוחות האחרונים', 'customers'); await shot('customers'); await a11y('customers');
  await go('/pages/appointments.html'); await page.waitForSelector('ul[aria-label="הפגישות הקרובות"] li'); has(await body(), 'נועה ברק', 'appointments'); await shot('appointments'); await a11y('appointments');
  await go('/pages/profile.html'); await page.waitForSelector('#form:not([hidden])'); has(await page.$eval('#full_name', (n) => n.value), 'אבי מנשה', 'profile'); await shot('profile'); await a11y('profile');
  await go('/'); await go('/pages/portal.html#' + 'z'.repeat(43)); await waitBody('הקישור פג תוקף');
  await go('/'); await go('/pages/portal.html#short'); await waitBody('הקישור פג תוקף');
});

await step('the agent: a labelled sample conversation (new customer, topic jump, "נכון", a press), no microphone request, nothing leaves the browser', async () => {
  const outside = [];
  const watch = (r) => { if (!r.url().startsWith(ORIGIN) && !r.url().startsWith('data:')) outside.push(r.url()); };
  page.on('request', watch);
  await go('/'); await page.click('#reset'); await page.click('#enter-agent'); await page.waitForFunction(() => location.pathname.endsWith('/home.html'));
  await page.waitForSelector('#mic'); await shot('home'); await page.click('#mic');
  await page.waitForSelector('#demo-say'); has(await text('.demo-sim'), 'הדגמה: שיחה לדוגמה', 'label');
  await page.waitForFunction(() => document.querySelector('.agent-frame')?.contentDocument?.querySelector('#mic'));
  const screen = () => page.frames().find((f) => f !== page.mainFrame());
  const inFrame = (sel) => page.waitForFunction((s) => document.querySelector('.agent-frame')?.contentDocument?.querySelector(s), {}, sel);
  const say = async () => { await page.waitForSelector('#demo-say:not([aria-disabled])'); await page.click('#demo-say'); };
  await say(); await inFrame('.agent-card [data-yes]'); await settle(); await shot('agent-card');
  await say(); await inFrame('ul[aria-label="הפגישות הקרובות"] li'); await inFrame('.agent-card');
  await say(); await inFrame('ol.stages'); await settle();
  await say(); await inFrame('.agent-card[data-card="sim-estimate"] [data-yes]'); await page.waitForSelector('#demo-note'); has(await text('#demo-note'), 'שמירת ההצעה', 'press hint');
  await a11y('agent: card to press');
  await (await screen().$('.agent-card [data-yes]')).click();
  await say(); await inFrame('.agent-card[data-card="sim-send"] [data-yes]'); await settle(); await shot('agent-send');
  await (await screen().$('.agent-card [data-yes]')).click(); await inFrame('.agent-message [data-wa]');
  await (await screen().$('.agent-message [data-wa]')).click(); await page.waitForSelector('#demo-wa[open]'); has(await text('.demo-wa-text'), '₪236', 'estimate in the message'); await page.click('#demo-wa .btn.secondary');
  await page.waitForFunction(() => document.querySelector('#demo-note')?.textContent.includes('סוף השיחה'));
  await page.click('#agent-more'); await page.waitForSelector('#agent-log'); await settle(); await shot('agent-transcript'); await page.keyboard.press('Escape');
  await page.click('#agent-end'); await page.waitForFunction(() => !document.querySelector('.agent-frame'));
  page.off('request', watch); eq(outside.join(' '), '', 'no outside requests');
}, 120);

await step('reload keeps the state (sessionStorage), the sign-out goes to login, any credentials work', async () => {
  await go('/pages/home.html'); await page.waitForSelector('#today-h'); await page.reload({ waitUntil: 'networkidle0' }); await page.waitForSelector('#today-h');
  await page.click('#menu-btn'); await page.click('#signout'); await page.waitForFunction(() => location.pathname.endsWith('/login.html')); await shot('login'); await a11y('login');
  await type('#email', 'anyone@example.test'); await type('#password', 'whatever1'); await page.click('#submit');
  await page.waitForFunction(() => location.pathname.endsWith('/home.html'), { timeout: 10000 }); await page.waitForSelector('#today-h');
});

await browser.close(); server.close();
const bad = [...new Set(failures)];
console.log(`\n${results.filter(Boolean).length}/${results.length} steps passed; screenshots in ${SHOTS}`);
if (bad.length) { console.log('\nFAILURES:\n- ' + bad.join('\n- ')); process.exit(1); }
console.log('no console errors, no failed requests, axe 0 violations');
