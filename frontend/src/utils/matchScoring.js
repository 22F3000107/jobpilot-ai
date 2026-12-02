import {
  scoreLocationMatch,
  scoreExperienceMatch,
} from "./jobIndicators.js";
import {
  scoreRoleMatch,
  sumMatchScoreComponents,
} from "./roleMatching.js";

function normalizeSkill(skill) {
  const value = String(skill || "")
    .toLowerCase()
    .replace(/["']/g, "")
    .trim()
    .replace(/[._-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();

  const aliases = {
    "ml": "machine learning",
    "machine learning": "machine learning",
    "ai": "artificial intelligence",
    "artificial intelligence": "artificial intelligence",
    "genai": "generative ai",
    "generative ai": "generative ai",
    "rest api": "rest api",
    "rest apis": "rest api",
    "restful api": "rest api",
    "restful apis": "rest api",
    "python": "python",
    "pandas": "pandas",
    "numpy": "numpy",
    "scikit learn": "scikit-learn",
    "sklearn": "scikit-learn",
    "scikit-learn": "scikit-learn",
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "mongo": "mongodb",
    "mongodb": "mongodb",
    "sql": "sql",
    "powerbi": "power bi",
    "power bi": "power bi",
    "js": "javascript",
    "javascript": "javascript",
    "nodejs": "node.js",
    "node js": "node.js",
    "node.js": "node.js",
    "ts": "typescript",
    "typescript": "typescript",
    "gcp": "google cloud",
    "google cloud": "google cloud",
    "aws": "aws",
    "amazon web services": "aws",
    "azure": "azure",
    "bigquery": "bigquery",
    "big query": "bigquery",
    "git": "git",
    "github": "github",
  };

  return aliases[value] || value;
}

export function calculateMatchScore(job, userProfile) {
  if (!userProfile) {
    return {
      score: 0,
      breakdown: null,
    };
  }

  const breakdown = {
    skills: {
      score: 0,
      max: 50,
      matched: [],
      unmatched: [],
      available: false,
    },
    role: {
      score: 0,
      max: 20,
      matched: false,
    },
    location: {
      score: 0,
      max: 15,
      matched: false,
    },
    experience: {
      score: 0,
      max: 15,
      matched: false,
    },
  };

  const userSkills = [
    ...new Set((userProfile.skills || []).map(normalizeSkill)),
  ];
  const jobSkills = [
    ...new Set((job.skills || []).map(normalizeSkill)),
  ];

  if (jobSkills.length > 0 && userSkills.length > 0) {
    breakdown.skills.available = true;

    const matchingSkills = jobSkills.filter((skill) =>
      userSkills.includes(skill)
    );
    const unmatchedSkills = jobSkills.filter(
      (skill) => !userSkills.includes(skill)
    );

    breakdown.skills.score = Math.round(
      (matchingSkills.length / jobSkills.length) * 50
    );
    breakdown.skills.matched = matchingSkills;
    breakdown.skills.unmatched = unmatchedSkills;
  }

  const roleMatch = scoreRoleMatch(
    userProfile.preferred_roles,
    job.title
  );
  breakdown.role.score = roleMatch.score;
  breakdown.role.matched = roleMatch.matched;

  breakdown.location.score = scoreLocationMatch(userProfile, job);
  breakdown.location.matched =
    breakdown.location.score === breakdown.location.max;

  breakdown.experience.score = scoreExperienceMatch(
    userProfile,
    job,
  );
  breakdown.experience.matched =
    breakdown.experience.score === breakdown.experience.max;

  return {
    score: sumMatchScoreComponents(breakdown),
    breakdown,
  };
}
