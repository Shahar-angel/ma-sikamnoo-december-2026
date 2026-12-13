// pre-commit: append the staged file names (never contents or author) to wiki/changes.md and stage it.
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { writeAndStage } from './stage.mjs';

const FILE = 'wiki/changes.md';
const CAP = 40;
const HEADER = `# שינויים

קובץ זה מתעדכן אוטומטית על ידי ה-hook \`.githooks/pre-commit\` בכל קומיט. אין לערוך אותו ידנית.
נרשמים רק שמות קבצים וסוג השינוי, לא תוכן.
`;
const WORD = { A: 'נוסף', M: 'עודכן', D: 'נמחק', R: 'שונה שם', C: 'נוסף', T: 'עודכן' };

const git = (...a) => execFileSync('git', a, { encoding: 'utf8', timeout: 20000, stdio: ['ignore', 'pipe', 'pipe'] });

// Names go in a code span: fence longer than any backtick run, control/bidi chars made visible.
function code(name) {
  const s = name.replace(/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/g, '?');
  const fence = '`'.repeat(Math.max(0, ...[...s.matchAll(/`+/g)].map((m) => m[0].length)) + 1);
  return `${fence} ${s} ${fence}`;
}

function main() {
  const top = git('rev-parse', '--show-toplevel').trim();
  process.chdir(top);
  // Rebase replays many commits and would conflict on changes.md.
  for (const d of ['rebase-merge', 'rebase-apply']) {
    if (existsSync(resolve(top, git('rev-parse', '--git-path', d).trim()))) return;
  }
  const parts = git('diff', '--cached', '-M', '--name-status', '-z').split('\0');
  const items = [];
  for (let i = 0; i < parts.length - 1; ) {
    const st = parts[i][0];
    const n = st === 'R' || st === 'C' ? 2 : 1;
    const names = parts.slice(i + 1, i + 1 + n);
    i += 1 + n;
    if (names.includes(FILE)) continue;
    items.push(`- ${WORD[st] ?? 'עודכן'}: ${names.map(code).join(' ← ')}`);
  }
  if (!items.length) return;

  let branch = 'detached';
  try { branch = git('symbolic-ref', '--short', '-q', 'HEAD').trim() || branch; } catch {}
  const d = new Date();
  const p = (x) => String(x).padStart(2, '0');
  const stamp = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  const shown = items.slice(0, CAP);
  if (items.length > CAP) shown.push(`- ועוד ${items.length - CAP}`);
  const entry = `## [${stamp}] ${branch.replace(/[\x00-\x1f\x7f]/g, '?')}\n${shown.join('\n')}\n`;

  mkdirSync(dirname(FILE), { recursive: true });
  writeAndStage(FILE, (cur) => `${cur.endsWith('\n') ? cur : cur + '\n'}\n${entry}`, HEADER); // only the new entry is staged, never other unstaged edits of the file
}

try { main(); } catch (e) {
  console.error(`update-memory: failed to update ${FILE}: ${(e.stderr || e.message || e).toString().trim()}`);
  process.exit(1);
}
