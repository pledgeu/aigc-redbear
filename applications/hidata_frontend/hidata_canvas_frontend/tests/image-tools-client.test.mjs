import test from "node:test";
import assert from "node:assert/strict";
import { createImageToolTaskClient } from "../src/features/canvas/api/image-tool-tasks.ts";
const image = new Blob(["image"], { type: "image/png" });
const envelope = (data) =>
  new Response(JSON.stringify({ code: 200, data }), {
    headers: { "Content-Type": "application/json" },
  });
function setup(request) {
  let checkpoint;
  let uploads = 0;
  const client = createImageToolTaskClient(false, {
    request,
    upload: async () => ({ file_id: ++uploads }),
    read: () => checkpoint && structuredClone(checkpoint),
    save: (_, value) => {
      checkpoint = structuredClone(value);
    },
    disposed: () => false,
    delay: async () => {},
  });
  return { client, read: () => checkpoint, uploads: () => uploads };
}
test("development tools simulate without real uploads or tasks", async () => {
  const blocked = () => {
    throw new Error("real transport forbidden");
  };
  const client = createImageToolTaskClient(true, {
    request: blocked,
    upload: blocked,
    read: blocked,
    save: blocked,
    disposed: () => false,
  });
  for (const tool of [
    "edit-qwen",
    "erase",
    "upscale-crisp",
    "remove-background",
    "outpaint",
    "layered",
  ])
    assert.equal(
      (await client({ nodeId: "n", tool, imageBlob: image })).mock,
      true,
    );
});
test("erase binds exact source and mask, quote precedes paid submission", async () => {
  const calls = [];
  const state = setup(async (url, init = {}) => {
    calls.push([url, init]);
    if (url.endsWith("quote"))
      return envelope({ quote_token: "signed", quoted_point: 5 });
    if (url.endsWith("tasks")) return envelope({ task_id: "job-1" });
    if (url.endsWith("job-1"))
      return envelope({
        status: "success",
        outputs: [{ output_type: "image", file_id: 31 }],
      });
    return new Response(image);
  });
  await state.client({
    nodeId: "n",
    tool: "erase",
    imageBlob: image,
    maskBlob: image,
  });
  const body = JSON.parse(calls[1][1].body);
  assert.equal(body.model_code, "ws-image-erase");
  assert.deepEqual(body.input_files, [
    { file_id: 1, role: "reference_image" },
    { file_id: 2, role: "reference_image" },
  ]);
  assert.equal(calls[1][1].headers["X-Generation-Quote-Token"], "signed");
  assert.equal(state.read().phase, "completed");
});
test("uncertain replay preserves original body and key without uploads", async () => {
  const submits = [];
  const state = setup(async (url, init = {}) => {
    if (url.endsWith("quote"))
      return envelope({ quote_token: "signed", quoted_point: 5 });
    if (url.endsWith("tasks")) {
      submits.push(init);
      if (submits.length === 1) throw new TypeError("lost response");
      return envelope({ task_id: "paid-1" });
    }
    if (url.endsWith("paid-1"))
      return envelope({
        status: "success",
        outputs: [{ output_type: "image", file_id: 31 }],
      });
    return new Response(image);
  });
  await assert.rejects(
    state.client({
      nodeId: "n",
      tool: "edit-qwen",
      imageBlob: image,
      prompt: "original",
    }),
  );
  assert.equal(state.read().phase, "unknown");
  await assert.rejects(
    state.client({
      nodeId: "n",
      tool: "edit-qwen",
      imageBlob: image,
      resume: true,
    }),
    /待核对/,
  );
  assert.equal(submits.length, 1);
  await state.client({
    nodeId: "n",
    tool: "edit-qwen",
    imageBlob: image,
    prompt: "changed",
  });
  assert.equal(submits[0].body, submits[1].body);
  assert.equal(
    submits[0].headers["Idempotency-Key"],
    submits[1].headers["Idempotency-Key"],
  );
  assert.equal(state.uploads(), 1);
});
test("accepted task restores through GET alone", async () => {
  const state = setup(async (url) => {
    if (url.endsWith("quote"))
      return envelope({ quote_token: "signed", quoted_point: 5 });
    if (url.endsWith("tasks")) return envelope({ task_id: "known" });
    throw new TypeError("poll connection lost");
  });
  await assert.rejects(
    state.client({ nodeId: "n", tool: "remove-background", imageBlob: image }),
  );
  const methods = [];
  const restored = createImageToolTaskClient(false, {
    request: async (url, init = {}) => {
      methods.push(init.method || "GET");
      return url.endsWith("known")
        ? envelope({
            status: "success",
            outputs: [{ output_type: "image", file_id: 1 }],
          })
        : new Response(image);
    },
    upload: () => {
      throw new Error("repeat upload");
    },
    read: state.read,
    save: () => {},
    disposed: () => false,
  });
  await restored({
    nodeId: "n",
    tool: "remove-background",
    imageBlob: image,
    resume: true,
  });
  assert.deepEqual(methods, ["GET", "GET"]);
});
test("layered refuses non-PNG results", async () => {
  const state = setup(async (url) => {
    if (url.endsWith("quote"))
      return envelope({ quote_token: "signed", quoted_point: 5 });
    if (url.endsWith("tasks")) return envelope({ task_id: "layers" });
    if (url.endsWith("layers"))
      return envelope({
        status: "success",
        outputs: [{ output_type: "image", file_id: 1 }],
      });
    return new Response(new Blob(["jpg"], { type: "image/jpeg" }));
  });
  await assert.rejects(
    state.client({
      nodeId: "n",
      tool: "layered",
      imageBlob: image,
      layerCount: 4,
    }),
    /PNG/,
  );
  assert.equal(state.read().phase, "polling");
});
