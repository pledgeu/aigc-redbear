import assert from "node:assert/strict";
import test from "node:test";
import { optionLabel, visibleParameters, formParameters } from "../src/pages/developers/form-display.ts";

test("friendly mode labels retain unknown provider options", () => {
  assert.equal(optionLabel("mode", "first-frame"), "图生视频（首帧）");
  assert.equal(optionLabel("mode", "image-edit"), "图生图（编辑）");
  assert.equal(optionLabel("mode", "future-mode"), "future-mode");
});

test("one visible quality control sends consistent old and new backend fields", () => {
  const rules = { tier: {enum:["turbo","pro","mix"]}, model_variant:{enum:["turbo","pro"]}, duration:{} };
  assert.deepEqual(Object.keys(visibleParameters(rules)), ["tier", "duration"]);
  const original = {tier:"pro",model_variant:"turbo",duration:"4",empty:""};
  assert.deepEqual(formParameters(original,rules),{tier:"pro",model_variant:"pro",duration:"4"});
  assert.equal(original.model_variant,"turbo");
  assert.deepEqual(formParameters({tier:"mix",model_variant:"turbo"},rules),{tier:"mix"});
  assert.deepEqual(formParameters({model_variant:"turbo"},{model_variant:{}}),{model_variant:"turbo"});
  assert.ok("model_variant" in visibleParameters({model_variant:{}}));
});
