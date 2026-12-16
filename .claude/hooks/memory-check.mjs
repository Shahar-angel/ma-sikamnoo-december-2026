// Claude Code Stop hook: block once if the wiki or the user guide lag behind the code.
// 1. non-wiki files changed since wiki/log.md was last committed.
// 2. screens changed (frontend js/pages/css) since docs/guide.html was last committed.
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
  // files with uncommitted changes (staged, unstaged or new): work that is not in HEAD yet counts too
  const dirty = (() => {
    const parts = git('status', '--porcelain', '-z', '--untracked-files=all').split('\0');
    const out = [];
    for (let i = 0; i < parts.length; i++) {
      const e = parts[i];
      if (e.length < 4) continue;
      out.push(e.slice(3));
      if (e[0] === 'R' || e[0] === 'C') i++; // the old name of a rename follows as its own entry
    }
    return out;
  })();
  const since = (file, keep) => {
    const last = git('log', '-1', '--format=%H', '--', file).trim();
    if (!last) return [];
    const changed = git('diff', '--name-only', '-z', last, 'HEAD').split('\0').filter((f) => f && keep(f));
    // uncommitted work is stale unless the file that records it is itself being updated in the same pending commit
    return dirty.includes(file) ? changed : [...new Set([...changed, ...dirty.filter(keep)])];
  };
  const list = (a) => a.slice(0, 10).join(', ') + (a.length > 10 ? ` ועוד ${a.length - 10}` : '');
  const msgs = [];

  const stale = since('wiki/log.md', (f) => !f.startsWith('wiki/'));
  if (stale.length) msgs.push(`הזיכרון של הפרויקט לא מעודכן: מאז העדכון האחרון של wiki/log.md השתנו קבצים מחוץ ל-wiki/ (${list(stale)}). עדכן את wiki/log.md, את הדפים הקשורים ואת wiki/index.md, ואז בצע commit.`);

  const screens = since('docs/guide.html', (f) => /^frontend\/(js|pages|css)\//.test(f));
  if (screens.length) msgs.push(`מדריך המשתמש לא מעודכן: מאז העדכון האחרון של docs/guide.html השתנו מסכים (${list(screens)}). עדכן את docs/guide.html כך שיתאר את מה שהמשתמש רואה עכשיו (בשפה פשוטה, עם תאריך עדכון), הרץ בדיקת נגישות, ובצע commit.`);

  if (!msgs.length) process.exit(0);
  console.error(msgs.join('\n'));
  process.exit(2);
} catch {
  process.exit(0);
}
