import assert from "node:assert/strict";
import test from "node:test";

import { getMatchedSavedJobs } from "../src/utils/savedJobScoring.js";
import { calculateMatchScore } from "../src/utils/matchScoring.js";

const savedJob = {
  id: 1,
  job_id: "123",
  title: "Data Analyst",
  match_score: 65,
};

const fullJob = {
  id: 123,
  title: "Data Analyst",
  company: "Example",
  location: "Bengaluru, India",
  experience: "0-1 years",
  skills: ["Python", "SQL"],
};

const profile = {
  skills: ["Python", "SQL"],
  preferred_roles: ["Data Analyst"],
  preferred_locations: ["Bengaluru"],
  experience_level: "Fresher",
};

test("saved job uses a fresh score when its full job record is available", () => {
  const result = getMatchedSavedJobs(
    [savedJob],
    [fullJob],
    profile,
  );

  const expected = calculateMatchScore(fullJob, profile);

  assert.equal(result[0].displayedMatchScore, expected.score);
  assert.equal(result[0].matchScoreSource, "current");
});

test("saved job retains its saved-time score when its full record is unavailable", () => {
  const result = getMatchedSavedJobs(
    [savedJob],
    [],
    profile,
  );

  assert.equal(result[0].displayedMatchScore, 65);
  assert.equal(result[0].matchScoreSource, "saved-time");
});

test("saved job does not display a personalized score when profile is missing", () => {
  const result = getMatchedSavedJobs(
    [savedJob],
    [fullJob],
    null,
  );

  assert.equal(result[0].displayedMatchScore, null);
  assert.equal(result[0].matchScoreSource, "profile-required");
});

test("saved-job score responds to changes in the current profile", () => {
  const updatedProfile = {
    skills: ["Java"],
    preferred_roles: ["Machine Learning Engineer"],
    preferred_locations: ["Remote India"],
    experience_level: "3+ years",
  };

  const originalResult = getMatchedSavedJobs(
    [savedJob],
    [fullJob],
    profile,
  );

  const updatedResult = getMatchedSavedJobs(
    [savedJob],
    [fullJob],
    updatedProfile,
  );

  assert.notEqual(
    originalResult[0].displayedMatchScore,
    updatedResult[0].displayedMatchScore,
  );
});
