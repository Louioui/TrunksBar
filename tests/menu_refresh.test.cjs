const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = readFileSync(path.join(__dirname, '..', 'menu-refresh.js'), 'utf8');
const snapshot = (price = '$6') => ({
  menu: { 'Happy Hour': [['Imported Beer', price]] },
  hours: { opens: 13, ends: 20 },
});

function element() {
  return {
    children: [],
    attributes: {},
    textContent: '',
    setAttribute(name, value) { this.attributes[name] = value; },
    replaceChildren() { this.children = []; },
    append(child) { this.children.push(child); },
  };
}

function fixture(fetch) {
  const documentEvents = {};
  const windowEvents = {};
  const timers = new Map();
  const snapshots = [];
  const updateLabel = { textContent: 'Menu updated' };
  const url = 'https://preview.example/menu';
  let notice;
  let timerId = 0;

  const document = {
    visibilityState: 'visible',
    createElement: element,
    querySelector: selector => selector === '#results' ? { before: child => { notice = child; } } : null,
    getElementById: id => id === 'menu-update-status' ? updateLabel : null,
    addEventListener: (name, fn) => { documentEvents[name] = fn; },
  };
  vm.runInNewContext(script + '\nwatchDrinkMenu(onSnapshot);', {
    document,
    window: {
      location: { href: url },
      addEventListener: (name, fn) => { windowEvents[name] = fn; },
      setInterval() {},
    },
    AbortController,
    fetch,
    performance: { now: () => 0 },
    setTimeout(fn) {
      timers.set(++timerId, fn);
      return timerId;
    },
    clearTimeout: id => timers.delete(id),
    onSnapshot: snapshot => snapshots.push(snapshot),
  });

  return {
    notice, snapshots, updateLabel, url,
    refresh: windowEvents.focus,
    visibility: value => {
      document.visibilityState = value;
      return documentEvents.visibilitychange();
    },
    fireTimers: () => { for (const callback of timers.values()) callback(); },
  };
}

test('a 401 keeps the current menu, displays a sign-in link, and clears on success', async () => {
  const fresh = snapshot();
  const responses = [{ ok: false, status: 401 }, { ok: true, json: async () => fresh }];
  const guest = fixture(async () => responses.shift());

  await guest.refresh();
  const [message] = guest.notice.children;
  const [link] = message.children;
  assert.equal(guest.notice.attributes.role, 'status');
  assert.match(message.textContent, /Menu information may be out of date/);
  assert.equal(link.href, guest.url);
  assert.equal(link.target, '_blank');
  assert.equal(guest.updateLabel.textContent, '');
  assert.deepEqual(guest.snapshots, []);

  await guest.refresh();
  assert.deepEqual(guest.notice.children, []);
  assert.deepEqual(guest.snapshots, [fresh]);
});

test('an offline or invalid-data response warns once and recovers on valid menu data', async () => {
  const outcomes = [
    () => { throw new TypeError('offline'); },
    () => ({ ok: false, status: 503 }),
    () => ({ ok: true, json: async () => { throw new SyntaxError('HTML sign-in page'); } }),
    () => ({ ok: true, json: async () => ({ ...snapshot(), menu: { 'Happy Hour': null } }) }),
    () => ({ ok: true, json: async () => ({ ...snapshot(), events: { starts: [null] } }) }),
    () => ({ ok: true, json: async () => snapshot() }),
  ];
  const guest = fixture(async () => outcomes.shift()());
  await guest.refresh();
  const [warning] = guest.notice.children;
  assert.match(warning.textContent, /Menu updates paused/);
  assert.equal(warning.children.length, 0);
  await guest.refresh();
  await guest.refresh();
  await guest.refresh();
  await guest.refresh();
  assert.equal(guest.notice.children[0], warning);
  assert.deepEqual(guest.snapshots, []);
  await guest.refresh();
  assert.deepEqual(guest.notice.children, []);
  assert.equal(guest.snapshots.length, 1);
});

test('a canceled pre-wake response cannot override menu data after the tab returns', async () => {
  let completeOld;
  const pending = new Promise(resolve => { completeOld = resolve; });
  const fresh = snapshot('$14');
  const responses = [pending, { ok: true, json: async () => fresh }];
  const signals = [];
  const guest = fixture(async (url, { signal }) => {
    signals.push(signal);
    return responses.shift();
  });

  const oldRefresh = guest.refresh();
  await guest.visibility('hidden');
  assert.equal(signals[0].aborted, true);
  await guest.visibility('visible');
  completeOld({ ok: false, status: 401 });
  await oldRefresh;
  assert.deepEqual(guest.snapshots, [fresh]);
  assert.deepEqual(guest.notice.children, []);
});

test('a timed-out request displays the paused message while the tab is visible', async () => {
  const guest = fixture((url, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(signal.reason), { once: true });
  }));
  const refresh = guest.refresh();
  guest.fireTimers();
  await refresh;
  assert.match(guest.notice.children[0].textContent, /Menu updates paused/);
  assert.deepEqual(guest.snapshots, []);
});
