// Runs the compiled service worker (dist/sw.js) in a sandbox with fake caches
// and fetch, and checks the safety rule: nothing under /api/ is ever cached or
// answered from the cache.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const SW_PATH = fileURLToPath(new URL("../../dist/sw.js", import.meta.url));
const ORIGIN = "https://bu.local:8443";
const STAMP = JSON.parse(readFileSync(fileURLToPath(new URL("../../dist/version.json", import.meta.url)), "utf8")) as { ui: string; build: string };
const CACHE = `tiri-shell-${STAMP.ui}+${STAMP.build}`;

type Listener = (ev: unknown) => void;

function loadWorker(fetchImpl: (req: unknown) => Promise<Response>) {
  const listeners = new Map<string, Listener>();
  let skipped = 0;
  const store = new Map<string, Map<string, Response>>();
  const keyOf = (k: unknown) => (typeof k === "string" ? k : new URL((k as Request).url).pathname);
  const caches = {
    async open(name: string) {
      if (!store.has(name)) store.set(name, new Map());
      const c = store.get(name)!;
      return {
        async addAll(paths: string[]) { for (const p of paths) c.set(p, new Response(`shell ${p}`)); },
        async put(k: unknown, r: Response) { c.set(keyOf(k), r); },
        async match(k: unknown) { return c.get(keyOf(k))?.clone(); },
      };
    },
    async keys() { return [...store.keys()]; },
    async delete(name: string) { return store.delete(name); },
  };
  const self = {
    location: { origin: ORIGIN },
    clients: { claim: async () => {} },
    skipWaiting: async () => { skipped += 1; },
    addEventListener: (type: string, fn: Listener) => listeners.set(type, fn),
  };
  const ctx = vm.createContext({ self, caches, fetch: fetchImpl, URL, Request, Response, Promise, setTimeout, Error });
  vm.runInContext(readFileSync(SW_PATH, "utf8"), ctx, { filename: "sw.js" });

  async function lifecycle(type: string) {
    let done: Promise<unknown> = Promise.resolve();
    listeners.get(type)!({ waitUntil: (p: Promise<unknown>) => { done = p; } });
    await done;
  }
  /** Returns null when the worker leaves the request to the network. */
  async function request(path: string, init: { method?: string; mode?: string; origin?: string } = {}): Promise<Response | null> {
    const req = { url: (init.origin ?? ORIGIN) + path, method: init.method ?? "GET", mode: init.mode ?? "cors" };
    let answer: Promise<Response> | null = null;
    listeners.get("fetch")!({ request: req, respondWith: (p: Promise<Response>) => { answer = p; } });
    return answer as Promise<Response> | null;
  }
  function message(data: unknown): void {
    listeners.get("message")!({ data });
  }
  return { lifecycle, request, message, store, skipped: () => skipped };
}

test("API, WebSocket, video, sound and STOP requests bypass the worker entirely", async () => {
  const w = loadWorker(async () => new Response("net"));
  await w.lifecycle("install");
  for (const path of ["/api/v1/status", "/api/v1/ws", "/api/v1/video.mjpeg", "/api/v1/sounds/chirp-1.wav", "/api/v1/events?limit=50"]) {
    assert.equal(await w.request(path), null, path);
  }
  assert.equal(await w.request("/api/v1/stop", { method: "POST" }), null);
  assert.equal(await w.request("/api/v1/session", { method: "POST" }), null);
  assert.equal(await w.request("/sw.js"), null);
  assert.equal(await w.request("/version.json"), null);
  assert.equal(await w.request("/dist/version.json"), null);
  assert.equal(await w.request("/dist/main.js", { origin: "https://elsewhere" }), null);
  const cached = [...w.store.get(CACHE)!.keys()];
  assert.ok(cached.every((k) => !k.startsWith("/api/")), cached.join(","));
});

test("shell files come from the network when it answers and from this release's precache when it does not", async () => {
  let online = true;
  const w = loadWorker(async () => {
    if (!online) throw new TypeError("offline");
    return new Response("fresh", { status: 200 });
  });
  await w.lifecycle("install");
  await w.lifecycle("activate");
  assert.equal(await (await w.request("/dist/main.js"))!.text(), "fresh");
  online = false;
  // Network answers are not written back, so offline gets exactly the installed release.
  assert.equal(await (await w.request("/dist/main.js"))!.text(), "shell /dist/main.js");
  assert.equal(await (await w.request("/", { mode: "navigate" }))!.text(), "shell /");
});

test("activation drops this app's older caches and leaves other caches alone", async () => {
  const w = loadWorker(async () => new Response("x"));
  w.store.set("tiri-shell-v1", new Map());
  w.store.set("tiri-shell-0.1.0+abc", new Map());
  w.store.set("other-app-cache", new Map());
  await w.lifecycle("install");
  await w.lifecycle("activate");
  assert.deepEqual([...w.store.keys()].sort(), [CACHE, "other-app-cache"].sort());
});

test("the release is stamped into the worker and names its cache", () => {
  const sw = readFileSync(SW_PATH, "utf8");
  assert.ok(!sw.includes("__TIRI_RELEASE__"), "placeholder left in dist/sw.js");
  assert.match(STAMP.ui, /^\d+\.\d+\.\d+$/);
});

test("a new worker waits after install and activates only on a SKIP_WAITING message", async () => {
  const w = loadWorker(async () => new Response("x"));
  await w.lifecycle("install");
  assert.equal(w.skipped(), 0);
  w.message({ type: "something-else" });
  w.message(null);
  assert.equal(w.skipped(), 0);
  w.message({ type: "SKIP_WAITING" });
  assert.equal(w.skipped(), 1);
});
