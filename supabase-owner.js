(() => {
  const login = document.querySelector('#owner-login');
  const dashboard = document.querySelector('#owner-dashboard');
  const message = document.querySelector('#owner-message');
  const supportMessage = document.querySelector('#owner-support-message');
  const supportDetails = document.querySelector('#owner-support-details');
  const lastClockIn = document.querySelector('#owner-last-clock-in');
  const lastClockOut = document.querySelector('#owner-last-clock-out');
  const lastArchive = document.querySelector('#owner-last-archive');
  const addEmployee = document.querySelector('#owner-add-employee');
  const resetPin = document.querySelector('#owner-reset-pin');
  const accessMessage = document.querySelector('#owner-access-message');
  const accessRefresh = document.querySelector('#owner-access-refresh');
  const issueSetup = document.querySelector('#owner-issue-setup');
  const setupResult = document.querySelector('#owner-setup-result');
  const setupCode = document.querySelector('#owner-setup-code');
  const setupInstructions = document.querySelector('#owner-setup-instructions');
  const copySetup = document.querySelector('#owner-copy-setup');
  const schedule = document.querySelector('#owner-schedule');
  const changeShift = document.querySelector('#owner-change-shift');
  const cancelShift = document.querySelector('#owner-cancel-shift');
  let modifyingShift;
  const timecardFilter = document.querySelector('#owner-timecard-filter');
  const report = document.querySelector('#owner-report');
  const reportStatus = document.querySelector('#owner-report-status');
  const weeklyArchive = document.querySelector('#owner-archive');
  const archiveStatus = document.querySelector('#owner-archive-status');
  const archiveWeeks = document.querySelector('#owner-archive-weeks');
  const reportActions = document.querySelector('#owner-report-actions');
  const printButton = document.querySelector('#owner-print');
  const exportButton = document.querySelector('#owner-export');
  const lastWeek = document.querySelector('#owner-last-week');
  const reportTable = document.querySelector('#owner-timecards-table');
  const reportScroll = document.querySelector('#owner-report-scroll');
  const reportBody = document.querySelector('#owner-timecards');
  const reportSummary = document.querySelector('#owner-report-summary');
  const reportEmpty = document.querySelector('#owner-timecards-empty');
  const printPages = document.querySelector('#owner-print-pages');
  const correction = document.querySelector('#owner-correction');
  let editingCard;
  const pacific = new Intl.DateTimeFormat('en-US', {
    month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit',
    timeZone: 'America/Los_Angeles', timeZoneName: 'short',
  });
  const pacificInput = new Intl.DateTimeFormat('en-US', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    timeZone: 'America/Los_Angeles', hourCycle: 'h23',
  });
  const reportDate = new Intl.DateTimeFormat('en-US', {dateStyle: 'medium', timeZone: 'UTC'});
  const dollars = new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD'});
  let token;
  let pendingShift;
  let reportSnapshot;
  let reportRevision = 0;
  let archiveRevision = 0;
  let supportRevision = 0;
  let ownerIdentity;
  let expiredDraft;
  let draftExpiryTimer;
  let currentSchedules = [];
  const recoveredWork = document.querySelector('#owner-recovered-work');
  const recoveredFields = document.querySelector('#owner-recovered-fields');
  const recoveredMessage = document.querySelector('#owner-recovered-message');
  const draftFields = {
    employee: ['full_name', 'employee_code', 'role'],
    schedule: ['employee_id', 'role', 'starts_at', 'ends_at'],
    filters: ['from', 'through', 'employee_id', 'role', 'status'],
    correction: ['corrected_in', 'corrected_out', 'reason'],
    change: ['starts_at', 'ends_at'],
  };

  function clearExpiredDraft() {
    expiredDraft = null;
    clearTimeout(draftExpiryTimer);
  }

  function draftForThisOwner() {
    if (!expiredDraft || expiredDraft.expires <= Date.now() || expiredDraft.owner !== ownerIdentity) {
      clearExpiredDraft();
      return null;
    }
    return expiredDraft;
  }

  function readDraftFields(form, names) {
    return Object.fromEntries(names.map(name => [name, form.elements[name].value]));
  }

  function putDraftFields(form, fields) {
    for (const [name, value] of Object.entries(fields)) form.elements[name].value = value;
  }

  function rememberExpiredWork() {
    if (!ownerIdentity) return;
    const employee = readDraftFields(addEmployee, draftFields.employee);
    const assignment = readDraftFields(schedule, draftFields.schedule);
    const hasEmployee = Object.values(employee).some(Boolean);
    const hasSchedule = ['role', 'starts_at', 'ends_at'].some(key => assignment[key]);
    if (!hasEmployee && !hasSchedule && !editingCard && !modifyingShift) return;
    clearExpiredDraft();
    // Deliberately excludes PINs, tokens, setup codes and earnings. Memory only:
    // reload/closing the window discards it; a different owner cannot restore it.
    expiredDraft = {
      owner: ownerIdentity, expires: Date.now() + 15 * 60_000,
      employee: hasEmployee ? employee : null, schedule: hasSchedule ? assignment : null,
      filters: readDraftFields(timecardFilter, draftFields.filters),
      correction: editingCard ? {id: editingCard.id, employee: editingCard.full_name, beforeIn: editingCard.clock_in_at,
        beforeOut: editingCard.clock_out_at, fields: readDraftFields(correction, draftFields.correction)} : null,
      change: modifyingShift ? {id: modifyingShift.id, employee: modifyingShift.full_name, version: modifyingShift.version,
        fields: readDraftFields(changeShift, draftFields.change)} : null,
    };
    draftExpiryTimer = setTimeout(clearExpiredDraft, 15 * 60_000);
  }

  function restoreExpiredWork() {
    const draft = draftForThisOwner();
    if (!draft) return;
    const notes = [];
    if (draft.employee) putDraftFields(addEmployee, draft.employee);
    if (draft.schedule) putDraftFields(schedule, draft.schedule);
    if (draft.correction) {
      const card = reportSnapshot?.timecards.find(row => row.id === draft.correction.id);
      if (card && card.clock_in_at === draft.correction.beforeIn && card.clock_out_at === draft.correction.beforeOut) {
        openCorrection(card);
        putDraftFields(correction, draft.correction.fields);
      } else notes.push('The timecard changed or is outside this report. Its correction draft is in the recovery copy below; review the current record before entering it again.');
    }
    if (draft.change) {
      const shift = currentSchedules.find(row => row.id === draft.change.id);
      if (shift?.version === draft.change.version) {
        openShiftEditor(shift);
        putDraftFields(changeShift, draft.change.fields);
      } else notes.push('The assigned shift changed. Its edit draft is in the recovery copy below; review the current schedule before entering it again.');
    }
    recoveredFields.replaceChildren();
    for (const [label, entry] of [['Timecard employee', draft.correction], ['Assigned shift employee', draft.change]]) {
      if (!entry) continue;
      const item = document.createElement('li');
      item.textContent = label + ': ' + entry.employee;
      recoveredFields.append(item);
    }
    const labels = {full_name: 'Employee name', employee_code: 'Employee ID', employee_id: 'Employee selection',
      role: 'Role', starts_at: 'Shift starts (Pacific)', ends_at: 'Shift ends (Pacific)',
      corrected_in: 'Correction start (Pacific)', corrected_out: 'Correction end (Pacific)', reason: 'Correction reason'};
    const literalTime = new Intl.DateTimeFormat('en-US', {dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC'});
    for (const fields of [draft.employee, draft.schedule, draft.correction?.fields, draft.change?.fields]) {
      if (!fields) continue;
      for (const [name, value] of Object.entries(fields)) {
        if (!value || name === 'employee_id') continue;
        const item = document.createElement('li');
        const wallTime = name.endsWith('_at') || name.startsWith('corrected_');
        const display = wallTime && Number.isFinite(Date.parse(value + 'Z')) ? literalTime.format(new Date(value + 'Z')) : value;
        item.textContent = labels[name] + ': ' + display;
        recoveredFields.append(item);
      }
    }
    recoveredMessage.textContent = 'Your unsaved work was recovered in this window. Review it before saving. Nothing was submitted automatically. PINs and setup codes were cleared. ' + notes.join(' ');
    recoveredWork.hidden = false;
    clearExpiredDraft();
  }
  document.querySelector('#owner-dismiss-recovery').addEventListener('click', () => {
    recoveredWork.hidden = true;
    recoveredFields.replaceChildren();
    recoveredMessage.textContent = '';
  });

  function pacificFormTime(value) {
    const parts = Object.fromEntries(pacificInput.formatToParts(new Date(value))
      .filter(part => part.type !== 'literal').map(part => [part.type, part.value]));
    return parts.year + '-' + parts.month + '-' + parts.day + 'T' + parts.hour + ':' + parts.minute;
  }

  function money(value) {
    return value === null || value === undefined || value === '' ? '—' :
      dollars.format(Number(value));
  }

  function duration(seconds) {
    if (seconds === null || seconds === undefined) return '—';
    const wholeSeconds = Math.max(0, Math.floor(Number(seconds)));
    const minutes = Math.floor(wholeSeconds / 60);
    const remainder = wholeSeconds % 60;
    return Math.floor(minutes / 60) + 'h ' + String(minutes % 60).padStart(2, '0') + 'm' +
      (remainder ? ' ' + String(remainder).padStart(2, '0') + 's' : '');
  }

  function confirmsAction(path, body, result) {
    const recordId = value => typeof value === 'string' && /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(value);
    if (Object.hasOwn(result, 'error')) return false;
    if (path === 'sign-in') return typeof result.token === 'string' && /^own_[A-Za-z0-9_-]{43}$/.test(result.token);
    if (path === 'sign-out') return result.signed_out === true;
    if (path === 'employees') return recordId(result.employee_id);
    if (/^employees\/[^/]+\/pin$/.test(path)) return result.updated === true;
    if (/^employees\/[^/]+\/deactivate$/.test(path)) return result.deactivated === true;
    if (/^employees\/[^/]+\/setup-code$/.test(path)) {
      return typeof result.setup_code === 'string' && /^(?:[A-HJ-NP-Z2-9]{4}-){3}[A-HJ-NP-Z2-9]{4}$/.test(result.setup_code);
    }
    if (path === 'schedules') return recordId(result.shift_id) && result.shift_id === body.shift_id;
    if (/^schedules\/[^/]+\/change$/.test(path)) return Number.isInteger(result.version) && result.version > body.version;
    if (/^timecards\/[^/]+\/correction$/.test(path)) return recordId(result.timecard_id) && result.timecard_id === path.split('/')[1];
    if (/^coverage\/[^/]+\/decision$/.test(path)) return result.status === (body.approve ? 'Approved' : 'Denied');
    if (path === 'updates/clear') return Number.isInteger(result.dismissed) && result.dismissed >= 0;
    if (/^weekly-exports\/[^/]+\/retry$/.test(path)) return result.export?.from === path.split('/')[1] &&
      ['completed', 'pending', 'failed'].includes(result.export.status) && (result.export.status !== 'completed' ||
        (typeof result.export.sha256 === 'string' && /^[\da-f]{64}$/.test(result.export.sha256) &&
          Number.isInteger(result.export.row_count) && result.export.row_count >= 0));
    return true;
  }

  function confirmsRead(path, result) {
    const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
    const text = value => typeof value === 'string' && value.trim().length > 0;
    const id = value => typeof value === 'string' && /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(value);
    const date = value => typeof value === 'string' && Number.isFinite(Date.parse(value));
    const role = value => ['Bartender', 'Barback', 'Security', 'Manager'].includes(value);
    if (path === 'overview') {
      const worker = value => record(value) && id(value.id) && text(value.full_name) && text(value.employee_code) &&
        role(value.role) && typeof value.active === 'boolean' && /^[\da-f]{64}$/.test(value.access_version ?? '');
      const rows = (key, check) => Array.isArray(result[key]) && result[key].every(value => record(value) && check(value));
      return rows('employees', worker) && rows('report_employees', worker) &&
        rows('updates', value => text(value.title) && text(value.message)) &&
        rows('schedules', value => id(value.id) && Number.isInteger(value.version) && value.version > 0 &&
          text(value.full_name) && role(value.role) && date(value.starts_at) && date(value.ends_at)) &&
        rows('coverage', value => id(value.id) && ['Offered', 'Accepted'].includes(value.status) &&
          (!Object.hasOwn(value, 'expired') || typeof value.expired === 'boolean') &&
          (!Object.hasOwn(value, 'role') || role(value.role)) &&
          ['offered_by_code', 'offered_to_code'].every(key => !Object.hasOwn(value, key) ||
            typeof value[key] === 'string' && /^TB-[0-9]{4,12}$/.test(value[key])) &&
          text(value.offered_by) && text(value.offered_to) && date(value.starts_at) && date(value.ends_at)) &&
        rows('audit', value => text(value.actor_type) && text(value.action) && date(value.created_at));
    }
    if (path.startsWith('timecards?')) return Array.isArray(result.timecards) &&
      typeof result.from === 'string' && typeof result.through === 'string' &&
      Number.isFinite(Date.parse(result.from)) && Number.isFinite(Date.parse(result.through));
    if (path === 'support-status') return typeof result.weekly_csv === 'object' && result.weekly_csv !== null &&
      Number.isFinite(Date.parse(result.checked_at));
    if (path === 'weekly-exports') return Array.isArray(result.exports);
    if (path === 'weekly-csv') return Array.isArray(result.archives);
    if (path.startsWith('weekly-csv/')) return typeof result.csv === 'string' && typeof result.filename === 'string';
    return true;
  }

  async function call(path, body, method = body ? 'POST' : 'GET') {
    const requestToken = token;
    const headers = {};
    if (requestToken) headers.Authorization = 'Bearer ' + requestToken;
    if (body) headers['Content-Type'] = 'application/json';
    let response;
    try {
      response = await fetch('/api/staff/owner/' + path, {
        method, headers, body: body && JSON.stringify(body),
        signal: AbortSignal.timeout(12000),
      });
    } catch {
      throw new Error(body
        ? 'No confirmation came back. Check the connection before trying again.'
        : 'Could not reach the staff server. Check the connection and try again.');
    }
    if (response.status === 401 && requestToken && requestToken === token) {
      rememberExpiredWork();
      signOut({preserveDraft: true});
      throw Object.assign(new Error(expiredDraft
        ? 'Your owner session ended. Sign in again in this window to recover unsaved work. PINs and setup codes were cleared.'
        : 'Your owner session ended. Sign in again to continue.'), {status: 401});
    }
    let result;
    try {
      result = await response.json();
      if (!result || typeof result !== 'object' || Array.isArray(result)) throw new Error();
    } catch {
      throw new Error('The server response could not confirm the result. Refresh overview to check saved records before trying again.');
    }
    if (!response.ok) {
      const reference = response.headers.get('X-Request-ID');
      const suffix = response.status >= 500 && reference ? ' Support reference ' + reference : '';
      throw Object.assign(new Error((result.error || 'Try again shortly.') + suffix), {status: response.status});
    }
    if (body ? !confirmsAction(path, body, result) : !confirmsRead(path, result)) {
      throw new Error('The server response could not confirm the result. Refresh overview to check saved records before trying again.');
    }
    return result;
  }

  function clearSupportStatus() {
    supportDetails.hidden = true;
    for (const entry of [supportMessage, lastClockIn, lastClockOut, lastArchive]) entry.textContent = '';
  }

  async function refreshSupportStatus() {
    const session = token;
    const revision = ++supportRevision;
    clearSupportStatus();
    supportMessage.textContent = 'Checking staff database and weekly archive…';
    try {
      const status = await call('support-status');
      if (session !== token || revision !== supportRevision) return;
      const when = value => value ? pacific.format(new Date(value)) : 'No confirmed punch yet.';
      lastClockIn.textContent = when(status.last_clock_in);
      lastClockOut.textContent = when(status.last_clock_out);
      const archive = status.weekly_csv;
      const archiveNotes = {
        not_configured: 'Automatic archive has not been set up.',
        empty: 'No weekly CSVs have been saved yet.',
        unavailable: 'The weekly archive could not be read.',
      };
      lastArchive.textContent = archive.state === 'ready'
        ? reportDate.format(new Date(archive.from)) + ' to ' + reportDate.format(new Date(archive.through)) +
          ' · Saved ' + pacific.format(new Date(archive.saved_at))
        : archiveNotes[archive.state];
      supportDetails.hidden = false;
      supportMessage.textContent = 'Staff database checked ' + pacific.format(new Date(status.checked_at)) + '.';
    } catch (error) {
      if (session === token && revision === supportRevision) supportMessage.textContent = error.message;
    }
  }

  function signOut({preserveDraft = false} = {}) {
    if (!preserveDraft) clearExpiredDraft();
    ownerIdentity = null;
    currentSchedules = [];
    recoveredWork.hidden = true;
    recoveredFields.replaceChildren();
    recoveredMessage.textContent = '';
    token = null;
    supportRevision++;
    clearSupportStatus();
    dashboard.hidden = true;
    login.hidden = false;
    login.reset();
    addEmployee.reset();
    resetPin.reset();
    accessMessage.textContent = '';
    accessRefresh.hidden = true;
    clearSetupCode();
    resetPin.elements.employee_id.replaceChildren();
    schedule.reset();
    changeShift.reset();
    changeShift.hidden = true;
    modifyingShift = null;
    timecardFilter.reset();
    closeCorrection();
    schedule.elements.employee_id.replaceChildren();
    pendingShift = null;
    reportRevision++;
    clearReport();
    reportStatus.textContent = '';
    if (weeklyArchive) {
      archiveRevision++;
      weeklyArchive.open = false;
      archiveWeeks.replaceChildren();
      archiveStatus.textContent = '';
    }
    timecardFilter.elements.employee_id.replaceChildren(new Option('All employees', ''));
    for (const id of ['#owner-employees', '#owner-updates', '#owner-audit', '#owner-coverage', '#owner-assigned-shifts']) {
      document.querySelector(id).replaceChildren();
    }
  }

  function clearSetupCode() {
    setupResult.hidden = true;
    setupCode.textContent = setupInstructions.textContent = '';
  }

  async function endSession({preserveDraft = false} = {}) {
    const revoke = token ? call('sign-out', {}) : null;
    signOut({preserveDraft});
    if (revoke) await revoke;
  }

  function fillList(selector, entries, empty) {
    const list = document.querySelector(selector);
    list.replaceChildren();
    for (const value of entries.length ? entries : [empty]) {
      const row = document.createElement('li');
      row.textContent = value;
      list.append(row);
    }
  }

  async function run(button, task, feedback = message) {
    button.disabled = true;
    message.textContent = '';
    feedback.textContent = '';
    try {
      await task();
    } catch (error) {
      feedback.textContent = error.message || 'Try again shortly.';
      if (feedback === accessMessage && error.status === 409) accessRefresh.hidden = false;
    } finally {
      button.disabled = false;
    }
  }

  async function refresh() {
    const requestToken = token;
    const status = await call('overview');
    if (!token || requestToken !== token) return;
    ownerIdentity = status.owner?.id && status.owner?.organization_id
      ? status.owner.id + ':' + status.owner.organization_id : null;
    currentSchedules = status.schedules ?? [];
    fillList('#owner-employees', status.employees.map(
      worker => worker.full_name + ' · ' + worker.role + ' · ' + worker.employee_code
    ), 'No active employees.');
    const previousAccessEmployee = resetPin.elements.employee_id.value;
    resetPin.elements.employee_id.replaceChildren(
      new Option('Choose an employee', ''),
      ...status.employees.map(worker => {
        const option = new Option(worker.full_name + ' · ' + worker.employee_code, worker.id);
        option.dataset.accessVersion = worker.access_version ?? '';
        return option;
      }),
    );
    if (status.employees.some(worker => worker.id === previousAccessEmployee)) {
      resetPin.elements.employee_id.value = previousAccessEmployee;
    }
    resetPin.hidden = status.employees.length === 0;
    const employeeFilter = timecardFilter.elements.employee_id;
    const selectedEmployee = employeeFilter.value;
    const reportEmployees = status.report_employees ?? status.employees;
    employeeFilter.replaceChildren(new Option('All employees', ''), ...reportEmployees.map(
      worker => new Option(worker.full_name + ' · ' + worker.employee_code +
        (worker.active === false ? ' · Inactive' : ''), worker.id)
    ));
    if (reportEmployees.some(worker => worker.id === selectedEmployee)) employeeFilter.value = selectedEmployee;
    const previous = schedule.elements.employee_id.value;
    schedule.elements.employee_id.replaceChildren(
      ...Array.from(resetPin.elements.employee_id.options, option => option.cloneNode(true)),
    );
    if (status.employees.some(worker => worker.id === previous)) schedule.elements.employee_id.value = previous;
    schedule.hidden = status.employees.length === 0;
    const shifts = document.querySelector('#owner-assigned-shifts');
    shifts.replaceChildren();
    if (!status.schedules?.length) shifts.textContent = 'No upcoming assigned shifts.';
    for (const shift of status.schedules ?? []) {
      const row = document.createElement('p');
      row.textContent = shift.full_name + ' · ' + shift.role + ' · ' +
        pacific.format(new Date(shift.starts_at)) + ' to ' + pacific.format(new Date(shift.ends_at)) + ' ';
      const button = document.createElement('button');
      button.className = 'btn';
      button.textContent = 'Edit or cancel';
      button.addEventListener('click', () => {
        openShiftEditor(shift);
      });
      row.append(button);
      shifts.append(row);
    }
    fillList('#owner-updates', status.updates.map(
      update => update.title + ' · ' + update.message
    ), 'No recent updates.');
    document.querySelector('#owner-clear').hidden = !status.updates.length;
    fillList('#owner-audit', (status.audit ?? []).map(event =>
      pacific.format(new Date(event.created_at)) + ' · ' +
      event.actor_type + ' · ' + event.action.replaceAll('_', ' ')
    ), 'No audit events.');
    const requests = document.querySelector('#owner-coverage');
    requests.replaceChildren();
    if (!status.coverage?.length) requests.textContent = 'No pending coverage requests.';
    for (const request of status.coverage ?? []) {
      const row = document.createElement('section');
      const title = document.createElement('p');
      title.textContent = request.offered_by + (request.offered_by_code ? ' · ' + request.offered_by_code : '') +
        ' offered a shift to ' + request.offered_to + (request.offered_to_code ? ' · ' + request.offered_to_code : '') +
        ' · ' + (request.expired === true ? 'Expired' : request.status);
      row.append(title);
      const timing = document.createElement('p');
      timing.textContent = 'Shift: ' + (request.role ? request.role + ' · ' : '') +
        pacific.format(new Date(request.starts_at)) + ' to ' + pacific.format(new Date(request.ends_at));
      row.append(timing);
      if (request.expired === true) {
        const explanation = document.createElement('p');
        explanation.textContent = 'This shift has started. Coverage can no longer be approved; the original employee remains assigned.';
        row.append(explanation);
      }
      for (const approve of [true, false]) {
        if (approve && request.expired === true) continue;
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn';
        button.textContent = request.expired === true ? 'Close expired offer' : approve ? 'Approve' : 'Deny';
        button.addEventListener('click', () => run(button, async () => {
          const result = await call('coverage/' + request.id + '/decision', {approve});
          await refresh();
          message.textContent = request.expired === true ? 'Expired coverage offer closed.' : 'Coverage ' + result.status.toLowerCase() + '.';
        }));
        row.append(button);
      }
      requests.append(row);
    }
  }

  function clearReport() {
    reportSnapshot = null;
    reportActions.hidden = reportTable.hidden = reportScroll.hidden = reportSummary.hidden = reportEmpty.hidden = true;
    report.classList.remove('owner-report-ready');
    reportBody.replaceChildren();
    printPages.replaceChildren();
    report.querySelector('.owner-ledger-meta').textContent = '';
    for (const total of reportSummary.querySelectorAll('strong')) total.textContent = '—';
  }

  async function loadTimecards(period) {
    const revision = ++reportRevision;
    const requestToken = token;
    closeCorrection();
    clearReport();
    reportStatus.textContent = 'Loading timecards…';
    const filters = new URLSearchParams({include_csv: '1'});
    for (const [name, value] of new FormData(timecardFilter)) {
      if (value) filters.set(name, value);
    }
    const filterLabels = ['employee_id', 'role', 'status'].flatMap(name => {
      const select = timecardFilter.elements[name];
      return select.value ? [select.selectedOptions[0]?.textContent] : [];
    }).filter(Boolean);
    if (period) filters.set('period', period);
    let snapshot;
    try {
      snapshot = await call('timecards?' + filters.toString());
    } catch (error) {
      if (revision !== reportRevision || requestToken !== token) return;
      reportStatus.textContent = error.message;
      throw error;
    }
    if (revision !== reportRevision || requestToken !== token || !token) return;
    const {timecards} = snapshot;
    timecardFilter.elements.from.value = snapshot.from;
    timecardFilter.elements.through.value = snapshot.through;
    const from = reportDate.format(new Date(snapshot.from));
    const through = reportDate.format(new Date(snapshot.through));
    const range = from === through ? from : from + ' to ' + through;
    const scope = [range, ...filterLabels].join(' · ');
    reportStatus.textContent = scope + ' · ' + timecards.length + (timecards.length === 1 ? ' timecard' : ' timecards');
    reportEmpty.hidden = timecards.length > 0;
    if (!timecards.length) return;
    reportSnapshot = snapshot;
    report.classList.add('owner-report-ready');
    report.querySelector('.owner-ledger-meta').textContent = scope + ' · Generated ' +
      pacific.format(new Date(snapshot.generated_at));
    reportActions.hidden = reportTable.hidden = reportScroll.hidden = reportSummary.hidden = false;
    const completed = timecards.filter(card => card.clock_out_at).length;
    const sum = key => timecards.reduce((total, card) => total + (Number(card[key]) || 0), 0);
    const moneySum = key => money(timecards.reduce(
      (cents, card) => cents + Math.round((Number(card[key]) || 0) * 100), 0,
    ) / 100);
    document.querySelector('#owner-summary-shifts').textContent = completed;
    document.querySelector('#owner-summary-open').textContent = timecards.length - completed;
    document.querySelector('#owner-summary-corrected').textContent = timecards.filter(card => card.corrected).length;
    document.querySelector('#owner-summary-hours').textContent = duration(sum('elapsed_seconds'));
    document.querySelector('#owner-summary-pos').textContent = moneySum('pos_tips');
    document.querySelector('#owner-summary-cash').textContent = moneySum('cash_tips');
    document.querySelector('#owner-summary-barback').textContent = moneySum('barback_earnings');
    for (const card of timecards) {
      const row = document.createElement('tr');
      const name = document.createElement('td');
      name.textContent = card.full_name;
      const code = document.createElement('small');
      code.textContent = card.employee_code;
      name.append(code);
      row.append(name);
      const values = [
        card.shift_role,
        pacific.format(new Date(card.clock_in_at)),
        card.clock_out_at ? pacific.format(new Date(card.clock_out_at)) : 'Working',
        duration(card.elapsed_seconds), money(card.pos_tips), money(card.cash_tips),
        money(card.barback_earnings), money(card.total_reported),
        card.corrected ? 'Corrected' : card.clock_out_at ? 'Complete' : 'Open',
      ];
      for (const value of values) {
        const cell = document.createElement('td');
        cell.textContent = value;
        row.append(cell);
      }
      const controls = document.createElement('td');
      controls.className = 'owner-edit';
      const edit = document.createElement('button');
      edit.type = 'button';
      edit.className = 'btn';
      edit.textContent = 'Correct';
      edit.setAttribute('aria-label', 'Correct timecard for ' + card.full_name);
      edit.addEventListener('click', () => {
        openCorrection(card);
      });
      controls.append(edit);
      row.append(controls);
      reportBody.append(row);
    }
  }

  function openShiftEditor(shift) {
    modifyingShift = shift;
    changeShift.reset();
    changeShift.elements.starts_at.value = pacificFormTime(shift.starts_at);
    changeShift.elements.ends_at.value = pacificFormTime(shift.ends_at);
    document.querySelector('#owner-change-title').textContent = 'Edit assigned shift for ' + shift.full_name;
    changeShift.hidden = false;
    changeShift.elements.starts_at.focus();
  }

  function openCorrection(card) {
    editingCard = card;
    correction.reset();
    correction.elements.corrected_in.value = pacificFormTime(card.clock_in_at);
    if (card.clock_out_at) correction.elements.corrected_out.value = pacificFormTime(card.clock_out_at);
    document.querySelector('#owner-correction-title').textContent = 'Correct timecard for ' + card.full_name;
    correction.hidden = false;
    correction.elements.corrected_in.focus();
  }

  function closeCorrection() {
    editingCard = null;
    correction.hidden = true;
    correction.reset();
  }

  document.querySelector('#owner-cancel-correction').addEventListener('click', closeCorrection);
  correction.addEventListener('submit', event => {
    event.preventDefault();
    if (!editingCard) return;
    const card = editingCard;
    run(correction.querySelector('button'), async () => {
      const fields = Object.fromEntries(new FormData(correction));
      // Preserve the saved offset and sub-minute precision of unchanged punches.
      for (const [field, original] of [
        ['corrected_in', card.clock_in_at], ['corrected_out', card.clock_out_at],
      ]) {
        if (original && fields[field] === pacificFormTime(original)) fields[field] = original;
      }
      await call('timecards/' + card.id + '/correction', {
        ...fields, original_in: card.clock_in_at, original_out: card.clock_out_at,
      });
      await loadTimecards();
      message.textContent = 'Timecard corrected. The original record remains in the audit history.';
    });
  });

  login.addEventListener('submit', event => {
    event.preventDefault();
    run(login.querySelector('button'), async () => {
      const credentials = Object.fromEntries(new FormData(login));
      login.querySelector('input[type="password"]').value = '';
      token = (await call('sign-in', credentials)).token;
      try {
        await refresh();
        await Promise.all([refreshWebsite(), refreshGroupInquiries()]);
        const draft = draftForThisOwner();
        if (draft) putDraftFields(timecardFilter, draft.filters);
        await loadTimecards();
      } catch (error) {
        try {
          await endSession({preserveDraft: true});
        } catch {
          // Keep the original sign-in error. The local session is already cleared.
        }
        throw error;
      }
      login.reset();
      login.hidden = true;
      dashboard.hidden = false;
      restoreExpiredWork();
      refreshSupportStatus();
    });
  });

  addEmployee.addEventListener('submit', event => {
    event.preventDefault();
    run(addEmployee.querySelector('button'), async () => {
      const added = await call('employees', Object.fromEntries(new FormData(addEmployee)));
      addEmployee.reset();
      clearSetupCode();
      await refresh();
      resetPin.elements.employee_id.value = added.employee_id;
      message.textContent = 'Employee added. Create a setup code to help them choose their PIN.';
      issueSetup.focus();
    });
  });

  resetPin.elements.employee_id.addEventListener('change', clearSetupCode);
  accessRefresh.addEventListener('click', () => run(accessRefresh, async () => {
    clearSetupCode();
    await refresh();
    accessRefresh.hidden = true;
    accessMessage.textContent = 'Employee access refreshed. Review the selected employee before trying again.';
    resetPin.elements.employee_id.focus();
  }, accessMessage));
  issueSetup.addEventListener('click', () => {
    const employee = resetPin.elements.employee_id.selectedOptions[0];
    if (!employee?.value) {
      accessMessage.textContent = 'Choose an employee first.';
      resetPin.elements.employee_id.focus();
      return;
    }
    const session = token;
    run(issueSetup, async () => {
      clearSetupCode();
      const issued = await call('employees/' + employee.value + '/setup-code', {
        access_version: employee.dataset.accessVersion,
      });
      await refresh();
      if (token !== session || resetPin.elements.employee_id.value !== employee.value) return;
      setupInstructions.textContent = 'Give this code privately to ' + employee.textContent +
        '. On Team Clock, they can select Set up your PIN.';
      setupCode.textContent = issued.setup_code;
      setupResult.hidden = false;
      accessRefresh.hidden = true;
      accessMessage.textContent = 'Setup code created. Give it to the employee privately.';
      copySetup.focus();
    }, accessMessage);
  });

  copySetup.addEventListener('click', () => run(copySetup, async () => {
    if (setupResult.hidden) return;
    try {
      await navigator.clipboard.writeText(setupCode.textContent);
      message.textContent = 'Setup code copied.';
    } catch {
      message.textContent = 'Select and copy the setup code shown below.';
    }
  }));

  resetPin.addEventListener('submit', event => {
    event.preventDefault();
    const employee = resetPin.elements.employee_id.selectedOptions[0];
    if (!employee?.value) {
      accessMessage.textContent = 'Choose an employee first.';
      return;
    }
    if (!window.confirm('Save a new PIN for ' + employee.textContent +
        '? This replaces their current PIN and ends their active Team Clock sessions. Timecards stay on file.')) {
      resetPin.elements.pin.value = '';
      accessMessage.textContent = 'PIN change cancelled. Their current PIN and sessions are unchanged.';
      return;
    }
    run(resetPin.querySelector('button[type="submit"]'), async () => {
      const {employee_id, pin} = Object.fromEntries(new FormData(resetPin));
      const accessVersion = resetPin.elements.employee_id.selectedOptions[0]?.dataset.accessVersion;
      resetPin.elements.pin.value = '';
      await call('employees/' + employee_id + '/pin', {pin, access_version: accessVersion});
      await refresh();
      clearSetupCode();
      accessRefresh.hidden = true;
      accessMessage.textContent = 'New PIN saved. Previous Team Clock sessions ended.';
    }, accessMessage);
  });

  const deactivate = document.querySelector('#owner-deactivate');
  deactivate.addEventListener('click', () => {
    const employee = resetPin.elements.employee_id.selectedOptions[0];
    if (!employee?.value) {
      message.textContent = 'Choose an employee to deactivate.';
      return;
    }
    if (!window.confirm('Deactivate ' + employee.textContent + '? Their sign-in will end and timecards will stay on file.')) return;
    run(deactivate, async () => {
      await call('employees/' + employee.value + '/deactivate', {});
      resetPin.reset();
      clearSetupCode();
      await refresh();
      message.textContent = 'Employee deactivated. Timecards remain on file.';
    });
  });

  schedule.addEventListener('submit', event => {
    event.preventDefault();
    run(schedule.querySelector('button'), async () => {
      const details = Object.fromEntries(new FormData(schedule));
      const key = JSON.stringify(details);
      if (pendingShift?.key !== key) pendingShift = {key, id: crypto.randomUUID()};
      await call('schedules', {...details, shift_id: pendingShift.id, timezone: 'America/Los_Angeles'});
      pendingShift = null;
      schedule.reset();
      await refresh();
      message.textContent = 'Shift assigned. The employee can see it in Team Clock.';
    });
  });

  async function saveShiftChange(cancel) {
    if (!modifyingShift) return;
    const shift = modifyingShift;
    const details = cancel ? {} : Object.fromEntries(new FormData(changeShift));
    if (!cancel) {
      // Keep the saved instant for an unchanged field, including the repeated hour in fall.
      for (const field of ['starts_at', 'ends_at']) {
        if (details[field] === pacificFormTime(shift[field])) details[field] = new Date(shift[field]).toISOString();
      }
    }
    await call('schedules/' + shift.id + '/change', {...details, version: shift.version, cancel});
    modifyingShift = null;
    changeShift.hidden = true;
    await refresh();
    message.textContent = cancel ? 'Shift cancelled. Employee notified.' : 'Shift updated. Employee notified.';
  }

  changeShift.addEventListener('submit', event => {
    event.preventDefault();
    run(changeShift.querySelector('button'), () => saveShiftChange(false));
  });
  cancelShift.addEventListener('click', () => {
    if (modifyingShift && window.confirm('Cancel this assigned shift and notify the employee?')) {
      run(cancelShift, () => saveShiftChange(true));
    }
  });

  timecardFilter.addEventListener('submit', event => {
    event.preventDefault();
    run(timecardFilter.querySelector('button'), () => loadTimecards());
  });

  lastWeek.addEventListener('click', () => run(lastWeek, () => loadTimecards('last-week')));
  timecardFilter.addEventListener('input', () => {
    reportRevision++;
    clearReport();
    reportStatus.textContent = 'Apply the updated filters to see the report.';
  });

  const pageTitle = document.title;

  function cloneForPrint(element) {
    const clone = element.cloneNode(true);
    clone.removeAttribute('id');
    clone.querySelectorAll('[id]').forEach(node => node.removeAttribute('id'));
    clone.querySelectorAll('.owner-edit').forEach(node => node.remove());
    return clone;
  }

  function makePrintPage(first) {
    const page = document.createElement('article');
    page.className = 'owner-print-page';
    if (first) {
      page.append(cloneForPrint(report.querySelector('.owner-ledger-header')), cloneForPrint(reportSummary));
    } else {
      const heading = document.createElement('p');
      heading.className = 'owner-ledger-continuation';
      heading.textContent = 'Trunks Bar · Team Shift Record';
      page.append(heading);
    }
    const table = document.createElement('table');
    table.append(cloneForPrint(reportTable.tHead));
    const body = table.createTBody();
    const footer = document.createElement('div');
    footer.className = 'owner-ledger-footer';
    const description = document.createElement('div');
    description.textContent = 'Trunks Bar · Team Shift Record · Generated ' +
      pacific.format(new Date(reportSnapshot.generated_at));
    const disclosure = document.createElement('small');
    disclosure.textContent = 'Employee-reported earnings · No automatic tip split or payment calculation';
    description.append(disclosure);
    const pageNumber = document.createElement('span');
    pageNumber.className = 'owner-ledger-page-number';
    footer.append(description, pageNumber);
    page.append(table, footer);
    printPages.append(page);
    return {page, table, body, footer, pageNumber};
  }

  function availableRowHeight({table, footer}) {
    // Leave room for browser rounding at the collapsed table borders.
    return Math.floor(footer.getBoundingClientRect().top - table.tHead.getBoundingClientRect().bottom - 8);
  }

  function preparePrintPages() {
    if (!reportSnapshot || printPages.firstElementChild) return;
    const first = makePrintPage(true);
    const continuation = makePrintPage(false);
    const review = cloneForPrint(report.querySelector('.owner-ledger-review'));
    const rows = Array.from(reportBody.rows, cloneForPrint);
    const measuringRows = document.createDocumentFragment();
    rows.forEach(row => measuringRows.append(row));
    first.body.append(measuringRows);
    continuation.table.after(review);
    const firstCapacity = availableRowHeight(first);
    const nextCapacity = availableRowHeight(continuation);
    const reviewHeight = Math.ceil(review.getBoundingClientRect().height +
      parseFloat(getComputedStyle(review).marginTop));
    const heights = rows.map(row => Math.ceil(row.getBoundingClientRect().height));
    first.body.replaceChildren();
    continuation.page.remove();

    const pages = [first];
    let current = first;
    let remaining = firstCapacity;
    for (const [index, row] of rows.entries()) {
      if (heights[index] > remaining && current.body.rows.length) {
        current = makePrintPage(false);
        pages.push(current);
        remaining = nextCapacity;
      }
      current.body.append(row);
      remaining -= heights[index];
    }
    if (reviewHeight > remaining) {
      current = makePrintPage(false);
      pages.push(current);
      current.table.remove();
      current.footer.before(review);
    } else {
      current.table.after(review);
    }
    pages.forEach((entry, index) => {
      entry.pageNumber.textContent = 'Page ' + (index + 1) + ' of ' + pages.length;
    });
  }

  printButton.addEventListener('click', () => {
    if (!reportSnapshot) return;
    preparePrintPages();
    document.title = reportSnapshot.filename;
    window.print();
  });
  window.addEventListener('beforeprint', () => {
    if (!reportSnapshot) return;
    preparePrintPages();
    document.title = reportSnapshot.filename;
  });
  window.addEventListener('afterprint', () => {
    document.title = pageTitle;
    printPages.replaceChildren();
  });

  exportButton.addEventListener('click', () => {
    if (!reportSnapshot?.csv) return;
    exportButton.disabled = true;
    downloadCsv(reportSnapshot.csv, reportSnapshot.filename + '.csv');
    setTimeout(() => { exportButton.disabled = false; }, 1000);
  });

  function downloadCsv(csv, filename) {
    const url = URL.createObjectURL(new Blob([csv], {type: 'text/csv;charset=utf-8'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function refreshArchives() {
    const revision = ++archiveRevision;
    if (!weeklyArchive.open || !token) return;
    const session = token;
    archiveWeeks.replaceChildren();
    archiveStatus.textContent = 'Loading saved weeks…';
    try {
      // Read status first: a corrupt saved file must still have a visible
      // recovery message even when its download cannot be verified.
      const {exports: jobs} = await call('weekly-exports');
      let archives = [];
      try {
        ({archives} = await call('weekly-csv'));
      } catch (error) {
        if (!jobs.length) throw error;
      }
      if (session !== token || revision !== archiveRevision || !weeklyArchive.open) return;
      const weeks = new Map(archives.map(week => [week.from, {...week, status: 'completed'}]));
      for (const job of jobs) weeks.set(job.from, job);
      archiveStatus.textContent = weeks.size ? '' : 'No weekly exports yet. The first archive is prepared after a completed week.';
      for (const week of [...weeks.values()].sort((a, b) => b.from.localeCompare(a.from))) {
        const period = reportDate.format(new Date(week.from)) + ' to ' + reportDate.format(new Date(week.through));
        const item = document.createElement('li');
        const title = document.createElement('p');
        const label = {completed: 'Saved archive', pending: 'Pending or interrupted', failed: 'Needs attention'}[week.status];
        title.textContent = period + ' · ' + label;
        item.append(title);
        const detail = document.createElement('p');
        detail.textContent = week.message || (week.status === 'pending'
          ? 'The export has not confirmed completion. Refresh to check it, or retry if it was interrupted.'
          : week.finished_at ? 'Saved ' + pacific.format(new Date(week.finished_at)) + '.' : '');
        item.append(detail);
        if (week.status !== 'completed') {
          if (week.retryable) {
            const retry = document.createElement('button');
            retry.type = 'button';
            retry.className = 'btn';
            retry.textContent = 'Retry ' + period + ' export';
            retry.addEventListener('click', async () => {
              retry.disabled = true;
              archiveStatus.textContent = 'Retrying weekly export…';
              try {
                const result = await call('weekly-exports/' + week.from + '/retry', {});
                if (session !== token) return;
                await refreshArchives();
                if (session === token) archiveStatus.textContent = result.export.status === 'completed'
                  ? 'Weekly CSV saved. Its archive is ready to download.' : 'Refresh to check the weekly export.';
              } catch (error) {
                if (session === token) archiveStatus.textContent = error.message;
              } finally {
                retry.disabled = false;
              }
            });
            item.append(retry);
          }
          archiveWeeks.append(item);
          continue;
        }
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn';
        button.textContent = 'Download ' + period + ' CSV';
        button.addEventListener('click', async () => {
          button.disabled = true;
          archiveStatus.textContent = 'Opening saved CSV…';
          try {
            const {csv, filename} = await call('weekly-csv/' + week.from);
            if (session !== token) return;
            downloadCsv(csv, filename);
            archiveStatus.textContent = 'Saved CSV downloaded.';
          } catch (error) {
            if (session === token) archiveStatus.textContent = error.message;
          } finally {
            button.disabled = false;
          }
        });
        item.append(button);
        archiveWeeks.append(item);
      }
    } catch (error) {
      if (session === token && revision === archiveRevision) archiveStatus.textContent = error.message;
    }
  }
  weeklyArchive?.addEventListener('toggle', refreshArchives);
  document.querySelector('#owner-archive-refresh')?.addEventListener('click', refreshArchives);

  const clear = document.querySelector('#owner-clear');
  clear.addEventListener('click', () => run(clear, async () => {
    await call('updates/clear', {});
    await refresh();
    message.textContent = 'Recent updates cleared.';
  }));
  const refreshButton = document.querySelector('#owner-refresh');
  refreshButton.addEventListener('click', () => run(refreshButton, async () => {
    await Promise.all([refresh(), refreshSupportStatus(), refreshWebsite(), refreshGroupInquiries()]);
    if (token) message.textContent = 'Overview refreshed.';
  }));
  const websiteStatus = document.querySelector('#owner-website-status');
  async function refreshGroupInquiries() {
    if (!token) return;
    const session = token;
    const state = document.querySelector('#owner-website-inquiry-state');
    const list = document.querySelector('#owner-website-inquiry-list');
    try {
      const result = await call('group-inquiries');
      if (session !== token) return;
      list.replaceChildren();
      const items = result.items || [];
      const newCount = items.filter(item => item.status === 'new').length;
      state.textContent = items.length
        ? newCount + ' new · ' + items.length + ' total (latest 200)'
        : 'No group inquiries yet.';
      for (const item of items) {
        const row = document.createElement('li');
        const heading = document.createElement('strong');
        heading.textContent = item.name + ' · ' + item.guests + ' guests · ' + item.visit_day;
        const email = document.createElement('a');
        email.href = 'mailto:' + encodeURIComponent(item.email);
        email.textContent = item.email;
        const note = document.createElement('p');
        note.textContent = item.note || 'No additional details.';
        const received = document.createElement('small');
        received.textContent = (item.status === 'handled' ? 'Handled' : 'New') +
          ' · Received ' + new Date(item.received_at).toLocaleString();
        row.append(heading, document.createElement('br'), email, note, received);
        if (item.status === 'new') {
          const handled = document.createElement('button');
          handled.type = 'button'; handled.className = 'btn';
          handled.textContent = 'Mark handled';
          handled.addEventListener('click', () => run(handled, async () => {
            await call('group-inquiries/' + item.id + '/handled', {});
            await refreshGroupInquiries();
          }, state));
          row.append(' ', handled);
        }
        list.append(row);
      }
    } catch (error) {
      if (session === token) state.textContent = error.message;
    }
  }
  const websiteSections = ['events', 'happy_hour', 'menu', 'photos'];
  const websiteState = Object.fromEntries(websiteSections.map(section => [section, {
    draft: {}, published: {}, draftVersion: 0, publishedVersion: 0,
  }]));
  let editingWebsiteEventId = null;
  let editingWebsiteDrinkIndex = null;
  async function refreshWebsite() {
    if (!token) return;
    const session = token;
    try {
      const results = await Promise.all(websiteSections.map(section => call('website/' + section)));
      if (session !== token) return;
      for (let i = 0; i < websiteSections.length; i++) {
        const section = websiteSections[i];
        websiteState[section] = {
          draft: results[i].draft, draftVersion: results[i].draft_version,
          published: results[i].published, publishedVersion: results[i].published_version,
        };
      }
      const happy = websiteState.happy_hour.draft;
      const happyForm = document.querySelector('#owner-website-happy-form');
      happyForm.elements.opens.value = happy.opens || '';
      happyForm.elements.ends.value = happy.ends || '';
      happyForm.elements.mode.value = happy.mode || 'schedule';
      happyForm.elements.override_until.value = happy.override_until?.slice(0, 16) || '';
      const chosenPhotos = new Set(websiteState.photos.draft.ids || []);
      const photoOptions = document.querySelector('#owner-website-photos-form .owner-website-photo-options');
      const photoRows = [...photoOptions.querySelectorAll('.owner-website-photo-row')];
      photoRows.sort((a, b) => {
        const position = row => websiteState.photos.draft.ids?.indexOf(row.querySelector('[name=photo]').value) ?? -1;
        const left = position(a), right = position(b);
        return (left < 0 ? 999 : left) - (right < 0 ? 999 : right);
      }).forEach(row => photoOptions.append(row));
      document.querySelectorAll('#owner-website-photos-form [name=photo]').forEach(input => {
        input.checked = chosenPhotos.has(input.value);
      });
      editingWebsiteEventId = null;
      editingWebsiteDrinkIndex = null;
      eventForm.reset();
      eventForm.querySelector('button[type=submit]').textContent = 'Add event to draft';
      document.querySelector('#owner-website-menu-form').reset();
      document.querySelector('#owner-website-menu-form button[type=submit]').textContent = 'Add drink to draft';
      updateArtworkPreview();
      renderWebsiteDrafts();
      websiteStatus.textContent = 'Website drafts loaded. Changes here are not public until published.';
    } catch (error) {
      if (session === token) websiteStatus.textContent = error.message;
    }
  }
  async function saveWebsiteDraft(section, content) {
    const result = await call('website/' + section, {
      content, expected_version: websiteState[section].draftVersion,
    }, 'PUT');
    websiteState[section] = {...websiteState[section], draft: content,
      draftVersion: result.draft_version};
    renderWebsiteDrafts();
    websiteStatus.textContent = 'Draft saved. Guests cannot see this change yet.';
  }
  async function publishWebsiteDraft(section) {
    const state = websiteState[section];
    if (!state.draftVersion) throw new Error('Save this section as a draft first.');
    const result = await call('website/' + section + '/publish', {
      draft_version: state.draftVersion,
      published_version: state.publishedVersion,
    });
    websiteState[section] = {...state, publishedVersion: result.published_version};
    renderWebsiteDrafts();
    const response = await fetch('/api/staff/public/website/' + section, {
      cache: 'no-store', signal: AbortSignal.timeout(12000),
    });
    const live = response.ok ? await response.json() : null;
    if (live?.version !== result.published_version) {
      throw new Error('The draft was published, but the guest feed could not be verified. Refresh before publishing again.');
    }
    websiteState[section] = {...websiteState[section], published: live.content};
    renderWebsiteDrafts();
    websiteStatus.textContent = 'Published revision ' + result.published_version +
      '. Open trunksbar.dev to review the guest view.';
  }
  function renderWebsiteDrafts() {
    for (const section of websiteSections) {
      const state = websiteState[section];
      const revision = document.querySelector('[data-revision-section="' + section + '"]');
      const publish = document.querySelector('[data-publish-section="' + section + '"]');
      const discard = document.querySelector('[data-discard-section="' + section + '"]');
      const restore = document.querySelector('[data-restore-section="' + section + '"]');
      if (revision) revision.textContent = state.publishedVersion
        ? 'Published revision ' + state.publishedVersion + ' · Draft revision ' + state.draftVersion +
          (JSON.stringify(state.draft) === JSON.stringify(state.published) ? ' · No unpublished changes' : ' · Unpublished changes')
        : 'Not published · Draft revision ' + state.draftVersion;
      if (publish) publish.disabled = !state.draftVersion;
      if (discard) discard.disabled = !state.draftVersion;
      if (restore) restore.disabled = state.publishedVersion < 2;
    }
    for (const [section, target] of [
      ['events', '#owner-website-event-list'], ['menu', '#owner-website-menu-list'],
    ]) {
      const list = document.querySelector(target);
      list.replaceChildren();
      for (const [index, item] of (websiteState[section].draft.items || []).entries()) {
        const row = document.createElement('li');
        const heading = document.createElement('strong');
        heading.textContent = section === 'events' ? item.title : item.name;
        const detail = document.createElement('small');
        detail.textContent = section === 'events'
          ? item.starts_at.slice(0, 16).replace('T', ' ') + ' Pacific · ' +
            (item.visible ? 'Shown' : 'Hidden') + ' · ' + item.art
          : item.category + ' · ' + (item.visible ? 'Shown' : 'Hidden');
        row.append(heading, detail);
        if (section === 'events') {
          const art = [...artworkSelect.options].find(option => option.value === item.art)?.dataset.image;
          if (art) {
            const preview = document.createElement('img');
            preview.src = '/assets/' + art;
            preview.alt = 'Draft artwork for ' + item.title;
            row.append(preview);
          }
          const description = document.createElement('p');
          description.textContent = item.description;
          row.append(description);
        }
        const edit = document.createElement('button');
        edit.type = 'button'; edit.className = 'btn'; edit.textContent = 'Edit';
        edit.addEventListener('click', () => {
          if (section === 'events') {
            editingWebsiteEventId = item.id;
            for (const field of ['title', 'description', 'starts_at', 'ends_at', 'art']) {
              eventForm.elements[field].value = field.endsWith('_at') ? item[field].slice(0, 16) : item[field];
            }
            for (const field of ['visible', 'featured', 'annual']) eventForm.elements[field].checked = item[field];
            eventForm.querySelector('button[type=submit]').textContent = 'Save event draft';
            updateArtworkPreview();
            eventForm.scrollIntoView({behavior: 'smooth', block: 'start'});
          } else {
            editingWebsiteDrinkIndex = index;
            const form = document.querySelector('#owner-website-menu-form');
            form.elements.name.value = item.name;
            form.elements.category.value = item.category;
            form.querySelector('button[type=submit]').textContent = 'Save drink draft';
            form.scrollIntoView({behavior: 'smooth', block: 'start'});
          }
        });
        const visibility = document.createElement('button');
        visibility.type = 'button'; visibility.className = 'btn';
        visibility.textContent = item.visible ? 'Hide' : 'Show';
        visibility.addEventListener('click', () => run(visibility, () => {
          const updated = [...websiteState[section].draft.items];
          updated[index] = {...item, visible: !item.visible};
          return saveWebsiteDraft(section, {items: updated});
        }, websiteStatus));
        row.append(' ', edit, ' ', visibility);
        list.append(row);
      }
      if (!list.childElementCount) list.textContent = 'No items in the draft yet.';
    }
    const happy = websiteState.happy_hour.draft;
    const happyPreview = document.querySelector('#owner-website-happy-preview');
    if (happyPreview && happy.opens && happy.ends) {
      happyPreview.textContent = 'Draft guest hours: ' + happy.opens + '–' + happy.ends +
        ' Pacific · ' + (happy.mode === 'schedule' ? 'Follow schedule' :
          (happy.mode === 'on' ? 'Temporarily on' : 'Temporarily off') +
          ' until ' + (happy.override_until || 'an end time is set'));
    }
  }
  const eventForm = document.querySelector('#owner-website-event-form');
  const artworkSelect = eventForm.elements.art;
  function updateArtworkPreview() {
    const image = artworkSelect.selectedOptions[0]?.dataset.image;
    const preview = document.querySelector('#owner-website-art-preview');
    preview.hidden = !image;
    if (image) preview.src = '/assets/' + image.split('/').map(encodeURIComponent).join('/');
    else preview.removeAttribute('src');
  }
  artworkSelect.addEventListener('change', updateArtworkPreview);
  updateArtworkPreview();
  eventForm.addEventListener('submit', event => {
    event.preventDefault();
    run(event.submitter, async () => {
      const items = websiteState.events.draft.items || [];
      const id = editingWebsiteEventId || String(Math.max(0, ...items.map(item => Number(item.id) || 0)) + 1);
      const eventItem = {
        id, title: eventForm.elements.title.value.trim(),
        description: eventForm.elements.description.value.trim(),
        starts_at: eventForm.elements.starts_at.value,
        ends_at: eventForm.elements.ends_at.value,
        art: artworkSelect.value,
        visible: eventForm.elements.visible.checked,
        featured: eventForm.elements.featured.checked,
        annual: eventForm.elements.annual.checked,
      };
      await saveWebsiteDraft('events', {items: editingWebsiteEventId
        ? items.map(item => item.id === editingWebsiteEventId ? eventItem : item)
        : [...items, eventItem]});
      editingWebsiteEventId = null;
      eventForm.reset();
      eventForm.querySelector('button[type=submit]').textContent = 'Add event to draft';
      updateArtworkPreview();
    }, websiteStatus);
  });
  document.querySelector('#owner-website-happy-form').addEventListener('submit', event => {
    event.preventDefault();
    const form = event.currentTarget;
    run(event.submitter, () => saveWebsiteDraft('happy_hour', {
      opens: form.elements.opens.value, ends: form.elements.ends.value,
      mode: form.elements.mode.value,
      override_until: form.elements.mode.value === 'schedule' ? null : form.elements.override_until.value,
    }), websiteStatus);
  });
  document.querySelector('#owner-website-menu-form').addEventListener('submit', event => {
    event.preventDefault();
    const form = event.currentTarget;
    run(event.submitter, async () => {
      const items = websiteState.menu.draft.items || [];
      const drink = {
        name: form.elements.name.value.trim(), category: form.elements.category.value.trim(), visible: true,
      };
      if (editingWebsiteDrinkIndex !== null) drink.visible = items[editingWebsiteDrinkIndex].visible;
      await saveWebsiteDraft('menu', {items: editingWebsiteDrinkIndex === null
        ? [...items, drink] : items.map((item, index) => index === editingWebsiteDrinkIndex ? drink : item)});
      editingWebsiteDrinkIndex = null;
      form.reset();
      form.querySelector('button[type=submit]').textContent = 'Add drink to draft';
    }, websiteStatus);
  });
  document.querySelector('#owner-website-photos-form').addEventListener('submit', event => {
    event.preventDefault();
    const form = event.currentTarget;
    run(event.submitter, () => saveWebsiteDraft('photos', {
      ids: [...form.querySelectorAll('[name=photo]:checked')].map(input => input.value),
    }), websiteStatus);
  });
  document.querySelector('#owner-website-photos-form').addEventListener('click', event => {
    const direction = event.target.closest('[data-photo-up], [data-photo-down]');
    if (!direction) return;
    const row = direction.closest('.owner-website-photo-row');
    if (direction.hasAttribute('data-photo-up') && row.previousElementSibling) row.previousElementSibling.before(row);
    if (direction.hasAttribute('data-photo-down') && row.nextElementSibling) row.nextElementSibling.after(row);
  });
  document.querySelectorAll('[data-publish-section]').forEach(button => {
    button.addEventListener('click', () => run(button,
      () => publishWebsiteDraft(button.dataset.publishSection), websiteStatus));
  });
  document.querySelectorAll('[data-discard-section]').forEach(button => {
    button.addEventListener('click', () => {
      if (!window.confirm('Discard saved draft changes in this website section?')) return;
      const section = button.dataset.discardSection;
      run(button, async () => {
        await call('website/' + section + '/discard', {
          draft_version: websiteState[section].draftVersion,
        });
        await refreshWebsite();
        websiteStatus.textContent = 'Draft reset to the published content.';
      }, websiteStatus).finally(renderWebsiteDrafts);
    });
  });
  document.querySelectorAll('[data-restore-section]').forEach(button => {
    button.addEventListener('click', () => {
      if (!window.confirm('Publish the previous version of this website section?')) return;
      const section = button.dataset.restoreSection;
      run(button, async () => {
        const result = await call('website/' + section + '/restore', {
          published_version: websiteState[section].publishedVersion,
        });
        await refreshWebsite();
        websiteStatus.textContent = 'Restored and published revision ' + result.published_version +
          '. Open trunksbar.dev to review the guest view.';
      }, websiteStatus).finally(renderWebsiteDrafts);
    });
  });
  document.querySelector('#owner-signout').addEventListener('click', async () => {
    message.textContent = 'Signing out…';
    try {
      await endSession();
      if (!token) message.textContent = 'Signed out.';
    } catch {
      if (!token) {
        message.textContent = 'Signed out on this device. Server sign-out could not be confirmed.';
      }
    }
  });
})();
