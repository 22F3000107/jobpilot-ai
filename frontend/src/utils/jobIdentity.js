export function normalizeJobId(jobId) {
  if (jobId === null || jobId === undefined) {
    return null;
  }

  return String(jobId);
}

export function sameJobId(left, right) {
  const normalizedLeft = normalizeJobId(left);
  const normalizedRight = normalizeJobId(right);

  return (
    normalizedLeft !== null &&
    normalizedRight !== null &&
    normalizedLeft === normalizedRight
  );
}
