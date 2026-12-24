/* Service worker: keeps the wall screen useful when the backend is down.
   Served by Flask at /sw.js, which fills in the version and file list, so there
   is no list to maintain by hand. Registered on the kiosk only (see core.js).

   Everything is network-first. The server is on this same machine, so the
   network costs nothing, and a deploy can never leave stale code on the wall.
   The cache is only a fallback. */
const VERSION = {{ version | tojson }};
const FILES = {{ files | tojson }};
const SHELL = "shell-" + VERSION;
const DATA = "data-v1";

// Data worth showing when stale. Deliberately absent: /api/notices, because the
// page uses its failure to detect that the backend is down, and the network
// list, which is polled every few seconds.
const DATA_PATHS = ["/api/state", "/api/weather", "/api/photos", "/api/calendar",
  "/api/family", "/api/equipment", "/api/home-facts"];
const DATA_WRITE_MS = 10 * 60 * 1000;   // go easy on the SD card
const lastWrite = {};

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL)
    .then((c) => c.addAll(FILES.map((f) => new Request(f, { cache: "reload" }))))
    .then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== SHELL && k !== DATA)
      .map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

// A wedged server accepts connections but never answers, so give up in time.
async function networkFirst(request, cacheName, key, timeout, onFresh) {
  try {
    const res = await fetch(request, { signal: AbortSignal.timeout(timeout) });
    if (res.ok) { if (onFresh) onFresh(res.clone()); return res; }
    if (res.status < 500) return res;
    throw new Error("HTTP " + res.status);
  } catch (err) {
    const hit = await (await caches.open(cacheName)).match(key);
    if (hit) return hit;
    throw err;
  }
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== location.origin) return;

  if (url.pathname === "/" || url.pathname.startsWith("/static/")) {
    event.respondWith(networkFirst(event.request, SHELL, url.pathname, 5000));
  } else if (DATA_PATHS.includes(url.pathname) && !url.search) {
    event.respondWith(networkFirst(event.request, DATA, url.pathname, 25000, (copy) => {
      if (Date.now() - (lastWrite[url.pathname] || 0) < DATA_WRITE_MS) return;
      lastWrite[url.pathname] = Date.now();
      event.waitUntil(caches.open(DATA).then((c) => c.put(url.pathname, copy)));
    }));
  }
});
