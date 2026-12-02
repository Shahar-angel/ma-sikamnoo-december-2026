import test from 'node:test';
import assert from 'node:assert/strict';
import { parseArgs, report, toUrl, DEFAULT_CHROME } from './lib.mjs';

test('parseArgs: targets, chrome default/env/flag, states', () => {
  assert.equal(parseArgs(['a.html']).chrome, DEFAULT_CHROME);
  assert.equal(parseArgs(['a.html'], { A11Y_CHROME: 'X' }).chrome, 'X');
  const o = parseArgs(['a.html', 'http://x/', '--chrome', 'Y', '--state', 'sheet=document.title="a=b"']);
  assert.deepEqual(o.targets, ['a.html', 'http://x/']);
  assert.equal(o.chrome, 'Y');
  assert.deepEqual(o.states, [{ name: 'sheet', code: 'document.title="a=b"' }]);
  assert.throws(() => parseArgs(['--state', 'bad']));
});
test('toUrl keeps urls, converts paths', () => {
  assert.equal(toUrl('http://127.0.0.1:1/'), 'http://127.0.0.1:1/');
  assert.match(toUrl('docs/status.html'), /^file:\/\/\/.*docs\/status\.html$/);
});
test('report counts violations and reports clean', () => {
  const v = { id: 'label', impact: 'critical', help: 'h', nodes: [{ target: ['#a'] }] };
  const bad = report([{ target: 'p', viewport: '320', violations: [v] }]);
  assert.equal(bad.total, 1);
  assert.match(bad.text, /FAIL p @320/);
  assert.match(bad.text, /#a/);
  const good = report([{ target: 'p', state: 's', viewport: '1280', violations: [] }]);
  assert.equal(good.total, 0);
  assert.match(good.text, /ok {3}p \[s\]/);
});
