import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { needed } from './demo-shots.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const clean = Object.fromEntries(Object.entries(process['env']).filter(([k]) => !k.startsWith('GIT_')));
const run = (cwd, ...a) => spawnSync('git', a, { cwd, encoding: 'utf8', env: clean });
const ok = (cwd, ...a) => { const r = run(cwd, ...a); assert.equal(r.status, 0, r.stderr); return r.stdout; };
const write = (repo, f, c = 'x') => { mkdirSync(dirname(join(repo, f)), { recursive: true }); writeFileSync(join(repo, f), c); };
const commit = (repo, extra = {}) => spawnSync('git', ['commit', '-q', '-m', 'x'], { cwd: repo, encoding: 'utf8', env: { ...clean, ...extra } });
function mkRepo(files) {
  const repo = mkdtempSync(join(tmpdir(), 'demo hook ש-'));
  ok(repo, 'init', '-q', '-b', 'main'); ok(repo, 'config', 'user.name', 'T'); ok(repo, 'config', 'user.email', 't@example.com'); ok(repo, 'config', 'core.autocrlf', 'false'); ok(repo, 'config', 'core.hooksPath', '.githooks');
  cpSync(here, join(repo, '.githooks'), { recursive: true, filter: (s) => !s.endsWith('.test.mjs') });
  write(repo, '.gitattributes', 'wiki/changes.md merge=union eol=lf\n.githooks/* eol=lf\n');
  for (const [f, c] of Object.entries(files)) write(repo, f, c);
  ok(repo, 'add', '.'); ok(repo, 'update-index', '--chmod=+x', '.githooks/pre-commit');
  return repo;
}
const BROKEN = { 'frontend/js/a.js': 'a', 'demo/build.mjs': 'process.exit(7);\n', 'demo/test.mjs': 'process.exit(7);\n' };
const WITH_TOOLS = { ...BROKEN, 'tools/a11y/node_modules/puppeteer-core/package.json': '{}' };

test('unit: only frontend/ and demo/ files need the demo step', () => {
  assert.equal(needed(['README.md', 'docs/a.md', '']), false);
  assert.equal(needed(['docs/a.md', 'frontend/js/x.js']), true);
  assert.equal(needed(['demo/mock.js']), true);
  assert.equal(needed(['frontend2/x.js', 'xdemo/a']), false);
});

test('a broken demo build or test never fails the commit: it warns and skips the screenshots', () => {
  const repo = mkRepo(WITH_TOOLS);
  const r = commit(repo, { A11Y_CHROME: process.execPath });
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /WARNING the demo test failed/);
  rmSync(repo, { recursive: true, force: true });
});

test('without tools/a11y: a printed note, the commit succeeds', () => {
  const repo = mkRepo(BROKEN);
  const r = commit(repo);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout + r.stderr, /demo screenshots skipped/);
  rmSync(repo, { recursive: true, force: true });
});

test('DEMO_SHOTS=0 skips the step; unrelated commits do not run it at all', () => {
  const repo = mkRepo(WITH_TOOLS);
  const r = commit(repo, { A11Y_CHROME: process.execPath, DEMO_SHOTS: '0' });
  assert.equal(r.status, 0, r.stderr); assert.doesNotMatch(r.stderr, /WARNING/);
  write(repo, 'docs/other.md', 'y'); ok(repo, 'add', '.');
  const r2 = commit(repo, { A11Y_CHROME: process.execPath });
  assert.equal(r2.status, 0, r2.stderr); assert.doesNotMatch(r2.stderr + r2.stdout, /demo/i);
  rmSync(repo, { recursive: true, force: true });
});
