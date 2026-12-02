// Pure helpers for run.mjs (unit-tested in run.test.mjs).
import { pathToFileURL } from 'node:url';
import { isAbsolute, resolve } from 'node:path';

export const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];
// 1280 = desktop; 640 @2x = 200% zoom equivalent; 320 = reflow (WCAG 1.4.10)
export const VIEWPORTS = [
  { name: '1280', width: 1280, height: 800, deviceScaleFactor: 1 },
  { name: '200%', width: 640, height: 800, deviceScaleFactor: 2 },
  { name: '320', width: 320, height: 640, deviceScaleFactor: 2 },
];
export const DEFAULT_CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';

export const toUrl = (s) => (/^https?:\/\/|^file:\/\//i.test(s) ? s : pathToFileURL(isAbsolute(s) ? s : resolve(s)).href);

// argv -> { targets, chrome, states:[{name,code}] }; --chrome <path>, --state "name=js"
export function parseArgs(argv, env = {}) {
  const o = { targets: [], chrome: env.A11Y_CHROME || DEFAULT_CHROME, states: [] };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--chrome') o.chrome = argv[++i];
    else if (argv[i] === '--state') {
      const s = argv[++i] ?? '';
      const k = s.indexOf('=');
      if (k < 1) throw new Error(`--state needs name=js, got: ${s}`);
      o.states.push({ name: s.slice(0, k), code: s.slice(k + 1) });
    } else o.targets.push(argv[i]);
  }
  return o;
}

const short = (s, n = 90) => (s.length > n ? s.slice(0, n - 1) + '…' : s);
// results: [{ target, state, viewport, violations:[{id,impact,help,nodes:[{target}]}] }]
export function report(results) {
  const lines = [];
  let total = 0;
  for (const r of results) {
    const n = r.violations.length;
    total += n;
    lines.push(`${n ? 'FAIL' : 'ok  '} ${r.target}${r.state ? ` [${r.state}]` : ''} @${r.viewport}  ${n ? `${n} הפרות / violations` : '0 הפרות / violations'}`);
    for (const v of r.violations)
      lines.push(`   - ${v.id} (${v.impact}): ${v.help}`, ...v.nodes.slice(0, 5).map((x) => `       ${short(x.target.join(' '))}`));
  }
  lines.push(total ? `סה"כ ${total} הפרות. Total violations: ${total}` : 'אין הפרות. No violations.');
  return { text: lines.join('\n'), total };
}
