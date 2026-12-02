
import { getFresherSuitability } from "./jobIndicators.js";

/**
 * Classifies recommendation suitability separately from the numerical match
 * score and the existing Fresher Friendly indicator.
 *
 * Labels:
 * - Good Fit: strong role, skills, location, and experience evidence.
 * - Partial Fit: relevant role, but evidence is incomplete or mixed.
 * - Stretch: relevant role, but substantial skill or experience gaps exist.
 * - Not Suitable: no role compatibility, or a clear fresher/experience mismatch.
 */
export function getRecommendationSuitability(job, profile, breakdown) {
  if (!job || !profile || !breakdown) {
    return { level: "partial", label: "Partial Fit" };
  }

  const roleScore = breakdown.role?.score ?? 0;
  const skillsAvailable = breakdown.skills?.available === true;
  const skillsScore = breakdown.skills?.score ?? 0;
  const experienceScore = breakdown.experience?.score ?? 0;
  const locationScore = breakdown.location?.score ?? 0;

  if (roleScore === 0) {
    return { level: "not-suitable", label: "Not Suitable" };
  }

  const fresherAssessment = getFresherSuitability(job);
  const isFresher =
    String(profile.experience_level || "").toLowerCase() === "fresher";

  if (
    isFresher &&
    ["senior", "mismatch"].includes(fresherAssessment.level)
  ) {
    return { level: "not-suitable", label: "Not Suitable" };
  }

  // A relevant role with a substantial, evidenced gap is a stretch.
  if (
    roleScore >= 15 &&
    (
      (skillsAvailable && skillsScore <= 25) ||
      experienceScore === 0
    )
  ) {
    return { level: "stretch", label: "Stretch" };
  }

  // Good Fit requires positive evidence across all four dimensions.
  if (
    roleScore === 20 &&
    skillsAvailable &&
    skillsScore >= 35 &&
    locationScore === 15 &&
    experienceScore === 15
  ) {
    return { level: "good", label: "Good Fit" };
  }

  return { level: "partial", label: "Partial Fit" };
}
