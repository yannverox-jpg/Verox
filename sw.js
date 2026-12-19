/* Verox PWA: network-only to avoid caching private dashboard data or API responses. */
self.addEventListener('install', event => { self.skipWaiting(); });
self.addEventListener('activate', event => { event.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET' || new URL(request.url).origin !== self.location.origin) return;
  // Do not cache authenticated HTML, API responses, or user data.
  event.respondWith(fetch(request));
});
