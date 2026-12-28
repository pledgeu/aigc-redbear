import test from "node:test";
import assert from "node:assert/strict";
import { validateSubtitleRegion } from "../src/features/canvas/lib/subtitle-mask.ts";

test("subtitle mask accepts an exact in-frame region up to the 35% limit", () => {
  assert.doesNotThrow(() =>
    validateSubtitleRegion(100, 100, { x: 0, y: 65, width: 100, height: 35 }),
  );
});
test("subtitle mask rejects empty, outside, oversized and fractional selections", () => {
  for (const region of [
    { x: 0, y: 0, width: 0, height: 5 },
    { x: -1, y: 0, width: 10, height: 10 },
    { x: 99, y: 0, width: 2, height: 10 },
    { x: 0, y: 0, width: 100, height: 36 },
    { x: 0.5, y: 0, width: 10, height: 10 },
  ])
    assert.throws(() => validateSubtitleRegion(100, 100, region));
  assert.throws(() =>
    validateSubtitleRegion(8000, 8000, { x: 0, y: 0, width: 10, height: 10 }),
  );
});
