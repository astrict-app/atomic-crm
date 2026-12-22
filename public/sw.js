// This app no longer uses a service worker: it served the cached app to users
// whose Astrict session had expired, so they never reached the sign-in page.
// This file replaces the worker that browsers already installed, then removes it.
self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const cacheNames = await caches.keys();
      await Promise.all(cacheNames.map((name) => caches.delete(name)));
      const windows = await self.clients.matchAll({ type: "window" });
      await self.registration.unregister();
      // Not awaited: the navigation itself can wait for this activation to end
      windows.forEach((client) => client.navigate(client.url));
    })(),
  );
});
