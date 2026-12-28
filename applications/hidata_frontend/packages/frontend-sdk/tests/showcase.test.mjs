import assert from "node:assert/strict";
import test from "node:test";
import { isShowcaseProject, requireShowcaseProject } from "../src/showcase.ts";

test("showcase lists and detail views accept only supported project types", () => {
  const canvas = { project_type: "canvas", title: "A" };
  const stale = [{ project_type: "retired" }, {}, null];
  assert.deepEqual([canvas, ...stale].filter(isShowcaseProject), [canvas]);
  for (const item of stale) assert.throws(() => requireShowcaseProject(item));
  assert.equal(requireShowcaseProject(canvas), canvas);
});
