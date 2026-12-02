import assert from "node:assert/strict";
import test from "node:test";

import {
  getFresherSuitability,
  isFreshJob,
  parseExperienceRequirement,
  scoreExperienceMatch,
} from "../src/utils/jobIndicators.js";

test("qualitative experience requirements are classified conservatively", () => {
  assert.deepEqual(
    parseExperienceRequirement("Experience required"),
    { type: "qualitative", min: null, max: null }
  );

  assert.deepEqual(
    parseExperienceRequirement("Not specified"),
    { type: "unknown", min: null, max: null }
  );
});

test("qualitative requirements do not receive fresher experience points", () => {
  const job = {
    title: "Business Analyst",
    experience: "Experience required",
  };

  assert.equal(
    scoreExperienceMatch({ experience_level: "Fresher" }, job),
    0
  );

  assert.equal(
    scoreExperienceMatch({ experience_level: "0-1 years" }, job),
    0
  );

  assert.deepEqual(
    getFresherSuitability(job),
    { level: "mismatch", label: "Experience Required" }
  );
});

test("experienced profiles receive conservative partial credit for qualitative requirements", () => {
  const job = {
    title: "Business Analyst",
    experience: "Experience required",
  };

  assert.equal(
    scoreExperienceMatch({ experience_level: "1-3 years" }, job),
    7
  );

  assert.equal(
    scoreExperienceMatch({ experience_level: "3+ years" }, job),
    7
  );
});

test("saved experience levels score against job requirements", () => {
  const cases = [
    ["Fresher", { experience: "Fresher" }, 15],
    ["Internship", { experience: "Internship" }, 15],
    ["0–1 years", { experience: "0-1 years" }, 15],
    ["1-3 years", { experience: "2+ years" }, 7],
    ["3+ years", { experience: "3+ years" }, 15],
  ];

  for (const [experienceLevel, job, expectedScore] of cases) {
    assert.equal(
      scoreExperienceMatch(
        { experience_level: experienceLevel },
        job,
      ),
      expectedScore,
      experienceLevel,
    );
  }
});

test("a missing profile experience is not treated as Fresher", () => {
  assert.equal(
    scoreExperienceMatch({}, { experience: "Fresher" }),
    0,
  );
});

test("changing the saved experience level changes its score", () => {
  const jobExperience = "2+ years";
  const experienceLevels = [
    "Fresher",
    "Internship",
    "0-1 years",
    "1-3 years",
    "3+ years",
  ];

  assert.deepEqual(
    experienceLevels.map((experience_level) =>
      scoreExperienceMatch(
        { experience_level },
        { experience: jobExperience },
      ),
    ),
    [0, 0, 0, 7, 15],
  );
});

test("senior title variants never receive fresher points from misleading requirements", () => {
  const titles = [
    "Senior Data Analyst",
    "Sr. Data Scientist",
    "Lead Data Engineer",
    "Principal Python Engineer",
    "Staff Machine Learning Engineer",
    "Director of Data Science",
    "Head of Analytics",
    "Head Data Analyst",
  ];
  const misleadingExperiences = [
    "0-1 years",
    "Fresher, no experience required",
  ];

  for (const title of titles) {
    for (const experience of misleadingExperiences) {
      const job = { title, experience };

      assert.equal(
        scoreExperienceMatch(
          { experience_level: "Fresher" },
          job,
        ),
        0,
        `${title}: ${experience}`,
      );
      assert.deepEqual(
        getFresherSuitability(job),
        { level: "senior", label: "Not Fresher Friendly" },
      );
    }
  }
});

test("senior roles can still match experienced profiles", () => {
  const job = {
    title: "Principal Data Engineer",
    experience: "3+ years",
  };

  assert.equal(
    scoreExperienceMatch(
      { experience_level: "3+ years" },
      job,
    ),
    15,
  );
  assert.deepEqual(
    getFresherSuitability(job),
    { level: "senior", label: "Not Fresher Friendly" },
  );
});

test("internship and graduate roles are entry-level when requirements allow", () => {
  for (const title of ["Data Analyst Intern", "Graduate Data Analyst"]) {
    const job = { title, experience: "Not specified" };

    assert.equal(
      scoreExperienceMatch(
        { experience_level: "Fresher" },
        job,
      ),
      15,
      title,
    );
    assert.deepEqual(
      getFresherSuitability(job),
      { level: "friendly", label: "Fresher Friendly" },
    );
  }
});

test("associate roles follow explicit experience requirements", () => {
  const profile = { experience_level: "Fresher" };

  assert.equal(
    scoreExperienceMatch(profile, {
      title: "Associate Product Analyst",
      experience: "0-1 years",
    }),
    15,
  );
  assert.equal(
    scoreExperienceMatch(profile, {
      title: "Associate Product Analyst",
      experience: "3+ years",
    }),
    0,
  );
  assert.deepEqual(
    getFresherSuitability({
      title: "Associate Product Analyst",
      experience: "Not specified",
    }),
    { level: "unknown", label: "Experience Not Specified" },
  );
});

test("unspecified experience remains unknown rather than fresher-friendly", () => {
  const job = {
    title: "Data Analyst",
    experience: "Not specified",
  };

  assert.equal(
    scoreExperienceMatch({ experience_level: "Fresher" }, job),
    7,
  );
  assert.deepEqual(
    getFresherSuitability(job),
    { level: "unknown", label: "Experience Not Specified" },
  );
});

test("explicit fresher role is fresher-friendly", () => {
  assert.deepEqual(
    getFresherSuitability({
      title: "Fresher Data Analyst",
      experience: "Not specified",
    }),
    { level: "friendly", label: "Fresher Friendly" },
  );
});

test("entry-level role is fresher-friendly", () => {
  assert.deepEqual(
    getFresherSuitability({
      title: "Entry-level Data Analyst",
      experience: "Not specified",
    }),
    { level: "friendly", label: "Fresher Friendly" },
  );
});

test("internship title is fresher-friendly when experience is unspecified", () => {
  assert.deepEqual(
    getFresherSuitability({
      title: "Data Scientist Intern",
      experience: "Not specified",
    }),
    { level: "friendly", label: "Fresher Friendly" },
  );
});

test("graduate role is fresher-friendly", () => {
  assert.deepEqual(
    getFresherSuitability({
      title: "Graduate Data Engineer",
      experience: "Not specified",
    }),
    { level: "friendly", label: "Fresher Friendly" },
  );
});

test("0-1 years is fresher-friendly", () => {
  assert.deepEqual(
    getFresherSuitability({
      title: "Data Analyst",
      experience: "0-1 years",
    }),
    { level: "friendly", label: "Fresher Friendly" },
  );
});

test("unspecified experience is unknown, not confirmed friendly", () => {
  assert.deepEqual(
    getFresherSuitability({
      title: "Data Analyst",
      experience: "Not specified",
    }),
    { level: "unknown", label: "Experience Not Specified" },
  );
});

test("2+ years is classified as experience required", () => {
  assert.deepEqual(
    getFresherSuitability({
      title: "Data Analyst",
      experience: "2+ years",
    }),
    { level: "mismatch", label: "Experience Required" },
  );
});

test("3-5 years is classified as experience required", () => {
  assert.deepEqual(
    getFresherSuitability({
      title: "Data Scientist",
      experience: "3-5 years",
    }),
    { level: "mismatch", label: "Experience Required" },
  );
});

test("senior title is not fresher-friendly when experience is unspecified", () => {
  assert.deepEqual(
    getFresherSuitability({
      title: "Senior Data Scientist",
      experience: "Not specified",
    }),
    { level: "senior", label: "Not Fresher Friendly" },
  );
});

test("posting freshness and unknown experience suitability are independent", () => {
  const job = {
    title: "Data Analyst",
    experience: "Not specified",
    created: new Date(Date.now() - 60 * 60 * 1000).toISOString(),
  };

  assert.equal(isFreshJob(job.created), true);
  assert.deepEqual(
    getFresherSuitability(job),
    { level: "unknown", label: "Experience Not Specified" },
  );
});

test("older explicit fresher role remains suitable after its freshness badge expires", () => {
  const job = {
    title: "Data Analyst Intern",
    experience: "0-1 years",
    created: new Date(Date.now() - 5 * 24 * 60 * 60 * 1000).toISOString(),
  };

  assert.equal(isFreshJob(job.created), false);
  assert.deepEqual(
    getFresherSuitability(job),
    { level: "friendly", label: "Fresher Friendly" },
  );
});

test("manager titles are not fresher friendly", () => {
  const job = {
    title: "Analytics Manager",
    experience: "0-1 years",
  };

  assert.deepEqual(getFresherSuitability(job), {
    level: "senior",
    label: "Not Fresher Friendly",
  });

  assert.equal(
    scoreExperienceMatch({ experience_level: "Fresher" }, job),
    0,
  );
});

test("minimum and exact one year are experience requirements", () => {
  for (const experience of ["Minimum 1 year", "1 year", "1+ years"]) {
    const job = { title: "Data Analyst", experience };

    assert.deepEqual(getFresherSuitability(job), {
      level: "mismatch",
      label: "Experience Required",
    });

    assert.equal(
      scoreExperienceMatch({ experience_level: "Fresher" }, job),
      0,
    );
  }
});

test("zero to one year remains fresher friendly", () => {
  const job = {
    title: "Data Analyst",
    experience: "0-1 years",
  };

  assert.deepEqual(getFresherSuitability(job), {
    level: "friendly",
    label: "Fresher Friendly",
  });

  assert.equal(
    scoreExperienceMatch({ experience_level: "Fresher" }, job),
    15,
  );
});

test("preferred experience is not treated as mandatory", () => {
  const job = {
    title: "Data Analyst",
    experience: "2 years preferred",
  };

  assert.deepEqual(getFresherSuitability(job), {
    level: "unknown",
    label: "Experience Not Specified",
  });

  assert.equal(
    scoreExperienceMatch({ experience_level: "Fresher" }, job),
    7,
  );
});

test("invalid and contradictory experience ranges remain unknown", () => {
  for (const experience of ["3-1 years", "0-1 years or 3-5 years"]) {
    const job = { title: "Data Analyst", experience };

    assert.deepEqual(getFresherSuitability(job), {
      level: "unknown",
      label: "Experience Not Specified",
    });

    assert.equal(
      scoreExperienceMatch({ experience_level: "Fresher" }, job),
      7,
    );
  }
});