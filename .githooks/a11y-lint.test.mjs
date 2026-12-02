import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { lint } from './a11y-lint.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const page = (body = '<h1>כותרת</h1>', head = '', attrs = 'lang="he" dir="rtl"') =>
  `<!DOCTYPE html>\n<html ${attrs}>\n<head><title>דף</title>${head}</head>\n<body><main>${body}</main></body></html>`;
const rules = (html) => lint(html).filter((f) => f.level === 'error').map((f) => f.rule);

test('a clean page has no findings', () => {
  assert.deepEqual(lint(page('<h1>x</h1><label for="a">שם</label><input id="a"><button>שלח</button><a href="/x">קישור</a><img src="a.png" alt="">')), []);
});
test('html lang/dir, title, main', () => {
  assert.deepEqual(rules(page('<h1>x</h1>', '', '')), ['html-lang', 'html-dir']);
  assert.ok(rules('<html lang="he" dir="rtl"><head></head><body><main></main></body></html>').includes('title'));
  assert.ok(rules('<html lang="he" dir="rtl"><head><title>a</title><title>b</title></head><body><main></main></body></html>').includes('title'));
  assert.ok(rules('<html lang="he" dir="rtl"><head><title>a</title></head><body><div></div></body></html>').includes('main'));
});
test('images need alt (empty alt is fine)', () => {
  assert.deepEqual(rules(page('<img src="a.png">')), ['img-alt']);
  assert.deepEqual(rules(page('<img src="a.png" alt="">')), []);
});
test('form fields need a label: for/id, wrapping, aria-label, aria-labelledby', () => {
  assert.deepEqual(rules(page('<input id="a"><select></select><textarea></textarea>')), ['form-label', 'form-label', 'form-label']);
  assert.deepEqual(rules(page('<label>שם <input></label><input aria-label="x"><input aria-labelledby="h"><input type="hidden"><input type="submit">')), []);
  assert.deepEqual(rules(page('<input id="a"><label for="a">x</label>')), []);
});
test('buttons and links need a name', () => {
  assert.deepEqual(rules(page('<button></button><a href="/x"></a><a href="/y"><img src="i.png" alt=""></a>')), ['name', 'name', 'name']);
  assert.deepEqual(rules(page('<button aria-label="סגור">×</button><a href="/x"><img src="i.png" alt="בית"></a><a href="/y"><span>טקסט</span></a><a name="anchor"></a>')), []);
});
test('positive tabindex, zoom blocking, autoplay', () => {
  assert.deepEqual(rules(page('<div tabindex="3"></div><div tabindex="0"></div><div tabindex="-1"></div>')), ['tabindex']);
  assert.deepEqual(rules(page('', '<meta name="viewport" content="width=device-width, user-scalable=no">')), ['zoom']);
  assert.deepEqual(rules(page('', '<meta name="viewport" content="width=device-width, maximum-scale=1">')), ['zoom']);
  assert.deepEqual(rules(page('', '<meta name="viewport" content="width=device-width, initial-scale=1">')), []);
  assert.deepEqual(rules(page('<video autoplay></video><audio autoplay controls></audio>')), ['autoplay', 'autoplay']);
});
test('aria-hidden on focusable', () => {
  assert.deepEqual(rules(page('<button aria-hidden="true">x</button><div aria-hidden="true" tabindex="0"></div>')), ['aria-hidden-focusable', 'aria-hidden-focusable']);
  assert.deepEqual(rules(page('<span aria-hidden="true">x</span><button aria-hidden="true" disabled>x</button>')), []);
});
test('duplicate ids', () => {
  assert.deepEqual(rules(page('<p id="a"></p><p id="a"></p>')), ['duplicate-id']);
});
test('outline:none needs a replacement in the same rule', () => {
  assert.deepEqual(rules(page('', '<style>a{outline:none}</style>')), ['outline']);
  assert.deepEqual(rules(page('', '<style>a:focus{outline:0}</style>')), ['outline']);
  assert.deepEqual(rules(page('', '<style>a:focus{outline:none;box-shadow:0 0 0 3px #00f}</style>')), []);
  assert.deepEqual(rules(page('', '<style>a:focus:not(:focus-visible){outline:none}</style>')), []);
  assert.deepEqual(rules(page('<a href="/" style="outline:none">x</a>')), ['outline']);
});
test('heading skip is a warning, not an error; line numbers are right; comments and scripts ignored', () => {
  const f = lint(page('<h1>a</h1>\n<h3>b</h3>'));
  assert.deepEqual(f.map((x) => [x.rule, x.level, x.line]), [['heading-skip', 'warn', 5]]);
  assert.deepEqual(rules(page('<!-- <img src="a.png"> --><script>var s = "<img src=x>";</script>')), []);
});

// integration: the real pre-commit hook, in a throwaway repo
const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith('GIT_')));
const git = (cwd, ...a) => spawnSync('git', a, { cwd, encoding: 'utf8', env });
function mkRepo() {
  const repo = mkdtempSync(join(tmpdir(), 'a11y hook ש-'));
  for (const a of [['init', '-q', '-b', 'main'], ['config', 'user.name', 'T'], ['config', 'user.email', 't@example.com'], ['config', 'core.autocrlf', 'false'], ['config', 'core.hooksPath', '.githooks']]) git(repo, ...a);
  cpSync(here, join(repo, '.githooks'), { recursive: true, filter: (s) => !s.endsWith('.test.mjs') });
  writeFileSync(join(repo, '.gitattributes'), 'wiki/changes.md merge=union eol=lf\n.githooks/* eol=lf\n');
  git(repo, 'add', '.');
  git(repo, 'update-index', '--chmod=+x', '.githooks/pre-commit');
  git(repo, 'commit', '-q', '-m', 'seed', '--no-verify');
  return repo;
}
const put = (repo, f, c) => { mkdirSync(dirname(join(repo, f)), { recursive: true }); writeFileSync(join(repo, f), c); git(repo, 'add', f); };

test('pre-commit blocks a staged bad .html, lists file:line, and lets a good one and vendored files through', () => {
  const repo = mkRepo();
  try {
    put(repo, 'docs/bad.html', page('<img src="a.png">'));
    let r = git(repo, 'commit', '-q', '-m', 'bad');
    assert.notEqual(r.status, 0);
    assert.match(r.stderr, /docs\/bad\.html:\d+ \[שגיאה\/error img-alt\]/);
    assert.match(r.stderr, /commit aborted/);
    put(repo, 'docs/bad.html', page('<h1>ok</h1>'));
    put(repo, 'node_modules/x/y.html', '<img src=a>');
    r = git(repo, 'commit', '-q', '-m', 'good');
    assert.equal(r.status, 0, r.stderr);
  } finally { rmSync(repo, { recursive: true, force: true }); }
});
