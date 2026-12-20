// Service worker for the control app. A classic script (no imports) so every
// phone browser can run it.
//
// Safety rule: only the static app shell is cached. Nothing under /api/ (status,
// STOP, arming, the WebSocket, video, sounds) ever goes through the cache, so an
// offline launch shows the shell with "offline" and every control disabled. It
// can never replay a command or show an old status as live. The deployed-version
// manifest (/version.json) is never cached either.
//
// Updates follow the shared default (a-tsygankov/tools skills/pwa-reference/UPDATE.md):
// each release precaches into its own cache at install and then waits; the page
// offers a reload, and only a {type: "SKIP_WAITING"} message from that tap
// activates the new worker. Activation removes this app's older caches only.

/** Replaced with "<ui version>+<build>" by tools/stamp.mjs --finish. */
const RELEASE = "__TIRI_RELEASE__";
const CACHE_PREFIX = "tiri-shell-";
const SHELL_CACHE = CACHE_PREFIX + RELEASE;
const SHELL = [
  "/",
  "/styles.css",
  "/manifest.webmanifest",
  "/dist/main.js",
  "/dist/api.js",
  "/dist/build-info.js",
  "/dist/deadman.js",
  "/dist/format.js",
  "/dist/phone.js",
  "/dist/types.js",
  "/dist/update.js",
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
  if (p.startsWith("/api/") || p === "/sw.js" || p.endsWith("/version.json")) return false;
  return p === "/" || p === "/index.html" || SHELL.includes(p) || p.startsWith("/dist/") || p.startsWith("/icons/");
}

/**
 * Network first, so an online launch always gets the deployed files. Responses are
 * not written back: the cache holds exactly the release this worker installed,
 * which is what an offline launch gets.
 */
async function networkFirst(request: Request): Promise<Response> {
  const key = new URL(request.url).pathname === "/index.html" || request.mode === "navigate" ? "/" : request;
  try {
    return await Promise.race([
      fetch(request, { cache: "no-cache" }),
      new Promise<never>((_, reject) => setTimeout(() => reject(new Error("timeout")), NETWORK_TIMEOUT_MS)),
    ]);
  } catch (err) {
    const cache = await caches.open(SHELL_CACHE);
    const cached = await cache.match(key);
    if (cached) return cached;
    throw err;
  }
}

worker.addEventListener("install", (event) => {
  // Atomic: if any file fails, the install fails and this release is never offered.
  // The server sends static files with Cache-Control: no-cache, so addAll revalidates.
  // No skipWaiting() here; the page offers a reload.
  event.waitUntil(caches.open(SHELL_CACHE).then((c) => c.addAll(SHELL)));
});

worker.addEventListener("message", (event) => {
  const data = (event as ExtendableMessageEvent).data as { type?: unknown } | null;
  if (data && data.type === "SKIP_WAITING") void worker.skipWaiting();
});

worker.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) {
      if (name.startsWith(CACHE_PREFIX) && name !== SHELL_CACHE) await caches.delete(name);
    }
    await worker.clients.claim();
  })());
});

worker.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (!isShellRequest(event.request.method, url, worker.location.origin)) return; // straight to the network
  event.respondWith(networkFirst(event.request));
});
