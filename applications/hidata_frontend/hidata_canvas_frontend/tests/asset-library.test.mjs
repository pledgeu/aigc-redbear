import test from "node:test";
import assert from "node:assert/strict";
import { normalizeLibraryAsset } from "../src/features/asset-library/model/asset-library.ts";
import { validateAssetFile } from "../src/features/asset-library/model/asset-file-types.ts";
import { createAssetUploadQueue } from "../src/features/asset-library/model/asset-upload-queue.ts";
const tick = () => new Promise((resolve) => setImmediate(resolve));
test("legacy file records adapt without changing numeric file identity", () => {
  const item = normalizeLibraryAsset({
    id: 7,
    kind: "image",
    name: "产品",
    url: "/api/upload/content/7",
    source: "upload",
  });
  assert.equal(item.id, 7);
  assert.equal(item.thumbnail_url, item.url);
  assert.equal(item.folder_id, "");
  assert.equal(item.favorite, false);
});
for (const bad of [
  null,
  { id: 0, kind: "image", url: "/test" },
  { id: 1, kind: "document", url: "/test" },
  { id: 1, kind: "image", url: "javascript:alert(1)" },
  { id: 1, kind: "image", url: "file:///private" },
])
  test(`reject unsafe/unsupported asset ${JSON.stringify(bad)}`, () =>
    assert.equal(normalizeLibraryAsset(bad), null));
test("format and size limits reject empty, unsupported and oversized files", () => {
  for (const file of [
    { name: "x.exe", size: 1 },
    { name: "x.png", size: 0 },
    { name: "x.jpg", size: 20 * 1024 * 1024 + 1 },
    { name: "x.wav", size: 50 * 1024 * 1024 + 1 },
  ])
    assert.throws(() => validateAssetFile(file));
  assert.equal(validateAssetFile({ name: "x.PNG", size: 1 }).mime, "image/png");
  assert.equal(
    validateAssetFile({ name: "x.avif", size: 20 * 1024 * 1024 }).kind,
    "image",
  );
});
test("batch deduplicates, limits concurrency and cancels pending without discarding active tasks", async () => {
  const tasks = [],
    pending = [];
  let active = 0,
    peak = 0,
    idle = 0;
  const queue = createAssetUploadQueue({
    tasks,
    upload: () =>
      new Promise((resolve) => {
        active++;
        peak = Math.max(peak, active);
        pending.push(() => {
          active--;
          resolve();
        });
      }),
    onIdle: () => idle++,
  });
  const files = Array.from(
    { length: 5 },
    (_, i) =>
      new File(["a"], `item${i}.png`, { type: "image/png", lastModified: 1 }),
  );
  assert.equal(queue.add([...files, files[0]]), 1);
  assert.equal(peak, 3);
  assert.equal(tasks.filter((t) => t.status === "queued").length, 2);
  queue.cancelPending();
  pending.forEach((resolve) => resolve());
  await tick();
  assert.equal(tasks.filter((t) => t.status === "succeeded").length, 3);
  assert.equal(tasks.filter((t) => t.status === "cancelled").length, 2);
  assert.equal(idle, 1);
  queue.dispose();
});
test("failed upload retains file for explicit retry", async () => {
  const tasks = [];
  let attempts = 0;
  const queue = createAssetUploadQueue({
    tasks,
    upload: async () => {
      if (++attempts === 1) throw new Error("temporary failure");
    },
  });
  queue.add([new File(["a"], "retry.png", { type: "image/png" })]);
  await tick();
  assert.equal(tasks[0].status, "failed");
  assert.ok(tasks[0].file);
  queue.retry();
  await tick();
  assert.equal(tasks[0].status, "succeeded");
  assert.equal(attempts, 2);
  assert.equal(tasks[0].file, null);
  queue.dispose();
});
test("dispose aborts active requests and never reports success or invokes idle", async () => {
  const tasks = [];
  let idle = 0;
  const queue = createAssetUploadQueue({
    tasks,
    upload: (_, __, signal) =>
      new Promise((resolve, reject) =>
        signal.addEventListener(
          "abort",
          () => reject(new DOMException("aborted", "AbortError")),
          { once: true },
        ),
      ),
    onIdle: () => idle++,
  });
  queue.add([new File(["a"], "cancel.png", { type: "image/png" })]);
  queue.dispose();
  await tick();
  assert.equal(tasks[0].status, "cancelled");
  assert.equal(tasks[0].file, null);
  assert.equal(idle, 0);
});
test("hung uploads time out into retriable failure", async () => {
  const tasks = [];
  const queue = createAssetUploadQueue({
    tasks,
    timeoutMs: 10,
    upload: (_, __, signal) =>
      new Promise((resolve, reject) =>
        signal.addEventListener(
          "abort",
          () => reject(new DOMException("aborted", "AbortError")),
          { once: true },
        ),
      ),
  });
  queue.add([new File(["a"], "timeout.png", { type: "image/png" })]);
  await new Promise((resolve) => setTimeout(resolve, 30));
  assert.equal(tasks[0].status, "failed");
  assert.match(tasks[0].error, /超时/);
  assert.ok(tasks[0].file);
  queue.dispose();
});
