// Rete prima, copia salvata se offline: i dati restano sempre i più recenti disponibili.
const CACHE = "aste-re-v1";
self.addEventListener("install", e => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  e.respondWith(
    fetch(e.request).then(r => {
      const copia = r.clone();
      caches.open(CACHE).then(c => c.put(e.request.url.split("?")[0], copia));
      return r;
    }).catch(() => caches.match(e.request.url.split("?")[0]))
  );
});
