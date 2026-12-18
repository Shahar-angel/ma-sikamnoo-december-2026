import test from 'node:test';
import assert from 'node:assert/strict';
import { needed } from './video-check.mjs';

test('video sources and demo screenshots trigger the check', () => {
  assert.ok(needed(['video/compositions/pain.html']));
  assert.ok(needed(['docs/images/demo-home.png']));
});
test('generated assets, renders and unrelated files do not', () => {
  assert.ok(!needed(['video/assets/shots/home.png', 'video/assets/fonts/x.woff2', 'video/renders/a.mp4', 'video/.hyperframes/x.json']));
  assert.ok(!needed(['frontend/js/a.js', 'docs/images/1-yossi-agent.png', '']));
});
