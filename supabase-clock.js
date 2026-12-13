(() => {
  const pinForm = document.querySelector('#pin-form');
  const setupDetails = document.querySelector('#clock-pin-setup');
  const setupForm = document.querySelector('#clock-setup-form');
  const session = document.querySelector('#clock-session');
  const punchForm = document.querySelector('#punch-form');
  const action = document.querySelector('#punch-action');
  const breakForm = document.querySelector('#clock-break-form');
  const breakAction = document.querySelector('#clock-break-action');
  const breakStatus = document.querySelector('#clock-break-status');
  const tips = document.querySelector('#clock-tips');
  const message = document.querySelector('#clock-message');
  const punchStatus = document.querySelector('#clock-punch-status');
  const refreshButton = document.querySelector('#clock-refresh');
  const signOutButton = document.querySelector('#clock-signout');
  const recoveryPanel = document.querySelector('#clock-recovery');
  const recoveryMessage = document.querySelector('#clock-recovery-message');
  const recoveryContinue = document.querySelector('#clock-recovery-continue');
  const reportButton = document.querySelector('#clock-report-earnings');
  const backButton = document.querySelector('#clock-back-to-punch');
  const reportContext = document.querySelector('#clock-earnings-context');
  const earningsInputs = punchForm.querySelectorAll('input');
  const pacific = new Intl.DateTimeFormat('en-US', {
    dateStyle: 'medium', timeStyle: 'short', timeZone: 'America/Los_Angeles',
  });
  let pendingPunch;
  let token;
  let employeeId;
  let latestTimecardId;
  let openTimecard;
  let breakStarted;
  let breakEnded;
  let clockedOutToday;
  let shiftRole;
  let pendingEarnings;
  let earningReport;
  let statusRevision = 0;
  const uuid = /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i;
  const recoveryPrefix = 'trunks-pilot-punch:';

  function recoveryKey() {
    return recoveryPrefix + employeeId;
  }

  function rememberPunch(punch) {
    if (!uuid.test(employeeId)) return;
    // Keep only the record reference. The session token and earnings stay in memory.
    try {
      sessionStorage.setItem(recoveryKey(), JSON.stringify({
        kind: punch.kind, target: punch.target, previous: latestTimecardId ?? null,
        expires: Date.now() + 30 * 60_000,
      }));
    } catch {}
  }

  function clearPunchRecovery() {
    try { sessionStorage.removeItem(recoveryKey()); } catch {}
  }

  function showPunchRecovery(status) {
    if (!status || !uuid.test(employeeId)) return false;
    let prior;
    try {
      const now = Date.now();
      for (const key of Object.keys(sessionStorage)) {
        if (!key.startsWith(recoveryPrefix)) continue;
        let marker;
        try { marker = JSON.parse(sessionStorage.getItem(key)); } catch {}
        if (!(marker?.expires > now)) sessionStorage.removeItem(key);
        else if (key === recoveryKey()) prior = marker;
      }
    } catch {}
    if (!prior || !['clock-in', 'clock-out', 'earnings report', 'break start', 'break end'].includes(prior.kind)) {
      clearPunchRecovery();
      return false;
    }
    const record = status.recent_timecards?.find(card => card.id === prior.target);
    if (prior.kind === 'clock-in' && (status.open_timecard_id ||
        (latestTimecardId && latestTimecardId !== prior.previous))) {
      recoveryMessage.textContent = 'A clock-in is on file. Check your recent timecards before making another punch.';
    } else if (prior.kind === 'earnings report' && record?.total_reported != null) {
      recoveryMessage.textContent = 'Your earnings report is on file.';
    } else if (prior.kind === 'clock-out' && record?.clock_out_at) {
      recoveryMessage.textContent = 'Your clock-out is on file for ' + pacific.format(new Date(record.clock_out_at)) + '.';
      if (['Bartender', 'Barback'].includes(record.role) && record.total_reported == null) {
        recoveryMessage.textContent += ' Your earnings report is still missing. Report your earnings or ask your manager.';
      }
    } else if (prior.kind === 'break start' && record?.break_started_at) {
      recoveryMessage.textContent = 'Your break start is on file.';
    } else if (prior.kind === 'break end' && record?.break_ended_at) {
      recoveryMessage.textContent = 'Your break end is on file.';
    } else {
      recoveryMessage.textContent = 'Your earlier ' + prior.kind + ' could not be confirmed. ' +
        'Check your recent timecards or ask your manager before trying again.';
    }
    recoveryPanel.hidden = false;
    punchForm.hidden = breakForm.hidden = reportButton.hidden = refreshButton.disabled = true;
    return true;
  }

  async function call(path, body) {
    const requestToken = token;
    const headers = {};
    if (requestToken) headers.Authorization = 'Bearer ' + requestToken;
    if (body) headers['Content-Type'] = 'application/json';
    let response;
    try {
      response = await fetch('/api/staff/team/' + path, {
        method: body ? 'POST' : 'GET', headers, body: body && JSON.stringify(body),
        signal: AbortSignal.timeout(12000),
      });
    } catch {
      throw new Error(body
        ? 'No confirmation came back. Check the connection before trying again.'
        : 'Could not reach the staff server. Check the connection and try again.');
    }
    if (response.status === 401 && requestToken && requestToken === token) {
      signOut();
      throw Object.assign(new Error('Your Team Clock session has ended. Sign in again.'), {status: 401});
    }
    let result;
    try {
      result = await response.json();
      if (!result || typeof result !== 'object' || Array.isArray(result)) throw new Error();
    } catch {
      throw new Error('Team Clock could not confirm the server response. Check your connection and try again.');
    }
    if (!response.ok) throw Object.assign(new Error(result.error), {status: response.status, code: result.code});
    let confirmed = !Object.hasOwn(result, 'error');
    if (path === 'sign-in') confirmed &&=
      typeof result.token === 'string' && /^[A-Za-z0-9_-]{43}$/.test(result.token);
    if (path === 'sign-out') confirmed &&= result.signed_out === true;
    if (path === 'setup') confirmed &&= result.updated === true;
    if (path === 'status') confirmed &&= uuid.test(result.employee_id) && typeof result.full_name === 'string' &&
      ['Bartender', 'Barback', 'Security', 'DJ', 'Manager'].includes(result.role) &&
      ['schedules', 'notifications', 'recent_timecards'].every(key => Array.isArray(result[key]));
    if (!confirmed) throw new Error('Team Clock could not confirm the server response. Check your connection and try again.');
    return result;
  }

  function renderPunchForm() {
    const role = earningReport?.role ?? (openTimecard ? shiftRole : null);
    action.textContent = earningReport ? 'Save earnings report' : openTimecard ? 'Clock out' :
      clockedOutToday ? 'Clock in for another shift' : 'Clock in';
    tips.disabled = tips.hidden = role !== 'Bartender' && role !== 'Barback';
    breakForm.hidden = !openTimecard || Boolean(earningReport || pendingPunch) || punchForm.hidden;
    breakAction.hidden = Boolean(breakEnded);
    breakAction.textContent = breakStarted ? 'End break' : 'Start break';
    breakStatus.textContent = breakEnded
      ? 'Break ended at ' + pacific.format(new Date(breakEnded)) + ' Pacific.'
      : breakStarted ? 'On break since ' + pacific.format(new Date(breakStarted)) + ' Pacific. End your break before clocking out.' : '';
    action.disabled = Boolean(breakStarted && !breakEnded && !earningReport);
    reportButton.hidden = !pendingEarnings || Boolean(earningReport);
    if (pendingEarnings) {
      reportButton.textContent = 'Report earnings for ' + pacific.format(new Date(pendingEarnings.clock_in_at));
    }
    backButton.hidden = reportContext.hidden = !earningReport;
    reportContext.textContent = earningReport
      ? earningReport.role + ' shift started ' + pacific.format(new Date(earningReport.clock_in_at)) +
        '. Clock-out recorded ' + pacific.format(new Date(earningReport.clock_out_at)) + ' Pacific.'
      : '';
  }

  function setPendingPunch(punch) {
    pendingPunch = punch;
    for (const input of earningsInputs) input.readOnly = Boolean(punch);
    refreshButton.disabled = reportButton.disabled = backButton.disabled = Boolean(punch);
    if (punch) {
      breakForm.hidden = true;
      action.textContent = 'Retry ' + punch.kind;
    }
    else renderPunchForm();
  }

  function signOut() {
    token = null;
    employeeId = latestTimecardId = null;
    openTimecard = null;
    breakStarted = breakEnded = null;
    clockedOutToday = false;
    shiftRole = pendingEarnings = earningReport = null;
    setPendingPunch(null);
    session.hidden = true;
    recoveryPanel.hidden = true;
    recoveryMessage.textContent = '';
    punchForm.hidden = false;
    pinForm.hidden = false;
    pinForm.reset();
    setupDetails.hidden = setupDetails.open = false;
    setupForm.reset();
    punchForm.reset();
    for (const id of ['#clock-schedule', '#clock-updates', '#clock-timecards']) {
      document.querySelector(id).replaceChildren();
    }
    document.querySelector('#employee-name').textContent = '';
    punchStatus.textContent = '';
    pinForm.elements.pin.focus();
  }

  async function endSession() {
    try {
      if (token) await call('sign-out', {});
      return true;
    } catch {
      return false;
    } finally {
      signOut();
    }
  }

  async function refreshStatus() {
    const requestToken = token;
    const revision = ++statusRevision;
    const status = await call('status');
    if (!token || requestToken !== token || revision !== statusRevision || pendingPunch) return;
    document.querySelector('#employee-name').textContent = status.full_name;
    const previousTarget = earningReport?.id ?? openTimecard;
    openTimecard = status.open_timecard_id;
    breakStarted = status.break_started_at;
    breakEnded = status.break_ended_at;
    employeeId = status.employee_id;
    latestTimecardId = status.recent_timecards?.[0]?.id;
    const mostRecentCheckout = status.recent_timecards?.find(card => card.clocked_out_today);
    clockedOutToday = Boolean(mostRecentCheckout);
    if (openTimecard && status.clock_in_at) {
      punchStatus.textContent = 'Already clocked in · ' + pacific.format(new Date(status.clock_in_at)) + ' Pacific.';
    } else if (openTimecard) {
      punchStatus.textContent = 'Already clocked in.';
    } else if (mostRecentCheckout) {
      punchStatus.textContent = 'Already clocked out · ' + pacific.format(new Date(mostRecentCheckout.clock_out_at)) + ' Pacific.';
    } else {
      punchStatus.textContent = status.scheduled_for_punch
        ? 'Ready to clock in.'
        : 'No scheduled shift. If you’re working, you can still clock in.';
    }
    shiftRole = status.shift_role;
    pendingEarnings = status.pending_earnings;
    if (earningReport) earningReport = earningReport.id === pendingEarnings?.id ? pendingEarnings : null;
    if (previousTarget !== (earningReport?.id ?? openTimecard)) punchForm.reset();
    renderPunchForm();
    renderSchedule(status);
    return status;
  }

  function shiftLabel(shift) {
    return shift.role + ' · ' + pacific.format(new Date(shift.starts_at)) + ' to ' +
      pacific.format(new Date(shift.ends_at)) + ' Pacific';
  }

  function fillList(selector, items, empty) {
    const list = document.querySelector(selector);
    list.replaceChildren();
    for (const text of items.length ? items : [empty]) {
      const row = document.createElement('li');
      row.textContent = text;
      list.append(row);
    }
    return list;
  }

  function renderSchedule(status) {
    const shifts = status.schedules ?? [];
    fillList('#clock-schedule', shifts.map(shiftLabel), 'No upcoming shifts.');
    fillList('#clock-updates', (status.notifications ?? []).map(
      item => item.title + ' · ' + item.message
    ), 'No updates.');
    fillList('#clock-timecards', (status.recent_timecards ?? []).map(card => {
      const ends = card.clock_out_at ? pacific.format(new Date(card.clock_out_at)) : 'Working';
      const reported = card.total_reported === null ? '' : ' · Reported $' + card.total_reported;
      const breakLabel = card.break_started_at
        ? ' · Break ' + pacific.format(new Date(card.break_started_at)) +
          (card.break_ended_at ? ' to ' + pacific.format(new Date(card.break_ended_at)) : ' (in progress)')
        : '';
      return card.role + ' · ' + pacific.format(new Date(card.clock_in_at)) + ' to ' + ends + reported + breakLabel;
    }), 'No timecards yet.');
  }

  async function submit(form, task) {
    const button = form.querySelector('button');
    if (button.disabled) return;
    button.disabled = true;
    message.textContent = '';
    try {
      await task();
    } catch (error) {
      message.textContent = error.message || 'Try again shortly.';
    } finally {
      button.disabled = false;
    }
  }

  async function signIn(path, body) {
    const pinButton = pinForm.querySelector('button');
    pinButton.disabled = true;
    try {
      token = (await call(path, body)).token;
      const status = await refreshStatus();
      pinForm.hidden = true;
      setupDetails.hidden = true;
      setupDetails.open = false;
      setupForm.reset();
      session.hidden = false;
      (showPunchRecovery(status) ? recoveryContinue : action.disabled ? breakAction : action).focus();
    } catch (error) {
      if (token) await endSession();
      throw error;
    } finally {
      pinButton.disabled = false;
    }
  }

  pinForm.addEventListener('submit', event => {
    event.preventDefault();
    submit(pinForm, async () => {
      const pin = pinForm.elements.pin.value;
      pinForm.reset();
      await signIn('sign-in', {pin});
    });
  });

  setupForm.addEventListener('submit', event => {
    event.preventDefault();
    submit(setupForm, async () => {
      const details = Object.fromEntries(new FormData(setupForm));
      setupForm.elements.pin.value = setupForm.elements.confirm.value = '';
      await call('setup', details);
      setupForm.reset();
      setupDetails.open = false;
      message.textContent = 'Your PIN is ready. Sign in with your new PIN.';
      pinForm.elements.pin.focus();
    });
  });

  recoveryContinue.addEventListener('click', async () => {
    recoveryContinue.disabled = true;
    try {
      await refreshStatus();
      clearPunchRecovery();
      recoveryPanel.hidden = true;
      punchForm.hidden = false;
      refreshButton.disabled = false;
      renderPunchForm();
      (action.disabled ? breakAction : action).focus();
    } catch (error) {
      message.textContent = error.message;
    } finally {
      recoveryContinue.disabled = false;
    }
  });

  reportButton.addEventListener('click', () => {
    earningReport = pendingEarnings;
    punchForm.reset();
    renderPunchForm();
    punchForm.querySelector('fieldset:not([hidden]) input')?.focus();
  });

  backButton.addEventListener('click', () => {
    earningReport = null;
    punchForm.reset();
    renderPunchForm();
    (action.disabled ? breakAction : action).focus();
  });

  breakForm.addEventListener('submit', event => {
    event.preventDefault();
    if (!openTimecard || pendingPunch || earningReport || breakEnded) return;
    submit(breakForm, async () => {
      const timecard = openTimecard;
      const step = breakStarted ? 'end' : 'start';
      rememberPunch({kind: 'break ' + step, target: timecard});
      action.disabled = refreshButton.disabled = signOutButton.disabled = reportButton.disabled = true;
      try {
        const receipt = await call('timecards/' + timecard + '/break/' + step, {});
        if (receipt.timecard_id !== timecard) throw new Error('The server did not confirm this break punch.');
        clearPunchRecovery();
        const ended = await endSession();
        const saved = step === 'start' ? 'Break started.' : 'Break ended.';
        message.textContent = ended ? saved : saved + ' Server sign-out could not be confirmed.';
      } catch (error) {
        const status = token ? await refreshStatus().catch(() => null) : null;
        const savedBreak = step === 'start' ? status?.break_started_at : status?.break_ended_at;
        if (status?.open_timecard_id === timecard && savedBreak) {
          clearPunchRecovery();
          const ended = await endSession();
          const saved = step === 'start' ? 'Break started.' : 'Break ended.';
          message.textContent = ended ? saved : saved + ' Server sign-out could not be confirmed.';
          return;
        }
        throw error;
      } finally {
        refreshButton.disabled = signOutButton.disabled = reportButton.disabled = false;
        renderPunchForm();
      }
    });
  });

  punchForm.addEventListener('submit', event => {
    event.preventDefault();
    submit(punchForm, async () => {
      const target = earningReport?.id ?? openTimecard;
      const role = earningReport?.role ?? (openTimecard ? shiftRole : null);
      const details = Object.fromEntries(new FormData(punchForm));
      if (role === 'Barback' && Object.hasOwn(details, 'pos_tips')) {
        details.barback_earnings = details.pos_tips;
        delete details.pos_tips;
      }
      const punch = pendingPunch ?? {
        kind: earningReport ? 'earnings report' : (openTimecard ? 'clock-out' : 'clock-in'),
        path: target ? 'clock-out/' + target : 'clock-in',
        target: target ?? null,
        details,
      };
      if (!pendingPunch) rememberPunch(punch);
      setPendingPunch(punch);
      signOutButton.disabled = true;
      action.textContent = 'Saving ' + punch.kind + '…';
      const actionName = punch.kind[0].toUpperCase() + punch.kind.slice(1);
      try {
        const receipt = await call(punch.path, punch.details);
        if (!uuid.test(receipt?.timecard_id) || (punch.target && punch.target !== receipt.timecard_id)) {
          throw new Error('The server did not confirm this punch.');
        }
        clearPunchRecovery();
        const ended = await endSession();
        const saved = actionName + ' saved.';
        message.textContent = ended ? saved : saved + ' Server sign-out could not be confirmed.';
      } catch (error) {
        if (error.code === 'stale_clock_in') {
          clearPunchRecovery();
          await endSession();
          throw error;
        }
        if (!token || error.status === 400 || error.status === 404 || error.code === 'break_in_progress') {
          if (token) clearPunchRecovery();
          setPendingPunch(null);
          if (error.code === 'break_in_progress') await refreshStatus().catch(() => {});
          throw error;
        }
        setPendingPunch(punch);
        throw new Error(actionName + ' unconfirmed. Retry to check the same submission. ' +
          'If the connection stays down, tell your manager and use the paper log.');
      } finally {
        signOutButton.disabled = false;
      }
    }).then(() => {
      renderPunchForm();
      if (pendingPunch) setPendingPunch(pendingPunch);
      if (pendingPunch) action.focus();
    });
  });

  refreshButton.addEventListener('click', async () => {
    if (pendingPunch || refreshButton.disabled) return;
    refreshButton.disabled = true;
    message.textContent = '';
    try {
      await refreshStatus();
      if (token && !pendingPunch) message.textContent = 'Schedule and updates refreshed.';
    } catch (error) {
      if (!pendingPunch) message.textContent = error.message;
    } finally {
      refreshButton.disabled = Boolean(pendingPunch);
    }
  });

  signOutButton.addEventListener('click', async event => {
    event.currentTarget.disabled = true;
    action.disabled = true;
    const button = event.currentTarget;
    const ended = await endSession();
    button.disabled = false;
    action.disabled = false;
    message.textContent = ended ? 'Signed out.' : 'Signed out on this device. Server sign-out could not be confirmed.';
  });
})();
