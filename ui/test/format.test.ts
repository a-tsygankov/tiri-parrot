import { test } from "node:test";
import assert from "node:assert/strict";
import {
  batteryLevel, canArm, canEnd, describeCat, describeSoundBackend, isAllowedSoundUrl, describeEvent, describeRefusal, describeReason, describeState, fmtDuration, fmtNumber,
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

test("cat description shows distance and trend", () => {
  assert.equal(describeCat("present", 1.234, 0.2), "1.23 m, approaching");
  assert.equal(describeCat("present", 2, -0.3), "2.00 m, moving away");
  assert.equal(describeCat("present", 2, 0.01), "2.00 m");
  assert.equal(describeCat("absent", null, null), "not in view");
  assert.equal(describeCat("unknown", null, null), "unknown");
});

test("preflight refusals explain why play has not started", () => {
  assert.equal(describeRefusal(null), "");
  assert.match(describeRefusal("unknown-cat"), /^Can't start yet: cat position unknown/);
  assert.match(describeRefusal("cat-too-close"), /cat too close to start/);
});

test("end is offered while armed or caught, not after a fault", () => {
  const mk = (state: string, safety: string, can_rearm: boolean) =>
    ({ session: { id: "s" }, behavior: { state, can_rearm }, safety: { state: safety } } as unknown as Status);
  assert.equal(canEnd(mk("observe", "armed", false)), true);
  assert.equal(canEnd(mk("caught", "latched", true)), true);
  assert.equal(canEnd(mk("fault", "latched", false)), false);
  assert.equal(canEnd(mk("ended", "idle", false)), false);
});

test("only allowlisted same-origin clip URLs are playable", () => {
  assert.equal(isAllowedSoundUrl("/api/v1/sounds/rustle-1.wav"), true);
  assert.equal(isAllowedSoundUrl("https://evil.example/x.wav"), false);
  assert.equal(isAllowedSoundUrl("/api/v1/sounds/../x.wav"), false);
  assert.equal(isAllowedSoundUrl(42), false);
  assert.match(describeSoundBackend("browser"), /opt in/);
  assert.equal(describeSoundBackend("custom"), "custom");
});

test("bench robot source and its gate stops read plainly", async () => {
  const { describeSource, hasSimFaults, describeReason } = await import("../src/format.js");
  assert.equal(describeSource("simulator"), "SIMULATION");
  assert.match(describeSource("robot-bench"), /BENCH ROBOT/);
  assert.equal(describeSource("other"), "OTHER");
  assert.equal(hasSimFaults("robot-bench"), true);
  assert.equal(hasSimFaults("robot-live"), false);
  assert.match(describeReason("robot-gate-timeout"), /60 s/);
  assert.equal(describeReason("robot-gate-pulse-limit"), "Bench robot: pulse-limit");
});

test("bench evidence lines say what the robot did not report", async () => {
  const { benchViews } = await import("../src/format.js");
  assert.equal(benchViews(null), null);
  assert.equal(benchViews(undefined), null);
  assert.deepEqual(benchViews({ command_percent: 5, motor_percent: null, posture: "jumper", alert: null, event_kinds: 7, gate_reason: null }), {
    "bench-cmd": "5 %", "bench-motor": "not reported", "bench-posture": "jumper", "bench-alert": "not reported", "bench-kinds": "7",
  });
});

test("past sessions read as time, length and the first stop", async () => {
  const { sessionRows } = await import("../src/format.js");
  const rows = sessionRows([
    { id: "s-20261220-171500-ab12", started_at: 1797786900, ended_at: 1797786972.5, end_reason: "session-ended", stops: [null, "interlock"], events: 40, seed: 3, source: "simulator" },
    { id: "s-20261220-171000-cd34", started_at: 1797786600, ended_at: null, end_reason: null, stops: [], events: 2, seed: 2, source: "simulator" },
    { id: "../etc/passwd", started_at: 1, ended_at: 2, end_reason: null, stops: [], events: 1, seed: null, source: null },
  ], "UTC");
  assert.equal(rows.length, 2);
  assert.equal(rows[0]!.length, "1:12");
  assert.match(rows[0]!.outcome, /Interlock/);
  assert.equal(rows[0]!.href, "/api/v1/sessions/s-20261220-171500-ab12.jsonl");
  assert.equal(rows[1]!.length, "—");
  assert.equal(rows[1]!.outcome, "No stop recorded");
});

test("game modes and intent reasons read plainly", async () => {
  const { describeIntent, modeLabel, sessionRows } = await import("../src/format.js");
  assert.equal(modeLabel("skitter"), "Skitter");
  assert.equal(modeLabel("prey"), "Mouse");
  assert.equal(modeLabel(null), "—");
  assert.equal(describeIntent("skitter-gap"), "still between steps");
  assert.equal(describeIntent("pounce-freeze"), "frozen: cat pounced");
  assert.equal(describeIntent("skitter-step"), "skitter step");
  assert.equal(describeIntent("something-new"), "something-new");
  const [row] = sessionRows([{ id: "s-20261220-171500-ab12", started_at: 10, ended_at: 70, end_reason: null, stops: [], events: 3, seed: 1, source: "simulator", mode: "nervous" }], "UTC");
  assert.equal(row!.length, "1:00 · Nervous");
});
