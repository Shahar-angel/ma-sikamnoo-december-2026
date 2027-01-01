// The agent while the professional moves between screens (docs/AGENT_SCENARIOS.md 201-296): what text alone cannot check.
// Same offline scaffold as live.e2e.mjs: the real pages, a scripted provider and a scripted understanding model.
// Usage: node agent-screens.e2e.mjs (env: PYTHON, A11Y_CHROME, SHOTS_DIR)
import { spawn, execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { mkdirSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const a11yDir = resolve(here, '../../tools/a11y');
const backend = resolve(here, '../../backend');
const need = createRequire(join(a11yDir, 'package.json'));
const puppeteer = need('puppeteer-core');
const { TAGS, VIEWPORTS, DEFAULT_CHROME, report } = await import(pathToFileURL(join(a11yDir, 'lib.mjs')).href);
const axeSource = readFileSync(need.resolve('axe-core/axe.min.js'), 'utf8');
const SHOTS = process.env.SHOTS_DIR;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const servers = [];
const stopAll = () => { for (const py of servers) { try { if (process.platform === 'win32') execFileSync('taskkill', ['/pid', String(py.pid), '/T', '/F'], { stdio: 'ignore' }); else py.kill(); } catch {} } };
process.on('exit', stopAll);
async function serve(extra) {
  const py = spawn(process.env.PYTHON || 'python', ['-B', '-m', 'tests.e2e_server'], { cwd: backend, stdio: ['ignore', 'pipe', 'inherit'], env: { ...process.env, E2E_LIVE: '', ...extra } });
  servers.push(py);
  const base = await new Promise((ok, no) => {
    let buf = '';
    py.stdout.on('data', (d) => { buf += d; const m = buf.match(/READY (http:\/\/\S+)/); if (m) ok(m[1]); });
    py.on('exit', (c) => no(new Error('server exited ' + c)));
    setTimeout(() => no(new Error('server start timeout')), 30000);
  });
  for (let i = 0; i < 50; i++) { try { if ((await fetch(base + '/health')).ok) break; } catch {} await new Promise((r) => setTimeout(r, 200)); }
  return base;
}
const base = await serve({ E2E_LIVE: '1' });

const failures = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function step(name, fn) {
  let timer;
  try { await Promise.race([fn(), new Promise((_, no) => { timer = setTimeout(() => no(new Error('step timed out')), 60000); })]); console.log('ok   ' + name); }
  catch (e) {
    failures.push(name); console.log('FAIL ' + name + '\n       ' + String(e.message).split('\n')[0] + '\n       ' + (/agent-screens\.e2e\.mjs:\d+:\d+/.exec(e.stack || '') || [''])[0]);
    console.log('       at ' + await page.evaluate(() => JSON.stringify([location.pathname, document.querySelector('.agent-bar')?.textContent.slice(0, 300), (document.querySelector('.agent-frame')?.contentDocument || document).querySelector('.agent-card')?.textContent.slice(0, 300)])).catch(() => '?'));
    if (SHOTS) await page.screenshot({ path: join(SHOTS, `failed-${failures.length}.png`) }).catch(() => {});
  } finally { clearTimeout(timer); }
}
const eq = (a, b, what) => { if (a !== b) throw new Error(`${what}: expected ${JSON.stringify(b)}, got ${JSON.stringify(a)}`); };
const has = (s, sub, what) => { if (!String(s).includes(sub)) throw new Error(`${what}: ${JSON.stringify(s)} lacks ${JSON.stringify(sub)}`); };

const browser = await puppeteer.launch({ executablePath: process.env.A11Y_CHROME || DEFAULT_CHROME, headless: true, args: ['--no-sandbox'] });
const page = await browser.newPage();
await page.evaluateOnNewDocument(() => {
  if (window !== window.top) return; // the microphone and the connection live in the host page only
  window.MediaRecorder = class { static isTypeSupported() { return true; } };
  // long waits run faster when a test asks (sessionStorage.__fast = divisor): silence, the warning, the time limit
  const real = window.setTimeout;
  window.setTimeout = (fn, ms, ...a) => { let by = 1; try { by = Number(sessionStorage.getItem('__fast')) || 1; } catch {} return real(fn, ms >= 5000 ? ms / by : ms, ...a); };
  const live = window.__live = { sent: [], mics: 0, stopped: 0, closed: 0, track: null };
  navigator.mediaDevices.getUserMedia = async () => {
    if (window.__deny) throw Object.assign(new Error('denied'), { name: 'NotAllowedError' });
    live.mics++;
    let on = true;
    const track = live.track = { enabled: true, stop() { if (on) { on = false; live.stopped++; } } };
    return { getTracks: () => [track], getAudioTracks: () => [track] };
  };
  window.RTCPeerConnection = class extends EventTarget {
    constructor() { super(); this.iceGatheringState = 'complete'; this.connectionState = 'new'; }
    addTrack() {}
    createDataChannel() {
      const dc = live.dc = new EventTarget();
      dc.readyState = 'open';
      dc.send = (d) => { const m = JSON.parse(d); live.sent.push(m); if (m.type === 'session.commentary.append') real(() => live.say('agent', m.content), 10); }; // the voice says it, and its words come back as text
      dc.close = () => { dc.readyState = 'closed'; };
      return dc;
    }
    async createOffer() { return { type: 'offer', sdp: 'v=0\r\no=- 1 1 IN IP4 127.0.0.1\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\n' }; }
    async setLocalDescription(d) { this.localDescription = d; }
    async setRemoteDescription() { real(() => live.emit({ type: 'session.started', session: { id: 'x' } }), 20); }
    close() { live.closed++; }
  };
  live.emit = (ev) => live.dc.dispatchEvent(Object.assign(new Event('message'), { data: JSON.stringify(ev) }));
  let at = 0;
  live.say = (who, text) => { at += 3000; live.emit({ type: `session.${who === 'you' ? 'input' : 'output'}_transcript.delta`, delta: text, start_ms: at, end_ms: at + 500 }); };
  live.ask = (id) => live.emit({ type: 'session.delegation.created', delegation: { id, type: 'delegation', target: 'client' } });
});
await page.setViewport({ width: 390, height: 760 });
page.setDefaultTimeout(15000);
page.on('pageerror', (e) => failures.push('pageerror: ' + e.message + ' ' + String(e.stack).split('\n').slice(0, 3).join(' ')));
page.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|ERR_/.test(m.text())) failures.push('console error: ' + m.text()); });

const ctl = async (what, v) => (await fetch(`${base}/_ctl/${what}/${v}`)).text();
const script = (...steps) => fetch(`${base}/_ctl/agent`, { method: 'POST', body: JSON.stringify(steps) });
const provider = async (v = 'seen') => JSON.parse(await ctl('live', v));
const count = async (t) => Number(await ctl('count', t));
const live = (fn, ...a) => page.evaluate(fn, ...a);
const sent = () => live(() => window.__live.sent.filter((e) => e.type === 'session.commentary.append').map((e) => e.content));
const waitSent = (sub) => page.waitForFunction((t) => window.__live.sent.some((e) => e.type === 'session.commentary.append' && e.content.includes(t)), {}, sub);
let asked = 0;
// the fake voice finishes repeating the last answer (10ms) before the professional speaks, as in a real turn
const speak = async (words) => { await sleep(100); await live((t) => { window.__live.say('you', t); }, words); await live((id) => window.__live.ask(id), `d${++asked}`); };
const text = (sel) => page.$eval(sel, (n) => n.textContent.trim());
const waitText = (sel, sub) => page.waitForFunction((s, t) => document.querySelector(s)?.textContent.includes(t), {}, sel, sub);
// inside the frame (while talking) or in the page itself
const inApp = (fn, ...a) => page.evaluate((body, args) => { const f = document.querySelector('.agent-frame'); const d = f ? f.contentDocument : document; return new Function('d', 'args', `return (${body})(d, ...args)`)(d, args); }, fn.toString(), a);
const waitApp = (sel, sub = '') => page.waitForFunction((s, t) => { const f = document.querySelector('.agent-frame'); const n = (f ? f.contentDocument : document)?.querySelector(s); return !!n && n.textContent.includes(t); }, {}, sel, sub);
const clickApp = async (sel) => { await waitApp(sel); await inApp((d, s) => d.querySelector(s).click(), sel); };
const path = () => new URL(page.url()).pathname;
const home = async () => { await page.goto(base + '/pages/home.html', { waitUntil: 'networkidle0' }); await page.waitForSelector('#mic'); };
const openCall = async (from = '#mic') => { await page.waitForSelector(from); await page.click(from); await waitText('#agent-state', 'מקשיב'); await page.waitForSelector('.agent-frame'); };
const hangUp = async () => { if (await page.$('#agent-end:not([hidden])')) await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle0' }), page.click('#agent-end')]); };
const micOff = async (what) => eq(await live(() => window.__live.mics - window.__live.stopped), 0, what + ': microphone tracks still on');

async function axe(state) {
  const out = [];
  const small = page.viewport();
  for (const vp of VIEWPORTS) {
    await page.setViewport(vp); await sleep(150);
    for (const frame of page.frames()) { // the host (bar, sheet) and the screen in the frame
      await frame.evaluate(axeSource);
      const res = await frame.evaluate((tags) => window.axe.run(document, { runOnly: { type: 'tag', values: tags } }), TAGS);
      out.push({ target: 'live', state, viewport: vp.name, violations: res.violations });
      eq(await frame.evaluate(() => document.scrollingElement.scrollWidth - innerWidth <= 0), true, `${state} ${vp.name}: sideways scroll`);
    }
    if (SHOTS) await page.screenshot({ path: join(SHOTS, `${state}-${vp.width}.png`) });
  }
  await page.setViewport(small);
  const r = report(out);
  if (r.total) throw new Error(`axe ${state}: ${r.total} violations ${r.text.replace(/\n/g, ' | ')}`);
}

let ids;
await step('login', async () => {
  await ctl('adduser', 'y@example.co|correct-horse-9|1|1'); await ctl('profile', 'y@example.co');
  ids = JSON.parse(await ctl('seed', 'y@example.co'));
  await page.goto(base + '/pages/login.html', { waitUntil: 'networkidle0' });
  await page.type('#email', 'y@example.co'); await page.type('#password', 'correct-horse-9');
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle0' }), page.click('#submit')]);
  await page.waitForSelector('#mic');
});

const toScreen = (url) => inApp((d, u) => { d.defaultView.location.href = u; }, url);
const note = (textSaid) => script([{ name: 'propose_record_note', args: { work_order_id: ids.current, text: textSaid } }]);
const notes = () => count('work_events');
const noCard = () => page.waitForFunction(() => !(document.querySelector('.agent-frame')?.contentDocument || document).querySelector('.agent-card'));

await step('286: the card stays the one of its customer when the screen moves to another; "נכון" saves that one', async () => {
  await home(); await page.click('#mic'); await page.waitForSelector('#agent-ok'); await page.click('#agent-ok'); await waitText('#agent-state', 'מקשיב'); await page.waitForSelector('.agent-frame');
  const before = await notes();
  await note('להביא אטם'); await speak('אצל דנה כהן בנזילה תרשום להביא אטם'); await waitApp('.agent-card', 'דנה כהן');
  await toScreen(`/pages/customer.html?id=${ids.moshe}`); await waitApp('h1', 'משה');
  await waitApp('.agent-card', 'דנה כהן');
  await speak('נכון'); await waitSent('נשמר');
  eq(await notes(), before + 1, 'one note');
  await hangUp();
});

await step('295, 289, 210: an open card survives ending the call and a reload, and leaves the home list once saved', async () => {
  await home(); await openCall();
  await note('להביא סולם'); await speak('אצל דנה כהן בנזילה תרשום להביא סולם'); await waitApp('.agent-card', 'סולם');
  await hangUp(); await home();
  await page.waitForSelector('#open-items [data-item]');
  await page.reload({ waitUntil: 'networkidle0' }); await page.waitForSelector('#open-items [data-item]');
  const before = await notes();
  await page.click('#open-items [data-item]'); await clickApp('.agent-card [data-yes]'); await noCard();
  eq(await notes(), before + 1, 'saved by the press');
  await page.waitForFunction(() => !document.querySelector('#open-items [data-item]'));
});

await step('296: the same card pressed in two tabs is saved once', async () => {
  await home(); await openCall();
  await note('להביא ברז'); await speak('אצל דנה כהן תרשום להביא ברז'); await waitApp('.agent-card', 'ברז');
  await hangUp(); await home(); await page.waitForSelector('#open-items [data-item]');
  const other = await browser.newPage(); await other.setViewport({ width: 390, height: 760 });
  const signedIn = await page.evaluate(() => Object.entries(sessionStorage));
  await other.evaluateOnNewDocument((all) => { for (const [k, v] of all) sessionStorage.setItem(k, v); }, signedIn);
  await other.goto(base + '/pages/home.html', { waitUntil: 'networkidle0' });
  if (!(await other.$('#open-items [data-item]'))) throw new Error('the second tab is not signed in or has no open item');
  const before = await notes();
  // a tab in the background does not paint, so each is brought to the front before it is touched
  await other.click('#open-items [data-item]'); await other.waitForSelector('.agent-card [data-yes]');
  await page.bringToFront(); await page.click('#open-items [data-item]'); await clickApp('.agent-card [data-yes]'); await noCard();
  await other.bringToFront(); await other.click('.agent-card [data-yes]'); await sleep(1000);
  eq(await notes(), before + 1, 'one note from two presses');
  await other.close(); await page.bringToFront();
});

await step('274: a profile change in the middle of a customer subject, and back', async () => {
  await home(); await openCall();
  await note('להביא מסנן'); await speak('אצל דנה כהן בנזילה תרשום להביא מסנן'); await waitApp('.agent-card', 'מסנן');
  await script([{ name: 'propose_set_profile', args: { business_name: 'לוי בדיקה' } }]);
  await speak('רגע, תשנה את שם העסק ללוי בדיקה'); await waitApp('.agent-card', 'לוי בדיקה');
  await clickApp('.agent-card [data-yes]');
  await waitApp('.agent-card', 'מסנן'); // the subject that waited comes back by itself
  await clickApp('.agent-card [data-drop]'); await hangUp();
});

await step('287: a link to a job that does not exist says so, without an error', async () => {
  await page.goto(base + '/pages/job.html?id=00000000-0000-0000-0000-000000000000', { waitUntil: 'networkidle0' });
  await page.waitForFunction(() => /לא נמצא|לא קיימ/.test(document.querySelector('main')?.textContent || ''));
});

await browser.close();
stopAll();
console.log(failures.length ? `\nFAILED (${failures.length}): ${failures.join(' | ')}` : '\nagent screens e2e: all passed');
process.exit(failures.length ? 1 : 0);
