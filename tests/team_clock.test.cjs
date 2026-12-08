const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../team-clock.js'), 'utf8');

test('PIN choice clears a failed badge scan before submitting', () => {
    let click;
    const badge = {value: 'unknown-card', addEventListener() {}};
    vm.runInNewContext(source, {document: {
        querySelector: selector => selector === '[data-badge-entry]' ? badge :
            selector === '[data-pin-submit]' ? {addEventListener(type, handler) { click = handler; }} : null,
        querySelectorAll: () => [],
    }});
    click();
    assert.equal(badge.value, '');
});

test('Mac reader bridge fake scan signs in with the registered card', async () => {
    let scan;
    let submitted = false;
    const controls = Object.fromEntries(['[data-local-nfc-start]', '[data-local-nfc-cancel]', '[role=status]', '[data-local-nfc-pin]']
        .map(selector => [selector, {addEventListener(type, handler) { this[type] = handler; }}]));
    const panel = {querySelector: selector => controls[selector]};
    const input = {addEventListener() {},
        form: {elements: {pin: {value: '123456'}}, addEventListener() {}, requestSubmit() { submitted = true; }}};
    vm.runInNewContext(source, {
        AbortController, setTimeout, clearTimeout,
        fetch: async url => {
            scan = url;
            return {ok: true, json: async () => ({credential: 'ACR122U-04A1B2C3'})};
        },
        document: {querySelector: selector => ({'[data-local-nfc]': panel, '[data-badge-entry]': input})[selector],
            querySelectorAll: () => []},
    });
    await controls['[data-local-nfc-start]'].click();
    assert.equal(scan, 'http://127.0.0.1:8765/scan');
    assert.equal(input.value, 'ACR122U-04A1B2C3');
    assert.equal(input.form.elements.pin.value, '');
    assert.equal(submitted, true);
});

test('Mac reader failures leave a visible PIN option and report outages without sending card data', async () => {
    for (const [fetcher, expected] of [
        [async () => ({ok: false, status: 503, json: async () => ({error: 'ACR122U not found'})}), /reader disconnected/],
        [async () => { throw new TypeError('Failed to fetch'); }, /reader unavailable/],
        [async () => ({ok: true, json: async () => ({credential: 'not-a-valid-card-read'})}), /Card read failed/],
    ]) {
        const controls = Object.fromEntries(['[data-local-nfc-start]', '[data-local-nfc-cancel]', '[role=status]', '[data-local-nfc-pin]']
            .map(selector => [selector, {addEventListener(type, handler) { this[type] = handler; }}]));
        const panel = {querySelector: selector => controls[selector]};
        let report;
        const input = {addEventListener() {}, form: {elements: {pin: {value: ''}, csrf: {value: 'test-csrf'}}, addEventListener() {},
            requestSubmit() { assert.fail('Invalid reader result must not submit a badge'); }}};
        vm.runInNewContext(source, {
            AbortController, setTimeout, clearTimeout, URLSearchParams,
            async fetch(url, options) {
                if (url === '/team-clock/reader-unavailable') {
                    report = [options.method, options.body.toString()];
                    return {ok: true};
                }
                return fetcher();
            },
            document: {querySelector: selector => ({'[data-local-nfc]': panel, '[data-badge-entry]': input})[selector],
                querySelectorAll: () => []},
        });
        await controls['[data-local-nfc-start]'].click();
        assert.match(controls['[role=status]'].textContent, expected);
        assert.match(controls['[role=status]'].textContent, /personal PIN/);
        assert.equal(controls['[data-local-nfc-pin]'].hidden, false);
        assert.deepEqual(report, expected.source === 'Card read failed' ? undefined : ['POST', 'csrf=test-csrf']);
    }
});

test('a stalled Mac read times out and a deliberate switch to PIN cancels without reporting another outage', async () => {
    const controls = Object.fromEntries(['[data-local-nfc-start]', '[data-local-nfc-cancel]', '[role=status]', '[data-local-nfc-pin]']
        .map(selector => [selector, {addEventListener(type, handler) { this[type] = handler; }}]));
    const listeners = {};
    const pin = {value: ''};
    const input = {addEventListener() {}, form: {
        elements: {pin, csrf: {value: 'test-csrf'}},
        addEventListener(type, callback) { listeners[type] = callback; },
        requestSubmit() { assert.fail('A canceled scan must not submit'); },
    }};
    let timeout;
    let timeoutsCleared = 0;
    let reported = 0;
    vm.runInNewContext(source, {
        AbortController, URLSearchParams,
        setTimeout(callback, ms) { assert.equal(ms, 2500); timeout = callback; return 1; },
        clearTimeout() { timeoutsCleared++; },
        async fetch(url, {signal}) {
            if (url === '/team-clock/reader-unavailable') { reported++; return {ok: true}; }
            return new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason)));
        },
        document: {
            querySelector: selector => ({'[data-local-nfc]': {querySelector: s => controls[s]}, '[data-badge-entry]': input})[selector],
            querySelectorAll: () => [],
        },
    });
    const start = controls['[data-local-nfc-start]'];
    const first = start.click();
    timeout();
    await first;
    assert.match(controls['[role=status]'].textContent, /stopped responding/);
    assert.equal(controls['[data-local-nfc-pin]'].hidden, false);
    const second = start.click();
    listeners.input({target: pin});
    await second;
    assert.match(controls['[role=status]'].textContent, /scan canceled/);
    assert.equal(start.disabled, false);
    assert.equal(timeoutsCleared, 2);
    assert.equal(reported, 1);
});

test('keyboard QR reader accepts badge tokens and ignores URLs', () => {
    let keydown;
    let submitted = false;
    const status = {textContent: ''};
    const input = {
        addEventListener: (_, listener) => { keydown = listener; },
        form: { elements: { pin: { value: '' } }, requestSubmit() { submitted = true; } },
    };
    vm.runInNewContext(source, {
        URL,
        window: { location: { origin: 'https://team.example.test' } },
        document: { querySelector: selector => selector === '[data-badge-entry]' ? input :
            selector === '[data-badge-status]' ? status : null, querySelectorAll: () => [] },
    });
    for (const [value, expected] of [
        ['A123456', 'A123456'],
        ['https://team.example.test/team-clock?card=A123456', 'https://team.example.test/team-clock?card=A123456'],
        ['https://other.example.test/team-clock?card=A123456', 'https://other.example.test/team-clock?card=A123456'],
    ]) {
        let prevented = false;
        submitted = false;
        input.value = value;
        keydown({ key: 'Enter', preventDefault: () => { prevented = true; } });
        assert.equal(input.value, expected);
        assert.equal(prevented, true);
        assert.equal(submitted, expected === 'A123456');
        if (value.startsWith('https://')) assert.match(status.textContent, /QR code not recognized/);
    }
});

test('USB QR scanner submits a long credential even without an Enter suffix', async () => {
    let inputHandler;
    let submitted = false;
    const input = {
        addEventListener(type, handler) { if (type === 'input') inputHandler = handler; },
        form: {elements: {pin: {value: ''}}, requestSubmit() { submitted = true; }},
    };
    vm.runInNewContext(source, {
        URL, setTimeout, clearTimeout,
        document: {querySelector: selector => selector === '[data-badge-entry]' ? input : null, querySelectorAll: () => []},
    });
    input.value = 'long-registered-qr-credential-12345';
    inputHandler();
    await new Promise(resolve => setTimeout(resolve, 220));
    assert.equal(submitted, true);
});

test('Web NFC reads a text credential and signs in directly', async () => {
    let read;
    let signal;
    let submitted = false;
    const controls = Object.fromEntries(['[data-nfc-start]', '[data-nfc-cancel]', '[role=status]']
        .map(selector => [selector, { addEventListener(type, handler) { this[type] = handler; } }]));
    const panel = { hidden: true, querySelector: selector => controls[selector] };
    const input = { addEventListener() {}, form: { elements: { pin: { value: '' } }, requestSubmit() { submitted = true; } } };
    vm.runInNewContext(source, {
        AbortController, TextDecoder, isSecureContext: true,
        NDEFReader: class {
            addEventListener(type, handler) { if (type === 'reading') read = handler; }
            async scan(options) { signal = options.signal; }
        },
        document: {
            querySelector: selector => ({ '[data-web-nfc]': panel, '[data-badge-entry]': input })[selector],
            querySelectorAll: () => [],
        },
    });
    assert.equal(panel.hidden, false);
    await controls['[data-nfc-start]'].click();
    read({ message: { records: [{ recordType: 'text', data: new TextEncoder().encode('test-card-code') }] } });
    assert.equal(input.value, 'test-card-code');
    assert.equal(signal.aborted, true);
    assert.equal(submitted, true);
});

test('camera scans a QR badge using the local decoder without BarcodeDetector', async () => {
    let stopped = false;
    let submitted = false;
    const controls = Object.fromEntries(['[data-camera-start]', '[data-camera-cancel]', 'video', '[role=status]']
        .map(selector => [selector, { addEventListener(type, handler) { this[type] = handler; } }]));
    Object.assign(controls.video, { videoWidth: 800, videoHeight: 600, async play() {} });
    const panel = { hidden: true, querySelector: selector => controls[selector] };
    const pin = { value: '' };
    const input = { addEventListener() {}, form: { elements: { pin }, addEventListener() {}, requestSubmit() { submitted = true; } } };
    const decoded = 'sample-credential';
    vm.runInNewContext(source, {
        URL, clearTimeout, setTimeout,
        jsQR: () => ({ data: decoded }),
        window: { location: { origin: 'https://team.example.test' }, addEventListener() {} },
        navigator: { mediaDevices: { async getUserMedia() {
            return { getTracks: () => [{ stop() { stopped = true; } }] };
        } } },
        document: {
            querySelector: selector => ({ '[data-badge-camera]': panel, '[data-badge-entry]': input })[selector],
            querySelectorAll: () => [],
            addEventListener() {},
            head: { append(script) {
                assert.equal(script.src, '/assets/jsqr-1.4.0.js');
                script.onload();
            } },
            createElement: tag => tag === 'script' ? {} : { getContext: () => ({
                drawImage() {}, getImageData: () => ({ data: new Uint8ClampedArray() }),
            }) },
        },
    });
    assert.equal(panel.hidden, false);
    await controls['[data-camera-start]'].click();
    assert.equal(input.value, 'sample-credential');
    assert.equal(stopped, true);
    assert.equal(submitted, true);
});

test('camera permission wait times out and leaves PIN available', async () => {
    let timeout;
    const controls = Object.fromEntries(['[data-camera-start]', '[data-camera-cancel]', 'video', '[role=status]']
        .map(selector => [selector, {addEventListener(type, handler) { this[type] = handler; }}]));
    const panel = {hidden: true, querySelector: selector => controls[selector]};
    const input = {addEventListener() {}, form: {addEventListener() {}}};
    vm.runInNewContext(source, {
        setTimeout(callback, delay) { assert.equal(delay, 30000); timeout = callback; },
        clearTimeout() {},
        BarcodeDetector: class { static getSupportedFormats() { return new Promise(() => {}); } },
        navigator: {mediaDevices: {getUserMedia: () => new Promise(() => {})}},
        document: {
            querySelector: selector => ({'[data-badge-camera]': panel, '[data-badge-entry]': input})[selector],
            querySelectorAll: () => [], addEventListener() {},
        },
        window: {addEventListener() {}},
    });
    controls['[data-camera-start]'].click();
    await Promise.resolve();
    timeout();
    assert.equal(controls['[data-camera-start]'].disabled, false);
    assert.match(controls['[role=status]'].textContent, /personal PIN/);
});

test('camera permission denial gives a clear PIN fallback', async () => {
    const controls = Object.fromEntries(['[data-camera-start]', '[data-camera-cancel]', 'video', '[role=status]']
        .map(selector => [selector, {addEventListener(type, handler) { this[type] = handler; }}]));
    const panel = {hidden: true, querySelector: selector => controls[selector]};
    const input = {addEventListener() {}, form: {addEventListener() {}}};
    vm.runInNewContext(source, {
        setTimeout, clearTimeout,
        BarcodeDetector: class { static async getSupportedFormats() { return ['qr_code']; } },
        navigator: {mediaDevices: {async getUserMedia() {
            const error = new Error('Denied'); error.name = 'NotAllowedError'; throw error;
        }}},
        document: {
            querySelector: selector => ({'[data-badge-camera]': panel, '[data-badge-entry]': input})[selector],
            querySelectorAll: () => [], addEventListener() {},
        },
        window: {addEventListener() {}},
    });
    await controls['[data-camera-start]'].click();
    assert.match(controls['[role=status]'].textContent, /Camera permission denied/);
    assert.match(controls['[role=status]'].textContent, /personal PIN/);
    assert.equal(controls['[data-camera-start]'].disabled, false);
});

test('a restored kiosk page hides expired records and clears the tip draft before redirecting', () => {
    let wallTime = 1000;
    let redirect;
    let pageshow;
    const records = {
        hidden: false,
        dataset: { teamTimeout: '180', clockDestination: '/team-clock?kiosk=1&station=Front+Bar' },
    };
    const draft = new Map([['trunks-team-clock-pending-tip', 'unsaved tips']]);
    vm.runInNewContext(source, {
        Date: { now: () => wallTime },
        setTimeout() {},
        sessionStorage: { removeItem: key => draft.delete(key) },
        document: {
            querySelector: selector => ({ '[data-team-timeout]': records, '[data-tip-draft]': {} })[selector],
            querySelectorAll: () => [],
            addEventListener() {},
        },
        window: {
            addEventListener(type, handler) { if (type === 'pageshow') pageshow = handler; },
            location: { replace(path) {
                assert.equal(records.hidden, true);
                assert.equal(draft.size, 0);
                redirect = path;
            } },
        },
    });
    wallTime += 179999;
    pageshow();
    assert.equal(records.hidden, false);
    assert.equal(draft.size, 1);
    wallTime++;
    pageshow();
    assert.equal(redirect, '/team-clock?kiosk=1&station=Front+Bar');
});

test('an unconfirmed punch restores its submission ID only on the original session, shift, and action', () => {
    const storage = new Map();
    const details = { open: false };
    const form = {
        dataset: { clockScope: 'employee-session', clockAction: 'break' },
        elements: { shift: { value: '3' }, submission: { value: 'new-form-key' } },
        closest: () => details,
    };
    const prior = 'previous-clock-submission-id';
    const context = vm.createContext({
        document: { querySelector: () => null, querySelectorAll: () => [] },
        sessionStorage: {
            setItem: (key, value) => storage.set(key, value),
            getItem: key => storage.get(key),
            removeItem: key => storage.delete(key),
        },
        form,
        values: new Map([['submission', prior]]),
    });
    vm.runInContext(source, context);
    vm.runInContext('savePunchDraft(form, values)', context);
    assert.equal(vm.runInContext('restorePunchDraft([form])', context), form);
    assert.equal(form.elements.submission.value, prior);
    assert.equal(details.open, true);
    form.dataset.clockAction = 'out';
    assert.equal(vm.runInContext('restorePunchDraft([form])', context), null);
    assert.equal(storage.size, 0);
});

test('unsubmitted tip entries survive refresh only in the same employee session and shift', () => {
    const storage = new Map();
    const context = vm.createContext({
        document: { querySelector: selector => selector === '[data-tip-draft]' ? {} : null, querySelectorAll: () => [] },
        sessionStorage: {
            setItem: (key, value) => storage.set(key, value),
            getItem: key => storage.get(key),
            removeItem: key => storage.delete(key),
        },
        form: {
            dataset: { tipDraft: 'employee-session' },
            elements: { shift: { value: '3' }, tips: { value: '' } },
            closest: () => ({}),
        },
        values: new Map([['tips', '125.05']]),
    });
    vm.runInContext(source, context);
    vm.runInContext('saveTipDraft(form, values, false)', context);
    assert.equal(vm.runInContext('restoreTipDraft(form)', context), 'editing');
    assert.equal(context.form.elements.tips.value, '125.05');
    context.form.dataset.tipDraft = 'another-employee-session';
    assert.equal(vm.runInContext('restoreTipDraft(form)', context), false);
    assert.equal(storage.size, 0);
});

test('the tip preview does not calculate or display a split', () => {
    const context = vm.createContext({
        document: { querySelector: () => null, querySelectorAll: () => [] },
    });
    vm.runInContext(source, context);
    const output = {
        closest: () => ({ dataset: { barbackPercent: '20' } }),
    };
    context.form = {
        querySelector: () => output,
        elements: Object.fromEntries(Object.entries({
            tips: '125.05', cash_tips: '25.05',
        }).map(([key, value]) => [key, { value }])),
    };
    vm.runInContext('updateTipPreview(form)', context);
    assert.equal(output.textContent, '');
    assert.equal(output.hidden, true);
});

test('clock-out retries keep submitted tip fields fixed until validation permits an edit', async () => {
    const fields = { shift: { value: '3' }, submission: { value: 'idempotent-key-for-retry-123' },
        tips: { value: '125.05' } };
    const button = { textContent: 'Submit bartender tip report and clock out' };
    const feedback = {};
    const listeners = {};
    const storage = new Map();
    const sent = [];
    const form = {
        dataset: { tipDraft: 'employee-session', clockAction: 'out' },
        setAttribute() {}, removeAttribute() {},
        elements: fields,
        querySelector: selector => selector === 'button' ? button :
            selector === '[data-clock-feedback]' ? feedback : null,
        addEventListener: (name, listener) => { listeners[name] = listener; },
    };
    const context = vm.createContext({
        document: {
            querySelector: selector => selector === '[data-tip-draft]' ? form : null,
            querySelectorAll: selector => selector === '[data-clock-action]' ? [form] : [],
        },
        window: { location: { pathname: '/team-clock' }, addEventListener() {} },
        sessionStorage: {
            setItem: (key, value) => storage.set(key, value),
            getItem: key => storage.get(key),
            removeItem: key => storage.delete(key),
        },
        FormData: class extends Map {
            constructor(form) {
                super(Object.entries(form.elements).filter(([, input]) => !input.disabled)
                    .map(([name, input]) => [name, input.value]));
            }
        },
        AbortController, setTimeout, clearTimeout,
        async fetch(_, { body }) {
            sent.push(body);
            if (sent.length === 1) throw new Error('offline');
            return { ok: false, status: 400, json: async () => ({ error: 'Confirm the tip amount.' }) };
        },
    });
    vm.runInContext(source, context);
    listeners.submit({ preventDefault() {} });
    await new Promise(setImmediate);
    assert.equal(fields.tips.disabled, true);
    assert.equal(button.textContent, 'Retry save');
    assert.match(feedback.textContent, /Save unconfirmed/);
    listeners.submit({ preventDefault() {} });
    await new Promise(setImmediate);
    assert.equal(sent[0], sent[1]);
    assert.equal(sent[1].get('tips'), '125.05');
    assert.equal(fields.tips.disabled, false);
    assert.equal(feedback.textContent, 'Confirm the tip amount.');
});

test('schedule chooser fills the existing shift form for edit or cancellation', () => {
    let changed;
    const choice = {
        selectedOptions: [{ value: '17', dataset: {
            version: '3', role: 'Security', started: '2027-01-02T17:00:00', ended: '2027-01-02T23:00:00',
        } }],
        addEventListener: (_, callback) => { changed = callback; },
    };
    const editor = {
        querySelector: () => choice,
        elements: Object.fromEntries(['scheduled_shift', 'version', 'role', 'started', 'ended']
            .map(name => [name, { value: '' }])),
    };
    const context = vm.createContext({
        document: {
            querySelector: selector => selector === '[data-schedule-editor]' ? editor : null,
            querySelectorAll: () => [],
        },
    });
    vm.runInContext(source, context);
    changed();
    assert.equal(editor.elements.scheduled_shift.value, '17');
    assert.equal(editor.elements.version.value, '3');
    assert.equal(editor.elements.role.value, 'Security');
    assert.equal(editor.elements.started.value, '2027-01-02T17:00:00');
    assert.equal(editor.elements.ended.value, '2027-01-02T23:00:00');
});
