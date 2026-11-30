// Claude Code Stop hook: block once if non-wiki files changed since wiki/log.md was last committed.
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

try {
  let input = {};
  try { input = JSON.parse(readFileSync(0, 'utf8')); } catch { process.exit(0); }
  if (input?.stop_hook_active) process.exit(0);

  const root = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
  const repo = [root, resolve(root, 'ma-sikamnoo')].find((d) => existsSync(resolve(d, '.git')));
  if (!repo) process.exit(0);

  const git = (...a) => execFileSync('git', ['-C', repo, ...a], { encoding: 'utf8', timeout: 5000, stdio: ['ignore', 'pipe', 'ignore'] });
  const last = git('log', '-1', '--format=%H', '--', 'wiki/log.md').trim();
  if (!last) process.exit(0);
  const stale = git('diff', '--name-only', '-z', last, 'HEAD').split('\0').filter((f) => f && !f.startsWith('wiki/'));
  if (!stale.length) process.exit(0);

  const list = stale.slice(0, 10).join(', ') + (stale.length > 10 ? ` ועוד ${stale.length - 10}` : '');
  console.error(`הזיכרון של הפרויקט לא מעודכן: מאז העדכון האחרון של wiki/log.md השתנו קבצים מחוץ ל-wiki/ (${list}). עדכן את wiki/log.md, את הדפים הקשורים ואת wiki/index.md, ואז בצע commit.`);
  process.exit(2);
} catch {
  process.exit(0);
}
