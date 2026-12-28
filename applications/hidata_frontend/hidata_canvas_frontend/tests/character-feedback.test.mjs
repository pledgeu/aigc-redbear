import test from "node:test";
import assert from "node:assert/strict";
import { createCanvasImageSourceReader } from "../src/features/canvas/api/image-source-reader.ts";

test("image reading lets cookie authentication recover when the local user cache is absent", async () => {
  let calls = 0;
  const read = createCanvasImageSourceReader({
    hasAuthSession: () => false,
    authFetch: async () => {
      calls++;
      return new Response(new Blob(["owned-image"], { type: "image/png" }));
    },
  });
  assert.equal(
    await (await read("/api/upload/content/123")).text(),
    "owned-image",
  );
  assert.equal(calls, 1);
});

test("invalid cookies still fail closed, and local blobs do not require login", async () => {
  const read = createCanvasImageSourceReader({
    hasAuthSession: () => false,
    authFetch: async () =>
      new Response(JSON.stringify({ message: "登录状态已失效" }), {
        status: 401,
      }),
    fetchLocal: async () => new Response("local"),
  });
  await assert.rejects(read("/api/upload/content/123"), /登录状态已失效/);
  assert.equal(await (await read("blob:local")).text(), "local");
});
