import assert from "node:assert/strict";
import test from "node:test";

import { calculateMatchScore } from "../src/utils/matchScoring.js";
import { getFresherSuitability } from "../src/utils/jobIndicators.js";

test("a complete profile and job match scores 100 with a complete breakdown", () => {
  const result = calculateMatchScore(
    {
      title: "Data Engineer",
      skills: ["Python", "SQL"],
      location: "Bengaluru, India",
      experience: "3+ years",
    },
    {
      skills: ["Python", "SQL"],
      preferred_roles: ["Data Engineer"],
      preferred_locations: ["Bengaluru"],
      experience_level: "3+ years",
    },
  );

  assert.equal(result.score, 100);
  assert.deepEqual(
    Object.fromEntries(
      Object.entries(result.breakdown).map(([key, value]) => [
        key,
        value.score,
      ]),
    ),
    { skills: 50, role: 20, location: 15, experience: 15 },
  );
});

test("a realistic partial match combines skill, related-role, and partial-experience credit", () => {
  const result = calculateMatchScore(
    {
      title: "Machine Learning Engineer",
      skills: ["Python", "SQL"],
      location: "Remote, India",
      experience: "3+ years",
    },
    {
      skills: ["Python", "Java"],
      preferred_roles: ["Data Scientist"],
      preferred_locations: ["Bengaluru"],
      experience_level: "1-3 years",
    },
  );

  assert.deepEqual(
    {
      score: result.score,
      skills: result.breakdown.skills.score,
      role: result.breakdown.role.score,
      location: result.breakdown.location.score,
      experience: result.breakdown.experience.score,
    },
    { score: 47, skills: 25, role: 15, location: 0, experience: 7 },
  );
});

test("a profile with no matching components scores zero", () => {
  const result = calculateMatchScore(
    {
      title: "Network Administrator",
      skills: ["Java"],
      location: "Remote, United States",
      experience: "5+ years",
    },
    {
      skills: ["Python"],
      preferred_roles: ["Business Analyst"],
      preferred_locations: ["Bengaluru"],
      experience_level: "0-1 years",
    },
  );

  assert.equal(result.score, 0);
  assert.deepEqual(
    Object.values(result.breakdown).map((component) => component.score),
    [0, 0, 0, 0],
  );
});

test("a missing profile returns zero without inventing a breakdown", () => {
  assert.deepEqual(
    calculateMatchScore({ title: "Data Engineer" }, null),
    { score: 0, breakdown: null },
  );
});

test("missing profile experience does not default to Fresher", () => {
  const result = calculateMatchScore(
    {
      title: "Data Analyst Intern",
      skills: [],
      location: "",
      experience: "Internship",
    },
    {
      skills: [],
      preferred_roles: [],
      preferred_locations: [],
    },
  );

  assert.equal(result.breakdown.experience.score, 0);
});

test("missing job skills leave the skill component unavailable", () => {
  const result = calculateMatchScore(
    {
      title: "Data Engineer",
      location: "Bengaluru, India",
      experience: "3+ years",
    },
    {
      skills: ["Python", "SQL"],
      preferred_roles: ["Data Engineer"],
      preferred_locations: ["Bengaluru"],
      experience_level: "3+ years",
    },
  );

  assert.equal(result.breakdown.skills.score, 0);
  assert.equal(result.breakdown.skills.available, false);
  assert.equal(result.score, 50);
});

test("skill aliases retain normalized matching after extraction", () => {
  const result = calculateMatchScore(
    {
      title: "Data Engineer",
      skills: ["Machine Learning", "PostgreSQL", "Node.js"],
      location: "",
      experience: "Not specified",
    },
    {
      skills: ["ML", "Postgres", "Node JS"],
      preferred_roles: [],
      preferred_locations: [],
      experience_level: "3+ years",
    },
  );

  assert.equal(result.breakdown.skills.score, 50);
  assert.deepEqual(result.breakdown.skills.matched, [
    "machine learning",
    "postgresql",
    "node.js",
  ]);
});

test("a related role family earns partial role credit", () => {
  const result = calculateMatchScore(
    {
      title: "Machine Learning Engineer",
      skills: [],
      location: "",
      experience: "5+ years",
    },
    {
      skills: ["Python"],
      preferred_roles: ["Data Scientist"],
      preferred_locations: ["Bengaluru"],
      experience_level: "0-1 years",
    },
  );

  assert.equal(result.breakdown.role.score, 15);
});

test("Remote India matches while Remote outside India does not match Remote India preference", () => {
  const profile = {
    skills: [],
    preferred_roles: [],
    preferred_locations: ["Remote India"],
    experience_level: "3+ years",
  };
  const job = {
    title: "Operations Specialist",
    skills: [],
    experience: "5+ years",
  };

  const remoteIndia = calculateMatchScore(
    { ...job, location: "Remote, India" },
    profile,
  );
  const remoteOutsideIndia = calculateMatchScore(
    { ...job, location: "Remote, United States" },
    profile,
  );

  assert.equal(remoteIndia.breakdown.location.score, 15);
  assert.equal(remoteOutsideIndia.breakdown.location.score, 0);
});

test("a fresher profile receives no experience points for a senior role", () => {
  const job = {
    title: "Senior Data Engineer",
    skills: ["Python"],
    location: "Bengaluru, India",
    experience: "0-1 years",
  };
  const profile = {
    skills: ["Python"],
    preferred_roles: ["Data Engineer"],
    preferred_locations: ["Bengaluru"],
    experience_level: "Fresher",
  };
  const result = calculateMatchScore(job, profile);

  assert.equal(result.breakdown.experience.score, 0);
  assert.deepEqual(getFresherSuitability(job), {
    level: "senior",
    label: "Not Fresher Friendly",
  });
});

test("internship with entry-level requirements scores as an entry-level match", () => {
  const result = calculateMatchScore(
    {
      title: "Data Scientist Internship",
      skills: ["Python"],
      location: "Bengaluru, India",
      experience: "Internship",
    },
    {
      skills: ["Python"],
      preferred_roles: ["Data Scientist"],
      preferred_locations: ["Bengaluru"],
      experience_level: "Fresher",
    },
  );

  assert.equal(result.score, 100);
  assert.equal(result.breakdown.experience.score, 15);
  assert.deepEqual(
    getFresherSuitability({
      title: "Data Scientist Internship",
      experience: "Internship",
    }),
    { level: "friendly", label: "Fresher Friendly" },
  );
});

test("unspecified job experience remains distinct from confirmed fresher suitability", () => {
  const job = {
    title: "Data Analyst",
    skills: [],
    location: "",
    experience: "Not specified",
  };
  const result = calculateMatchScore(job, {
    skills: [],
    preferred_roles: [],
    preferred_locations: [],
    experience_level: "3+ years",
  });

  assert.equal(result.breakdown.experience.score, 7);
  assert.deepEqual(getFresherSuitability(job), {
    level: "unknown",
    label: "Experience Not Specified",
  });
});

test("an experienced profile earns full experience credit for a matching requirement", () => {
  const result = calculateMatchScore(
    {
      title: "Data Engineer",
      skills: [],
      location: "",
      experience: "3+ years",
    },
    {
      skills: [],
      preferred_roles: [],
      preferred_locations: [],
      experience_level: "3+ years",
    },
  );

  assert.equal(result.breakdown.experience.score, 15);
});
