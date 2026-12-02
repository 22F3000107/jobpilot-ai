import { calculateMatchScore } from "./matchScoring.js";
import { sameJobId } from "./jobIdentity.js";

export function getMatchedSavedJobs(savedJobs, jobs, profile) {
  return savedJobs.map((savedJob) => {
    if (!profile) {
      return {
        ...savedJob,
        displayedMatchScore: null,
        matchScoreSource: "profile-required",
      };
    }

    const fullJob = jobs.find((job) =>
      sameJobId(job.id, savedJob.job_id)
    );

    if (!fullJob) {
      return {
        ...savedJob,
        displayedMatchScore: savedJob.match_score,
        matchScoreSource: "saved-time",
      };
    }

    const match = calculateMatchScore(fullJob, profile);

    return {
      ...savedJob,
      displayedMatchScore: match.score,
      matchScoreSource: "current",
    };
  });
}
