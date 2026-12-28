import assert from "node:assert/strict";
import test from "node:test";
import {
  DOODLE_HISTORY_BYTE_BUDGET,
  doodleHistoryLimit,
} from "../src/features/canvas/lib/doodle-board.ts";

test("all supported ratios retain undo and redo within the RGBA budget", () => {
  for (const [w, h] of [
    [1024, 1024],
    [1200, 900],
    [1280, 720],
  ]) {
    const count = doodleHistoryLimit(w, h);
    assert.ok(count >= 2 && count <= 12);
    assert.ok(count * w * h * 4 <= DOODLE_HISTORY_BYTE_BUDGET);
    assert.ok(
      (count + 1) * w * h * 4 > DOODLE_HISTORY_BYTE_BUDGET || count === 12,
    );
  }
});
test("reject invalid dimensions and canvases that cannot retain two snapshots", () => {
  for (const [w, h] of [
    [0, 100],
    [-1, 100],
    [1.5, 100],
    [NaN, 100],
    [Infinity, 100],
    [4096, 4096],
    [Number.MAX_SAFE_INTEGER, 2],
  ]) {
    assert.throws(() => doodleHistoryLimit(w, h), RangeError);
  }
  assert.equal(doodleHistoryLimit(1, 1), 12);
  assert.equal(doodleHistoryLimit(2048, 2048), 2);
});
