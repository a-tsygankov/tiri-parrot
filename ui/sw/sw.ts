// Service worker for the control app. A classic script (no imports) so every
// phone browser can run it.
//
// Safety rule: only the static app shell is cached. Nothing under /api/ (status,
// STOP, arming, the WebSocket, video, sounds) ever goes through the cache, so an
// offline launch shows the shell with "offline" and every control disabled. It
// can never replay a command or show an old status as live.

const SHELL_CACHE = "tiri-shell-v1";
const SHELL = [
  "/",
  "/styles.css",
  "/manifest.webmanifest",
  "/dist/main.js",
  "/dist/api.js",
  "/dist/deadman.js",
  "/dist/format.js",
  "/dist/phone.js",
  "/dist/types.js",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/icons/maskable-512.png",
  "/icons/apple-touch-icon.png",
];
const NETWORK_TIMEOUT_MS = 3000;

const worker = self as unknown as ServiceWorkerGlobalScope;

/** True only for same-origin GETs of static shell files. */
function isShellRequest(method: string, url: URL, origin: string): boolean {
  if (method !== "GET" || url.origin !== origin) return false;
  const p = url.pathname;
  if (p.startsWith("/api/") || p === "/sw.js") return false;
  return p === "/" || p === "/index.html" || SHELL.includes(p) || p.startsWith("/dist/") || p.startsWith("/icons/");
}

async function networkFirst(request: Request): Promise<Response> {
  const cache = await caches.open(SHELL_CACHE);
  const key = new URL(request.url).pathname === "/index.html" || request.mode === "navigate" ? "/" : request;
  try {
    const response = await Promise.race([
      fetch(request, { cache: "no-cache" }),
      new Promise<never>((_, reject) => setTimeout(() => reject(new Error("timeout")), NETWORK_TIMEOUT_MS)),
    ]);
    if (response.ok) await cache.put(key, response.clone());
    return response;
  } catch (err) {
    const cached = await cache.match(key);
    if (cached) return cached;
    throw err;
  }
}

worker.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL_CACHE).then((c) => c.addAll(SHELL)).then(() => worker.skipWaiting()));
});

worker.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) {
      if (name !== SHELL_CACHE) await caches.delete(name);
    }
    await worker.clients.claim();
  })());
});

worker.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (!isShellRequest(event.request.method, url, worker.location.origin)) return; // straight to the network
  event.respondWith(networkFirst(event.request));
});
