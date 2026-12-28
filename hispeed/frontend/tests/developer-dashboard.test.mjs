import assert from "node:assert/strict";
import test from "node:test";
import {
  groupUsage,
  latestModels,
  usageAxis,
  usageStacks,
} from "../src/pages/developers/dashboard-data.ts";

test("hidden usage merges into the existing other bucket without losing requests or points", () => {
  const rows = [
    { model: "veo-3.1", request_count: 2, charged_points: 60 },
    { model: "viduq3", request_count: 3, charged_points: 7 },
    { model: "__other__", request_count: 4, charged_points: 10 },
    { model: "music", request_count: 1, charged_points: 8 },
  ];
  const original = structuredClone(rows);
  const grouped = groupUsage(rows, new Set(["viduq3"]));
  assert.deepEqual(grouped, [rows[1], { model: "__other__", request_count: 7, charged_points: 78 }]);
  assert.deepEqual(rows, original);
  assert.deepEqual(groupUsage([rows[1]], new Set(["viduq3"])), [rows[1]]);
  assert.deepEqual(groupUsage([], new Set()), []);
});

test("latest models use real publication times and preserve unknown-date order without mutating catalog", () => {
  const models = [
    { id: "unknown" },
    { id: "older", published_at: "2026-12-02T23:00:00Z" },
    { id: "newer", published_at: "2026-12-04T01:00:00+08:00" },
    { id: "same-time", published_at: "2026-12-03T17:00:00Z" },
    { id: "invalid", published_at: "not-a-date" },
  ];
  const original = [...models];
  assert.deepEqual(
    latestModels(models).map((item) => item.id),
    ["newer", "same-time", "older", "unknown", "invalid"],
  );
  assert.deepEqual(models, original);
  assert.deepEqual(latestModels([]), []);
});

test("model stacks keep stable legend order and distinguish settled points from request count", () => {
  const rows = [
    { model: "audio", request_count: 3, charged_points: 5 },
    { model: "image", request_count: 1, charged_points: 26 },
    { model: "__other__", request_count: 4, charged_points: 42 },
  ];
  const series = ["image", "video", "audio", "__other__"];
  const costs = usageStacks(rows, series, "charged_points");
  assert.deepEqual(
    costs.map(({ model, start, value }) => ({ model, start, value })),
    [
      { model: "image", start: 0, value: 26 },
      { model: "video", start: 26, value: 0 },
      { model: "audio", start: 26, value: 5 },
      { model: "__other__", start: 31, value: 42 },
    ],
  );
  const counts = usageStacks(rows, series, "request_count");
  assert.equal(
    counts.reduce((sum, item) => sum + item.value, 0),
    8,
  );
  assert.deepEqual(
    costs.map((item) => item.color),
    counts.map((item) => item.color),
  );
  assert.equal(
    usageStacks([], series, "charged_points").reduce(
      (sum, item) => sum + item.value,
      0,
    ),
    0,
  );
});

test("usage chart scales include actual maxima and remain finite for empty reports", () => {
  for (const maximum of [0, 1, 4, 5, 55, 100, 327, 10001]) {
    const scale = usageAxis(maximum);
    assert.ok(Number.isFinite(scale) && scale > 0 && scale >= maximum);
  }
});
