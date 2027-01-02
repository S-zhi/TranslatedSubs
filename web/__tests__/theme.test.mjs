import { readFileSync } from 'node:fs';
import { LOCALIZED_TEXT } from '../js/locales.js';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { initTheme } from '../js/theme.js';

function setup(t, { dark = false, saved = null, legacy = false, blocked = false, initial = 'auto' } = {}) {
  const root = new Map([['data-theme', initial]]);
  const label = LOCALIZED_TEXT.en['切换深色 / 浅色'];
  assert.ok(label);
  const attributes = new Map([['aria-label', label]]);
  const changes = [];
  const clicks = [];
  const button = {
    setAttribute: (name, value) => attributes.set(name, value),
    addEventListener(name, fn) {
      assert.equal(name, 'click');
      clicks.push(fn);
    },
  };
  const media = { matches: dark, addListener: fn => changes.push(fn) };
  if (!legacy) {
    media.addEventListener = (name, fn) => {
      assert.equal(name, 'change');
      changes.push(fn);
    };
    media.addListener = () => assert.fail('Prefer the modern change event');
  }
  const storage = new Map([['subtrans_theme', saved]]);
  const globals = {
    document: {
      documentElement: {
        getAttribute: name => root.get(name),
        setAttribute: (name, value) => root.set(name, value),
      },
      querySelector(selector) {
        assert.equal(selector, '#themeToggle');
        return button;
      },
    },
    window: {
      matchMedia(query) {
        assert.equal(query, '(prefers-color-scheme: dark)');
        return media;
      },
    },
    localStorage: {
      getItem(key) {
        if (blocked) throw new Error('Storage unavailable');
        return storage.get(key);
      },
      setItem(key, value) {
        if (blocked) throw new Error('Storage unavailable');
        storage.set(key, value);
      },
    },
  };
  for (const [key, value] of Object.entries(globals)) {
    const previous = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { configurable: true, value });
    t.after(() => {
      if (previous) Object.defineProperty(globalThis, key, previous);
      else delete globalThis[key];
    });
  }
  initTheme();
  return {
    expectTheme(mode, isDark) {
      assert.equal(root.get('data-theme'), mode);
      assert.match(button.innerHTML, isDark ? /ph-sun/ : /ph-moon/);
      assert.equal(attributes.get('aria-label'), label, 'preserve the localized toggle label');
    },
    change(matches) {
      media.matches = matches;
      changes.forEach(fn => fn({ matches }));
    },
    click: () => clicks.forEach(fn => fn()),
    preference: () => storage.get('subtrans_theme'),
    listenerCount: () => changes.length,
  };
}

for (const dark of [false, true]) {
  const mode = dark ? 'dark' : 'light';
  test(`starts in system ${mode} mode and follows changes in both directions`, t => {
    const ui = setup(t, { dark });
    ui.expectTheme('auto', dark);
    ui.change(!dark);
    ui.expectTheme('auto', !dark);
    ui.change(dark);
    ui.expectTheme('auto', dark);
    assert.equal(ui.preference(), null);
  });

  test(`saved ${mode} mode takes priority over the system`, t => {
    const ui = setup(t, { dark: !dark, saved: mode });
    ui.expectTheme(mode, dark);
    ui.change(dark);
    ui.change(!dark);
    ui.expectTheme(mode, dark);
    assert.equal(ui.preference(), mode);
  });
}

for (const saved of ['auto', 'system']) {
  test(`saved ${saved} follows the system with legacy matchMedia`, t => {
    const ui = setup(t, { saved, legacy: true });
    ui.expectTheme('auto', false);
    ui.change(true);
    ui.expectTheme('auto', true);
    assert.equal(ui.preference(), saved);
  });
}

test('reinitializing keeps one listener and a click toggles from the latest system mode', t => {
  const ui = setup(t);
  initTheme();
  assert.equal(ui.listenerCount(), 1);
  ui.change(true);
  ui.click();
  ui.expectTheme('light', false);
  assert.equal(ui.preference(), 'light');
  ui.change(false);
  ui.change(true);
  ui.expectTheme('light', false);
  ui.click();
  ui.change(false);
  ui.expectTheme('dark', true);
  assert.equal(ui.preference(), 'dark');
});

test('blocked storage still allows following the system and then overriding it', t => {
  const ui = setup(t, { blocked: true, initial: null });
  ui.change(true);
  ui.expectTheme('auto', true);
  ui.click();
  ui.change(false);
  ui.change(true);
  ui.expectTheme('light', false);
  assert.equal(ui.preference(), null);
});

test('an explicit root theme survives inaccessible storage', t => {
  const ui = setup(t, { blocked: true, initial: 'dark' });
  ui.expectTheme('dark', true);
  ui.change(true);
  ui.change(false);
  ui.expectTheme('dark', true);
});

function luminance(rgb) {
  const [r, g, b] = rgb.map(channel => {
    const x = channel / 255;
    return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

test('probe history badges maintain 4.5:1 text contrast over the item background', t => {
  const base = readFileSync(new URL('../styles/base.css', import.meta.url), 'utf8');
  const probe = readFileSync(new URL('../styles/probe.css', import.meta.url), 'utf8');
  const [, surface] = probe.match(/\.probe-history__item\s*\{[^}]*background:\s*var\((--[\w-]+)\)/);
  for (const theme of [':root', ':root[data-theme="dark"]', ':root[data-theme="auto"]']) {
    const block = base.split(theme)[1].split('}')[0];
    const colors = Object.fromEntries([...block.matchAll(/(--[\w-]+):\s*#([\da-f]{6})/gi)]
      .map(([, name, hex]) => [name, hex.match(/../g).map(pair => parseInt(pair, 16))]));
    for (const state of ['ok', 'fail']) {
      const badge = probe.split(`.probe-history__badge.is-${state}`)[1].split('}')[0];
      const [, token] = badge.match(/\bcolor:\s*var\((--[\w-]+)\)/);
      const [r, g, b, alpha] = badge.match(/background:\s*rgba\(([^)]+)\)/)[1].split(',').map(Number);
      const background = [r, g, b].map((c, i) => c * alpha + colors[surface][i] * (1 - alpha));
      const fg = luminance(colors[token]);
      const bg = luminance(background);
      const ratio = (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05);
      const result = `${theme} ${state} ${ratio.toFixed(2)}:1`;
      t.diagnostic(result);
      assert.ok(ratio >= 4.5, result);
    }
  }
});
