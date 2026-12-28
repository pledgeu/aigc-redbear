import test from "node:test";
import assert from "node:assert/strict";
import {
  normalizeProjects,
  readProjectCache,
} from "../src/features/project-library/model/project-list.ts";
import { resolveRemixTarget } from "../src/features/showcase/model/remix-target.ts";
test("project list deduplicates IDs and orders by update time", () => {
  assert.deepEqual(
    normalizeProjects([
      { id: 1, title: "old" },
      { id: "1", title: "new", update_time: "2026-10-12" },
      { id: 2, update_time: "2026-10-11" },
    ]).map((x) => x.title || x.id),
    ["new", 2],
  );
});
for (const bad of [
  null,
  {},
  [{ id: "" }],
  [{ id: 1, revision: 0 }],
  [{ id: 1, preview_type: "html" }],
])
  test(`reject malformed project list ${JSON.stringify(bad)}`, () =>
    assert.throws(() => normalizeProjects(bad)));
test("empty authoritative list remains empty", () =>
  assert.deepEqual(normalizeProjects([]), []));
test("cache only accepts fresh validated data", () => {
  const raw = JSON.stringify({ cachedAt: 1000, projects: [{ id: 1 }] });
  assert.deepEqual(readProjectCache(raw, 100, 1050), [{ id: 1 }]);
  assert.deepEqual(readProjectCache(raw, 100, 1200), []);
  assert.deepEqual(readProjectCache(raw, 100, 900), []);
  assert.deepEqual(readProjectCache("broken", 100, 1050), []);
  assert.deepEqual(
    readProjectCache(
      JSON.stringify({ cachedAt: 1000, projects: [{ id: 1, revision: 0 }] }),
      100,
      1050,
    ),
    [],
  );
});
test("home cache field is supported", () =>
  assert.deepEqual(
    readProjectCache(
      JSON.stringify({ cachedAt: 1000, recentTasks: [{ id: 2 }] }),
      100,
      1050,
      "recentTasks",
    ),
    [{ id: 2 }],
  ));
for (const good of [
  "/canvas/abc?new=1",
  "/projects",
])
  test(`accept local remix path ${good}`, () =>
    assert.equal(resolveRemixTarget(good), good));
for (const bad of [
  null,
  "https://evil.invalid",
  "//evil.invalid",
  "/canvas/../../login",
  "/login",
  "/projects-evil",
  "/unknown/projects",
  "/canvas\\evil",
  "/canvas/%5c/evil",
  "/canvas/%0aevil",
])
  test(`reject unsafe remix path ${bad}`, () =>
    assert.equal(resolveRemixTarget(bad), null));
