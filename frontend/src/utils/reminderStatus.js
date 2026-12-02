export function getReminderStatus(dateString, now = new Date()) {
  if (!dateString) {
    return "Not Scheduled";
  }

  const today = new Date(now);
  today.setHours(0, 0, 0, 0);

  const followUpDate = new Date(`${dateString}T00:00:00`);

  if (followUpDate < today) {
    return "Overdue";
  }

  if (followUpDate.getTime() === today.getTime()) {
    return "Due Today";
  }

  return "Upcoming";
}

export function getReminderCounts(applications, now = new Date()) {
  const counts = {
    overdue: 0,
    dueToday: 0,
    upcoming: 0,
  };

  for (const application of applications) {
    const status = getReminderStatus(
      application?.follow_up_date,
      now,
    );

    if (status === "Overdue") {
      counts.overdue += 1;
    } else if (status === "Due Today") {
      counts.dueToday += 1;
    } else if (status === "Upcoming") {
      counts.upcoming += 1;
    }
  }

  return counts;
}
