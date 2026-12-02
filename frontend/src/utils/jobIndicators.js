function normalize(value) {
  return String(value || "")
    .toLowerCase()
    .replace(/["']/g, "")
    .trim();
}

function isSeniorRoleTitle(title) {
  return /\b(?:senior|sr\.?|lead|principal|staff|director|head|manager)\b/i.test(
    normalize(title),
  );
}

function isEntryLevelTitle(title) {
  return /\b(fresher|entry[- ]level|graduate|intern(ship)?)\b/.test(
    normalize(title),
  );
}

function normalizeLocation(value) {
  return normalize(value)
    .replace(/\bbangalore\b/g, "bengaluru")
    .replace(/[^a-z0-9]+/g, " ")
    .trim()
    .replace(/\s+/g, " ");
}

function containsLocationPhrase(location, phrase) {
  return ` ${location} `.includes(` ${phrase} `);
}

const NON_INDIA_REMOTE_COUNTRIES = [
  "united states of america",
  "united states",
  "usa",
  "us",
  "canada",
  "united kingdom",
  "uk",
  "ireland",
  "australia",
  "new zealand",
  "singapore",
  "germany",
  "france",
  "netherlands",
  "switzerland",
  "sweden",
  "denmark",
  "norway",
  "finland",
  "spain",
  "italy",
  "poland",
  "portugal",
  "japan",
  "south korea",
  "china",
  "hong kong",
  "taiwan",
  "philippines",
  "malaysia",
  "indonesia",
  "thailand",
  "brazil",
  "mexico",
  "south africa",
  "united arab emirates",
  "uae",
];

export function classifyJobLocation(job) {
  const location = normalizeLocation(job?.location);

  if (
    !location ||
    /^(?:unknown|unknown location|not specified|unspecified|n a|na)$/.test(
      location,
    )
  ) {
    return { type: "unknown", location };
  }

  if (/\bhybrid\b/.test(location)) {
    return { type: "hybrid", location };
  }

  const hasRemoteLocation =
    job?.remote === true ||
    /\b(?:remote|work from home|wfh)\b/.test(location);

  if (!hasRemoteLocation) {
    return {
      type: /\bbengaluru\b/.test(location) ? "bengaluru" : "onsite",
      location,
    };
  }

  const indiaExcluded =
    /\b(?:not|excluding|except|outside)(?: in)? india\b/.test(location) ||
    /\bindia (?:is )?(?:not eligible|excluded|unavailable)\b/.test(
      location,
    );
  if (/\bindia\b/.test(location) && !indiaExcluded) {
    return { type: "remote-india", location };
  }

  const explicitlyOutsideIndia =
    indiaExcluded ||
    NON_INDIA_REMOTE_COUNTRIES.some((country) =>
      containsLocationPhrase(location, country),
    );

  return {
    type: explicitlyOutsideIndia ? "remote-outside-india" : "remote-unknown",
    location,
  };
}

export function scoreLocationMatch(userProfile, job) {
  const jobLocation = classifyJobLocation(job);

  if (jobLocation.type === "unknown") {
    return 0;
  }

  const preferredLocations = Array.isArray(
    userProfile?.preferred_locations,
  )
    ? userProfile.preferred_locations
    : [];

  const isRemoteLocation = [
    "remote-india",
    "remote-outside-india",
    "remote-unknown",
  ].includes(jobLocation.type);

  const isRemoteIndiaPreference = (preference) =>
    /\bremote\b/.test(preference) &&
    /\bindia\b/.test(preference) &&
    !/\b(?:outside|excluding|except|not)\s+(?:in\s+)?india\b/.test(
      preference,
    );

  const isRemoteOutsideIndiaPreference = (preference) =>
    /\bremote\b/.test(preference) &&
    /\b(?:outside|excluding|except)\s+(?:in\s+)?india\b/.test(
      preference,
    );

  return preferredLocations.some((value) => {
    const preference = normalizeLocation(value);

    if (!preference) {
      return false;
    }

    if (isRemoteIndiaPreference(preference)) {
      return jobLocation.type === "remote-india";
    }

    if (isRemoteOutsideIndiaPreference(preference)) {
      return jobLocation.type === "remote-outside-india";
    }

    if (preference === "remote" || preference === "work from home") {
      return isRemoteLocation;
    }

    if (preference === "wfh") {
      return isRemoteLocation;
    }

    if (preference === "hybrid") {
      return jobLocation.type === "hybrid";
    }

    if (preference.startsWith("hybrid ")) {
      const preferredPlace = preference.slice("hybrid ".length);
      return (
        jobLocation.type === "hybrid" &&
        containsLocationPhrase(jobLocation.location, preferredPlace)
      );
    }

    return containsLocationPhrase(jobLocation.location, preference);
  })
    ? 15
    : 0;
}

export function parseExperienceRequirement(experience) {
  const value = normalize(experience || "");

  if (!value || value === "not specified") {
    return { type: "unknown", min: null, max: null };
  }

  // Preferred qualifications are not mandatory requirements.
  if (/\b(preferred|preferable|desired|nice to have|good to have)\b/i.test(value)) {
    return { type: "unknown", min: null, max: null };
  }

    if (
    /\bexperience required\b|\bprior experience\b|\bprevious experience\b|\brelevant experience\b|\bprofessional experience\b/i.test(
      value
    )
  ) {
    return { type: "qualitative", min: null, max: null };
  }

  if (
    /\b(fresher|entry[- ]level|no experience|graduate|intern(ship)?)\b/i.test(value)
  ) {
    return { type: "entry", min: 0, max: 0 };
  }

  const rangeMatches = [
    ...value.matchAll(
      /(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*(?:years?|yrs?)\b/g,
    ),
  ];

  // Multiple numeric ranges are ambiguous.
  if (rangeMatches.length > 1) {
    return { type: "unknown", min: null, max: null };
  }

  if (rangeMatches.length === 1) {
    const min = Number(rangeMatches[0][1]);
    const max = Number(rangeMatches[0][2]);

    if (max < min) {
      return { type: "unknown", min: null, max: null };
    }

    return { type: "range", min, max };
  }

  const numbers = value.match(/\d+(?:\.\d+)?/g);

  if (!numbers) {
    return { type: "unknown", min: null, max: null };
  }

  // Conflicting or unrelated numeric values are not reliable evidence.
  if (numbers.length > 1) {
    return { type: "unknown", min: null, max: null };
  }

  const min = Number(numbers[0]);

  if (/\+|and above|or more|minimum|min\.|at least/i.test(value)) {
    return { type: "minimum", min, max: null };
  }

  return { type: "exact", min, max: null };
}

export function scoreExperienceMatch(userProfile, job) {
  const profileRequirement = parseExperienceRequirement(
    userProfile?.experience_level,
  );
  const jobRequirement = parseExperienceRequirement(job?.experience);

  if (profileRequirement.type === "unknown") {
    return 0;
  }

  const isEntryLevelProfile =
    profileRequirement.type === "entry" ||
    (profileRequirement.type === "range" &&
      profileRequirement.min === 0 &&
      profileRequirement.max <= 1) ||
    (profileRequirement.type === "exact" &&
      profileRequirement.min === 0);

  if (jobRequirement.type === "qualitative") {
    return isEntryLevelProfile ? 0 : 7;
  }

  if (isEntryLevelProfile && isSeniorRoleTitle(job?.title)) {
    return 0;
  }

  if (isEntryLevelProfile) {
    if (jobRequirement.type === "unknown") {
      return isEntryLevelTitle(job?.title) ? 15 : 7;
    }

    if (
      jobRequirement.type === "entry" ||
      (jobRequirement.type === "exact" &&
        jobRequirement.min === 0) ||
      (jobRequirement.type === "range" &&
        jobRequirement.min === 0 &&
        jobRequirement.max <= 1) ||
      (jobRequirement.type === "minimum" &&
        jobRequirement.min === 0)
    ) {
      return 15;
    }

    return 0;
  }

  if (jobRequirement.type === "unknown") {
    return 7;
  }

  const profileMin = profileRequirement.min ?? 0;
  const profileMax =
    profileRequirement.type === "minimum"
      ? Number.POSITIVE_INFINITY
      : profileRequirement.max ?? profileMin;
  const jobMin = jobRequirement.min ?? 0;

  if (jobRequirement.type === "minimum") {
    if (profileMin >= jobMin) {
      return 15;
    }

    return profileMax >= jobMin ? 7 : 0;
  }

  const jobMax = jobRequirement.max ?? jobMin;
  const requirementsOverlap =
    profileMin <= jobMax && jobMin <= profileMax;

  return requirementsOverlap ? 15 : 0;
}

export function getFresherSuitability(job) {
  const title = normalize(job?.title || "");
  const requirement = parseExperienceRequirement(job?.experience);

  if (isSeniorRoleTitle(title)) {
    return {
      level: "senior",
      label: "Not Fresher Friendly",
    };
  }

  if (requirement.type === "entry") {
    return {
      level: "friendly",
      label: "Fresher Friendly",
    };
  }

  if (requirement.type === "unknown") {
    if (isEntryLevelTitle(title)) {
      return {
        level: "friendly",
        label: "Fresher Friendly",
      };
    }

    return {
      level: "unknown",
      label: "Experience Not Specified",
    };
  }

  if (
    (requirement.type === "range" &&
      requirement.min === 0 &&
      requirement.max <= 1) ||
    (requirement.type === "exact" && requirement.min === 0)
  ) {
    return {
      level: "friendly",
      label: "Fresher Friendly",
    };
  }

  return {
    level: "mismatch",
    label: "Experience Required",
  };
}

export function isFreshJob(created) {
  if (!created) {
    return false;
  }

  const postedDate = new Date(created);
  const now = new Date();

  const diffMs = now - postedDate;
  const diffDays = Math.floor(
    diffMs / (1000 * 60 * 60 * 24)
  );

  return diffDays <= 3;
}
