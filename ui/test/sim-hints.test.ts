import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";
import { CHOICES, HINTS, choiceTexts, hintText, slug, startLanguage } from "../src/sim/hints-text.js";
import { STATE_COLOURS } from "../src/sim/draw.js";
import { comparison } from "../src/sim/player-model.js";
import { reasonText } from "../src/sim/recordings-text.js";
import type { Run } from "../src/sim/types.js";

const page = readFileSync("sim/index.html", "utf8"), rules = readFileSync("../tiri_parrot/recognition.py", "utf8");
const has = (key: string): void => assert.ok(HINTS[key], `no hint "${key}"`);

test("every hint asked for exists, and every control of the page asks for one", () => {
  const sources = [page, ...readdirSync("src/sim").map((f) => readFileSync(`src/sim/${f}`, "utf8"))].join("\n");
  for (const [, key] of sources.matchAll(/data-hint(?:-focus)?="([\w-]+)"/g)) has(key!);
  // a control has its hint on itself or on the label around it
  const bare = [...page.matchAll(/(<label[^>]*>)?[^<]*(<(?:button|select|input|a|summary)\b[^>]*>)/g)]
    .filter(([, label = "", control]) => !`${label}${control}`.includes("data-hint")).map(([, , control]) => control!);
  assert.deepEqual(bare.filter((c) => !/href="#settings">$/.test(c)), []);
});

test("names made from words lead to hints", () => {
  for (const name of Object.keys(STATE_COLOURS)) has(`state-${name}`);
  const empty = { analysed: 0, found: 0, confidence_sum: 0, lost: 0, runs: 0, caught: 0, stops: 0, played: false, ms: null, confirmed: 1, unconfirmed: 1 };
  for (const [title] of comparison([{ summary: empty } as unknown as Run], 0)) has(`row-${slug(title)}`);
  for (const r of ["kept", "good", "missed", "false", "caught", "lost-cat", "two-cats", "fast-cat", "unsure", "recognition-failed"]) has(`reason-${slug(reasonText(r))}`);
});

test("every recognition rule, its numbers and the built-in sets are explained", () => {
  const parts = rules.split("\n@REGISTRY.add\n").slice(1);
  assert.ok(parts.length >= 10);
  for (const part of parts) {
    const id = /^ {4}id = "(\w+)"/m.exec(part)![1]!;
    has(`rule_${id}`);
    for (const [, name] of part.matchAll(/^ {4}(\w+): float = number\(/gm)) has(`rule_${id}_${name}`);
  }
  for (const [, name] of rules.matchAll(/"((?:Fixed|Flexible|Averaged)[^"]*)": REGISTRY/g)) {
    assert.ok(CHOICES["rule-set"]![name!], name);
    assert.ok(CHOICES["rules-choice"]![`=${name}`], name);
  }
});

test("both languages are complete, short and in the right alphabet", () => {
  for (const [key, [en, ru]] of [...Object.entries(HINTS), ...Object.entries(CHOICES).flatMap(([k, c]) => Object.entries(c).map(([v, t]) => [`${k} ${v}`, t] as const))]) {
    assert.ok(en.length > 5 && en.length <= 230, `${key}: ${en.length} letters`);
    assert.ok(ru.length > 5 && ru.length <= 250, `${key}: ${ru.length} letters`);
    assert.ok(/[а-яё]/i.test(ru) && !/[а-яё]/i.test(en), key);
  }
});

test("a short list of choices is explained in full, a long one only where it stands", () => {
  assert.deepEqual(choiceTexts("view", ["front-camera", "room-camera"], "room-camera", "en").map((c) => c.chosen), [false, true]);
  const sets = Object.keys(CHOICES["rule-set"]!);
  assert.deepEqual(choiceTexts("rule-set", sets, "Flexible", "ru").map((c) => c.value), ["Flexible"]);
  assert.deepEqual(choiceTexts("rule-set", sets, "My own", "en"), []);
  assert.equal(hintText("nonsense", "en"), null);
});

test("the language follows the browser until one is chosen", () => {
  assert.equal(startLanguage(null, "ru-RU"), "ru");
  assert.equal(startLanguage(null, "en-US"), "en");
  assert.equal(startLanguage("off", "ru"), "off");
  assert.equal(startLanguage("klingon", "de"), "en");
});
