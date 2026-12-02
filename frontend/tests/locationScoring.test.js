import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import {
  classifyJobLocation,
  scoreLocationMatch,
} from "../src/utils/jobIndicators.js";

test("classifies supported job location types distinctly", () => {
  assert.equal(
    classifyJobLocation({ location: "Bengaluru, India" }).type,
    "bengaluru",
  );
  assert.equal(
    classifyJobLocation({ location: "Remote, India" }).type,
    "remote-india",
  );
  assert.equal(
    classifyJobLocation({ location: "Remote, United States" }).type,
    "remote-outside-india",
  );
  assert.equal(
    classifyJobLocation({ location: "Hybrid, Bengaluru" }).type,
    "hybrid",
  );
  assert.equal(
    classifyJobLocation({ location: "" }).type,
    "unknown",
  );
});

test("Bengaluru jobs match Bengaluru preferences", () => {
  assert.equal(
    scoreLocationMatch(
      { preferred_locations: ["Bengaluru"] },
      { location: "Bangalore, Karnataka, India" },
    ),
    15,
  );
});

test("Remote India jobs match a generic Remote preference", () => {
  assert.equal(
    scoreLocationMatch(
      { preferred_locations: ["Remote"] },
      { location: "Remote, India" },
    ),
    15,
  );
});

test("Remote US does not match a Remote India preference", () => {
  assert.equal(
    scoreLocationMatch(
      { preferred_locations: ["Remote India"] },
      { location: "Remote, US" },
    ),
    0,
  );
});

test("a generic remote location is not assumed to be Remote India", () => {
  assert.equal(
    classifyJobLocation({ location: "Remote" }).type,
    "remote-unknown",
  );
  assert.equal(
    scoreLocationMatch(
      { preferred_locations: ["Remote India"] },
      { location: "Remote" },
    ),
    0,
  );
  assert.equal(
    scoreLocationMatch(
      { preferred_locations: ["Remote"] },
      { location: "Remote" },
    ),
    15,
  );
});

test("empty or unknown job locations never earn location points", () => {
  for (const location of ["", "Unknown Location"]) {
    assert.equal(
      scoreLocationMatch(
        { preferred_locations: ["Remote", "Bengaluru"] },
        { location, remote: true },
      ),
      0,
    );
  }
});

test("hybrid Bengaluru jobs match a Bengaluru preference", () => {
  assert.equal(
    scoreLocationMatch(
      { preferred_locations: ["Bengaluru"] },
      { location: "Hybrid - Bengaluru, India" },
    ),
    15,
  );
});

test("remote text in the description does not make an onsite job remote", () => {
  assert.equal(
    scoreLocationMatch(
      { preferred_locations: ["Remote"] },
      {
        location: "Bengaluru, India",
        description: "Remote work may be available occasionally.",
      },
    ),
    0,
  );
});

test("any matching saved location earns points when multiple are preferred", () => {
  assert.equal(
    scoreLocationMatch(
      { preferred_locations: ["Chennai", "Bengaluru", "Remote India"] },
      { location: "Bengaluru, India" },
    ),
    15,
  );
  assert.equal(
    scoreLocationMatch(
      { preferred_locations: ["Chennai", "Remote India"] },
      { location: "Bengaluru, India" },
    ),
    0,
  );
});

test("dashboard location score uses the location matcher", async () => {
  const [appSource, matchScoringSource] = await Promise.all([
    readFile(
      new URL("../src/App.vue", import.meta.url),
      "utf8",
    ),
    readFile(
      new URL("../src/utils/matchScoring.js", import.meta.url),
      "utf8",
    ),
  ]);

  assert.match(
    appSource,
    /import\s*\{\s*calculateMatchScore\s*\}\s*from\s*"\.\/utils\/matchScoring\.js"/,
  );
  assert.match(
    matchScoringSource,
    /scoreLocationMatch\(userProfile,\s*job\)/,
  );
});
