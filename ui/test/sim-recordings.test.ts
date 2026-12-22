import assert from "node:assert/strict";
import { test } from "node:test";
import { changes, clock, expiry, reasons, size, summary, table } from "../src/sim/recordings-text.js";
import type { Clip, CompareReport, Metrics } from "../src/sim/types.js";

const clip = (more: Partial<Clip> = {}): Clip => ({ id: "r-1-000", start_s: 0, duration_s: 30, keep: false, marks: [], expires_at: 1000, ...more });
const metrics = (more: Partial<Metrics> = {}): Metrics => ({
  pictures: 100, results_per_s: 5, detect_ms: 180, found_share: 0.8, confidence: 0.9, known_share: 0.75, lost: 2, labels: 0, labels_right: 0,
  played: true, runs: 3, caught: 1, stops: { "unknown-cat": 2, "stale-observation": 1 }, ...more });
const report = (more: Partial<CompareReport> = {}): CompareReport => ({
  id: "r-1", seconds: 60, same: false, holes: 0, parrot_off: true, changed: { detector: ["rtdetr", "yolox-nano"] },
  columns: { original: metrics({ played: false }), first: metrics(), second: metrics({ found_share: null }) }, differences: [], ...more });

test("times and sizes", () => {
  assert.deepEqual([0, 65.9, 3600, 7325].map(clock), ["0:00", "1:05", "1:00:00", "2:02:05"]);
  assert.deepEqual([10, 25e6, 2.34e9].map(size), ["1 MB", "25 MB", "2.3 GB"]);
});

test("each part says how long it lasts and why", () => {
  assert.equal(expiry(clip({ expires_at: null }), 0), "kept until you delete it");
  assert.equal(expiry(clip({ expires_at: 7 * 86400 }), 0), "deleted in 7 days");
  assert.equal(expiry(clip({ expires_at: 86400 }), 0), "deleted in 1 day");
  assert.equal(expiry(clip({ expires_at: 60 }), 0), "deleted within a day");
  assert.equal(expiry(clip({ expires_at: 60 }), 61), "about to be deleted");
  const mark = { t: 1, by: "simulator" as const };
  assert.deepEqual(reasons([{ ...mark, reason: "caught" }, { ...mark, reason: "caught" }, { ...mark, reason: "two-cats" }]), ["caught the robot", "two cats"]);
});

test("a recording is summed up in one line", () => {
  const marks = [{ t: 1, by: "simulator" as const, reason: "caught" }];
  const r = { id: "r-1", created: 0, bytes: 5e6, duration_s: 90, clips: [clip(), clip({ marks }), clip({ keep: true, marks })] };
  assert.equal(summary(r), "1:30, 5 MB, 1 of 3 parts kept, 1 marked as unusual");
  assert.equal(summary({ ...r, clips: [clip({ keep: true })] }), "1:30, 5 MB, kept");
});

test("the comparison names what changed", () => {
  assert.equal(changes(report()), "Changed: recognition model from rtdetr to yolox-nano.");
  assert.match(changes(report({ same: true })), /nothing to compare/);
  assert.match(changes(report({ changed: { parrot_loss: [0, 0.1] } })), /off on both sides/);
  assert.equal(changes(report({ parrot_off: false, changed: { parrot: [false, true], parrot_loss: [0, 0.1] } })),
    "Changed: Parrot camera from off to on, Parrot lost pictures from 0 to 0.1.");
});

test("comparison rows", () => {
  const rows = Object.fromEntries(table(report()).map(([title, ...cells]) => [title, cells]));
  assert.deepEqual(rows["Pictures with the cat found"], ["80%", "80%", "none"]);
  assert.deepEqual(rows["Safety stops"], ["never started", "3", "3"]);
  assert.equal(rows["Agrees with your marks"], undefined);
  const marked = report();
  marked.columns.first = metrics({ labels: 4, labels_right: 3 });
  assert.deepEqual(table(marked)[0], ["Agrees with your marks", "0 of 0", "3 of 4", "0 of 0"]);
});
