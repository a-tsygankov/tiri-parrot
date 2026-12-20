import { test } from "node:test";
import assert from "node:assert/strict";
import { checkUiVersion, compareVersions, differs, releaseId, updateNotice, type NoticeInput } from "../src/update.js";

const BASE = "https://bu.local:8443/";
const current = { ui: "0.2.0", build: "aaaaaaa1111" };

function fetcherReturning(body: unknown, ok = true) {
  const calls: { url: string; init: RequestInit }[] = [];
  const f = async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    return { ok, json: async () => body };
  };
  return { f, calls };
}

test("the version check is network-only, same-origin and cache-busted", async () => {
  const { f, calls } = fetcherReturning({ ui: "0.2.0", build: "aaaaaaa1111" });
  const r = await checkUiVersion(current, "/version.json", f, BASE);
  assert.equal(r.status, "current");
  assert.equal(calls[0]!.init.cache, "no-store");
  assert.equal(calls[0]!.init.credentials, "same-origin");
  const url = new URL(calls[0]!.url);
  assert.equal(url.origin + url.pathname, "https://bu.local:8443/version.json");
  assert.ok(url.searchParams.has("_version_check"));
});

test("a different version or build is an update, including a rollback", async () => {
  assert.equal((await checkUiVersion(current, "/version.json", fetcherReturning({ ui: "0.3.0" }).f, BASE)).status, "update");
  assert.equal((await checkUiVersion(current, "/version.json", fetcherReturning({ ui: "0.2.0", build: "bbb" }).f, BASE)).status, "update");
  assert.equal((await checkUiVersion(current, "/version.json", fetcherReturning({ ui: "0.1.0", build: "ccc" }).f, BASE)).status, "update");
  assert.equal(differs({ ui: "1.0.0" }, { ui: "1.0.0", build: "x" }), false);
});

test("failed, offline or malformed checks are unavailable, never an update", async () => {
  assert.equal((await checkUiVersion(current, "/version.json", fetcherReturning({}, false).f, BASE)).status, "unavailable");
  assert.equal((await checkUiVersion(current, "/version.json", fetcherReturning({ ui: 3 }).f, BASE)).status, "unavailable");
  assert.equal((await checkUiVersion(current, "/version.json", fetcherReturning(null).f, BASE)).status, "unavailable");
  const offline = async () => { throw new TypeError("offline"); };
  assert.equal((await checkUiVersion(current, "/version.json", offline, BASE)).status, "unavailable");
});

test("versions compare numerically", () => {
  assert.equal(compareVersions("0.10.0", "0.9.9"), 1);
  assert.equal(compareVersions("1.0", "1.0.0"), 0);
  assert.equal(compareVersions("0.1.0", "0.2.0"), -1);
});

const base: NoticeInput = {
  current, remote: null, workerWaiting: false, attempted: null, mayMove: false, hasDraft: false, confirming: false,
};

test("no notice when nothing changed", () => {
  assert.equal(updateNotice(base), null);
});

test("a newer deployed UI or a waiting worker offers Reload", () => {
  const n = updateNotice({ ...base, remote: { ui: "0.3.0", build: "bbbbbbbb" } })!;
  assert.equal(n.button, "reload");
  assert.match(n.text, /UI 0\.3\.0 \(bbbbbbb\) is available/);
  assert.equal(updateNotice({ ...base, workerWaiting: true })!.button, "reload");
});

test("a rollback is named as one", () => {
  assert.match(updateNotice({ ...base, remote: { ui: "0.1.0", build: "c" } })!.text, /rollback/);
});

test("Reload is held back while the robot may move", () => {
  const n = updateNotice({ ...base, remote: { ui: "0.3.0" }, mayMove: true })!;
  assert.equal(n.button, "blocked");
  assert.match(n.text, /Stop play to update/);
});

test("a typed token link is not discarded without a second tap", () => {
  assert.equal(updateNotice({ ...base, remote: { ui: "0.3.0" }, hasDraft: true })!.button, "confirm");
  const second = updateNotice({ ...base, remote: { ui: "0.3.0" }, hasDraft: true, confirming: true })!;
  assert.equal(second.button, "reload");
  assert.match(second.text, /clears the link you typed/);
});

test("a reload that did not change the build is not offered again", () => {
  const remote = { ui: "0.3.0", build: "bbb" };
  const n = updateNotice({ ...base, remote, attempted: releaseId(remote) })!;
  assert.equal(n.button, "none");
  assert.match(n.text, /Close the app completely/);
  // A later, different release is offered normally.
  assert.equal(updateNotice({ ...base, remote: { ui: "0.4.0" }, attempted: releaseId(remote) })!.button, "reload");
});

test("a hung version request is aborted and counts as unavailable", async () => {
  const { CHECK_TIMEOUT_MS } = await import("../src/update.js");
  assert.equal(CHECK_TIMEOUT_MS, 5000);
  let signal: AbortSignal | undefined;
  const hung = (_url: string, init: RequestInit) => {
    signal = init.signal ?? undefined;
    return new Promise<never>((_, reject) => init.signal?.addEventListener("abort", () => reject(new Error("aborted"))));
  };
  const realSetTimeout = globalThis.setTimeout;
  (globalThis as { setTimeout: unknown }).setTimeout = (fn: () => void) => realSetTimeout(fn, 1);
  try {
    assert.equal((await checkUiVersion(current, "/version.json", hung, BASE)).status, "unavailable");
  } finally {
    globalThis.setTimeout = realSetTimeout;
  }
  assert.ok(signal?.aborted);
});
