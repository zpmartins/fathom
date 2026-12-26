// Fathom 0.1.0 installed a service worker for offline phone capture. Fathom
// now serves this computer only (ADR-0017), so this worker only undoes that:
// it deletes what the old one kept, unregisters itself and reloads open tabs
// so they load straight from Fathom again.

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.map((k) => caches.delete(k))))
      .then(() => self.registration.unregister())
      .then(() => self.clients.matchAll({ type: "window" }))
      .then((tabs) => Promise.all(tabs.map((t) => t.navigate(t.url).catch(() => undefined)))),
  );
});
