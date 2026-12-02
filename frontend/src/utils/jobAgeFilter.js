const DAY_IN_MILLISECONDS = 24 * 60 * 60 * 1000;
const ISO_PUBLICATION_DATE =
  /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?(Z|[+-]\d{2}:?\d{2})?)?$/i;

function parsePublicationDate(value) {
  if (typeof value !== "string" || !value.trim()) {
    return null;
  }

  const trimmedValue = value.trim();
  const parts = ISO_PUBLICATION_DATE.exec(trimmedValue);

  if (!parts) {
    return null;
  }

  const [, year, month, day, hour, minute, second, , timezone] = parts;
  const daysInMonth = new Date(
    Date.UTC(Number(year), Number(month), 0)
  ).getUTCDate();

  if (
    Number(month) < 1 ||
    Number(month) > 12 ||
    Number(day) < 1 ||
    Number(day) > daysInMonth ||
    (hour !== undefined &&
      (Number(hour) > 23 ||
        Number(minute) > 59 ||
        Number(second || 0) > 59))
  ) {
    return null;
  }

  const normalizedValue = trimmedValue.includes(" ")
    ? trimmedValue.replace(" ", "T")
    : trimmedValue;
  const hasTimezone = Boolean(timezone);
  const timestamp = Date.parse(
    hasTimezone || !hour ? normalizedValue : `${normalizedValue}Z`
  );

  return Number.isFinite(timestamp) ? timestamp : null;
}

export function matchesJobAgeFilter(created, selectedDays, now = new Date()) {
  const publishedAt = parsePublicationDate(created);
  const currentTime =
    now instanceof Date ? now.getTime() : Date.parse(now);

  if (
    publishedAt === null ||
    !Number.isFinite(currentTime) ||
    publishedAt > currentTime
  ) {
    return false;
  }

  if (selectedDays === "all") {
    return true;
  }

  const maximumAge = Number(selectedDays) * DAY_IN_MILLISECONDS;
  return (
    Number.isFinite(maximumAge) &&
    maximumAge >= 0 &&
    currentTime - publishedAt <= maximumAge
  );
}
