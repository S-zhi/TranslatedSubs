import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.window = {
  APP_CONFIG: {
    USE_MOCK: false,
    API_BASE_URL: "http://localhost:8000",
    API_TIMEOUT_MS: 15000,
  },
};

const {
  SUBTITLE_EXPORT_OPTIONS,
  VIDEO_MISSING_TITLE,
  checkVideoAvailability,
  dubbedTrackState,
  isVideoKnownMissing,
  shouldUseDesktopExport,
  subtitleExportUrl,
} = await import("../js/ui-preview.js");

test("missing resource uses the explicit missing-video copy", () => {
  assert.equal(VIDEO_MISSING_TITLE, "视频找不到了");
  assert.equal(
    isVideoKnownMissing({ resourceStatus: "MISSING", needSubtitle: true }, "video"),
    true,
  );
});

test("source track is only known missing for download-only tasks", () => {
  assert.equal(
    isVideoKnownMissing({ resourceStatus: "MISSING", needSubtitle: true }, "source"),
    false,
  );
  assert.equal(
    isVideoKnownMissing({ resourceStatus: "MISSING", needSubtitle: false }, "source"),
    true,
  );
});

test("409 preflight is unavailable and never creates a player", async () => {
  let requestOptions;
  const available = await checkVideoAvailability("/api/tasks/missing/download", async (_, options) => {
    requestOptions = options;
    return { ok: false, status: 409 };
  });

  assert.equal(available, false);
  assert.equal(requestOptions.method, "HEAD");
  assert.equal(requestOptions.cache, "no-store");
});

test("successful preflight marks the video available", async () => {
  const available = await checkVideoAvailability("/api/tasks/ready/download", async () => ({
    ok: true,
    status: 204,
  }));
  assert.equal(available, true);
});

test("preflight timeout falls back to unavailable", async () => {
  const available = await checkVideoAvailability(
    "/api/tasks/stalled/download",
    (_, { signal }) => new Promise((_, reject) => {
      signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), {
        once: true,
      });
    }),
    1,
  );
  assert.equal(available, false);
});

test("dubbed track is disabled with explicit cleaned hint when ttsStatus is MISSING", () => {
  assert.deepEqual(dubbedTrackState({ ttsStatus: "MISSING" }), {
    disabled: true,
    title: "配音视频已清理或不可用",
  });
  assert.deepEqual(dubbedTrackState({ ttsStatus: "SUCCESS" }), {
    disabled: false,
    title: "",
  });
  assert.equal(isVideoKnownMissing({ resourceStatus: "AVAILABLE", ttsStatus: "MISSING" }, "dubbed"), true);
  assert.equal(isVideoKnownMissing({ resourceStatus: "AVAILABLE", ttsStatus: "SUCCESS" }, "dubbed"), false);
});

test("subtitle export options cover translated/original SRT and VTT with safe desktop routing", () => {
  assert.deepEqual(
    SUBTITLE_EXPORT_OPTIONS.map(({ locale, format }) => `${locale}:${format}`),
    ["translated:srt", "translated:vtt", "original:srt", "original:vtt"],
  );
  assert.equal(
    subtitleExportUrl("task_99", SUBTITLE_EXPORT_OPTIONS[0]),
    "http://localhost:8000/api/tasks/task_99/subtitle",
  );
  assert.equal(
    subtitleExportUrl("task_99", SUBTITLE_EXPORT_OPTIONS[1]),
    "http://localhost:8000/api/tasks/task_99/subtitle?format=vtt",
  );
  assert.equal(
    subtitleExportUrl("task_99", SUBTITLE_EXPORT_OPTIONS[2]),
    "http://localhost:8000/api/tasks/task_99/subtitle?locale=original",
  );
  assert.equal(
    subtitleExportUrl("task_99", SUBTITLE_EXPORT_OPTIONS[3]),
    "http://localhost:8000/api/tasks/task_99/subtitle?locale=original&format=vtt",
  );

  assert.equal(shouldUseDesktopExport("video"), true);
  assert.equal(shouldUseDesktopExport("subtitle"), true);
  assert.equal(shouldUseDesktopExport("subtitle", { locale: "translated", format: "srt" }), true);
  assert.equal(shouldUseDesktopExport("subtitle", { locale: "translated", format: "vtt" }), false);
  assert.equal(shouldUseDesktopExport("subtitle", { locale: "original", format: "srt" }), false);
  assert.equal(shouldUseDesktopExport("subtitle", { locale: "original", format: "vtt" }), false);
});
