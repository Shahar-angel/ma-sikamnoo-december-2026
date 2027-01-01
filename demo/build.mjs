// Builds the live demo: the REAL frontend (pages, js, css, assets) + a demo layer (mock API, demo config, banner, landing) into <outdir>.
// Usage: node demo/build.mjs <outdir> [--base=/path-prefix]   (the prefix is the GitHub Pages sub-path, e.g. /ma-sikamnoo-december-2026)
// The app's own files are copied; the only change to them is a mechanical prefix on absolute asset/page paths ("/pages/..." -> "<base>/pages/..."),
// because Pages serves a project site from a sub-path while the app uses root-absolute URLs. Nothing else in the app's code is touched.
import { cpSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '..');
const args = process.argv.slice(2);
const out = resolve(args.find((a) => !a.startsWith('--')) || '_site');
const base = (args.find((a) => a.startsWith('--base='))?.slice(7) || '').replace(/\/+$/, '');
if (base && !/^\/[\w./-]+$/.test(base)) throw new Error('bad --base: ' + base);

rmSync(out, { recursive: true, force: true });
mkdirSync(join(out, 'demo'), { recursive: true });
for (const d of ['pages', 'js', 'css', 'assets']) cpSync(join(root, 'frontend', d), join(out, d), { recursive: true });
cpSync(join(root, 'frontend', 'manifest.webmanifest'), join(out, 'manifest.webmanifest')); // linked from every page; the service worker is not copied (the demo never registers one)

const tok = (name) => (name + 'x'.repeat(43)).slice(0, 43); // the same two tokens that demo/mock.js seeds
const tokens = { estimate: tok('demoEstimateRonit'), bill: tok('demoFinalBillYael') };
writeFileSync(join(out, 'config.js'), 'window.MS_CONFIG=' + JSON.stringify({ apiBase: 'https://demo.invalid/api/v1', supabaseUrl: 'https://demo.invalid', supabasePublishableKey: 'demo', site: {}, live: { maxSeconds: 600, silenceMs: 600000 }, base, demo: true, demoTokens: tokens }) + ';\n');
for (const f of ['mock.js', 'sim.js', 'demo.css', 'landing.js']) cpSync(join(here, f), join(out, 'demo', f));

const walk = (d) => readdirSync(d).flatMap((n) => (statSync(join(d, n)).isDirectory() ? walk(join(d, n)) : [join(d, n)]));
const ABS = /(["'`(=])\/(pages\/|js\/|css\/|assets\/|config\.js|manifest\.webmanifest)/g;
const prefix = (s) => (base ? s.replace(ABS, `$1${base}/$2`) : s);
writeFileSync(join(out, 'manifest.webmanifest'), prefix(readFileSync(join(root, 'frontend', 'manifest.webmanifest'), 'utf8'))); // linked from every page, its paths get the Pages prefix too; the service worker is not copied (the demo never registers one)
const bar = (portal) => `<aside class="demo-bar" aria-label="מצב דמו"><strong>דמו</strong><span>נתונים בדויים, שום דבר לא נשמר.</span><a href="${base}/">לדף הדמו</a>${portal ? `<a href="${base}/pages/home.html">חזרה לבעל המקצוע</a>` : ''}</aside>`;

for (const f of ['pages', 'js', 'css'].flatMap((d) => walk(join(out, d)))) {
  if (!/\.(html|js|css)$/.test(f)) continue;
  let s = prefix(readFileSync(f, 'utf8'));
  if (f.endsWith('.html')) {
    const cfg = `<script src="${base}/config.js"></script>`;
    if (!s.includes(cfg)) throw new Error(`${f}: no config.js script to hook`);
    s = s.replace(cfg, `<link rel="stylesheet" href="${base}/demo/demo.css">${cfg}<script src="${base}/demo/mock.js"></script><script src="${base}/demo/sim.js"></script>`);
    const portal = f.endsWith('portal.html') || f.endsWith('my.html');
    s = /<a class="skip"[^>]*>[^<]*<\/a>/.test(s) ? s.replace(/(<a class="skip"[^>]*>[^<]*<\/a>)/, `$1${bar(portal)}`) : s.replace(/(<body[^>]*>)/, `$1${bar(portal)}`);
  }
  writeFileSync(f, s);
}
const idx = readFileSync(join(here, 'index.html'), 'utf8').replace('%%TOKEN_ESTIMATE%%', tokens.estimate);
writeFileSync(join(out, 'index.html'), idx);
writeFileSync(join(out, '.nojekyll'), '');
console.log(`demo built: ${out} (base "${base}")`);
