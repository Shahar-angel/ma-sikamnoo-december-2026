// pre-commit: when frontend/ or demo/ files are staged, rebuild the live demo, run its test and refresh the README screenshots (docs/images/demo-*.png).
// Never fails the commit: without Chrome or tools/a11y it prints a note and skips; a failing demo test prints a warning (CI is the gate that blocks a broken demo from shipping).
// Skip on purpose: DEMO_SHOTS=0.
import { execFileSync, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const git = (...a) => execFileSync('git', a, { encoding: 'utf8', timeout: 20000, stdio: ['ignore', 'pipe', 'pipe'] });
const CHROMES = [process.env.A11Y_CHROME, 'C:/Program Files/Google/Chrome/Application/chrome.exe', '/usr/bin/google-chrome', '/usr/bin/google-chrome-stable', '/usr/bin/chromium', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'];

export function needed(staged) { return staged.some((f) => /^(frontend|demo)\//.test(f)); }

function main() {
  if (process.env.DEMO_SHOTS === '0') return;
  process.chdir(git('rev-parse', '--show-toplevel').trim());
  if (!needed(git('diff', '--cached', '--name-only', '-z').split('\0'))) return;
  if (!existsSync('demo/build.mjs') || !existsSync('demo/test.mjs')) return;
  const chrome = CHROMES.find((c) => c && existsSync(c));
  if (!chrome || !existsSync('tools/a11y/node_modules/puppeteer-core')) { console.log('pre-commit: demo screenshots skipped (Chrome or tools/a11y not installed). CI still tests the demo.'); return; }
  const dir = mkdtempSync(join(tmpdir(), 'ms-demo-'));
  try {
    const run = (...a) => spawnSync(process.execPath, a, { encoding: 'utf8', timeout: 240000, env: { ...process.env, A11Y_CHROME: chrome } });
    const b = run('demo/build.mjs', dir, '--base=/ma-sikamnoo-december-2026');
    const t = b.status === 0 ? run('demo/test.mjs', dir) : b;
    if (t.status !== 0) { console.error('pre-commit: WARNING the demo test failed, screenshots were NOT updated (the commit continues; CI will block the deploy):\n' + String(t.stdout || '').split('\n').slice(-12).join('\n') + (t.stderr || '')); return; }
    execFileSync('git', ['add', '--', ...execFileSync('git', ['ls-files', '-m', '-o', '--exclude-standard', '--', 'docs/images'], { encoding: 'utf8' }).split('\n').filter((f) => /^docs\/images\/demo-[a-z0-9-]+\.png$/.test(f))], { stdio: 'ignore' });
    console.log('pre-commit: demo rebuilt and tested, screenshots refreshed.');
  } catch (e) { console.error('pre-commit: demo screenshots step failed (ignored): ' + (e.message || e)); } finally { rmSync(dir, { recursive: true, force: true }); }
}

if (process.argv[1]?.endsWith('demo-shots.mjs')) main();
