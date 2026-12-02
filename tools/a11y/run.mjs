// Usage: npm run a11y -- <url-or-file> [...] [--state "name=js"] [--chrome path]   (env A11Y_CHROME)
// Loads each page at 1280px, 640px@2x (200% zoom) and 320px, runs axe (WCAG 2.1 A+AA). Exit 1 on any violation.
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import puppeteer from 'puppeteer-core';
import { TAGS, VIEWPORTS, parseArgs, report, toUrl } from './lib.mjs';

const axeSource = readFileSync(createRequire(import.meta.url).resolve('axe-core/axe.min.js'), 'utf8');

export async function check(page, target, state) {
  const out = [];
  for (const vp of VIEWPORTS) {
    await page.setViewport(vp);
    await page.goto(toUrl(target), { waitUntil: 'networkidle0' });
    if (state) { await page.evaluate(`(async()=>{${state.code}})()`); await new Promise((r) => setTimeout(r, 400)); }
    await page.evaluate(axeSource);
    const res = await page.evaluate((tags) => axe.run(document, { runOnly: { type: 'tag', values: tags } }), TAGS);
    out.push({ target, state: state?.name, viewport: vp.name, violations: res.violations });
  }
  return out;
}

if (import.meta.url === new URL(process.argv[1], 'file://').href || process.argv[1]?.endsWith('run.mjs')) {
  const o = parseArgs(process.argv.slice(2), process.env);
  if (!o.targets.length) { console.error('usage: npm run a11y -- <url-or-file> [...]'); process.exit(2); }
  const browser = await puppeteer.launch({ executablePath: o.chrome, headless: true, args: ['--no-sandbox'] });
  const results = [];
  try {
    const page = await browser.newPage();
    for (const t of o.targets) for (const s of o.states.length ? o.states : [null]) results.push(...await check(page, t, s));
  } finally { await browser.close(); }
  const { text, total } = report(results);
  console.log(text);
  process.exit(total ? 1 : 0);
}
