(() => {
  const kiosk = location.hostname === '127.0.0.1' && location.pathname === '/clock';
  const owner = location.pathname === '/api/staff/owner/console';
  const name = kiosk ? 'Trunks NFC Kiosk' : owner ? 'Trunks Owner Console' : 'Trunks Team Clock';
  const button = document.querySelector('#staff-install');
  const status = document.querySelector('#staff-app-status');
  const fullscreen = document.querySelector('#staff-fullscreen');
  if (!button || !status) return;
  document.querySelector('#staff-app-name').textContent = name + ' opens in its own window from your Dock or home screen.';
  button.textContent = 'Install ' + name;
  document.querySelector('#staff-kiosk-help').hidden = !kiosk;
  let prompt;
  const installed = () => matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    prompt = event;
    button.hidden = installed();
  });
  window.addEventListener('appinstalled', () => {
    prompt = null;
    button.hidden = true;
    status.textContent = name + ' installed. Open it from your apps.';
  });
  button.addEventListener('click', async () => {
    if (!prompt) return;
    const pending = prompt;
    prompt = null;
    button.hidden = true;
    try { await pending.prompt(); await pending.userChoice; }
    catch { status.textContent = 'Open the browser menu to install this app.'; }
  });
  if (kiosk && document.fullscreenEnabled) {
    fullscreen.hidden = false;
    fullscreen.addEventListener('click', async () => {
      try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await document.documentElement.requestFullscreen();
      } catch { status.textContent = 'Use the browser full screen option.'; }
    });
    document.addEventListener('fullscreenchange', () => {
      fullscreen.textContent = document.fullscreenElement ? 'Exit full screen' : 'Enter full screen';
    });
  }
  const connectivity = () => {
    status.textContent = navigator.onLine ? '' : 'You are offline. Changes need a connection. Check your timecard before retrying a punch.';
  };
  window.addEventListener('online', connectivity);
  window.addEventListener('offline', connectivity);
  connectivity();
  if ('serviceWorker' in navigator && window.isSecureContext) {
    const scope = kiosk ? '/' : owner ? '/api/staff/owner/' : '/api/staff/team/';
    navigator.serviceWorker.register('/staff-app/sw.js', {scope, updateViaCache: 'none'}).then(registration => {
      const updateReady = () => {
        if (registration.waiting && navigator.serviceWorker.controller) {
          status.textContent = 'An app update is ready. Finish your work, then close all Trunks app windows and reopen.';
        }
      };
      updateReady();
      registration.addEventListener('updatefound', () => {
        registration.installing?.addEventListener('statechange', updateReady);
      });
    }).catch(() => {
      status.textContent = 'App offline help is unavailable. You can continue while connected.';
    });
  }
})();
