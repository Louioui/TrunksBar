(() => {
  const pinForm = document.querySelector('#pin-form');
  const demoForm = document.querySelector('#demo-badge-form');
  const nfcSection = document.querySelector('#clock-nfc');
  const nfcButton = document.querySelector('#clock-nfc-scan');
  const nfcStatus = document.querySelector('#clock-nfc-status');
  const setupDetails = document.querySelector('#clock-pin-setup');
  const setupForm = document.querySelector('#clock-setup-form');
  const session = document.querySelector('#clock-session');
  const punchForm = document.querySelector('#punch-form');
  const action = document.querySelector('#punch-action');
  const tips = document.querySelector('#clock-tips');
  const earnings = document.querySelector('#clock-earnings');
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
  const offerForm = document.querySelector('#coverage-offer');
  const shiftSelect = offerForm.elements.shift_id;
  const pacific = new Intl.DateTimeFormat('en-US', {
    dateStyle: 'medium', timeStyle: 'short', timeZone: 'America/Los_Angeles',
  });
  let pendingOffer;
  let pendingPunch;
  let token;
  let employeeId;
  let latestTimecardId;
  let openTimecard;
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
    if (!prior || !['clock-in', 'clock-out', 'earnings report'].includes(prior.kind)) {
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
    } else {
      recoveryMessage.textContent = 'Your earlier ' + prior.kind + ' could not be confirmed. ' +
        'Check your recent timecards or ask your manager before trying again.';
    }
    recoveryPanel.hidden = false;
    punchForm.hidden = reportButton.hidden = refreshButton.disabled = true;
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
    if (path === 'sign-in' || path === 'demo-sign-in' || path === 'nfc-sign-in') confirmed &&=
      typeof result.token === 'string' && /^[A-Za-z0-9_-]{43}$/.test(result.token);
    if (path === 'sign-out') confirmed &&= result.signed_out === true;
    if (path === 'setup') confirmed &&= result.updated === true;
    if (path === 'coverage') confirmed &&= result.request_id === body.request_id && result.status === 'Offered';
    if (/^coverage\/[^/]+\/response$/.test(path)) confirmed &&= result.request_id === path.split('/')[1] &&
      result.status === (body.accept ? 'Accepted' : 'Declined');
    if (/^coverage\/[^/]+\/withdraw$/.test(path)) confirmed &&= result.request_id === path.split('/')[1] &&
      result.status === 'Cancelled';
    if (path === 'status') confirmed &&= uuid.test(result.employee_id) && typeof result.full_name === 'string' &&
      typeof result.employee_code === 'string' && ['Bartender', 'Barback', 'Security', 'Manager'].includes(result.role) &&
      ['schedules', 'coverage', 'notifications', 'recent_timecards'].every(key => Array.isArray(result[key]));
    if (!confirmed) throw new Error('Team Clock could not confirm the server response. Check your connection and try again.');
    return result;
  }

  function renderPunchForm() {
    const role = earningReport?.role ?? (openTimecard ? shiftRole : null);
    action.textContent = earningReport ? 'Save earnings report' : openTimecard ? 'Clock out' :
      clockedOutToday ? 'Clock in for another shift' : 'Clock in';
    tips.disabled = tips.hidden = role !== 'Bartender';
    earnings.disabled = earnings.hidden = role !== 'Barback';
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
    if (punch) action.textContent = 'Retry ' + punch.kind;
    else renderPunchForm();
  }

  function signOut() {
    token = null;
    employeeId = latestTimecardId = null;
    openTimecard = null;
    clockedOutToday = false;
    shiftRole = pendingEarnings = earningReport = null;
    setPendingPunch(null);
    session.hidden = true;
    recoveryPanel.hidden = true;
    recoveryMessage.textContent = '';
    punchForm.hidden = false;
    pinForm.hidden = false;
    nfcSection.hidden = false;
    nfcStatus.textContent = '';
    pinForm.reset();
    setupDetails.hidden = setupDetails.open = false;
    setupForm.reset();
    if (demoForm) {
      demoForm.hidden = false;
      demoForm.reset();
    }
    punchForm.reset();
    offerForm.reset();
    offerForm.hidden = true;
    shiftSelect.replaceChildren();
    for (const id of ['#clock-schedule', '#clock-coverage', '#clock-outgoing-coverage', '#clock-updates', '#clock-timecards']) {
      document.querySelector(id).replaceChildren();
    }
    pendingOffer = null;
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
    document.querySelector('#employee-name').textContent =
      status.full_name + ' · ' + status.employee_code;
    const previousTarget = earningReport?.id ?? openTimecard;
    openTimecard = status.open_timecard_id;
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
      return card.role + ' · ' + pacific.format(new Date(card.clock_in_at)) + ' to ' + ends + reported;
    }), 'No timecards yet.');
    const selected = shiftSelect.value;
    const upcoming = shifts.filter(shift => Date.parse(shift.starts_at) > Date.now());
    shiftSelect.replaceChildren(...upcoming.map(shift => new Option(shiftLabel(shift), shift.id)));
    if (upcoming.some(shift => shift.id === selected)) shiftSelect.value = selected;
    offerForm.hidden = upcoming.length === 0;
    const outgoing = status.outgoing_coverage ?? [];
    if (!Array.isArray(outgoing)) throw new Error('We could not load your coverage updates. Refresh and try again.');
    if (pendingOffer && outgoing.some(offer => offer.id === pendingOffer.id &&
        !['Offered', 'Accepted'].includes(offer.status))) pendingOffer = null;
    const outcome = {
      Offered: 'Waiting for teammate response · You are still scheduled.',
      Accepted: 'Teammate accepted · Waiting for owner approval. You are still scheduled.',
      Declined: 'Teammate declined · You are still scheduled.',
      Denied: 'Owner denied this change · You are still scheduled.',
      Approved: 'Owner approved · Your teammate is now scheduled.',
      Cancelled: 'Offer closed · Check your current schedule.',
    };
    const sent = fillList('#clock-outgoing-coverage', [], 'No shift offers sent.');
    if (outgoing.length) sent.replaceChildren();
    for (const offer of outgoing) {
      const row = document.createElement('li');
      row.dataset.coverageRequestId = offer.id;
      row.textContent = offer.offered_to + ' · ' + shiftLabel(offer) + ' · ' +
        (offer.expired === true ? 'Offer expired · The shift has started. Your assignment has not changed.' :
          offer.withdrawn === true ? 'Offer withdrawn · Check your current schedule.' :
          outcome[offer.status] ?? 'Check your current schedule.');
      if (offer.can_withdraw === true && offer.expired !== true && uuid.test(offer.id)) {
        const controls = document.createElement('div');
        controls.className = 'coverage-withdraw-actions';
        const start = document.createElement('button');
        start.type = 'button'; start.className = 'btn'; start.textContent = 'Withdraw offer';
        start.addEventListener('click', () => {
          const explanation = document.createElement('p');
          explanation.textContent = 'Withdraw this offer? Your shift stays assigned to you unless the owner changes it.';
          const confirm = document.createElement('button');
          confirm.type = 'button'; confirm.className = 'btn'; confirm.textContent = 'Confirm withdrawal';
          const cancel = document.createElement('button');
          cancel.type = 'button'; cancel.className = 'btn'; cancel.textContent = 'Keep offer';
          cancel.addEventListener('click', () => { controls.replaceChildren(start); start.focus(); });
          confirm.addEventListener('click', async () => {
            const submittingToken = token;
            confirm.disabled = cancel.disabled = true;
            try {
              await call('coverage/' + offer.id + '/withdraw', {withdraw: true});
              if (token !== submittingToken) return;
              if (pendingOffer?.id === offer.id) pendingOffer = null;
              await refreshStatus();
              if (token === submittingToken) message.textContent = 'Offer withdrawn. Check My schedule for your current assignment.';
            } catch (error) {
              if (error.status === 409 && token === submittingToken) {
                try { await refreshStatus(); } catch {}
              }
              if (token === submittingToken) message.textContent = error.message;
            } finally {
              confirm.disabled = cancel.disabled = false;
            }
          });
          controls.replaceChildren(explanation, confirm, cancel);
          // Enter on the first action must not also confirm a withdrawal.
          cancel.focus();
        });
        controls.append(start); row.append(controls);
      }
      sent.append(row);
    }
    const offers = status.coverage ?? [];
    const list = fillList('#clock-coverage', [], 'No coverage offers.');
    if (offers.length) list.replaceChildren();
    for (const offer of offers) {
      const row = document.createElement('li');
      row.dataset.coverageRequestId = offer.id;
      row.textContent = offer.offered_by + ' · ' + shiftLabel(offer);
      if (offer.status === 'Accepted') row.append(' · Waiting for owner approval');
      else {
        const form = document.createElement('form');
        for (const accept of [true, false]) {
          const button = document.createElement('button');
          button.type = 'button';
          button.className = 'btn';
          button.textContent = accept ? 'Accept' : 'Decline';
          button.addEventListener('click', async () => {
            const submittingToken = token;
            for (const control of form.elements) control.disabled = true;
            try {
              const result = await call('coverage/' + offer.id + '/response', {accept});
              if (token !== submittingToken) return;
              await refreshStatus();
              if (token === submittingToken) message.textContent = 'Coverage offer ' + result.status.toLowerCase() + '.';
            } catch (error) {
              if (token === submittingToken) message.textContent = error.message;
            } finally {
              for (const control of form.elements) control.disabled = false;
            }
          });
          form.append(button);
        }
        row.append(form);
      }
      list.append(row);
    }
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
    const demoButton = demoForm?.querySelector('button');
    pinButton.disabled = true;
    nfcButton.disabled = true;
    if (demoButton) demoButton.disabled = true;
    try {
      token = (await call(path, body)).token;
      const status = await refreshStatus();
      pinForm.hidden = true;
      nfcSection.hidden = true;
      setupDetails.hidden = true;
      setupDetails.open = false;
      setupForm.reset();
      if (demoForm) demoForm.hidden = true;
      session.hidden = false;
      (showPunchRecovery(status) ? recoveryContinue : action).focus();
    } catch (error) {
      if (token) await endSession();
      throw error;
    } finally {
      pinButton.disabled = false;
      nfcButton.disabled = false;
      if (demoButton) demoButton.disabled = false;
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

  nfcButton.addEventListener('click', async () => {
    if (nfcButton.disabled || token) return;
    nfcButton.disabled = true;
    nfcStatus.textContent = 'Hold your card or keyfob on the reader…';
    try {
      const deadline = Date.now() + 15000;
      let credential;
      while (Date.now() < deadline && !token) {
        let response;
        try {
          const localKiosk = location.hostname === '127.0.0.1' && location.pathname === '/clock';
          response = await fetch(localKiosk ? '/scan' : 'http://127.0.0.1:8765/scan', {
            cache: 'no-store', signal: AbortSignal.timeout(2500),
          });
        } catch {
          throw new Error('NFC reader unavailable on this Mac. Use your PIN or ask Trunks support.');
        }
        if (!response.ok) throw new Error('NFC reader unavailable. Use your PIN or ask Trunks support.');
        const scan = await response.json();
        if (scan.status === 'card' && /^ACR122U-(?:[0-9A-F]{2}){4,10}$/.test(scan.credential)) {
          credential = scan.credential;
          break;
        }
        await new Promise(resolve => setTimeout(resolve, 350));
      }
      if (!credential) throw new Error('No card detected. Tap again or use your PIN.');
      if (token) return;
      await signIn('nfc-sign-in', {credential});
      message.textContent = 'Badge recognized.';
    } catch (error) {
      nfcStatus.textContent = error.message || 'Scan failed. Use your PIN.';
    } finally {
      nfcButton.disabled = false;
    }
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
      action.focus();
    } catch (error) {
      message.textContent = error.message;
    } finally {
      recoveryContinue.disabled = false;
    }
  });

  demoForm?.addEventListener('submit', event => {
    event.preventDefault();
    submit(demoForm, async () => {
      const body = Object.fromEntries(new FormData(demoForm));
      demoForm.reset();
      await signIn('demo-sign-in', body);
      message.textContent = 'Badge recognized.';
    });
  });

  offerForm.addEventListener('submit', event => {
    event.preventDefault();
    submit(offerForm, async () => {
      const submittingToken = token;
      const details = Object.fromEntries(new FormData(offerForm));
      const key = JSON.stringify(details);
      if (pendingOffer?.key !== key) pendingOffer = {key, id: crypto.randomUUID()};
      const submittingId = pendingOffer.id;
      try {
        await call('coverage', {...details, request_id: submittingId});
        if (token !== submittingToken) return;
        pendingOffer = null;
        offerForm.reset();
        await refreshStatus();
        if (token === submittingToken) message.textContent = 'Coverage offered.';
      } catch (error) {
        if (token !== submittingToken) return;
        if (error.code === 'coverage_offer_closed' && pendingOffer?.id === submittingId) pendingOffer = null;
        if (error.status === 409) {
          try { await refreshStatus(); } catch {}
        }
        if (token === submittingToken) message.textContent = error.message;
      }
    });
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
    action.focus();
  });

  punchForm.addEventListener('submit', event => {
    event.preventDefault();
    submit(punchForm, async () => {
      const target = earningReport?.id ?? openTimecard;
      const punch = pendingPunch ?? {
        kind: earningReport ? 'earnings report' : (openTimecard ? 'clock-out' : 'clock-in'),
        path: target ? 'clock-out/' + target : 'clock-in',
        target: target ?? null,
        details: Object.fromEntries(new FormData(punchForm)),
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
        if (!token || error.status === 400 || error.status === 404) {
          if (token) clearPunchRecovery();
          setPendingPunch(null);
          throw error;
        }
        setPendingPunch(punch);
        throw new Error(actionName + ' unconfirmed. Retry to check the same submission. ' +
          'If the connection stays down, tell your manager and use the paper log.');
      } finally {
        signOutButton.disabled = false;
      }
    }).then(() => {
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
