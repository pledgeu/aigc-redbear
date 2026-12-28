import test from "node:test";
import assert from "node:assert/strict";
import {
  textDocumentContent,
  updateTextDocument,
} from "../src/features/canvas/lib/text-document.ts";
test("edited body remains separate from generation instruction", () => {
  const node = {
    inputs: { prompt: "生成要求" },
    outputs: { other: "preserved" },
    config: { model: "test" },
    outputText: "旧正文",
  };
  updateTextDocument(node, "# 新正文");
  assert.equal(textDocumentContent(node), "# 新正文");
  assert.deepEqual(node.inputs, { prompt: "生成要求" });
  assert.deepEqual(node.outputs, {
    other: "preserved",
    output: "# 新正文",
    prompt_desc: "# 新正文",
  });
  assert.deepEqual(node.config, { model: "test" });
});
test("empty edited body does not reappear as old prompt", () => {
  const node = {
    inputs: { prompt: "生成要求" },
    outputs: { output: "旧正文" },
  };
  updateTextDocument(node, "");
  assert.equal(textDocumentContent(node), "");
});
for (const [name, node, expected] of [
  [
    "explicit result",
    { outputText: "正文", outputs: { output: "legacy" } },
    "正文",
  ],
  ["legacy output", { outputs: { output: "旧输出" } }, "旧输出"],
  [
    "legacy prompt description",
    { outputs: { prompt_desc: "旧描述" } },
    "旧描述",
  ],
  ["instruction fallback", { inputs: { prompt: "初始文本" } }, "初始文本"],
  ["empty node", {}, ""],
])
  test(name, () => assert.equal(textDocumentContent(node), expected));
