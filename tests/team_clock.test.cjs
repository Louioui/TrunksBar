const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../team-clock.js'), 'utf8');

test('keyboard reader directs the employee to their PIN without following an external QR URL', () => {
    let keydown;
    let focused = false;
    const input = {
        addEventListener: (_, listener) => { keydown = listener; },
        form: { elements: { pin: { focus: () => { focused = true; } } } },
    };
    vm.runInNewContext(source, {
        URL,
        window: { location: { origin: 'https://team.example.test' } },
        document: { querySelector: selector => selector === '[data-badge-entry]' ? input : null, querySelectorAll: () => [] },
    });
    for (const [value, expected] of [
        ['A123456', 'A123456'],
        ['https://team.example.test/team-clock?card=A123456', 'A123456'],
        ['https://other.example.test/team-clock?card=A123456', 'https://other.example.test/team-clock?card=A123456'],
    ]) {
        let prevented = false;
        focused = false;
        input.value = value;
        keydown({ key: 'Enter', preventDefault: () => { prevented = true; } });
        assert.equal(input.value, expected);
        assert.equal(prevented, true);
        assert.equal(focused, true);
    }
});

test('Web NFC reads a text credential and stops the scan before focusing the PIN', async () => {
    let read;
    let signal;
    let focused = false;
    const controls = Object.fromEntries(['[data-nfc-start]', '[data-nfc-cancel]', '[role=status]']
        .map(selector => [selector, { addEventListener(type, handler) { this[type] = handler; } }]));
    const panel = { hidden: true, querySelector: selector => controls[selector] };
    const input = { addEventListener() {}, form: { elements: { pin: { focus() { focused = true; } } } } };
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
    assert.equal(focused, true);
});

test('camera scans a QR badge using the local decoder without BarcodeDetector', async () => {
    let stopped = false;
    let focused = false;
    const controls = Object.fromEntries(['[data-camera-start]', '[data-camera-cancel]', 'video', '[role=status]']
        .map(selector => [selector, { addEventListener(type, handler) { this[type] = handler; } }]));
    Object.assign(controls.video, { videoWidth: 800, videoHeight: 600, async play() {} });
    const panel = { hidden: true, querySelector: selector => controls[selector] };
    const pin = { focus() { focused = true; } };
    const input = { addEventListener() {}, form: { elements: { pin }, addEventListener() {} } };
    const decoded = 'https://team.example.test/team-clock?card=sample-credential';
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
    assert.equal(focused, true);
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

test('the tip preview reconciles a negative POS adjustment in cents', () => {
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
            tips: '125.05', cash_tips: '25.05', card_tips: '105', digital_tips: '', tip_adjustment: '-5',
        }).map(([key, value]) => [key, { value }])),
    };
    vm.runInContext('updateTipPreview(form)', context);
    assert.match(output.textContent, /\$100\.04.*\$25\.01.*Breakdown matches/);
    context.form.elements.tip_adjustment.value = '-4';
    vm.runInContext('updateTipPreview(form)', context);
    assert.match(output.textContent, /Breakdown is \$126\.05/);
});
