import assert from "node:assert/strict";
import { test } from "node:test";
import { traceText, verdictText } from "../src/sim/explain.js";
import { RunView, comparison, confirmedLater, differences, pictures, ruleChanges, runName } from "../src/sim/player-model.js";
import { active, rerunOptions, rulesChoice, setName, setOptions } from "../src/sim/rule-sets.js";
import type { Counts, Detail, ResultLine, Run, RuleSets } from "../src/sim/types.js";

const part = { id: "just_seen", switch: "rule_just_seen", title: "The cat was here", detail: "",
  numbers: [{ name: "rule_just_seen_seconds", label: "For how long", low: 0.1, high: 5, step: 0.1 }] };
const off = { rule_just_seen: false, rule_just_seen_seconds: 1 }, on = { rule_just_seen: true, rule_just_seen_seconds: 1 };
const sets: RuleSets = { parts: [part], presets: { "Fixed 60 %": off, Flexible: on }, saved: { Mine: { ...on, rule_just_seen_seconds: 2 } } };

test("the set in use is found by what it does", () => {
  assert.equal(setName(sets, on), "Flexible");
  assert.equal(setName(sets, { ...off, rule_just_seen_seconds: 4 }), "Fixed 60 %"); // numbers of a rule that is off do not matter
  assert.equal(setName(sets, { ...on, rule_just_seen_seconds: 2 }), "Mine");
  assert.equal(setName(sets, { ...on, rule_just_seen_seconds: 3 }), null);
  assert.deepEqual(active({ ...sets, saved: { Copy: on } }, on), { Flexible: true, Copy: true });
});

test("names cannot break the page or be taken for another choice", () => {
  const odd = { ...sets, saved: { "<b>": on, page: on } };
  assert.ok(!setOptions(odd, "").includes("<b>"));
  assert.ok(!rerunOptions(odd, true).includes("<b>"));
  assert.match(setOptions(odd, ""), /Own settings/);
  assert.deepEqual(["recorded", "page", "=page", "=Fixed 60 %"].map(rulesChoice), [null, true, "page", "Fixed 60 %"]);
  assert.ok(rerunOptions(sets, true).includes("as recorded"));
  assert.ok(!rerunOptions(null, false).includes("as recorded"));
});

test("the verdict says how sure and which rule", () => {
  const say = (limit: number, confidence: number, accepted: string | null = null, blocked: string | null = null): string =>
    verdictText({ limit, confidence, accepted, blocked }, [part], 0.6);
  assert.equal(verdictText(null, [part], 0.6), "No picture judged yet.");
  assert.equal(say(0.6, 0.9), "Surely the cat: 90% sure, 60% needed.");
  assert.equal(say(0.6, 0.4), "Not counted: 40% sure, 60% needed.");
  assert.equal(say(0.6, 0), "No cat found.");
  assert.equal(say(0.25, 0.4, "just_seen"), "Likely the cat: 40% sure, 25% was enough. Rule: The cat was here.");
  assert.match(say(0, 0, "just_seen"), /although nothing was found/);
  assert.match(say(0.6, 0.4, null, "unknown_rule"), /60% needed\. Rule: unknown_rule/);
});

const counts: Counts = { analysed: 10, sure: 5, likely: 2, found: 8, confidence_sum: 6, lost: 0, runs: 0, caught: 0, stops: 0, played: false, ms: 9 };
const run = (more: Partial<Run>, lines: ResultLine[] = []): Detail["runs"][number] => ({ scene: { config: { freeze_distance_m: 1, freeze_release_m: 1,
  retreat_trigger_m: 2, invite_distance_m: 2, approach_mps: 0, pounce_freeze_mps: null, disengage_s: 9 }, room_m: 2, catch_envelope_m: 0.8 },
why: null, min_confidence: 0.6, id: "x", model: "rtdetr", created: 0, every: true, current: false, changed: {}, parrot: false, detect_ms: 1, clips: 1,
summary: counts, lines, ...more });

test("results are named after their rules", () => {
  const model = runName(run({})).split(",")[0];
  assert.equal(runName(run({ rules: "Fixed 60 %" })), `${model}, every picture`);
  assert.equal(runName(run({ rules: "Flexible" })), `${model}, every picture, Flexible`);
  assert.equal(runName(run({ rules: "Flexible", reused: "live" })), `${model}, same finds, Flexible`);
  assert.equal(runName(run({ rules: "Fixed 60 %", reused: "live" })), `${model}, same finds, fixed limit`);
  assert.equal(runName(run({ id: "live", rules: "Mine" })), `Live, ${model}, Mine`);
});

test("the same finds under other rules differ by what counted", () => {
  const times = Array.from({ length: 20 }, (_, i) => i / 10);
  const lines = (likely: boolean): ResultLine[] => times.map((t, i) => ({ kind: "result", t, picture_t: t, ms: 9, found: false, best: 0.35, boxes: [],
    status: likely && i > 5 && i < 15 ? "likely" : "unknown", confidence: 0.35, distance_m: 2, closing_speed_mps: null, tracks: 1 }));
  const detail: Detail = { id: "r", created: 0, size: [4, 3], auto: false, source: "browser", runs: [],
    clips: [{ id: "c", start_s: 0, duration_s: 2, keep: false, marks: [], expires_at: 1, times }] };
  const shots = pictures(detail), view = (likely: boolean, model: string): RunView => new RunView(run({ model }, lines(likely)), shots);
  const [only, ...more] = differences(view(true, "rtdetr"), view(false, "rtdetr"), shots);
  assert.deepEqual([only!.only, only!.t, more.length], ["a", 0.6, 0]);
  assert.deepEqual(differences(view(true, "rtdetr"), view(false, "yolox-tiny"), shots), []); // two models: what each found
});

test("old results do not pretend to have been counted", () => {
  const { sure: _sure, likely: _likely, ...old } = counts;
  const rows = Object.fromEntries(comparison([run({}), run({ summary: old })], 10).map(([title, ...cells]) => [title, cells]));
  assert.deepEqual(rows["Sure enough to play"], ["50%", "not counted"]);
  assert.deepEqual(rows["Likely, robot holds still"], ["20%", "not counted"]);
});

test("a recording knows what the next picture said about a new find", () => {
  const line = (t: number, status: ResultLine["status"], waits: string | null): ResultLine => ({ kind: "result", t, picture_t: t, ms: 9, found: true, best: 0.9,
    boxes: [], status, confidence: 0.9, distance_m: 2, closing_speed_mps: null, tracks: 1, verdict: { limit: 0.6, confidence: 0.9, accepted: null, blocked: null, waits } });
  const lines = [line(0, "likely", "next_picture"), line(1, "present", null), line(2, "likely", "next_picture"), line(3, "unknown", null), line(4, "likely", "next_picture")];
  const view = new RunView(run({}, lines), []);
  assert.deepEqual(lines.map((r) => confirmedLater(view, r)), [true, null, false, null, null]);
  assert.match(verdictText(lines[0]!.verdict!, [part], 0.6), /^New find, 90% sure\. Only likely until/);
  const rows = comparison([run({ summary: { ...counts, confirmed: 3, unconfirmed: 1 } }), run({ summary: counts })], 10);
  assert.deepEqual(rows.find(([title]) => title.startsWith("New finds")), ["New finds confirmed by the next picture", "3 of 4", "not counted"]);
  assert.ok(!comparison([run({ summary: counts })], 10).some(([title]) => title.startsWith("New finds")));
});

test("the trace says what the rules changed and why", () => {
  const verdict = (before: string, after: string, accepted: string | null): NonNullable<ResultLine["verdict"]> => ({ limit: 0.25, confidence: 0.31, accepted,
    blocked: null, before, after, votes: accepted ? [["just_seen", 0.31, 0.25]] : [], facts: { light: 0.2, since_clear: 0.4, clear: 0.82 } });
  assert.equal(traceText(verdict("unknown", "likely", "just_seen"), [part]), "Rules changed not counted to likely (The cat was here). " +
    "The cat was here: 31% sure, 25% needed. Known: last clear picture 0.40 s before, 82%; brightness 20%.");
  assert.match(traceText(verdict("present", "present", null), [part]), /^Rules changed nothing\. Known/);
  assert.equal(traceText({ limit: 0.6, confidence: 0.9, accepted: null, blocked: null }, [part]), ""); // no rules, or an older result
  const line = (t: number, v: ResultLine["verdict"]): ResultLine => ({ kind: "result", t, picture_t: t, ms: 9, found: false, best: 0.31, boxes: [], status: "unknown",
    confidence: 0.31, distance_m: 2, closing_speed_mps: null, tracks: 1, verdict: v ?? null });
  const up = verdict("unknown", "likely", "just_seen"), same = verdict("present", "present", null), gone = verdict("present", "unknown", null);
  assert.deepEqual(ruleChanges(new RunView(run({}, [line(0, up), line(1, up), line(2, same), line(3, up), line(4, gone)]), [])), [
    { t: 0, pictures: 2, before: "unknown", after: "likely", rule: "just_seen" }, { t: 3, pictures: 1, before: "unknown", after: "likely", rule: "just_seen" },
    { t: 4, pictures: 1, before: "present", after: "unknown", rule: "next_picture" }]);
});
