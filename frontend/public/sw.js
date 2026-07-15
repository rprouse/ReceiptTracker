const CACHE = "receipt-shell-v2";
const SHELL = ["/", "/manifest.webmanifest"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)));
  self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) =>
        Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  // Never cache API or health; always go to network.
  if (url.pathname.startsWith("/api") || url.pathname === "/health") return;
  if (event.request.method !== "GET") return;

  // Navigations (the HTML shell) are network-first: after a redeploy the new
  // index.html references freshly hashed asset filenames, so a cache-first shell
  // would keep pointing at deleted assets (blank page + 404s). Fall back to the
  // cached shell only when the network is unavailable (offline installability).
  if (event.request.mode === "navigate") {
    event.respondWith(
      fetch(event.request)
        .then((res) => {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put("/", copy));
          return res;
        })
        .catch(() => caches.match("/")),
    );
    return;
  }

  // Other GETs (hashed, immutable assets) are cache-first, then network.
  event.respondWith(caches.match(event.request).then((hit) => hit || fetch(event.request)));
});
