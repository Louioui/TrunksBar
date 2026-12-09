(() => {
  const links = [...document.querySelectorAll('[data-night-photo]')];
  const dialog = document.querySelector('.night-viewer');
  if (!dialog || !dialog.showModal) return;
  const image = dialog.querySelector('[data-photo-full]');
  let current = 0, opener, touchX;
  function display(index) {
    current = (index + links.length) % links.length;
    const link = links[current];
    image.src = link.href;
    image.alt = link.querySelector('img').alt;
    dialog.querySelector('[data-photo-caption]').textContent = link.dataset.caption;
    dialog.querySelector('[data-photo-count]').textContent = `${current + 1} / ${links.length}`;
  }
  links.forEach((link, index) => link.addEventListener('click', event => {
    event.preventDefault(); opener = link; display(index);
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
    document.documentElement.classList.remove('night-viewer-open'); opener?.focus();
  });
})();
