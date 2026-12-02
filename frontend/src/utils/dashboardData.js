export async function loadDashboardData(loadJobs, loadProfile) {
  const [jobsResult, profileResult] = await Promise.allSettled([
    Promise.resolve().then(loadJobs),
    Promise.resolve().then(loadProfile),
  ]);

  if (jobsResult.status === "rejected") {
    throw jobsResult.reason;
  }

  return {
    jobs: jobsResult.value,
    profile:
      profileResult.status === "fulfilled"
        ? profileResult.value
        : null,
    profileError:
      profileResult.status === "rejected"
        ? profileResult.reason
        : null,
  };
}
