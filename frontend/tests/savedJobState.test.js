import assert from "node:assert/strict";
import test from "node:test";

import {
  getSavedJobIds,
  removeSavedJob,
  upsertSavedJob,
} from "../src/utils/savedJobState.js";

test("saving a job upserts its record and synchronizes normalized IDs", () => {
  const existing = [
    { id: 1, job_id: 123, title: "Old title" },
    { id: 2, job_id: "greenhouse-board-456", title: "Engineer" },
  ];
  const savedJob = {
    id: 3,
    job_id: "123",
    title: "Data Analyst",
  };

  const updated = upsertSavedJob(existing, savedJob);

  assert.deepEqual(updated, [
    savedJob,
    { id: 2, job_id: "greenhouse-board-456", title: "Engineer" },
  ]);
  assert.deepEqual(getSavedJobIds(updated), [
    "123",
    "greenhouse-board-456",
  ]);
});

test("removing a saved row keeps saved records and IDs synchronized", () => {
  const existing = [
    { id: 1, job_id: "adzuna-123" },
    { id: 2, job_id: "greenhouse-board-456" },
  ];
  const updated = removeSavedJob(existing, 1);

  assert.deepEqual(updated, [{ id: 2, job_id: "greenhouse-board-456" }]);
  assert.deepEqual(getSavedJobIds(updated), ["greenhouse-board-456"]);
});
