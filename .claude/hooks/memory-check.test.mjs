import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { copyFileSync, mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const src = join(dirname(fileURLToPath(import.meta.url)), 'memory-check.mjs');
const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith('GIT_')));
const git = (cwd, ...a) => { const r = spawnSync('git', a, { cwd, encoding: 'utf8', env }); assert.equal(r.status, 0, r.stderr); };
const write = (d, f, c = 'x') => { mkdirSync(dirname(join(d, f)), { recursive: true }); writeFileSync(join(d, f), c); };
const commit = (d, msg) => { git(d, 'add', '.'); git(d, 'commit', '-q', '-m', msg); };

// Hook is installed at <root>/.claude/hooks; the repo is <root> or <root>/<sub>.
function setup({ repo = true, sub = '' } = {}) {
  const root = mkdtempSync(join(tmpdir(), 'mem check ש-'));
  const dir = sub ? join(root, sub) : root;
  mkdirSync(dir, { recursive: true });
  mkdirSync(join(root, '.claude/hooks'), { recursive: true });
  copyFileSync(src, join(root, '.claude/hooks/memory-check.mjs'));
  if (repo) {
    git(dir, 'init', '-q', '-b', 'main');
    git(dir, 'config', 'user.name', 'Tester');
    git(dir, 'config', 'user.email', 't@example.com');
  }
  return { root, dir };
}
const check = (root, input = '{}') =>
  spawnSync('node', [join(root, '.claude/hooks/memory-check.mjs')], { input, encoding: 'utf8', env });
const rm = (d) => rmSync(d, { recursive: true, force: true });

test('up to date: exit 0', () => {
  const { root, dir } = setup();
  write(dir, 'wiki/log.md'); write(dir, 'a.js'); commit(dir, 'one');
  write(dir, 'wiki/index.md'); commit(dir, 'wiki only');
  assert.equal(check(root).status, 0);
  rm(root);
});

test('behind: exit 2 with Hebrew message naming files', () => {
  const { root, dir } = setup();
  write(dir, 'wiki/log.md'); commit(dir, 'one');
  write(dir, 'src/b.js'); commit(dir, 'code');
  const r = check(root);
  assert.equal(r.status, 2);
  assert.match(r.stderr, /wiki\/log\.md/);
  assert.match(r.stderr, /src\/b\.js/);
  assert.match(r.stderr, /wiki\/index\.md/);
  rm(root);
});

test('stop_hook_active: exit 0 even when behind', () => {
  const { root, dir } = setup();
  write(dir, 'wiki/log.md'); commit(dir, 'one');
  write(dir, 'b.js'); commit(dir, 'code');
  assert.equal(check(root, '{"stop_hook_active":true}').status, 0);
  rm(root);
});

test('log updated in the same commit as code: exit 0', () => {
  const { root, dir } = setup();
  write(dir, 'wiki/log.md', '1'); commit(dir, 'one');
  write(dir, 'b.js'); write(dir, 'wiki/log.md', '2'); commit(dir, 'both');
  assert.equal(check(root).status, 0);
  rm(root);
});

test('not a repo, no commits, no log commit: exit 0', () => {
  let s = setup({ repo: false });
  assert.equal(check(s.root).status, 0);
  rm(s.root);
  s = setup();
  assert.equal(check(s.root).status, 0);
  write(s.dir, 'a.js'); commit(s.dir, 'no log');
  assert.equal(check(s.root).status, 0);
  rm(s.root);
});

test('malformed or empty stdin: exit 0', () => {
  const { root, dir } = setup();
  write(dir, 'wiki/log.md'); commit(dir, 'one');
  write(dir, 'b.js'); commit(dir, 'code');
  assert.equal(check(root, '{not json').status, 0);
  assert.equal(check(root, '').status, 0);
  rm(root);
});

test('parent copy finds the ma-sikamnoo subfolder', () => {
  const { root, dir } = setup({ sub: 'ma-sikamnoo' });
  write(dir, 'wiki/log.md'); commit(dir, 'one');
  write(dir, 'b.js'); commit(dir, 'code');
  assert.equal(check(root).status, 2);
  rm(root);
});

test('G-15: uncommitted code counts as behind, unless wiki/log.md is also being updated', () => {
  const { root, dir } = setup();
  write(dir, 'wiki/log.md'); write(dir, 'a.js'); commit(dir, 'one');
  write(dir, 'a.js', 'changed'); // not committed
  assert.equal(check(root).status, 2);
  write(dir, 'new.js'); // untracked counts too
  assert.match(check(root).stderr, /new\.js/);
  write(dir, 'wiki/log.md', 'entry'); // the log is part of the same pending work
  assert.equal(check(root).status, 0);
  rm(root);
});
