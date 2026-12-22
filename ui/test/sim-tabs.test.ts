import assert from "node:assert/strict";
import { test } from "node:test";
import { parsePlace, placeHash } from "../src/sim/tabs.js";

test("the address names the page and the open recording", () => {
  assert.deepEqual(parsePlace(""), { tab: "live", item: null });
  assert.deepEqual(parsePlace("#settings"), { tab: "settings", item: null });
  assert.deepEqual(parsePlace("#recordings/20261222-230406"), { tab: "recordings", item: "20261222-230406" });
  assert.deepEqual(parsePlace("#recordings/"), { tab: "recordings", item: null });
});

test("an unknown page falls back to Live, and only recordings have an item", () => {
  assert.deepEqual(parsePlace("#nonsense/1"), { tab: "live", item: null });
  assert.deepEqual(parsePlace("#live/1"), { tab: "live", item: null });
});

test("addresses survive the round trip", () => {
  assert.deepEqual(parsePlace(placeHash("recordings", "abc")), { tab: "recordings", item: "abc" });
  assert.equal(placeHash("live"), "#live");
});
