const ROLE_SCORE = {
  strong: 20,
  related: 15,
  weak: 5,
};

const ROLE_FAMILIES = {
  "data-science": [
    "data science",
    "data scientist",
    "applied scientist",
    "data science engineer",
  ],
  "data-analytics": [
    "data analytics",
    "data analyst",
    "bi analyst",
    "analytics analyst",
  ],
  "data-engineering": [
    "data engineering",
    "data engineer",
    "analytics engineer",
    "etl developer",
  ],
  "machine-learning": [
    "machine learning",
    "machine learning engineer",
    "ml engineer",
    "applied ml engineer",
  ],
  "ai-engineering": [
    "ai engineering",
    "ai engineer",
    "artificial intelligence engineer",
    "generative ai engineer",
    "llm engineer",
  ],
  "python-development": [
    "python development",
    "python developer",
    "python backend engineer",
    "python engineer",
  ],
  "business-analysis": [
    "business analysis",
    "business analyst",
    "business systems analyst",
  ],
  "product-analytics": [
    "product analytics",
    "product analyst",
    "product data analyst",
  ],
};

const RELATED_FAMILIES = [
  // Adjacent specialties receive 15 points; broader overlap receives 5.
  ["data-science", "machine-learning", ROLE_SCORE.related],
  ["machine-learning", "ai-engineering", ROLE_SCORE.related],
  ["data-science", "ai-engineering", ROLE_SCORE.weak],
  ["data-analytics", "product-analytics", ROLE_SCORE.related],
  ["data-analytics", "business-analysis", ROLE_SCORE.weak],
  ["data-analytics", "data-engineering", ROLE_SCORE.weak],
  ["data-engineering", "python-development", ROLE_SCORE.weak],
  ["machine-learning", "python-development", ROLE_SCORE.weak],
  ["ai-engineering", "python-development", ROLE_SCORE.weak],
];

const GENERIC_ROLE_NAMES = new Set([
  "analyst",
  "developer",
  "engineer",
  "scientist",
]);

function normalizeRoleText(role) {
  return String(role ?? "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim()
    .replace(/\s+/g, " ");
}

function containsRolePhrase(text, phrase) {
  return (
    text === phrase ||
    text.startsWith(`${phrase} `) ||
    text.endsWith(` ${phrase}`) ||
    text.includes(` ${phrase} `)
  );
}

function getRoleFamilies(text) {
  return new Set(
    Object.entries(ROLE_FAMILIES)
      .filter(([, aliases]) =>
        aliases.some((alias) =>
          containsRolePhrase(text, normalizeRoleText(alias))
        )
      )
      .map(([family]) => family)
  );
}

function scorePreferredRole(preferredRole, title, titleFamilies) {
  const preferred = normalizeRoleText(preferredRole);

  if (!preferred) {
    return 0;
  }

  const preferredFamilies = getRoleFamilies(preferred);
  const sharedFamily = [...preferredFamilies].some((family) =>
    titleFamilies.has(family)
  );

  if (sharedFamily) {
    return ROLE_SCORE.strong;
  }

  const relatedScore = RELATED_FAMILIES.reduce(
    (bestScore, [firstFamily, secondFamily, score]) => {
      const familiesMatch =
        (preferredFamilies.has(firstFamily) &&
          titleFamilies.has(secondFamily)) ||
        (preferredFamilies.has(secondFamily) &&
          titleFamilies.has(firstFamily));

      return familiesMatch ? Math.max(bestScore, score) : bestScore;
    },
    0
  );

  if (relatedScore) {
    return relatedScore;
  }

  const preferredIsGeneric = GENERIC_ROLE_NAMES.has(preferred);
  const titleIsGeneric = GENERIC_ROLE_NAMES.has(title);

  if (
    preferredIsGeneric &&
    containsRolePhrase(title, preferred)
  ) {
    return ROLE_SCORE.weak;
  }

  if (containsRolePhrase(title, preferred)) {
    return ROLE_SCORE.strong;
  }

  if (containsRolePhrase(preferred, title)) {
    return preferredIsGeneric || titleIsGeneric
      ? ROLE_SCORE.weak
      : ROLE_SCORE.strong;
  }

  return 0;
}

export function scoreRoleMatch(preferredRoles, jobTitle) {
  const title = normalizeRoleText(jobTitle);

  const roles = Array.isArray(preferredRoles)
    ? preferredRoles
    : typeof preferredRoles === "string"
      ? preferredRoles.split(",")
      : [];

  if (!title) {
    return { score: 0, matched: false };
  }

  const titleFamilies = getRoleFamilies(title);
  const score = Math.max(
    0,
    ...roles.map((role) =>
      scorePreferredRole(role, title, titleFamilies)
    )
  );

  return {
    score,
    matched: score > 0,
  };
}

export function sumMatchScoreComponents(breakdown) {
  return Math.round(
    ["skills", "role", "location", "experience"].reduce(
      (total, component) =>
        total + (breakdown[component]?.score || 0),
      0
    )
  );
}
