// Only a generic offline notice is cached. Staff pages, credentials, scans,
// API responses, reports, and mutations always use the network.
const CACHE = 'trunks-offline-v1-' + self.registration.scope;
const OFFLINE = '/staff-app/offline.html';
self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(async cache => {
    const response = await fetch(OFFLINE, {cache: 'reload'});
    if (!response.ok) throw new Error('Offline notice unavailable');
    await cache.put(OFFLINE, response);
  }));
});
// Let existing windows finish naturally; never force activation or reload.
self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET' || event.request.mode !== 'navigate' ||
      url.origin !== self.location.origin ||
      !['/clock', '/api/staff/team/clock', '/api/staff/owner/console'].includes(url.pathname)) return;
  event.respondWith(fetch(event.request).then(async response => {
    if (response.status < 500) return response;
    return (await caches.match(OFFLINE, {cacheName: CACHE})) || response;
  }).catch(async () => (await caches.match(OFFLINE, {cacheName: CACHE})) || Response.error()));
});
