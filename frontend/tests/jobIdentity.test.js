import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import {
  normalizeJobId,
  sameJobId,
} from "../src/utils/jobIdentity.js";

test("numeric and string forms of a job ID compare consistently", () => {
  assert.equal(normalizeJobId(730001), "730001");
  assert.equal(sameJobId(730001, "730001"), true);
});

test("provider namespaces keep otherwise similar IDs distinct", () => {
  assert.equal(
    sameJobId("adzuna-123", "greenhouse-board-123"),
    false,
  );
});

test("missing IDs never match", () => {
  assert.equal(sameJobId(null, null), false);
  assert.equal(sameJobId(undefined, "123"), false);
});

test("dashboard saved and applied checks use normalized ID equality", async () => {
  const appSource = await readFile(
    new URL("../src/App.vue", import.meta.url),
    "utf8",
  );

  assert.match(appSource, /function isJobSaved\(jobId\)/);
  assert.match(appSource, /sameJobId\(savedJobId,\s*jobId\)/);
  assert.match(appSource, /sameJobId\(app\.job_id,\s*jobId\)/);
  assert.match(
    appSource,
    /savedJobIds\.value = getSavedJobIds\(savedJobs\.value\)/,
  );
});
