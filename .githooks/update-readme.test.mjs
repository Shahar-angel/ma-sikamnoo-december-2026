import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { esc, progress, recent } from './update-readme.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith('GIT_')));
const run = (cwd, ...a) => spawnSync('git', a, { cwd, encoding: 'utf8', env });
const ok = (cwd, ...a) => { const r = run(cwd, ...a); assert.equal(r.status, 0, r.stderr); return r.stdout; };
const write = (repo, f, c = 'x') => { mkdirSync(dirname(join(repo, f)), { recursive: true }); writeFileSync(join(repo, f), c); };
const committed = (repo) => ok(repo, 'show', 'HEAD:README.md');

const MARKERS = ['badge', 'progress', 'numbers', 'recent', 'updated'].map((n) => `<!-- AUTO:${n} -->\nOLD-${n}\n<!-- /AUTO:${n} -->`).join('\n\n');
const README = `# top text\n\nhand written\n\n${MARKERS}\n\nbottom text\n`;
const PHASES = '# x\n\n## P1 – one\n- [x] a\n- [x] b\n- [ ] c\n\n## P2 – [two](x.md)\n- [x] d\n- [!] e\n\n## הגדרת סיום\n- [ ] ignored\n';
const LOG = (titles) => '# יומן\n\n' + titles.map((t, i) => `## [2026-12-0${i + 1}] build | ${t}\nbody\n`).join('\n');

function mkRepo({ files = {} } = {}) {
  const repo = mkdtempSync(join(tmpdir(), 'readme hook ש-'));
  ok(repo, 'init', '-q', '-b', 'main');
  ok(repo, 'config', 'user.name', 'Tester');
  ok(repo, 'config', 'user.email', 'tester@example.com');
  ok(repo, 'config', 'core.autocrlf', 'false');
  ok(repo, 'config', 'core.hooksPath', '.githooks');
  cpSync(here, join(repo, '.githooks'), { recursive: true, filter: (s) => !s.endsWith('.test.mjs') });
  write(repo, '.gitattributes', 'wiki/changes.md merge=union eol=lf\n.githooks/* eol=lf\n');
  write(repo, 'docs/PHASES.md', PHASES);
  write(repo, 'wiki/log.md', LOG(['one', 'two']));
  write(repo, 'supabase/migrations/1.sql', 'create table public.a (id int);\ncreate table public.b (id int);\n');
  write(repo, 'supabase/tests/db.test.mjs', "test('a', () => {});\ntest('b', () => {});\n");
  write(repo, 'backend/app/api/x.py', '@router.get("/a")\n@router.post("/b")\n');
  write(repo, 'backend/tests/test_x.py', 'def test_a(): pass\ndef test_b(): pass\ndef helper(): pass\n');
  write(repo, 'backend/tests/live/test_live.py', 'def test_live(): pass\n');
  for (const [f, c] of Object.entries(files)) write(repo, f, c);
  ok(repo, 'add', '.');
  ok(repo, 'update-index', '--chmod=+x', '.githooks/pre-commit');
  return repo;
}
const cleanup = (repo) => rmSync(repo, { recursive: true, force: true });
const section = (t, n) => t.match(new RegExp(`<!-- AUTO:${n} -->\\n([\\s\\S]*?)\\n<!-- /AUTO:${n} -->`))[1];

test('commit regenerates all sections; outside text and markers untouched', () => {
  const repo = mkRepo({ files: { 'README.md': README } });
  ok(repo, 'commit', '-q', '-m', 'one');
  const c = committed(repo);
  assert.equal(c.split('<!-- AUTO:')[0], '# top text\n\nhand written\n\n');
  assert.ok(c.endsWith('\n\nbottom text\n'));
  assert.doesNotMatch(c, /OLD-/);
  assert.match(section(c, 'progress'), /3 מתוך 5 משימות \(60%\)/);
  assert.match(section(c, 'progress'), /\| P1 – one \| 2\/3 \|/);
  assert.match(section(c, 'progress'), /\| P2 – two \| 1\/2 \|/);
  assert.doesNotMatch(section(c, 'progress'), /ignored/);
  assert.match(section(c, 'numbers'), /קבצי migration \| 1 \|/);
  assert.match(section(c, 'numbers'), /טבלאות במסד \| 2 \|/);
  assert.match(section(c, 'numbers'), /API \| 2 \|/);
  assert.match(section(c, 'numbers'), /pytest[^|]*\| 2 \|/);
  assert.match(section(c, 'numbers'), /בדיקות מסד נתונים \| 2 \|/);
  assert.match(section(c, 'badge'), /test%20functions-4-/);
  assert.match(section(c, 'recent'), /^- `2026-12-02` two\n- `2026-12-01` one$/);
  assert.match(section(c, 'updated'), /^\d{4}-\d\d-\d\d$/);
  assert.equal(ok(repo, 'status', '--porcelain'), '');
  cleanup(repo);
});

test('idempotent: a later unrelated commit leaves README identical', () => {
  const repo = mkRepo({ files: { 'README.md': README } });
  ok(repo, 'commit', '-q', '-m', 'one');
  const before = committed(repo);
  write(repo, 'other.txt');
  ok(repo, 'add', 'other.txt');
  ok(repo, 'commit', '-q', '-m', 'two');
  assert.equal(committed(repo), before);
  assert.equal(ok(repo, 'diff', '--name-only', 'HEAD~1', 'HEAD').includes('README.md'), false);
  cleanup(repo);
});

test('README without markers, or missing: commit succeeds, README unchanged', () => {
  const repo = mkRepo({ files: { 'README.md': '# plain\n' } });
  ok(repo, 'commit', '-q', '-m', 'one');
  assert.equal(committed(repo), '# plain\n');
  rmSync(join(repo, 'README.md'));
  write(repo, 'a.txt');
  ok(repo, 'add', '-A');
  assert.equal(run(repo, 'commit', '-q', '-m', 'two').status, 0);
  cleanup(repo);
});

test('malicious log titles are escaped (table, HTML, links, mentions)', () => {
  const evil = 'a | b <script>alert(1)</script> [x](http://e.com) @someone `c` *d* ‮';
  const repo = mkRepo({ files: { 'README.md': README, 'wiki/log.md': LOG([evil]) } });
  ok(repo, 'commit', '-q', '-m', 'one');
  const r = section(committed(repo), 'recent');
  assert.equal(r.split('\n').length, 1);
  assert.doesNotMatch(r, /<script|‮|\| b/);
  assert.doesNotMatch(r, /(^|[^\\])\[x\]|@someone/);
  assert.match(r, /&lt;script&gt;/);
  cleanup(repo);
});

test('fails closed with a clear message when the hook script crashes', () => {
  const repo = mkRepo({ files: { 'README.md': README } });
  write(repo, '.githooks/update-readme.mjs', 'process.exit(3);\n');
  ok(repo, 'add', '.');
  const r = run(repo, 'commit', '-q', '-m', 'x');
  assert.notEqual(r.status, 0);
  assert.match(r.stderr, /README update failed, commit aborted/);
  cleanup(repo);
});

test('unit: esc, progress, recent', () => {
  assert.equal(esc('a|b'), 'a&#124;b');
  assert.equal(esc('<b>&'), '&lt;b&gt;&amp;');
  assert.match(progress(PHASES), /pie showData/);
  assert.equal(recent('no headings'), '-');
  assert.equal(recent(LOG(['1', '2', '3', '4', '5', '6', '7', '8'].slice(0, 8))).split('\n').length, 6);
});
