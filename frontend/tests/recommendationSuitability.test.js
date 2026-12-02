
import assert from "node:assert/strict";
import test from "node:test";

import {
  getRecommendationSuitability,
} from "../src/utils/recommendationSuitability.js";

const completeBreakdown = {
  skills: { score: 50, available: true },
  role: { score: 20 },
  location: { score: 15 },
  experience: { score: 15 },
};

const fresherProfile = {
  skills: ["Python", "SQL"],
  preferred_roles: ["Data Analyst"],
  preferred_locations: ["Bengaluru"],
  experience_level: "Fresher",
};

test("strong evidence across all dimensions is Good Fit", () => {
  const result = getRecommendationSuitability(
    { title: "Data Analyst", experience: "0-1 years" },
    fresherProfile,
    completeBreakdown
  );

  assert.deepEqual(result, {
    level: "good",
    label: "Good Fit",
  });
});

test("missing job skill evidence is Partial Fit, not Stretch", () => {
  const result = getRecommendationSuitability(
    { title: "Data Analyst", experience: "Not specified" },
    fresherProfile,
    {
      ...completeBreakdown,
      skills: { score: 0, available: false },
      experience: { score: 7 },
    }
  );

  assert.deepEqual(result, {
    level: "partial",
    label: "Partial Fit",
  });
});

test("senior role is Not Suitable for a fresher", () => {
  const result = getRecommendationSuitability(
    { title: "Senior Data Analyst", experience: "Not specified" },
    fresherProfile,
    completeBreakdown
  );

  assert.deepEqual(result, {
    level: "not-suitable",
    label: "Not Suitable",
  });
});

test("explicit experience mismatch is Not Suitable for a fresher", () => {
  const result = getRecommendationSuitability(
    { title: "Data Analyst", experience: "3+ years" },
    fresherProfile,
    {
      ...completeBreakdown,
      experience: { score: 0 },
    }
  );

  assert.deepEqual(result, {
    level: "not-suitable",
    label: "Not Suitable",
  });
});

test("substantial evidenced skill gaps produce Stretch", () => {
  const result = getRecommendationSuitability(
    { title: "Data Analyst", experience: "0-1 years" },
    fresherProfile,
    {
      ...completeBreakdown,
      skills: { score: 20, available: true },
    }
  );

  assert.deepEqual(result, {
    level: "stretch",
    label: "Stretch",
  });
});

test("unrelated roles are Not Suitable", () => {
  const result = getRecommendationSuitability(
    { title: "Graphic Designer", experience: "0-1 years" },
    fresherProfile,
    {
      ...completeBreakdown,
      role: { score: 0 },
    }
  );

  assert.deepEqual(result, {
    level: "not-suitable",
    label: "Not Suitable",
  });
});

test("missing profile or breakdown returns Partial Fit", () => {
  assert.deepEqual(
    getRecommendationSuitability(
      { title: "Data Analyst" },
      null,
      completeBreakdown
    ),
    { level: "partial", label: "Partial Fit" }
  );

  assert.deepEqual(
    getRecommendationSuitability(
      { title: "Data Analyst" },
      fresherProfile,
      null
    ),
    { level: "partial", label: "Partial Fit" }
  );
});
