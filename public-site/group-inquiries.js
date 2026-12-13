(() => {
  const form = document.querySelector('#group-inquiry-form');
  if (new URLSearchParams(location.search).get('occasion') === 'birthday') {
    const heading = document.querySelector('main h2');
    if (heading) heading.textContent = 'Plan a birthday celebration';
    if (form && !form.elements.note.value) form.elements.note.value = 'Birthday celebration';
  }
  if (!form || !window.crypto?.randomUUID) return;
  const status = document.querySelector('#group-inquiry-status');
  let submissionId = crypto.randomUUID();
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const button = form.querySelector('[type=submit]');
    button.disabled = true;
    status.textContent = 'Sending your inquiry…';
    const fields = new FormData(form);
    const body = Object.fromEntries(fields.entries());
    body.submission_id = submissionId;
    body.guests = Number(body.guests);
    try {
      const response = await fetch(form.action, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body), signal: AbortSignal.timeout(12000),
      });
      const result = await response.json();
      if (!response.ok || !result.received) throw new Error(result.error || 'Please try again.');
      form.reset();
      submissionId = crypto.randomUUID();
      status.textContent = 'Inquiry sent. The Trunks team can follow up by email.';
    } catch (error) {
      status.textContent = error.message || 'We could not confirm delivery. Please call the bar.';
    } finally {
      button.disabled = false;
    }
  });
})();
