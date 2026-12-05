const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = readFileSync(path.join(__dirname, '..', 'venue-clock.js'), 'utf8');

function clockFixture(initialTimestamp) {
  let elapsed = 125;
  let deviceTime = Date.parse('2035-12-25T19:00:00Z');
  const window = {};
  vm.runInNewContext(script, {
    window,
    document: { documentElement: { dataset: { venueNow: initialTimestamp } } },
    performance: {
      now: () => elapsed,
      getEntriesByType: () => [{ responseStart: 100 }],
    },
    Date: { now: () => deviceTime },
  });
  return {
    clock: window.venueClock,
    advance: ms => { elapsed += ms; },
    changeDeviceClock: timestamp => { deviceTime = timestamp; },
  };
}

test('venue time uses elapsed time and ignores a change to the device time', () => {
  const time = Date.parse('2026-12-01T20:59:59.500Z');
  const fixture = clockFixture(String(time));
  assert.equal(fixture.clock.now(), time + 25);
  fixture.changeDeviceClock(Date.parse('2010-01-01T00:00:00Z'));
  fixture.advance(475);
  assert.equal(fixture.clock.now(), time + 500);
});

test('clock resynchronizes from the server and caps slow-request compensation', () => {
  const time = Date.parse('2026-12-02T04:00:00Z');
  const fixture = clockFixture(String(time - 5000));
  fixture.clock.sync(time, 25);
  assert.equal(fixture.clock.now(), time + 50);
  fixture.advance(3000);
  fixture.clock.sync(time + 3000, 125);
  assert.equal(fixture.clock.now(), time + 4000);
  fixture.clock.sync(null, 125);
  assert.equal(fixture.clock.now(), time + 4000);
});

test('the static fallback uses the device time when the server timestamp is absent', () => {
  const fixture = clockFixture(undefined);
  assert.equal(fixture.clock.now(), Date.parse('2035-12-25T19:00:00Z'));
});
