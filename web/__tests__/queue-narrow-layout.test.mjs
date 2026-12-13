import { readFileSync } from "node:fs";
import { test } from "node:test";
import assert from "node:assert/strict";

const queueCss = readFileSync(new URL("../styles/queue.css", import.meta.url), "utf8");
const workbenchCss = readFileSync(new URL("../styles/workbench.css", import.meta.url), "utf8");

function mediaBlock(css, query) {
  const start = css.indexOf(query);
  assert.notEqual(start, -1, `Expected media query ${query}`);
  const openBrace = css.indexOf("{", start);
  let depth = 0;
  for (let i = openBrace; i < css.length; i += 1) {
    if (css[i] === "{") depth += 1;
    else if (css[i] === "}") {
      depth -= 1;
      if (depth === 0) return css.slice(openBrace + 1, i);
    }
  }
  throw new Error(`Unclosed media query ${query}`);
}

test("queue.css prevents horizontal blowout and separates narrow card actions", () => {
  assert.match(queueCss, /\.qrow\s*\{[^}]*grid-template-columns:\s*38px\s+minmax\(0,\s*1fr\)\s+auto/);
  assert.match(queueCss, /\.track__seg\s*\{[^}]*min-width:\s*0/);
  assert.match(queueCss, /\.qrow__error\s*\{[^}]*overflow-wrap:\s*anywhere/);
  assert.match(queueCss, /\.progress-line\s*\{[^}]*flex-wrap:\s*wrap/);

  const narrow = mediaBlock(queueCss, "@media (max-width: 560px)");
  assert.match(narrow, /\.qrow\s*\{[^}]*grid-template-columns:\s*32px\s+minmax\(0,\s*1fr\)/);
  assert.match(narrow, /\.qrow\s*\{[^}]*padding:\s*15px\s+16px/);
  assert.match(narrow, /\.qrow__actions\s*\{[^}]*padding-top:\s*10px/);
  assert.match(narrow, /\.qrow__actions\s*\{[^}]*border-top:\s*1px\s+solid/);
  assert.match(narrow, /\.skel\s*\{[^}]*grid-template-columns:\s*32px\s+minmax\(0,\s*1fr\)/);
});

test("workbench.css preserves comfortable whitespace across narrow queue breakpoints", () => {
  const tablet = mediaBlock(workbenchCss, "@media (max-width: 767px)");
  assert.match(tablet, /\.filters\s+\.chip\s*\{[^}]*white-space:\s*nowrap/);
  assert.match(tablet, /\.qrow\s*\{[^}]*padding:\s*16px/);
  assert.match(tablet, /\.qrow__url\s*\{[^}]*margin-top:\s*4px/);
  assert.match(tablet, /\.qrow__meta\s*\{[^}]*margin-top:\s*10px/);
  assert.match(tablet, /\.qrow__dyn\s*\{[^}]*margin-top:\s*14px/);
  assert.match(tablet, /\.qrow__actions\s*\{[^}]*padding-top:\s*10px/);
  assert.match(tablet, /\.skel\s*\{[^}]*padding:\s*16px/);

  const phone = mediaBlock(workbenchCss, "@media (max-width: 560px)");
  assert.match(phone, /\.qrow\s*\{[^}]*padding:\s*15px\s+16px/);
  assert.match(phone, /\.qrow__actions\s*\{[^}]*gap:\s*6px/);
  assert.match(phone, /\.skel\s*\{[^}]*padding:\s*15px\s+16px/);

  const compact = mediaBlock(workbenchCss, "@media (max-width: 380px)");
  assert.match(compact, /\.filters\s+\.chip\s*\{[^}]*padding-inline:\s*6px/);
  assert.match(compact, /\.qrow\s*\{[^}]*grid-template-columns:\s*32px\s+minmax\(0,\s*1fr\)/);
  assert.match(compact, /\.qrow\s*\{[^}]*padding:\s*14px/);
  assert.match(compact, /\.qrow__actions\s*\{[^}]*padding-top:\s*8px/);
  assert.match(compact, /\.skel\s*\{[^}]*padding:\s*14px/);
});
