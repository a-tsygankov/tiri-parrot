import assert from "node:assert/strict";
import { test } from "node:test";
import { checks, comparisonText, eventText, headline, robotCameraText, rules, stages } from "../src/sim/explain.js";
import { scene, timeline } from "../src/sim/draw.js";
import type { Decision, SimState } from "../src/sim/types.js";

function decision(reason: string, more: Partial<Decision> = {}): Decision {
  return { t: 1, state: "observe", proposed: { speed_mps: 0, reason }, allowed: { speed_mps: 0, reason }, latched: false, stop_cause: null, ...more };
}

function sim(more: Partial<SimState> = {}): SimState {
  return {
    t: 10,
    settings: { source: "browser", view: "front-camera", mode: "mouse", detector: "rtdetr", fov_deg: 65, cat_height_m: 0.25, max_age_s: 0.6,
      room_m: 2, auto_restart: true, sound: false, link: true, owner: true, battery: true, path: true,
      parrot: false, parrot_fov_deg: 70, parrot_blur_px: 2, parrot_poor_light: 0.35, parrot_jpeg_quality: 45, parrot_fps: 15,
      parrot_delay_ms: 120, parrot_loss: 0.05 },
    frame: { seq: 1, width: 640, height: 480 },
    rates: { camera_fps: 15, detector_fps: 6, detect_ms: 150, age_p95_s: 0.3, too_old_share: 0.5 },
    comparison: { seq: 0, boxes: [], pictures: 0, clean_found: 0, parrot_found: 0, clean_confidence: 0, parrot_confidence: 0 }, presets: {},
    detectors: [], detector_error: null,
    detections: [{ box: [0.4, 0.4, 0.2, 0.2], confidence: 0.9, distance_m: 1.8 }],
    tracks: [], target_id: null, camera_distance_m: 1.8,
    observation: { detected: true, distance_m: 1.8, closing_speed_mps: 0.3, bearing_deg: 0, confidence: 0.9, age_s: 0.2 },
    cat_status: "present",
    verdict: { limit: 0.6, confidence: 0.9, accepted: null, blocked: null },
    play: { on: true, session: 1, refusal: null, decision: decision("watching"), session_s: 120 },
    robot: { offset_m: 0, speed_mps: 0 },
    interlocks: { connected: true, owner_held: true, battery_ok: true, retreat_clear: true },
    config: { freeze_distance_m: 1.2, freeze_release_m: 1.5, retreat_trigger_m: 2, invite_distance_m: 2.5, approach_mps: 0.05,
      pounce_freeze_mps: null, disengage_s: 20 },
    limits: { catch_envelope_m: 0.8, min_confidence: 0.6, max_age_s: 0.6, robot_max_age_s: 0.25, release_distance_m: 1.5 },
    recording: null, record_problem: null, replay: null, replay_problem: null, rerun: null, versions: { server: "0.13.0+x", ui: "0.8.0+x", phone: null }, recordings_revision: 0,
    robot_camera: { state: "off", problem: null, battery: null, address: "192.168.2.1", pictures: 0, incomplete: 0 },
    events: [], cue: { n: 0, action: "stop", clip: null, gain: 0 },
    ...more,
  };
}
const playing = (d: Decision): Partial<SimState> => ({ play: { on: true, session: 1, refusal: null, decision: d, session_s: 120 } });
// Every reason PreyBehavior in tiri_parrot/play.py can report.
const REASONS = ["ended", "session-ending", "cooldown", "cooldown-complete", "cat-unknown", "cat-likely", "cat-disengaged", "no-cat", "cat-close",
  "holding-freeze", "path-blocked", "burst", "skitter-step", "skitter-gap", "pause", "invite-wiggle", "invite-wait", "watching"];

test("every play reason marks exactly one rule", () => {
  for (const reason of REASONS) {
    assert.equal(rules(sim(playing(decision(reason)))).filter((r) => r.chosen).length, 1, reason);
  }
});

test("the pounce rule exists only in modes that have it", () => {
  assert.ok(!rules(sim()).some((r) => r.id === "pounce"));
  const s = sim(playing(decision("pounce-freeze")));
  s.config.pounce_freeze_mps = 0.5;
  assert.equal(rules(s).find((r) => r.chosen)?.id, "pounce");
});

test("a latched stop marks no rule and says why", () => {
  const s = sim(playing(decision("latched", { state: "fault", latched: true, stop_cause: "unknown-cat" })));
  assert.ok(rules(s).every((r) => !r.chosen));
  assert.equal(headline(s), "Stopped: lost sight of the cat.");
});

test("headline and stages describe a retreat", () => {
  const s = sim(playing(decision("burst", { state: "retreat" })));
  assert.equal(headline(s), "Running away: the cat is 1.80 m away, coming closer at 0.30 m/s.");
  assert.equal(stages(s).find((x) => x.title === "Safety gate")?.value, "clear");
});

test("gate checks fail on an old result, an unknown cat and a catch", () => {
  const failed = (s: SimState): string[] => checks(s).filter((c) => !c.ok).map((c) => c.id);
  assert.deepEqual(failed(sim()), []);
  const s = sim();
  s.observation!.age_s = 0.7;
  s.observation!.distance_m = 0.7;
  assert.deepEqual(failed(s), ["age", "envelope"]);
  assert.deepEqual(failed(sim({ observation: null, cat_status: "unknown" })), ["age", "known"]);
});

test("the comparison names both cameras and averages confidence", () => {
  const c = { ...sim().comparison };
  assert.match(comparisonText(c), /starts with the next picture/);
  Object.assign(c, { pictures: 4, clean_found: 4, parrot_found: 2, clean_confidence: 3.6, parrot_confidence: 1.6 });
  assert.equal(comparisonText(c),
    "Cat found on the clean picture: 4 of 4 (average 90% sure). On the Parrot picture: 2 of 4 (average 40% sure).");
});

test("log lines are readable", () => {
  assert.equal(eventText("waiting", "unknown-cat"), "waiting to see the cat");
  assert.equal(eventText("state", "caught: catch-envelope"), "caught: the cat caught it");
  assert.equal(eventText("state", "freeze: cat-close"), "freeze (cat close)");
});

test("pictures never contain broken numbers", () => {
  const s = sim({ observation: { detected: true, distance_m: 0.01, closing_speed_mps: null, bearing_deg: null, confidence: 0.9, age_s: 0.1 } });
  const samples = [{ t: 5, distance: 2, state: null }, { t: 6, distance: null, state: "observe" }, { t: 7, distance: 1, state: "freeze" }];
  assert.doesNotMatch(scene(s) + timeline(samples, [6], 10, s), /NaN|Infinity|undefined/);
});

test("the robot camera line shows battery and lost pictures", () => {
  const robot = (more: Partial<SimState["robot_camera"]>): string =>
    robotCameraText(sim({ robot_camera: { state: "live", problem: null, battery: 54, address: "192.168.2.1", pictures: 95, incomplete: 5, ...more } }));
  assert.equal(robot({}), "Connected, 15 pictures a second, 5% lost. Battery 54%.");
  assert.equal(robot({ state: "waiting", battery: null }), "Connected, waiting for pictures.");
  assert.equal(robot({ state: "off" }), "Not connected.");
});
