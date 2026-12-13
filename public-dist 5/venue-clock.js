// Anchor venue time to the browser's elapsed-time clock, which ignores wall-clock changes.
window.venueClock = (() => {
  let timestamp = Number(document.documentElement.dataset.venueNow);
  let sampledAt = performance.getEntriesByType('navigation')[0]?.responseStart || performance.now();

  function now() {
    if (!Number.isFinite(timestamp) || timestamp <= 0) return Date.now();
    return Math.floor(timestamp + Math.max(0, performance.now() - sampledAt));
  }

  function sync(serverTime, requestStartedAt) {
    if (!Number.isFinite(serverTime) || serverTime <= 0) return;
    const receivedAt = performance.now();
    const elapsed = Math.max(0, receivedAt - requestStartedAt);
    timestamp = serverTime;
    // Allow for network travel time without letting a slow request skew the site clock.
    sampledAt = receivedAt - Math.min(elapsed / 2, 1000);
  }

  return { now, sync };
})();
