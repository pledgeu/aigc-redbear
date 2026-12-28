import assert from "node:assert/strict";
import test from "node:test";
import { syncSharedWallet } from "../src/pages/developers/shared-wallet.ts";

function browser() {
  const events = new EventTarget();
  const page = new EventTarget();
  page.visibilityState = "visible";
  let clock = 1000, tick, cleared = false, reads = 0;
  events.setInterval = (fn, ms) => { assert.equal(ms, 30_000); tick = fn; return 1; };
  events.clearInterval = () => { cleared = true; };
  const stop = syncSharedWallet(() => reads++, events, page, () => clock);
  return { events, page, stop, send: (name) => events.dispatchEvent(new Event(name)),
    advance: (ms) => { clock += ms; }, poll: () => tick(),
    reads: () => reads, cleared: () => cleared };
}

test("returning from HiData checkout updates the shared wallet without duplicate focus requests", () => {
  const b = browser(); b.send("focus"); b.send("pageshow");
  assert.equal(b.reads(), 1);
  b.advance(1200); b.send("hidata:points-updated");
  assert.equal(b.reads(), 2); b.stop();
});

test("API spending is refreshed while visible and hidden tabs resume on return", () => {
  const b = browser(); b.poll(); assert.equal(b.reads(), 1);
  b.page.visibilityState = "hidden"; b.advance(30_000); b.poll(); b.send("hidata:points-updated");
  assert.equal(b.reads(), 1);
  b.page.visibilityState = "visible"; b.page.dispatchEvent(new Event("visibilitychange"));
  assert.equal(b.reads(), 2); b.stop();
});

test("leaving HiSpeed stops polling and removes all event subscriptions", () => {
  const b = browser(); b.stop(); b.advance(30_000);
  for (const name of ["focus", "pageshow", "hidata:points-updated"]) b.send(name);
  b.page.dispatchEvent(new Event("visibilitychange")); b.poll();
  assert.equal(b.reads(), 0); assert.equal(b.cleared(), true);
});
