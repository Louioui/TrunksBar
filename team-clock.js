const tipCurrency = new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD'});

const badgeEntry = document.querySelector('[data-badge-entry]');
function signInWithBadge(value) {
    if (!badgeEntry || !/^[A-Za-z0-9_-]{4,128}$/.test(value)) return false;
    badgeEntry.value = value;
    badgeEntry.form.elements.pin.value = '';
    badgeEntry.form.requestSubmit();
    return true;
}
const localNfc = document.querySelector('[data-local-nfc]');
if (badgeEntry && localNfc && globalThis.fetch && globalThis.AbortController) {
    const start = localNfc.querySelector('[data-local-nfc-start]');
    const cancel = localNfc.querySelector('[data-local-nfc-cancel]');
    const status = localNfc.querySelector('[role=status]');
    let active;
    const stop = message => {
        active?.abort();
        active = undefined;
        start.disabled = false;
        cancel.hidden = true;
        status.textContent = message;
    };
    cancel.addEventListener('click', () => stop('Scan canceled.'));
    start.addEventListener('click', async () => {
        const controller = new AbortController();
        active = controller;
        start.disabled = true;
        cancel.hidden = false;
        status.textContent = 'Hold your card on the Mac reader.';
        while (active === controller) {
            try {
                const response = await fetch('http://127.0.0.1:8765/scan', {signal: controller.signal, cache: 'no-store'});
                if (!response.ok) throw new Error('Reader bridge unavailable');
                const result = await response.json();
                if (active !== controller) break;
                if (result.credential) {
                    stop('Card read. Signing in…');
                    signInWithBadge(result.credential);
                    break;
                }
            } catch {
                if (active === controller) stop('Mac reader bridge unavailable. Start it on this Mac or enter your PIN.');
                break;
            }
            await new Promise(resolve => setTimeout(resolve, 350));
        }
    });
}
for (const button of document.querySelectorAll('[data-generate-nfc]')) {
    if (!globalThis.crypto?.getRandomValues) break;
    button.hidden = false;
    button.addEventListener('click', () => {
        const random = crypto.getRandomValues(new Uint8Array(24));
        const field = button.form.elements.card;
        field.value = Array.from(random, byte => byte.toString(16).padStart(2, '0')).join('');
        field.select();
    });
}

const webNfc = document.querySelector('[data-web-nfc]');
if (badgeEntry && webNfc && globalThis.isSecureContext && globalThis.NDEFReader) {
    const start = webNfc.querySelector('[data-nfc-start]');
    const cancel = webNfc.querySelector('[data-nfc-cancel]');
    const status = webNfc.querySelector('[role=status]');
    let active;

    function stopScan(message) {
        active?.abort();
        active = undefined;
        start.disabled = false;
        cancel.hidden = true;
        status.textContent = message;
    }

    webNfc.hidden = false;
    cancel.addEventListener('click', () => stopScan('NFC scan canceled.'));
    start.addEventListener('click', async () => {
        const controller = new AbortController();
        active = controller;
        start.disabled = true;
        cancel.hidden = false;
        status.textContent = 'Hold your NFC card near this device.';
        try {
            const reader = new NDEFReader();
            reader.addEventListener('reading', event => {
                if (active !== controller) return;
                const record = event.message.records.find(item => item.recordType === 'text' && item.data);
                const encoding = record?.encoding || 'utf-8';
                const value = record && ['utf-8', 'utf-16', 'utf-16be', 'utf-16le'].includes(encoding)
                    ? new TextDecoder(encoding).decode(record.data).trim() : '';
                if (!/^[A-Za-z0-9_-]{4,128}$/.test(value)) {
                    status.textContent = 'This card has no compatible code. Try another card or use your employee ID.';
                    return;
                }
                stopScan('Card read. Signing in…');
                signInWithBadge(value);
            });
            reader.addEventListener('readingerror', () => {
                if (active === controller) status.textContent = 'Could not read this card. Try again or use your employee ID.';
            });
            await reader.scan({signal: controller.signal});
        } catch {
            if (active === controller) stopScan('NFC scan unavailable. Use your QR card or employee ID.');
        }
    });
}

function badgeFromUrl(value) {
    if (/^[A-Za-z0-9_-]{4,128}$/.test(value)) return value;
    try {
        const scanned = new URL(value);
        const code = scanned.searchParams.get('card');
        if (scanned.origin === window.location.origin && scanned.pathname === '/team-clock'
            && code && /^[A-Za-z0-9_-]{4,128}$/.test(code)) return code;
    } catch {
        // Hardware readers may send a bare identifier.
    }
    return null;
}

if (badgeEntry) {
    badgeEntry.addEventListener('keydown', event => {
        if (event.key !== 'Enter' || !badgeEntry.value.trim()) return;
        event.preventDefault();
        const value = badgeEntry.value.trim();
        signInWithBadge(badgeFromUrl(value) ?? value);
    });
}

const camera = document.querySelector('[data-badge-camera]');
if (camera && badgeEntry && navigator.mediaDevices?.getUserMedia) {
    const start = camera.querySelector('[data-camera-start]');
    const cancel = camera.querySelector('[data-camera-cancel]');
    const video = camera.querySelector('video');
    const status = camera.querySelector('[role=status]');
    let stream;
    let generation = 0;
    let timer;
    let decoderLoad;

    function stopCamera(message = '') {
        generation++;
        clearTimeout(timer);
        stream?.getTracks().forEach(track => track.stop());
        stream = null;
        video.srcObject = null;
        video.hidden = true;
        cancel.hidden = true;
        start.disabled = false;
        status.textContent = message;
    }

    async function cameraDecoder() {
        if (globalThis.BarcodeDetector) {
            try {
                const formats = await BarcodeDetector.getSupportedFormats();
                if (formats.includes('qr_code')) return new BarcodeDetector({formats: ['qr_code']});
            } catch {
                // Use the locally hosted decoder when native detection is unavailable.
            }
        }
        decoderLoad ??= new Promise((resolve, reject) => {
            const script = document.createElement('script');
            script.src = '/assets/jsqr-1.4.0.js';
            script.onload = () => resolve(globalThis.jsQR);
            script.onerror = () => {
                decoderLoad = undefined;
                script.remove();
                reject(new Error('Could not load QR decoder'));
            };
            document.head.append(script);
        });
        const decode = await decoderLoad;
        const frame = document.createElement('canvas');
        const context = frame.getContext('2d', {willReadFrequently: true});
        return {
            detect(video) {
                if (!video.videoWidth) return [];
                const scale = Math.min(1, 640 / Math.max(video.videoWidth, video.videoHeight));
                const width = Math.round(video.videoWidth * scale);
                const height = Math.round(video.videoHeight * scale);
                if (frame.width !== width || frame.height !== height) {
                    frame.width = width;
                    frame.height = height;
                }
                context.drawImage(video, 0, 0, width, height);
                const pixels = context.getImageData(0, 0, width, height);
                const result = decode(pixels.data, width, height, {inversionAttempts: 'dontInvert'});
                return result ? [{rawValue: result.data}] : [];
            },
        };
    }

    camera.hidden = false;

    start.addEventListener('click', async () => {
        const attempt = ++generation;
        start.disabled = true;
        cancel.hidden = false;
        status.textContent = 'Waiting for camera permission…';
        try {
            const detector = await cameraDecoder();
            if (attempt !== generation) return;
            const media = await navigator.mediaDevices.getUserMedia({video: {facingMode: {ideal: 'environment'}}, audio: false});
            if (attempt !== generation) {
                media.getTracks().forEach(track => track.stop());
                return;
            }
            stream = media;
            video.srcObject = stream;
            video.hidden = false;
            await video.play();
            if (attempt !== generation) return;
            status.textContent = 'Hold your Trunks QR badge in view.';
            const deadline = Date.now() + 30000;
            async function scan() {
                if (attempt !== generation) return;
                if (Date.now() >= deadline) {
                    stopCamera('Scan timed out. Try again or enter your employee ID.');
                    return;
                }
                try {
                    const codes = await detector.detect(video);
                    if (attempt !== generation) return;
                    for (const code of codes) {
                        const badge = badgeFromUrl(code.rawValue);
                        if (!badge) continue;
                        stopCamera('Badge scanned. Signing in…');
                        signInWithBadge(badge);
                        return;
                    }
                    timer = setTimeout(scan, 250);
                } catch {
                    if (attempt === generation) stopCamera('Could not read the camera. Enter your employee ID.');
                }
            }
            scan();
        } catch {
            if (attempt === generation) stopCamera('Camera unavailable. Use the reader or enter your employee ID.');
        }
    });
    cancel.addEventListener('click', () => stopCamera());
    badgeEntry.form.addEventListener('submit', () => stopCamera());
    window.addEventListener('pagehide', () => stopCamera());
    document.addEventListener('visibilitychange', () => { if (document.hidden) stopCamera(); });
}

function tipCents(input) {
    const value = input.trim();
    if (!/^[0-9]{1,7}(?:\.[0-9]{1,2})?$/.test(value)) return null;
    const [dollars, cents = ''] = value.split('.');
    return Number(dollars) * 100 + Number(cents.padEnd(2, '0'));
}

function updateTipPreview(form) {
    // Earnings are recorded manually. There is intentionally no split preview.
    const output = form.querySelector('[data-tip-preview]');
    if (output) { output.textContent = ''; output.hidden = true; }
}

const tipDraftKey = 'trunks-team-clock-pending-tip';
const punchDraftKey = 'trunks-team-clock-pending-punch';
const tipDraftFields = ['tips', 'use_exception', 'submission'];

function clearTipDraft() {
    try { sessionStorage.removeItem(tipDraftKey); } catch {}
}

function clearPunchDraft() {
    try { sessionStorage.removeItem(punchDraftKey); } catch {}
}

function savePunchDraft(form, values) {
    try {
        sessionStorage.setItem(punchDraftKey, JSON.stringify({
            scope: form.dataset.clockScope,
            action: form.dataset.clockAction,
            shift: form.elements.shift.value,
            submission: values.get('submission'),
            expires: Date.now() + 180000,
        }));
    } catch {}
}

function restorePunchDraft(forms) {
    try {
        const draft = JSON.parse(sessionStorage.getItem(punchDraftKey));
        if (draft && draft.expires > Date.now() && /^[A-Za-z0-9_-]{24,64}$/.test(draft.submission)) {
            const form = Array.from(forms).find(form => !form.dataset.tipDraft &&
                draft.scope === form.dataset.clockScope && draft.action === form.dataset.clockAction &&
                draft.shift === form.elements.shift.value);
            if (form) {
                form.elements.submission.value = draft.submission;
                form.closest('details').open = true;
                return form;
            }
        }
    } catch {}
    clearPunchDraft();
    return null;
}

function saveTipDraft(form, values, submitted) {
    try {
        sessionStorage.setItem(tipDraftKey, JSON.stringify({
            scope: form.dataset.tipDraft,
            shift: form.elements.shift.value,
            expires: Date.now() + 180000,
            submitted,
            values: Object.fromEntries(tipDraftFields.map(field => [field, values.get(field) ?? ''])),
        }));
    } catch {}
}

function restoreTipDraft(form) {
    try {
        const draft = JSON.parse(sessionStorage.getItem(tipDraftKey));
        if (!draft || draft.scope !== form.dataset.tipDraft ||
            draft.shift !== form.elements.shift.value || draft.expires <= Date.now()) {
            clearTipDraft();
            return false;
        }
        for (const field of tipDraftFields) {
            const control = form.elements[field];
            if (!control || typeof draft.values[field] !== 'string') continue;
            if (control.type === 'checkbox') control.checked = draft.values[field] === 'yes';
            else control.value = draft.values[field];
        }
        form.closest('details').open = true;
        return draft.submitted === false ? 'editing' : 'submitted';
    } catch {
        clearTipDraft();
        return false;
    }
}

if (!document.querySelector('[data-tip-draft]')) clearTipDraft();

const clockForms = document.querySelectorAll('[data-clock-action]');
const recoveredPunch = restorePunchDraft(clockForms);
for (const form of clockForms) {
    const feedback = form.querySelector('[data-clock-feedback]');
    const restored = form.dataset.tipDraft && restoreTipDraft(form);
    if (restored) {
        feedback.textContent = restored === 'editing' ? 'Recovered your unsaved tip entry. Review it before confirming.'
            : 'Recovered the previous clock-out submission. Review it and confirm to check or finish saving.';
    }
    if (form === recoveredPunch) {
        feedback.textContent = 'Recovered an unconfirmed clock action. Confirm to check or finish saving.';
    }
    let pending = restored === 'submitted' ? new FormData(form) : null;
    let sending = false;
    const button = form.querySelector('button');
    const cancel = form.querySelector('[data-cancel-punch]');
    const isTipDraft = Boolean(form.dataset.tipDraft);
    const originalButtonLabel = button.textContent;
    const tipInputs = isTipDraft ? tipDraftFields
        .filter(field => field !== 'submission')
        .map(field => form.elements[field])
        .filter(Boolean) : [];
    function showPendingState() {
        for (const input of tipInputs) input.disabled = Boolean(pending);
        button.textContent = pending ? 'Retry save' : originalButtonLabel;
        if (cancel) cancel.disabled = Boolean(pending);
    }
    if (cancel) {
        cancel.hidden = false;
        cancel.addEventListener('click', () => {
            const details = form.closest('details');
            details.open = false;
            details.querySelector('summary').focus();
        });
    }
    showPendingState();
    updateTipPreview(form);
    form.addEventListener('input', () => {
        updateTipPreview(form);
        if (isTipDraft && !pending) saveTipDraft(form, new FormData(form), false);
    });

    async function send() {
        if (sending || !pending) return;
        sending = true;
        form.setAttribute('aria-busy', 'true');
        button.textContent = 'Saving…';
        button.disabled = true;
        if (cancel) cancel.disabled = true;
        feedback.textContent = 'Saving your clock action…';
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 12000);
        try {
            const response = await fetch(window.location.pathname, {
                method: 'POST',
                headers: { Accept: 'application/json' },
                body: pending,
                signal: controller.signal,
            });
            if (response.status >= 500) throw new Error('Server unavailable');
            if (response.status === 403 || response.status === 409) {
                pending = null;
                if (isTipDraft) clearTipDraft();
                else clearPunchDraft();
                feedback.textContent = 'Could not confirm the save. Check your shift after signing in again. Use the paper log if needed.';
                return;
            }
            const result = await response.json();
            if (response.ok && result.saved) {
                pending = null;
                if (isTipDraft) clearTipDraft();
                else clearPunchDraft();
                window.location.replace(result.destination);
                return;
            }
            pending = null;
            showPendingState();
            if (isTipDraft) saveTipDraft(form, new FormData(form), false);
            else clearPunchDraft();
            feedback.textContent = result.error || 'Review your shift before trying again.';
        } catch {
            feedback.textContent = 'Save unconfirmed. Keep this page open to retry when connected, or use the paper log if the outage continues.';
        } finally {
            clearTimeout(timeout);
            sending = false;
            form.removeAttribute('aria-busy');
            button.disabled = false;
            showPendingState();
        }
    }

    form.addEventListener('submit', event => {
        event.preventDefault();
        pending ??= new FormData(form);
        if (isTipDraft) saveTipDraft(form, pending, true);
        else savePunchDraft(form, pending);
        showPendingState();
        send();
    });
    window.addEventListener('online', send);
}
const teamSession = document.querySelector('[data-team-timeout]');
if (teamSession) {
    const destination = teamSession.dataset.clockDestination;
    const expires = Date.now() + Number(teamSession.dataset.teamTimeout) * 1000;
    const checkTimeout = () => {
        if (Date.now() >= expires) {
            if (teamSession.hidden) return;
            teamSession.hidden = true;
            clearTipDraft();
            clearPunchDraft();
            window.location.replace(destination);
        }
    };
    setTimeout(checkTimeout, Math.max(0, expires - Date.now()));
    document.addEventListener('visibilitychange', checkTimeout);
    window.addEventListener('pageshow', checkTimeout);
}

document.querySelector('[data-team-print]')?.addEventListener('click', () => window.print());

const scheduleEditor = document.querySelector('[data-schedule-editor]');
if (scheduleEditor) {
    const choice = scheduleEditor.querySelector('[data-schedule-choice]');
    choice.addEventListener('change', () => {
        const selected = choice.selectedOptions[0];
        scheduleEditor.elements.scheduled_shift.value = selected?.value || '';
        scheduleEditor.elements.version.value = selected?.dataset.version || '';
        scheduleEditor.elements.role.value = selected?.dataset.role || '';
        scheduleEditor.elements.started.value = selected?.dataset.started || '';
        scheduleEditor.elements.ended.value = selected?.dataset.ended || '';
    });
}
