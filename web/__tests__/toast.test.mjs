import { test } from 'node:test';
import assert from 'node:assert/strict';
import { toast } from '../js/toast.js';

function setup(t) {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const span = {};
  const classes = new Set();
  const node = {
    hidden: true,
    classList: {
      add: name => classes.add(name),
      remove: name => classes.delete(name),
    },
    querySelector: selector => selector === 'span' ? span : null,
  };
  const frames = new Map();
  let nextId = 0;
  const mocks = {
    document: { querySelector: selector => selector === '#toast' ? node : null },
    requestAnimationFrame(callback) {
      const id = nextId++;
      frames.set(id, callback);
      return id;
    },
    cancelAnimationFrame: id => frames.delete(id),
  };
  for (const [key, value] of Object.entries(mocks)) {
    const original = Object.getOwnPropertyDescriptor(globalThis, key);
    t.after(() => {
      if (original) Object.defineProperty(globalThis, key, original);
      else delete globalThis[key];
    });
    globalThis[key] = value;
  }

  return {
    node, span, frames,
    tick: ms => t.mock.timers.tick(ms),
    render() {
      for (const [id, callback] of [...frames]) {
        frames.delete(id);
        callback();
      }
    },
    check(hidden, shown) {
      assert.equal(node.hidden, hidden, 'hidden');
      assert.equal(classes.has('is-show'), shown, 'is-show');
    },
  };
}

function checkLifetime({ tick, check }) {
  check(false, true);
  tick(2599);
  check(false, true);
  tick(1);
  check(false, false);
  tick(239);
  check(false, false);
  tick(1);
  check(true, false);
}

test('toast shows on the next frame and fades after 2600ms for 240ms', t => {
  const ui = setup(t);
  toast('Saved');
  assert.match(ui.node.innerHTML, /ph-info/);
  assert.equal(ui.span.textContent, 'Saved');
  ui.check(false, false);
  ui.render();
  checkLifetime(ui);
});

test('a replacement during fade-out survives the original hide deadline', t => {
  const ui = setup(t);
  toast('First');
  ui.render();
  ui.tick(2600);
  ui.check(false, false);
  ui.tick(120);
  toast('Second');
  ui.render();
  assert.equal(ui.span.textContent, 'Second');
  checkLifetime(ui);
});

test('rapid updates replace the message and restart the dismissal clock', t => {
  const ui = setup(t);
  for (const msg of ['First', 'Second']) {
    toast(msg);
    ui.render();
    ui.tick(50);
  }
  toast('<error>', 'ph-warning');
  ui.render();
  assert.equal(ui.span.textContent, '<error>');
  assert.doesNotMatch(ui.node.innerHTML, /<error>/);
  assert.match(ui.node.innerHTML, /ph-warning/);
  checkLifetime(ui);
});

test('only the latest animation frame remains queued before rendering', t => {
  const ui = setup(t);
  toast('First');
  toast('Second');
  toast('Third');
  assert.deepEqual([...ui.frames.keys()], [2]);
  ui.check(false, false);
  ui.render();
  ui.check(false, true);
  assert.equal(ui.span.textContent, 'Third');
});
