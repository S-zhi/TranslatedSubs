import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.window = {
  APP_CONFIG: {
    USE_MOCK: false,
    API_BASE_URL: "http://localhost:8000",
    API_TIMEOUT_MS: 15000,
  },
};

const { fmtTime, parseTime, validateRow } = await import("../js/ui-editor.js");

function makeInput(value) {
  const classes = new Set();
  return {
    value,
    classList: {
      toggle(name, force) {
        if (force) classes.add(name);
        else classes.delete(name);
      },
      contains(name) {
        return classes.has(name);
      },
    },
  };
}

function makeMockRow(startValue, endValue) {
  const startInput = makeInput(startValue);
  const endInput = makeInput(endValue);
  return {
    startInput,
    endInput,
    querySelector(selector) {
      if (selector === '[data-field="start"]') return startInput;
      if (selector === '[data-field="end"]') return endInput;
      return null;
    },
  };
}

test("parseTime parses SS, MM:SS, and HH:MM:SS formats with dot or comma milliseconds", () => {
  assert.equal(parseTime("01:02:03,456"), 3723.456);
  assert.equal(parseTime("01:02:03.456"), 3723.456);
  assert.equal(parseTime("  01:02:03  "), 3723);
  assert.equal(parseTime("00:02:03.456"), 123.456);
  assert.equal(parseTime("02:03.456"), 123.456);
  assert.equal(parseTime("02:03,456"), 123.456);
  assert.equal(parseTime("123.456"), 123.456);
  assert.equal(parseTime("123,456"), 123.456);
  assert.equal(parseTime("0"), 0);
  // 兼容旧版两段式超过 60 分钟的输入
  assert.equal(parseTime("75:12.300"), 4512.3);
});

test("parseTime rejects out-of-range minutes/seconds and malformed inputs", () => {
  const invalidCases = [
    "01:65.000",
    "01:60.000",
    "01:60:00.000",
    "01:02:60.000",
    "-1",
    "-01:02.000",
    "",
    "   ",
    null,
    undefined,
    "abc",
    "01:02:03:04",
    "01,2:03.456",
    "1,23,456",
    ":",
    "01:",
    ":23",
    "01:02:",
    "1e3",
  ];
  for (const input of invalidCases) {
    assert.ok(Number.isNaN(parseTime(input)), `expected NaN for ${JSON.stringify(input)}`);
  }
});

test("fmtTime formats short/long durations, forceHours, and millisecond rounding boundaries", () => {
  assert.equal(fmtTime(0), "00:00.000");
  assert.equal(fmtTime(12.3), "00:12.300");
  assert.equal(fmtTime(12.3, { forceHours: true }), "00:00:12.300");
  assert.equal(fmtTime(59.9996), "01:00.000");
  assert.equal(fmtTime(3599.9996), "01:00:00.000");
  assert.equal(fmtTime(3600), "01:00:00.000");
  assert.equal(fmtTime(4512.3), "01:15:12.300");
  assert.equal(fmtTime(NaN), "00:00.000");
  assert.equal(fmtTime(NaN, { forceHours: true }), "00:00:00.000");
  assert.equal(fmtTime(-5), "00:00.000");
});

test("over-1-hour timestamps round-trip losslessly with millisecond precision", () => {
  for (const sec of [3600, 3723.456, 4512.3, 36000.789]) {
    const formatted = fmtTime(sec);
    const parsed = parseTime(formatted);
    const rounded = Math.round(parsed * 1000) / 1000;
    assert.equal(rounded, sec);
  }
});

test("validateRow flags invalid minutes/seconds and accepts valid HH:MM:SS timestamps", () => {
  const validRow = makeMockRow("01:02:03,456", "01:02:05.789");
  assert.equal(validateRow(validRow), true);
  assert.equal(validRow.startInput.classList.contains("is-invalid"), false);
  assert.equal(validRow.endInput.classList.contains("is-invalid"), false);

  const badSecondsRow = makeMockRow("01:65.000", "01:02:05.000");
  assert.equal(validateRow(badSecondsRow), false);
  assert.equal(badSecondsRow.startInput.classList.contains("is-invalid"), true);

  const badEndSecondsRow = makeMockRow("01:02:03.000", "01:02:65.000");
  assert.equal(validateRow(badEndSecondsRow), false);
  assert.equal(badEndSecondsRow.startInput.classList.contains("is-invalid"), false);
  assert.equal(badEndSecondsRow.endInput.classList.contains("is-invalid"), true);

  const badMinutesRow = makeMockRow("01:60:00.000", "02:00:00.000");
  assert.equal(validateRow(badMinutesRow), false);
  assert.equal(badMinutesRow.startInput.classList.contains("is-invalid"), true);

  const reversedRow = makeMockRow("01:02:05.000", "01:02:03.000");
  assert.equal(validateRow(reversedRow), false);
  assert.equal(reversedRow.startInput.classList.contains("is-invalid"), false);
  assert.equal(reversedRow.endInput.classList.contains("is-invalid"), true);
});

test("validateRow rejects zero-duration rows where end equals start", () => {
  for (const [start, end] of [
    ["01:02:03.000", "01:02:03.000"],
    ["0", "0"],
    ["00:01.500", "1.5"],
  ]) {
    const equalRow = makeMockRow(start, end);
    assert.equal(validateRow(equalRow), false);
    assert.equal(equalRow.startInput.classList.contains("is-invalid"), false);
    assert.equal(equalRow.endInput.classList.contains("is-invalid"), true);
  }
});
