(() => {
  const links = [...document.querySelectorAll('[data-night-photo]')];
  links.forEach(link => {
    const thumbnail = link.querySelector('img');
    const originalLabel = link.getAttribute('aria-label');
    const fallback = document.createElement('span');
    fallback.className = 'night-photo-unavailable';
    fallback.textContent = 'Photo unavailable · View photo';
    fallback.setAttribute('aria-hidden', 'true');
    fallback.hidden = true;
    link.append(fallback);
    function unavailable() {
      thumbnail.style.visibility = 'hidden';
      fallback.hidden = false;
      link.setAttribute('aria-label', [link.dataset.caption, fallback.textContent].filter(Boolean).join(' ') + '. ' + thumbnail.alt);
    }
    thumbnail.addEventListener('error', unavailable);
    thumbnail.addEventListener('load', () => {
      thumbnail.style.visibility = '';
      fallback.hidden = true;
      if (originalLabel === null) link.removeAttribute('aria-label');
      else link.setAttribute('aria-label', originalLabel);
    });
    if (thumbnail.complete && thumbnail.currentSrc && !thumbnail.naturalWidth) unavailable();
  });
  const dialog = document.querySelector('.night-viewer');
  if (!dialog || !dialog.showModal) return;
  const image = dialog.querySelector('[data-photo-full]');
  const feedback = document.createElement('div');
  feedback.className = 'night-photo-feedback';
  feedback.hidden = true;
  const status = document.createElement('p');
  status.setAttribute('data-photo-status', '');
  status.setAttribute('role', 'status');
  const retry = document.createElement('button');
  retry.type = 'button';
  retry.textContent = 'Try again';
  retry.setAttribute('data-photo-retry', '');
  feedback.append(status, retry);
  image.parentElement.append(feedback);
  let current = 0, opener, touchX, loadTimeout;
  const visibleLinks = () => [...document.querySelectorAll('[data-night-photo]:not([hidden])')];
  function unavailable() {
    clearTimeout(loadTimeout);
    status.textContent = 'Photo unavailable. Try again or view another photo.';
    feedback.hidden = false;
    retry.hidden = false;
    image.setAttribute('data-photo-pending', '');
  }
  image.addEventListener('error', unavailable);
  image.addEventListener('load', () => {
    if (!image.naturalWidth) return;
    clearTimeout(loadTimeout);
    feedback.hidden = true;
    image.removeAttribute('data-photo-pending');
  });
  function display(index, retrying = false) {
    clearTimeout(loadTimeout);
    const available = visibleLinks();
    if (!available.length) return;
    current = (index + available.length) % available.length;
    const link = available[current];
    feedback.hidden = false;
    retry.hidden = true;
    status.textContent = 'Loading photo…';
    image.setAttribute('data-photo-pending', '');
    image.alt = link.querySelector('img').alt;
    const source = new URL(link.href);
    if (retrying) source.searchParams.set('photo_retry', Date.now());
    loadTimeout = setTimeout(unavailable, 12000);
    image.src = source.href;
    dialog.querySelector('[data-photo-caption]').textContent = link.dataset.caption;
    dialog.querySelector('[data-photo-count]').textContent = `${current + 1} / ${available.length}`;
  }
  retry.addEventListener('click', () => display(current, true));
  links.forEach(link => link.addEventListener('click', event => {
    event.preventDefault(); opener = link; display(visibleLinks().indexOf(link));
    dialog.showModal(); document.documentElement.classList.add('night-viewer-open');
    dialog.querySelector('[data-photo-close]').focus();
  }));
  dialog.querySelector('[data-photo-close]').addEventListener('click', () => dialog.close());
  dialog.querySelector('[data-photo-prev]').addEventListener('click', () => display(current - 1));
  dialog.querySelector('[data-photo-next]').addEventListener('click', () => display(current + 1));
  dialog.addEventListener('keydown', event => {
    if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      event.preventDefault(); display(current + (event.key === 'ArrowRight' ? 1 : -1));
    }
  });
  dialog.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });
  image.addEventListener('touchstart', event => { touchX = event.changedTouches[0].clientX; }, {passive: true});
  image.addEventListener('touchend', event => {
    const distance = event.changedTouches[0].clientX - touchX;
    if (Math.abs(distance) > 50) display(current + (distance < 0 ? 1 : -1));
  }, {passive: true});
  dialog.addEventListener('close', () => {
    clearTimeout(loadTimeout);
    document.documentElement.classList.remove('night-viewer-open'); opener?.focus();
  });
})();
