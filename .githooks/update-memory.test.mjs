import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith('GIT_')));
const run = (cwd, ...a) => spawnSync('git', a, { cwd, encoding: 'utf8', env });
const ok = (cwd, ...a) => { const r = run(cwd, ...a); assert.equal(r.status, 0, r.stderr); return r.stdout; };
const write = (repo, f, c = 'x') => { mkdirSync(dirname(join(repo, f)), { recursive: true }); writeFileSync(join(repo, f), c); };
const changes = (repo) => readFileSync(join(repo, 'wiki/changes.md'), 'utf8');
const committed = (repo, ref = 'HEAD') => ok(repo, 'show', `${ref}:wiki/changes.md`);

function mkRepo({ seed = true } = {}) {
  const repo = mkdtempSync(join(tmpdir(), 'mem hook ש-'));
  ok(repo, 'init', '-q', '-b', 'main');
  ok(repo, 'config', 'user.name', 'Tester');
  ok(repo, 'config', 'user.email', 'tester@example.com');
  ok(repo, 'config', 'core.autocrlf', 'false');
  ok(repo, 'config', 'core.hooksPath', '.githooks');
  cpSync(here, join(repo, '.githooks'), { recursive: true, filter: (s) => !s.endsWith('.test.mjs') });
  write(repo, '.gitattributes', 'wiki/changes.md merge=union eol=lf\n.githooks/* eol=lf\n');
  ok(repo, 'add', '.');
  ok(repo, 'update-index', '--chmod=+x', '.githooks/pre-commit');
  if (seed) ok(repo, 'commit', '-q', '-m', 'seed', '--no-verify');
  return repo;
}
const cleanup = (repo) => rmSync(repo, { recursive: true, force: true });
const addCommit = (repo, msg) => { ok(repo, 'add', '.'); ok(repo, 'commit', '-q', '-m', msg); };

test('normal commit logs files and stages changes.md; no author or contents', () => {
  const repo = mkRepo();
  write(repo, 'a.txt', 'SECRET-CONTENT');
  ok(repo, 'add', 'a.txt');
  ok(repo, 'commit', '-q', '-m', 'one');
  const c = committed(repo);
  assert.match(c, /^# שינויים/);
  assert.match(c, /## \[\d{4}-\d\d-\d\d \d\d:\d\d\] main\n- נוסף: ` a\.txt `/);
  assert.doesNotMatch(c, /SECRET-CONTENT|Tester|example\.com/);
  assert.equal(ok(repo, 'status', '--porcelain'), '');
  cleanup(repo);
});

test('first commit on an unborn branch works', () => {
  const repo = mkRepo({ seed: false });
  ok(repo, 'commit', '-q', '-m', 'first');
  assert.match(committed(repo), /נוסף: ` \.gitattributes `/);
  cleanup(repo);
});

test('nothing staged / only changes.md staged: no entry', () => {
  const repo = mkRepo();
  assert.equal(run(repo, 'commit', '-q', '-m', 'e', '--allow-empty').status, 0);
  assert.equal(existsSync(join(repo, 'wiki/changes.md')), false);
  write(repo, 'wiki/changes.md', '# mine\n');
  ok(repo, 'add', 'wiki/changes.md');
  ok(repo, 'commit', '-q', '-m', 'only');
  assert.equal(committed(repo), '# mine\n');
  cleanup(repo);
});

test('delete and rename use Hebrew status words', () => {
  const repo = mkRepo();
  write(repo, 'old.txt', 'same content here\nline2\nline3\n');
  write(repo, 'gone.txt');
  addCommit(repo, 'add');
  ok(repo, 'mv', 'old.txt', 'new.txt');
  ok(repo, 'rm', '-q', 'gone.txt');
  ok(repo, 'commit', '-q', '-m', 'mv');
  const c = committed(repo);
  assert.match(c, /שונה שם: ` old\.txt ` ← ` new\.txt `/);
  assert.match(c, /נמחק: ` gone\.txt `/);
  cleanup(repo);
});

test('names with newline cannot inject markdown', { skip: process.platform === 'win32' && 'newline names unsupported on Windows' }, () => {
  const repo = mkRepo();
  write(repo, 'a\n# INJECT\nb.txt');
  addCommit(repo, 'n');
  assert.doesNotMatch(committed(repo), /^# INJECT/m);
  cleanup(repo);
});

test('Hebrew, space, backtick and heading-like names are fenced', () => {
  const repo = mkRepo();
  write(repo, 'תיקייה עם רווח/קובץ `x` ``y``.txt');
  write(repo, '# not heading.md');
  addCommit(repo, 'n');
  const c = committed(repo);
  assert.ok(c.includes('``` תיקייה עם רווח/קובץ `x` ``y``.txt ```'), c);
  assert.ok(c.includes('- נוסף: ` # not heading.md `'));
  cleanup(repo);
});

test('more than 40 files are capped', () => {
  const repo = mkRepo();
  for (let i = 0; i < 45; i++) write(repo, `f/${i}.txt`);
  addCommit(repo, 'many');
  const c = committed(repo);
  assert.equal((c.match(/^- נוסף/gm) || []).length, 40);
  assert.match(c, /^- ועוד 5$/m);
  cleanup(repo);
});

test('partial commit stages only the path and changes.md', () => {
  const repo = mkRepo();
  write(repo, 'a.txt'); write(repo, 'b.txt'); write(repo, 'c.txt');
  ok(repo, 'add', 'a.txt', 'b.txt');
  ok(repo, 'commit', '-q', '-m', 'p', '--', 'a.txt');
  const files = ok(repo, 'show', '--name-only', '--format=', 'HEAD').split('\n').filter(Boolean).sort();
  assert.deepEqual(files, ['a.txt', 'wiki/changes.md']);
  assert.match(committed(repo), /` a\.txt `/);
  assert.doesNotMatch(committed(repo), /b\.txt|c\.txt/);
  cleanup(repo);
});

test('commit -a does not stage untracked files', () => {
  const repo = mkRepo();
  write(repo, 't.txt'); ok(repo, 'add', '.'); ok(repo, 'commit', '-q', '-m', 't', '--no-verify');
  write(repo, 't.txt', 'changed'); write(repo, 'untracked.txt');
  ok(repo, 'commit', '-q', '-a', '-m', 'a');
  assert.match(committed(repo), /עודכן: ` t\.txt `/);
  assert.match(ok(repo, 'status', '--porcelain'), /\?\? untracked\.txt/);
  cleanup(repo);
});

test('unstaged local edits to changes.md are kept', () => {
  const repo = mkRepo();
  write(repo, 'a.txt'); addCommit(repo, 'one');
  write(repo, 'wiki/changes.md', `${changes(repo)}\nMY NOTE\n`);
  write(repo, 'b.txt'); ok(repo, 'add', 'b.txt');
  ok(repo, 'commit', '-q', '-m', 'two');
  assert.match(changes(repo), /MY NOTE/);
  assert.match(changes(repo), /` b\.txt `/);
  cleanup(repo);
});

test('amend adds an entry and succeeds', () => {
  const repo = mkRepo();
  write(repo, 'a.txt'); addCommit(repo, 'one');
  write(repo, 'b.txt'); ok(repo, 'add', 'b.txt');
  ok(repo, 'commit', '-q', '--amend', '--no-edit');
  assert.match(committed(repo), /` b\.txt `/);
  cleanup(repo);
});

function twoBranches(repo) {
  write(repo, 'base.txt'); addCommit(repo, 'base');
  ok(repo, 'checkout', '-q', '-b', 'other');
  write(repo, 'o.txt'); addCommit(repo, 'o');
  ok(repo, 'checkout', '-q', 'main');
  write(repo, 'm.txt'); addCommit(repo, 'm');
}

test('merge=union combines changes.md from two branches', () => {
  const repo = mkRepo();
  twoBranches(repo);
  const r = run(repo, 'merge', '--no-edit', 'other');
  assert.equal(r.status, 0, r.stdout + r.stderr);
  const c = changes(repo);
  assert.match(c, /` o\.txt `/);
  assert.match(c, /` m\.txt `/);
  cleanup(repo);
});

test('rebase is skipped (no conflicts)', () => {
  const repo = mkRepo();
  twoBranches(repo);
  ok(repo, 'checkout', '-q', 'other');
  const r = run(repo, 'rebase', 'main');
  assert.equal(r.status, 0, r.stdout + r.stderr);
  cleanup(repo);
});

test('works in a linked worktree', () => {
  const repo = mkRepo();
  const wt = `${repo}-wt`;
  ok(repo, 'worktree', 'add', '-q', '-b', 'wtb', wt);
  write(wt, 'w.txt'); addCommit(wt, 'w');
  assert.match(committed(wt), /wtb\n- נוסף: ` w\.txt `/);
  cleanup(wt); cleanup(repo);
});

test('missing node script aborts the commit with a message', () => {
  const repo = mkRepo();
  rmSync(join(repo, '.githooks/update-memory.mjs'));
  write(repo, 'a.txt'); ok(repo, 'add', 'a.txt');
  const r = run(repo, 'commit', '-q', '-m', 'x');
  assert.notEqual(r.status, 0);
  assert.match(r.stderr, /update-memory\.mjs is missing/);
  cleanup(repo);
});

test('script failure (changes.md is a directory) aborts with a message', () => {
  const repo = mkRepo();
  mkdirSync(join(repo, 'wiki/changes.md'), { recursive: true });
  write(repo, 'a.txt'); ok(repo, 'add', 'a.txt');
  const r = run(repo, 'commit', '-q', '-m', 'x');
  assert.notEqual(r.status, 0);
  assert.match(r.stderr, /update-memory: failed/);
  cleanup(repo);
});

test('G-15: unrelated unstaged edits of changes.md are not carried into the commit', () => {
  const repo = mkRepo();
  write(repo, 'a.txt', '1'); ok(repo, 'add', 'a.txt'); ok(repo, 'commit', '-q', '-m', 'one');
  const before = committed(repo);
  write(repo, 'wiki/changes.md', before + '\nMY UNSTAGED NOTE\n'); // an edit the person has not staged
  write(repo, 'b.txt', '2'); ok(repo, 'add', 'b.txt');
  ok(repo, 'commit', '-q', '-m', 'two');
  assert.ok(!committed(repo).includes('MY UNSTAGED NOTE'), 'the note stayed out of the commit');
  assert.match(committed(repo), /b\.txt/);
  assert.ok(changes(repo).includes('MY UNSTAGED NOTE') && changes(repo).includes('b.txt'), 'and stays in the working copy');
  cleanup(repo);
});
