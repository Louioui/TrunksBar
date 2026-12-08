const clockHour = (hour, showMinutes = false) =>
  (hour % 12 || 12) + (showMinutes ? ':00' : '') + (hour % 24 < 12 ? ' AM' : ' PM');

function isMenuSnapshot(snapshot) {
  if (!snapshot || typeof snapshot !== 'object') return false;
  const {menu, hours, events} = snapshot;
  if (!Array.isArray(menu?.['Happy Hour']) || !Number.isInteger(hours?.opens) ||
      !Number.isInteger(hours.ends) || hours.opens < 0 || hours.ends > 24 || hours.opens >= hours.ends) {
    return false;
  }
  if (!Object.values(menu).every(items => Array.isArray(items) && items.every(item =>
    Array.isArray(item) && item.length === 2 && typeof item[0] === 'string' && typeof item[1] === 'string'
  ))) return false;
  return events === undefined || Boolean(events && typeof events.version === 'string' &&
    typeof events.spotlight === 'string' && typeof events.lineup === 'string' &&
    Array.isArray(events.starts) && events.starts.every(start => typeof start === 'string'));
}

function watchDrinkMenu(applySnapshot, getEventsVersion) {
  let activeRefresh;
  let lastNotice;
  const notice = document.createElement('div');
  notice.id = 'menu-sync-status';
  notice.setAttribute('role', 'status');
  notice.setAttribute('aria-atomic', 'true');
  const menuList = document.querySelector('#results') ||
    document.querySelector('[data-happy-specials]')?.closest('[aria-live]');
  const updateLabel = document.getElementById('menu-update-status');
  menuList?.before(notice);

  function showNotice(state) {
    if (state === lastNotice) return;
    lastNotice = state;
    notice.replaceChildren();
    if (!state) return;
    if (updateLabel) updateLabel.textContent = '';

    const message = document.createElement('p');
    message.className = 'menu-note';
    if (state === 'sign-in') {
      message.textContent = 'Preview sign-in required. Menu information may be out of date. ';
      const link = document.createElement('a');
      link.href = window.location.href;
      link.target = '_blank';
      link.rel = 'noopener';
      link.textContent = 'Sign in again (opens a new tab)';
      message.append(link);
    } else {
      message.textContent = 'Menu updates paused. Menu information may be out of date.';
    }
    notice.append(message);
  }

  function cancelRefresh() {
    const controller = activeRefresh;
    activeRefresh = undefined;
    controller?.abort();
  }

  async function refresh() {
    if (activeRefresh || document.visibilityState !== 'visible') return;
    const controller = new AbortController();
    activeRefresh = controller;
    const isCurrent = () => activeRefresh === controller && document.visibilityState === 'visible';
    const timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const eventsVersion = getEventsVersion?.();
      const query = eventsVersion === undefined ? '' : '?' + new URLSearchParams({events_version: eventsVersion});
      const requestStartedAt = performance.now();
      const response = await fetch('/menu-data' + query, {cache: 'no-store', signal: controller.signal});
      if (!isCurrent()) return;
      if (!response.ok) {
        showNotice(response.status === 401 ? 'sign-in' : 'paused');
        return;
      }
      const snapshot = await response.json();
      if (controller.signal.aborted || !isCurrent()) return;
      if (!isMenuSnapshot(snapshot)) {
        showNotice('paused');
        return;
      }
      applySnapshot(snapshot, requestStartedAt);
      showNotice(undefined);
    } catch {
      if (isCurrent()) showNotice('paused');
    } finally {
      clearTimeout(timeout);
      if (activeRefresh === controller) activeRefresh = undefined;
    }
  }

  window.addEventListener('focus', refresh);
  window.addEventListener('online', () => {
    cancelRefresh();
    refresh();
  });
  // A response started before the guest left may contain prices staff have since changed.
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') refresh();
    else cancelRefresh();
  });
  window.addEventListener('pagehide', cancelRefresh);
  window.addEventListener('pageshow', event => { if (event.persisted) refresh(); });
  window.setInterval(refresh, 15000);
}
