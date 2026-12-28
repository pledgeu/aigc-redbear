import test from "node:test";
import assert from "node:assert/strict";
import { createRenderer, h, KeepAlive, nextTick, ref } from "vue";
import { usePageRefresh } from "../src/composables/usePageRefresh.ts";

test("cached pages refresh once when overdue and never overlap a read", async (t) => {
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 0 });
  const tick = (ms) => t.mock.timers.tick(ms);
  globalThis.window = globalThis;
  globalThis.document = new EventTarget();
  t.after(() => {
    delete globalThis.document;
    delete globalThis.window;
  });
  function hide(hidden) {
    document.hidden = hidden;
    document.dispatchEvent(new Event("visibilitychange"));
  }

  const shown = ref(true), loading = ref(false);
  let calls = 0;
  const Page = {
    setup() {
      usePageRefresh(30_000, loading, () => { calls++; loading.value = true; });
      return () => h("main");
    },
  };
  const Other = { render: () => h("aside") };
  const renderer = createRenderer({
    createElement: () => ({}),
    insert(node, parent) { node.parent = parent; },
    remove() {},
    parentNode: (node) => node.parent,
    nextSibling: () => null,
  });
  const app = renderer.createApp({
    render: () => h(KeepAlive, null, () => h(shown.value ? Page : Other)),
  });
  app.mount({});
  tick(29_000);
  loading.value = true; // Search or pagination resets the interval.
  loading.value = false;
  hide(true);
  tick(2_000);
  hide(false);
  tick(0);
  assert.equal(calls, 0);
  shown.value = false;
  await nextTick();
  tick(120_000);
  assert.equal(calls, 0);
  shown.value = true;
  await nextTick();
  tick(0);
  assert.equal(calls, 1);
  tick(60_000);
  assert.equal(calls, 1);
  loading.value = false;
  hide(true);
  tick(90_000);
  assert.equal(calls, 1);
  hide(false);
  tick(0);
  assert.equal(calls, 2);
  loading.value = false;
  tick(30_000);
  assert.equal(calls, 3);
  loading.value = false;
  app.unmount();
  hide(false);
  tick(90_000);
  assert.equal(calls, 3);
});
