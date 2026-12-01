const countdown = document.querySelector('.countdown');
if (countdown) {
  const start = Date.parse(countdown.dataset.start);
  const end = Date.parse(countdown.dataset.end);
  function refreshCountdown() {
    const now = Date.now();
    const minutes = Math.ceil((start - now) / 60000);
    const hours = Math.ceil(minutes / 60);
    countdown.textContent = now >= end ? 'This event has ended' :
      now >= start ? 'Happening now' :
      hours > 24 ? 'Starts in ' + Math.ceil(hours / 24) + ' days' :
      minutes === 1 ? 'Starts in 1 minute' :
      minutes <= 60 ? 'Starts in ' + minutes + ' minutes' : 'Starts in ' + hours + ' hours';
    setTimeout(refreshCountdown, 60000 - now % 60000);
  }
  refreshCountdown();
}

const share = document.querySelector('[data-share]');
if (share && navigator.clipboard) {
  share.hidden = false;
  share.addEventListener('click', async () => {
    const status = document.querySelector('#share-status');
    try {
      await navigator.clipboard.writeText(share.dataset.share);
      status.textContent = 'Event link copied.';
    } catch {
      status.textContent = share.dataset.share;
    }
  });
}

const group = document.querySelector('[data-group-form]');
group?.addEventListener('input', () => {
  const csrf = group.elements.csrf.value;
  navigator.sendBeacon('/activity/group-start', new URLSearchParams({csrf}));
}, {once:true});
