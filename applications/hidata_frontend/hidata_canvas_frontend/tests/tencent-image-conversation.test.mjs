import test from "node:test";
import assert from "node:assert/strict";
import {
  canContinueTencentImage,
  tencentImageContinuationConfig,
} from "../src/features/canvas/model/tencent-image-conversation.ts";
const models = [
  {
    code: "hy-image-3-5-preview",
    model_type: "image",
    provider: { code: "tencent_tokenhub" },
  },
];
const source = {
  type: "image",
  status: "succeeded",
  taskId: "GT1234",
  outputUrl: "/api/upload/content/1",
  config: {
    model: "hy-image-3-5-preview",
    ratio: "1:1",
    params: { history: ["must not copy"], session: "must not copy" },
  },
};
test("continuation requires successful enabled Tencent3.5 task", () => {
  assert.equal(canContinueTencentImage(source, models), true);
  for (const node of [
    { ...source, status: "running" },
    { ...source, taskId: "" },
    { ...source, taskId: "mock-paid" },
    { ...source, config: { model: "other" } },
  ])
    assert.equal(canContinueTencentImage(node, models), false);
  assert.equal(canContinueTencentImage(source, []), false);
  assert.equal(
    canContinueTencentImage(source, [
      { ...models[0], provider: { code: "other" } },
    ]),
    false,
  );
});
test("draft only forwards parent canonical task and safe dimensions", () => {
  const config = tencentImageContinuationConfig(source);
  assert.deepEqual(config.params, { parent_task_id: "GT1234" });
  assert.equal("history" in config.params, false);
  assert.equal("session" in config.params, false);
  assert.equal(
    canContinueTencentImage({ ...source, taskId: "mock-demo" }, models, true),
    true,
  );
});
