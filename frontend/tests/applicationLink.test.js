import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { isSafeApplicationUrl } from "../src/utils/safeApplicationUrl.js";

test("safe application URLs require an absolute HTTP or HTTPS destination", () => {
  assert.equal(isSafeApplicationUrl("https://example.test/apply"), true);
  assert.equal(isSafeApplicationUrl("http://example.test/jobs/123"), true);

  for (const value of [
    "",
    null,
    "/jobs/123",
    "javascript:alert(1)",
    "https://user:pass@example.test/apply",
    "https://example.test:invalid/apply",
    "https://bad host.example/apply",
  ]) {
    assert.equal(isSafeApplicationUrl(value), false, String(value));
  }
});

test("Apply Now is conditional and missing URLs show an unavailable state", async () => {
  const appSource = await readFile(
    new URL("../src/App.vue", import.meta.url),
    "utf8",
  );

  assert.match(
    appSource,
    /<a\s+v-if="isSafeApplicationUrl\(selectedJob\.apply_url\)"[\s\S]*?>\s*Apply Now/,
  );
  assert.match(
    appSource,
    /<span\s+v-else[\s\S]*?>\s*Application link unavailable\s*<\/span>/,
  );
});
