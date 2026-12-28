import assert from "node:assert/strict";
import test from "node:test";
import {
  dashboardProviders,
  isVisibleProvider,
} from "../src/pages/provider-balances/providerPresentation.ts";

test("retiring Xiaojuzi hides its account without changing the report", () => {
  const providers = [
    { code: "xiaojuzi", name: "旧账户", call_count_30d: 12, cost_30d: "3.40" },
    { code: "redbearhub", name: "RedBear Hub" },
  ];
  const original = structuredClone(providers);

  assert.equal(isVisibleProvider("xiaojuzi"), false);
  assert.deepEqual(dashboardProviders(providers), [original[1]]);
  assert.deepEqual(providers, original);
});

test("The console lists only RedBear Hub", () => {
  const providers = [
    "rayix", "wavespeed", "token6688_video", "tencent_vod", "token6688_audio",
    "hispeed", "redbearhub", "token6688", "unknown", "",
  ].map((code) => ({ code }));
  assert.deepEqual(dashboardProviders(providers), [{ code: "redbearhub" }]);
  assert.deepEqual(dashboardProviders([]), []);
});
