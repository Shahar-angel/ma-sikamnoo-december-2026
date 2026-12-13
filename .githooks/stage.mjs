// Shared by the pre-commit generators: write a generated change into a file and stage ONLY that change.
// Edits the person left unstaged in the same file stay unstaged (a plain `git add` would carry them into the commit).
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';

const git = (args, input) => execFileSync('git', args, { encoding: 'utf8', input, timeout: 20000, stdio: ['pipe', 'pipe', 'pipe'] });

export function writeAndStage(file, mutate, base = '') {
  const work = existsSync(file) ? readFileSync(file, 'utf8') : null;
  let idx = null;
  try { idx = git(['show', `:${file}`]); } catch { /* not in the index yet */ }
  const next = mutate(work ?? base);
  if (next === work && (idx === null || idx === work)) return; // nothing generated
  if (idx === null || work === null || idx === work) {
    if (next !== work) writeFileSync(file, next);
    git(['add', '--', file]);
    return;
  }
  const nextIdx = mutate(idx);
  if (next !== work) writeFileSync(file, next);
  if (nextIdx === idx) return;
  const mode = git(['ls-files', '-s', '--', file]).split(' ')[0] || '100644';
  git(['update-index', '--cacheinfo', `${mode},${git(['hash-object', '-w', '--stdin'], nextIdx).trim()},${file}`]);
}
