import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const appPath = new URL("../src/App.vue", import.meta.url);

test("dashboard data loads only after session restoration", async () => {
  const appSource = await readFile(appPath, "utf8");
  const mountedHook = appSource.match(/onMounted\(\(\) => \{([\s\S]*?)\}\);/)?.[1];
  const initialization = appSource.match(
    /async function initializeAuthentication\(\) \{([\s\S]*?)\n\}/,
  )?.[1];

  assert.ok(mountedHook);
  assert.ok(initialization);
  assert.match(mountedHook, /initializeAuthentication\(\)/);
  assert.match(initialization, /getAuthSession\(\)/);
  assert.match(initialization, /Promise\.all\(\[\s*loadJobs\(\),\s*loadSavedJobs\(\),\s*loadApplications\(\)/);
});

test("profile load failures are non-blocking and reported separately from job failures", async () => {
  const appSource = await readFile(appPath, "utf8");

  assert.match(appSource, /loadDashboardData\(/);
  assert.match(appSource, /profileError\.value\s*=\s*dashboardData\.profileError/);
  assert.match(appSource, /v-if="profileError"/);
  assert.match(
    appSource,
    /Unable to load jobs\. Please check that your backend is running\./
  );
});

test("provider feedback is displayed and total failures use the error state", async () => {
  const appSource = await readFile(appPath, "utf8");

  assert.match(appSource, /getJobProviderFeedback\(jobsResponse\)/);
  assert.match(appSource, /v-if="jobProviderFeedback"/);
  assert.match(appSource, /providerFeedback\?\.kind === "error"/);
  assert.match(appSource, /error\.value = providerFeedback\.message/);
  assert.match(appSource, /jobs\.value = Array\.isArray\(jobsResponse\)/);
  assert.match(
    appSource,
    /"Job discovery disabled"/,
  );
  assert.match(appSource, /"No jobs found"/);
  assert.match(appSource, /"Try another keyword or location\."/);
});

test("save and remove operations update both saved-job state collections", async () => {
  const appSource = await readFile(appPath, "utf8");

  assert.match(
    appSource,
    /savedJobs\.value = upsertSavedJob\(savedJobs\.value,\s*response\.job\)/,
  );
  assert.match(
    appSource,
    /savedJobs\.value = removeSavedJob\(savedJobs\.value,\s*savedJobId\)/,
  );
  assert.match(
    appSource,
    /savedJobIds\.value = getSavedJobIds\(savedJobs\.value\)/,
  );
});
