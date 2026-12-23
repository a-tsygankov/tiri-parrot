import assert from "node:assert/strict";
import { test } from "node:test";
import { RunView, around, comparison, differences, events, holes, log, nearest, pictures, runName, sceneAt } from "../src/sim/player-model.js";
import { pictureHtml, runHtml, whereLost } from "../src/sim/why.js";
import type { Counts, Detail, ResultLine, Run, TraceLine } from "../src/sim/types.js";

const counts: Counts = { analysed: 4, found: 3, confidence_sum: 2.7, lost: 0, runs: 0, caught: 0, stops: 0, played: false, ms: 100 };
const scene = { config: { freeze_distance_m: 1.2, freeze_release_m: 1.5, retreat_trigger_m: 2, invite_distance_m: 2.5, approach_mps: 0.05,
  pounce_freeze_mps: null, disengage_s: 20 }, room_m: 2, catch_envelope_m: 0.8 };
const run = (lines: TraceLine[], more: Partial<Run> = {}): Detail["runs"][number] => ({
  scene, why: null, min_confidence: 0.6,
  id: "live", model: "rtdetr", created: 0, every: false, current: false, changed: {}, parrot: false, detect_ms: null, clips: 1, summary: counts, lines, ...more });
const result = (picture_t: number, found: boolean): ResultLine => ({
  kind: "result", t: picture_t + 0.1, picture_t, ms: 100, found, best: found ? 0.9 : 0, boxes: found ? [[0.4, 0.4, 0.2, 0.2, 0.9]] : [],
  status: found ? "present" : "unknown", confidence: 0.9, distance_m: 2, closing_speed_mps: 0, tracks: 1 });
const every = (from: number, to: number, step: number): number[] => Array.from({ length: Math.round((to - from) / step) }, (_, i) => from + i * step);
const detail = (...parts: number[][]): Detail => ({
  id: "r-1", created: 0, size: [640, 480], auto: true, source: "phone", runs: [],
  clips: parts.map((times, n) => ({ id: `c${n}`, start_s: times[0]!, duration_s: times.at(-1)! - times[0]!, keep: false, marks: [], expires_at: 1, times })) });

test("pictures of all parts in a row, and the pauses between them", () => {
  const shots = pictures(detail([0, 0.1, 0.2], [5, 5.1]));
  assert.deepEqual(shots.map((p) => [p.clip, p.i]), [["c0", 0], ["c0", 1], ["c0", 2], ["c1", 0], ["c1", 1]]);
  assert.deepEqual(holes(shots), [{ from: 0.2, to: 5, value: "hole" }]);
  assert.deepEqual([-1, 0.04, 0.06, 2, 4, 9].map((t) => nearest(shots, t, (p) => p.t)), [0, 0, 1, 2, 3, 4]);
});

test("each picture knows whether it was analysed, else the last result before it", () => {
  const shots = pictures(detail(every(0, 1, 0.1), [6]));
  const view = new RunView(run([result(0.2, true), result(0.5, false)]), shots);
  assert.equal(view.at(1), null);
  assert.deepEqual([view.at(2)!.own, view.at(2)!.result.found], [true, true]);
  assert.equal(view.at(4)!.own, false);
  assert.ok(Math.abs(view.at(4)!.behind_s - 0.2) < 1e-9);
  assert.equal(view.at(4)!.result.picture_t, 0.2); // not the one that comes later
  assert.equal(view.at(10), null); // the camera paused in between
  assert.deepEqual([view.nextAnalysed(2, 1), view.nextAnalysed(5, 1), view.nextAnalysed(9, -1)], [5, null, 5]);
});

test("events leave out flicker and name what the robot did", () => {
  const lines: TraceLine[] = every(0, 10, 0.1).map((t) => result(t, t > 1.95 && !(t > 4.05 && t < 4.35) && t < 6.95));
  lines.push({ kind: "decision", t: 3, state: "retreat", stop_cause: null, reason: "burst" }, { kind: "decision", t: 3.5, state: "pause", stop_cause: null, reason: "pause" },
    { kind: "decision", t: 7.2, state: "fault", stop_cause: "unknown-cat", reason: "cat-unknown" }, { kind: "log", t: 8, event: "session", text: "play switched off" });
  const view = new RunView(run(lines), pictures(detail(every(0, 10, 0.1))));
  const mark = { t: 5, reason: "kept", by: "hand" as const };
  assert.deepEqual(events(view, [mark, { ...mark, context: true }]).map((e) => [e.t.toFixed(1), e.title]), [
    ["2.0", "Cat found"], ["3.0", "Robot runs away"], ["5.0", "Marked: you kept it"], ["7.0", "Cat no longer found"], ["7.2", "Robot stops: lost sight of the cat"]]);
  assert.deepEqual([1, 3.2, 4, 7.5, 9].map((t) => view.stateAt(t)), [null, "retreat", "pause", "fault", null]);
  assert.deepEqual(log(view), [{ t: 8, text: "play switched off" }]);
});

test("the top view follows the recorded robot, when it was recorded", () => {
  const shots = pictures(detail([0, 0.1]));
  const view = new RunView(run([{ kind: "decision", t: 0, state: "retreat", stop_cause: null, reason: "burst" }, { ...result(0.1, true), offset_m: 0.4, bearing_deg: 10 }]), shots);
  const top = sceneAt(view, 1, 0.1)!;
  assert.deepEqual([top.robot.offset_m, top.play.decision?.state, top.observation?.distance_m, top.observation?.bearing_deg], [0.4, "retreat", 2, 10]);
  assert.equal(sceneAt(new RunView(run([result(0.1, true)]), shots), 1, 0.1), null);
});

test("differences between two results", () => {
  const shots = pictures(detail(every(0, 5, 0.1)));
  const all = new RunView(run(every(0, 5, 0.1).map((t) => result(t, true))), shots);
  const some = new RunView(run(every(0, 5, 0.1).map((t) => result(t, !(t > 1.95 && t < 3.45) && Math.abs(t - 4) > 0.01))), shots);
  const got = differences(all, some, shots);
  assert.deepEqual(got.map((x) => [x.t.toFixed(1), x.seconds.toFixed(1), x.only]), [["2.0", "1.5", "a"]]);
  assert.equal(differences(some, all, shots)[0]!.only, "b");
  assert.deepEqual(differences(all, all, shots), []);
});

test("comparison rows and names", () => {
  const nano = run([], { id: "yolox-nano-12345678", model: "yolox-nano", every: true, summary: { ...counts, analysed: 10, found: 0, played: true, runs: 2 } });
  const rows = Object.fromEntries(comparison([run([]), nano], 10).map(([title, ...cells]) => [title, cells]));
  assert.deepEqual(rows["Cat found"], ["75%", "0%"]);
  assert.deepEqual(rows["Average confidence"], ["90%", "none"]);
  assert.deepEqual(rows["Pictures analysed"], ["4 of 10", "10 of 10"]);
  assert.deepEqual(rows["Robot ran away"], ["never started", "2"]);
  assert.deepEqual([runName(run([])), runName(nano)], ["Live, RT-DETR", "YOLOX Nano, every picture"]);
});

test("the zoomed strip stays inside the recording", () => {
  assert.deepEqual([around(5, 6, 0, 20), around(1, 6, 0, 20), around(19, 6, 0, 20), around(1, 6, 0, 3)], [[2, 8], [0, 6], [14, 20], [0, 3]]);
});

test("why: where the cat was lost, and one model's signs", () => {
  const shots = pictures(detail(every(0, 0.7, 0.1)));
  const weak: ResultLine = { ...result(0.2, false), best: 0.31, boxes: [[0.1, 0.1, 0.2, 0.2, 0.31]], target: [0.1, 0.1, 0.2, 0.2] };
  const unsure: ResultLine = { ...result(0.3, true), status: "unknown", confidence: 0.48, boxes: [[0.8, 0.4, 0.2, 0.2, 0.6]] };
  const view = new RunView(run([result(0, true), result(0.1, false), weak, unsure, { ...unsure, picture_t: 0.4, confidence: 0.7 }]), shots);
  const said = [0, 1, 2, 3, 4, 5].map((i) => whereLost(view, i));
  assert.match(said[0]!, /^Nothing was lost/);
  assert.match(said[1]!, /saw no cat\. Tracking and play had nothing/);
  assert.match(said[2]!, /only 31% sure\. A new cat needs 40%\. Tracking still held/);
  assert.match(said[3]!, /tracking was 48% sure, and play needs 60%\. Tracking trusts a cat less when it is cut off/);
  assert.match(said[4]!, /distance could not be worked out/);
  assert.match(said[5]!, /did not look at this picture/);

  const html = pictureHtml({ parrot: false, brightness: 0.1, cat: { box: [0, 0, 1, 1], by: "rtdetr" }, models: [
    { model: "yolox-nano", confidence: 0.21, box: [0, 0, 1, 1], cause: "confused", others: [{ label: "<dog>", confidence: 0.55, box: [0, 0, 1, 1], instead: true }],
      tries: [{ name: "brighter", confidence: 0.62, box: null }, { name: "closer", confidence: 0, box: null }] }] }, said[1]!);
  assert.match(html, /taken for something else/);
  assert.match(html, /In its place it saw: &#60;dog&#62; 55%/);
  assert.match(html, /class="helped">brighter 62%<\/span>, <span class="">closer nothing/);
});

test("why: reasons of a whole result", () => {
  const html = runHtml({ not_found: 60, looked: 10, missed: 50, explained: 40, causes: [
    { cause: "dark", count: 39, times: [1.2, 9], instead: ["dog"] }, { cause: "confused", count: 1, times: [3], instead: ["dog"] }] });
  assert.match(html, /Missed the cat in 50 pictures\. Reasons for 40 of them/);
  assert.match(html, /<b>39<\/b> <span data-hint="cause-dark">too dark<\/span>\s+<span/);
  assert.match(html, /taken for something else<\/span> \(dog\)/);
  assert.match(html, /In 10 other pictures/);
  assert.match(runHtml({ not_found: 0, looked: 0, missed: 0, explained: 0, causes: [] }), /every picture/);
});
