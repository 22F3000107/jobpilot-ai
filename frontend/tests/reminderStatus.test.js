import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import test from "node:test";

import {
  getReminderCounts,
  getReminderStatus,
} from "../src/utils/reminderStatus.js";

const reminderDate = "2026-11-30";
const scenarios = [
  {
    now: new Date(2026, 10, 29, 12),
    status: "Upcoming",
    counts: { overdue: 0, dueToday: 0, upcoming: 1 },
  },
  {
    now: new Date(2026, 10, 30, 12),
    status: "Due Today",
    counts: { overdue: 0, dueToday: 1, upcoming: 0 },
  },
  {
    now: new Date(2026, 11, 1, 12),
    status: "Overdue",
    counts: { overdue: 1, dueToday: 0, upcoming: 0 },
  },
];

test("classifies the same date-only reminder against controlled local dates", () => {
  for (const scenario of scenarios) {
    assert.equal(
      getReminderStatus(reminderDate, scenario.now),
      scenario.status,
    );
  }
});

test("dashboard counts transition for the same reminder date", () => {
  const applications = [
    { follow_up_date: reminderDate },
  ];

  for (const scenario of scenarios) {
    assert.deepEqual(
      getReminderCounts(applications, scenario.now),
      scenario.counts,
    );
  }
});

test("date-only reminder parsing keeps its local calendar day across timezones", () => {
  const helperUrl = new URL(
    "../src/utils/reminderStatus.js",
    import.meta.url,
  ).href;
  const code = `
    import { getReminderStatus } from ${JSON.stringify(helperUrl)};
    const cases = [
      [new Date(2026, 10, 29, 12), "Upcoming"],
      [new Date(2026, 10, 30, 12), "Due Today"],
      [new Date(2026, 11, 1, 12), "Overdue"],
    ];
    for (const [now, expected] of cases) {
      const actual = getReminderStatus("2026-11-30", now);
      if (actual !== expected) {
        throw new Error(expected + " expected; got " + actual);
      }
    }
  `;

  for (const timeZone of [
    "UTC",
    "America/Los_Angeles",
    "Asia/Kolkata",
    "Pacific/Kiritimati",
  ]) {
    const result = spawnSync(
      process.execPath,
      ["--input-type=module", "-e", code],
      {
        encoding: "utf8",
        env: { ...process.env, TZ: timeZone },
      },
    );

    assert.equal(
      result.status,
      0,
      `${timeZone}: ${result.stderr || result.stdout}`,
    );
  }
});

test("dashboard summary counters use the shared reminder count helper", async () => {
  const appSource = await readFile(
    new URL("../src/App.vue", import.meta.url),
    "utf8",
  );

  assert.match(
    appSource,
    /getReminderCounts\(applications\.value,\s*localDate\.value\)/,
  );
  assert.match(
    appSource,
    /const overdueReminders = computed\(\(\) => reminderCounts\.value\.overdue\)/,
  );
  assert.match(
    appSource,
    /const remindersDueToday = computed\(\(\) => reminderCounts\.value\.dueToday\)/,
  );
  assert.match(
    appSource,
    /const upcomingReminders = computed\(\(\) => reminderCounts\.value\.upcoming\)/,
  );
});
