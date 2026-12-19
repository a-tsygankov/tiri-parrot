import { test } from "node:test";
import assert from "node:assert/strict";
import { buzz, isStandalone, parseTokenInput, WakeLockKeeper, wantsWakeLock, type WakeLockSentinelLike } from "../src/phone.js";
import type { Status } from "../src/types.js";

const TOKEN = "Abc_def-ghij1234KLmn";

test("token input accepts the bare token or the printed link, nothing else", () => {
  assert.equal(parseTokenInput(TOKEN), TOKEN);
  assert.equal(parseTokenInput(`  ${TOKEN}\n`), TOKEN);
  assert.equal(parseTokenInput(`http://192.168.1.110:8765/#token=${TOKEN}`), TOKEN);
  assert.equal(parseTokenInput(`https://bu:8443/#a=1&token=${TOKEN}`), TOKEN);
  assert.equal(parseTokenInput("short"), null);
  assert.equal(parseTokenInput("http://host/?token=" + TOKEN), null, "query strings would reach server logs");
  assert.equal(parseTokenInput("#token=has spaces in it ok"), null);
  assert.equal(parseTokenInput(""), null);
});

function st(safety: string, preflight: number | null = null, rearm: number | null = null): Status {
  return { safety: { state: safety }, session: { preflight_deadline_s: preflight }, behavior: { rearm_pending_s: rearm } } as unknown as Status;
}

test("screen stays on only while the robot may move or waits for the hold", () => {
  assert.equal(wantsWakeLock(null), false);
  assert.equal(wantsWakeLock(st("idle")), false);
  assert.equal(wantsWakeLock(st("latched")), false);
  assert.equal(wantsWakeLock(st("armed")), true);
  assert.equal(wantsWakeLock(st("idle", 8)), true);
  assert.equal(wantsWakeLock(st("latched", null, 6)), true);
});

test("standalone detection covers display-mode and iOS navigator.standalone", () => {
  assert.equal(isStandalone({}), false);
  assert.equal(isStandalone({ matchMedia: () => ({ matches: true }) }), true);
  assert.equal(isStandalone({ matchMedia: () => ({ matches: false }), navigator: { standalone: true } }), true);
  assert.equal(isStandalone({ matchMedia: () => ({ matches: false }), navigator: {} }), false);
});

class FakeSentinel implements WakeLockSentinelLike {
  released = false;
  private fns: Array<() => void> = [];
  async release(): Promise<void> { this.released = true; this.fns.forEach((f) => f()); }
  addEventListener(_t: "release", fn: () => void): void { this.fns.push(fn); }
  browserDrops(): void { this.fns.forEach((f) => f()); }
}

const tick = () => new Promise((r) => setImmediate(r));

test("wake lock is requested once, released on demand and re-requested after the browser drops it", async () => {
  const made: FakeSentinel[] = [];
  const keeper = new WakeLockKeeper({ request: async () => { const s = new FakeSentinel(); made.push(s); return s; } });
  keeper.want(true);
  keeper.want(true);
  await tick();
  assert.equal(made.length, 1);
  assert.equal(keeper.active, true);
  made[0]!.browserDrops(); // page hidden
  assert.equal(keeper.active, false);
  keeper.want(true);
  await tick();
  assert.equal(made.length, 2);
  keeper.want(false);
  assert.equal(made[1]!.released, true);
  assert.equal(keeper.active, false);
});

test("a lock granted after the app stopped wanting it is given back", async () => {
  let s: FakeSentinel | null = null;
  const keeper = new WakeLockKeeper({ request: async () => (s = new FakeSentinel()) });
  keeper.want(true);
  keeper.want(false);
  await tick();
  assert.equal((s as FakeSentinel | null)?.released, true);
  assert.equal(keeper.active, false);
});

test("missing or refusing wake lock APIs are harmless", async () => {
  new WakeLockKeeper(undefined).want(true);
  const keeper = new WakeLockKeeper({ request: () => Promise.reject(new Error("NotAllowedError")) });
  keeper.want(true);
  await tick();
  assert.equal(keeper.active, false);
});

test("buzz ignores browsers without vibration or that throw", () => {
  const calls: unknown[] = [];
  buzz({ vibrate: (p) => { calls.push(p); return true; } }, 15);
  buzz(undefined, 15);
  buzz({}, 15);
  buzz({ vibrate: () => { throw new Error("blocked"); } }, 15);
  assert.deepEqual(calls, [15]);
});
