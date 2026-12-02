import assert from "node:assert/strict";
import test from "node:test";

import {
  scoreRoleMatch,
  sumMatchScoreComponents,
} from "../src/utils/roleMatching.js";

test("Data Engineering matches Analyst - Data Engineer", () => {
  assert.deepEqual(
    scoreRoleMatch(["Data Engineering"], "Analyst - Data Engineer"),
    { score: 20, matched: true },
  );
});

test("Data Science matches an internship title", () => {
  assert.deepEqual(
    scoreRoleMatch(["Data Scientist"], "Data Scientist - Intern"),
    { score: 20, matched: true },
  );
});

test("Machine Learning Engineer matches an applied ML title", () => {
  assert.deepEqual(
    scoreRoleMatch(
      ["Machine Learning Engineer"],
      "Applied ML Engineer",
    ),
    { score: 20, matched: true },
  );
});

test("Data Analytics matches a BI Analyst title", () => {
  assert.deepEqual(
    scoreRoleMatch(["Data Analytics"], "BI Analyst"),
    { score: 20, matched: true },
  );
});

test("AI Engineering matches an LLM Engineer title", () => {
  assert.deepEqual(
    scoreRoleMatch(["AI Engineer"], "LLM Engineer"),
    { score: 20, matched: true },
  );
});

test("Python Developer matches Python Backend Engineer", () => {
  assert.deepEqual(
    scoreRoleMatch(
      ["Python Developer"],
      "Python Backend Engineer",
    ),
    { score: 20, matched: true },
  );
});

test("Business Analyst matches Business Systems Analyst", () => {
  assert.deepEqual(
    scoreRoleMatch(
      ["Business Analyst"],
      "Business Systems Analyst",
    ),
    { score: 20, matched: true },
  );
});

test("Data Science matches an Applied Scientist title", () => {
  assert.deepEqual(
    scoreRoleMatch(["Data Science"], "Applied Scientist"),
    { score: 20, matched: true },
  );
});

test("Data Engineering matches an Analytics Engineer title", () => {
  assert.deepEqual(
    scoreRoleMatch(["Data Engineering"], "Analytics Engineer"),
    { score: 20, matched: true },
  );
});

test("Product Analytics matches a Product Analytics Associate title", () => {
  assert.deepEqual(
    scoreRoleMatch(
      ["Product Analytics"],
      "Product Analytics Associate",
    ),
    { score: 20, matched: true },
  );
});

test("Product Analyst matches Product Data Analyst", () => {
  assert.deepEqual(
    scoreRoleMatch(["Product Analyst"], "Product Data Analyst"),
    { score: 20, matched: true },
  );
});

test("Data Analyst does not match an unrelated Software Engineer title", () => {
  assert.deepEqual(
    scoreRoleMatch(["Data Analyst"], "Software Engineer"),
    { score: 0, matched: false },
  );
});

test("generic Analyst receives only weak credit for an engineering title containing Analyst", () => {
  assert.deepEqual(
    scoreRoleMatch(["Analyst"], "Analyst - Data Engineer"),
    { score: 5, matched: true },
  );
  assert.deepEqual(
    scoreRoleMatch(["Analyst"], "Software Engineer"),
    { score: 0, matched: false },
  );
});

test("multiple preferred roles use the best available compatibility", () => {
  assert.deepEqual(
    scoreRoleMatch(
      ["Business Analyst", "Data Engineering"],
      "Analyst - Data Engineer",
    ),
    { score: 20, matched: true },
  );
});

test("empty or missing preferred roles receive no role points", () => {
  assert.deepEqual(
    scoreRoleMatch([], "Data Engineer"),
    { score: 0, matched: false },
  );
  assert.deepEqual(
    scoreRoleMatch(undefined, "Data Engineer"),
    { score: 0, matched: false },
  );
});

test("related role families receive partial credit", () => {
  assert.deepEqual(
    scoreRoleMatch(["Data Scientist"], "Machine Learning Engineer"),
    { score: 15, matched: true },
  );
  assert.deepEqual(
    scoreRoleMatch(["Data Analyst"], "Data Engineer"),
    { score: 5, matched: true },
  );
});

test("maximum component scores total 100", () => {
  const roleMatch = scoreRoleMatch(
    ["Data Engineer"],
    "Analyst - Data Engineer",
  );

  assert.equal(
    sumMatchScoreComponents({
      skills: { score: 50 },
      role: { score: roleMatch.score },
      location: { score: 15 },
      experience: { score: 15 },
    }),
    100,
  );
});
