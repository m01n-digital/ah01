const CACHE_NAME = "ah01-web-shell-v2";
const SHELL_ASSETS = [
  "/",
  "/assets/style.css?v=2",
  "/assets/app.js?v=2",
  "/assets/icon.svg?v=2",
  "/assets/icon-192.png?v=2",
  "/assets/icon-512.png?v=2",
  "/manifest.webmanifest"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(SHELL_ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys
          .filter((key) => key.startsWith("ah01-web-shell-") && key !== CACHE_NAME)
          .map((key) => caches.delete(key))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") {
    return;
  }

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }

  // Never cache API endpoints: always network-only.
  if (url.pathname.startsWith("/api/")) {
    return;
  }

  const isNavigation = request.mode === "navigate" || url.pathname === "/";
  const isShellAsset =
    isNavigation ||
    url.pathname === "/manifest.webmanifest" ||
    url.pathname.startsWith("/assets/");

  if (!isShellAsset) {
    return;
  }

  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response && response.ok && response.type === "basic") {
          const clone = response.clone();
          caches.open(CACHE_NAME).then((cache) => {
            cache.put(isNavigation ? "/" : request, clone);
          });
        }
        return response;
      })
      .catch(() => caches.match(isNavigation ? "/" : request))
  );
});
