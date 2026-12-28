import test from "node:test";
import assert from "node:assert/strict";
import { submissionSnapshot } from "../src/features/canvas/model/submission-snapshot.ts";

test("uncertain replay retains original body after the canvas changes", () => {
  const canvas = { nodes: [{ id: "n1", prompt: "original" }], revision: 3 };
  const original = submissionSnapshot(undefined, () => canvas, false);
  canvas.nodes[0].prompt = "edited later";
  canvas.revision = 4;
  const replay = submissionSnapshot(original, () => { throw new Error("must not rebuild"); }, true);
  assert.equal(replay.nodes[0].prompt, "original");
  assert.equal(replay.revision, 3);
  replay.nodes[0].prompt = "caller mutation";
  assert.equal(original.nodes[0].prompt, "original");
});

test("legacy unknown submission without snapshot cannot silently charge again", () => {
  let built = false;
  assert.throws(() => submissionSnapshot(undefined, () => { built = true; return {}; }, true), /不能自动重新提交/);
  assert.equal(built, false);
});
