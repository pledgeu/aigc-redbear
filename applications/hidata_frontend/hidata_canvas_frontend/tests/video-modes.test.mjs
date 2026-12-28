import test from "node:test";
import assert from "node:assert/strict";
import { getSupportedVideoGenerationModes } from "../src/features/canvas/model/generation-catalog.ts";
test("generic video edit never implies extension", () => {
  assert.deepEqual(getSupportedVideoGenerationModes("unknown", "unknown", ["video_to_video"]), [
    "video_edit",
  ]);
});
test("image-to-video only explicitly supported models offer first-last", () => {
  assert.deepEqual(getSupportedVideoGenerationModes("unknown", "unknown", ["image_to_video"]), [
    "first_frame",
  ]);
  assert.deepEqual(getSupportedVideoGenerationModes("SD2.5", "jinchuan-seedance-2-5", ["image_to_video"]), [
    "first_frame",
    "first_last",
  ]);
});
test("explicit text and extension are independent capabilities", () => {
  assert.deepEqual(
    getSupportedVideoGenerationModes("unknown", "unknown", ["text_to_video", "video_extend"]),
    ["video_extend", "text_to_video"],
  );
  assert.deepEqual(getSupportedVideoGenerationModes("unknown", "unknown", []), []);
});

test("Vidu keyframe route offers only the paired frame mode", () => {
  assert.deepEqual(getSupportedVideoGenerationModes("vidu-q3-pro-first-last", "vidu-q3-pro-first-last", ["first_last"]), [
    "first_last",
  ]);
});
