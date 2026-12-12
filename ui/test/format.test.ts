import { test } from "node:test";
import assert from "node:assert/strict";
import {
  batteryLevel, canArm, describeEvent, describeReason, describeState, fmtDuration, fmtNumber,
  interlockViews, isStale, takeTokenFromHash, wsUrl,
} from "../src/format.js";
import type { Status } from "../src/types.js";

test("stop reasons read in plain words and unknown codes pass through", () => {
  assert.equal(describeReason("emergency-stop"), "Stopped by the owner");
  assert.equal(describeReason("catch-envelope"), "Cat inside the catch envelope");
  assert.equal(describeReason("brand-new-reason"), "brand-new-reason");
  assert.equal(describeReason(null), "");
});

test("behavior states from play.py map to labels; unknown states are shown verbatim", () => {
  for (const s of ["idle", "invite", "observe", "retreat", "pause", "freeze", "caught", "cooldown", "ended", "fault", "preflight"]) {
    assert.notEqual(describeState(s), "");
  }
  assert.equal(describeState("stalking"), "stalking");
});

test("battery levels use the 30 % floor", () => {
  assert.equal(batteryLevel(null), "unknown");
  assert.equal(batteryLevel(Number.NaN), "unknown");
  assert.equal(batteryLevel(29.9), "low");
  assert.equal(batteryLevel(30), "mid");
  assert.equal(batteryLevel(80), "ok");
});

test("status older than one second is stale", () => {
  assert.equal(isStale(null, 5000), true);
  assert.equal(isStale(4000, 5000), false);
  assert.equal(isStale(3999, 5000), true);
});

test("interlocks require literal true", () => {
  const views = interlockViews({ owner: true, link: false, battery: true, fresh_observation: true, path_clear: true });
  assert.deepEqual(views.filter((v) => !v.ok).map((v) => v.key), ["link"]);
});

test("number and duration formatting", () => {
  assert.equal(fmtNumber(null, 2, "m"), "—");
  assert.equal(fmtNumber(1.234, 2, "m"), "1.23 m");
  assert.equal(fmtDuration(125.9), "2:05");
  assert.equal(fmtDuration(null), "—");
});

test("websocket URL follows the page scheme", () => {
  assert.equal(wsUrl({ protocol: "http:", host: "127.0.0.1:8765" }), "ws://127.0.0.1:8765/api/v1/ws");
  assert.equal(wsUrl({ protocol: "https:", host: "ha.local" }), "wss://ha.local/api/v1/ws");
});

test("token is taken from the fragment and removed", () => {
  assert.deepEqual(takeTokenFromHash("#token=abc"), { token: "abc", rest: "" });
  assert.deepEqual(takeTokenFromHash("#x=1&token=abc"), { token: "abc", rest: "#x=1" });
  assert.deepEqual(takeTokenFromHash(""), { token: null, rest: "" });
});

test("events describe stops", () => {
  const text = describeEvent({ schema: 1, seq: 1, t: 0, mono: 0, session: null, kind: "stop", detail: { reason: "interlock" } });
  assert.match(text, /^STOP: Interlock/);
});

test("arming needs auth and no armed session", () => {
  const s = { safety: { state: "idle" } } as unknown as Status;
  assert.equal(canArm(s, true), true);
  assert.equal(canArm(s, false), false);
  assert.equal(canArm({ safety: { state: "armed" } } as unknown as Status, true), false);
  assert.equal(canArm({ safety: { state: "latched" } } as unknown as Status, true), true);
  assert.equal(canArm(null, true), false);
});
