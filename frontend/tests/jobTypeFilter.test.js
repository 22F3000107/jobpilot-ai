import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { getFresherSuitability } from "../src/utils/jobIndicators.js";
import {
  matchesJobTypeFilter,
  matchesRemoteOnlyFilter,
} from "../src/utils/jobFilters.js";

test("Fresher Friendly matches jobs classified as fresher-friendly", () => {
  const job = {
    title: "Junior Data Analyst",
    experience: "0-1 years",
    job_type: "Full-time",
  };
  const suitability = getFresherSuitability(job);

  assert.equal(suitability.level, "friendly");
  assert.equal(
    matchesJobTypeFilter({ ...job, suitability: suitability.level }, "Fresher"),
    true,
  );
});

test("Fresher Friendly excludes jobs requiring experience", () => {
  const job = {
    title: "Data Analyst",
    experience: "3+ years",
    job_type: "Full-time",
  };
  const suitability = getFresherSuitability(job);

  assert.equal(suitability.level, "mismatch");
  assert.equal(
    matchesJobTypeFilter({ ...job, suitability: suitability.level }, "Fresher"),
    false,
  );
});

test("Fresher Friendly excludes jobs with unspecified experience", () => {
  const job = {
    title: "Product Analyst",
    experience: "Not specified",
    job_type: "Full-time",
  };
  const suitability = getFresherSuitability(job);

  assert.equal(suitability.level, "unknown");
  assert.equal(
    matchesJobTypeFilter({ ...job, suitability: suitability.level }, "Fresher"),
    false,
  );
});

test("ordinary employment-type filters keep matching job_type behavior", () => {
  assert.equal(
    matchesJobTypeFilter({ job_type: "Full-time" }, "Full-time"),
    true,
  );
  assert.equal(
    matchesJobTypeFilter({ job_type: "Internship" }, "Full-time"),
    false,
  );
  assert.equal(
    matchesJobTypeFilter({ job_type: "Full-time" }, ""),
    true,
  );
});

test("job-age filtering remains a separate condition in the dashboard pipeline", async () => {
  const appSource = await readFile(
    new URL("../src/App.vue", import.meta.url),
    "utf8",
  );

  assert.match(
    appSource,
    /matchesJobTypeFilter\(\s*job,\s*selectedJobType,\s*\)/,
  );
  assert.match(
    appSource,
    /const matchesJobAge =[\s\S]*?return matchesKeyword && matchesLocation && matchesJobType && matchesMinMatch && matchesRemote && matchesJobAge;/,
  );
  assert.match(
    appSource,
    /matchesJobAgeFilter\(\s*job\.created,\s*jobAge\.value\s*\)/,
  );
});


test("Remote Only includes explicitly remote locations", () => {
  for (const location of [
    "Remote, India",
    "Remote, United States",
    "Remote",
    "Work from home",
    "WFH",
  ]) {
    assert.equal(
      matchesRemoteOnlyFilter({ location }),
      true,
      location,
    );
  }
});

test("Remote Only excludes onsite, hybrid, and unknown locations", () => {
  for (const location of [
    "Bengaluru, India",
    "Hybrid, Bengaluru",
    "Unknown Location",
    "",
  ]) {
    assert.equal(
      matchesRemoteOnlyFilter({ location }),
      false,
      location,
    );
  }
});

test("Remote Sensing in a job title does not imply remote work", () => {
  assert.equal(
    matchesRemoteOnlyFilter({
      title: "Remote Sensing Data Analyst",
      location: "Bengaluru, India",
      job_type: "Full-time",
    }),
    false,
  );
});

test("Remote Only does not mistake hybrid jobs for fully remote jobs", () => {
  assert.equal(
    matchesRemoteOnlyFilter({
      title: "Data Analyst",
      location: "Hybrid - Remote, Bengaluru",
    }),
    false,
  );
});
