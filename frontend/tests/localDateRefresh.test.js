import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { createLocalDateRefresh } from "../src/utils/localDateRefresh.js";

function makeHarness(initialTime) {
  let currentTime = new Date(initialTime);
  let nextTimerId = 1;
  const timers = new Map();
  const listeners = new Map();
  const changedDates = [];
  const clearedTimers = [];
  const documentRef = {
    visibilityState: "visible",
    addEventListener(event, listener) {
      listeners.set(event, listener);
    },
    removeEventListener(event, listener) {
      if (listeners.get(event) === listener) {
        listeners.delete(event);
      }
    },
  };

  const refresh = createLocalDateRefresh(
    (date) => changedDates.push(new Date(date)),
    {
      now: () => new Date(currentTime),
      setTimeoutFn(callback, delay) {
        const id = nextTimerId++;
        timers.set(id, { callback, delay });
        return id;
      },
      clearTimeoutFn(id) {
        clearedTimers.push(id);
        timers.delete(id);
      },
      documentRef,
    },
  );

  return {
    changedDates,
    clearedTimers,
    documentRef,
    listeners,
    refresh,
    setTime(date) {
      currentTime = new Date(date);
    },
    timers,
  };
}

test("refreshes once at local midnight and schedules only the next midnight", () => {
  const harness = makeHarness(new Date(2026, 10, 29, 23, 59, 30));
  harness.refresh.start();

  assert.equal(harness.changedDates.length, 1);
  assert.equal(harness.timers.size, 1);
  assert.equal([...harness.timers.values()][0].delay, 30_000);

  harness.setTime(new Date(2026, 10, 30, 0, 0, 1));
  const [timerId, timer] = [...harness.timers.entries()][0];
  harness.timers.delete(timerId);
  timer.callback();

  assert.equal(harness.changedDates.length, 2);
  assert.equal(harness.changedDates[1].getDate(), 30);
  assert.equal(harness.timers.size, 1);

  harness.refresh.stop();
  assert.equal(harness.timers.size, 0);
});

test("visibility refresh catches up when the tab returns after midnight", () => {
  const harness = makeHarness(new Date(2026, 10, 29, 22, 0));
  harness.refresh.start();
  harness.setTime(new Date(2026, 10, 30, 0, 5));

  harness.documentRef.visibilityState = "hidden";
  harness.listeners.get("visibilitychange")();
  assert.equal(harness.changedDates.length, 1);

  harness.documentRef.visibilityState = "visible";
  harness.listeners.get("visibilitychange")();
  assert.equal(harness.changedDates.length, 2);
  assert.equal(harness.changedDates[1].getDate(), 30);
  assert.equal(harness.timers.size, 1);

  harness.refresh.stop();
});

test("stop clears the timer and visibility listener", () => {
  const harness = makeHarness(new Date(2026, 10, 29, 12));
  harness.refresh.start();
  assert.equal(harness.timers.size, 1);
  assert.equal(harness.listeners.has("visibilitychange"), true);

  harness.refresh.stop();

  assert.equal(harness.timers.size, 0);
  assert.equal(harness.clearedTimers.length, 1);
  assert.equal(harness.listeners.has("visibilitychange"), false);
});

test("dashboard reminder counts depend on the refreshed local date and clean up on unmount", async () => {
  const appSource = await readFile(
    new URL("../src/App.vue", import.meta.url),
    "utf8",
  );

  assert.match(
    appSource,
    /getReminderCounts\(applications\.value,\s*localDate\.value\)/,
  );
  assert.match(appSource, /localDateRefresh\.start\(\)/);
  assert.match(appSource, /onUnmounted\(\(\) => \{\s*localDateRefresh\.stop\(\);/);
});
