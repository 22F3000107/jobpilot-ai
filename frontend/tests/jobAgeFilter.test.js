import assert from "node:assert/strict";
import test from "node:test";

import { matchesJobAgeFilter } from "../src/utils/jobAgeFilter.js";

const now = new Date("2026-11-28T12:00:00.000Z");

test("the selected age window includes valid dates within its boundary", () => {
  assert.equal(
    matchesJobAgeFilter("2026-11-27T12:00:00Z", "1", now),
    true
  );
  assert.equal(
    matchesJobAgeFilter("2026-11-27T11:59:59Z", "1", now),
    false
  );
});

test("missing and invalid publication dates are rejected", () => {
  assert.equal(matchesJobAgeFilter(null, "7", now), false);
  assert.equal(matchesJobAgeFilter("", "7", now), false);
  assert.equal(
    matchesJobAgeFilter("not-a-date", "7", now),
    false
  );
  assert.equal(
    matchesJobAgeFilter("2026-02-31T12:00:00Z", "7", now),
    false
  );
});

test("future publication dates are rejected, including for all ages", () => {
  assert.equal(
    matchesJobAgeFilter("2026-11-28T12:00:01Z", "30", now),
    false
  );
  assert.equal(
    matchesJobAgeFilter("2026-11-28T12:00:01Z", "all", now),
    false
  );
});

test("timezone-less publication timestamps are interpreted as UTC", () => {
  assert.equal(
    matchesJobAgeFilter("2026-11-28T11:00:00", "1", now),
    true
  );
});

test("all ages accepts old valid dates but still rejects missing dates", () => {
  assert.equal(
    matchesJobAgeFilter("2020-01-01", "all", now),
    true
  );
  assert.equal(matchesJobAgeFilter(undefined, "all", now), false);
});
