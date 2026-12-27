import assert from 'node:assert/strict';
import { readFile, access } from 'node:fs/promises';
import test from 'node:test';

test('film section uses the official promotional assets and labels', async () => {
  const component = await readFile(new URL('../src/components/VideoSection.jsx', import.meta.url), 'utf8');
  for (const extension of ['mp4', 'webp']) {
    const path = `../../../docs/assets/translatedsubs-promo.${extension}`;
    assert.ok(component.includes(path));
    await access(new URL(`../../docs/assets/translatedsubs-promo.${extension}`, import.meta.url));
  }
  assert.match(component, /width="1280"/);
  assert.match(component, /height="720"/);
  assert.match(component, /00:40 · 720p/);
  assert.doesNotMatch(component, /promo-placeholder|autoPlay/);
});
