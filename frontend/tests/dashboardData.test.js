import assert from "node:assert/strict";
import test from "node:test";

import { loadDashboardData } from "../src/utils/dashboardData.js";

test("jobs remain available when loading the profile fails", async () => {
  const jobs = [{ id: "adzuna-1" }];
  const profileError = new Error("Profile unavailable");

  const result = await loadDashboardData(
    async () => jobs,
    async () => {
      throw profileError;
    }
  );

  assert.equal(result.jobs, jobs);
  assert.equal(result.profile, null);
  assert.equal(result.profileError, profileError);
});

test("a jobs failure remains a failed dashboard load", async () => {
  const jobsError = new Error("Jobs unavailable");

  await assert.rejects(
    loadDashboardData(
      async () => {
        throw jobsError;
      },
      async () => ({ skills: [] })
    ),
    jobsError
  );
});
