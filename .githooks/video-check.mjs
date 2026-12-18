// pre-commit: when video/ or the demo screenshots (docs/images/demo-*.png) are staged, refresh video/assets and run the cheap `hyperframes check` on video/.
// Never renders (CI renders the MP4, see .github/workflows/demo.yml) and never fails the commit: a missing CLI or a failed check only prints a note. Skip on purpose: VIDEO_CHECK=0.
import { execFileSync, spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';

const git = (...a) => execFileSync('git', a, { encoding: 'utf8', timeout: 20000, stdio: ['ignore', 'pipe', 'pipe'] });

export function needed(staged) { return staged.some((f) => /^video\/(?!assets\/(shots|fonts)\/|renders\/|\.hyperframes\/)/.test(f) || /^docs\/images\/demo-[a-z0-9-]+\.png$/.test(f)); }

function main() {
  if (process.env.VIDEO_CHECK === '0') return;
  process.chdir(git('rev-parse', '--show-toplevel').trim());
  if (!needed(git('diff', '--cached', '--name-only', '-z').split('\0'))) return;
  if (!existsSync('video/index.html') || !existsSync('video/prepare.mjs')) return;
  try {
    const run = (cmd, args, cwd) => spawnSync(cmd, args, { cwd, encoding: 'utf8', timeout: 240000, shell: process.platform === 'win32' && cmd === 'npx' });
    const p = run(process.execPath, ['video/prepare.mjs'], '.');
    if (p.status !== 0) { console.log('pre-commit: video check skipped (' + String(p.stderr || p.stdout).trim() + ').'); return; }
    const c = run('npx', ['--yes', 'hyperframes@0.10.46', 'check'], 'video');
    if (c.error || c.status === null) console.log('pre-commit: video check skipped (HyperFrames CLI or Chrome unavailable). CI still renders the video.');
    else if (c.status !== 0) console.error('pre-commit: WARNING `hyperframes check` failed on video/ (the commit continues):\n' + String(c.stdout || '').split('\n').slice(-12).join('\n') + (c.stderr || ''));
    else console.log('pre-commit: video/ checked.');
  } catch (e) { console.error('pre-commit: video check failed (ignored): ' + (e.message || e)); }
}

if (process.argv[1]?.endsWith('video-check.mjs')) main();
