// pre-commit: static accessibility lint (WCAG 2.1 AA, IS 5568) on STAGED .html files. No dependencies.
// A cheap first line of defence: it does not replace tools/a11y (axe) or the manual checklist in docs/ACCESSIBILITY.md.
// Usage: node a11y-lint.mjs            (staged files)   |   node a11y-lint.mjs file.html ...   (explicit files)
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';

// video/ holds render sources for the HyperFrames promo (frames, not web pages): the video has its own contrast and reading-time checks.
const SKIP = /(^|\/)(node_modules|vendor|vendored|third_party|\.git)\/|^video\//i;
const BLANK = (s) => s.replace(/[^\n]/g, ' '); // keeps offsets and line numbers stable
const FOCUSABLE = new Set(['a', 'button', 'input', 'select', 'textarea']);
const NO_OUTLINE = /outline\s*:\s*(none|0)\b/i;
const REPLACEMENT = /box-shadow\s*:\s*(?!none)|border(-\w+)?\s*:|text-decoration\s*:|background(-color)?\s*:/i;

function attrs(raw) {
  const a = {};
  for (const m of raw.matchAll(/([^\s"'<>\/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g))
    a[m[1].toLowerCase()] = m[2] ?? m[3] ?? m[4] ?? '';
  return a;
}

/** @returns {{line:number, level:'error'|'warn', rule:string, he:string, en:string}[]} */
export function lint(source) {
  const out = [];
  const src = source.replace(/<!--[\s\S]*?-->/g, BLANK);
  const noScript = src.replace(/<script\b[\s\S]*?<\/script>/gi, BLANK);
  const add = (i, level, rule, he, en) => out.push({ line: src.slice(0, i).split('\n').length, level, rule, he, en });
  const outlineErr = (i) => add(i, 'error', 'outline', 'outline:none בלי סגנון פוקוס חלופי באותו כלל', 'outline:none without a replacement focus style in the same rule');

  const tags = [];
  for (const m of noScript.matchAll(/<([a-zA-Z][\w:-]*)((?:"[^"]*"|'[^']*'|[^>"'])*)>/g))
    tags.push({ name: m[1].toLowerCase(), a: attrs(m[2]), i: m.index, end: m.index + m[0].length });

  const html = tags.find((t) => t.name === 'html');
  if (!html?.a.lang) add(html?.i ?? 0, 'error', 'html-lang', 'חסר lang על <html> (למשל lang="he")', '<html> needs a lang attribute');
  if (!html?.a.dir) add(html?.i ?? 0, 'error', 'html-dir', 'חסר dir על <html> (rtl או ltr)', '<html> needs a dir attribute');

  const titles = [...noScript.matchAll(/<title\b[^>]*>([\s\S]*?)<\/title>/gi)];
  if (titles.length !== 1) add(titles[1]?.index ?? 0, 'error', 'title', 'חייב להיות בדיוק <title> אחד', 'exactly one <title> is required');
  else if (!titles[0][1].trim()) add(titles[0].index, 'error', 'title', '<title> ריק', '<title> is empty');
  if (!tags.some((t) => t.name === 'main' || t.a.role === 'main')) add(0, 'error', 'main', 'חסר landmark <main>', 'missing <main> landmark');

  const labelFor = new Set(tags.filter((t) => t.name === 'label' && t.a.for).map((t) => t.a.for));
  const labelRanges = [...noScript.matchAll(/<label\b[\s\S]*?<\/label>/gi)].map((m) => [m.index, m.index + m[0].length]);
  const hasName = (t) => {
    if (t.a['aria-label']?.trim() || t.a['aria-labelledby']?.trim() || t.a.title?.trim()) return true;
    const body = noScript.slice(t.end).match(new RegExp(`^([\\s\\S]*?)</${t.name}\\s*>`, 'i'))?.[1] ?? '';
    if (/<img\b[^>]*\balt\s*=\s*["'][^"']+["']/i.test(body) || /aria-label\s*=\s*["'][^"']+["']/i.test(body)) return true;
    return body.replace(/<[^>]*>/g, '').replace(/&nbsp;|\s/g, '').length > 0;
  };

  const ids = new Set();
  let last = 0;
  for (const t of tags) {
    const a = t.a;
    if (a.id) { if (ids.has(a.id)) add(t.i, 'error', 'duplicate-id', `id כפול: ${a.id}`, `duplicate id: ${a.id}`); ids.add(a.id); }
    if (t.name === 'img' && !('alt' in a)) add(t.i, 'error', 'img-alt', 'תמונה בלי alt (לקישוט: alt="")', '<img> without alt (decorative: alt="")');
    if (['input', 'select', 'textarea'].includes(t.name) && !['hidden', 'submit', 'button', 'reset', 'image'].includes((a.type || '').toLowerCase())) {
      const wrapped = labelRanges.some(([s, e]) => t.i > s && t.i < e);
      if (!(a['aria-label']?.trim() || a['aria-labelledby']?.trim() || (a.id && labelFor.has(a.id)) || wrapped))
        add(t.i, 'error', 'form-label', 'שדה בלי תווית (label, aria-label או aria-labelledby)', 'form field without a label');
    }
    if ((t.name === 'button' || (t.name === 'a' && 'href' in a)) && !hasName(t))
      add(t.i, 'error', 'name', `<${t.name}> בלי שם נגיש (טקסט, aria-label או alt)`, `<${t.name}> has no accessible name`);
    if (Number(a.tabindex) > 0) add(t.i, 'error', 'tabindex', 'tabindex חיובי משבש את סדר המקלדת', 'positive tabindex breaks keyboard order');
    const focusable = (FOCUSABLE.has(t.name) && !('disabled' in a)) || (a.tabindex !== undefined && Number(a.tabindex) >= 0);
    if ((a['aria-hidden'] || '').toLowerCase() === 'true' && focusable)
      add(t.i, 'error', 'aria-hidden-focusable', 'aria-hidden="true" על רכיב שמקבל פוקוס', 'aria-hidden="true" on a focusable element');
    if (t.name === 'meta' && (a.name || '').toLowerCase() === 'viewport' && /user-scalable\s*=\s*(no|0)|maximum-scale\s*=\s*(0?\.\d+|1(\.0*)?)\s*(,|$)/i.test(a.content || ''))
      add(t.i, 'error', 'zoom', 'אסור לחסום זום (user-scalable=no / maximum-scale=1)', 'zoom must not be blocked (user-scalable=no / maximum-scale=1)');
    if (['audio', 'video'].includes(t.name) && 'autoplay' in a) add(t.i, 'error', 'autoplay', 'ניגון אוטומטי של מדיה אסור', 'autoplaying media is not allowed');
    if (/^h[1-6]$/.test(t.name)) {
      const l = Number(t.name[1]);
      if (last && l > last + 1) add(t.i, 'warn', 'heading-skip', `דילוג ברמות כותרת: h${last} ל-h${l}`, `heading level skipped: h${last} to h${l}`);
      last = l;
    }
    if (a.style && NO_OUTLINE.test(a.style) && !REPLACEMENT.test(a.style.replace(/outline\s*:[^;]*/i, ''))) outlineErr(t.i);
  }

  for (const m of noScript.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/gi)) {
    const base = m.index + m[0].indexOf(m[1]);
    for (const r of m[1].matchAll(/([^{}]*)\{([^{}]*)\}/g))
      if (NO_OUTLINE.test(r[2]) && !/:not\(\s*:focus-visible\s*\)/i.test(r[1]) && !REPLACEMENT.test(r[2].replace(/outline\s*:[^;]*/i, '')))
        outlineErr(base + r.index + r[1].length - r[1].trimStart().length);
  }
  return out.sort((x, y) => x.line - y.line);
}

export function format(file, findings) {
  return findings.map((f) => `${file}:${f.line} [${f.level === 'error' ? 'שגיאה/error' : 'אזהרה/warn'} ${f.rule}] ${f.he} | ${f.en}`).join('\n');
}

export function main(files) {
  let bad = 0;
  for (const f of files) {
    const found = lint(f.content);
    if (found.length) console.error(format(f.name, found));
    bad += found.filter((x) => x.level === 'error').length;
  }
  if (bad) console.error(`\na11y-lint: ${bad} הפרות נגישות (WCAG 2.1 AA), ה-commit נעצר. תיקון: docs/ACCESSIBILITY.md\na11y-lint: ${bad} accessibility violation(s); commit aborted. See docs/ACCESSIBILITY.md`);
  return bad ? 1 : 0;
}

if (process.argv[1]?.endsWith('a11y-lint.mjs')) {
  let files;
  if (process.argv.length > 2) files = process.argv.slice(2).map((n) => ({ name: n, content: readFileSync(n, 'utf8') }));
  else {
    const git = (...a) => execFileSync('git', a, { encoding: 'utf8', timeout: 20000, maxBuffer: 1 << 28, stdio: ['ignore', 'pipe', 'pipe'] });
    const names = git('diff', '--cached', '--name-only', '--diff-filter=ACM', '-z').split('\0').filter((n) => /\.html?$/i.test(n) && !SKIP.test(n));
    files = names.map((n) => ({ name: n, content: git('show', `:${n}`) }));
  }
  process.exit(main(files));
}
