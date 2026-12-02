const PROVIDERS = ["adzuna", "greenhouse"];

const PROVIDER_LABELS = {
  adzuna: "Adzuna",
  greenhouse: "Greenhouse",
};

const PROVIDER_CONFIGURATION_MESSAGES = {
  adzuna: {
    missing_credentials:
      "Adzuna is unavailable because its API credentials are not configured.",
  },
  greenhouse: {
    missing_board_configuration:
      "Greenhouse is unavailable because no job boards are configured.",
  },
};

const FAILURE_REASON_MESSAGES = {
  timeout: "timed out",
  http_error: "returned an HTTP error",
  malformed_response: "returned malformed data",
  request_error: "could not be reached",
  multiple_failures: "failed in multiple ways",
};

const UNKNOWN_PROVIDER_MESSAGE =
  "One or more job providers are unavailable because configuration is incomplete.";

function providerLabel(provider) {
  return Object.prototype.hasOwnProperty.call(
    PROVIDER_LABELS,
    provider
  )
    ? PROVIDER_LABELS[provider]
    : "A job provider";
}

function configurationMessage(provider, status) {
  const providerMessages =
    Object.prototype.hasOwnProperty.call(
      PROVIDER_CONFIGURATION_MESSAGES,
      provider
    )
      ? PROVIDER_CONFIGURATION_MESSAGES[provider]
      : null;
  const message =
    providerMessages
    && Object.prototype.hasOwnProperty.call(
      providerMessages,
      status.reason
    )
      ? providerMessages[status.reason]
      : null;

  return message || UNKNOWN_PROVIDER_MESSAGE;
}

function failureMessage(provider, status) {
  const reportedReasons = Array.isArray(status.failure_reasons)
    ? status.failure_reasons
    : [status.reason];
  const reasons = [...new Set(
    reportedReasons.map((reason) => (
      Object.prototype.hasOwnProperty.call(
        FAILURE_REASON_MESSAGES,
        reason
      )
        ? FAILURE_REASON_MESSAGES[reason]
        : "encountered an error"
    ))
  )];
  const failureType =
    status.status === "partial_failure"
      ? "had a partial failure"
      : "failed";

  return `${providerLabel(provider)} ${failureType} (${reasons.join(" and ")}).`;
}

export function getJobProviderFeedback(response) {
  if (!response || typeof response !== "object" || Array.isArray(response)) {
    return null;
  }

  if (response.discovery_enabled === false) {
    return {
      kind: "disabled",
      message: typeof response.message === "string" && response.message.trim()
        ? response.message.trim()
        : "External job discovery is disabled.",
    };
  }

  const providerStatus = response.provider_status;
  if (
    !providerStatus
    || typeof providerStatus !== "object"
    || Array.isArray(providerStatus)
  ) {
    return null;
  }

  const configurationEntries = Object.entries(providerStatus).filter(
    ([, status]) =>
      status
      && typeof status === "object"
      && !Array.isArray(status)
      && status.status === "unavailable"
  );
  const failureEntries = Object.entries(providerStatus).filter(
    ([, status]) =>
      status
      && typeof status === "object"
      && !Array.isArray(status)
      && ["failed", "partial_failure"].includes(status.status)
  );
  const configurationMessages = configurationEntries.map(
    ([provider, status]) => configurationMessage(provider, status)
  );
  const failureMessages = failureEntries.map(
    ([provider, status]) => failureMessage(provider, status)
  );

  const knownProviderStatuses = PROVIDERS.map(
    (provider) => providerStatus[provider]?.status
  );
  const noProviderAvailable =
    knownProviderStatuses.every(
      (status) => status === "failed" || status === "unavailable"
    )
    && knownProviderStatuses.includes("failed");

  if (noProviderAvailable) {
    return {
      kind: "error",
      message: [
        ...configurationMessages,
        ...failureMessages,
        "No provider could return job results. Please retry after resolving the provider issue.",
      ].join(" "),
    };
  }

  if (failureMessages.length) {
    return {
      kind: "warning",
      message: [
        ...configurationMessages,
        ...failureMessages,
        "Results from successful providers are still shown.",
      ].join(" "),
    };
  }

  if (configurationMessages.length) {
    return {
      kind: "configuration",
      message: [...new Set(configurationMessages)].join(" "),
    };
  }

  return null;
}

export function getJobProviderNotice(response) {
  return getJobProviderFeedback(response)?.message || "";
}
