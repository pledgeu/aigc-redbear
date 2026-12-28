import assert from "node:assert/strict";
import test from "node:test";
import {
  isMediaModel,
  isTextModel,
  isVisibleModel,
  isVisibleBillingModel,
  mediaCategory,
  modelPath,
  modelTitle,
  modelTask,
  supportsTask,
  generatorModel,
} from "../src/pages/developers/model-access.ts";
const model = (id, modality, extra = {}) => ({
  id,
  name: "Old vendor alias",
  modality,
  parameters: {},
  defaults: {},
  task_type: `text_to_${modality}`,
  ...extra,
});
test("the console recognizes domestic IDs, legacy aliases and explicit overseas editions", () => {
  for (const id of [
    "doubao-seedance-2-5-260628", "dreamkey-seedance-2-5", "seedance-2-5-special",
    "seedance-2-0-official", "doubao-seedream-5-5", "seedream-4.5",
    "happywan", "token6688-stable-happywan", "alibailian-happywan-prime",
    "happyhorse-1-1", "wan-3-0", "wan2.7-image", "qwen-image-3.0",
    "kling-v4", "viduq3", "magi-2", "minimax-h3", "pixverse-v6",
    "doubao-tts-2.0", "speech-2.8", "voice-clone", "aliyun-image-superres",
    "hispeed/seedance-2.5", "deepseek-v4-pro", "qwen3.8-max",
  ]) assert.equal(isVisibleModel({ id, name: id }), true, id);
  for (const id of [
    "gpt-image-2", "gemini-nano-banana-2.1-image", "grok-imagine-video", "veo-4-omni",
    "omni-flash-1-2", "flux-3", "mj_imagine", "muse-image", "music", "whisper-1",
    "gemini-2.5-pro-tts", "claude-sonnet-5", "unknown", "not-seedance", "wander",
    "seedance-2-5-overseas", "seedream-global", "wan-international", "happywan-intl",
  ]) assert.equal(isVisibleModel({ id, name: "Seedance 2.5" }), false, id);
  assert.equal(isVisibleModel({ id: "seedance-2-5", name: "Seedance 2.5 海外版" }), false);
  assert.equal(modelTitle({ id: "token6688-stable-happywan" }), "HappyWan");
});

test("billing uses the same families for historical display names with no public ID", () => {
  for (const name of ["豆包 Seedream 5.5", "Seedance 2.5", "Hi HappyWan", "可灵 4.0", "Wan 3.0"])
    assert.equal(isVisibleBillingModel(name), true, name);
  for (const name of ["GT Image 2", "Nano Banana", "GM Omni", "VO-4", "Suno", "Hi 豆包 海外版"])
    assert.equal(isVisibleBillingModel(name), false, name);
});

test("generators prefer domestic defaults and fall back only within the visible catalog", () => {
  const items = [
    model("viduq3", "video"), model("gemini-2.5-pro-tts", "audio"),
    model("doubao-tts-2.0", "audio"), model("doubao-seedance-2-5-260628", "video"),
    model("gpt-image-2", "image"),
  ].filter(isVisibleModel);
  assert.equal(generatorModel(items, "video", "veo-3.1").id, "doubao-seedance-2-5-260628");
  assert.equal(generatorModel(items, "video", "viduq3").id, "viduq3");
  assert.equal(generatorModel(items, "audio", "gemini-2.5-pro-tts").id, "doubao-tts-2.0");
  assert.equal(generatorModel(items, "image"), undefined);
});
test("media catalog excludes chat protocols but retains audio tools with text outputs", () => {
  const items = [
    model("gpt", "text", { protocols: { openai_chat: { available: true } } }),
    model("image", "image"),
    model("video", "video"),
    model("tts", "audio"),
    model("whisper-1", "text", { supplier: { category: "audio" } }),
    model("voice-clone", "text", { supplier: { category: "audio" } }),
    model("unknown", "3d"),
  ];
  assert.deepEqual(
    items.filter(isMediaModel).map((m) => m.id),
    ["image", "video", "tts", "whisper-1", "voice-clone"],
  );
  assert.equal(isTextModel(items[0]), true);
  assert.equal(mediaCategory(items[4]), "audio");
  assert.equal(modelTask(items[4]), "speech-to-text");
  assert.equal(modelTask(items[5]), "voice-cloning");
});
test("canonical customer names preserve API identifiers and distinguish variants", () => {
  for (const [id, expected] of [
    ['doubao-seedance-2-5-260628', 'hispeed/seedance-2.5'],
    ['dreamkey-seedance-2-5', 'hispeed/seedance-2.5'],
    ['seedance-2-5', 'hispeed/seedance-2.5-legacy'],
    ["doubao-seedream-5-5", "hispeed/seedream-5.5"],
    ["gpt-image-2.6-flare", "hispeed/gpt-image-2.6-flare"],
    ["openai/gpt-image-2.6-flare", "hispeed/gpt-image-2.6-flare"],
    ["gpt-image-2.6-sunburst", "hispeed/gpt-image-2.6-sunburst"],
    ["viduq3", "hispeed/vidu-q3"],
    ["aliyun-image-superres", "hispeed/image-upscaler"],
  ]) {
    const original = model(id, "image");
    assert.equal(modelPath(original), expected);
    assert.equal(original.id, id);
    assert.doesNotMatch(modelTitle(original), /Old vendor|豆包|阿里云|GT |FX-/);
  }
});
test("generators reject cross-media, text and malformed query selections", () => {
  const items = [
    model("text-chat", "text"),
    model("aliyun-image-superres", "image", { file_inputs: { min_files: 1 } }),
    model("doubao-seedream-5-5", "image"),
    model("viduq3", "video"),
    model("voice-clone", "text", { supplier: { category: "audio" } }),
  ];
  for (const query of [undefined, "text-chat", ["viduq3"], "not-found"])
    assert.equal(
      generatorModel(items, "image", query).id,
      "doubao-seedream-5-5",
    );
  assert.equal(
    generatorModel(items, "image", "aliyun-image-superres").id,
    "aliyun-image-superres",
  );
  assert.equal(
    generatorModel(items, "video", "doubao-seedream-5-5").id,
    "viduq3",
  );
  assert.equal(generatorModel(items, "audio").id, "voice-clone");
  assert.equal(generatorModel(items, "text"), undefined);
});

test("catalog filters expose optional editing and frame modes without hiding text generation", () => {
  const dual = model("dual", "image", { parameters: {mode: {enum:["text-to-image", "image-edit"]}} });
  const motion = model("motion", "video", { parameters: {mode: {enum:["first-frame", "first-last"]}} });
  assert.equal(supportsTask(dual, "image_to_image"), true);
  assert.equal(supportsTask(dual, "text_to_image"), true);
  assert.equal(supportsTask(dual, "image_to_video"), false);
  assert.equal(supportsTask(motion, "image_to_video"), true);
  assert.equal(supportsTask(model("simple", "video"), "image_to_video"), false);
});
