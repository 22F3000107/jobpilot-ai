function getLocalDateKey(date) {
  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"),
  ].join("-");
}

export function createLocalDateRefresh(
  onDateChange,
  {
    now = () => new Date(),
    setTimeoutFn = setTimeout,
    clearTimeoutFn = clearTimeout,
    documentRef = globalThis.document,
  } = {},
) {
  let currentDateKey = null;
  let timerId = null;
  let started = false;

  function refresh() {
    if (!started) {
      return;
    }

    if (timerId !== null) {
      clearTimeoutFn(timerId);
      timerId = null;
    }

    const currentTime = now();
    const dateKey = getLocalDateKey(currentTime);

    if (dateKey !== currentDateKey) {
      currentDateKey = dateKey;
      onDateChange(currentTime);
    }

    const nextMidnight = new Date(currentTime);
    nextMidnight.setHours(24, 0, 0, 0);
    const delay = Math.max(
      1,
      nextMidnight.getTime() - currentTime.getTime(),
    );

    timerId = setTimeoutFn(() => {
      timerId = null;
      refresh();
    }, delay);
  }

  function handleVisibilityChange() {
    if (documentRef?.visibilityState === "visible") {
      refresh();
    }
  }

  return {
    start() {
      if (started) {
        return;
      }

      started = true;
      documentRef?.addEventListener(
        "visibilitychange",
        handleVisibilityChange,
      );
      refresh();
    },
    stop() {
      if (!started) {
        return;
      }

      started = false;
      if (timerId !== null) {
        clearTimeoutFn(timerId);
        timerId = null;
      }
      documentRef?.removeEventListener(
        "visibilitychange",
        handleVisibilityChange,
      );
    },
  };
}
