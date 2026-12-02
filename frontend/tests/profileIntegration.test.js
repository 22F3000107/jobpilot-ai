import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const appPath = new URL("../src/App.vue", import.meta.url);
const profileFormPath = new URL(
  "../src/components/ProfileForm.vue",
  import.meta.url,
);
const matchScoringPath = new URL(
  "../src/utils/matchScoring.js",
  import.meta.url,
);

test("a successful profile save updates the profile used by dashboard scoring", async () => {
  const [appSource, profileFormSource, matchScoringSource] = await Promise.all([
    readFile(appPath, "utf8"),
    readFile(profileFormPath, "utf8"),
    readFile(matchScoringPath, "utf8"),
  ]);

  assert.match(
    profileFormSource,
    /emit\("profile-saved", response\.profile\)/,
  );
  assert.match(
    appSource,
    /@profile-saved="handleProfileSaved"/,
  );
  assert.match(
    appSource,
    /function handleProfileSaved\(updatedProfile\)\s*\{\s*profile\.value = updatedProfile;\s*currentPage\.value = 1;\s*\}/,
  );
  assert.match(
    appSource,
    /calculateMatchScore\(\s*job,\s*profile\.value\s*\)/,
  );
  assert.match(
    appSource,
    /match_breakdown:\s*match\.breakdown/,
  );
  assert.match(
    matchScoringSource,
    /scoreExperienceMatch\(\s*userProfile,\s*job,?\s*\)/,
  );
  assert.doesNotMatch(
    appSource,
    /(?:userProfile|profile\.value\?)\.experience\b/,
  );
});
