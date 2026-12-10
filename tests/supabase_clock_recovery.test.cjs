const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../supabase-clock.js'), 'utf8');

class Storage {
  setItem(key, value) { this[key] = value; }
  getItem(key) { return this[key] ?? null; }
  removeItem(key) { delete this[key]; }
}

function clock(storage, status, punchResponse, responses = {}) {
  const elements = new Map();
  const control = selector => {
    if (!elements.has(selector)) {
      elements.set(selector, {
        hidden: true, disabled: false, elements: {},
        addEventListener(type, listener) { this[type] = listener; },
        querySelector: child => control(selector + ' ' + child),
        querySelectorAll: () => [], replaceChildren() {}, append() {}, reset() {}, focus() {},
      });
    }
    return elements.get(selector);
  };
  control('#pin-form').elements.pin = {value: '654321', focus() {}};
  control('#pin-form').hidden = false;
  control('#clock-setup-form').elements = {pin: {value: '654321'}, confirm: {value: '654321'}};
  control('#coverage-offer').elements.shift_id = {replaceChildren() {}};
  const requests = [];
  vm.runInNewContext(source, {
    AbortSignal, sessionStorage: storage,
    document: {querySelector: selector => selector === '#demo-badge-form' ? null : control(selector),
      createElement: () => ({})},
    FormData: function () { return [['pos_tips', '12.34'], ['cash_tips', '5.00']]; },
    fetch: async (url, options) => {
      requests.push(url);
      if (url.endsWith('/sign-in')) return {ok: true, json: async () => ({token: responses.token ?? 'a'.repeat(43)})};
      if (url.endsWith('/setup')) return {ok: true, json: async () => responses.setup};
      if (url.endsWith('/status')) return {ok: true, json: async () => ({
        role: status.shift_role ?? 'Security', schedules: [], coverage: [], notifications: [], recent_timecards: [], ...status,
      })};
      if (url.endsWith('/sign-out')) return {ok: true, json: async () => ({signed_out: true})};
      if (url.includes('/clock-out/')) {
        assert.deepEqual(JSON.parse(options.body), {pos_tips: '12.34', cash_tips: '5.00'});
      } else {
        assert.match(url, /\/clock-in$/);
      }
      return punchResponse(url);
    },
  });
  control.requests = requests;
  return control;
}

async function submit(form) {
  form.submit({preventDefault() {}});
  await new Promise(setImmediate);
}

test('a lost checkout reply recovers after reauthentication only for the matching worker', async () => {
  const storage = new Storage();
  const employeeId = 'b0000000-0000-4000-8000-000000000001';
  const timecardId = 'c0000000-0000-4000-8000-000000000001';
  const base = {employee_id: employeeId, full_name: 'Demo Bartender', employee_code: 'TB-0001',
    shift_role: 'Bartender', open_timecard_id: timecardId, recent_timecards: []};
  const failPunch = () => assert.fail('Recovery must not submit a punch');
  const original = clock(storage, base, async () => { throw new TypeError('Lost response'); });
  await submit(original('#pin-form'));
  await submit(original('#punch-form'));
  assert.match(original('#clock-message').textContent, /Clock-out unconfirmed/);
  const markerKey = Object.keys(storage)[0];
  const marker = JSON.parse(storage.getItem(markerKey));
  assert.deepEqual(Object.keys(marker).sort(), ['expires', 'kind', 'previous', 'target']);
  assert.equal(marker.target, timecardId);

  const other = clock(storage, {...base, employee_id: 'b0000000-0000-4000-8000-000000000002'}, failPunch);
  await submit(other('#pin-form'));
  assert.equal(other('#clock-recovery').hidden, true);
  assert.ok(storage.getItem(markerKey));

  const unconfirmed = clock(storage, base, failPunch);
  await submit(unconfirmed('#pin-form'));
  assert.match(unconfirmed('#clock-recovery-message').textContent, /could not be confirmed/);
  assert.equal(unconfirmed('#punch-form').hidden, true);

  const completedRecord = {
    id: timecardId, role: 'Bartender', clock_in_at: '2026-11-01T08:30:00Z',
    clock_out_at: '2026-11-01T09:30:00Z', total_reported: '17.34',
  };
  const needsEarnings = clock(storage, {...base, open_timecard_id: null,
    recent_timecards: [{...completedRecord, total_reported: null}]}, failPunch);
  await submit(needsEarnings('#pin-form'));
  assert.match(needsEarnings('#clock-recovery-message').textContent, /clock-out is on file.*earnings report is still missing/);

  const completed = clock(storage, {...base, open_timecard_id: null, recent_timecards: [completedRecord]}, failPunch);
  await submit(completed('#pin-form'));
  assert.match(completed('#clock-recovery-message').textContent, /Your clock-out is on file/);
  assert.equal(completed('#punch-form').hidden, true);
  await completed('#clock-recovery-continue').click();
  assert.equal(completed('#clock-recovery').hidden, true);
  assert.equal(completed('#punch-form').hidden, false);
  assert.equal(storage.getItem(markerKey), null);
});

test('a stale kiosk returns to sign-in and a fresh session shows the completed shift', async () => {
  const storage = new Storage();
  const base = {
    employee_id: 'b0000000-0000-4000-8000-000000000001', full_name: 'Demo Security',
    employee_code: 'TB-0001', open_timecard_id: null, scheduled_for_punch: false, recent_timecards: [],
  };
  const kiosk = clock(storage, base, async url => {
    assert.match(url, /\/clock-in$/);
    return {ok: false, status: 409, json: async () => ({
      code: 'stale_clock_in', error: 'A shift ended after you signed in. Sign in again.',
    })};
  });
  await submit(kiosk('#pin-form'));
  assert.match(kiosk('#clock-punch-status').textContent, /No scheduled shift/);
  assert.equal(kiosk('#punch-action').textContent, 'Clock in');
  await submit(kiosk('#punch-form'));
  assert.match(kiosk('#clock-message').textContent, /A shift ended after you signed in/);
  assert.equal(kiosk('#pin-form').hidden, false);
  assert.equal(kiosk('#clock-session').hidden, true);
  assert.deepEqual(Object.keys(storage), []);

  const completed = clock(storage, {...base, recent_timecards: [{
    id: 'c0000000-0000-4000-8000-000000000001', role: 'Security',
    clock_in_at: '2026-11-01T08:30:00Z', clock_out_at: '2026-11-01T09:30:00Z',
    clocked_out_today: true, total_reported: null,
  }]}, () => assert.fail('A successful sign-in must wait for punch confirmation'));
  await submit(completed('#pin-form'));
  assert.match(completed('#clock-punch-status').textContent, /Already clocked out/);
  assert.equal(completed('#punch-action').textContent, 'Clock in for another shift');
});

test('a malformed successful sign-in cannot open an employee session', async () => {
  for (const token of ['bad', {}, [], 42]) {
    const page = clock(new Storage(), {}, () => assert.fail('No punch is authorized'), {token});
    await submit(page('#pin-form'));
    assert.match(page('#clock-message').textContent, /could not confirm the server response/);
    assert.equal(page('#clock-session').hidden, true);
    assert.equal(page('#pin-form').hidden, false);
    assert.equal(page.requests.some(url => url.endsWith('/status')), false);
  }
});

test('an incomplete successful setup reply never claims that the PIN is ready', async () => {
  for (const setup of [{}, null, [], {updated: false}]) {
    const page = clock(new Storage(), {}, () => assert.fail('No punch is authorized'), {setup});
    page('#clock-pin-setup').open = true;
    await submit(page('#clock-setup-form'));
    assert.match(page('#clock-message').textContent, /could not confirm the server response/);
    assert.doesNotMatch(page('#clock-message').textContent, /PIN is ready/);
    assert.equal(page('#clock-pin-setup').open, true);
  }
});
