import assert from "node:assert/strict";
import test from "node:test";

import {
  getJobProviderFeedback,
  getJobProviderNotice,
} from "../src/utils/jobProviderStatus.js";

test("discovery-disabled responses show the backend explanation", () => {
  assert.equal(
    getJobProviderNotice({
      discovery_enabled: false,
      message: " External job-provider discovery is disabled. ",
      jobs: [],
    }),
    "External job-provider discovery is disabled."
  );
});

test("discovery-disabled responses have a safe fallback message", () => {
  assert.equal(
    getJobProviderNotice({
      discovery_enabled: false,
      message: {},
    }),
    "External job discovery is disabled."
  );
});

test("missing provider configuration produces clear provider-specific notices", () => {
  assert.equal(
    getJobProviderNotice({
      provider_status: {
        adzuna: {
          status: "unavailable",
          reason: "missing_credentials",
        },
        greenhouse: {
          status: "unavailable",
          reason: "missing_board_configuration",
        },
      },
    }),
    "Adzuna is unavailable because its API credentials are not configured. "
      + "Greenhouse is unavailable because no job boards are configured."
  );
});

test("unknown unavailable providers use a generic safe notice", () => {
  assert.equal(
    getJobProviderNotice({
      provider_status: {
        unknown: {
          status: "unavailable",
          reason: "unexpected",
        },
      },
    }),
    "One or more job providers are unavailable because configuration is incomplete."
  );
});

test("malformed status metadata is ignored safely", () => {
  assert.equal(
    getJobProviderNotice({
      provider_status: [
        { status: "unavailable", reason: "missing_credentials" },
      ],
      message: "No matching jobs found.",
    }),
    ""
  );
});

test("configured empty results keep the existing generic empty state", () => {
  assert.equal(
    getJobProviderNotice({
      success: true,
      total: 0,
      jobs: [],
      message: "No matching jobs found in the selected time period.",
    }),
    ""
  );
});

test("a failed provider is named while the successful provider remains usable", () => {
  const feedback = getJobProviderFeedback({
    jobs: [{ id: "adzuna-1" }],
    provider_status: {
      adzuna: {
        status: "success",
        reason: "results_available",
      },
      greenhouse: {
        status: "failed",
        reason: "timeout",
      },
    },
  });

  assert.equal(feedback.kind, "warning");
  assert.match(feedback.message, /Greenhouse failed \(timed out\)/);
  assert.match(feedback.message, /successful providers are still shown/);
});

test("Adzuna failures are identified when Greenhouse results are available", () => {
  const feedback = getJobProviderFeedback({
    jobs: [{ id: "greenhouse-board-1" }],
    provider_status: {
      adzuna: {
        status: "failed",
        reason: "http_error",
      },
      greenhouse: {
        status: "success",
        reason: "results_available",
      },
    },
  });

  assert.equal(feedback.kind, "warning");
  assert.match(feedback.message, /Adzuna failed \(returned an HTTP error\)/);
});

test("both failed providers produce an error state naming both providers", () => {
  const feedback = getJobProviderFeedback({
    jobs: [],
    provider_status: {
      adzuna: {
        status: "failed",
        reason: "http_error",
      },
      greenhouse: {
        status: "failed",
        reason: "timeout",
      },
    },
  });

  assert.equal(feedback.kind, "error");
  assert.match(feedback.message, /Adzuna failed/);
  assert.match(feedback.message, /Greenhouse failed/);
});

test("one missing provider configuration is reported without hiding the other", () => {
  const feedback = getJobProviderFeedback({
    jobs: [],
    provider_status: {
      adzuna: {
        status: "success_empty",
        reason: "no_results",
      },
      greenhouse: {
        status: "unavailable",
        reason: "missing_board_configuration",
      },
    },
  });

  assert.equal(feedback.kind, "configuration");
  assert.match(feedback.message, /Greenhouse is unavailable/);
});

test("two successful empty provider searches retain the ordinary empty state", () => {
  assert.equal(
    getJobProviderFeedback({
      success: true,
      jobs: [],
      provider_status: {
        adzuna: {
          status: "success_empty",
          reason: "no_results",
        },
        greenhouse: {
          status: "success_empty",
          reason: "no_results",
        },
      },
    }),
    null
  );
});
