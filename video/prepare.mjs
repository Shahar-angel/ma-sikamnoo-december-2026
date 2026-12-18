// Copies the screens the demo test captured (docs/images/demo-*.png), the app logo and the Heebo font into video/assets/ (git-ignored), so a new capture changes the video.
import { copyFileSync, mkdirSync, existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');
const shots = process.argv[2] || join(root, 'docs/images'); // CI passes the folder the demo test just wrote
const copies = [
  ...['landing', 'home', 'ai-card', 'customer-card', 'portal-estimate', 'final-bill'].map((n) => [join(shots, `demo-${n}.png`), `video/assets/shots/${n}.png`]),
  ['frontend/assets/logo.svg', 'video/assets/logo.svg'],
  ['frontend/assets/heebo-hebrew-wght-normal.woff2', 'video/assets/fonts/heebo-hebrew.woff2'],
  ['frontend/assets/heebo-latin-wght-normal.woff2', 'video/assets/fonts/heebo-latin.woff2'],
];
for (const [from, to] of copies) {
  if (!existsSync(resolve(root, from))) { console.error('missing ' + from); process.exit(1); }
  mkdirSync(dirname(resolve(root, to)), { recursive: true });
  copyFileSync(resolve(root, from), resolve(root, to));
}
console.log('video assets ready');
