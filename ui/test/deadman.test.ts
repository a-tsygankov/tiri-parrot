import { test } from "node:test";
import assert from "node:assert/strict";
import { Deadman, HEARTBEAT_MS, type Timer } from "../src/deadman.js";

class FakeTimer implements Timer {
  fns = new Map<number, () => void>();
  next = 1;
  lastMs = 0;
  setInterval(fn: () => void, ms: number): unknown {
    this.lastMs = ms;
    const id = this.next++;
    this.fns.set(id, fn);
    return id;
  }
  clearInterval(handle: unknown): void {
    this.fns.delete(handle as number);
  }
  fire(): void {
    for (const fn of [...this.fns.values()]) fn();
  }
}

test("press sends a heartbeat immediately and then every 100 ms", () => {
  const sent: boolean[] = [];
  const timer = new FakeTimer();
  const d = new Deadman((h) => { sent.push(h); return true; }, timer);
  d.press();
  assert.equal(timer.lastMs, HEARTBEAT_MS);
  timer.fire();
  timer.fire();
  assert.deepEqual(sent, [true, true, true]);
  d.press(); // idempotent
  assert.equal(timer.fns.size, 1);
});

test("release sends held=false once and stops the heartbeat", () => {
  const sent: boolean[] = [];
  const changes: boolean[] = [];
  const timer = new FakeTimer();
  const d = new Deadman((h) => { sent.push(h); return true; }, timer, (h) => changes.push(h));
  d.press();
  d.release();
  d.release();
  timer.fire();
  assert.deepEqual(sent, [true, false]);
  assert.deepEqual(changes, [true, false]);
  assert.equal(d.held, false);
  assert.equal(timer.fns.size, 0);
});

test("a heartbeat that cannot be sent releases the hold", () => {
  let open = true;
  const timer = new FakeTimer();
  const d = new Deadman(() => open, timer);
  d.press();
  open = false;
  timer.fire();
  assert.equal(d.held, false);
  assert.equal(timer.fns.size, 0);
});
