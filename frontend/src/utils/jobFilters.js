
import { classifyJobLocation } from "./jobIndicators.js";

export function matchesJobTypeFilter(job, selectedJobType) {
  const selectedType = String(selectedJobType || "")
    .toLowerCase()
    .trim();

  if (!selectedType) {
    return true;
  }

  if (selectedType === "fresher") {
    return job.suitability === "friendly";
  }

  return Boolean(
    job.job_type?.toLowerCase().includes(selectedType)
  );
}

export function matchesRemoteOnlyFilter(job) {
  const locationType = classifyJobLocation(job).type;

  return [
    "remote-india",
    "remote-outside-india",
    "remote-unknown",
  ].includes(locationType);
}
