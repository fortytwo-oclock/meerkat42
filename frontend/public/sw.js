// OpenMeerkat Control Plane PWA Service Worker
// Network-first strategy so live telemetry and alerts are never stale,
// with lightweight caching of manifest/icons and clean offline fallback.

const CACHE_NAME = "openmeerkat-pwa-v1";
const PRECACHE_ASSETS = [
  "/manifest.webmanifest",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/icons/apple-touch-icon.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(PRECACHE_ASSETS)).catch(() => undefined)
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);

  // Never intercept API or WebSocket endpoints
  if (url.pathname.startsWith("/api/")) return;

  // Cache-first for static PWA icons & manifest
  if (url.pathname.startsWith("/icons/") || url.pathname === "/manifest.webmanifest") {
    event.respondWith(
      caches.match(request).then(
        (cached) =>
          cached ||
          fetch(request).then((resp) => {
            if (resp.ok) {
              const copy = resp.clone();
              caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
            }
            return resp;
          })
      )
    );
    return;
  }

  // Network-first for HTML navigations so the dashboard stays fresh
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).catch(
        () =>
          new Response(
            "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>OpenMeerkat Offline</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#090d16;color:#f8fafc;font-family:system-ui,sans-serif;padding:24px;text-align:center}.card{max-width:420px;border:1px solid #1e293b;border-radius:14px;padding:24px;background:#0f172a}button{margin-top:16px;padding:10px 18px;border-radius:8px;border:0;background:#10b981;color:#052e16;font-weight:600;cursor:pointer}</style></head><body><div class='card'><h2>OpenMeerkat is offline</h2><p style='color:#94a3b8;font-size:14px'>Reconnect to Wi-Fi or mobile data to resume live fleet telemetry and alerts.</p><button onclick='location.reload()'>Retry</button></div></body></html>",
            { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } }
          )
      )
    );
  }
});
