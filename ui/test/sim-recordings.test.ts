import assert from "node:assert/strict";
import { test } from "node:test";
import { best, changes, clock, counts, exact, expiry, reasons, size, summary } from "../src/sim/recordings-text.js";
import type { Clip, ClipSummary, Counts, Recording } from "../src/sim/types.js";

const seen = (more: Partial<ClipSummary> = {}): ClipSummary => ({
  analysed: 100, found: 80, confidence_sum: 72, lost: 1, runs: 0, caught: 0, stops: 0, played: false, ms: 130, best: null, ...more });
const clip = (more: Partial<Clip> = {}): Clip => ({
  id: "r-1-000", start_s: 0, duration_s: 30, keep: false, marks: [], expires_at: 1000, frames: 450, summary: seen(), ...more });
const recording = (clips: Clip[]): Recording => ({
  id: "r-1", created: 0, bytes: 5e6, duration_s: 90, clips, auto: true, source: "phone", frames: 1350, runs: [] });

test("times and sizes", () => {
  assert.deepEqual([0, 65.9, 3600, 7325].map(clock), ["0:00", "1:05", "1:00:00", "2:02:05"]);
  assert.deepEqual([0.05, 65.94, 0.3].map(exact), ["0:00.0", "1:05.9", "0:00.3"]);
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
  assert.equal(summary(recording([clip(), clip({ marks }), clip({ keep: true, marks })])),
    "1:30, 1350 pictures, 5 MB, 1 of 3 parts kept, 1 marked as unusual");
  assert.equal(summary(recording([clip({ keep: true })])), "1:30, 1350 pictures, 5 MB, kept");
});

test("what was recognised, in words", () => {
  const c = (more: Partial<Counts>): string => counts(seen(more));
  assert.equal(c({}), "cat in 80% of 100 analysed pictures, 90% sure on average, lost 1 time");
  assert.equal(c({ found: 0, lost: 0 }), "no cat in 100 analysed pictures");
  assert.equal(c({ analysed: 0 }), "nothing analysed");
  assert.match(c({ played: true, runs: 2, caught: 1, stops: 0 }), /robot ran 2 times, caught 1 time, 0 safety stops$/);
});

test("the clearest cats come first, or the middle when there is none", () => {
  const with_ = (id: string, confidence: number, area = 0.1): Clip => clip({ id, summary: seen({ best: { i: 7, confidence, area } }) });
  const got = best(recording([with_("a", 0.7), clip({ id: "b" }), with_("c", 0.9), with_("d", 0.9, 0.3)]), 2);
  assert.deepEqual(got.map((x) => [x.clip.id, x.i, x.label]), [["d", 7, "cat 90%"], ["c", 7, "cat 90%"]]);
  assert.deepEqual(best(recording([clip({ id: "a" }), clip({ id: "b" })]), 2).map((x) => [x.clip.id, x.i, x.label]), [["b", 225, "no cat found"]]);
  assert.deepEqual(best(recording([clip({ frames: 0 })]), 2), []);
});

test("changed settings in words", () => {
  assert.equal(changes({ max_age_s: [1, 0.25], parrot_loss: [0, 0.1] }, false), "oldest usable result from 1 to 0.25");
  assert.equal(changes({ parrot: [false, true], parrot_loss: [0, 0.1] }, true), "Parrot camera from off to on, Parrot lost pictures from 0 to 0.1");
});
