// pre-commit: regenerate the AUTO sections of README.md (progress, numbers, recent, updated) from the working tree.
// Text outside the <!-- AUTO:x --> ... <!-- /AUTO:x --> markers is never touched; missing markers are skipped.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { writeAndStage } from './stage.mjs';

const FILE = 'README.md';
const git = (...a) => execFileSync('git', a, { encoding: 'utf8', timeout: 20000, stdio: ['ignore', 'pipe', 'pipe'] });
const read = (f) => (existsSync(f) ? readFileSync(f, 'utf8').replace(/\r\n/g, '\n') : '');

// Titles come from a public log: neutralise markdown, HTML and table syntax.
export const esc = (s) =>
  s.replace(/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/g, ' ')
    .replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c])
    .replace(/[\\`*_{}[\]|~$@]/g, (c) => ({ '|': '&#124;', '@': '&#64;' })[c] ?? '\\' + c)
    .replace(/\s+/g, ' ').trim();

const bar = (done, total) => {
  const n = total ? Math.round((done / total) * 12) : 0;
  return '▓'.repeat(n) + '░'.repeat(12 - n);
};
const pct = (d, t) => (t ? Math.round((d / t) * 100) : 0);

export function progress(phases) {
  const secs = [];
  let cur = null;
  for (const line of phases.split('\n')) {
    const h = line.match(/^## (P\S*.*)$/);
    if (h) { cur = { name: h[1].replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/\s*\(.*?\)\s*$/, '').trim(), done: 0, open: 0 }; secs.push(cur); continue; }
    if (/^## /.test(line)) { cur = null; continue; }
    const m = cur && line.match(/^\s*- \[([ xX!])\]/);
    if (m) (m[1] === ' ' || m[1] === '!' ? (cur.open++) : (cur.done++));
  }
  const done = secs.reduce((a, s) => a + s.done, 0);
  const total = done + secs.reduce((a, s) => a + s.open, 0);
  const rows = secs.map((s) => `| ${esc(s.name)} | ${s.done}/${s.done + s.open} | \`${bar(s.done, s.done + s.open)}\` ${pct(s.done, s.done + s.open)}% |`);
  return [
    `**סה"כ: ${done} מתוך ${total} משימות (${pct(done, total)}%)** \`${bar(done, total)}\``,
    '',
    '| שלב | משימות | התקדמות |', '|---|---|---|', ...rows,
    '',
    '```mermaid', 'pie showData', '    title משימות בכל השלבים', `    "בוצעו" : ${done}`, `    "פתוחות" : ${total - done}`, '```',
  ].join('\n');
}

const count = (files, re) => files.reduce((a, f) => a + (read(f).match(re) || []).length, 0);
const walk = (d, ok) => (existsSync(d) ? readdirSync(d, { withFileTypes: true }).flatMap((e) =>
  e.isDirectory() ? (e.name === 'live' || e.name === '__pycache__' ? [] : walk(join(d, e.name), ok)) : ok(e.name) ? [join(d, e.name)] : []) : []);

export function testsBadge() {
  const n = count(walk('backend/tests', (f) => /^test_.*\.py$/.test(f)), /^\s*(async )?def test_/gm) + count(['supabase/tests/db.test.mjs'], /^\s*test\(/gm);
  return `![tests](https://img.shields.io/badge/test%20functions-${n}-brightgreen)`;
}

export function numbers() {
  const mig = walk('supabase/migrations', (n) => n.endsWith('.sql'));
  const api = walk('backend/app/api', (n) => n.endsWith('.py'));
  const pyt = walk('backend/tests', (n) => /^test_.*\.py$/.test(n));
  const rows = [
    ['קבצי migration', mig.length],
    ['טבלאות במסד', count(mig, /create table (if not exists )?public\./gi)],
    ['נקודות קצה ב-API', count(api, /^\s*@router\./gm)],
    ['פונקציות בדיקה בבקאנד (בלי הבדיקות החיות; עם הפרמטרים רצות יותר מ-1,200 בדיקות)', count(pyt, /^\s*(async )?def test_/gm)],
    ['בדיקות מסד נתונים', count(['supabase/tests/db.test.mjs'], /^\s*test\(/gm)],
  ];
  return ['| מדד | כמות |', '|---|---|', ...rows.map(([k, v]) => `| ${k} | ${v} |`)].join('\n');
}

export function recent(log) {
  const t = [...log.matchAll(/^## \[(\d{4}-\d\d-\d\d)\] (\w+) \| (.+)$/gm)].slice(-6).reverse();
  return t.length ? t.map((m) => `- \`${m[1]}\` ${esc(m[3])}`).join('\n') : '-';
}

const pad = (x) => String(x).padStart(2, '0');
export const today = (d = new Date()) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

// ---- the live demo (demo/): last-updated date, a content version of the app + demo files, and the screenshots present in docs/images ----
const SHOT_ORDER = { landing: 'דף הדמו', home: 'הבית: ביקורי היום וחדש מהלקוחות', 'agent-card': 'שיחה לדוגמה עם הסוכן: כרטיס לפתיחת עבודה', 'agent-send': 'שליחה ללקוח רק בלחיצה', 'agent-transcript': 'כל השיחה בכתב', 'ai-card': 'כרטיס "הסוכן הבין"', 'customer-card': 'כרטיס הלקוח וקו השלבים', 'portal-estimate': 'הלקוח רואה הצעת מחיר ומאשר', 'final-bill': 'החשבון הסופי אצל הלקוח' };
export const demoShots = (dir = 'docs/images') => (existsSync(dir) ? readdirSync(dir) : []).filter((f) => /^demo-[a-z0-9-]+\.png$/.test(f)).sort((a, b) => {
  const k = (f) => Object.keys(SHOT_ORDER).indexOf(f.slice(5, -4)), x = k(a), y = k(b);
  return (x < 0 ? 99 : x) - (y < 0 ? 99 : y) || a.localeCompare(b);
});
export function demoSection({ date, version, shots }) {
  const imgs = shots.map((f) => `<img src="docs/images/${f}" width="180" alt="${esc(SHOT_ORDER[f.slice(5, -4)] || f.slice(5, -4)).replace(/"/g, '&quot;')}">`);
  return [`עודכן לאחרונה: ${date} · גרסת האפליקציה בדמו: \`${version}\``, ...(imgs.length ? ['', '<p align="center">', ...imgs, '</p>'] : [])].join('\n');
}
// version = a short hash of what the demo is made of (the staged/committed frontend/ and demo/ files); date = today when those are being committed now, else the last commit that touched them
export function demoMeta() {
  try {
    const tree = git('ls-files', '-s', '--', 'frontend', 'demo').trim();
    const version = tree ? createHash('sha1').update(tree).digest('hex').slice(0, 7) : '-';
    const staged = git('diff', '--cached', '--name-only', '-z').split('\0').some((f) => /^(frontend|demo)\//.test(f));
    const last = staged ? '' : git('log', '-1', '--format=%cs', '--', 'frontend', 'demo').trim();
    return { date: last || today(), version, shots: demoShots() };
  } catch { return { date: today(), version: '-', shots: demoShots() }; }
}

export function replaceSection(text, name, body) {
  const a = `<!-- AUTO:${name} -->`, b = `<!-- /AUTO:${name} -->`;
  const i = text.indexOf(a), j = text.indexOf(b);
  if (i < 0 || j < i) return text;
  return text.slice(0, i + a.length) + '\n' + body + '\n' + text.slice(j);
}

export function build(text) {
  const secs = { progress: progress(read('docs/PHASES.md')), numbers: numbers(), recent: recent(read('wiki/log.md')), updated: today(), badge: testsBadge(), demo: demoSection(demoMeta()) };
  for (const [k, v] of Object.entries(secs)) text = replaceSection(text, k, v);
  return text;
}

function main() {
  const top = git('rev-parse', '--show-toplevel').trim();
  process.chdir(top);
  for (const d of ['rebase-merge', 'rebase-apply']) {
    if (existsSync(resolve(top, git('rev-parse', '--git-path', d).trim()))) return;
  }
  if (!existsSync(FILE)) return;
  writeAndStage(FILE, (raw) => { // the working copy and the staged copy are each regenerated: unstaged edits elsewhere in the file stay unstaged
    const crlf = raw.includes('\r\n');
    const next = build(raw.replace(/\r\n/g, '\n'));
    return next === raw.replace(/\r\n/g, '\n') ? raw : crlf ? next.replace(/\n/g, '\r\n') : next;
  });
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { main(); } catch (e) {
    console.error(`update-readme: failed to update ${FILE}: ${(e.stderr || e.message || e).toString().trim()}`);
    process.exit(1);
  }
}
