import { normalizeJobId, sameJobId } from "./jobIdentity.js";

export function getSavedJobIds(savedJobs) {
  return [
    ...new Set(
      savedJobs
        .map((job) => normalizeJobId(job.job_id))
        .filter((jobId) => jobId !== null)
    ),
  ];
}

export function upsertSavedJob(savedJobs, savedJob) {
  if (!savedJob || normalizeJobId(savedJob.job_id) === null) {
    throw new TypeError("Saved job must include a valid job_id");
  }

  return [
    savedJob,
    ...savedJobs.filter(
      (job) => !sameJobId(job.job_id, savedJob.job_id)
    ),
  ];
}

export function removeSavedJob(savedJobs, savedRowId) {
  return savedJobs.filter((job) => job.id !== savedRowId);
}
